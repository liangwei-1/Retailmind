const state = {
  products: [],
  activeProductId: null,
  lastSources: [],
  sessionId: localStorage.getItem("retailmind_session_id") || createSessionId(),
  agentSteps: [],
  tenantId: localStorage.getItem("retailmind_tenant_id") || "demo",
  userId: localStorage.getItem("retailmind_user_id") || "operator",
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

localStorage.setItem("retailmind_session_id", state.sessionId);

function createSessionId() {
  if (window.crypto?.randomUUID) {
    return window.crypto.randomUUID();
  }
  return `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

async function api(path, options = {}) {
  const requestOptions = {
    ...options,
    headers: apiHeaders(options.headers || {}),
  };
  const response = await fetch(path, {
    ...requestOptions,
  });
  if (!response.ok) {
    throw new Error(`API ${path} failed: ${response.status}`);
  }
  return response.json();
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

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function setActiveView(viewName) {
  $$(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.view === viewName));
  $$(".view").forEach((view) => view.classList.remove("active"));
  $(`#${viewName}View`).classList.add("active");
  if (viewName === "graph") {
    loadGraph();
  }
  if (viewName === "knowledge") {
    loadKnowledge();
  }
  if (viewName === "enterprise") {
    loadEnterprise();
  }
}

async function init() {
  const dashboard = await api("/api/dashboard");
  const health = await api("/api/health");
  state.products = dashboard.products;
  state.activeProductId = state.products[0]?.id;
  $("#sessionStatus").textContent = `Session: ${state.sessionId.slice(0, 8)}`;
  $("#llmStatus").textContent = `LLM: ${dashboard.llm_model} / ${health.vector_store.active_backend}`;
  $("#reviewCount").textContent = `${dashboard.total_reviews} reviews`;
  $("#tenantInput").value = state.tenantId;
  $("#userInput").value = state.userId;
  $("#apiKeyInput").value = localStorage.getItem("retailmind_api_key") || "";
  renderProducts();
  await selectProduct(state.activeProductId);
  bindEvents();
  addMessage("assistant", "你好，我是 RetailMind。你可以问商品适用场景、评论口碑、售后风险，也可以切到其他标签看推荐和知识图谱。");
}

function bindEvents() {
  $$(".tab").forEach((tab) => {
    tab.addEventListener("click", () => setActiveView(tab.dataset.view));
  });

  $$(".quick-prompts button").forEach((button) => {
    button.addEventListener("click", () => {
      $("#chatInput").value = button.dataset.prompt || "";
      $("#chatInput").focus();
    });
  });

  $("#chatForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("#chatInput");
    const message = input.value.trim();
    if (!message) return;
    input.value = "";
    addMessage("user", message);
    const assistantMessage = addMessage("assistant", "");
    try {
      await streamChat(message, assistantMessage);
    } catch (error) {
      replaceLastAssistantMessage(`请求失败：${error.message}`);
    }
  });

  $("#recommendForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    await runRecommendation();
  });

  $("#analyzeForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    await runAnalysis();
  });

  $("#runEvalButton").addEventListener("click", runEvaluation);
  $("#rebuildIndexButton").addEventListener("click", rebuildIndex);
  $("#publicDataForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    await searchPublicData();
  });
  $("#refreshEnterpriseButton").addEventListener("click", loadEnterprise);
  $("#enterpriseContextForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    state.tenantId = $("#tenantInput").value.trim() || "demo";
    state.userId = $("#userInput").value.trim() || "operator";
    localStorage.setItem("retailmind_tenant_id", state.tenantId);
    localStorage.setItem("retailmind_user_id", state.userId);
    const apiKey = $("#apiKeyInput").value.trim();
    if (apiKey) {
      localStorage.setItem("retailmind_api_key", apiKey);
    } else {
      localStorage.removeItem("retailmind_api_key");
    }
    await loadEnterprise();
  });
}

function renderProducts() {
  $("#productList").innerHTML = state.products
    .map((product, index) => {
      const featureTags = product.features
        .slice(0, 2)
        .map((feature) => `<span>${escapeHtml(feature)}</span>`)
        .join("");
      return `
        <button class="product-item ${product.id === state.activeProductId ? "active" : ""}" data-product-id="${product.id}">
          <div class="product-rank">${String(index + 1).padStart(2, "0")}</div>
          <div class="product-body">
            <div class="product-name">${escapeHtml(product.name)}</div>
            <div class="product-meta">${escapeHtml(product.category)} · ${escapeHtml(priceLabel(product))} · ${product.summary.average_rating} 分</div>
            <div class="product-tags">${featureTags}</div>
          </div>
        </button>
      `;
    })
    .join("");
  $$(".product-item").forEach((item) => {
    item.addEventListener("click", () => selectProduct(item.dataset.productId));
  });
}

function priceLabel(product) {
  return Number(product.price) > 0 ? `¥${product.price}` : "公开数据";
}

async function selectProduct(productId) {
  if (!productId) return;
  state.activeProductId = productId;
  renderProducts();
  const product = state.products.find((item) => item.id === productId);
  $("#activeProductName").textContent = `${product.brand} / ${product.category}`;
  $("#activeProductTitle").textContent = product.name;
  await loadInsights(productId);
  await loadGraph();
  renderSources([], { label: "等待提问" });
  renderMetrics(null);
  renderAgent(null);
}

async function loadInsights(productId) {
  const insights = await api(`/api/insights?product_id=${encodeURIComponent(productId)}`);
  $("#avgRating").textContent = insights.average_rating;
  $("#insightCount").textContent = insights.count;
  $("#positiveCount").textContent = insights.sentiment_distribution["正向"] || 0;
  $("#negativeCount").textContent = insights.sentiment_distribution["负向"] || 0;
  renderAspectBars(insights.top_aspects);
  renderList("#prosList", insights.pros);
  renderList("#consList", insights.cons.length ? insights.cons : ["当前负向评论较少，建议继续收集真实反馈。"]);
}

function renderAspectBars(aspects) {
  $("#aspectBars").innerHTML = aspects
    .map((item) => {
      const total = Math.max(item.total, 1);
      const positive = Math.max(item.positive, 0.2);
      const neutral = Math.max(item.neutral, 0.2);
      const negative = Math.max(item.negative, 0.2);
      return `
        <div class="bar-row">
          <div class="bar-label">
            <span>${escapeHtml(item.aspect)}</span>
            <span>${item.total} 条</span>
          </div>
          <div class="bar-track" style="--positive:${positive}fr;--neutral:${neutral}fr;--negative:${negative}fr">
            <div class="bar-pos" title="正向 ${item.positive}/${total}"></div>
            <div class="bar-neu" title="中性 ${item.neutral}/${total}"></div>
            <div class="bar-neg" title="负向 ${item.negative}/${total}"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderList(selector, items) {
  $(selector).innerHTML = items.map((item) => `<li>${escapeHtml(item)}</li>`).join("");
}

function addMessage(role, text) {
  const wrapper = document.createElement("div");
  wrapper.className = `message ${role}`;
  wrapper.textContent = text;
  $("#chatMessages").appendChild(wrapper);
  $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
  return wrapper;
}

function replaceLastAssistantMessage(text) {
  const messages = $$(".message.assistant");
  const last = messages[messages.length - 1];
  if (last) {
    last.textContent = text;
  }
}

async function streamChat(message, assistantMessage) {
  assistantMessage.textContent = "正在检索商品资料、FAQ 和评论...";
  renderMetrics(null);
  renderAgent({ label: "处理中", description: "正在准备 Agent 工作流", steps: [] });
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
    throw new Error(`stream failed: ${response.status}`);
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
        $("#sessionStatus").textContent = `Session: ${state.sessionId.slice(0, 8)}`;
        renderSources(event.data.sources || [], event.data.intent);
        renderMetrics(event.data.metrics);
        renderAgent(event.data.agent);
        assistantMessage.textContent = "";
      }
      if (event.event === "step") {
        updateAgentStep(event.data);
      }
      if (event.event === "sources") {
        renderSources(event.data || [], null);
      }
      if (event.event === "token") {
        answer += event.data.text || "";
        assistantMessage.textContent = answer;
        $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
      }
      if (event.event === "done") {
        if (event.data.answer) {
          assistantMessage.textContent = event.data.answer;
        }
        renderSources(event.data.sources || [], event.data.intent);
        renderMetrics(event.data.metrics);
        renderAgent(event.data.agent, true);
      }
    }
  }
}

function parseSsePacket(packet) {
  const lines = packet.split("\n");
  const eventLine = lines.find((line) => line.startsWith("event:"));
  const dataLine = lines.find((line) => line.startsWith("data:"));
  if (!eventLine || !dataLine) return null;
  return {
    event: eventLine.slice(6).trim(),
    data: JSON.parse(dataLine.slice(5).trim()),
  };
}

function renderMetrics(metrics) {
  if (!metrics) {
    $("#ragMetrics").innerHTML = "";
    return;
  }
  const items = [
    ["证据数", metrics.source_count],
    ["查询覆盖", toPercent(metrics.query_coverage)],
    ["答案忠实度", toPercent(metrics.answer_groundedness)],
    ["来源多样性", toPercent(metrics.source_diversity)],
  ];
  $("#ragMetrics").innerHTML = items
    .map(
      ([label, value]) => `
        <div class="metric-chip">
          <span>${escapeHtml(label)}</span>
          <strong>${escapeHtml(value)}</strong>
        </div>
      `
    )
    .join("");
}

function renderAgent(agent, complete = false) {
  if (!agent) {
    $("#agentSummary").textContent = "等待提问";
    $("#agentSteps").innerHTML = "";
    state.agentSteps = [];
    return;
  }
  $("#agentSummary").textContent = `${agent.label || "Agent"}：${agent.description || ""}`;
  state.agentSteps = agent.steps || [];
  $("#agentSteps").innerHTML = state.agentSteps
    .map(
      (step) => `
        <div class="agent-step ${complete ? "done" : ""}" data-step="${escapeHtml(step.name)}">
          ${escapeHtml(step.label)}
        </div>
      `
    )
    .join("");
}

function updateAgentStep(step) {
  if (!step?.name) return;
  $$(".agent-step").forEach((item) => {
    if (item.dataset.step === step.name) {
      item.classList.add("active", "done");
    }
  });
}

function toPercent(value) {
  if (value === null || value === undefined) return "-";
  return `${Math.round(Number(value) * 100)}%`;
}

function renderSources(sources, intent) {
  if (intent) {
    $("#intentBadge").textContent = intent?.label || "意图";
  }
  state.lastSources = sources || [];
  if (!sources || sources.length === 0) {
    $("#sourceList").innerHTML = '<div class="source-item">暂无检索证据。</div>';
    return;
  }
  $("#sourceList").innerHTML = sources
    .map(
      (source) => `
        <div class="source-item">
          <div class="source-title">${escapeHtml(source.title)}</div>
          <div class="source-meta">${escapeHtml(source.source)} · score ${source.score}</div>
          <div>${escapeHtml(source.text)}</div>
        </div>
      `
    )
    .join("");
}

async function runRecommendation() {
  const query = $("#recommendInput").value.trim();
  if (!query) return;
  $("#recommendResults").innerHTML = '<div class="source-item">正在进行语义召回...</div>';
  const result = await api("/api/recommend", {
    method: "POST",
    body: JSON.stringify({ query }),
  });
  $("#recommendResults").innerHTML = result.results
    .map((item) => {
      const product = item.product;
      const tags = item.top_aspects.map((aspect) => `<span class="tag">${escapeHtml(aspect.aspect)}</span>`).join("");
      const reasons = item.reasons.map((reason) => `<li>${escapeHtml(reason)}</li>`).join("");
      return `
        <div class="recommend-item">
          <div class="recommend-title">
            <span>${escapeHtml(product.name)}</span>
            <span>${escapeHtml(priceLabel(product))} / ${item.average_rating} 分</span>
          </div>
          <ul>${reasons}</ul>
          <div class="tag-row">${tags}</div>
        </div>
      `;
    })
    .join("");
}

async function runAnalysis() {
  const text = $("#analysisInput").value.trim();
  if (!text) return;
  const result = await api("/api/analyze", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
  $("#analysisResult").textContent = JSON.stringify(result, null, 2);
}

async function runEvaluation() {
  $("#evalSummary").innerHTML = '<div class="source-item">正在运行 RAG 评估...</div>';
  $("#evalResults").innerHTML = "";
  const report = await api("/api/eval");
  $("#evalSummary").innerHTML = [
    ["用例数", report.case_count],
    ["商品命中率", toPercent(report.expected_product_hit_rate)],
    ["平均查询覆盖", toPercent(report.avg_query_coverage)],
    ["平均答案忠实度", toPercent(report.avg_answer_groundedness)],
  ]
    .map(
      ([label, value]) => `
        <div class="metric-chip">
          <span>${escapeHtml(label)}</span>
          <strong>${escapeHtml(value)}</strong>
        </div>
      `
    )
    .join("");
  $("#evalResults").innerHTML = report.results
    .map((item) => {
      const passed = item.metrics.expected_product_hit !== false;
      const keywords = Object.entries(item.metrics.required_keyword_hits || {})
        .map(([keyword, hit]) => `<span class="tag">${hit ? "✓" : "×"} ${escapeHtml(keyword)}</span>`)
        .join("");
      return `
        <div class="eval-item ${passed ? "pass" : "warn"}">
          <div class="recommend-title">
            <span>${escapeHtml(item.id)}</span>
            <span>${passed ? "商品命中" : "需要优化"}</span>
          </div>
          <p>${escapeHtml(item.query)}</p>
          <div class="tag-row">${keywords}</div>
        </div>
      `;
    })
    .join("");
}

async function loadKnowledge() {
  const [health, knowledge, sources] = await Promise.all([
    api("/api/health"),
    api("/api/knowledge"),
    api("/api/public/sources"),
  ]);
  renderHealth(health);
  renderPublicSources(sources.sources || []);
  $("#documentCount").textContent = `${knowledge.documents.length} docs`;
  $("#documentList").innerHTML = knowledge.documents
    .map(
      (document) => `
        <div class="document-item">
          <div class="source-title">${escapeHtml(document.title)}</div>
          <div class="source-meta">${escapeHtml(document.source)} · ${escapeHtml(document.product_id)}</div>
          <div>${escapeHtml(document.text)}</div>
        </div>
      `
    )
    .join("");
}

function renderPublicSources(sources) {
  $("#publicSources").innerHTML = sources
    .map(
      (source) => `
        <div class="source-item">
          <div class="source-title">${escapeHtml(source.name)}</div>
          <div class="source-meta">${escapeHtml(source.auth)} · ${escapeHtml(source.license)}</div>
          <div>${escapeHtml(source.description)}</div>
        </div>
      `
    )
    .join("");
}

function renderHealth(health) {
  const llmText = health.llm.configured ? `${health.llm.provider} / ${health.llm.model}` : "未配置 API Key";
  const items = [
    ["服务状态", health.status],
    ["大模型", llmText],
    ["向量库", health.vector_store.active_backend],
    ["Embedding", health.vector_store.embedding],
    ["Reranker", health.reranker.active_backend],
    ["文档数", health.data.documents],
  ];
  $("#healthPanel").innerHTML = items
    .map(
      ([label, value]) => `
        <div class="metric-chip">
          <span>${escapeHtml(label)}</span>
          <strong>${escapeHtml(value)}</strong>
        </div>
      `
    )
    .join("");
}

async function rebuildIndex() {
  $("#rebuildResult").innerHTML = '<div class="source-item">正在重建知识库索引...</div>';
  const result = await api("/api/ingest/rebuild", { method: "POST", body: JSON.stringify({}) });
  $("#rebuildResult").innerHTML = `
    <div class="source-item">
      <div class="source-title">索引已重建</div>
      <div class="source-meta">${escapeHtml(result.vector_store.active_backend)} · ${result.document_count} docs</div>
    </div>
  `;
  await loadKnowledge();
}

async function searchPublicData() {
  const query = $("#publicDataInput").value.trim();
  if (!query) return;
  $("#publicResults").innerHTML = '<div class="source-item">正在查询 Open Food Facts 公开商品数据...</div>';
  try {
    const result = await api("/api/public/search", {
      method: "POST",
      body: JSON.stringify({ query, source_id: "open_food_facts", limit: 6 }),
    });
    if (!result.products.length) {
      $("#publicResults").innerHTML = '<div class="source-item">没有找到匹配商品，可以换一个关键词。</div>';
      return;
    }
    $("#publicResults").innerHTML = `
      <div class="source-item">
        <div class="source-title">找到 ${result.count} 个公开商品</div>
        <div class="source-meta">${escapeHtml(result.source.name)} · 查询词 ${escapeHtml(query)}</div>
        <button type="button" id="importPublicButton">导入并重建索引</button>
      </div>
      ${result.products.map(renderPublicProduct).join("")}
    `;
    $("#importPublicButton").addEventListener("click", () => importPublicData(query));
  } catch (error) {
    $("#publicResults").innerHTML = `<div class="source-item">公开数据查询失败：${escapeHtml(error.message)}</div>`;
  }
}

function renderPublicProduct(product) {
  const tags = product.features.map((feature) => `<span class="tag">${escapeHtml(feature)}</span>`).join("");
  return `
    <div class="document-item">
      <div class="source-title">${escapeHtml(product.name)}</div>
      <div class="source-meta">${escapeHtml(product.brand)} · ${escapeHtml(product.category)} · ${escapeHtml(product.id)}</div>
      <div class="tag-row">${tags}</div>
    </div>
  `;
}

async function importPublicData(query) {
  $("#publicResults").innerHTML = '<div class="source-item">正在导入公开商品并重建索引...</div>';
  try {
    const result = await api("/api/public/import", {
      method: "POST",
      body: JSON.stringify({ query, source_id: "open_food_facts", limit: 6 }),
    });
    $("#publicResults").innerHTML = `
      <div class="source-item">
        <div class="source-title">导入完成</div>
        <div class="source-meta">新增 ${result.imported} 个，跳过 ${result.skipped} 个 · ${result.document_count} docs</div>
        <div>公开数据已加入当前运行时知识库，可以立即用于 RAG 问答和推荐。</div>
      </div>
    `;
    const dashboard = await api("/api/dashboard");
    state.products = dashboard.products;
    renderProducts();
    await loadKnowledge();
  } catch (error) {
    $("#publicResults").innerHTML = `<div class="source-item">导入失败：${escapeHtml(error.message)}</div>`;
  }
}

async function loadEnterprise() {
  $("#enterpriseSummary").innerHTML = '<div class="source-item">正在加载企业控制面...</div>';
  $("#enterprisePolicy").innerHTML = "";
  $("#enterpriseUsage").innerHTML = "";
  $("#auditList").innerHTML = "";
  $("#auditCount").textContent = "0 events";
  try {
    const [config, usage, audit] = await Promise.all([
      api("/api/admin/config"),
      api("/api/admin/usage"),
      api("/api/admin/audit?limit=24"),
    ]);
    renderEnterpriseSummary(config, usage);
    renderEnterprisePolicy(config);
    renderEnterpriseUsage(config, usage);
    renderAuditLog(audit);
  } catch (error) {
    $("#enterpriseSummary").innerHTML = `
      <div class="source-item warn-block">
        <div class="source-title">控制台访问失败</div>
        <div class="source-meta">请检查 API Key、租户或服务状态</div>
        <div>${escapeHtml(error.message)}</div>
      </div>
    `;
  }
}

function renderEnterpriseSummary(config, usage) {
  const auth = config.auth || {};
  const tenant = config.tenant || {};
  const items = [
    ["鉴权模式", auth.mode || "-"],
    ["API Key 数", auth.api_key_count ?? 0],
    ["活跃租户", tenant.active_count ?? 1],
    ["审计事件", usage.total_events ?? 0],
  ];
  $("#enterpriseSummary").innerHTML = items
    .map(
      ([label, value]) => `
        <div class="enterprise-kpi">
          <span>${escapeHtml(label)}</span>
          <strong>${escapeHtml(value)}</strong>
        </div>
      `
    )
    .join("");
}

function renderEnterprisePolicy(config) {
  const auth = config.auth || {};
  const policy = config.policy || {};
  const limits = config.limits || {};
  const rows = [
    ["租户 Header", auth.tenant_header],
    ["用户 Header", auth.user_header],
    ["限流", `${limits.rate_limit_per_minute || 0} req/min`],
    ["审计保留", `${limits.audit_retention || 0} events`],
    ["来源强制", policy.source_required ? "开启" : "关闭"],
    ["PII 脱敏", policy.pii_redaction ? "开启" : "关闭"],
    ["离线兜底", policy.offline_fallback ? "开启" : "关闭"],
    ["公开数据导入", policy.public_data_import ? "开启" : "关闭"],
  ];
  $("#enterprisePolicy").innerHTML = rows.map(renderPolicyItem).join("");
}

function renderPolicyItem([label, value]) {
  return `
    <div class="policy-item">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value ?? "-")}</strong>
    </div>
  `;
}

function renderEnterpriseUsage(config, usage) {
  const actionRows = Object.entries(usage.actions || {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, 8);
  const tenantRows = (config.tenant?.active || []).slice(0, 6);
  $("#enterpriseUsage").innerHTML = `
    <div class="usage-card">
      <div class="source-title">动作分布</div>
      ${actionRows.length ? actionRows.map(([action, count]) => `
        <div class="usage-row">
          <span>${escapeHtml(action)}</span>
          <strong>${escapeHtml(count)}</strong>
        </div>
      `).join("") : '<div class="source-meta">暂无请求</div>'}
    </div>
    <div class="usage-card">
      <div class="source-title">租户分布</div>
      ${tenantRows.map((item) => `
        <div class="usage-row">
          <span>${escapeHtml(item.tenant_id)}</span>
          <strong>${escapeHtml(item.events)}</strong>
        </div>
      `).join("")}
    </div>
    <div class="usage-card">
      <div class="source-title">平均耗时</div>
      ${Object.entries(usage.latency_ms || {}).slice(0, 6).map(([action, latency]) => `
        <div class="usage-row">
          <span>${escapeHtml(action)}</span>
          <strong>${escapeHtml(latency)} ms</strong>
        </div>
      `).join("") || '<div class="source-meta">等待业务请求</div>'}
    </div>
  `;
}

function renderAuditLog(audit) {
  const events = audit.events || [];
  $("#auditCount").textContent = `${events.length} events`;
  if (!events.length) {
    $("#auditList").innerHTML = '<div class="source-item">暂无审计记录。</div>';
    return;
  }
  $("#auditList").innerHTML = events
    .map((event) => {
      const metadata = Object.keys(event.metadata || {}).length
        ? JSON.stringify(event.metadata)
        : "no metadata";
      return `
        <div class="audit-item ${event.status === "error" ? "error" : ""}">
          <div class="audit-main">
            <strong>${escapeHtml(event.action)}</strong>
            <span>${escapeHtml(event.status)}</span>
          </div>
          <div class="source-meta">${escapeHtml(event.tenant_id)} · ${escapeHtml(event.user_id)} · ${escapeHtml(formatTime(event.timestamp))}</div>
          <div class="audit-meta">${escapeHtml(metadata)}</div>
        </div>
      `;
    })
    .join("");
}

function formatTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

async function loadGraph() {
  if (!state.activeProductId) return;
  const graph = await api(`/api/graph?product_id=${encodeURIComponent(state.activeProductId)}`);
  $("#graphMeta").textContent = `${graph.nodes.length} nodes / ${graph.edges.length} edges`;
  drawGraph(graph);
}

function drawGraph(graph) {
  const svg = $("#graphSvg");
  const width = 900;
  const height = 500;
  const center = { x: width / 2, y: height / 2 };
  const nodes = graph.nodes.map((node, index) => {
    const radius = node.kind === "product" ? 0 : 160 + (index % 3) * 42;
    const angle = (Math.PI * 2 * index) / Math.max(graph.nodes.length - 1, 1);
    return {
      ...node,
      x: node.kind === "product" ? center.x : center.x + Math.cos(angle) * radius,
      y: node.kind === "product" ? center.y : center.y + Math.sin(angle) * radius,
    };
  });
  const nodeMap = new Map(nodes.map((node) => [node.id, node]));
  const colors = {
    product: "#0f766e",
    brand: "#2563eb",
    category: "#7c3aed",
    feature: "#15803d",
    aspect: "#b45309",
  };
  const edges = graph.edges
    .map((edge) => {
      const source = nodeMap.get(edge.source);
      const target = nodeMap.get(edge.target);
      if (!source || !target) return "";
      const labelX = (source.x + target.x) / 2;
      const labelY = (source.y + target.y) / 2;
      return `
        <line class="edge" x1="${source.x}" y1="${source.y}" x2="${target.x}" y2="${target.y}" />
        <text class="edge-label" x="${labelX}" y="${labelY}">${escapeHtml(edge.label)}</text>
      `;
    })
    .join("");
  const nodeMarkup = nodes
    .map(
      (node) => `
        <g class="node">
          <circle cx="${node.x}" cy="${node.y}" r="${node.kind === "product" ? 28 : 18}" fill="${colors[node.kind] || "#64748b"}"></circle>
          <text x="${node.x + 24}" y="${node.y + 4}">${escapeHtml(node.label)}</text>
        </g>
      `
    )
    .join("");
  svg.innerHTML = edges + nodeMarkup;
}

init().catch((error) => {
  document.body.innerHTML = `<pre>RetailMind 初始化失败：${escapeHtml(error.message)}</pre>`;
});
