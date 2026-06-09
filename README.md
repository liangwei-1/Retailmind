# RetailMind

RetailMind 是一个面向电商客服与商品运营场景的企业级 AI 应用开发项目，主线采用 **FastAPI + Qdrant + BGE-M3 + BGE-Reranker + LangGraph + DeepSeek**，并可接入 **MySQL + Redis** 作为运行数据平面。系统支持 RAG 问答、Agent 路由、商品推荐、评论洞察、知识图谱、流式对话、RAG 效果评估和企业控制面。项目已按 `frontend` 与 `src/retailmind` 拆分前后端边界：用户侧只承担沉浸式客服问答，后台管理端负责运行观测、知识库诊断、业务系统查看和外部公开数据接入。

## 核心能力

- **真实大模型接入**：默认支持 DeepSeek OpenAI-compatible API，也可切换 Qwen、OpenAI 或本地 vLLM。
- **RAG 工程化**：商品资料、FAQ、用户评论统一构建检索文档，支持 BGE-M3 语义召回、BM25 关键词召回与 BGE-Reranker 重排。
- **Supervisor 多 Agent 编排**：参考智能客服 Supervisor Pattern，统一完成意图路由、专业 Agent 调度、工具调用、合规审查和结果汇总。
- **可解释回答**：回答返回来源文档、召回分数、RAG 指标、模型状态和 Agent 流程。
- **用户侧问答前端**：独立 `frontend/customer.html` 作为沉浸式智能客服界面，保留商品/订单上下文、快捷服务、流式对话和回答依据。
- **后台管理端**：独立 `frontend/admin.html` 作为企业控制台，集中查看运行总览、知识库、业务系统、Agent 工具、RAG 评估和外部数据导入。
- **MCP 后台接入层**：通过 MCP Server 暴露健康状态、知识库、评估报告、审计日志、工单工具和外部公开数据连接能力。
- **Tool 调用与业务系统层**：内置订单查询、物流查询、退款申请、地址修改、CRM 用户画像和工单系统模拟接口，展示 Agent 如何调用企业业务 API。
- **企业控制面**：支持 API Key + RBAC 权限、租户/用户上下文、接口限流、审计日志、用量统计和运行策略展示。
- **治理观测**：统一 `X-Request-Id`、会话 Trace、请求指标、错误率、P95 延迟、慢请求、失败请求和工具调用链路。
- **运行数据平面**：可选接入 MySQL 持久化会话、审计事件、工具调用日志、投诉工单、异步任务和外部知识版本；可选接入 Redis 缓存近期审计、任务状态、会话上下文和工具日志。
- **工程化部署**：FastAPI 主服务、SSE 流式输出、Docker Compose、健康检查、Alembic 迁移、`.env.example`。

## 架构

```mermaid
flowchart LR
  A["Customer Chat Frontend"] --> B["FastAPI / Standard API"]
  AA["Admin Management Console"] --> B
  B --> C["Supervisor Orchestrator"]
  C --> P["Intent Router"]
  C --> Q["Specialized Agents"]
  Q --> D["RAG Pipeline"]
  D --> E["BM25 检索"]
  D --> F["Qdrant 向量库"]
  D --> G["BGE-M3 Embedding"]
  D --> M["BGE-Reranker 重排"]
  Q --> H["DeepSeek / OpenAI-compatible LLM"]
  C --> R["MCP-style Tools"]
  C --> S["Compliance Checker"]
  C --> T["Trace Session"]
  B --> I["RAG Eval"]
  C --> U["Tool Calling"]
  U --> V["Order / Logistics / CRM / Refund / Ticket"]
  K["MCP Backend Tools"] --> J["Knowledge Base / Eval / Audit"]
  K --> N["Enterprise Control Plane"]
  K --> B
  K --> L["Open Food Facts API"]
  N --> O["Auth / Tenant / Audit / Usage"]
  B --> M1["MySQL Runtime Store"]
  B --> M2["Redis Runtime Cache"]
```

## 快速运行

安装增强依赖：

```powershell
pip install -r requirements-ai.txt
```

复制环境变量示例并填入 API Key：

```powershell
Copy-Item .env.example .env
```

PowerShell 中设置 DeepSeek：

```powershell
$env:RETAILMIND_LLM_BASE_URL = "https://api.deepseek.com/v1"
$env:RETAILMIND_LLM_API_KEY = "你的 DeepSeek API Key"
$env:RETAILMIND_LLM_MODEL = "deepseek-chat"
$env:RETAILMIND_VECTOR_BACKEND = "qdrant"
$env:RETAILMIND_EMBEDDING_BACKEND = "bge-m3"
$env:RETAILMIND_RERANKER_BACKEND = "bge-reranker"
$env:RETAILMIND_APP_DIR = "frontend"
```

如需开启企业鉴权与租户隔离，可额外配置：

```powershell
$env:RETAILMIND_API_KEYS = "your-admin-key:admin,your-operator-key:operator"
$env:RETAILMIND_DEFAULT_TENANT = "jd-retail-demo"
$env:RETAILMIND_RATE_LIMIT_PER_MINUTE = "120"
```

本地需要接入 MySQL/Redis 时再打开运行数据平面：

```powershell
$env:RETAILMIND_MYSQL_ENABLED = "true"
$env:RETAILMIND_MYSQL_HOST = "127.0.0.1"
$env:RETAILMIND_MYSQL_DATABASE = "retailmind"
$env:RETAILMIND_MYSQL_USER = "retailmind"
$env:RETAILMIND_MYSQL_PASSWORD = "retailmind123"
$env:RETAILMIND_REDIS_ENABLED = "true"
$env:RETAILMIND_REDIS_HOST = "127.0.0.1"
```

启动 FastAPI 主服务：

```powershell
.\scripts\run.ps1
```

打开：

```text
用户客服端：http://127.0.0.1:8000
后台管理端：http://127.0.0.1:8000/admin
```

如果未安装增强依赖，可使用标准库 fallback：

```powershell
.\scripts\run_standard.ps1
```

如果 `8000` 端口已有旧服务，可临时换端口：

```powershell
.\scripts\run_standard.ps1 -Port 8001
```

## API

- `GET /admin`：后台管理界面，查看运行状态、知识库、业务系统、工具调用、评估和外部数据。
- `GET /api/health`：服务状态、模型配置状态、向量库状态。
- `POST /api/chat`：非流式问答，返回回答、意图、Agent、来源文档和 RAG 指标。
- `POST /api/chat/stream`：SSE 流式问答，事件包括 `meta`、`step`、`sources`、`token`、`metrics`、`done`。
- `POST /api/recommend`：自然语言商品推荐。
- `POST /api/ingest/rebuild`：提交异步索引重建任务。
- `GET /api/eval`：返回内置 RAG 评估报告。
- `GET /api/knowledge`：查看商品、评论切片和向量库状态。
- `GET /api/public/sources`：查看可用公开数据源。
- `POST /api/public/search`：搜索 Open Food Facts 公开商品数据。
- `POST /api/public/import`：提交公开商品数据导入任务并重建运行时索引。
- `POST /api/mcp/import`：MCP 风格导入接口别名。
- `GET /api/admin/config`：查看鉴权模式、租户策略、限流和审计配置。
- `GET /api/admin/usage`：查看请求量、动作分布、租户分布和平均耗时。
- `GET /api/admin/audit`：查看持久化审计事件，支持 `tenant_id`、`user_id`、`action`、`status`、`session_id` 过滤。
- `GET /api/admin/rbac`：查看角色、权限和 action-permission 映射。
- `GET /api/ops/metrics`：查看请求量、错误率、平均延迟、P95 延迟、action 分布、租户分布和组件状态。
- `GET /api/ops/traces`：查看请求级 Trace，可按 `request_id`、`session_id`、`trace_id`、`status` 过滤。
- `GET /api/jobs`：查看知识导入、公开数据导入、索引重建等异步任务。
- `GET /api/jobs/{job_id}`：查看指定任务状态、结果和错误原因。
- `GET /api/tools`：查看 MCP 风格工具注册表和当前运行时工单。
- `GET /api/tools/logs`：查看 Agent 工具执行日志，可按 `session_id` 过滤。
- `GET /api/business`：查看订单、物流、CRM、退款、地址修改等业务系统模拟数据。
- `GET /api/tickets`：查看售后/投诉工单。
- `GET /api/session/trace`：按会话查看消息、Agent 路由、工具调用和可审计 ReAct 步骤。
- `POST /api/knowledge/import`：提交 txt/md/json/csv 外部知识导入任务，生成 `knowledge_version` 并重建索引。

所有 API 响应都会返回 `X-Request-Id` 响应头。错误响应统一包含：

```json
{
  "error": "http_error",
  "detail": "permission denied: knowledge:write",
  "request_id": "d9b2e8d4b0d04a76",
  "action": "knowledge.import",
  "status_code": 403
}
```

## 多 Agent 编排

本项目参考 [smart-cs-multi-agent](https://github.com/ant747756/smart-cs-multi-agent) 的整体框架，将原来的“单次 RAG 问答”升级为轻量 Supervisor Pattern：

- `Supervisor`：统一维护请求状态，记录路由决策、子 Agent 结果、合规结论和最终回答。
- `Specialized Agents`：商品问答、推荐、售后、评论洞察、营销文案、系统说明、热销趋势等任务分流处理。
- `Tool Calling`：内置 `risk_check`、`order_query`、`logistics_query`、`address_update`、`refund_apply`、`crm_profile`、`ticket_create` 等工具，用于业务系统操作和留痕。
- `Compliance Checker`：对绝对化承诺、敏感信息、实时销量边界等进行后置审查。
- `Trace Session`：返回 `trace_id`、关键 span 耗时、工具调用和合规状态，便于通过后端日志或 MCP 工具查看调用链。

## 智能客服五层架构

```text
用户交互层       frontend/customer.html + SSE 流式对话
Agent 推理层     Supervisor + Intent Router + Specialized Agents
RAG 知识检索层   BM25 / Qdrant / BGE-M3 / Reranker fallback / Sources
Tool 调用层      risk_check / order_query / logistics_query / refund_apply / ticket_create
业务系统层       Order / Logistics / CRM / Refund / Ticket / User Systems
```

后端数据可直接查看：

```powershell
.\scripts\view_backend.ps1 -BaseUrl http://127.0.0.1:8001 -View health
.\scripts\view_backend.ps1 -BaseUrl http://127.0.0.1:8001 -View business
.\scripts\view_backend.ps1 -BaseUrl http://127.0.0.1:8001 -View tools
```

## 前后端结构

```text
frontend/              # 用户侧智能客服问答界面 + 后台管理控制台
src/retailmind/        # 后端 API、RAG、Agent、治理与数据接入
data/                  # 示例商品、评论和评估用例
scripts/               # 启动、评估和 MCP 脚本
```

后端通过 `RETAILMIND_APP_DIR` 指定静态前端目录，默认值为 `frontend`。旧版 `app` 目录保留为历史文件，不再作为默认入口。

前端交互已收敛为“前台用户服务”：

- `智能客服`：面向用户的沉浸式电商客服会话，包含商品/订单上下文、快捷服务、人工入口和可收起的回答依据。
- `后台管理`：访问 `/admin` 查看运营总览、知识库、业务系统、Agent 工具、RAG 评估、企业治理和外部公开数据导入。

## 企业级能力

默认未设置 `RETAILMIND_API_KEYS` 时，系统以 `dev-open` 模式运行，便于本地演示。设置 `RETAILMIND_API_KEYS` 后，接口会按角色执行 RBAC 权限检查：

- `admin`：可执行知识导入、索引重建、公开数据导入、查看完整审计和治理配置。
- `operator`：可处理客服会话、查看工单、查看工具日志、查看会话链路和运行指标。
- `viewer`：只读查看运行状态、RAG 评估、知识库摘要和业务数据。
- `service`：用于 MCP/外部 Agent 调用，开放工具、会话和公开数据读取能力。

请求头支持 `X-RetailMind-Api-Key`、`X-Tenant-Id`、`X-User-Id` 和演示用 `X-RetailMind-Role`。每个 API action 会映射到明确 permission，例如 `chat:write`、`knowledge:write`、`audit:read`、`tool:read`、`ops:read`。后台“治理观测”页集中展示 RBAC 配置、审计事件、请求指标、失败请求、慢请求、会话 Trace 和工具调用链路。

## MySQL 与 Redis

RetailMind 默认不强制依赖 MySQL/Redis，保证本地无数据库环境也可以演示。配置 `RETAILMIND_MYSQL_ENABLED=true` 或 `RETAILMIND_DATABASE_URL` 后，系统会自动建表并持久化：

- `conversation_messages`：用户消息、Agent 回复和元数据。
- `tool_call_logs`：工具名、输入、输出、状态、session、intent、agent、trace_id。
- `tickets`：售后/投诉工单、优先级、人工介入标记和处理状态。
- `audit_events`：请求级审计事件，包含 `request_id`、租户、用户、角色、action、权限、状态、耗时和元数据。
- `jobs`：知识导入、公开数据导入、索引重建等异步任务历史。
- `knowledge_versions`：每次外部知识导入生成的知识版本、来源、任务和切片数量。
- `knowledge_documents`：运行时导入的外部知识切片。

配置 `RETAILMIND_REDIS_ENABLED=true` 或 `RETAILMIND_REDIS_URL` 后，Redis 用于缓存会话上下文、近期审计、近期任务状态、近期工具日志和近期工单，适合流式对话和后台快速查看。Qdrant 仍然负责向量检索，MySQL/Redis 不替代向量数据库。

企业部署建议使用 Alembic 管理表结构：

```powershell
alembic upgrade head
```

本地 Demo 会保留自动建表 fallback，避免没有迁移环境时服务无法启动。

## MCP 后台与公开数据服务

RetailMind 提供一个可选的自建 MCP Server，定位是把后台治理、知识库、RAG 评估、业务工具和外部公开数据接入能力标准化暴露给外部 Agent。它不是替代内部 Function Calling，而是作为外部 AgentOps / KnowledgeOps / BusinessOps 的工具协议层：

```powershell
.\scripts\run_mcp.ps1
```

MCP 工具分为四组：

- `Observability`：`get_mcp_capability_manifest`、`get_runtime_status`、`get_governance_snapshot`、`get_rbac_policy`、`get_ops_metrics`、`query_ops_traces`、`query_enterprise_audit`、`build_agentops_report`。
- `KnowledgeOps`：`get_knowledge_summary`、`search_retailmind_knowledge`、`get_rag_eval_report`、`run_rag_eval_case`、`submit_runtime_knowledge_import`、`submit_public_product_import`、`submit_index_rebuild_job`、`list_async_jobs`、`get_async_job`。
- `BusinessOps`：`get_business_systems`、`query_order_tool`、`query_logistics_tool`、`apply_refund_tool`、`update_address_tool`、`create_service_ticket_tool`、`query_crm_profile_tool`。
- `AI Application`：`ask_retailmind`、`recommend_retailmind_products`、`analyze_customer_feedback`、`get_product_graph`、`get_product_insights`。

典型外部 Agent 工作流：

- AgentOps：`get_ops_metrics` → `query_ops_traces` → `get_tool_execution_logs` → `get_session_trace`，用于定位答非所问、工具失败或慢请求。
- KnowledgeOps：`run_rag_eval_case` → `search_retailmind_knowledge` → `submit_runtime_knowledge_import` → `submit_index_rebuild_job`，用于半自动补充知识并回归评估。
- BusinessOps：`query_order_tool` → `query_logistics_tool` → `create_service_ticket_tool`，用于外部客服质检或工单协同。

默认外部公开数据源为 [Open Food Facts](https://openfoodfacts.github.io/openfoodfacts-server/api/)。导入的数据只进入当前运行时知识库，不会自动写入 `data/products.json`，适合演示“后端通过 MCP 连接外部数据服务，前端只负责用户问答”的企业级分层。

## Docker

```powershell
docker compose up --build
```

Docker Compose 默认启动 FastAPI、MySQL 8.4 与 Redis 7，并使用 Qdrant 本地持久化目录。真实 API Key 通过环境变量注入，不写入仓库。FastAPI 容器默认开启运行数据平面，后台 `/admin` 可以查看 MySQL/Redis 连接状态。Compose 已配置 FastAPI、MySQL、Redis 健康检查；启动后可以访问 `/api/health` 查看 LLM、Qdrant、MySQL、Redis、MCP 和索引状态。

## 评估

```powershell
.\scripts\evaluate.ps1
```

评估报告包含商品命中率、查询覆盖率、答案忠实度、来源多样性和失败案例。

## 简历描述

> RetailMind：基于 RAG 与 Agent 的企业级电商智能客服与商品洞察系统。项目采用 FastAPI + Qdrant + BGE-M3 + BGE-Reranker + LangGraph + DeepSeek 构建，支持商品问答、评论分析、意图识别、语义推荐、知识图谱和 RAG 评估；通过 MCP/Open Food Facts 接入外部公开商品数据，并实现多阶段检索、SSE 流式对话、Agent 路由、Function Calling 工具调用、来源引用和知识库索引重建；补齐企业治理能力，包括 API Key + RBAC 权限、租户上下文、统一 `X-Request-Id`、请求指标、审计持久化、会话 Trace、异步任务和知识版本管理；引入 MySQL 持久化会话轨迹、审计事件、工具日志、投诉工单和知识切片，使用 Redis 缓存近期审计、任务状态和运行日志，具备 AI 应用开发与企业化落地能力。
