from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import re
from io import StringIO
from time import perf_counter
from typing import Any
from uuid import uuid4

from .agents import AgentRouter
from .compliance import ComplianceChecker
from .config import get_settings
from .conversation import ConversationStore
from .data_loader import index_by_id, load_eval_cases, load_products, load_reviews
from .evaluation import evaluate_case, evaluate_rag
from .enterprise import EnterpriseControlPlane, EnterpriseContext
from .external_sources import PublicDataHub
from .jobs import JobManager
from .langchain_adapters import LangChainKnowledgeBase
from .llm import LLMClient, build_grounded_messages
from .nlp import (
    INTENT_CONFIGS,
    analyze_text,
    classify_intent,
    extract_aspects,
    normalize_text,
    summarize_reviews,
)
from .reranker import Reranker
from .runtime_data import RuntimeDataPlane
from .search import Document, HybridSearchEngine, build_documents
from .supervisor import RetailSupervisor
from .tools import RetailToolRegistry
from .tracing import TraceSession
from .vector_store import VectorSearchEngine


class RetailMindEngine:
    def __init__(self) -> None:
        settings = get_settings()
        self.runtime_data = RuntimeDataPlane(
            database_url=settings.database_url,
            redis_url=settings.redis_url,
        )
        self.products = load_products(settings.data_dir)
        self.reviews = load_reviews(settings.data_dir)
        self.eval_cases = load_eval_cases(settings.data_dir)
        self.product_map = index_by_id(self.products)
        self.reviews_by_product = self._group_reviews()
        self.runtime_documents = self._load_runtime_documents()
        self.knowledge_versions = self.runtime_data.list_knowledge_versions(limit=50)
        self.documents = build_documents(self.products, self.reviews) + self.runtime_documents
        self.search_engine = HybridSearchEngine(self.documents)
        self.vector_engine = VectorSearchEngine(self.documents)
        self.knowledge_base = LangChainKnowledgeBase(
            self.documents,
            self.search_engine,
            self.vector_engine,
        )
        self.reranker = Reranker()
        self.llm = LLMClient()
        self.conversations = ConversationStore(data_plane=self.runtime_data)
        self.agent_router = AgentRouter()
        self.public_data = PublicDataHub()
        self.enterprise = EnterpriseControlPlane(data_plane=self.runtime_data)
        self.jobs = JobManager(data_plane=self.runtime_data)
        self.supervisor = RetailSupervisor()
        self.compliance = ComplianceChecker()
        self.tools = RetailToolRegistry(data_plane=self.runtime_data)
        self.orchestration_mode = settings.orchestration_mode
        self._langgraph_app: Any | None = None
        self._langgraph_error = ""

    def list_products(self) -> list[dict[str, Any]]:
        return [
            {
                "id": product["id"],
                "name": product["name"],
                "brand": product["brand"],
                "category": product["category"],
                "price": product["price"],
                "features": product["features"],
                "audience": product["audience"],
                "summary": self.product_insights(product["id"]),
            }
            for product in self.products
        ]

    def dashboard(self) -> dict[str, Any]:
        return {
            "products": self.list_products(),
            "total_reviews": len(self.reviews),
            "llm_enabled": self.llm.enabled,
            "llm_model": self.llm.model if self.llm.enabled else "offline-baseline",
            "retrieval": {
                "keyword_backend": "langchain-wrapped-bm25",
                "vector_backend": self.vector_engine.backend_name,
                "embedding": self.vector_engine.status()["embedding"],
                "reranker": self.reranker.status()["active_backend"],
                "langchain": self.knowledge_base.status(),
            },
            "enterprise": self.enterprise.config_report(),
            "runtime_data": self.runtime_data.status(),
            "agent_count": 7,
            "mcp": {"enabled": True, "server": "retailmind-backend-mcp"},
        }

    def product_insights(self, product_id: str) -> dict[str, Any]:
        product_reviews = self.reviews_by_product.get(product_id, [])
        return summarize_reviews(product_reviews)

    def analyze(self, text: str, rating: int | None = None) -> dict[str, Any]:
        return analyze_text(text, rating)

    def ask(
        self,
        message: str,
        product_id: str | None = None,
        session_id: str | None = None,
        order_id: str | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        if self.orchestration_mode == "legacy":
            return self._ask_legacy(
                message,
                product_id=product_id,
                session_id=session_id,
                order_id=order_id,
                persist=persist,
            )
        try:
            return self._ask_langgraph(
                message,
                product_id=product_id,
                session_id=session_id,
                order_id=order_id,
                persist=persist,
            )
        except RuntimeError as exc:
            self._langgraph_error = str(exc)
            return self._ask_legacy(
                message,
                product_id=product_id,
                session_id=session_id,
                order_id=order_id,
                persist=persist,
            )

    def _ask_langgraph(
        self,
        message: str,
        product_id: str | None = None,
        session_id: str | None = None,
        order_id: str | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        app = self._compiled_langgraph_app()
        final_state = app.invoke(
            {
                "message": message,
                "product_id": product_id,
                "session_id": session_id,
                "order_id": order_id,
                "persist": persist,
            }
        )
        result = final_state.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("LangGraph workflow did not return a chat result.")
        self._langgraph_error = ""
        return result

    def _compiled_langgraph_app(self) -> Any:
        if self._langgraph_app is None:
            from .langgraph_flow import build_langgraph_app

            self._langgraph_app = build_langgraph_app(self)
        return self._langgraph_app

    def _ask_legacy(
        self,
        message: str,
        product_id: str | None = None,
        session_id: str | None = None,
        order_id: str | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        session_id = self.conversations.ensure_session(session_id)
        trace = TraceSession(session_id=session_id)
        history = self.conversations.history(session_id)
        started = perf_counter()
        intent = classify_intent(message)
        route = self.agent_router.route(intent)
        effective_product_id = self._effective_product_scope(message, intent, product_id)
        supervisor_state = self.supervisor.create_state(
            session_id=session_id,
            user_id="anonymous",
            message=message,
            intent=intent,
            route=asdict(route),
            product_id=product_id,
        )
        trace.record(
            "supervisor.route_decision",
            started,
            intent=intent["intent"],
            agent=route.name,
            scoped_product=effective_product_id or "",
        )

        if self._should_use_multi_task(intent):
            started = perf_counter()
            multi_result = self._execute_multi_intent_plan(
                message=message,
                intent=intent,
                product_id=product_id,
                effective_product_id=effective_product_id,
                order_id=order_id,
                session_id=session_id,
                history=history,
                trace=trace,
            )
            trace.record(
                "supervisor.multi_intent_execute",
                started,
                task_count=len(multi_result["task_plan"]),
                needs_clarification=bool(intent.get("needs_clarification")),
            )
            metrics = evaluate_rag(message, multi_result["answer"], multi_result["context"])
            return self._chat_result(
                session_id=session_id,
                message=message,
                answer=multi_result["answer"],
                intent=intent,
                route=route,
                context=multi_result["context"],
                metrics=metrics,
                product_id=product_id,
                order_id=order_id,
                persist=persist,
                supervisor_state=supervisor_state,
                trace=trace,
                precomputed_business_calls=multi_result["business_calls"],
                task_plan=multi_result["task_plan"],
                task_results=multi_result["task_results"],
            )

        if intent["intent"] == "system":
            context: list[dict[str, Any]] = []
            started = perf_counter()
            answer = self._system_answer()
            trace.record("system_agent.status_answer", started, model=self.llm.model)
            metrics = evaluate_rag(message, answer, context)
            return self._chat_result(
                session_id=session_id,
                message=message,
                answer=answer,
                intent=intent,
                route=route,
                context=context,
                metrics=metrics,
                product_id=product_id,
                order_id=order_id,
                persist=persist,
                supervisor_state=supervisor_state,
                trace=trace,
            )

        if intent["intent"] == "market_trend":
            started = perf_counter()
            context = self.retrieve(message, top_k=6, product_id=effective_product_id)
            trace.record("trend_agent.retrieve_boundary_evidence", started, source_count=len(context))
            started = perf_counter()
            answer = self._market_trend_answer(context)
            trace.record("trend_agent.generate_answer", started)
            metrics = evaluate_rag(message, answer, context)
            return self._chat_result(
                session_id=session_id,
                message=message,
                answer=answer,
                intent=intent,
                route=route,
                context=context,
                metrics=metrics,
                product_id=product_id,
                order_id=order_id,
                persist=persist,
                supervisor_state=supervisor_state,
                trace=trace,
            )

        started = perf_counter()
        context = self.retrieve(message, top_k=6, product_id=effective_product_id)
        if not context and effective_product_id:
            context = self.retrieve(message, top_k=6)
        trace.record("rag.retrieve_and_rerank", started, source_count=len(context))
        started = perf_counter()
        focused_product = self._focused_product(context, effective_product_id)
        structured_answer = (
            self._direct_product_answer(message, intent, focused_product, context)
            if focused_product
            else None
        )
        if structured_answer:
            answer = structured_answer
            generator = "structured-product-answer"
        else:
            llm_answer = self.llm.complete(
                build_grounded_messages(message, intent["label"], context, history)
            )
            answer = llm_answer or self._offline_answer(message, intent, context, effective_product_id)
            generator = "llm" if llm_answer else "offline-baseline"
        trace.record(
            "agent.generate_answer",
            started,
            generator=generator,
            agent=route.name,
        )
        metrics = evaluate_rag(message, answer, context)
        return self._chat_result(
            session_id=session_id,
            message=message,
            answer=answer,
            intent=intent,
            route=route,
            context=context,
            metrics=metrics,
            product_id=product_id,
            order_id=order_id,
            persist=persist,
            supervisor_state=supervisor_state,
            trace=trace,
        )

    def _chat_result(
        self,
        session_id: str,
        message: str,
        answer: str,
        intent: dict[str, Any],
        route: Any,
        context: list[dict[str, Any]],
        metrics: dict[str, Any],
        product_id: str | None,
        order_id: str | None,
        persist: bool,
        supervisor_state: Any,
        trace: TraceSession,
        precomputed_business_calls: list[Any] | None = None,
        task_plan: list[dict[str, Any]] | None = None,
        task_results: list[dict[str, Any]] | None = None,
        graph_node_path: list[str] | None = None,
    ) -> dict[str, Any]:
        started = perf_counter()
        risk_call = self.tools.invoke_langchain_tool(
            "risk_check",
            query=message,
            intent=intent["intent"],
        )
        trace.record(
            "mcp.risk_check",
            started,
            risk_level=risk_call.output["risk_level"],
            need_ticket=risk_call.output["need_ticket"],
        )
        started = perf_counter()
        compliance_result = self.compliance.check(message, answer, context, intent)
        trace.record(
            "compliance.rule_check",
            started,
            passed=compliance_result.passed,
            risk_level=compliance_result.risk_level,
        )
        tool_calls = [self.tools.serialize(risk_call)]
        business_calls = (
            precomputed_business_calls
            if precomputed_business_calls is not None
            else self._business_tool_calls(
                intent=intent,
                message=message,
                order_id=order_id,
                session_id=session_id,
                product_id=product_id,
                trace=trace,
                execute_write_actions=self._allows_write_action(intent.get("intent", "qa"), message),
            )
        )
        tool_calls.extend(self.tools.serialize(call) for call in business_calls)
        if business_calls and precomputed_business_calls is None:
            answer = self._business_answer(answer, business_calls, intent)
        has_ticket = any(call.get("name") == "ticket_create" for call in tool_calls)
        if (not has_ticket) and (
            (not compliance_result.passed)
            or (risk_call.output.get("need_ticket") and intent["intent"] == "after_sale")
        ):
            reason = "compliance_handoff" if not compliance_result.passed else "after_sale_follow_up"
            started = perf_counter()
            ticket_call = self.tools.invoke_langchain_tool(
                "ticket_create",
                query=message,
                reason=reason,
                session_id=session_id,
                product_id=product_id,
            )
            trace.record("mcp.ticket_create", started, ticket_id=ticket_call.output["ticket_id"])
            tool_calls.append(self.tools.serialize(ticket_call))
            if not compliance_result.passed:
                answer = (
                    "这个问题涉及敏感信息或合规风险，已自动转人工处理。"
                    f"工单编号：{ticket_call.output['ticket_id']}。"
                )
            elif "工单编号" not in answer:
                answer = (
                    f"{answer}\n\n已为该售后场景生成跟进工单：{ticket_call.output['ticket_id']}，"
                    "便于客服继续核对订单、设备状态和处理记录。"
                )
        started = perf_counter()
        trace.record("supervisor.synthesize", started, tool_call_count=len(tool_calls))
        trace_snapshot = trace.snapshot()
        for call in tool_calls:
            self.tools.record_tool_call(
                call,
                session_id=session_id,
                intent=intent["intent"],
                agent=route.name,
                trace_id=trace_snapshot.get("trace_id"),
            )
        supervisor_payload = self.supervisor.synthesize(
            supervisor_state,
            answer=answer,
            compliance=compliance_result.to_dict(),
            tool_calls=tool_calls,
            trace=trace_snapshot,
            task_plan=task_plan,
            task_results=task_results,
            graph_node_path=graph_node_path,
        )
        if persist:
            self.conversations.append(session_id, "user", message, {"product_id": product_id})
            self.conversations.append(
                session_id,
                "assistant",
                answer,
                {
                    "intent": intent,
                    "agent": asdict(route),
                    "metrics": metrics,
                    "source_count": len(context),
                    "supervisor": supervisor_payload,
                },
            )
        return {
            "session_id": session_id,
            "answer": answer,
            "intent": intent,
            "agent": asdict(route),
            "sources": context,
            "metrics": metrics,
            "history": self.conversations.history(session_id),
            "llm": asdict(self.llm.status()),
            "supervisor": supervisor_payload,
        }

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "llm": asdict(self.llm.status()),
            "vector_store": self.vector_engine.status(),
            "reranker": self.reranker.status(),
            "enterprise": self.enterprise.config_report(),
            "runtime_data": self.runtime_data.status(),
            "orchestration": self.orchestration_status(),
            "mcp": {"enabled": True, "server": "retailmind-backend-mcp"},
            "data": {
                "products": len(self.products),
                "reviews": len(self.reviews),
                "documents": len(self.documents),
                "eval_cases": len(self.eval_cases),
            },
        }

    def orchestration_status(self) -> dict[str, Any]:
        configured_mode = self.orchestration_mode or "langgraph"
        active_mode = "legacy" if configured_mode == "legacy" else "langgraph"
        if configured_mode != "legacy" and self._langgraph_error:
            active_mode = "legacy"
        return {
            "mode": active_mode,
            "configured_mode": configured_mode,
            "graph_compiled": self._langgraph_app is not None,
            "last_error": self._langgraph_error,
        }

    def knowledge_base(self) -> dict[str, Any]:
        return {
            "products": self.products,
            "review_count": len(self.reviews),
            "runtime_document_count": len(self.runtime_documents),
            "knowledge_versions": self.knowledge_versions[:20],
            "current_knowledge_version": self._current_knowledge_version(),
            "runtime_data": self.runtime_data.status(),
            "documents": [
                {
                    "id": document.id,
                    "title": document.title,
                    "source": document.source,
                    "product_id": document.product_id,
                    "metadata": document.metadata,
                    "text": document.text,
                }
                for document in self.documents
            ],
            "vector_store": self.vector_engine.status(),
        }

    def authorize_enterprise(
        self,
        headers: dict[str, str] | None = None,
        admin: bool = False,
        action: str | None = None,
        request_id: str = "",
    ) -> EnterpriseContext:
        return self.enterprise.authorize(
            headers,
            admin=admin,
            action=action,
            request_id=request_id,
        )

    def enforce_rate_limit(self, context: EnterpriseContext, action: str) -> None:
        self.enterprise.enforce_rate_limit(context, action)

    def record_enterprise_event(
        self,
        action: str,
        status: str,
        context: EnterpriseContext | None = None,
        metadata: dict[str, Any] | None = None,
        latency_ms: float | None = None,
        request_id: str = "",
    ) -> None:
        self.enterprise.record(action, status, context, metadata, latency_ms, request_id=request_id)

    def enterprise_config(self) -> dict[str, Any]:
        return self.enterprise.config_report()

    def enterprise_usage(self) -> dict[str, Any]:
        return self.enterprise.usage_report()

    def enterprise_audit(self, limit: int = 50) -> dict[str, Any]:
        return self.enterprise.audit_report(limit=limit)

    def enterprise_audit_filtered(
        self,
        limit: int = 50,
        tenant_id: str | None = None,
        user_id: str | None = None,
        action: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        return self.enterprise.audit_report(
            limit=limit,
            tenant_id=tenant_id,
            user_id=user_id,
            action=action,
            status=status,
            session_id=session_id,
        )

    def enterprise_rbac(self) -> dict[str, Any]:
        return self.enterprise.rbac_report()

    def ops_metrics(self) -> dict[str, Any]:
        metrics = self.enterprise.metrics_report()
        actions = metrics.get("actions", {})
        tool_stats = self.tools.tool_stats()
        return {
            **metrics,
            "ai_workload": {
                "chat_requests": int(actions.get("chat", 0)) + int(actions.get("chat.stream", 0)),
                "rag_requests": sum(
                    int(actions.get(action, 0))
                    for action in ("chat", "chat.stream", "recommend", "insights", "knowledge.import", "ingest.rebuild")
                ),
                "llm_requests": int(actions.get("chat", 0)) + int(actions.get("chat.stream", 0)),
                "tool_calls": int(tool_stats.get("total_calls") or 0),
                "async_jobs": int(actions.get("knowledge.import", 0))
                + int(actions.get("public.import", 0))
                + int(actions.get("ingest.rebuild", 0)),
            },
            "tool_stats": tool_stats,
            "runtime_data": self.runtime_data.status(),
            "vector_store": self.vector_engine.status(),
            "llm": asdict(self.llm.status()),
            "mcp": {"enabled": True, "server": "retailmind-backend-mcp"},
        }

    def ops_traces(
        self,
        limit: int = 50,
        request_id: str | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        return self.enterprise.trace_report(
            limit=limit,
            request_id=request_id,
            session_id=session_id,
            trace_id=trace_id,
            status=status,
        )

    def list_jobs(self, limit: int = 80) -> dict[str, Any]:
        return self.jobs.list(limit=limit)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self.jobs.get(job_id)

    def start_rebuild_job(self) -> dict[str, Any]:
        return self.jobs.create(
            kind="ingest.rebuild",
            title="重建知识库索引",
            runner=lambda _job: self.rebuild_index(),
        )

    def start_public_import_job(self, query: str, source_id: str = "open_food_facts", limit: int = 6) -> dict[str, Any]:
        return self.jobs.create(
            kind="public.import",
            title=f"导入公开数据：{query}",
            runner=lambda _job: self.import_public_products(query=query, source_id=source_id, limit=limit),
        )

    def start_knowledge_import_job(
        self,
        title: str,
        content: str,
        source: str = "外部知识",
        content_type: str = "text",
        product_id: str | None = None,
    ) -> dict[str, Any]:
        version_id = f"kv-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"
        return self.jobs.create(
            kind="knowledge.import",
            title=f"导入外部知识：{title}",
            knowledge_version=version_id,
            runner=lambda job: self.import_knowledge(
                title=title,
                content=content,
                source=source,
                content_type=content_type,
                product_id=product_id,
                job_id=job["job_id"],
                version_id=version_id,
            ),
        )

    def rebuild_index(self) -> dict[str, Any]:
        settings = get_settings()
        self.products = load_products(settings.data_dir)
        self.reviews = load_reviews(settings.data_dir)
        self.eval_cases = load_eval_cases(settings.data_dir)
        self.product_map = index_by_id(self.products)
        self.reviews_by_product = self._group_reviews()
        self.documents = build_documents(self.products, self.reviews) + self.runtime_documents
        self._refresh_knowledge_base()
        self.reranker = Reranker()
        vector_result = self.vector_engine.rebuild(self.documents)
        return {
            "status": "rebuilt",
            "document_count": len(self.documents),
            "vector_store": vector_result,
        }

    def _load_runtime_documents(self) -> list[Document]:
        documents: list[Document] = []
        for item in self.runtime_data.list_runtime_documents():
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            documents.append(
                Document(
                    id=str(item.get("id") or f"external:{len(documents) + 1}"),
                    title=str(item.get("title") or "外部知识文档"),
                    text=text,
                    source=str(item.get("source") or "外部知识"),
                    product_id=str(item.get("product_id") or (self.products[0]["id"] if self.products else "")),
                    metadata=item.get("metadata") or {"kind": "external_knowledge", "runtime": True},
                )
            )
        return documents

    def import_knowledge(
        self,
        title: str,
        content: str,
        source: str = "外部知识",
        content_type: str = "text",
        product_id: str | None = None,
        job_id: str = "",
        version_id: str = "",
    ) -> dict[str, Any]:
        title = title.strip() or "外部知识文档"
        source = source.strip() or "外部知识"
        content_type = content_type.strip().lower() or "text"
        product_id = product_id or self.products[0]["id"]
        chunks = self._knowledge_chunks(content, content_type)
        if not chunks:
            raise ValueError("content is empty")
        base_index = len(self.runtime_documents) + 1
        imported: list[Document] = []
        created_at = datetime.now(timezone.utc).isoformat()
        version_id = version_id or f"kv-{created_at[:10].replace('-', '')}-{uuid4().hex[:6]}"
        for index, chunk in enumerate(chunks, start=base_index):
            imported.append(
                Document(
                    id=f"external:{index}",
                    title=title,
                    text=chunk,
                    source=source,
                    product_id=product_id,
                    metadata={
                        "kind": "external_knowledge",
                        "content_type": content_type,
                        "runtime": True,
                        "created_at": created_at,
                        "knowledge_version": version_id,
                        "job_id": job_id,
                    },
                )
            )
        self.runtime_documents.extend(imported)
        self.documents = build_documents(self.products, self.reviews) + self.runtime_documents
        self._refresh_knowledge_base()
        self.reranker = Reranker()
        vector_result = self.vector_engine.rebuild(self.documents)
        imported_payload = [
            {
                "id": document.id,
                "title": document.title,
                "source": document.source,
                "product_id": document.product_id,
                "text": document.text,
                "metadata": document.metadata,
            }
            for document in imported
        ]
        self.runtime_data.record_runtime_documents(imported_payload)
        version_record = {
            "version_id": version_id,
            "source": source,
            "title": title,
            "job_id": job_id,
            "document_count": len(imported),
            "created_at": created_at,
            "metadata": {
                "content_type": content_type,
                "product_id": product_id,
            }
        }
        self.knowledge_versions.insert(0, version_record)
        self.knowledge_versions = self.knowledge_versions[:50]
        self.runtime_data.record_knowledge_version(version_record)
        return {
            "status": "imported",
            "knowledge_version": version_id,
            "title": title,
            "source": source,
            "product_id": product_id,
            "imported_chunks": len(imported),
            "runtime_document_count": len(self.runtime_documents),
            "document_count": len(self.documents),
            "vector_store": vector_result,
            "documents": imported_payload,
        }

    def _current_knowledge_version(self) -> str:
        if self.knowledge_versions:
            return str(self.knowledge_versions[0].get("version_id") or "")
        runtime_versions = [
            str(document.metadata.get("knowledge_version") or "")
            for document in self.runtime_documents
            if document.metadata.get("knowledge_version")
        ]
        return runtime_versions[-1] if runtime_versions else "base"

    def _knowledge_chunks(self, content: str, content_type: str) -> list[str]:
        content = content.strip()
        if not content:
            return []
        if content_type == "json":
            try:
                parsed = json.loads(content)
                if isinstance(parsed, list):
                    raw_items = [json.dumps(item, ensure_ascii=False) for item in parsed]
                elif isinstance(parsed, dict):
                    raw_items = [
                        f"{key}: {json.dumps(value, ensure_ascii=False)}"
                        for key, value in parsed.items()
                    ]
                else:
                    raw_items = [str(parsed)]
                return self._split_text("\n".join(raw_items))
            except json.JSONDecodeError:
                return self._split_text(content)
        if content_type == "csv":
            try:
                reader = csv.DictReader(StringIO(content))
                rows = [
                    "，".join(f"{key}: {value}" for key, value in row.items() if value)
                    for row in reader
                ]
                return self._split_text("\n".join(row for row in rows if row))
            except csv.Error:
                return self._split_text(content)
        return self._split_text(content)

    @staticmethod
    def _split_text(content: str, max_chars: int = 520) -> list[str]:
        blocks = [block.strip() for block in re.split(r"\n{2,}|(?<=[。！？])", content) if block.strip()]
        chunks: list[str] = []
        current = ""
        for block in blocks:
            if current and len(current) + len(block) + 1 > max_chars:
                chunks.append(current)
                current = block
            else:
                current = f"{current}\n{block}".strip() if current else block
        if current:
            chunks.append(current)
        return chunks or [content[:max_chars]]

    def public_sources(self) -> dict[str, Any]:
        return {"sources": self.public_data.sources()}

    def tool_catalog(self) -> dict[str, Any]:
        return {
            "pattern": "mcp-style-tool-registry",
            "tool_framework": self.tools.langchain_status(),
            "tools": self.tools.list_tools(),
            "mcp_backend_tools": [
                {
                    "name": "get_runtime_status",
                    "purpose": "查看服务健康状态、模型配置、向量库和企业模式。",
                },
                {
                    "name": "get_mcp_capability_manifest",
                    "purpose": "查看 MCP 工具分组、风险等级和外部 Agent 推荐工作流。",
                },
                {
                    "name": "get_governance_snapshot",
                    "purpose": "汇总 RBAC、运行指标、审计、Trace 和异步任务。",
                },
                {
                    "name": "get_ops_metrics",
                    "purpose": "查看请求量、错误率、P95 延迟、AI 工作负载和组件状态。",
                },
                {
                    "name": "query_ops_traces",
                    "purpose": "按 request_id、session_id、trace_id 或状态查询请求链路。",
                },
                {
                    "name": "get_dashboard_summary",
                    "purpose": "查看商品、评论、检索、模型和企业运行摘要。",
                },
                {
                    "name": "list_retailmind_products",
                    "purpose": "查看当前知识库加载的商品列表。",
                },
                {
                    "name": "get_knowledge_summary",
                    "purpose": "查看知识切片和向量库状态。",
                },
                {
                    "name": "search_retailmind_knowledge",
                    "purpose": "运行混合检索并返回外部 Agent 可检查的证据列表。",
                },
                {
                    "name": "get_rag_eval_report",
                    "purpose": "查看 RAG 评估汇总和失败案例。",
                },
                {
                    "name": "run_rag_eval_case",
                    "purpose": "对单条问题执行 RAG 评估，返回答案、来源和质量指标。",
                },
                {
                    "name": "get_enterprise_audit",
                    "purpose": "查看企业审计事件。",
                },
                {
                    "name": "query_enterprise_audit",
                    "purpose": "按租户、用户、Action、状态或会话过滤持久化审计事件。",
                },
                {
                    "name": "get_business_systems",
                    "purpose": "查看订单、物流、CRM、退款、工单等业务系统模拟数据。",
                },
                {
                    "name": "query_order_tool",
                    "purpose": "通过 MCP 调用订单查询工具并记录工具日志。",
                },
                {
                    "name": "query_logistics_tool",
                    "purpose": "通过 MCP 调用物流查询工具并记录工具日志。",
                },
                {
                    "name": "apply_refund_tool",
                    "purpose": "通过 MCP 调用退款工具，支持 dry-run 防误操作。",
                },
                {
                    "name": "update_address_tool",
                    "purpose": "通过 MCP 调用地址修改工具，支持 dry-run 防误操作。",
                },
                {
                    "name": "create_service_ticket_tool",
                    "purpose": "通过 MCP 创建售后或投诉工单并记录工具日志。",
                },
                {
                    "name": "list_public_sources",
                    "purpose": "查看可连接的外部公开数据源。",
                },
                {
                    "name": "search_public_products",
                    "purpose": "通过外部公开数据源搜索商品。",
                },
                {
                    "name": "import_public_products",
                    "purpose": "导入外部公开商品数据并重建当前运行时索引。",
                },
                {
                    "name": "submit_public_product_import",
                    "purpose": "提交公开商品数据导入异步任务，便于外部 AgentOps 编排。",
                },
                {
                    "name": "get_tool_execution_logs",
                    "purpose": "查看 Agent 工具执行日志，支持按会话过滤。",
                },
                {
                    "name": "get_session_trace",
                    "purpose": "查看会话消息、Agent 路由、工具调用和可审计 ReAct 步骤。",
                },
                {
                    "name": "build_agentops_report",
                    "purpose": "按 session/request/trace 汇总指标、审计、工具日志和会话链路。",
                },
                {
                    "name": "import_runtime_knowledge",
                    "purpose": "导入 txt/md/json/csv 外部知识并重建运行时索引。",
                },
                {
                    "name": "submit_runtime_knowledge_import",
                    "purpose": "提交外部知识导入异步任务并生成知识版本。",
                },
                {
                    "name": "submit_index_rebuild_job",
                    "purpose": "提交索引重建异步任务。",
                },
                {
                    "name": "list_async_jobs",
                    "purpose": "查看知识导入、公开数据导入和索引重建任务。",
                },
            ],
            "tickets": self.tools.list_tickets(),
            "tool_stats": self.tools.tool_stats(),
            "recent_tool_logs": self.tools.list_tool_logs(limit=10),
        }

    def business_systems(self) -> dict[str, Any]:
        catalog = self.tools.business_catalog()
        catalog["tickets"] = self.tools.list_tickets()
        catalog["tool_stats"] = self.tools.tool_stats()
        return catalog

    def tickets(self) -> dict[str, Any]:
        tickets = self.tools.list_tickets()
        return {"count": len(tickets), "tickets": tickets}

    def tool_logs(self, limit: int = 80, session_id: str | None = None) -> dict[str, Any]:
        logs = self.tools.list_tool_logs(limit=limit, session_id=session_id)
        return {"count": len(logs), "logs": logs, "stats": self.tools.tool_stats()}

    def session_trace(self, session_id: str) -> dict[str, Any]:
        summary = self.conversations.summary(session_id)
        interactions = []
        for message in summary.get("history", []):
            metadata = message.get("metadata") or {}
            supervisor = metadata.get("supervisor")
            if supervisor:
                interactions.append(
                    {
                        "created_at": message.get("created_at"),
                        "intent": metadata.get("intent"),
                        "agent": metadata.get("agent"),
                        "metrics": metadata.get("metrics"),
                        "answer": message.get("content"),
                        "supervisor": supervisor,
                    }
                )
        return {
            **summary,
            "interactions": interactions,
            "tool_logs": self.tools.list_tool_logs(limit=80, session_id=session_id),
        }

    def search_public_products(
        self,
        query: str,
        source_id: str = "open_food_facts",
        limit: int = 8,
    ) -> dict[str, Any]:
        return self.public_data.search_products(source_id, query, limit=limit)

    def import_public_products(
        self,
        query: str,
        source_id: str = "open_food_facts",
        limit: int = 6,
    ) -> dict[str, Any]:
        result = self.search_public_products(query, source_id=source_id, limit=limit)
        imported = 0
        skipped = 0
        for product in result["products"]:
            product_id = product["id"]
            if product_id in self.product_map:
                skipped += 1
                continue
            self.products.append(product)
            imported += 1
        self.product_map = index_by_id(self.products)
        self.reviews_by_product = self._group_reviews()
        self.documents = build_documents(self.products, self.reviews) + self.runtime_documents
        self._refresh_knowledge_base()
        self.reranker = Reranker()
        vector_result = self.vector_engine.rebuild(self.documents)
        return {
            "source": result["source"],
            "query": query,
            "imported": imported,
            "skipped": skipped,
            "total_products": len(self.products),
            "document_count": len(self.documents),
            "vector_store": vector_result,
            "products": result["products"],
        }

    def retrieve(
        self, query: str, top_k: int = 6, product_id: str | None = None
    ) -> list[dict[str, Any]]:
        candidate_k = max(top_k * 4, 20)
        keyword_hits, vector_hits = self.knowledge_base.retrieve_candidates(
            query,
            top_k=candidate_k,
            product_id=product_id,
        )
        merged = self._merge_retrieval(keyword_hits, vector_hits, candidate_k)
        return self.reranker.rerank(query, merged, top_k)

    def session(self, session_id: str) -> dict[str, Any]:
        return self.conversations.summary(session_id)

    def rag_report(self, cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        cases = cases or self.eval_cases
        results = []
        for case in cases:
            query = case["query"]
            product_id = case.get("product_id")
            answer = self.ask(query, product_id=product_id, persist=False)
            metrics = evaluate_case(
                query=query,
                answer=answer["answer"],
                sources=answer["sources"],
                expected_product_id=case.get("expected_product_id"),
                required_keywords=case.get("required_keywords", []),
            )
            results.append(
                {
                    "id": case.get("id", query),
                    "query": query,
                    "answer": answer["answer"],
                    "metrics": metrics,
                    "sources": answer["sources"][:3],
                }
            )
        total = len(results) or 1
        expected_hits = [
            result["metrics"]["expected_product_hit"]
            for result in results
            if result["metrics"]["expected_product_hit"] is not None
        ]
        return {
            "case_count": len(results),
            "expected_product_hit_rate": (
                round(sum(1 for hit in expected_hits if hit) / len(expected_hits), 4)
                if expected_hits
                else None
            ),
            "avg_query_coverage": round(
                sum(result["metrics"]["query_coverage"] for result in results) / total, 4
            ),
            "avg_answer_groundedness": round(
                sum(result["metrics"]["answer_groundedness"] for result in results) / total, 4
            ),
            "results": results,
        }

    def recommend(self, query: str) -> dict[str, Any]:
        scored: dict[str, float] = defaultdict(float)
        evidence_by_product: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for hit in self.retrieve(query, top_k=12):
            scored[hit["product_id"]] += hit["score"]
            if len(evidence_by_product[hit["product_id"]]) < 3:
                evidence_by_product[hit["product_id"]].append(hit)
        results = []
        for product_id, score in sorted(scored.items(), key=lambda item: item[1], reverse=True)[:4]:
            product = self.product_map[product_id]
            insights = self.product_insights(product_id)
            reasons = [item["text"] for item in evidence_by_product[product_id]]
            results.append(
                {
                    "product": product,
                    "score": round(score, 4),
                    "reasons": reasons,
                    "average_rating": insights["average_rating"],
                    "top_aspects": insights["top_aspects"][:3],
                }
            )
        return {"query": query, "results": results}

    def graph(self, product_id: str | None = None) -> dict[str, Any]:
        products = [self.product_map[product_id]] if product_id else self.products
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []

        def add_node(node_id: str, label: str, kind: str) -> None:
            nodes.setdefault(node_id, {"id": node_id, "label": label, "kind": kind})

        for product in products:
            product_node = product["id"]
            add_node(product_node, product["name"], "product")
            brand_node = f"brand:{product['brand']}"
            category_node = f"category:{product['category']}"
            add_node(brand_node, product["brand"], "brand")
            add_node(category_node, product["category"], "category")
            edges.append({"source": product_node, "target": brand_node, "label": "品牌"})
            edges.append({"source": product_node, "target": category_node, "label": "品类"})
            for feature in product["features"]:
                feature_node = f"feature:{feature}"
                add_node(feature_node, feature, "feature")
                edges.append({"source": product_node, "target": feature_node, "label": "卖点"})
            for review in self.reviews_by_product.get(product["id"], []):
                for aspect in extract_aspects(review["text"], review["rating"]):
                    aspect_node = f"aspect:{aspect['aspect']}"
                    add_node(aspect_node, aspect["aspect"], "aspect")
                    edges.append(
                        {
                            "source": product_node,
                            "target": aspect_node,
                            "label": aspect["polarity"],
                        }
                    )
        return {"nodes": list(nodes.values()), "edges": edges}

    def _group_reviews(self) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for review in self.reviews:
            grouped[review["product_id"]].append(review)
        return grouped

    def _refresh_knowledge_base(self) -> None:
        self.search_engine = HybridSearchEngine(self.documents)
        self.vector_engine = VectorSearchEngine(self.documents)
        self.knowledge_base = LangChainKnowledgeBase(
            self.documents,
            self.search_engine,
            self.vector_engine,
        )

    @staticmethod
    def _effective_product_scope(
        message: str, intent: dict[str, Any], product_id: str | None
    ) -> str | None:
        if not product_id:
            return None
        intent_name = intent.get("intent")
        if intent_name not in {"recommendation", "search", "comparison", "market_trend"}:
            return product_id
        normalized = normalize_text(message)
        scoped_markers = [
            "这款",
            "这个",
            "这件",
            "这台",
            "该商品",
            "当前商品",
            "它",
            "这个商品",
            "这款商品",
        ]
        return product_id if any(marker in normalized for marker in scoped_markers) else None

    @staticmethod
    def _merge_retrieval(
        keyword_hits: list[dict[str, Any]],
        vector_hits: list[dict[str, Any]],
        top_k: int,
    ) -> list[dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}

        def add_hits(hits: list[dict[str, Any]], weight: float, retriever: str) -> None:
            if not hits:
                return
            max_score = max(float(hit["score"]) for hit in hits) or 1.0
            for hit in hits:
                normalized = float(hit["score"]) / max_score
                existing = merged.setdefault(
                    hit["id"],
                    {
                        **hit,
                        "score": 0.0,
                        "retrievers": [],
                        "raw_scores": {},
                    },
                )
                existing["score"] += normalized * weight
                existing["retrievers"].append(retriever)
                existing["raw_scores"][retriever] = hit["score"]

        add_hits(keyword_hits, 0.68, "bm25")
        add_hits(vector_hits, 0.32, "vector")
        results = list(merged.values())
        for result in results:
            result["score"] = round(result["score"], 4)
            result["retrievers"] = sorted(set(result["retrievers"]))
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]

    @staticmethod
    def _should_use_multi_task(intent: dict[str, Any]) -> bool:
        return bool(intent.get("secondary_intents")) or bool(intent.get("needs_clarification"))

    def _execute_multi_intent_plan(
        self,
        message: str,
        intent: dict[str, Any],
        product_id: str | None,
        effective_product_id: str | None,
        order_id: str | None,
        session_id: str,
        history: list[dict[str, Any]],
        trace: TraceSession,
    ) -> dict[str, Any]:
        task_plan = self._build_task_plan(intent)
        if intent.get("needs_clarification"):
            return {
                "answer": self._clarification_answer(task_plan),
                "context": [],
                "business_calls": [],
                "task_plan": [
                    {**task, "status": "waiting_for_clarification"} for task in task_plan
                ],
                "task_results": [
                    {
                        "task_id": task["task_id"],
                        "intent": task["intent"],
                        "label": task["label"],
                        "agent": task["agent"]["name"],
                        "status": "waiting_for_clarification",
                        "answer": "该任务涉及业务状态变更，需用户先确认处理顺序。",
                        "source_count": 0,
                        "tool_call_count": 0,
                    }
                    for task in task_plan
                ],
            }

        task_results: list[dict[str, Any]] = []
        contexts: list[dict[str, Any]] = []
        business_calls: list[Any] = []
        for task in task_plan:
            task_intent = self._task_intent(intent, task["intent"])
            started = perf_counter()
            task_answer, task_context, task_calls, generator = self._execute_task(
                message=message,
                task_intent=task_intent,
                product_id=product_id,
                effective_product_id=effective_product_id,
                order_id=order_id,
                session_id=session_id,
                history=history,
                trace=trace,
            )
            trace.record(
                f"supervisor.task.{task['intent']}",
                started,
                task_id=task["task_id"],
                agent=task["agent"]["name"],
                source_count=len(task_context),
                tool_call_count=len(task_calls),
                generator=generator,
            )
            task.update({"status": "success", "source_count": len(task_context)})
            contexts.extend(task_context)
            business_calls.extend(task_calls)
            task_results.append(
                {
                    "task_id": task["task_id"],
                    "intent": task["intent"],
                    "label": task["label"],
                    "agent": task["agent"]["name"],
                    "status": "success",
                    "answer": task_answer,
                    "source_count": len(task_context),
                    "tool_call_count": len(task_calls),
                    "generator": generator,
                }
            )

        return {
            "answer": self._synthesize_multi_task_answer(task_results),
            "context": self._dedupe_contexts(contexts, limit=8),
            "business_calls": self._dedupe_tool_calls(business_calls),
            "task_plan": task_plan,
            "task_results": task_results,
        }

    def _build_task_plan(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        ordered_intents: list[str] = []
        primary = str(intent.get("primary_intent") or intent.get("intent") or "qa")
        ordered_intents.append(primary)
        for name in intent.get("secondary_intents", []):
            intent_name = str(name)
            if intent_name not in ordered_intents:
                ordered_intents.append(intent_name)

        task_plan: list[dict[str, Any]] = []
        for index, intent_name in enumerate(ordered_intents[:5], start=1):
            task_intent = self._task_intent(intent, intent_name)
            route = self.agent_router.route(task_intent)
            config = INTENT_CONFIGS.get(intent_name, INTENT_CONFIGS.get("qa", {}))
            task_plan.append(
                {
                    "task_id": f"task-{index}",
                    "intent": intent_name,
                    "label": str(config.get("label") or task_intent.get("label") or intent_name),
                    "agent": asdict(route),
                    "source": "primary" if index == 1 else "secondary",
                    "requires_tool": bool(config.get("tool_required")),
                    "status": "pending",
                }
            )
        return task_plan

    @staticmethod
    def _task_intent(base_intent: dict[str, Any], intent_name: str) -> dict[str, Any]:
        config = INTENT_CONFIGS.get(intent_name, INTENT_CONFIGS.get("qa", {}))
        task_intent = dict(base_intent)
        task_intent.update(
            {
                "intent": intent_name,
                "primary_intent": intent_name,
                "secondary_intents": [],
                "label": str(config.get("label") or base_intent.get("label") or intent_name),
                "requires_tool": bool(config.get("tool_required")),
                "needs_clarification": False,
                "agent_hint": str(
                    config.get("agent_hint") or base_intent.get("agent_hint") or "qa_agent"
                ),
            }
        )
        return task_intent

    def _execute_task(
        self,
        message: str,
        task_intent: dict[str, Any],
        product_id: str | None,
        effective_product_id: str | None,
        order_id: str | None,
        session_id: str,
        history: list[dict[str, Any]],
        trace: TraceSession,
    ) -> tuple[str, list[dict[str, Any]], list[Any], str]:
        intent_name = task_intent.get("intent", "qa")
        if intent_name == "system":
            return self._system_answer(), [], [], "system-status"

        if intent_name == "market_trend":
            context = self.retrieve(message, top_k=6, product_id=effective_product_id)
            return self._market_trend_answer(context), context, [], "trend-boundary-answer"

        context = self.retrieve(message, top_k=6, product_id=effective_product_id)
        if not context and effective_product_id:
            context = self.retrieve(message, top_k=6)

        business_calls: list[Any] = []
        if bool(task_intent.get("requires_tool")):
            business_calls = self._business_tool_calls(
                intent=task_intent,
                message=message,
                order_id=order_id,
                session_id=session_id,
                product_id=product_id or effective_product_id,
                trace=trace,
                execute_write_actions=self._allows_write_action(intent_name, message),
            )

        focused_product = self._focused_product(context, effective_product_id)
        structured_answer = (
            self._direct_product_answer(message, task_intent, focused_product, context)
            if focused_product
            else None
        )
        if structured_answer:
            return structured_answer, context, business_calls, "structured-product-answer"
        if intent_name in {"order", "logistics", "refund", "address"} and business_calls:
            return self._business_answer("", business_calls, task_intent), context, business_calls, "business-tools"
        if intent_name == "after_sale" and business_calls:
            base_answer = (
                self._after_sale_answer(context)
                if context
                else "这是售后/投诉类问题，已进入客服处理链路。"
            )
            return (
                self._business_answer(base_answer, business_calls, task_intent),
                context,
                business_calls,
                "business-tools",
            )

        llm_answer = self.llm.complete(
            build_grounded_messages(message, task_intent["label"], context, history)
        )
        if llm_answer:
            return llm_answer, context, business_calls, "llm"
        return (
            self._offline_answer(message, task_intent, context, effective_product_id),
            context,
            business_calls,
            "offline-baseline",
        )

    @staticmethod
    def _dedupe_contexts(contexts: list[dict[str, Any]], limit: int = 8) -> list[dict[str, Any]]:
        seen: set[str] = set()
        deduped: list[dict[str, Any]] = []
        for item in contexts:
            doc_id = str(item.get("id") or item.get("text") or len(deduped))
            if doc_id in seen:
                continue
            seen.add(doc_id)
            deduped.append(item)
            if len(deduped) >= limit:
                break
        return deduped

    @staticmethod
    def _dedupe_tool_calls(calls: list[Any]) -> list[Any]:
        seen: set[str] = set()
        deduped: list[Any] = []
        for call in calls:
            key = json.dumps(
                {"name": getattr(call, "name", ""), "input": getattr(call, "input", {})},
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(call)
        return deduped

    @staticmethod
    def _clarification_answer(task_plan: list[dict[str, Any]]) -> str:
        labels = "、".join(task["label"] for task in task_plan)
        options = "\n".join(
            f"{index}. 先处理{task['label']}" for index, task in enumerate(task_plan, start=1)
        )
        return (
            f"我识别到你同时提出了多个会影响业务状态的请求：{labels}。\n"
            "这些操作可能改变订单、退款或收货信息，需要先确认处理顺序。\n\n"
            f"请选择：\n{options}"
        )

    @staticmethod
    def _synthesize_multi_task_answer(task_results: list[dict[str, Any]]) -> str:
        if not task_results:
            return "我识别到多个诉求，但当前没有可执行的子任务。请补充你希望优先处理的问题。"
        lines = [f"我把你的问题拆成 {len(task_results)} 个步骤处理："]
        for index, result in enumerate(task_results, start=1):
            answer = str(result.get("answer") or "").strip()
            if not answer:
                answer = "该步骤没有生成可用结果。"
            lines.append(f"\n{index}. {result.get('label', result.get('intent'))}\n{answer}")
        return "\n".join(lines)

    def _offline_answer(
        self,
        message: str,
        intent: dict[str, Any],
        context: list[dict[str, Any]],
        product_id: str | None,
    ) -> str:
        if not context:
            return "我没有在当前商品库中找到足够证据。可以换一种问法，或先补充商品资料、FAQ 和用户评论。"

        if intent["intent"] == "copywriting":
            return self._copywriting_answer(context)
        if intent["intent"] == "after_sale":
            return self._after_sale_answer(context)
        if intent["intent"] == "review_insight":
            focused = self._focused_product(context, product_id)
            if focused:
                return self._review_insight_answer(focused)
        if intent["intent"] in {"recommendation", "search", "comparison"} and not product_id:
            recommendation = self.recommend(message)
            return self._recommendation_answer(recommendation["results"])

        focused = self._focused_product(context, product_id)
        if focused:
            direct_answer = self._direct_product_answer(message, intent, focused, context)
            if direct_answer:
                return direct_answer

        grouped_sources = []
        for index, item in enumerate(context[:4], start=1):
            grouped_sources.append(f"{index}. {item['source']}：{item['text']}")
        product_name = focused["name"] if focused else "相关商品"
        return (
            f"根据当前知识库，{product_name} 可以这样判断：\n"
            f"{self._make_conclusion(intent, context)}\n\n"
            f"证据摘要：\n" + "\n".join(grouped_sources)
        )

    def _focused_product(
        self, context: list[dict[str, Any]], product_id: str | None
    ) -> dict[str, Any] | None:
        if product_id and product_id in self.product_map:
            return self.product_map[product_id]
        if context:
            return self.product_map.get(context[0]["product_id"])
        return None

    def _direct_product_answer(
        self,
        message: str,
        intent: dict[str, Any],
        product: dict[str, Any],
        context: list[dict[str, Any]],
    ) -> str | None:
        normalized = normalize_text(message)
        intent_name = intent.get("intent", "qa")
        if intent_name == "price" or any(word in normalized for word in ["多少钱", "价格", "售价", "多少元"]):
            return self._price_answer(product)
        if any(word in normalized for word in ["优缺点", "优点", "缺点", "风险", "值不值得"]):
            return self._pros_cons_answer(product, context)
        if "适合" in normalized or "学生" in normalized or "通勤" in normalized:
            return self._fit_answer(product, message, context)
        return None

    @staticmethod
    def _price_answer(product: dict[str, Any]) -> str:
        price = product.get("price")
        if isinstance(price, (int, float)) and price > 0:
            return (
                f"{product['name']} 当前知识库标价是 {price:g} 元。\n"
                f"这款定位是 {product.get('category', '当前品类')}，核心卖点是"
                f"{'、'.join(product.get('features', [])[:3])}。如果你主要用于通勤或上课，"
                "可以再结合降噪、续航和佩戴舒适度判断是否值得。"
            )
        return f"{product['name']} 当前来自公开数据源，知识库里没有可靠售价。"

    def _fit_answer(
        self, product: dict[str, Any], message: str, context: list[dict[str, Any]]
    ) -> str:
        normalized = normalize_text(message)
        target = "学生通勤" if ("学生" in normalized or "通勤" in normalized) else "你的使用场景"
        audience = "、".join(product.get("audience", [])[:3])
        features = "、".join(product.get("features", [])[:4])
        positives, risks = self._review_points(product["id"])
        answer = [
            f"适合。{product['name']} 对{target}是比较匹配的。",
            f"原因是它的目标人群包含 {audience}，主要卖点是 {features}。",
        ]
        if positives:
            answer.append(f"从评论看，正向反馈集中在：{'；'.join(positives[:2])}。")
        if risks:
            answer.append(f"需要注意：{'；'.join(risks[:2])}。")
        else:
            answer.append("如果你没有专业运动或极端环境需求，风险点不算突出。")
        answer.append("结论：学生日常通勤可以优先考虑；如果你特别在意人声降噪或稳定性，建议再对比同价位竞品。")
        return "\n".join(answer)

    def _pros_cons_answer(self, product: dict[str, Any], context: list[dict[str, Any]]) -> str:
        positives, risks = self._review_points(product["id"])
        feature_points = product.get("features", [])[:4]
        pros = positives[:2] or feature_points[:2]
        cons = risks[:3]
        if not cons:
            cons = ["当前负面证据较少，建议重点核对是否符合你的具体场景。"]
        return (
            f"{product['name']} 的主要优点和风险可以这样看：\n\n"
            f"优点：\n"
            f"1. {'；'.join(pros)}。\n"
            f"2. 商品卖点包括 {'、'.join(feature_points)}，更偏日常通勤和轻运动场景。\n\n"
            f"风险：\n"
            f"1. {'；'.join(cons)}。\n"
            f"2. FAQ 明确不建议游泳或长时间暴雨环境使用。\n\n"
            "建议：如果你重视通勤降噪、轻便佩戴和续航，它是合适候选；如果你特别在意人声降噪或连接稳定性，建议谨慎。"
        )

    def _review_insight_answer(self, product: dict[str, Any]) -> str:
        insights = self.product_insights(product["id"])
        aspects = insights.get("top_aspects", [])[:4]
        pros = insights.get("pros", [])[:2]
        cons = insights.get("cons", [])[:2]
        aspect_text = "、".join(
            f"{item['aspect']}({item['total']}条)"
            for item in aspects
        ) or "暂无明显高频方面"
        lines = [
            f"{product['name']} 的评论口碑可以这样看：",
            f"整体评分均值约 {insights.get('average_rating', 0)}，高频关注点包括 {aspect_text}。",
        ]
        if pros:
            lines.append(f"正向反馈：{'；'.join(pros)}。")
        if cons:
            lines.append(f"需要注意的差评/风险：{'；'.join(cons)}。")
        if not cons:
            lines.append("当前负面评论证据较少，但仍建议结合你的具体使用场景判断。")
        lines.append("结论：评论洞察只能代表当前知识库样本，不能替代实时全量口碑统计。")
        return "\n".join(lines)

    def _review_points(self, product_id: str) -> tuple[list[str], list[str]]:
        reviews = self.reviews_by_product.get(product_id, [])
        positives: list[str] = []
        risks: list[str] = []
        for review in reviews:
            text = str(review.get("text", ""))
            rating = int(review.get("rating", 0) or 0)
            if rating >= 4 and len(positives) < 4:
                positives.append(text.rstrip("。"))
            if rating <= 3 and len(risks) < 4:
                risks.append(text.rstrip("。"))
        return positives, risks

    def _make_conclusion(self, intent: dict[str, Any], context: list[dict[str, Any]]) -> str:
        joined = " ".join(item["text"] for item in context[:3])
        if intent["intent"] == "after_sale":
            return "这个问题更像售后或体验异常，建议优先核对商品状态、固件/重置步骤，再结合客服处理记录判断。"
        if intent["intent"] == "review_insight":
            return "这个问题需要结合用户评论、评分和方面级观点判断，结论应以当前评论样本为边界。"
        if "适合" in joined or intent["intent"] == "recommendation":
            return "如果你的需求和证据中的适用人群、卖点一致，可以作为优先候选；如果涉及高强度或专业场景，需要再看负面评论。"
        if intent["intent"] == "logistics":
            return "当前证据中主要能看到用户对物流和包装的反馈，不能替代实时物流状态查询。"
        return "证据主要来自商品资料、FAQ 和用户评论，结论应以这些来源共同支持的内容为准。"

    def _recommendation_answer(self, results: list[dict[str, Any]]) -> str:
        if not results:
            return "当前商品库里没有匹配度足够高的商品。"
        lines = ["我会优先推荐这些商品："]
        for index, item in enumerate(results[:3], start=1):
            product = item["product"]
            reason = item["reasons"][0] if item["reasons"] else "与需求的语义匹配度较高。"
            lines.append(
                f"{index}. {product['name']}：价格 {product['price']} 元，评分均值 {item['average_rating']}。理由：{reason}"
            )
        return "\n".join(lines)

    def _system_answer(self) -> str:
        llm_status = self.llm.status()
        if llm_status.configured:
            model_line = (
                f"当前已接入 {llm_status.provider} 的 OpenAI-compatible 接口，"
                f"模型配置为 {llm_status.model}。"
            )
        else:
            model_line = (
                "当前没有配置真实大模型 API Key，系统正在使用本地 baseline 生成可演示回答；"
                "配置 RETAILMIND_LLM_API_KEY 后会切换到 OpenAI-compatible 大模型接口。"
            )
        return (
            "我是 RetailMind 电商智能工作台里的 AI 助手，不是商品知识库里的某个商品。"
            f"{model_line}我可以处理商品问答、语义推荐、评论洞察、售后风险、营销文案和 RAG 评估等任务。"
        )

    def _market_trend_answer(self, context: list[dict[str, Any]]) -> str:
        if not context:
            return (
                "当前知识库没有实时销量、成交额或榜单数据，所以我不能直接判断“最近卖得最火”。"
                "可以接入订单、点击、加购或公开榜单数据后再做热销排行；在现有商品资料和评论范围内，"
                "我可以按匹配度和口碑给出候选推荐。"
            )
        scored: dict[str, float] = defaultdict(float)
        evidence_by_product: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in context:
            product_id = item["product_id"]
            scored[product_id] += float(item.get("score", 0.0))
            if len(evidence_by_product[product_id]) < 2:
                evidence_by_product[product_id].append(item)
        top_product_id = max(scored, key=scored.get)
        product = self.product_map.get(top_product_id)
        if not product:
            return "当前知识库没有足够商品信息，无法给出可解释推荐。"
        insights = self.product_insights(top_product_id)
        evidence = "\n".join(
            f"{index}. {item['source']}：{item['text']}"
            for index, item in enumerate(evidence_by_product[top_product_id], start=1)
        )
        return (
            "当前知识库没有实时销量、成交额或平台热榜数据，所以不能把它称为“最近最火”。"
            f"如果只基于现有商品资料、FAQ 和评论证据，我会优先推荐 {product['name']}："
            f"价格 {product['price']} 元，评论均分 {insights['average_rating']}，"
            f"核心卖点包括{'、'.join(product['features'][:3])}。\n\n"
            f"可解释依据：\n{evidence}\n\n"
            "如果要真正回答“最近卖得最火”，建议接入订单销量、点击/加购、搜索热度或平台榜单数据，"
            "再按时间窗口做热度排序。"
        )

    def _copywriting_answer(self, context: list[dict[str, Any]]) -> str:
        product = self.product_map[context[0]["product_id"]]
        features = "、".join(product["features"][:3])
        proof = context[0]["text"]
        return (
            f"标题：{product['name']}，把高频需求做成日常省心体验\n"
            f"短文案：主打 {features}，适合{product['audience'][0]}。"
            f"用户证据显示：{proof}。建议文案保留事实边界，避免夸大未验证能力。"
        )

    def _after_sale_answer(self, context: list[dict[str, Any]]) -> str:
        evidence = "\n".join(
            f"{index}. {item['source']}：{item['text']}" for index, item in enumerate(context[:4], start=1)
        )
        return (
            "这是售后/体验异常类问题，建议先复现问题并收集订单、设备状态和操作记录；"
            "如果涉及断连、固件或配件异常，优先尝试重置/升级，再转人工客服处理。\n\n"
            f"相关证据：\n{evidence}"
        )

    def _business_tool_calls(
        self,
        intent: dict[str, Any],
        message: str,
        order_id: str | None,
        session_id: str,
        product_id: str | None,
        trace: TraceSession,
        execute_write_actions: bool = True,
    ) -> list[Any]:
        intent_name = intent.get("intent", "qa")
        resolved_order_id = self._resolve_order_id(message, order_id)
        calls: list[Any] = []
        if intent_name in {"order", "logistics", "refund", "address", "after_sale"}:
            started = perf_counter()
            order_call = self.tools.invoke_langchain_tool("order_query", order_id=resolved_order_id)
            trace.record("tool.order_query", started, order_id=resolved_order_id, status=order_call.status)
            calls.append(order_call)
        if intent_name == "logistics":
            started = perf_counter()
            call = self.tools.invoke_langchain_tool("logistics_query", order_id=resolved_order_id)
            trace.record("tool.logistics_query", started, order_id=resolved_order_id, status=call.status)
            calls.append(call)
        if intent_name == "refund" and execute_write_actions:
            started = perf_counter()
            call = self.tools.invoke_langchain_tool(
                "refund_apply",
                order_id=resolved_order_id,
                reason=message,
            )
            trace.record("tool.refund_apply", started, order_id=resolved_order_id, status=call.status)
            calls.append(call)
        if intent_name == "address" and execute_write_actions:
            started = perf_counter()
            call = self.tools.invoke_langchain_tool(
                "address_update",
                order_id=resolved_order_id,
                new_address=None,
            )
            trace.record("tool.address_update", started, order_id=resolved_order_id, status=call.status)
            calls.append(call)
        if intent_name in {"order", "after_sale"}:
            started = perf_counter()
            call = self.tools.invoke_langchain_tool("crm_profile", user_id="U10086")
            trace.record("tool.crm_profile", started, user_id="U10086", status=call.status)
            calls.append(call)
        if intent_name == "after_sale" and product_id and execute_write_actions:
            started = perf_counter()
            call = self.tools.invoke_langchain_tool(
                "ticket_create",
                query=message,
                reason="after_sale_case",
                session_id=session_id,
                product_id=product_id,
            )
            trace.record("tool.ticket_create", started, ticket_id=call.output["ticket_id"])
            calls.append(call)
        return calls

    @staticmethod
    def _resolve_order_id(message: str, order_id: str | None) -> str:
        if order_id:
            return order_id
        match = re.search(r"RM\d{10,}", message)
        return match.group(0) if match else "RM202605060001"

    @staticmethod
    def _allows_write_action(intent_name: str, message: str) -> bool:
        normalized = normalize_text(message)
        if intent_name == "refund":
            return any(
                marker in normalized
                for marker in [
                    "我要退款",
                    "申请退款",
                    "帮我退款",
                    "提交退款",
                    "发起退款",
                    "仅退款",
                    "退货退款",
                    "退钱",
                ]
            )
        if intent_name == "address":
            return any(
                marker in normalized
                for marker in [
                    "帮我改地址",
                    "改收货地址",
                    "修改收货地址",
                    "地址填错",
                    "换地址",
                    "改地址",
                    "修改地址",
                ]
            )
        if intent_name == "after_sale":
            return any(
                marker in normalized
                for marker in [
                    "投诉",
                    "转人工",
                    "人工客服",
                    "创建工单",
                    "申请售后",
                    "我要售后",
                    "报修",
                    "维修",
                ]
            )
        return True

    @staticmethod
    def _business_answer(answer: str, calls: list[Any], intent: dict[str, Any]) -> str:
        call_map = {call.name: call.output for call in calls}
        intent_name = intent.get("intent", "qa")
        if intent_name == "order" and "order_query" in call_map:
            order = call_map["order_query"]
            if order.get("status") == "not_found":
                return f"没有查询到订单 {order.get('order_id')}，请确认订单号是否正确。"
            return (
                f"已查询到订单 {order['order_id']}：商品为 {order['product_name']}，"
                f"当前状态 {order['status']}，实付 {order['paid_amount']} 元，"
                f"售后窗口截至 {order['after_sale_window']}。"
            )
        if intent_name == "logistics" and "logistics_query" in call_map:
            logistics = call_map["logistics_query"]
            if logistics.get("status") == "not_found":
                return f"没有查询到订单 {logistics.get('order_id')} 的物流信息。"
            return (
                f"物流状态：{logistics['latest_event']}。承运商 {logistics['carrier']}，"
                f"运单号 {logistics['tracking_no']}。\n\n轨迹：\n"
                + "\n".join(f"- {item}" for item in logistics.get("timeline", []))
            )
        if intent_name == "refund" and "refund_apply" in call_map:
            refund = call_map["refund_apply"]
            if refund.get("status") == "not_found":
                return f"没有查询到订单 {refund.get('order_id')}，暂不能提交退款。"
            return (
                f"已提交退款申请 {refund['refund_id']}，金额 {refund['amount']} 元，"
                "后续会进入商家/平台审核流程。"
            )
        if intent_name == "refund" and "order_query" in call_map:
            order = call_map["order_query"]
            if order.get("status") == "not_found":
                return f"没有查询到订单 {order.get('order_id')}，暂不能判断退款条件。"
            return (
                f"订单 {order['order_id']} 当前状态为 {order['status']}，"
                f"售后窗口截至 {order['after_sale_window']}。"
                "如果商品存在质量问题或符合平台规则，可以继续发起退款/售后申请；"
                "如果你确认要提交退款，请明确回复“我要退款”。"
            )
        if intent_name == "address" and "address_update" in call_map:
            event = call_map["address_update"]
            if event.get("status") == "not_found":
                return f"没有查询到订单 {event.get('order_id')}，暂不能修改地址。"
            return (
                f"当前订单地址为：{event['old_address']}。\n"
                "如果需要修改地址，请补充新的完整收货地址；涉及已发货订单时还需要物流侧确认。"
            )
        if intent_name == "address" and "order_query" in call_map:
            order = call_map["order_query"]
            if order.get("status") == "not_found":
                return f"没有查询到订单 {order.get('order_id')}，暂不能判断是否可改地址。"
            return (
                f"订单 {order['order_id']} 当前状态为 {order['status']}。"
                "如果订单尚未进入不可拦截的配送阶段，可以尝试修改地址；"
                "如果要继续修改，请明确回复新的完整收货地址。"
            )
        if intent_name == "after_sale" and "ticket_create" in call_map:
            ticket = call_map["ticket_create"]
            return (
                f"{answer}\n\n已调用工单系统创建售后跟进单：{ticket['ticket_id']}，"
                "客服可继续关联订单、用户画像和处理记录。"
            )
        if intent_name == "after_sale" and "order_query" in call_map:
            order = call_map["order_query"]
            detail = (
                f"订单 {order['order_id']} 当前状态为 {order['status']}，售后窗口截至 {order['after_sale_window']}。"
                if order.get("status") != "not_found"
                else f"没有查询到订单 {order.get('order_id')}。"
            )
            return (
                f"{answer}\n\n{detail}"
                "如果你需要我继续创建售后工单或转人工，请明确说明“申请售后”或“转人工”。"
            )
        return answer
