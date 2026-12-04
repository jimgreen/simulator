/* ==========================================================================
   极地微电网双端共享 DeepSeek + Harness 实用化 AI 助手弹窗
   单一真源：shared/simu/web/common/ai-assistant.js
   特性：
   1. 顶栏紧凑入口 + Ctrl+I 快捷键一键唤起，非阻塞抽屉/悬浮窗（支持宽窄切换与拖拽）；
   2. 自动感知当前端（教员/学员）、激活模型、当前页面与界面语言；
   3. 内嵌 DeepSeek 配置面板（API Key 脱敏保存 / Base URL / 模型切换 / 一键测通 / 审批策略）；
   4. 工具调用轨迹（Trace）折叠卡片 + DeepSeek-R1 思考链 + Human-in-the-Loop 高危审批门控；
   5. 诊断与操作后一键直达关联页面并自动刷新当前界面数据；
   6. 全 14 套深浅主题变量自洽 + 中/英/俄三语实时切换。
   ========================================================================== */
(() => {
  if (window.__polarAiAssistantInitialized) return;
  window.__polarAiAssistantInitialized = true;

  const SESSION_STORAGE_KEY = "polarAiAssistantSessionId";
  const WIDE_STORAGE_KEY = "polarAiAssistantWide";

  const PAGE_LABELS = {
    screen: "大屏主画面",
    overview: "能流总览",
    diagram: "接线图",
    measurements: "实时量测",
    runtime: "控制指令",
    commands: "控制指令",
    renewable: "新能源控制",
    drills: "演练考核",
    curves: "曲线设置",
    model: "电网模型",
    parameters: "参数配置",
    logs: "运行日志",
    history: "运行日志",
    scada104: "IEC 104 联动",
  };

  function tr(text, params) {
    if (typeof window.t === "function") {
      return window.t(text, params);
    }
    if (typeof window.translateUiText === "function") {
      return window.translateUiText(String(text || ""));
    }
    return String(text || "");
  }

  function currentLang() {
    if (typeof window.getUiLang === "function") return window.getUiLang();
    return document.documentElement.lang || "zh-CN";
  }

  function escapeHtml(raw) {
    return String(raw == null ? "" : raw)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /** 安全轻量 Markdown 渲染（防 XSS，支持代码块、行内代码、加粗、标题、列表与引用） */
  function renderMarkdownSafe(text) {
    const src = String(text || "").replace(/\r\n/g, "\n");
    const codeBlocks = [];
    const placeholderSrc = src.replace(/```([\w-]*)\n([\s\S]*?)```/g, (_m, lang, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push(
        `<pre class="ai-md-pre"><code class="ai-md-code" data-lang="${escapeHtml(lang || "")}">${escapeHtml(code.trimEnd())}</code></pre>`
      );
      return `@@CODEBLOCK_${idx}@@`;
    });

    const lines = placeholderSrc.split("\n");
    const out = [];
    let inUl = false;
    let inOl = false;

    const closeLists = () => {
      if (inUl) {
        out.push("</ul>");
        inUl = false;
      }
      if (inOl) {
        out.push("</ol>");
        inOl = false;
      }
    };

    const inlineFmt = (line) => {
      let s = escapeHtml(line);
      s = s.replace(/`([^`]+)`/g, '<code class="ai-md-inline">$1</code>');
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      return s;
    };

    for (const rawLine of lines) {
      const line = rawLine.trimEnd();
      const cbMatch = line.trim().match(/^@@CODEBLOCK_(\d+)@@$/);
      if (cbMatch) {
        closeLists();
        out.push(codeBlocks[Number(cbMatch[1])] || "");
        continue;
      }
      if (!line.trim()) {
        closeLists();
        continue;
      }
      if (/^###\s+/.test(line)) {
        closeLists();
        out.push(`<h4 class="ai-md-h">${inlineFmt(line.replace(/^###\s+/, ""))}</h4>`);
      } else if (/^##\s+/.test(line)) {
        closeLists();
        out.push(`<h3 class="ai-md-h">${inlineFmt(line.replace(/^##\s+/, ""))}</h3>`);
      } else if (/^>\s?/.test(line)) {
        closeLists();
        out.push(`<blockquote class="ai-md-quote">${inlineFmt(line.replace(/^>\s?/, ""))}</blockquote>`);
      } else if (/^[-*]\s+/.test(line)) {
        if (inOl) {
          out.push("</ol>");
          inOl = false;
        }
        if (!inUl) {
          out.push('<ul class="ai-md-list">');
          inUl = true;
        }
        out.push(`<li>${inlineFmt(line.replace(/^[-*]\s+/, ""))}</li>`);
      } else if (/^\d+\.\s+/.test(line)) {
        if (inUl) {
          out.push("</ul>");
          inUl = false;
        }
        if (!inOl) {
          out.push('<ol class="ai-md-list">');
          inOl = true;
        }
        out.push(`<li>${inlineFmt(line.replace(/^\d+\.\s+/, ""))}</li>`);
      } else {
        closeLists();
        out.push(`<p class="ai-md-p">${inlineFmt(line)}</p>`);
      }
    }
    closeLists();
    return out.join("");
  }

  function detectRuntimeContext() {
    const isTrainee = Boolean(document.getElementById("traineeRunToggle"));
    const modelSel = document.getElementById("modelSelector");
    const activeModelSpan = document.getElementById("activeModelName");
    const activeModel =
      (modelSel && modelSel.value ? String(modelSel.value).trim() : "") ||
      (activeModelSpan ? String(activeModelSpan.textContent || "").trim() : "");
    const activeNav = document.querySelector(".page-nav button[data-nav-page].is-active");
    const pathSlug = String(window.location.pathname || "").replace(/^\/+|\/+$/g, "").toLowerCase();
    const activePage =
      (activeNav ? String(activeNav.dataset.navPage || "") : "") ||
      (PAGE_LABELS[pathSlug] ? pathSlug : "screen");
    return {
      role: isTrainee ? "trainee" : "simulator",
      active_model: activeModel && activeModel !== "默认模型" ? activeModel : "",
      active_page: activePage,
      lang: currentLang(),
    };
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json", Accept: "application/json", ...(options.headers || {}) },
      ...options,
    });
    const text = await resp.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch (_e) {
      data = { error: text || `HTTP ${resp.status}` };
    }
    if (!resp.ok) {
      throw new Error(data.error || data.message || `HTTP ${resp.status}`);
    }
    return data;
  }

  function riskBadgeHtml(level) {
    if (level === "read_only") {
      return `<span class="ai-risk-pill is-ro">${escapeHtml(tr("只读"))}</span>`;
    }
    if (level === "write") {
      return `<span class="ai-risk-pill is-wr">${escapeHtml(tr("写操作"))}</span>`;
    }
    return `<span class="ai-risk-pill is-danger">${escapeHtml(tr("高危控机"))}</span>`;
  }

  const state = {
    open: false,
    wide: false,
    busy: false,
    configOpen: false,
    sessionId: "",
    config: null,
    messages: [],
    pendingCount: 0,
  };

  try {
    state.sessionId = sessionStorage.getItem(SESSION_STORAGE_KEY) || "";
    state.wide = localStorage.getItem(WIDE_STORAGE_KEY) === "1";
  } catch (_e) {}

  let elTrigger = null;
  let elTriggerBadge = null;
  let elDrawer = null;
  let elStatusPill = null;
  let elCtxTag = null;
  let elModelSelect = null;
  let elConfigPanel = null;
  let elQuickBar = null;
  let elMsgList = null;
  let elInput = null;
  let elSendBtn = null;
  let elConfigMsg = null;

  function triggerUiRefresh() {
    try {
      if (typeof window.refreshAll === "function") {
        window.refreshAll();
      } else if (typeof window.refreshActiveModel === "function") {
        window.refreshActiveModel();
      } else if (typeof window.refreshFromTeacher === "function") {
        window.refreshFromTeacher();
      }
      if (window.DrillAssessmentModule && typeof window.DrillAssessmentModule.refresh === "function") {
        window.DrillAssessmentModule.refresh();
      }
      if (window.TraineeDrillModule && typeof window.TraineeDrillModule.refresh === "function") {
        window.TraineeDrillModule.refresh();
      }
    } catch (_e) {}
  }

  function navigateToPage(pageKey) {
    if (!pageKey) return;
    if (typeof window.showPage === "function") {
      window.showPage(pageKey);
    } else {
      const navBtn = document.querySelector(`.page-nav button[data-nav-page="${pageKey}"]`);
      if (navBtn) navBtn.click();
    }
    setTimeout(syncHeaderContext, 60);
    setTimeout(syncHeaderContext, 220);
  }

  function syncHeaderContext() {
    if (!elCtxTag) return;
    const ctx = detectRuntimeContext();
    const pageName = tr(PAGE_LABELS[ctx.active_page] || ctx.active_page);
    const modelLabel = ctx.active_model || tr("默认模型");
    elCtxTag.textContent = `${modelLabel} · ${pageName}`;
    elCtxTag.title = elCtxTag.textContent;
  }

  function syncTriggerBadge() {
    if (!elTrigger || !elTriggerBadge) return;
    elTrigger.classList.toggle("is-active", state.open);
    if (state.pendingCount > 0) {
      elTriggerBadge.hidden = false;
      elTriggerBadge.textContent = String(state.pendingCount);
    } else {
      elTriggerBadge.hidden = true;
    }
  }

  function renderConfigStatus() {
    const cfg = state.config;
    if (!cfg || !elStatusPill) return;
    if (cfg.configured) {
      elStatusPill.className = "ai-mode-pill is-deepseek";
      elStatusPill.textContent = "DeepSeek";
      elStatusPill.title = `${cfg.model} · ${cfg.base_url} (${cfg.tool_count} tools)`;
    } else {
      elStatusPill.className = "ai-mode-pill is-local";
      elStatusPill.textContent = tr("本地诊断");
      elStatusPill.title = tr("尚未配置 DeepSeek Key，当前支持本地只读诊断；点击「配置」填写 API Key");
    }

    if (elModelSelect && cfg.model) {
      const hasOpt = Array.from(elModelSelect.options).some((o) => o.value === cfg.model);
      if (!hasOpt) {
        const opt = document.createElement("option");
        opt.value = cfg.model;
        opt.textContent = cfg.model;
        elModelSelect.appendChild(opt);
      }
      elModelSelect.value = cfg.model;
    }

    const keyInput = document.getElementById("aiCfgApiKey");
    const urlInput = document.getElementById("aiCfgBaseUrl");
    const apprSel = document.getElementById("aiCfgApprovalMode");
    const clearBtn = document.getElementById("aiCfgClearKeyBtn");
    if (keyInput) {
      keyInput.value = "";
      keyInput.placeholder = cfg.configured
        ? `${tr("已配置")} (${cfg.api_key_masked})`
        : "sk-...";
    }
    if (urlInput && cfg.base_url) urlInput.value = cfg.base_url;
    if (apprSel && cfg.approval_mode) apprSel.value = cfg.approval_mode;
    if (clearBtn) clearBtn.hidden = !cfg.configured || cfg.api_key_source !== "saved";

    renderQuickActions();
  }

  function renderQuickActions() {
    if (!elQuickBar) return;
    const actions = (state.config && Array.isArray(state.config.quick_actions)) ? state.config.quick_actions : [];
    elQuickBar.innerHTML = "";
    actions.forEach((act) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "ai-quick-chip";
      btn.textContent = tr(act.label);
      btn.title = tr(act.prompt);
      btn.disabled = state.busy;
      btn.addEventListener("click", () => {
        sendMessage(act.prompt);
      });
      elQuickBar.appendChild(btn);
    });
  }

  function renderMessages() {
    if (!elMsgList) return;
    if (!state.messages.length) {
      const ctx = detectRuntimeContext();
      const roleTip = ctx.role === "simulator"
        ? tr("可巡检模型潮流、排查越限告警、注入气象工况、下发遥控遥调或编排分组演练。")
        : tr("可诊断教员联调延迟、分析新能源优化策略、查看演练四维得分或辅助应急闭环调控。");
      elMsgList.innerHTML = `
        <div class="ai-empty-state">
          <div class="ai-empty-title">${escapeHtml(tr("DeepSeek + Harness 工程值班助手"))}</div>
          <p class="ai-empty-desc">${escapeHtml(roleTip)}</p>
          <div class="ai-empty-meta">
            <span>${escapeHtml(tr("只读查询自动执行"))}</span>
            <span>·</span>
            <span>${escapeHtml(tr("高危控机需人工审批"))}</span>
            <span>·</span>
            <span>Ctrl+I</span>
          </div>
        </div>
      `;
      return;
    }

    elMsgList.innerHTML = state.messages.map((msg, idx) => renderMessageCard(msg, idx)).join("");
    elMsgList.scrollTop = elMsgList.scrollHeight;
  }

  function renderMessageCard(msg, idx) {
    if (msg.role === "user") {
      return `
        <div class="ai-msg is-user" data-msg-idx="${idx}">
          <div class="ai-msg-bubble">${escapeHtml(msg.content)}</div>
        </div>
      `;
    }

    const reasoningHtml = msg.reasoning
      ? `<details class="ai-fold-box ai-reasoning-box">
          <summary>${escapeHtml(tr("思考过程"))}</summary>
          <div class="ai-reasoning-body">${escapeHtml(msg.reasoning)}</div>
        </details>`
      : "";

    const traces = Array.isArray(msg.trace) ? msg.trace : [];
    const totalMs = traces.reduce((acc, t) => acc + (Number(t.elapsed_ms) || 0), 0);
    const traceHtml = traces.length
      ? `<details class="ai-fold-box ai-trace-box"${msg.pending_approvals && msg.pending_approvals.length ? " open" : ""}>
          <summary>
            <span>${escapeHtml(tr("Harness 工具轨迹"))} (${traces.length})</span>
            <small class="mono-cell">${Math.round(totalMs)} ms</small>
          </summary>
          <div class="ai-trace-list">
            ${traces.map((t) => {
              const stCls = t.status === "error" ? "is-err" : (t.status === "pending_approval" ? "is-wait" : (t.status === "rejected" ? "is-rej" : "is-ok"));
              const stTxt = t.status === "error" ? tr("失败") : (t.status === "pending_approval" ? tr("待审批") : (t.status === "rejected" ? tr("已拒绝") : tr("完成")));
              const detailPayload = t.error ? { error: t.error } : (t.result !== undefined ? t.result : t.arguments);
              return `<div class="ai-trace-item">
                <div class="ai-trace-head">
                  ${riskBadgeHtml(t.risk_level)}
                  <strong class="ai-trace-title">${escapeHtml(tr(t.title || t.tool))}</strong>
                  <code class="ai-trace-name">${escapeHtml(t.tool)}</code>
                  <span class="ai-trace-status ${stCls}">${escapeHtml(stTxt)}</span>
                  <small class="mono-cell">${Math.round(Number(t.elapsed_ms) || 0)}ms</small>
                </div>
                <pre class="ai-trace-json">${escapeHtml(JSON.stringify(detailPayload, null, 2).slice(0, 1200))}</pre>
              </div>`;
            }).join("")}
          </div>
        </details>`
      : "";

    const approvals = Array.isArray(msg.pending_approvals) ? msg.pending_approvals : [];
    const approvalsHtml = approvals.length
      ? `<div class="ai-approval-stack">
          ${approvals.map((ap) => {
            const doneState = ap._resolved || "";
            const argsJson = JSON.stringify(ap.arguments || {}, null, 2);
            const actionsHtml = doneState
              ? `<div class="ai-approval-resolved ${doneState === "approved" ? "is-ok" : "is-rej"}">${escapeHtml(doneState === "approved" ? tr("已批准执行") : tr("已拒绝执行"))}</div>`
              : `<div class="ai-approval-actions">
                  <button type="button" class="ai-appr-btn" data-ai-approve-id="${escapeHtml(ap.approval_id)}" data-ai-decision="reject">${escapeHtml(tr("拒绝"))}</button>
                  <button type="button" class="ai-appr-btn danger-button" data-ai-approve-id="${escapeHtml(ap.approval_id)}" data-ai-decision="approve">${escapeHtml(tr("确认执行"))}</button>
                </div>`;
            return `<div class="ai-approval-card">
              <div class="ai-approval-head">
                ${riskBadgeHtml(ap.risk_level)}
                <strong>${escapeHtml(tr(ap.title || ap.tool_name))}</strong>
                <code>${escapeHtml(ap.tool_name)}</code>
              </div>
              <pre class="ai-approval-args">${escapeHtml(argsJson)}</pre>
              ${actionsHtml}
            </div>`;
          }).join("")}
        </div>`
      : "";

    const pages = Array.isArray(msg.suggested_pages) ? msg.suggested_pages : [];
    const pagesHtml = pages.length
      ? `<div class="ai-nav-chips">
          ${pages.map((p) => `<button type="button" class="ai-nav-chip" data-ai-goto-page="${escapeHtml(p)}">${escapeHtml(tr("前往"))} ${escapeHtml(tr(PAGE_LABELS[p] || p))}</button>`).join("")}
        </div>`
      : "";

    const bodyHtml = msg.error
      ? `<div class="ai-msg-error">${escapeHtml(msg.error)}</div>`
      : `<div class="ai-md-body">${renderMarkdownSafe(msg.content || "")}</div>`;

    return `
      <div class="ai-msg is-assistant" data-msg-idx="${idx}">
        <div class="ai-msg-bubble">
          ${reasoningHtml}
          ${traceHtml}
          ${bodyHtml}
          ${approvalsHtml}
          ${pagesHtml}
        </div>
      </div>
    `;
  }

  function setBusy(busy) {
    state.busy = Boolean(busy);
    if (elSendBtn) {
      elSendBtn.disabled = state.busy;
      elSendBtn.textContent = state.busy ? tr("执行中...") : tr("发送");
    }
    if (elInput) elInput.disabled = state.busy;
    if (elQuickBar) {
      elQuickBar.querySelectorAll("button").forEach((b) => {
        b.disabled = state.busy;
      });
    }
  }

  async function loadConfig() {
    try {
      state.config = await apiJson("/api/ai/config", { method: "GET" });
      renderConfigStatus();
    } catch (err) {
      if (elStatusPill) {
        elStatusPill.className = "ai-mode-pill is-err";
        elStatusPill.textContent = tr("离线");
        elStatusPill.title = String(err.message || err);
      }
    }
  }

  async function saveConfig(action = "save") {
    const keyInput = document.getElementById("aiCfgApiKey");
    const urlInput = document.getElementById("aiCfgBaseUrl");
    const apprSel = document.getElementById("aiCfgApprovalMode");
    const payload = {
      action,
      base_url: urlInput ? urlInput.value.trim() : "",
      model: elModelSelect ? elModelSelect.value : "deepseek-chat",
      approval_mode: apprSel ? apprSel.value : "high_risk",
    };
    if (keyInput && keyInput.value.trim()) {
      payload.api_key = keyInput.value.trim();
    }
    if (elConfigMsg) {
      elConfigMsg.className = "ai-cfg-msg";
      elConfigMsg.textContent = action === "test" ? tr("正在测试 DeepSeek 连通性...") : tr("正在保存...");
    }
    try {
      const res = await apiJson("/api/ai/config", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.config = res;
      renderConfigStatus();
      if (elConfigMsg) {
        elConfigMsg.className = "ai-cfg-msg is-ok";
        if (action === "test" && res.test_result) {
          elConfigMsg.textContent = `${tr("连通成功")} · ${res.test_result.model} (${res.test_result.elapsed_ms} ms)`;
        } else {
          elConfigMsg.textContent = tr("配置已保存");
        }
      }
    } catch (err) {
      if (elConfigMsg) {
        elConfigMsg.className = "ai-cfg-msg is-err";
        elConfigMsg.textContent = String(err.message || err);
      }
    }
  }

  async function clearSavedApiKey() {
    if (elConfigMsg) elConfigMsg.textContent = tr("正在清除...");
    try {
      state.config = await apiJson("/api/ai/config", {
        method: "POST",
        body: JSON.stringify({ clear_api_key: true }),
      });
      renderConfigStatus();
      if (elConfigMsg) {
        elConfigMsg.className = "ai-cfg-msg is-ok";
        elConfigMsg.textContent = tr("已清除本地保存的密钥");
      }
    } catch (err) {
      if (elConfigMsg) {
        elConfigMsg.className = "ai-cfg-msg is-err";
        elConfigMsg.textContent = String(err.message || err);
      }
    }
  }

  function recountPendingApprovals() {
    let count = 0;
    state.messages.forEach((m) => {
      if (Array.isArray(m.pending_approvals)) {
        m.pending_approvals.forEach((ap) => {
          if (!ap._resolved) count += 1;
        });
      }
    });
    state.pendingCount = count;
    syncTriggerBadge();
  }

  async function sendMessage(rawText) {
    const text = String(rawText != null ? rawText : (elInput ? elInput.value : "")).trim();
    if (!text || state.busy) return;
    if (rawText == null && elInput) {
      elInput.value = "";
      elInput.style.height = "";
    }

    syncHeaderContext();
    state.messages.push({ role: "user", content: text });
    const loadingMsg = { role: "assistant", content: tr("正在调用 Harness 分析与执行..."), trace: [], pending_approvals: [] };
    state.messages.push(loadingMsg);
    renderMessages();
    setBusy(true);

    try {
      const res = await apiJson("/api/ai/chat", {
        method: "POST",
        body: JSON.stringify({
          message: text,
          session_id: state.sessionId || undefined,
          context: detectRuntimeContext(),
        }),
      });
      if (res.session_id) {
        state.sessionId = res.session_id;
        try { sessionStorage.setItem(SESSION_STORAGE_KEY, res.session_id); } catch (_e) {}
      }
      Object.assign(loadingMsg, {
        content: res.reply || "",
        reasoning: res.reasoning || "",
        trace: res.trace || [],
        pending_approvals: res.pending_approvals || [],
        suggested_pages: res.suggested_pages || [],
        mode: res.mode || "",
      });
      if (res.refresh_ui) triggerUiRefresh();
    } catch (err) {
      loadingMsg.content = "";
      loadingMsg.error = String(err.message || err);
    } finally {
      setBusy(false);
      recountPendingApprovals();
      renderMessages();
    }
  }

  async function handleApproval(approvalId, decision) {
    if (state.busy) return;
    // 标记卡片状态防止重复点击
    state.messages.forEach((m) => {
      if (Array.isArray(m.pending_approvals)) {
        m.pending_approvals.forEach((ap) => {
          if (ap.approval_id === approvalId) {
            ap._resolved = decision === "approve" ? "approved" : "rejected";
          }
        });
      }
    });
    const followMsg = { role: "assistant", content: tr("正在执行审批结果并汇总..."), trace: [], pending_approvals: [] };
    state.messages.push(followMsg);
    recountPendingApprovals();
    renderMessages();
    setBusy(true);

    try {
      const res = await apiJson("/api/ai/approve", {
        method: "POST",
        body: JSON.stringify({ approval_id: approvalId, decision }),
      });
      Object.assign(followMsg, {
        content: res.reply || "",
        reasoning: res.reasoning || "",
        trace: res.trace || [],
        pending_approvals: res.pending_approvals || [],
        suggested_pages: res.suggested_pages || [],
      });
      if (res.refresh_ui) triggerUiRefresh();
    } catch (err) {
      followMsg.content = "";
      followMsg.error = String(err.message || err);
    } finally {
      setBusy(false);
      recountPendingApprovals();
      renderMessages();
    }
  }

  async function resetConversation() {
    if (state.busy) return;
    const oldSid = state.sessionId;
    state.messages = [];
    state.sessionId = "";
    state.pendingCount = 0;
    try { sessionStorage.removeItem(SESSION_STORAGE_KEY); } catch (_e) {}
    syncTriggerBadge();
    renderMessages();
    if (oldSid) {
      apiJson("/api/ai/sessions/reset", {
        method: "POST",
        body: JSON.stringify({ session_id: oldSid }),
      }).catch(() => {});
    }
  }

  function setOpen(nextOpen) {
    state.open = Boolean(nextOpen);
    if (elDrawer) {
      elDrawer.hidden = !state.open;
      elDrawer.classList.toggle("is-open", state.open);
    }
    syncTriggerBadge();
    if (state.open) {
      syncHeaderContext();
      if (!state.config) loadConfig();
      setTimeout(() => {
        if (elInput && !state.configOpen) elInput.focus();
      }, 40);
    }
  }

  function toggleWide() {
    state.wide = !state.wide;
    if (elDrawer) elDrawer.classList.toggle("is-wide", state.wide);
    try { localStorage.setItem(WIDE_STORAGE_KEY, state.wide ? "1" : "0"); } catch (_e) {}
  }

  function mountTriggerButton() {
    if (document.getElementById("topbarAiAssistantBtn")) {
      elTrigger = document.getElementById("topbarAiAssistantBtn");
      elTriggerBadge = document.getElementById("topbarAiPendingBadge");
      return;
    }

    const btn = document.createElement("button");
    btn.id = "topbarAiAssistantBtn";
    btn.type = "button";
    btn.className = "topbar-ai-btn";
    btn.title = `${tr("AI 助手")} (Ctrl+I)`;
    btn.innerHTML = `
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/>
        <path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/>
      </svg>
      <span id="topbarAiBtnText">${escapeHtml(tr("AI 助手"))}</span>
      <span id="topbarAiPendingBadge" class="topbar-ai-badge" hidden>0</span>
    `;
    btn.addEventListener("click", () => setOpen(!state.open));

    // 优先挂入 UX 增强后的可见顶栏枢纽组（#uxManualHub 左侧），避免误落入隐藏的下拉菜单或旧工具组
    const manualHub = document.querySelector(".topbar #uxManualHub, .topbar .ux-manual-hub");
    const topbarHubs = document.querySelector(".topbar .ux-topbar-hubs, .topbar .ux-topbar-right");
    const visibleUtility = Array.from(document.querySelectorAll(".topbar .topbar-utility-group")).find(
      (el) => el.offsetParent !== null
    );
    if (manualHub && manualHub.parentElement) {
      manualHub.parentElement.insertBefore(btn, manualHub);
    } else if (topbarHubs) {
      topbarHubs.appendChild(btn);
    } else if (visibleUtility) {
      visibleUtility.prepend(btn);
    } else {
      btn.classList.add("is-floating-fallback");
      document.body.appendChild(btn);
    }

    elTrigger = btn;
    elTriggerBadge = btn.querySelector("#topbarAiPendingBadge");
  }

  function mountDrawer() {
    if (document.getElementById("polarAiDrawer")) return;

    const drawer = document.createElement("aside");
    drawer.id = "polarAiDrawer";
    drawer.className = `ai-assistant-drawer${state.wide ? " is-wide" : ""}`;
    drawer.setAttribute("role", "dialog");
    drawer.setAttribute("aria-label", tr("AI 助手"));
    drawer.hidden = true;

    drawer.innerHTML = `
      <div class="ai-drawer-head" id="aiDrawerDragHandle">
        <div class="ai-head-left">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/>
          </svg>
          <strong id="aiDrawerTitle">${escapeHtml(tr("AI 助手"))}</strong>
          <span id="aiModePill" class="ai-mode-pill is-local">${escapeHtml(tr("本地诊断"))}</span>
          <span id="aiContextTag" class="ai-context-tag" title="">--</span>
        </div>
        <div class="ai-head-actions">
          <select id="aiModelSelect" class="ai-model-select" aria-label="DeepSeek Model">
            <option value="deepseek-chat">deepseek-chat</option>
            <option value="deepseek-reasoner">deepseek-reasoner</option>
          </select>
          <button id="aiConfigToggleBtn" type="button" class="ai-head-btn" title="${escapeHtml(tr("DeepSeek 配置"))}">${escapeHtml(tr("配置"))}</button>
          <button id="aiResetBtn" type="button" class="ai-head-btn" title="${escapeHtml(tr("清空对话"))}">${escapeHtml(tr("清空"))}</button>
          <button id="aiWideToggleBtn" type="button" class="ai-head-icon" title="${escapeHtml(tr("切换宽窄视图"))}" aria-label="${escapeHtml(tr("切换宽窄视图"))}">
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M8 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h3M16 3h3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-3"/></svg>
          </button>
          <button id="aiCloseBtn" type="button" class="ai-head-icon" title="${escapeHtml(tr("关闭"))}" aria-label="${escapeHtml(tr("关闭"))}">
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg>
          </button>
        </div>
      </div>

      <section id="aiConfigPanel" class="ai-config-panel" hidden>
        <div class="ai-cfg-grid">
          <label class="ai-cfg-field">
            <span id="aiCfgKeyLabel">DeepSeek API Key</span>
            <input id="aiCfgApiKey" type="password" autocomplete="off" placeholder="sk-..." />
          </label>
          <label class="ai-cfg-field">
            <span id="aiCfgUrlLabel">Base URL</span>
            <input id="aiCfgBaseUrl" type="text" list="aiBaseUrlPresets" value="https://api.deepseek.com" />
            <datalist id="aiBaseUrlPresets">
              <option value="https://api.deepseek.com"></option>
              <option value="https://api.deepseek.com/v1"></option>
            </datalist>
          </label>
          <label class="ai-cfg-field">
            <span id="aiCfgApprLabel">${escapeHtml(tr("审批策略"))}</span>
            <select id="aiCfgApprovalMode">
              <option value="high_risk">${escapeHtml(tr("高危控机需审批"))}</option>
              <option value="all_writes">${escapeHtml(tr("全部写操作需审批"))}</option>
            </select>
          </label>
        </div>
        <div class="ai-cfg-foot">
          <span id="aiCfgMsg" class="ai-cfg-msg"></span>
          <div class="ai-cfg-btns">
            <button id="aiCfgClearKeyBtn" type="button" class="ai-head-btn danger-outline" hidden>${escapeHtml(tr("清除密钥"))}</button>
            <button id="aiCfgTestBtn" type="button" class="ai-head-btn">${escapeHtml(tr("测试连接"))}</button>
            <button id="aiCfgSaveBtn" type="button" class="ai-head-btn primary">${escapeHtml(tr("保存配置"))}</button>
          </div>
        </div>
      </section>

      <div id="aiQuickBar" class="ai-quick-bar"></div>
      <div id="aiMsgList" class="ai-msg-list" aria-live="polite"></div>

      <form id="aiComposerForm" class="ai-composer">
        <textarea id="aiComposerInput" rows="2" placeholder="${escapeHtml(tr("输入问题或调度指令（Enter 发送，Shift+Enter 换行）..."))}"></textarea>
        <button id="aiSendBtn" type="submit" class="primary ai-send-btn">${escapeHtml(tr("发送"))}</button>
      </form>
    `;

    document.body.appendChild(drawer);

    elDrawer = drawer;
    elStatusPill = drawer.querySelector("#aiModePill");
    elCtxTag = drawer.querySelector("#aiContextTag");
    elModelSelect = drawer.querySelector("#aiModelSelect");
    elConfigPanel = drawer.querySelector("#aiConfigPanel");
    elQuickBar = drawer.querySelector("#aiQuickBar");
    elMsgList = drawer.querySelector("#aiMsgList");
    elInput = drawer.querySelector("#aiComposerInput");
    elSendBtn = drawer.querySelector("#aiSendBtn");
    elConfigMsg = drawer.querySelector("#aiCfgMsg");

    drawer.querySelector("#aiCloseBtn").addEventListener("click", () => setOpen(false));
    drawer.querySelector("#aiWideToggleBtn").addEventListener("click", toggleWide);
    drawer.querySelector("#aiResetBtn").addEventListener("click", resetConversation);
    drawer.querySelector("#aiConfigToggleBtn").addEventListener("click", () => {
      state.configOpen = !state.configOpen;
      elConfigPanel.hidden = !state.configOpen;
      if (state.configOpen) loadConfig();
    });
    drawer.querySelector("#aiCfgSaveBtn").addEventListener("click", () => saveConfig("save"));
    drawer.querySelector("#aiCfgTestBtn").addEventListener("click", () => saveConfig("test"));
    drawer.querySelector("#aiCfgClearKeyBtn").addEventListener("click", clearSavedApiKey);

    elModelSelect.addEventListener("change", () => {
      saveConfig("save");
    });

    drawer.querySelector("#aiComposerForm").addEventListener("submit", (e) => {
      e.preventDefault();
      sendMessage();
    });

    elInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendMessage();
      }
    });

    elMsgList.addEventListener("click", (e) => {
      const target = e.target;
      if (!(target instanceof Element)) return;
      const apprBtn = target.closest("[data-ai-approve-id]");
      if (apprBtn) {
        handleApproval(apprBtn.getAttribute("data-ai-approve-id"), apprBtn.getAttribute("data-ai-decision"));
        return;
      }
      const gotoBtn = target.closest("[data-ai-goto-page]");
      if (gotoBtn) {
        navigateToPage(gotoBtn.getAttribute("data-ai-goto-page"));
      }
    });

    renderMessages();
  }

  function applyLanguageRefresh() {
    const btnText = document.getElementById("topbarAiBtnText");
    if (btnText) btnText.textContent = tr("AI 助手");
    if (elTrigger) elTrigger.title = `${tr("AI 助手")} (Ctrl+I)`;
    const titleEl = document.getElementById("aiDrawerTitle");
    if (titleEl) titleEl.textContent = tr("AI 助手");
    const cfgToggle = document.getElementById("aiConfigToggleBtn");
    if (cfgToggle) cfgToggle.textContent = tr("配置");
    const resetBtn = document.getElementById("aiResetBtn");
    if (resetBtn) resetBtn.textContent = tr("清空");
    const apprLabel = document.getElementById("aiCfgApprLabel");
    if (apprLabel) apprLabel.textContent = tr("审批策略");
    const apprSel = document.getElementById("aiCfgApprovalMode");
    if (apprSel && apprSel.options.length >= 2) {
      apprSel.options[0].textContent = tr("高危控机需审批");
      apprSel.options[1].textContent = tr("全部写操作需审批");
    }
    const clearBtn = document.getElementById("aiCfgClearKeyBtn");
    if (clearBtn) clearBtn.textContent = tr("清除密钥");
    const testBtn = document.getElementById("aiCfgTestBtn");
    if (testBtn) testBtn.textContent = tr("测试连接");
    const saveBtn = document.getElementById("aiCfgSaveBtn");
    if (saveBtn) saveBtn.textContent = tr("保存配置");
    if (elInput) elInput.placeholder = tr("输入问题或调度指令（Enter 发送，Shift+Enter 换行）...");
    if (elSendBtn) elSendBtn.textContent = state.busy ? tr("执行中...") : tr("发送");
    syncHeaderContext();
    renderConfigStatus();
    renderMessages();
  }

  function bindGlobalShortcutsAndObservers() {
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && String(e.key || "").toLowerCase() === "i") {
        e.preventDefault();
        setOpen(!state.open);
        return;
      }
      if (e.key === "Escape" && state.open) {
        setOpen(false);
      }
    });

    // 监听页面与模型切换，实时刷新上下文胶囊
    document.addEventListener("click", (e) => {
      if (!state.open) return;
      const target = e.target;
      if (target instanceof Element && target.closest(".page-nav button[data-nav-page]")) {
        setTimeout(syncHeaderContext, 60);
      }
    });
    const modelSel = document.getElementById("modelSelector");
    if (modelSel) {
      modelSel.addEventListener("change", () => setTimeout(syncHeaderContext, 60));
    }
  }

  function init() {
    // 稍作微延迟确保 ux-enhancements.js 已装配顶栏工具栏（含说明书按钮）
    const mount = () => {
      mountTriggerButton();
      mountDrawer();
      bindGlobalShortcutsAndObservers();
      loadConfig();
    };
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => setTimeout(mount, 80), { once: true });
    } else {
      setTimeout(mount, 80);
    }
  }

  window.PolarAiAssistant = {
    open: () => setOpen(true),
    close: () => setOpen(false),
    toggle: () => setOpen(!state.open),
    ask: (prompt) => {
      setOpen(true);
      return sendMessage(prompt);
    },
    onLanguageChange: applyLanguageRefresh,
  };

  init();
})();
