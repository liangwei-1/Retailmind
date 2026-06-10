from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable

from .search import Document

try:  # LangChain is an optional runtime dependency in lightweight demo mode.
    from langchain_core.documents import Document as LangChainDocument
    from langchain_core.tools import StructuredTool
except Exception:  # noqa: BLE001
    LangChainDocument = None  # type: ignore[assignment]
    StructuredTool = None  # type: ignore[assignment]


def langchain_available() -> bool:
    return LangChainDocument is not None and StructuredTool is not None


def to_langchain_document(document: Document) -> Any:
    if LangChainDocument is None:
        return {
            "page_content": f"{document.title}\n{document.text}",
            "metadata": document_metadata(document),
        }
    return LangChainDocument(
        page_content=f"{document.title}\n{document.text}",
        metadata=document_metadata(document),
    )


def hit_to_langchain_document(hit: dict[str, Any]) -> Any:
    metadata = {
        "id": hit["id"],
        "title": hit["title"],
        "source": hit["source"],
        "product_id": hit["product_id"],
        "score": hit.get("score", 0.0),
        **hit.get("metadata", {}),
    }
    if "retriever" in hit:
        metadata["retriever"] = hit["retriever"]
    if "retrievers" in hit:
        metadata["retrievers"] = hit["retrievers"]
    if "raw_scores" in hit:
        metadata["raw_scores"] = hit["raw_scores"]
    if LangChainDocument is None:
        return {"page_content": hit["text"], "metadata": metadata}
    return LangChainDocument(page_content=hit["text"], metadata=metadata)


def langchain_document_to_hit(document: Any) -> dict[str, Any]:
    if isinstance(document, dict):
        metadata = dict(document.get("metadata", {}))
        page_content = str(document.get("page_content", ""))
    else:
        metadata = dict(getattr(document, "metadata", {}) or {})
        page_content = str(getattr(document, "page_content", ""))
    return {
        "id": metadata.get("id", ""),
        "title": metadata.get("title", ""),
        "text": page_content,
        "source": metadata.get("source", ""),
        "product_id": metadata.get("product_id", ""),
        "metadata": {
            key: value
            for key, value in metadata.items()
            if key
            not in {
                "id",
                "title",
                "source",
                "product_id",
                "score",
                "retriever",
                "retrievers",
                "raw_scores",
            }
        },
        "score": round(float(metadata.get("score", 0.0)), 4),
        **({"retriever": metadata["retriever"]} if "retriever" in metadata else {}),
        **({"retrievers": metadata["retrievers"]} if "retrievers" in metadata else {}),
        **({"raw_scores": metadata["raw_scores"]} if "raw_scores" in metadata else {}),
    }


class LangChainKnowledgeBase:
    """LangChain-facing knowledge layer wrapping the project's existing retrievers."""

    def __init__(self, documents: list[Document], keyword_engine: Any, vector_engine: Any) -> None:
        self.documents = documents
        self.keyword_engine = keyword_engine
        self.vector_engine = vector_engine
        self.langchain_documents = [to_langchain_document(document) for document in documents]

    def retrieve_candidates(
        self, query: str, top_k: int, product_id: str | None = None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        keyword_hits = self.keyword_engine.search(query, top_k=top_k, product_id=product_id)
        vector_hits = self.vector_engine.search(query, top_k=top_k, product_id=product_id)
        return (
            [langchain_document_to_hit(hit_to_langchain_document(hit)) for hit in keyword_hits],
            [langchain_document_to_hit(hit_to_langchain_document(hit)) for hit in vector_hits],
        )

    def status(self) -> dict[str, Any]:
        return {
            "enabled": langchain_available(),
            "document_type": "langchain_core.documents.Document" if langchain_available() else "dict-fallback",
            "document_count": len(self.langchain_documents),
            "keyword_retriever": self.keyword_engine.__class__.__name__,
            "vector_retriever": self.vector_engine.__class__.__name__,
        }


class LangChainToolBridge:
    """Expose RetailMind business tools as LangChain StructuredTool objects."""

    def __init__(self, registry: Any) -> None:
        self.registry = registry
        self.tools = self._build_tools()
        self._tool_map = {tool.name: tool for tool in self.tools}

    def invoke(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in self._tool_map:
            raise KeyError(f"unknown LangChain tool: {name}")
        result = self._tool_map[name].invoke(arguments)
        return result if isinstance(result, dict) else dict(result)

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "framework": "langchain",
            }
            for tool in self.tools
        ]

    def _build_tools(self) -> list[Any]:
        tool_specs: list[tuple[str, str, Callable[..., dict[str, Any]]]] = [
            (
                "risk_check",
                "Check whether a customer request has compliance, privacy, or handoff risk.",
                lambda query, intent: asdict(self.registry.risk_check(query=query, intent=intent)),
            ),
            (
                "ticket_create",
                "Create a customer service ticket for complaint, after-sale, or human handoff.",
                lambda query, reason, session_id, product_id=None: asdict(
                    self.registry.ticket_create(
                        query=query,
                        reason=reason,
                        session_id=session_id,
                        product_id=product_id,
                    )
                ),
            ),
            (
                "ticket_query",
                "Query a customer service ticket by ticket id.",
                lambda ticket_id: asdict(self.registry.ticket_query(ticket_id=ticket_id)),
            ),
            (
                "order_query",
                "Query order status, purchased products, payment amount, and after-sale window.",
                lambda order_id: asdict(self.registry.order_query(order_id=order_id)),
            ),
            (
                "logistics_query",
                "Query logistics carrier, tracking number, delivery state, and tracking events.",
                lambda order_id: asdict(self.registry.logistics_query(order_id=order_id)),
            ),
            (
                "address_update",
                "Submit or preview an order shipping address update.",
                lambda order_id, new_address=None: asdict(
                    self.registry.address_update(order_id=order_id, new_address=new_address)
                ),
            ),
            (
                "refund_apply",
                "Submit a refund application for an order.",
                lambda order_id, reason: asdict(
                    self.registry.refund_apply(order_id=order_id, reason=reason)
                ),
            ),
            (
                "crm_profile",
                "Query customer profile, tier, preference tags, and service notes.",
                lambda user_id: asdict(self.registry.crm_profile(user_id=user_id)),
            ),
        ]
        if StructuredTool is None:
            return [
                _FallbackStructuredTool(name=name, description=description, func=func)
                for name, description, func in tool_specs
            ]
        return [
            StructuredTool.from_function(func=func, name=name, description=description)
            for name, description, func in tool_specs
        ]


class _FallbackStructuredTool:
    def __init__(self, name: str, description: str, func: Callable[..., dict[str, Any]]) -> None:
        self.name = name
        self.description = description
        self._func = func

    def invoke(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._func(**arguments)


def document_metadata(document: Document) -> dict[str, Any]:
    return {
        "id": document.id,
        "title": document.title,
        "source": document.source,
        "product_id": document.product_id,
        **document.metadata,
    }
