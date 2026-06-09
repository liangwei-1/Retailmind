const state = {
  activeView: "overview",
  tenantId: localStorage.getItem("retailmind_tenant_id") || "demo",
  userId: localStorage.getItem("retailmind_user_id") || "operator",
  apiKey: localStorage.getItem("retailmind_api_key") || "",
  publicSearch: null,
};

const viewMeta = {
  overview: ["运行总览", "Enterprise AI Ops"],
  knowledge: ["知识库管理", "Knowledge Base"],
  business: ["业务系统", "Business Systems"],
  tools: ["Agent 与工具", "Agent Tooling"],
  governance: ["治理观测", "Governance Observability"],
  evaluation: ["RAG 评估", "RAG Evaluation"],
  external: ["外部数据", "Public Data MCP"],
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function headers(extra = {}) {
  const result = {
    "Content-Type": "application/json",
    "X-Tenant-Id": state.tenantId,
    "X-User-Id": state.userId,
    ...extra,
  };
  if (state.apiKey) {
    result["X-RetailMind-Api-Key"] = state.apiKey;
  }
  return result;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: headers(options.headers || {}),
  });
  if (!response.ok) {
    let detail = `${path} ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || body.error || detail;
    } catch {
      // Keep the HTTP status as the useful fallback.
    }
    throw new Error(detail);
  }
  return response.json();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function percent(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "-";
  return `${Math.round(Number(value) * 100)}%`;
}

function compact(value) {
  if (value === null || value === undefined || value === "") return "-";
  if (Array.isArray(value)) return value.length ? value.join(" / ") : "-";
  if (typeof value === "object") return JSON.stringify(value, null, 2);
  return String(value);
}

function tag(label, tone = "") {
  return `<span class="tag ${tone}">${escapeHtml(label)}</span>`;
}

function metric(label, value, note = "") {
  return `
    <article class="metric">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
      ${note ? `<small>${escapeHtml(note)}</small>` : ""}
    </article>
  `;
}

function row(title, meta = "", tags = [], body = "") {
  return `
    <article class="row-item">
      <div class="row-main">
        <div>
          <p class="item-title">${escapeHtml(title)}</p>
          ${meta ? `<p class="item-meta">${escapeHtml(meta)}</p>` : ""}
        </div>
        ${tags.length ? `<div class="tag-row">${tags.join("")}</div>` : ""}
      </div>
      ${body ? body : ""}
    </article>
  `;
}

function jsonPreview(value) {
  return `<pre class="json-preview">${escapeHtml(JSON.stringify(value, null, 2))}</pre>`;
}

function setNotice(message, isError = false) {
  const notice = $("#notice");
  if (!message) {
    notice.hidden = true;
    notice.textContent = "";
    return;
  }
  notice.hidden = false;
  notice.textContent = message;
  notice.style.borderColor = isError ? "#fecdd3" : "#fde68a";
  notice.style.background = isError ? "#fff1f2" : "#fffbeb";
  notice.style.color = isError ? "#9f1239" : "#92400e";
}

function setStatus(text, tone = "ok") {
  const pill = $("#statusPill");
  pill.textContent = text;
  if (tone === "error") {
    pill.style.borderColor = "rgba(190, 18, 60, 0.22)";
    pill.style.background = "#fff1f2";
    pill.style.color = "#be123c";
    return;
  }
  pill.style.borderColor = "rgba(15, 118, 110, 0.22)";
  pill.style.background = "#f0fdfa";
  pill.style.color = "#0f766e";
}

function setView(view) {
  state.activeView = view;
  const [title, eyebrow] = viewMeta[view] || viewMeta.overview;
  $("#viewTitle").textContent = title;
  $("#viewEyebrow").textContent = eyebrow;
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  $$(".view").forEach((section) => section.classList.toggle("active", section.id === `${view}View`));
  loadActiveView();
}

async function loadActiveView() {
  setNotice("");
  try {
    if (state.activeView === "overview") await loadOverview();
    if (state.activeView === "knowledge") await loadKnowledge();
    if (state.activeView === "business") await loadBusiness();
    if (state.activeView === "tools") await loadTools();
    if (state.activeView === "governance") await loadGovernance();
    if (state.activeView === "evaluation") await loadEvaluation();
    if (state.activeView === "external") await loadExternal();
    setStatus("运行正常");
  } catch (error) {
    setStatus("加载失败", "error");
    setNotice(error.message || String(error), true);
  }
}

async function loadOverview() {
  const [dashboard, health] = await Promise.all([api("/api/dashboard"), api("/api/health")]);
  const products = dashboard.products || [];
  const data = health.data || {};
  const vector = health.vector_store || {};
  const reranker = health.reranker || {};
  const runtime = health.runtime_data || dashboard.runtime_data || {};
  const mysql = runtime.mysql || {};
  const redis = runtime.redis || {};
  $("#kpiGrid").innerHTML = [
    metric("商品数量", products.length, "当前知识库商品"),
    metric("知识切片", data.documents ?? "-", "商品资料 / FAQ / 评论"),
    metric("评论数量", dashboard.total_reviews ?? data.reviews ?? "-", "用户口碑样本"),
    metric("Agent 数量", dashboard.agent_count ?? "-", "Supervisor 路由节点"),
  ].join("");

  $("#runtimeGrid").innerHTML = [
    info("模型服务", health.llm?.configured ? health.llm.model : "本地演示模式"),
    info("模型 Provider", health.llm?.provider || "-"),
    info("向量库", `${vector.active_backend || vector.requested_backend || "-"} / ${vector.document_count ?? 0} docs`),
    info("Embedding", vector.embedding || "-"),
    info("Reranker", `${reranker.active_backend || "-"}${reranker.last_error ? "，已降级" : ""}`),
    info("企业模式", health.enterprise?.auth?.mode || "-"),
    info("MySQL 持久化", mysql.enabled ? "已连接" : mysql.configured ? "不可用" : "未启用"),
    info("Redis 缓存", redis.enabled ? "已连接" : redis.configured ? "不可用" : "未启用"),
  ].join("");

  $("#portfolioList").innerHTML = products
    .map((product) =>
      row(
        product.name,
        `${product.brand || "-"} · ${product.category || "-"} · ${Number(product.price) > 0 ? `¥${product.price}` : "公开数据"}`,
        (product.features || []).slice(0, 3).map((item) => tag(item)),
      )
    )
    .join("") || empty("暂无商品数据");
}

function info(label, value) {
  return `
    <div class="info-item">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
    </div>
  `;
}

async function loadKnowledge() {
  const knowledge = await api("/api/knowledge");
  const documents = knowledge.documents || [];
  const products = knowledge.products || [];
  const vector = knowledge.vector_store || {};
  $("#knowledgeStats").innerHTML = [
    metric("商品", products.length),
    metric("评论", knowledge.review_count ?? "-"),
    metric("切片", documents.length),
    metric("外部知识", knowledge.runtime_document_count ?? 0),
    metric("向量库", vector.active_backend || vector.requested_backend || "-"),
  ].join("");
  const productInput = $("#knowledgeProductInput");
  if (productInput && !productInput.value && products[0]?.id) {
    productInput.placeholder = `商品 ID，可选，默认 ${products[0].id}`;
  }
  $("#documentList").innerHTML = documents
    .slice(0, 16)
    .map((doc) =>
      row(
        doc.title || doc.id,
        `${doc.source || "-"} · ${doc.product_id || "global"}`,
        [tag(doc.source || "document", doc.source === "review" ? "ok" : "")],
        `<p class="item-meta">${escapeHtml((doc.text || "").slice(0, 180))}</p>`,
      )
    )
    .join("") || empty("暂无知识切片");
  await loadJobs("#jobList", 8);
}

async function loadBusiness() {
  const [business, tools] = await Promise.all([api("/api/business"), api("/api/tools")]);
  const orders = business.orders || [];
  const logistics = business.logistics || [];
  const addressUpdates = business.address_updates || [];
  const users = business.users || [];
  const refunds = business.refunds || [];
  const tickets = tools.tickets || [];

  const orderRows = [
    ...orders.map((order) =>
      row(
        order.order_id,
        `${order.product_name || "-"} · 实付 ${order.paid_amount ?? "-"} 元`,
        [tag(order.status || "unknown", order.status === "delivered" ? "ok" : "warn")],
        `<p class="item-meta">收货地址：${escapeHtml(order.address || "-")}；售后窗口：${escapeHtml(order.after_sale_window || "-")}</p>`,
      )
    ),
    ...logistics.map((item) =>
      row(
        item.tracking_no || item.order_id,
        `${item.carrier || "-"} · ${item.latest_event || "-"}`,
        [tag(item.status || "unknown", item.status === "signed" ? "ok" : "warn")],
        `<p class="item-meta">${escapeHtml((item.timeline || []).join(" / "))}</p>`,
      )
    ),
    ...addressUpdates.map((item) =>
      row(
        `地址变更 ${item.order_id}`,
        `状态：${item.status || "-"} · ${item.created_at || "-"}`,
        [tag("address_update", "warn")],
        `<p class="item-meta">原地址：${escapeHtml(item.old_address || "-")}；新地址：${escapeHtml(item.new_address || "待补充")}</p>`,
      )
    ),
  ];

  const crmRows = [
    ...users.map((user) =>
      row(
        user.name || user.user_id,
        `${user.user_id || "-"} · ${user.level || "-"}`,
        (user.tags || []).slice(0, 3).map((item) => tag(item)),
      )
    ),
    ...refunds.map((refund) =>
      row(
        refund.refund_id,
        `${refund.order_id || "-"} · ${refund.amount ?? "-"} 元`,
        [tag(refund.status || "unknown", refund.status === "submitted" ? "warn" : "ok")],
        `<p class="item-meta">${escapeHtml(refund.reason || "-")}</p>`,
      )
    ),
    ...tickets.map((ticket) =>
      row(
        ticket.ticket_id || "工单",
        `${ticket.reason || "-"} · ${ticket.status || "-"}`,
        [tag("ticket", "warn")],
        jsonPreview(ticket),
      )
    ),
  ];

  $("#orderList").innerHTML = orderRows.join("") || empty("暂无订单或物流数据");
  $("#crmList").innerHTML = crmRows.join("") || empty("暂无 CRM、退款或工单数据");
}

async function loadTools() {
  const [tools, audit, usage, config, logs] = await Promise.all([
    api("/api/tools"),
    api("/api/admin/audit?limit=30"),
    api("/api/admin/usage"),
    api("/api/admin/config"),
    api("/api/tools/logs?limit=40"),
  ]);
  const registeredTools = [...(tools.tools || []), ...(tools.mcp_backend_tools || [])];
  $("#toolList").innerHTML = [
    row(
      "企业治理",
      `鉴权：${config.auth?.mode || "-"} · 限流：${config.limits?.rate_limit_per_minute ?? "-"} / min · 事件：${usage.total_events ?? 0}`,
      [tag(config.auth?.required ? "auth required" : "dev open", config.auth?.required ? "warn" : "ok")],
    ),
    ...registeredTools.map((tool) =>
      row(tool.name, tool.description || tool.purpose || "-", [tag(tool.name?.startsWith("get_") ? "MCP" : "Tool")])
    ),
  ].join("");

  $("#auditList").innerHTML = (audit.events || [])
    .map((event) =>
      row(
        `${event.action} #${event.id}`,
        `${event.tenant_id || "-"} · ${event.user_id || "-"} · ${event.timestamp || "-"}`,
        [tag(event.status || "unknown", event.status === "ok" ? "ok" : "danger")],
        jsonPreview(event.metadata || {}),
      )
    )
    .join("") || empty("暂无审计事件。先在客服端发起一次对话，或在后台重建索引。");

  $("#toolLogList").innerHTML = (logs.logs || [])
    .map((item) =>
      row(
        `${item.tool || "tool"} #${item.id || "-"}`,
        `${item.intent || "-"} · ${item.agent || "-"} · ${item.timestamp || "-"}`,
        [tag(item.status || "unknown", item.status === "ok" ? "ok" : "danger")],
        jsonPreview({
          session_id: item.session_id,
          trace_id: item.trace_id,
          input: item.input,
          output: item.output,
        }),
      )
    )
    .join("") || empty("暂无工具调用日志。先在客服端咨询订单、物流、退款或售后问题。");

  if (!$("#sessionTraceList").innerHTML.trim()) {
    $("#sessionTraceList").innerHTML = empty("输入 session_id 后查看该会话的消息、路由和 ReAct 执行链路。");
  }
}

async function importKnowledge(event) {
  event.preventDefault();
  const title = $("#knowledgeTitleInput").value.trim();
  const source = $("#knowledgeSourceInput").value.trim() || "外部知识";
  const contentType = $("#knowledgeTypeSelect").value || "text";
  const productId = $("#knowledgeProductInput").value.trim() || null;
  const content = $("#knowledgeContentInput").value.trim();
  if (!title || !content) {
    setNotice("请填写知识标题和内容。", true);
    return;
  }
  setStatus("导入中");
  setNotice("正在导入外部知识并重建索引。BGE/Qdrant 模式下可能需要等待片刻。");
  const result = await api("/api/knowledge/import", {
    method: "POST",
    body: JSON.stringify({
      title,
      source,
      content_type: contentType,
      product_id: productId,
      content,
    }),
  });
  setNotice(`导入任务已提交：${result.job_id}。可在任务列表查看执行状态。`);
  $("#knowledgeContentInput").value = "";
  await loadKnowledge();
  setStatus("运行正常");
}

async function loadGovernance(filters = {}) {
  const query = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value) query.set(key, value);
  });
  const suffix = query.toString() ? `?${query.toString()}` : "";
  const [metrics, rbac, audit, traces, jobs] = await Promise.all([
    api("/api/ops/metrics"),
    api("/api/admin/rbac"),
    api(`/api/admin/audit${suffix || "?limit=40"}`),
    api(`/api/ops/traces${suffix || "?limit=40"}`),
    api("/api/jobs?limit=20"),
  ]);
  $("#governanceStats").innerHTML = [
    metric("总事件", metrics.total_events ?? 0, "审计事件"),
    metric("错误率", percent(metrics.error_rate ?? 0), "非 ok 状态"),
    metric("租户数", Object.keys(metrics.tenants || {}).length, "活跃租户"),
    metric("任务数", jobs.count ?? 0, "导入 / 重建任务"),
  ].join("");

  $("#rbacList").innerHTML = [
    ...Object.entries(rbac.roles || {}).map(([role, permissions]) =>
      row(role, `${permissions.length} permissions`, [tag(role, role === "admin" ? "ok" : "")], `<p class="item-meta">${escapeHtml(permissions.join(" / "))}</p>`),
    ),
    row("Action 映射", "API action → permission", [tag("RBAC")], jsonPreview(rbac.action_permissions || {})),
  ].join("");

  const slow = metrics.slow_requests || [];
  const errors = metrics.recent_errors || [];
  $("#metricsList").innerHTML = [
    row("Action 调用量", "按接口动作聚合", [tag("metrics")], jsonPreview(metrics.actions || {})),
    row("AI 工作负载", "LLM / RAG / Tool / Job 聚合", [tag("workload")], jsonPreview(metrics.ai_workload || {})),
    row("工具调用统计", "Function Calling 执行分布", [tag("tools")], jsonPreview(metrics.tool_stats || {})),
    row("P95 延迟", "单位 ms", [tag("latency", "warn")], jsonPreview(metrics.latency_ms?.p95 || {})),
    ...slow.slice(0, 4).map((item) =>
      row(
        `${item.action || "-"} · ${item.latency_ms ?? "-"} ms`,
        `${item.tenant_id || "-"} · ${item.request_id || "-"}`,
        [tag(item.status || "unknown", item.status === "ok" ? "ok" : "danger")],
      )
    ),
    ...errors.slice(0, 4).map((item) =>
      row(
        `失败：${item.action || "-"}`,
        `${item.status || "-"} · ${item.request_id || "-"}`,
        [tag("error", "danger")],
        jsonPreview(item.metadata || {}),
      )
    ),
  ].join("") || empty("暂无指标。");

  $("#auditDeepList").innerHTML = (audit.events || [])
    .map((event) =>
      row(
        `${event.action} #${event.id}`,
        `${event.role || "-"} · ${event.tenant_id || "-"} · ${event.request_id || "-"}`,
        [tag(event.status || "unknown", event.status === "ok" ? "ok" : "danger")],
        jsonPreview(event),
      )
    )
    .join("") || empty("暂无审计事件。");

  $("#opsTraceList").innerHTML = (traces.traces || [])
    .map((trace) =>
      row(
        `${trace.action || "-"} · ${trace.request_id || "-"}`,
        `${trace.user_id || "-"} · ${trace.timestamp || "-"}`,
        [tag(trace.permission || "permission")],
        jsonPreview(trace.metadata || {}),
      )
    )
    .join("") || empty("暂无 Trace。");
}

async function loadJobs(selector = "#jobList", limit = 12) {
  const result = await api(`/api/jobs?limit=${limit}`);
  const target = $(selector);
  if (!target) return;
  target.innerHTML = (result.jobs || [])
    .map((job) =>
      row(
        `${job.kind || "job"} · ${job.job_id}`,
        `${job.title || "-"} · ${job.updated_at || "-"}`,
        [tag(job.status || "unknown", job.status === "success" ? "ok" : job.status === "failed" ? "danger" : "warn")],
        job.error ? `<p class="item-meta">${escapeHtml(job.error)}</p>` : jsonPreview(job.result || {}),
      )
    )
    .join("") || empty("暂无异步任务。");
}

async function loadSessionTrace(event) {
  event.preventDefault();
  const sessionId = $("#traceSessionInput").value.trim();
  if (!sessionId) {
    setNotice("请输入 session_id。", true);
    return;
  }
  const trace = await api(`/api/session/trace?session_id=${encodeURIComponent(sessionId)}`);
  const interactions = trace.interactions || [];
  const toolLogs = trace.tool_logs || [];
  $("#sessionTraceList").innerHTML = [
    row(
      `会话 ${trace.session_id}`,
      `消息 ${trace.message_count ?? 0} · 工具调用 ${toolLogs.length}`,
      [tag("trace", "ok")],
    ),
    ...interactions.map((item, index) =>
      row(
        `Assistant Turn ${index + 1}`,
        `${item.intent?.label || item.intent?.intent || "-"} · ${item.agent?.name || "-"}`,
        [tag("ReAct")],
        jsonPreview(item.supervisor?.reasoning_steps || item.supervisor || {}),
      )
    ),
    ...toolLogs.slice(0, 10).map((item) =>
      row(
        `${item.tool || "tool"} · ${item.status || "-"}`,
        item.timestamp || "-",
        [tag(item.intent || "intent")],
        jsonPreview(item.output || {}),
      )
    ),
  ].join("") || empty("没有找到该会话的链路数据。");
}

async function loadEvaluation() {
  const report = await api("/api/eval");
  $("#evalStats").innerHTML = [
    metric("评估 Case", report.case_count ?? "-"),
    metric("商品命中率", percent(report.expected_product_hit_rate)),
    metric("查询覆盖率", percent(report.avg_query_coverage)),
    metric("答案忠实度", percent(report.avg_answer_groundedness)),
  ].join("");
  $("#evalCases").innerHTML = (report.results || [])
    .map((item) => {
      const metrics = item.metrics || {};
      return row(
        item.query || item.id,
        `Coverage ${percent(metrics.query_coverage)} · Groundedness ${percent(metrics.answer_groundedness)}`,
        [tag(metrics.expected_product_hit === false ? "miss" : "hit", metrics.expected_product_hit === false ? "danger" : "ok")],
        `<p class="item-meta">${escapeHtml((item.answer || "").slice(0, 220))}</p>`,
      );
    })
    .join("") || empty("暂无评估结果");
}

async function loadExternal() {
  const data = await api("/api/public/sources");
  const sources = data.sources || [];
  $("#sourceSelect").innerHTML = sources
    .map((source) => `<option value="${escapeHtml(source.id)}">${escapeHtml(source.name)}</option>`)
    .join("");
  $("#sourceList").innerHTML = sources
    .map((source) =>
      row(
        source.name,
        `${source.auth || "-"} · ${source.license || "-"}`,
        [tag(source.status || "unknown", source.status === "available" ? "ok" : "warn")],
        `<p class="item-meta">${escapeHtml(source.description || "")}</p><p class="item-meta">${escapeHtml(source.base_url || "")}</p>`,
      )
    )
    .join("") || empty("暂无外部数据源");
  if (!state.publicSearch) {
    $("#publicResultList").innerHTML = empty("输入关键词后可搜索真实公开商品数据。");
  }
}

async function rebuildIndex() {
  setStatus("重建中");
  setNotice("正在重建知识库索引，BGE/Qdrant 模式下可能需要等待片刻。");
  const result = await api("/api/ingest/rebuild", { method: "POST", body: JSON.stringify({}) });
  setNotice(`索引重建任务已提交：${result.job_id}。`);
  await loadActiveView();
}

async function searchPublicData(event) {
  event.preventDefault();
  const query = $("#publicQueryInput").value.trim();
  const sourceId = $("#sourceSelect").value || "open_food_facts";
  if (!query) {
    setNotice("请输入公开数据搜索关键词。", true);
    return;
  }
  setStatus("搜索中");
  $("#publicResultList").innerHTML = empty("正在请求外部公开数据源...");
  const result = await api("/api/public/search", {
    method: "POST",
    body: JSON.stringify({ query, source_id: sourceId, limit: 8 }),
  });
  state.publicSearch = { query, sourceId, result };
  renderPublicResults();
  setStatus("运行正常");
}

function renderPublicResults() {
  const result = state.publicSearch?.result;
  if (!result) return;
  const products = result.products || [];
  const importRow = row(
    `搜索结果：${result.query}`,
    `${result.source?.name || "-"} · ${products.length} 条`,
    [tag("真实公开数据", "ok")],
    `<button id="importPublicButton" class="secondary" type="button">导入本次搜索结果并重建索引</button>`,
  );
  $("#publicResultList").innerHTML = [
    importRow,
    ...products.map((product) =>
      row(
        product.name,
        `${product.brand || "-"} · ${product.category || "-"} · ${product.id || "-"}`,
        (product.features || []).slice(0, 3).map((item) => tag(item)),
        `<p class="item-meta">${escapeHtml(product.source?.url || "")}</p>`,
      )
    ),
  ].join("");
}

async function importPublicData() {
  const search = state.publicSearch;
  if (!search) return;
  setStatus("导入中");
  setNotice("正在导入公开商品数据，并重建当前运行时索引。");
  const result = await api("/api/public/import", {
    method: "POST",
    body: JSON.stringify({ query: search.query, source_id: search.sourceId, limit: 8 }),
  });
  setNotice(`公开数据导入任务已提交：${result.job_id}。`);
  await loadActiveView();
  setStatus("运行正常");
}

function empty(message) {
  return `<div class="empty">${escapeHtml(message)}</div>`;
}

function bindEvents() {
  $$(".nav-item").forEach((button) => {
    button.addEventListener("click", () => setView(button.dataset.view));
  });
  $("#refreshButton").addEventListener("click", loadActiveView);
  $("#saveContextButton").addEventListener("click", () => {
    state.tenantId = $("#tenantInput").value.trim() || "demo";
    state.userId = $("#userInput").value.trim() || "operator";
    state.apiKey = $("#apiKeyInput").value.trim();
    localStorage.setItem("retailmind_tenant_id", state.tenantId);
    localStorage.setItem("retailmind_user_id", state.userId);
    if (state.apiKey) {
      localStorage.setItem("retailmind_api_key", state.apiKey);
    } else {
      localStorage.removeItem("retailmind_api_key");
    }
    setNotice("管理上下文已保存。");
    loadActiveView();
  });
  $("#rebuildButton").addEventListener("click", () => {
    rebuildIndex().catch((error) => {
      setStatus("重建失败", "error");
      setNotice(error.message || String(error), true);
    });
  });
  $("#runEvalButton").addEventListener("click", loadEvaluation);
  $("#publicSearchForm").addEventListener("submit", (event) => {
    searchPublicData(event).catch((error) => {
      setStatus("搜索失败", "error");
      setNotice(error.message || String(error), true);
    });
  });
  $("#auditFilterForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const filters = {
      tenant_id: $("#auditTenantInput").value.trim(),
      user_id: $("#auditUserInput").value.trim(),
      action: $("#auditActionInput").value.trim(),
      status: $("#auditStatusSelect").value,
      session_id: $("#auditSessionInput").value.trim(),
      limit: "40",
    };
    loadGovernance(filters).catch((error) => {
      setStatus("筛选失败", "error");
      setNotice(error.message || String(error), true);
    });
  });
  $("#knowledgeImportForm").addEventListener("submit", (event) => {
    importKnowledge(event).catch((error) => {
      setStatus("导入失败", "error");
      setNotice(error.message || String(error), true);
    });
  });
  $("#sessionTraceForm").addEventListener("submit", (event) => {
    loadSessionTrace(event).catch((error) => {
      setStatus("查询失败", "error");
      setNotice(error.message || String(error), true);
    });
  });
  $("#publicResultList").addEventListener("click", (event) => {
    if (event.target?.id === "importPublicButton") {
      importPublicData().catch((error) => {
        setStatus("导入失败", "error");
        setNotice(error.message || String(error), true);
      });
    }
  });
}

function init() {
  $("#tenantInput").value = state.tenantId;
  $("#userInput").value = state.userId;
  $("#apiKeyInput").value = state.apiKey;
  bindEvents();
  setView("overview");
}

init();
