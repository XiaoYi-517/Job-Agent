const API_BASE = window.location.origin;
const STORAGE_KEY = "job-agent-web-state";
const urlParams = new URLSearchParams(window.location.search);

if (urlParams.get("reset") === "1") {
  localStorage.removeItem(STORAGE_KEY);
  window.history.replaceState(null, "", window.location.pathname);
}

const elements = {
  messages: document.querySelector("#messages"),
  emptyState: document.querySelector("#emptyState"),
  composer: document.querySelector("#composer"),
  messageInput: document.querySelector("#messageInput"),
  sendButton: document.querySelector("#sendButton"),
  fileInput: document.querySelector("#fileInput"),
  attachHint: document.querySelector("#attachHint"),
  pendingFile: document.querySelector("#pendingFile"),
  pendingFileName: document.querySelector("#pendingFileName"),
  removeFileButton: document.querySelector("#removeFileButton"),
  resumeStatus: document.querySelector("#resumeStatus"),
  jdStatus: document.querySelector("#jdStatus"),
  historyList: document.querySelector("#historyList"),
  newSessionButton: document.querySelector("#newSessionButton"),
  conversationTitle: document.querySelector("#conversationTitle"),
  conversationSubtitle: document.querySelector("#conversationSubtitle"),
};

const state = loadState();
let statePollingTimer = null;
const demoScene = urlParams.get("demo");

const demoMessages = {
  match: [
    {
      role: "user",
      content:
        "我上传了简历，并粘贴了一个前端开发 JD，请帮我判断匹配度和优化方向。",
    },
    {
      role: "assistant",
      content: `## JD 匹配分析结果
### 优势
- React / TypeScript / 前端工程化经历与岗位要求高度相关。
- 项目中有 AI Agent、简历解析、问答交互等完整产品闭环，能体现从需求到上线的能力。
- 有接口联调、状态管理、文件上传和多轮会话经验，适合中后台和 AI 应用方向。

### 差距与风险
- 简历中对性能优化、可访问性、测试覆盖的量化描述还不够。
- 项目成果建议补充具体指标，例如响应时长、解析准确率、使用人数或节省时间。

### 建议
- 把“Job Agent 求职助手”放到项目经历第一项，突出端到端交付。
- 每条经历按“动作 + 技术 + 结果”组织，减少泛泛描述。`,
    },
  ],
  optimize: [
    {
      role: "user",
      content: "请依据这个 JD 修改我的前端项目经历，重点突出 React、AI 产品和工程化。",
    },
    {
      role: "assistant",
      kind: "interrupt",
      interruptType: "resume_optimizer_feedback",
      content: `## 简历优化反馈
### 问题诊断
- 原项目描述偏功能罗列，缺少技术决策和业务结果。
- “AI 求职助手”亮点没有和目标岗位 JD 建立直接关系。

### 修改说明
- 强化 React 组件化、状态持久化、文件上传、API 调用链路。
- 补充 LangGraph / FastAPI 协作流程，体现前后端联调能力。

### 优化后的简历
- 独立开发 Job Agent 求职助手前端，基于 React 风格的模块化交互实现简历上传、JD 粘贴、多轮对话和结果卡片渲染。
- 设计匹配分析、简历优化、模拟面试三类核心场景，将复杂 Agent 输出拆解为可读的结构化卡片与反馈表单。
- 与 FastAPI / LangGraph 后端完成接口联调，支持线程级会话状态、文件路径传递和中断式反馈流程。`,
      payload: {},
    },
  ],
  interview: [
    {
      role: "user",
      content: "围绕这个前端 JD，帮我做一次模拟面试。",
    },
    {
      role: "assistant",
      kind: "interrupt",
      interruptType: "interview_question",
      content:
        "请介绍你在 Job Agent 项目中负责的前端部分。重点说明你如何设计简历上传、JD 匹配分析和多轮反馈的交互流程。",
      payload: { question_index: 1, total_questions: 5 },
    },
  ],
};

function applyDemoScene(scene) {
  if (!scene) return;
  const now = Date.now();
  const titles = {
    welcome: "求职材料工作台",
    match: "JD 匹配分析",
    optimize: "简历优化反馈",
    interview: "模拟面试",
  };
  const threadId = `demo_${scene}`;
  state.currentThreadId = threadId;
  state.pendingFile =
    scene === "welcome"
      ? { filename: "demo-resume.pdf", filePath: "examples/demo-resume.pdf" }
      : null;
  state.pendingInterrupt = null;
  state.loading = false;
  state.sessions = {
    demo_match: {
      title: "JD 匹配分析",
      createdAt: now - 180000,
      updatedAt: now - 180000,
      messages: demoMessages.match.map((message) => ({ id: createId("msg"), ...message })),
    },
    demo_optimize: {
      title: "简历优化反馈",
      createdAt: now - 120000,
      updatedAt: now - 120000,
      messages: demoMessages.optimize.map((message) => ({ id: createId("msg"), ...message })),
    },
    demo_interview: {
      title: "模拟面试",
      createdAt: now - 60000,
      updatedAt: now - 60000,
      messages: demoMessages.interview.map((message) => ({ id: createId("msg"), ...message })),
    },
    demo_welcome: {
      title: titles.welcome,
      createdAt: now,
      updatedAt: now,
      messages: [],
    },
  };
  if (scene === "optimize") state.pendingInterrupt = state.sessions[threadId].messages[1];
  if (scene === "interview") state.pendingInterrupt = state.sessions[threadId].messages[1];
}

function createId(prefix) {
  const random = Math.random().toString(36).slice(2, 10);
  return `${prefix}_${Date.now().toString(36)}_${random}`;
}

function loadState() {
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved) {
    try {
      const parsed = JSON.parse(saved);
      return {
        userId: parsed.userId || createId("user"),
        currentThreadId: parsed.currentThreadId || createId("thread"),
        sessions: parsed.sessions || {},
        pendingInterrupt: null,
        pendingFile: null,
        loading: false,
      };
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
  }
  const threadId = createId("thread");
  return {
    userId: createId("user"),
    currentThreadId: threadId,
    sessions: {
      [threadId]: {
        title: "新会话",
        createdAt: Date.now(),
        updatedAt: Date.now(),
        messages: [],
      },
    },
    pendingInterrupt: null,
    pendingFile: null,
    loading: false,
  };
}

function persist() {
  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify({
      userId: state.userId,
      currentThreadId: state.currentThreadId,
      sessions: state.sessions,
    }),
  );
}

function currentSession() {
  if (!state.sessions[state.currentThreadId]) {
    state.sessions[state.currentThreadId] = {
      title: "新会话",
      createdAt: Date.now(),
      updatedAt: Date.now(),
      messages: [],
    };
  }
  return state.sessions[state.currentThreadId];
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function parseSections(markdown) {
  const sections = [];
  let current = null;
  const lines = String(markdown || "").split(/\r?\n/);

  for (const line of lines) {
    const heading = line.match(/^###\s+(.+?)\s*$/);
    if (heading) {
      if (current) sections.push(current);
      current = { title: heading[1].trim(), lines: [] };
      continue;
    }
    if (/^##\s+/.test(line)) continue;
    if (current) current.lines.push(line);
  }
  if (current) sections.push(current);
  return sections;
}

function renderMarkdown(markdown) {
  const lines = String(markdown || "").split(/\r?\n/);
  const html = [];
  let listOpen = false;

  const closeList = () => {
    if (listOpen) {
      html.push("</ul>");
      listOpen = false;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      continue;
    }
    if (line.startsWith("### ")) {
      closeList();
      html.push(`<h3>${escapeHtml(line.slice(4))}</h3>`);
      continue;
    }
    if (line.startsWith("## ")) {
      closeList();
      html.push(`<h2>${escapeHtml(line.slice(3))}</h2>`);
      continue;
    }
    if (line.startsWith("- ")) {
      if (!listOpen) {
        html.push("<ul>");
        listOpen = true;
      }
      html.push(`<li>${escapeHtml(line.slice(2))}</li>`);
      continue;
    }
    closeList();
    html.push(`<p>${escapeHtml(line)}</p>`);
  }
  closeList();
  return html.join("");
}

function sectionClass(title) {
  if (/优势/.test(title)) return "advantage";
  if (/差距|问题/.test(title)) return "gap problem";
  if (/建议/.test(title)) return "suggestion";
  if (/反馈/.test(title)) return "feedback";
  return "";
}

function renderSection(section) {
  const body = renderMarkdown(section.lines.join("\n"));
  return `
    <section class="render-section ${sectionClass(section.title)}">
      <div class="render-title">${escapeHtml(section.title)}</div>
      <div class="markdown">${body}</div>
    </section>
  `;
}

function renderMatchAnalysis(content) {
  const sections = parseSections(content);
  return `
    <div class="message-name">Agent</div>
    <div>我帮你看了一下，这份简历和 JD 的匹配情况如下：</div>
    <div class="render-card">
      ${sections.map(renderSection).join("") || renderMarkdown(content)}
    </div>
  `;
}

function renderInterviewSummary(content) {
  const sections = parseSections(content);
  const strengths = sections.find((item) => /优势/.test(item.title));
  const problems = sections.find((item) => /问题/.test(item.title));
  const rest = sections.filter((item) => item !== strengths && item !== problems);
  const split =
    strengths || problems
      ? `<div class="split-grid">${strengths ? renderSection(strengths) : ""}${problems ? renderSection(problems) : ""}</div>`
      : "";

  return `
    <div class="message-name">Agent</div>
    <div>这轮模拟面试结束了，我整理了一份复盘：</div>
    <div class="render-card">
      ${rest.map(renderSection).join("")}
      ${split}
    </div>
  `;
}

function renderResumeFeedback(content) {
  const sections = parseSections(content);
  const tabs = [
    {
      label: "问题诊断",
      section:
        sections.find((item) => /问题|诊断/.test(item.title)) || sections[0],
    },
    {
      label: "修改说明",
      section:
        sections.find((item) => /修改方向|修改说明|风险|改动/.test(item.title)) ||
        sections[1],
    },
    {
      label: "优化结果",
      section:
        sections.find((item) => /修改后的简历|优化结果|简历/.test(item.title)) ||
        sections[2],
    },
  ].filter((tab) => tab.section);

  if (!tabs.length) {
    return `
      <div>这是我改后的版本，你看看是否满意。</div>
      <div class="render-card">${renderMarkdown(content)}</div>
    `;
  }

  return `
    <div>这是我改后的版本，你看看是否满意。</div>
    <div class="resume-tabs" data-resume-tabs>
      <div class="resume-tab-list" role="tablist">
        ${tabs
          .map(
            (tab, index) => `
              <button
                type="button"
                class="resume-tab ${index === tabs.length - 1 ? "active" : ""}"
                data-tab-index="${index}"
                role="tab"
                aria-selected="${index === tabs.length - 1 ? "true" : "false"}"
              >
                ${escapeHtml(tab.label)}
              </button>
            `,
          )
          .join("")}
      </div>
      ${tabs
        .map(
          (tab, index) => `
            <section
              class="resume-tab-panel ${index === tabs.length - 1 ? "active" : ""}"
              data-tab-panel="${index}"
              role="tabpanel"
            >
              <div class="render-title">${escapeHtml(tab.section.title)}</div>
              <div class="markdown">${renderMarkdown(tab.section.lines.join("\n"))}</div>
            </section>
          `,
        )
        .join("")}
    </div>
  `;
}

function renderStructuredResumeFeedback(content, payload = {}) {
  const hasStructuredResult = payload.diagnosis || payload.change_summary || payload.draft;
  if (!hasStructuredResult) return renderResumeFeedback(content);

  const defaultTabIndex = 1;
  const tabs = [
    { label: "问题诊断", value: payload.diagnosis || "本轮没有返回问题诊断。" },
    { label: "修改说明", value: payload.change_summary || "本轮没有返回修改说明。" },
    { label: "优化结果", value: payload.draft || "本轮没有返回优化结果。" },
  ];

  return `
    <div class="resume-feedback-intro">${escapeHtml(content || "好的，已分析完匹配缺口，优化结果如下。")}</div>
    <div class="resume-feedback-card" data-resume-tabs>
      <div class="resume-feedback-status">
        <span class="status-pin"></span>
        <strong>简历优化完成</strong>
        <span>· 请确认后继续</span>
      </div>
      <div class="resume-feedback-tabs" role="tablist">
        ${tabs
          .map(
            (tab, index) => `
              <button
                type="button"
                class="resume-feedback-tab ${index === defaultTabIndex ? "active" : ""}"
                data-tab-index="${index}"
                role="tab"
                aria-selected="${index === defaultTabIndex ? "true" : "false"}"
              >
                ${escapeHtml(tab.label)}
              </button>
            `,
          )
          .join("")}
      </div>
      <div class="resume-feedback-panels">
        ${tabs
          .map(
            (tab, index) => `
              <section
                class="resume-feedback-panel ${index === defaultTabIndex ? "active" : ""}"
                data-tab-panel="${index}"
                role="tabpanel"
              >
                <div class="markdown">${renderMarkdown(tab.value)}</div>
              </section>
            `,
          )
          .join("")}
      </div>
      <div class="resume-feedback-confirm">
        <div class="confirm-title">修改结果是否满意？</div>
        <div class="choice-row">
          <button type="button" class="choice-button primary" data-accept-feedback>采纳</button>
          <button type="button" class="choice-button" data-adjust-feedback>需要调整</button>
        </div>
        <div class="feedback-dock">
          <textarea data-interrupt-input class="feedback-input" placeholder="说说哪里需要更改..."></textarea>
          <button type="button" class="send-icon-button" data-resume-submit>↑</button>
        </div>
      </div>
    </div>
  `;
}

function summarizeUserMessage(content) {
  const text = String(content || "").trim().replace(/\r\n/g, "\n");
  if (!text) return "";
  const hasJobDescription =
    /JD[:：]|职位描述|岗位职责|任职要求|岗位要求|公司介绍|工作职责|加分项/.test(text);
  if (!hasJobDescription && text.length <= 280) return "";

  const withoutResumePath = text.replace(/^简历文件路径[:：].*?(?:\n\s*\n|$)/s, "").trim();
  const beforeJd = withoutResumePath.split(/JD[:：]/)[0].trim();
  const firstLine = beforeJd
    .split(/\n+/)
    .map((line) => line.trim())
    .find(Boolean);
  const cleanedTask = firstLine?.replace(/^(需求|请求|任务)[:：]\s*/, "").trim();
  const looksLikeJobHeading = /^(公司介绍|职位描述|岗位职责|任职要求|岗位要求|工作职责|加分项)\b/.test(
    cleanedTask || "",
  );
  if (cleanedTask && cleanedTask.length <= 120 && !looksLikeJobHeading) return cleanedTask;
  return "帮我针对这个 JD 优化一下项目描述。";
}

function renderUserContent(content) {
  const summary = summarizeUserMessage(content);
  if (!summary) return escapeHtml(content);
  return `<div class="user-request-summary">${escapeHtml(summary)}</div><div class="user-request-meta"><span class="user-request-dot"></span><span>已附加简历和 JD</span></div>`;
}

function renderAiContent(message) {
  const content = message.content || "";
  if (content.includes("匹配分析结果")) return renderMatchAnalysis(content);
  if (message.name === "interview_summary" || content.includes("模拟面试复盘")) {
    return renderInterviewSummary(content);
  }
  return `<div class="message-name">Agent</div><div class="markdown">${renderMarkdown(content)}</div>`;
}

function makeMessageRow(message) {
  const row = document.createElement("div");
  row.className = `message-row ${message.role}`;

  if (message.role === "assistant" || message.role === "system") {
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = message.role === "system" ? "!" : "AI";
    row.appendChild(avatar);
  }

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  if (message.kind === "interrupt" && message.interruptType === "resume_optimizer_feedback") {
    bubble.classList.add("resume-feedback-bubble");
  }

  if (message.role === "user") {
    bubble.innerHTML = renderUserContent(message.content);
  } else if (message.role === "loading") {
    bubble.innerHTML = `<div class="loading-bubble"><span class="spinner"></span><span>${escapeHtml(message.content)}</span></div>`;
  } else if (message.role === "error") {
    bubble.innerHTML = `<div class="message-name">出错了</div><div class="error-text">${escapeHtml(message.content)}</div>`;
  } else if (message.kind === "interrupt") {
    bubble.innerHTML = renderInterrupt(message);
  } else {
    bubble.innerHTML = renderAiContent(message);
  }

  row.appendChild(bubble);
  return row;
}

function renderInterrupt(message) {
  const payload = message.payload || {};
  if (message.resolved) {
    return `
      <div class="interrupt-card">
        <div class="interrupt-meta">已回复</div>
        <div class="markdown">${renderMarkdown(message.content)}</div>
      </div>
    `;
  }

  if (message.interruptType === "interview_question") {
    return `
      <div class="interrupt-card">
        <div class="interrupt-meta">第 ${payload.question_index || "?"} 题 / 共 ${payload.total_questions || "?"} 题</div>
        <div class="markdown">${renderMarkdown(message.content)}</div>
        <textarea data-interrupt-input placeholder="输入你的回答..."></textarea>
        <div class="inline-actions">
          <button class="small-button" data-resume-submit>提交回答</button>
        </div>
      </div>
    `;
  }

  if (message.interruptType === "interview_followup") {
    return `
      <div class="interrupt-card">
        <div class="interrupt-meta">追问 · 第 ${payload.question_index || "?"} 题</div>
        <div class="markdown">${renderMarkdown(message.content)}</div>
        <textarea data-interrupt-input placeholder="补充你的回答..."></textarea>
        <div class="inline-actions">
          <button class="small-button" data-resume-submit>提交回答</button>
        </div>
      </div>
    `;
  }

  if (message.interruptType === "resume_optimizer_feedback") {
    return `
      <div class="interrupt-card">
        ${renderStructuredResumeFeedback(message.content, payload)}
      </div>
    `;
  }

  return `
    <div class="interrupt-card">
      <div class="message-name">Agent</div>
      <div class="markdown">${renderMarkdown(message.content)}</div>
      <textarea data-interrupt-input placeholder="输入回复..."></textarea>
      <div class="inline-actions">
        <button class="small-button" data-resume-submit>提交</button>
      </div>
    </div>
  `;
}

function renderMessages() {
  const session = currentSession();
  elements.emptyState.classList.toggle("hidden", session.messages.length > 0);
  [...elements.messages.querySelectorAll(".message-row")].forEach((node) => node.remove());
  for (const message of session.messages) {
    elements.messages.appendChild(makeMessageRow(message));
  }
  elements.messages.scrollTop = elements.messages.scrollHeight;
}

function renderHistory() {
  const sessions = Object.entries(state.sessions).sort(
    (a, b) => (b[1].updatedAt || 0) - (a[1].updatedAt || 0),
  );
  elements.historyList.innerHTML = "";
  if (!sessions.length) {
    elements.historyList.innerHTML = `<div class="history-empty">还没有会话，新对话会在这里出现。</div>`;
    return;
  }
  for (const [threadId, session] of sessions) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = `history-item ${threadId === state.currentThreadId ? "active" : ""}`;
    item.textContent = session.title || "新会话";
    item.addEventListener("click", () => {
      state.currentThreadId = threadId;
      state.pendingInterrupt = null;
      state.pendingFile = null;
      persist();
      renderAll();
      refreshState();
    });
    elements.historyList.appendChild(item);
  }
}

function inferTitleFromResponse(response, fallbackMessage) {
  if (response.type === "interrupt") {
    if (response.interrupt_type === "resume_optimizer_feedback") return "简历优化";
    if (response.interrupt_type?.startsWith("interview_")) return "模拟面试";
  }
  if (response.content?.includes("匹配分析结果")) return "JD 匹配";
  if (response.content?.includes("模拟面试复盘")) return "模拟面试";
  const trimmed = String(fallbackMessage || "").trim().replace(/\s+/g, " ");
  return trimmed ? trimmed.slice(0, 18) : "新会话";
}

function updateConversationTitle() {
  const session = currentSession();
  elements.conversationTitle.textContent = session.title || "新会话";
  elements.conversationSubtitle.textContent =
    state.pendingInterrupt ? "请回复上方问题。" : "上传简历、粘贴 JD，或直接告诉我你想做什么。";
}

function setComposerState() {
  const disabled = state.loading || Boolean(state.pendingInterrupt);
  elements.composer.classList.toggle("disabled", disabled);
  elements.messageInput.disabled = disabled;
  elements.sendButton.disabled = disabled;
  elements.fileInput.disabled = state.loading;
  if (state.loading) {
    elements.messageInput.placeholder = "Agent 正在处理...";
  } else if (state.pendingInterrupt) {
    elements.messageInput.placeholder = "请回复上方问题";
  } else {
    elements.messageInput.placeholder = "输入请求，或粘贴 JD...";
  }
}

function renderPendingFile() {
  if (!state.pendingFile) {
    elements.pendingFile.classList.add("hidden");
    elements.pendingFileName.textContent = "";
    return;
  }
  elements.pendingFile.classList.remove("hidden");
  elements.pendingFileName.textContent = `📄 ${state.pendingFile.filename}`;
}

function renderAll() {
  renderMessages();
  renderHistory();
  renderPendingFile();
  setComposerState();
  updateConversationTitle();
}

function addMessage(message) {
  const session = currentSession();
  session.messages.push({ id: createId("msg"), ...message });
  session.updatedAt = Date.now();
  persist();
  renderAll();
}

function updateLatestLoading(content) {
  const session = currentSession();
  for (let index = session.messages.length - 1; index >= 0; index -= 1) {
    const message = session.messages[index];
    if (message.role === "loading") {
      if (message.content !== content) {
        message.content = content;
        persist();
        renderAll();
      }
      return;
    }
  }
}

function loadingTextFromState(data) {
  if (data?.pending_task === "resume_editing") {
    if (data.editor_mode === "with_jd") {
      return "正在依据 JD 优化简历，这一步可能需要 1-3 分钟...";
    }
    return "正在优化简历，这一步可能需要 1-3 分钟...";
  }
  if (data?.pending_task === "match_analysis") {
    return "正在分析简历和 JD 的匹配情况...";
  }
  if (data?.pending_task === "interview_coaching") {
    return "正在准备模拟面试...";
  }
  if (data?.next_agent === "resume_editor") {
    return "正在进入简历优化节点...";
  }
  if (data?.next_agent === "match_analyzer") {
    return "正在进入匹配分析节点...";
  }
  if (data?.next_agent === "interview_coach") {
    return "正在进入面试辅导节点...";
  }
  return null;
}

function stopStatePolling() {
  if (statePollingTimer) {
    clearInterval(statePollingTimer);
    statePollingTimer = null;
  }
}

function startStatePolling() {
  stopStatePolling();
  statePollingTimer = setInterval(async () => {
    if (!state.loading) {
      stopStatePolling();
      return;
    }
    const data = await refreshState();
    const nextText = loadingTextFromState(data);
    if (nextText) {
      updateLatestLoading(nextText);
    }
  }, 1500);
}

function resolveCurrentInterrupt() {
  const session = currentSession();
  for (let index = session.messages.length - 1; index >= 0; index -= 1) {
    const message = session.messages[index];
    if (message.kind === "interrupt" && !message.resolved) {
      message.resolved = true;
      break;
    }
  }
  persist();
}

function removeLoading() {
  const session = currentSession();
  session.messages = session.messages.filter((message) => message.role !== "loading");
  persist();
}

async function postJson(path, body) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `HTTP ${response.status}`);
  }
  return response.json();
}

async function handleGraphResponse(response, sourceMessage) {
  const session = currentSession();
  if (session.title === "新会话") {
    session.title = inferTitleFromResponse(response, sourceMessage);
  }

  if (response.type === "interrupt") {
    const interruptMessage = {
      role: "assistant",
      kind: "interrupt",
      interruptType: response.interrupt_type,
      content: response.message || "",
      payload: response.payload || {},
    };
    state.pendingInterrupt = interruptMessage;
    addMessage(interruptMessage);
  } else {
    state.pendingInterrupt = null;
    addMessage({
      role: "assistant",
      content: response.content || "我处理完了，但没有返回可展示内容。",
    });
  }
  persist();
  await refreshState();
}

function composeUserMessage(rawMessage) {
  const message = rawMessage.trim();
  if (!state.pendingFile) return message;
  const pathLine = `简历文件路径：${state.pendingFile.filePath}`;
  if (!message) return pathLine;
  return `${pathLine}\n\n${message}`;
}

async function sendChat(message) {
  state.loading = true;
  renderAll();
  addMessage({ role: "loading", content: "Agent 正在处理..." });
  startStatePolling();
  try {
    const response = await postJson("/chat", {
      thread_id: state.currentThreadId,
      user_id: state.userId,
      message,
    });
    removeLoading();
    state.loading = false;
    stopStatePolling();
    await handleGraphResponse(response, message);
  } catch (error) {
    removeLoading();
    state.loading = false;
    stopStatePolling();
    addMessage({ role: "error", content: error.message || "请求失败" });
  } finally {
    renderAll();
  }
}

async function resumeInterrupt(value) {
  state.loading = true;
  state.pendingInterrupt = null;
  renderAll();
  addMessage({ role: "loading", content: "Agent 正在继续处理..." });
  startStatePolling();
  try {
    const response = await postJson("/resume", {
      thread_id: state.currentThreadId,
      value,
    });
    removeLoading();
    state.loading = false;
    stopStatePolling();
    await handleGraphResponse(response, value);
  } catch (error) {
    removeLoading();
    state.loading = false;
    stopStatePolling();
    addMessage({ role: "error", content: error.message || "继续执行失败" });
  } finally {
    renderAll();
  }
}

async function uploadFile(file) {
  const formData = new FormData();
  formData.append("thread_id", state.currentThreadId);
  formData.append("file", file);
  elements.attachHint.textContent = "正在上传...";
  try {
    const response = await fetch(`${API_BASE}/upload`, {
      method: "POST",
      body: formData,
    });
    if (!response.ok) throw new Error(await response.text());
    const data = await response.json();
    state.pendingFile = {
      filename: data.filename,
      filePath: data.file_path,
    };
    elements.attachHint.textContent = "已选择简历文件，发送后 Agent 会读取路径";
  } catch (error) {
    state.pendingFile = null;
    elements.attachHint.textContent = "上传失败，请重试";
    addMessage({ role: "error", content: error.message || "上传失败" });
  } finally {
    renderAll();
  }
}

async function refreshState() {
  if (demoScene) {
    updateMaterialStatus(
      elements.resumeStatus,
      "简历",
      true,
      demoScene === "welcome" ? state.pendingFile?.filename : "demo-resume.pdf",
    );
    updateMaterialStatus(elements.jdStatus, "JD", demoScene !== "welcome", null);
    return {
      has_resume: true,
      has_jd: demoScene !== "welcome",
      resume_markdown: "",
      jd_markdown: "",
    };
  }
  try {
    const response = await fetch(`${API_BASE}/state/${encodeURIComponent(state.currentThreadId)}`);
    if (!response.ok) return null;
    const data = await response.json();
    updateMaterialStatus(elements.resumeStatus, "简历", data.has_resume, state.pendingFile?.filename);
    updateMaterialStatus(elements.jdStatus, "JD", data.has_jd, null);
    return data;
  } catch {
    updateMaterialStatus(elements.resumeStatus, "简历", false, state.pendingFile?.filename);
    updateMaterialStatus(elements.jdStatus, "JD", false, null);
    return null;
  }
}

function updateMaterialStatus(node, label, loaded, filename) {
  node.classList.toggle("loaded", Boolean(loaded));
  node.querySelector(".material-title").textContent = label;
  if (label === "简历") {
    node.querySelector(".material-meta").textContent = loaded
      ? filename || "已加载"
      : filename
        ? `待发送 · ${filename}`
        : "未上传";
  } else {
    node.querySelector(".material-meta").textContent = loaded ? "已填写" : "未填写";
  }
}

elements.composer.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.loading || state.pendingInterrupt) return;
  const outgoing = composeUserMessage(elements.messageInput.value);
  if (!outgoing.trim()) return;
  addMessage({ role: "user", content: elements.messageInput.value.trim() || `已上传 ${state.pendingFile.filename}` });
  elements.messageInput.value = "";
  state.pendingFile = null;
  await sendChat(outgoing);
});

elements.fileInput.addEventListener("change", async (event) => {
  const file = event.target.files?.[0];
  event.target.value = "";
  if (!file) return;
  await uploadFile(file);
});

elements.removeFileButton.addEventListener("click", () => {
  state.pendingFile = null;
  elements.attachHint.textContent = "上传简历文件，支持 PDF / Word";
  renderAll();
});

elements.messages.addEventListener("click", async (event) => {
  const tabButton = event.target.closest("[data-tab-index]");
  if (tabButton) {
    const tabsRoot = tabButton.closest("[data-resume-tabs]");
    const selectedIndex = tabButton.dataset.tabIndex;
    tabsRoot.querySelectorAll("[data-tab-index]").forEach((button) => {
      const active = button.dataset.tabIndex === selectedIndex;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    tabsRoot.querySelectorAll("[data-tab-panel]").forEach((panel) => {
      panel.classList.toggle("active", panel.dataset.tabPanel === selectedIndex);
    });
    return;
  }

  const acceptButton = event.target.closest("[data-accept-feedback]");
  if (acceptButton && !state.loading) {
    resolveCurrentInterrupt();
    addMessage({ role: "user", content: "采纳" });
    await resumeInterrupt("满意，采纳这个版本");
    return;
  }

  const adjustButton = event.target.closest("[data-adjust-feedback]");
  if (adjustButton && !state.loading) {
    const card = adjustButton.closest(".interrupt-card");
    const input = card?.querySelector("[data-interrupt-input]");
    input?.focus();
    return;
  }

  const button = event.target.closest("[data-resume-submit]");
  if (!button || state.loading) return;
  const card = button.closest(".interrupt-card");
  const input = card?.querySelector("[data-interrupt-input]");
  const value = input?.value.trim();
  if (!value) return;
  button.disabled = true;
  resolveCurrentInterrupt();
  addMessage({ role: "user", content: value });
  await resumeInterrupt(value);
});

elements.newSessionButton.addEventListener("click", () => {
  const threadId = createId("thread");
  state.currentThreadId = threadId;
  state.sessions[threadId] = {
    title: "新会话",
    createdAt: Date.now(),
    updatedAt: Date.now(),
    messages: [],
  };
  state.pendingInterrupt = null;
  state.pendingFile = null;
  persist();
  renderAll();
  refreshState();
});

elements.messageInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    elements.composer.requestSubmit();
  }
});

applyDemoScene(demoScene);
renderAll();
refreshState();
