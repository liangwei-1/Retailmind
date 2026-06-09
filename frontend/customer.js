const state = {
  products: [],
  activeProductId: "",
  sessionId: localStorage.getItem("retailmind_customer_session") || createSessionId(),
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function createSessionId() {
  if (window.crypto && window.crypto.randomUUID) {
    return window.crypto.randomUUID();
  }
  return `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function priceLabel(product) {
  return Number(product.price) > 0 ? `¥${product.price}` : "公开数据";
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    throw new Error(`${path} ${response.status}`);
  }
  return response.json();
}

async function init() {
  localStorage.setItem("retailmind_customer_session", state.sessionId);
  $("#sessionId").textContent = state.sessionId.slice(0, 8);
  bindEvents();
  state.products = await api("/api/products");
  state.activeProductId = state.products[0]?.id || "";
  renderProductSelect();
  renderProductCard();
  addMessage("assistant", "您好，我是 RetailMind 智能客服。你可以咨询当前商品，也可以让我帮你推荐、排查故障或转人工处理。");
}

function bindEvents() {
  $("#productSelect").addEventListener("change", () => {
    state.activeProductId = $("#productSelect").value;
    renderProductCard();
    setServiceState("智能接待中");
  });
  $$("[data-prompt]").forEach((button) => {
    button.addEventListener("click", () => {
      $("#chatInput").value = button.dataset.prompt || "";
      $("#chatInput").focus();
    });
  });
  $("#chatForm").addEventListener("submit", submitChat);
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

function renderProductCard() {
  const product = activeProduct();
  if (!product) {
    $("#productCard").innerHTML = "";
    return;
  }
  const tags = (product.features || [])
    .slice(0, 4)
    .map((feature) => `<span>${escapeHtml(feature)}</span>`)
    .join("");
  $("#productCard").innerHTML = `
    <div>
      <span>正在咨询</span>
      <strong>${escapeHtml(product.name)}</strong>
      <p>${escapeHtml(product.brand)} · ${escapeHtml(product.category)} · ${escapeHtml(priceLabel(product))}</p>
    </div>
    <div class="tag-row">${tags}</div>
  `;
}

function addMessage(role, text) {
  const item = document.createElement("article");
  item.className = `message-row ${role}`;
  if (role === "assistant") {
    const avatar = document.createElement("div");
    avatar.className = "support-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.innerHTML = '<span class="avatar-face"><i></i></span>';
    item.appendChild(avatar);
  }
  const bubble = document.createElement("div");
  bubble.className = `message ${role}`;
  bubble.textContent = text;
  item.appendChild(bubble);
  $("#chatMessages").appendChild(item);
  $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
  return bubble;
}

async function submitChat(event) {
  event.preventDefault();
  const input = $("#chatInput");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  addMessage("user", message);
  const assistant = addMessage("assistant", "正在为你查询...");
  setServiceState("正在处理");
  renderAgent(null);
  renderSources([]);
  try {
    await streamChat(message, assistant);
  } catch (error) {
    assistant.textContent = `请求失败：${error.message}`;
    setServiceState("服务异常");
  }
}

async function streamChat(message, assistant) {
  const response = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message,
      product_id: state.activeProductId,
      session_id: state.sessionId,
      order_id: $("#orderId").textContent.trim(),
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
        localStorage.setItem("retailmind_customer_session", state.sessionId);
        $("#sessionId").textContent = state.sessionId.slice(0, 8);
        renderAgent(event.data.agent);
        renderSources(event.data.sources || []);
        updateStateFromSupervisor(event.data.supervisor);
        assistant.textContent = "";
      }
      if (event.event === "step") {
        updateStep(event.data);
      }
      if (event.event === "sources") {
        renderSources(event.data || []);
      }
      if (event.event === "token") {
        answer += event.data.text || "";
        assistant.textContent = answer;
      }
      if (event.event === "done") {
        assistant.textContent = event.data.answer || answer;
        renderAgent(event.data.agent, true);
        renderSources(event.data.sources || []);
        updateStateFromSupervisor(event.data.supervisor);
      }
      $("#chatMessages").scrollTop = $("#chatMessages").scrollHeight;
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

function renderAgent(agent, done = false) {
  if (!agent) {
    $("#agentSummary").textContent = "正在识别问题";
    $("#agentSteps").innerHTML = "";
    return;
  }
  $("#agentSummary").textContent = agent.label || "智能客服";
  $("#agentSteps").innerHTML = (agent.steps || [])
    .map(
      (step) => `
        <div class="step ${done ? "done" : ""}" data-step="${escapeHtml(step.name)}">
          <span></span>${escapeHtml(step.label)}
        </div>
      `
    )
    .join("");
}

function updateStep(step) {
  if (!step?.name) return;
  $$(".step").forEach((item) => {
    if (item.dataset.step === step.name) {
      item.classList.add("active", "done");
    }
  });
}

function renderSources(sources) {
  if (!sources.length) {
    $("#sourceList").innerHTML = '<div class="empty">暂无引用依据</div>';
    return;
  }
  $("#sourceList").innerHTML = sources
    .slice(0, 5)
    .map(
      (source) => `
        <article class="source-item">
          <strong>${escapeHtml(source.title)}</strong>
          <p>${escapeHtml(source.source)} · score ${escapeHtml(source.score)}</p>
          <div>${escapeHtml(source.text)}</div>
        </article>
      `
    )
    .join("");
}

function updateStateFromSupervisor(supervisor) {
  const tools = supervisor?.tool_calls || [];
  const ticket = tools.find((tool) => tool.name === "ticket_create");
  if (ticket) {
    setServiceState(`已创建工单 ${ticket.output?.ticket_id || ""}`.trim());
  } else if (supervisor?.compliance?.action === "handoff") {
    setServiceState("已转人工");
  } else if (supervisor?.final_response) {
    setServiceState("已回复");
  }
}

function setServiceState(text) {
  $("#serviceState").textContent = text;
}

init().catch((error) => {
  document.body.innerHTML = `<pre>RetailMind 初始化失败：${escapeHtml(error.message)}</pre>`;
});
