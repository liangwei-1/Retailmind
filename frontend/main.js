const state = {
  products: [],
  activeProductId: null,
  sessionId: localStorage.getItem("retailmind_session_id") || createSessionId(),
  tenantId: localStorage.getItem("retailmind_tenant_id") || "demo",
  userId: localStorage.getItem("retailmind_user_id") || "operator",
  dashboard: null,
  health: null,
};

const viewTitles = {
  console: ["运营总览", "全局运行、商品组合和检索链路"],
  copilot: ["智能客服", "面向客服与运营的一站式 Copilot"],
  products: ["商品洞察", "评论、推荐与知识图谱"],
  knowledge: ["知识库", "文档切片、索引和公开数据接入"],
  evaluation: ["RAG 评估", "检索质量、忠实度和失败案例"],
  admin: ["企业治理", "鉴权、租户、审计和用量观测"],
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

localStorage.setItem("retailmind_session_id", state.sessionId);

function createSessionId() {
  if (window.crypto && window.crypto.randomUUID) {
    return window.crypto.randomUUID();
  }
  return `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function apiHeaders(extra = {}) {
  const headers = {
    "Content-Type": "application/json",
    "X-Tenant-Id": state.tenantId,
    "X-User-Id": state.userId,
    ...extra,
  };
  const apiKey = localStorage.getItem("retailmind_api_key");
  if (apiKey) {
    headers["X-RetailMind-Api-Key"] = apiKey;
  }
  return headers;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: apiHeaders(options.headers || {}),
  });
  if (!response.ok) {
    throw new Error(`${path} ${response.status}`);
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

function toPercent(value) {
  if (value === null || value === undefined) return "-";
  return `${Math.round(Number(value) * 100)}%`;
}

function priceLabel(product) {
  return Number(product.price) > 0 ? `¥${product.price}` : "公开数据";
}

async function init() {
  $("#sessionStatus").textContent = state.sessionId.slice(0, 8);
  $("#tenantInput").value = state.tenantId;
  $("#userInput").value = state.userId;
  $("#apiKeyInput").value = localStorage.getItem("retailmind_api_key") || "";
  bindEvents();
  await loadBaseData();
  setView("copilot");
  addMessage("assistant", "您好，RetailMind 智能客服正在为您服务。您可以咨询商品适配、使用问题、售后风险，也可以选择左侧常用服务快速提问。");
}

function bindEvents() {
  $$(".nav-item").forEach((button) => {
    button.addEventListener("click", () => setView(button.dataset.view));
  });
  $("#refreshButton").addEventListener("click", refreshCurrentView);
  $("#rebuildButton").addEventListener("click", rebuildIndex);
  $("#productSelect").addEventListener("change", async (event) => {
    state.activeProductId = event.target.value;
    renderServiceContext();
    await renderProductViews();
  });
  $$("[data-prompt]").forEach((button) => {
    button.addEventListener("click", () => {
      $("#chatInput").value = button.dataset.prompt || "";
      $("#chatInput").focus();
      if (button.closest(".service-actions")) {
        setView("copilot");
      }
    });
  });
  $("#chatForm").addEventListener("submit", submitChat);
  $("#recommendForm").addEventListener("submit", submitRecommendation);
  $("#publicDataForm").addEventListener("submit", searchPublicData);
  $("#runEvalButton").addEventListener("click", runEvaluation);
  $("#adminContextForm").addEventListener("submit", applyAdminContext);
}

async function loadBaseData() {
  const [dashboard, health] = await Promise.all([api("/api/dashboard"), api("/api/health")]);
  state.dashboard = dashboard;
  state.health = health;
  state.products = dashboard.products || [];
  state.activeProductId = state.activeProductId || state.products[0]?.id || "";
  $("#runtimeStatus").textContent = health.llm.configured ? health.llm.model : "offline";
  renderProductSelect();
  renderServiceContext();
  renderConsole();
}

function renderProductSelect() {
  $("#productSelect").innerHTML = state.products
    .map(
      (product) => `
        <option value="${escapeHtml(product.id)}" ${product.id === state.activeProductId ? "selected" : ""}>
          ${escapeHtml(product.name)}
        </option>
      `
    )
    .join("");
}

function activeProduct() {
  return state.products.find((product) => product.id === state.activeProductId) || state.products[0];
}

function renderServiceContext() {
  const product = activeProduct();
  if (!product) return;
  $("#serviceProductName").textContent = product.name;
  $("#serviceProductMeta").textContent = `${product.brand} · ${product.category} · ${priceLabel(product)}`;
  $("#serviceProductTags").innerHTML = (product.features || [])
    .slice(0, 4)
    .map((feature) => `<span>${escapeHtml(feature)}</span>`)
    .join("");
  $("#serviceStatus").textContent = "智能客服接待中";
}

function setView(viewName) {
  const [title, label] = viewTitles[viewName] || viewTitles.console;
  $("#pageTitle").textContent = title;
  $("#contextLabel").textContent = label;
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === viewName));
  $$(".view").forEach((view) => view.classList.remove("active"));
  $(`#${viewName}View`).classList.add("active");
  if (viewName === "products") renderProductViews();
  if (viewName === "copilot") renderServiceContext();
  if (viewName === "knowledge") loadKnowledge();
  if (viewName === "evaluation") runEvaluation();
  if (viewName === "admin") loadEnterprise();
}

async function refreshCurrentView() {
  await loadBaseData();
  const active = $(".nav-item.active")?.dataset.view || "console";
  if (active === "products") await renderProductViews();
  if (active === "knowledge") await loadKnowledge();
  if (active === "evaluation") await runEvaluation();
  if (active === "admin") await loadEnterprise();
}

function renderConsole() {
  const dashboard = state.dashboard;
  const health = state.health;
  const llmText = health.llm.configured ? health.llm.model : "offline baseline";
  $("#kpiGrid").innerHTML = [
    ["商品数", state.products.length],
    ["评论数", dashboard.total_reviews],
    ["大模型", llmText],
    ["向量库", health.vector_store.active_backend],
  ].map(renderKpi).join("");

  $("#productCount").textContent = `${state.products.length} products`;
  $("#portfolioList").innerHTML = state.products.map(renderPortfolioItem).join("");

  const retrieval = dashboard.retrieval || {};
  $("#pipelineList").innerHTML = [
    ["Intent Router", `${dashboard.agent_count || 0} agents`],
    ["Keyword Recall", retrieval.keyword_backend || "bm25"],
    ["Vector Recall", `${retrieval.vector_backend || "-"} / ${retrieval.embedding || "-"}`],
    ["Rerank", retrieval.reranker || "-"],
    ["Governance", dashboard.enterprise?.auth?.mode || "-"],
  ].map(([label, value]) => `
    <div class="pipeline-row">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
    </div>
  `).join("");
}

function renderKpi([label, value]) {
  return `
    <div class="kpi">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
    </div>
  `;
}

function renderPortfolioItem(product) {
  const tags = (product.features || []).slice(0, 3).map((item) => `<span>${escapeHtml(item)}</span>`).join("");
  return `
    <button class="portfolio-item" data-product-id="${escapeHtml(product.id)}" onclick="selectProductFromPortfolio('${escapeHtml(product.id)}')">
      <div>
        <strong>${escapeHtml(product.name)}</strong>
        <p>${escapeHtml(product.brand)} · ${escapeHtml(product.category)} · ${escapeHtml(priceLabel(product))}</p>
      </div>
      <div class="tag-row">${tags}</div>
    </button>
  `;
}

window.selectProductFromPortfolio = async (productId) => {
  state.activeProductId = productId;
  $("#productSelect").value = productId;
  setView("products");
};

async function renderProductViews() {
  if (!state.activeProductId) return;
  await Promise.all([loadInsights(), loadGraph()]);
}

async function loadInsights() {
  const productId = state.activeProductId;
  const insights = await api(`/api/insights?product_id=${encodeURIComponent(productId)}`);
  $("#insightMeta").textContent = `${insights.count} reviews`;
  $("#insightKpis").innerHTML = [
    ["平均评分", insights.average_rating],
    ["正向", insights.sentiment_distribution["正向"] || 0],
    ["负向", insights.sentiment_distribution["负向"] || 0],
    ["关注方面", insights.top_aspects.length],
  ].map(renderMiniMetric).join("");
  $("#aspectBars").innerHTML = insights.top_aspects.map(renderAspectBar).join("");
}

function renderMiniMetric([label, value]) {
  return `
    <div class="mini-metric">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
    </div>
  `;
}

function renderAspectBar(item) {
  const total = Math.max(item.total, 1);
  return `
    <div class="bar-row">
      <div class="bar-label">
        <span>${escapeHtml(item.aspect)}</span>
        <span>${item.total} 条</span>
      </div>
      <div class="bar-track">
        <div class="bar-pos" style="width:${(item.positive / total) * 100}%"></div>
        <div class="bar-neu" style="width:${(item.neutral / total) * 100}%"></div>
        <div class="bar-neg" style="width:${(item.negative / total) * 100}%"></div>
      </div>
    </div>
  `;
}

function addMessage(role, text) {
  const item = document.createElement("div");
  item.className = `message ${role}`;
  item.textContent = text;
  $("#chatMessages").appendChild(item);
  $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
  return item;
}

async function submitChat(event) {
  event.preventDefault();
  const input = $("#chatInput");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  addMessage("user", message);
  const assistant = addMessage("assistant", "正在处理...");
  try {
    await streamChat(message, assistant);
  } catch (error) {
    assistant.textContent = `请求失败：${error.message}`;
  }
}

async function streamChat(message, assistant) {
  renderAgent(null);
  renderMetrics(null);
  renderSupervisor(null);
  renderSources([]);
  const response = await fetch("/api/chat/stream", {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify({
      message,
      product_id: state.activeProductId,
      session_id: state.sessionId,
    }),
  });
  if (!response.ok || !response.body) {
    throw new Error(`stream ${response.status}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let answer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const packets = buffer.split("\n\n");
    buffer = packets.pop() || "";
    for (const packet of packets) {
      const event = parseSsePacket(packet);
      if (!event) continue;
      if (event.event === "meta") {
        state.sessionId = event.data.session_id || state.sessionId;
        localStorage.setItem("retailmind_session_id", state.sessionId);
        $("#sessionStatus").textContent = state.sessionId.slice(0, 8);
        $("#intentBadge").textContent = event.data.intent?.label || "意图";
        renderAgent(event.data.agent);
        renderMetrics(event.data.metrics);
        renderSupervisor(event.data.supervisor);
        renderSources(event.data.sources || []);
        assistant.textContent = "";
      }
      if (event.event === "step") updateStep(event.data);
      if (event.event === "sources") renderSources(event.data || []);
      if (event.event === "token") {
        answer += event.data.text || "";
        assistant.textContent = answer;
      }
      if (event.event === "done") {
        assistant.textContent = event.data.answer || answer;
        renderAgent(event.data.agent, true);
        renderMetrics(event.data.metrics);
        renderSupervisor(event.data.supervisor);
        renderSources(event.data.sources || []);
      }
      $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
    }
  }
}

function parseSsePacket(packet) {
  const eventLine = packet.split("\n").find((line) => line.startsWith("event:"));
  const dataLine = packet.split("\n").find((line) => line.startsWith("data:"));
  if (!eventLine || !dataLine) return null;
  return {
    event: eventLine.slice(6).trim(),
    data: JSON.parse(dataLine.slice(5).trim()),
  };
}

function renderAgent(agent, done = false) {
  if (!agent) {
    $("#agentSummary").textContent = "等待问题";
    $("#agentSteps").innerHTML = "";
    return;
  }
  $("#agentSummary").textContent = `${agent.label}：${agent.description}`;
  $("#agentSteps").innerHTML = (agent.steps || []).map((step) => `
    <div class="step ${done ? "done" : ""}" data-step="${escapeHtml(step.name)}">
      <span></span>${escapeHtml(step.label)}
    </div>
  `).join("");
}

function updateStep(step) {
  if (!step?.name) return;
  $$(".step").forEach((item) => {
    if (item.dataset.step === step.name) item.classList.add("active", "done");
  });
}

function renderMetrics(metrics) {
  if (!metrics) {
    $("#ragMetrics").innerHTML = "";
    return;
  }
  $("#ragMetrics").innerHTML = [
    ["证据数", metrics.source_count],
    ["查询覆盖", toPercent(metrics.query_coverage)],
    ["忠实度", toPercent(metrics.answer_groundedness)],
    ["多样性", toPercent(metrics.source_diversity)],
  ].map(renderMiniMetric).join("");
}

function renderSupervisor(supervisor) {
  if (!supervisor) {
    $("#supervisorTrace").innerHTML = '<div class="empty">等待 Supervisor 编排</div>';
    $("#compliancePanel").innerHTML = "";
    $("#serviceStatus").textContent = "智能客服接待中";
    return;
  }
  const routing = supervisor.routing || {};
  const trace = supervisor.trace || {};
  const compliance = supervisor.compliance || {};
  const tools = supervisor.tool_calls || [];
  const spans = trace.spans || [];
  const ticketCall = tools.find((tool) => tool.name === "ticket_create");
  if (ticketCall) {
    $("#serviceStatus").textContent = `已创建工单 ${ticketCall.output?.ticket_id || ""}`.trim();
  } else if (compliance.action === "handoff") {
    $("#serviceStatus").textContent = "已转人工处理";
  } else if (supervisor.final_response) {
    $("#serviceStatus").textContent = "智能客服已回复";
  }
  $("#supervisorTrace").innerHTML = `
    <div class="trace-head">
      <div>
        <span>Trace</span>
        <strong>${escapeHtml(trace.trace_id || "-")}</strong>
      </div>
      <div>
        <span>Route</span>
        <strong>${escapeHtml(routing.decision || "-")}</strong>
      </div>
    </div>
    ${spans.map((span) => `
      <div class="trace-row">
        <span>${escapeHtml(span.name)}</span>
        <strong>${escapeHtml(span.duration_ms)} ms</strong>
      </div>
    `).join("")}
    ${tools.map((tool) => `
      <div class="trace-row tool">
        <span>${escapeHtml(tool.name)}</span>
        <strong>${escapeHtml(tool.status)}</strong>
      </div>
    `).join("")}
  `;
  $("#compliancePanel").innerHTML = `
    <div class="compliance ${compliance.passed ? "pass" : "block"}">
      <span>Compliance</span>
      <strong>${compliance.passed ? "通过" : "拦截"} · ${escapeHtml(compliance.risk_level || "-")}</strong>
      <p>${escapeHtml((compliance.issues || []).join("；") || routing.reason || "规则检查通过")}</p>
    </div>
  `;
}

function renderSources(sources) {
  if (!sources.length) {
    $("#sourceList").innerHTML = '<div class="empty">暂无证据</div>';
    return;
  }
  $("#sourceList").innerHTML = sources.map((source) => `
    <article class="source-item">
      <strong>${escapeHtml(source.title)}</strong>
      <p>${escapeHtml(source.source)} · score ${escapeHtml(source.score)}</p>
      <div>${escapeHtml(source.text)}</div>
    </article>
  `).join("");
}

async function submitRecommendation(event) {
  event.preventDefault();
  const query = $("#recommendInput").value.trim();
  if (!query) return;
  $("#recommendResults").innerHTML = '<div class="empty">正在生成推荐...</div>';
  const result = await api("/api/recommend", {
    method: "POST",
    body: JSON.stringify({ query }),
  });
  $("#recommendResults").innerHTML = (result.results || []).map((item) => {
    const product = item.product;
    const tags = (item.top_aspects || []).map((aspect) => `<span>${escapeHtml(aspect.aspect)}</span>`).join("");
    return `
      <article class="result-item">
        <div class="result-head">
          <strong>${escapeHtml(product.name)}</strong>
          <span>${escapeHtml(priceLabel(product))} · ${item.average_rating} 分</span>
        </div>
        <p>${escapeHtml((item.reasons || [])[0] || "语义匹配度较高。")}</p>
        <div class="tag-row">${tags}</div>
      </article>
    `;
  }).join("");
}

async function loadGraph() {
  const graph = await api(`/api/graph?product_id=${encodeURIComponent(state.activeProductId)}`);
  $("#graphMeta").textContent = `${graph.nodes.length} nodes / ${graph.edges.length} edges`;
  drawGraph(graph);
}

function drawGraph(graph) {
  const svg = $("#graphSvg");
  const width = 960;
  const height = 420;
  const center = { x: width / 2, y: height / 2 };
  const nodes = graph.nodes.map((node, index) => {
    const radius = node.kind === "product" ? 0 : 130 + (index % 3) * 38;
    const angle = (Math.PI * 2 * index) / Math.max(graph.nodes.length - 1, 1);
    return {
      ...node,
      x: node.kind === "product" ? center.x : center.x + Math.cos(angle) * radius,
      y: node.kind === "product" ? center.y : center.y + Math.sin(angle) * radius,
    };
  });
  const nodeMap = new Map(nodes.map((node) => [node.id, node]));
  const colors = {
    product: "#111827",
    brand: "#2563eb",
    category: "#0f766e",
    feature: "#64748b",
    aspect: "#b45309",
  };
  const edges = graph.edges.map((edge) => {
    const source = nodeMap.get(edge.source);
    const target = nodeMap.get(edge.target);
    if (!source || !target) return "";
    return `<line class="edge" x1="${source.x}" y1="${source.y}" x2="${target.x}" y2="${target.y}" />`;
  }).join("");
  const nodeMarkup = nodes.map((node) => `
    <g class="node">
      <circle cx="${node.x}" cy="${node.y}" r="${node.kind === "product" ? 24 : 16}" fill="${colors[node.kind] || "#64748b"}"></circle>
      <text x="${node.x + 22}" y="${node.y + 4}">${escapeHtml(node.label)}</text>
    </g>
  `).join("");
  svg.innerHTML = edges + nodeMarkup;
}

async function loadKnowledge() {
  const [health, knowledge, sources] = await Promise.all([
    api("/api/health"),
    api("/api/knowledge"),
    api("/api/public/sources"),
  ]);
  $("#healthPanel").innerHTML = [
    ["服务", health.status],
    ["向量库", health.vector_store.active_backend],
    ["Embedding", health.vector_store.embedding],
    ["Reranker", health.reranker.active_backend],
  ].map(renderMiniMetric).join("");
  $("#documentCount").textContent = `${knowledge.documents.length} docs`;
  $("#documentList").innerHTML = knowledge.documents.map((doc) => `
    <article class="document-item">
      <strong>${escapeHtml(doc.title)}</strong>
      <p>${escapeHtml(doc.source)} · ${escapeHtml(doc.product_id)}</p>
      <div>${escapeHtml(doc.text)}</div>
    </article>
  `).join("");
  $("#publicSources").innerHTML = (sources.sources || []).map((source) => `
    <article class="source-item">
      <strong>${escapeHtml(source.name)}</strong>
      <p>${escapeHtml(source.auth)} · ${escapeHtml(source.license)}</p>
      <div>${escapeHtml(source.description)}</div>
    </article>
  `).join("");
}

async function rebuildIndex() {
  $("#rebuildResult").textContent = "正在重建索引...";
  const result = await api("/api/ingest/rebuild", {
    method: "POST",
    body: JSON.stringify({}),
  });
  $("#rebuildResult").textContent = `索引已重建：${result.document_count} docs / ${result.vector_store.active_backend}`;
  await refreshCurrentView();
}

async function searchPublicData(event) {
  event.preventDefault();
  const query = $("#publicDataInput").value.trim();
  if (!query) return;
  $("#publicResults").innerHTML = '<div class="empty">正在查询公开数据...</div>';
  try {
    const result = await api("/api/public/search", {
      method: "POST",
      body: JSON.stringify({ query, source_id: "open_food_facts", limit: 6 }),
    });
    $("#publicResults").innerHTML = `
      <article class="source-item">
        <strong>找到 ${escapeHtml(result.count)} 个公开商品</strong>
        <p>${escapeHtml(result.source.name)} · ${escapeHtml(query)}</p>
        <button type="button" id="importPublicButton">导入并重建索引</button>
      </article>
      ${(result.products || []).map((product) => `
        <article class="document-item">
          <strong>${escapeHtml(product.name)}</strong>
          <p>${escapeHtml(product.brand)} · ${escapeHtml(product.category)}</p>
        </article>
      `).join("")}
    `;
    $("#importPublicButton").addEventListener("click", () => importPublicData(query));
  } catch (error) {
    $("#publicResults").innerHTML = `<div class="empty">查询失败：${escapeHtml(error.message)}</div>`;
  }
}

async function importPublicData(query) {
  $("#publicResults").innerHTML = '<div class="empty">正在导入并重建索引...</div>';
  const result = await api("/api/public/import", {
    method: "POST",
    body: JSON.stringify({ query, source_id: "open_food_facts", limit: 6 }),
  });
  $("#publicResults").innerHTML = `<div class="notice">导入完成：新增 ${result.imported}，跳过 ${result.skipped}</div>`;
  await loadBaseData();
  await loadKnowledge();
}

async function runEvaluation() {
  $("#evalSummary").innerHTML = '<div class="empty">正在运行评估...</div>';
  $("#evalResults").innerHTML = "";
  const report = await api("/api/eval");
  $("#evalSummary").innerHTML = [
    ["用例数", report.case_count],
    ["命中率", toPercent(report.expected_product_hit_rate)],
    ["查询覆盖", toPercent(report.avg_query_coverage)],
    ["忠实度", toPercent(report.avg_answer_groundedness)],
  ].map(renderMiniMetric).join("");
  $("#evalResults").innerHTML = report.results.map((item) => `
    <article class="result-item">
      <div class="result-head">
        <strong>${escapeHtml(item.id)}</strong>
        <span>${item.metrics.expected_product_hit === false ? "需要优化" : "通过"}</span>
      </div>
      <p>${escapeHtml(item.query)}</p>
    </article>
  `).join("");
}

async function applyAdminContext(event) {
  event.preventDefault();
  state.tenantId = $("#tenantInput").value.trim() || "demo";
  state.userId = $("#userInput").value.trim() || "operator";
  localStorage.setItem("retailmind_tenant_id", state.tenantId);
  localStorage.setItem("retailmind_user_id", state.userId);
  const apiKey = $("#apiKeyInput").value.trim();
  if (apiKey) localStorage.setItem("retailmind_api_key", apiKey);
  else localStorage.removeItem("retailmind_api_key");
  await loadEnterprise();
}

async function loadEnterprise() {
  $("#enterpriseSummary").innerHTML = '<div class="empty">正在加载治理数据...</div>';
  try {
    const [config, usage, audit] = await Promise.all([
      api("/api/admin/config"),
      api("/api/admin/usage"),
      api("/api/admin/audit?limit=20"),
    ]);
    const tools = await api("/api/tools");
    $("#enterpriseSummary").innerHTML = [
      ["鉴权模式", config.auth.mode],
      ["API Key", config.auth.api_key_count],
      ["活跃租户", config.tenant.active_count],
      ["事件总数", usage.total_events],
    ].map(renderKpi).join("");
    $("#enterprisePolicy").innerHTML = [
      ["限流", `${config.limits.rate_limit_per_minute} req/min`],
      ["审计保留", `${config.limits.audit_retention} events`],
      ["来源强制", config.policy.source_required ? "开启" : "关闭"],
      ["公开导入", config.policy.public_data_import ? "开启" : "关闭"],
    ].map(([label, value]) => `
      <div class="policy-item">
        <span>${escapeHtml(label)}</span>
        <strong>${escapeHtml(value)}</strong>
      </div>
    `).join("");
    $("#enterpriseUsage").innerHTML = Object.entries(usage.actions || {}).map(([action, count]) => `
      <div class="usage-row">
        <span>${escapeHtml(action)}</span>
        <strong>${escapeHtml(count)}</strong>
      </div>
    `).join("") || '<div class="empty">暂无请求</div>';
    $("#toolRegistry").innerHTML = (tools.tools || []).map((tool) => `
      <article class="tool-item">
        <strong>${escapeHtml(tool.name)}</strong>
        <p>${escapeHtml(tool.description)}</p>
      </article>
    `).join("");
    $("#auditCount").textContent = `${audit.count} events`;
    $("#auditList").innerHTML = (audit.events || []).map((event) => `
      <article class="audit-item">
        <div class="result-head">
          <strong>${escapeHtml(event.action)}</strong>
          <span>${escapeHtml(event.status)}</span>
        </div>
        <p>${escapeHtml(event.tenant_id)} · ${escapeHtml(event.user_id)} · ${new Date(event.timestamp).toLocaleString()}</p>
      </article>
    `).join("");
  } catch (error) {
    $("#enterpriseSummary").innerHTML = `<div class="empty">治理接口访问失败：${escapeHtml(error.message)}</div>`;
    $("#toolRegistry").innerHTML = "";
  }
}

init().catch((error) => {
  document.body.innerHTML = `<pre>RetailMind 初始化失败：${escapeHtml(error.message)}</pre>`;
});
