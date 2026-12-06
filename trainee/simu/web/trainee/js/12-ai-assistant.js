/* ==========================================================================
   极地微电网双端共享 DeepSeek + Harness 实用化 AI 工作台弹窗（V3）
   单一真源：shared/simu/web/common/ai-assistant.js
   核心能力：
   1. 窗口大小自由调节：左边缘拖拽调宽、底边/左下角调高、标准/宽屏/全屏快捷预设并持久化；
   2. 风格 100% 跟随主画面 14 套深浅主题（含结果页 HTML iframe 实时主题同步注入）；
   3. 左侧「历史指令」可显隐/可拖宽侧栏：搜索高亮、时间/状态筛选、单删/删筛选/清空（模态确认）、
      右键菜单、按角色本地持久化与输入框 ↑/↓ 翻阅历史；
   4. 独立「结果」页 + 宽屏可拖分隔条「分屏」视图：Markdown 富文本与交互式 HTML 报告直览、
      上一份/下一份、网页/原文切换、打印、下载、新窗口打开、代码块一键复制；
   5. 完整指令队列：自动排队、↳ 插入当前（真实后端 Steer）、上下移/拖拽排序、撤回编辑、
      删除排队项、执行中「中止」（真实后端 Cancel + AbortController）；
   6. 每浏览器独立 client_id 隔离，配合后端支持 10+ 人并行独立交互零冲突。
   ========================================================================== */
(() => {
  if (window.__polarAiAssistantInitialized) return;
  window.__polarAiAssistantInitialized = true;

  const CLIENT_ID_KEY = "polarAiClientId_v1";
  const SESSION_KEY_PREFIX = "polarAiSessionId_";
  const HISTORY_KEY_PREFIX = "polarAiHistory_v2_";
  const PREFS_KEY = "polarAiWorkbenchPrefs_v2";
  const MAX_HISTORY_ITEMS = 80;
  const MAX_PERSIST_REPLY_LEN = 120000;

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
    const raw = String(text || "");
    if (typeof window.translatePhrase === "function") {
      const translated = window.translatePhrase(raw);
      if (translated && translated !== raw) return translated;
    }
    if (typeof window.t === "function") {
      return window.t(raw, params);
    }
    return raw;
  }

  function currentLang() {
    if (typeof window.getUiLang === "function") return window.getUiLang();
    return document.documentElement.lang || "zh-CN";
  }

  function detectRole() {
    return document.getElementById("traineeRunToggle") ? "trainee" : "simulator";
  }

  function getOrCreateClientId() {
    try {
      let cid = localStorage.getItem(CLIENT_ID_KEY);
      if (!cid || cid.length < 6) {
        cid = `cli-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
        localStorage.setItem(CLIENT_ID_KEY, cid);
      }
      return cid;
    } catch (_e) {
      return `cli-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
    }
  }

  function genId(prefix) {
    return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
  }

  function escapeHtml(raw) {
    return String(raw == null ? "" : raw)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function highlightText(raw, query) {
    const text = String(raw == null ? "" : raw);
    const q = String(query || "").trim();
    if (!q) return escapeHtml(text);
    const low = text.toLowerCase();
    const qLow = q.toLowerCase();
    let out = "";
    let pos = 0;
    let idx = low.indexOf(qLow, pos);
    while (idx !== -1) {
      out += escapeHtml(text.slice(pos, idx));
      out += `<mark class="ai-sb-hl">${escapeHtml(text.slice(idx, idx + q.length))}</mark>`;
      pos = idx + q.length;
      idx = low.indexOf(qLow, pos);
    }
    out += escapeHtml(text.slice(pos));
    return out;
  }

  function fmtTimeShort(ts) {
    const d = new Date(Number(ts || Date.now()));
    const now = new Date();
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    const ss = String(d.getSeconds()).padStart(2, "0");
    if (d.toDateString() === now.toDateString()) return `${hh}:${mm}:${ss}`;
    const mo = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    return `${mo}-${dd} ${hh}:${mm}`;
  }

  function stripMarkdownSummary(md) {
    return String(md || "")
      .replace(/```[\s\S]*?```/g, " [HTML/代码块] ")
      .replace(/[#>*`_\[\]]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 110);
  }

  /** 从 Markdown 回复中提取可独立渲染的 HTML 报告代码块 */
  function extractHtmlReport(replyText) {
    const src = String(replyText || "");
    const fence = src.match(/```(?:html|htm)\s*\n([\s\S]*?)```/i);
    if (fence && /<(?:!doctype\s+html|html|body|div|table|section)\b/i.test(fence[1])) {
      return fence[1].trim();
    }
    const rawDoc = src.match(/(<!doctype\s+html[\s\S]*?<\/html>)/i);
    if (rawDoc) return rawDoc[1].trim();
    return "";
  }

  /** 完整 Markdown 安全渲染（含表格、标题、列表、引用与带复制按钮的代码块） */
  function renderMarkdownSafe(text, opts = {}) {
    let src = String(text || "").replace(/\r\n/g, "\n");
    if (opts.stripHtmlFence) {
      src = src.replace(/```(?:html|htm)\s*\n[\s\S]*?```/gi, () =>
        `> ${tr("已生成独立 HTML 交互报告，请点击上方「结果」页签查看。")}`
      );
    }

    const codeBlocks = [];
    const placeholderSrc = src.replace(/```([\w-]*)\n([\s\S]*?)```/g, (_m, lang, code) => {
      const idx = codeBlocks.length;
      const body = String(code || "").trimEnd();
      codeBlocks.push(
        `<div class="ai-md-pre-wrap">` +
          `<button type="button" class="ai-code-copy-btn" data-copy-code="${idx}">${escapeHtml(tr("复制"))}</button>` +
          `<pre class="ai-md-pre"><code class="ai-md-code" data-lang="${escapeHtml(lang || "")}">${escapeHtml(body)}</code></pre>` +
        `</div>`
      );
      return `@@CODEBLOCK_${idx}@@`;
    });

    const inlineFmt = (line) => {
      let s = escapeHtml(line);
      s = s.replace(/`([^`]+)`/g, '<code class="ai-md-inline">$1</code>');
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      return s;
    };

    const lines = placeholderSrc.split("\n");
    const out = [];
    let inUl = false;
    let inOl = false;
    const closeLists = () => {
      if (inUl) { out.push("</ul>"); inUl = false; }
      if (inOl) { out.push("</ol>"); inOl = false; }
    };

    for (let i = 0; i < lines.length; i += 1) {
      const rawLine = lines[i];
      const line = rawLine.trimEnd();
      const cbMatch = line.trim().match(/^@@CODEBLOCK_(\d+)@@$/);
      if (cbMatch) {
        closeLists();
        out.push(codeBlocks[Number(cbMatch[1])] || "");
        continue;
      }

      // 识别标准 Markdown 表格
      if (
        line.includes("|") &&
        i + 1 < lines.length &&
        /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])
      ) {
        closeLists();
        const parseRow = (rowStr) =>
          rowStr.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => inlineFmt(c.trim()));
        const headers = parseRow(line);
        i += 2;
        const bodyRows = [];
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          bodyRows.push(parseRow(lines[i]));
          i += 1;
        }
        i -= 1;
        const thead = `<thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>`;
        const tbody = `<tbody>${bodyRows
          .map((r) => `<tr>${headers.map((_, ci) => `<td>${r[ci] || ""}</td>`).join("")}</tr>`)
          .join("")}</tbody>`;
        out.push(`<div class="ai-md-table-wrap"><table>${thead}${tbody}</table></div>`);
        continue;
      }

      if (!line.trim()) {
        closeLists();
        continue;
      }
      if (/^#{1,4}\s+/.test(line)) {
        closeLists();
        const lvl = Math.min(4, line.match(/^(#+)/)[1].length);
        const tag = lvl === 1 ? "h2" : lvl === 2 ? "h3" : "h4";
        out.push(`<${tag} class="ai-md-h">${inlineFmt(line.replace(/^#{1,4}\s+/, ""))}</${tag}>`);
      } else if (/^---+$/.test(line.trim())) {
        closeLists();
        out.push("<hr class=\"ai-md-hr\" />");
      } else if (/^>\s?/.test(line)) {
        closeLists();
        out.push(`<blockquote class="ai-md-quote">${inlineFmt(line.replace(/^>\s?/, ""))}</blockquote>`);
      } else if (/^[-*]\s+/.test(line)) {
        if (inOl) { out.push("</ol>"); inOl = false; }
        if (!inUl) { out.push('<ul class="ai-md-list">'); inUl = true; }
        out.push(`<li>${inlineFmt(line.replace(/^[-*]\s+/, ""))}</li>`);
      } else if (/^\d+\.\s+/.test(line)) {
        if (inUl) { out.push("</ul>"); inUl = false; }
        if (!inOl) { out.push('<ol class="ai-md-list">'); inOl = true; }
        out.push(`<li>${inlineFmt(line.replace(/^\d+\.\s+/, ""))}</li>`);
      } else {
        closeLists();
        out.push(`<p class="ai-md-p">${inlineFmt(line)}</p>`);
      }
    }
    closeLists();
    return out.join("");
  }

  /** 读取当前主画面 CSS 主题变量，用于同步注入结果页 HTML iframe */
  function readHostThemeVars() {
    const cs = getComputedStyle(document.documentElement);
    const get = (name, fallback) => String(cs.getPropertyValue(name) || "").trim() || fallback;
    const bg = get("--bg", "#0c121b");
    const theme = document.documentElement.getAttribute("data-theme") || "precision-dark";
    const isLight = /light|arctic|nordic|daylight|solarized-light|alabaster/i.test(theme) ||
      (() => {
        const m = bg.match(/^#([0-9a-f]{6})$/i);
        if (!m) return false;
        const n = parseInt(m[1], 16);
        const lum = (0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
        return lum > 0.56;
      })();
    return {
      theme,
      isLight,
      bg,
      surface: get("--surface", isLight ? "#ffffff" : "#141d2b"),
      surfaceSubtle: get("--surface-subtle", isLight ? "#f1f5f9" : "#1b2638"),
      ink: get("--ink", isLight ? "#0f172a" : "#e2e8f0"),
      muted: get("--muted", isLight ? "#475569" : "#94a3b8"),
      line: get("--line", isLight ? "#cbd5e1" : "rgba(148,163,184,0.22)"),
      teal: get("--teal", "#0284c7"),
      green: get("--green", "#16a34a"),
      amber: get("--amber", "#d97706"),
      red: get("--red", "#dc2626"),
    };
  }

  /** 将主画面主题变量注入独立 HTML 报告，使 iframe 100% 跟随主画面 14 套皮肤换肤 */
  function injectHostThemeIntoHtml(htmlDoc) {
    const v = readHostThemeVars();
    const css =
      `<style id="polar-ai-theme-sync">` +
      `:root{color-scheme:${v.isLight ? "light" : "dark"};` +
      `--bg:${v.bg};--surface:${v.surface};--surface-subtle:${v.surfaceSubtle};` +
      `--ink:${v.ink};--muted:${v.muted};--line:${v.line};--accent:${v.teal};` +
      `--ok:${v.green};--warn:${v.amber};--danger:${v.red};}` +
      `html,body{background:${v.bg} !important;color:${v.ink} !important;}` +
      `.kpi,.qbox,.card,.panel,section,article{background:${v.surface} !important;border-color:${v.line} !important;color:${v.ink} !important;}` +
      `table{border-color:${v.line} !important;color:${v.ink} !important;}` +
      `th{background:${v.surfaceSubtle} !important;color:${v.muted} !important;border-color:${v.line} !important;}` +
      `td{border-color:${v.line} !important;color:${v.ink} !important;}` +
      `code,pre{background:${v.surfaceSubtle} !important;color:${v.teal} !important;border-color:${v.line} !important;}` +
      `a{color:${v.teal} !important;}` +
      `</style>`;
    const doc = String(htmlDoc || "");
    if (/<\/head>/i.test(doc)) return doc.replace(/<\/head>/i, `${css}</head>`);
    if (/<body[^>]*>/i.test(doc)) return doc.replace(/<body([^>]*)>/i, `<head>${css}</head><body$1>`);
    return `<!doctype html><html><head><meta charset="utf-8">${css}</head><body>${doc}</body></html>`;
  }

  function detectRuntimeContext() {
    const role = detectRole();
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
      role,
      active_model: activeModel && activeModel !== "默认模型" ? activeModel : "",
      active_page: activePage,
      lang: currentLang(),
    };
  }

  async function apiJson(url, options = {}) {
    const headers = {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-AI-Client-Id": state.clientId,
      ...(options.headers || {}),
    };
    const resp = await fetch(url, { ...options, headers });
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
    if (level === "read_only") return `<span class="ai-risk-pill is-ro">${escapeHtml(tr("只读"))}</span>`;
    if (level === "write") return `<span class="ai-risk-pill is-wr">${escapeHtml(tr("写操作"))}</span>`;
    return `<span class="ai-risk-pill is-danger">${escapeHtml(tr("高危控机"))}</span>`;
  }

  function statusBadgeHtml(status) {
    if (status === "running") return `<span class="ai-sb-badge is-work">${escapeHtml(tr("执行中"))}</span>`;
    if (status === "pending_approval") return `<span class="ai-sb-badge is-work">${escapeHtml(tr("待审批"))}</span>`;
    if (status === "error") return `<span class="ai-sb-badge is-err">${escapeHtml(tr("失败"))}</span>`;
    if (status === "cancelled") return `<span class="ai-sb-badge is-cancel">${escapeHtml(tr("已中止"))}</span>`;
    return `<span class="ai-sb-badge is-ok">${escapeHtml(tr("已完成"))}</span>`;
  }

  function loadPrefs() {
    try {
      const raw = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
      if (raw && typeof raw === "object") return raw;
    } catch (_e) {}
    return {};
  }

  function savePrefs() {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({
          width: state.drawerWidth,
          height: state.drawerHeight,
          preset: state.sizePreset,
          sidebarOpen: state.sidebarOpen,
          sidebarWidth: state.sidebarWidth,
          splitRatio: state.splitRatio,
          outputFormat: state.outputFormat,
        })
      );
    } catch (_e) {}
  }

  const prefs = loadPrefs();
  const initialRole = detectRole();

  const state = {
    role: initialRole,
    clientId: getOrCreateClientId(),
    sessionId: "",
    open: false,
    configOpen: false,
    busy: false,
    activeReqId: "",
    activeTaskId: "",
    activeAbort: null,
    config: null,
    // 尺寸与布局状态
    sizePreset: prefs.preset || "standard", // standard | wide | max
    drawerWidth: Number(prefs.width) || 740,
    drawerHeight: Number(prefs.height) || 0, // 0 表示自动铺满顶栏以下高度
    sidebarOpen: prefs.sidebarOpen !== undefined ? Boolean(prefs.sidebarOpen) : true,
    sidebarWidth: Number(prefs.sidebarWidth) || 228,
    splitRatio: Number(prefs.splitRatio) || 44, // 分屏左栏百分比
    activeTab: "log", // log | result | split
    resultViewMode: "rendered", // rendered | source
    outputFormat: prefs.outputFormat === "html" ? "html" : "markdown",
    // 历史指令记录（同时承载日志气泡、独立结果页与左侧历史栏）
    tasks: [],
    selectedTaskId: "",
    filterQuery: "",
    filterTime: "all", // all | today | 24h | 7d
    filterStatus: "all", // all | completed | running | error | cancelled
    // 底部等候队列
    queue: [],
    queueCollapsed: false,
    // 输入框 ↑/↓ 历史翻阅
    inputHistIdx: -1,
    inputDraft: "",
    // 右键菜单上下文
    ctxTaskId: "",
    // 待审批计数
    pendingCount: 0,
    toastTimer: null,
  };

  try {
    state.sessionId = sessionStorage.getItem(SESSION_KEY_PREFIX + state.role) || "";
  } catch (_e) {}

  function loadHistory() {
    try {
      const raw = JSON.parse(localStorage.getItem(HISTORY_KEY_PREFIX + state.role) || "[]");
      if (Array.isArray(raw)) {
        state.tasks = raw
          .filter((x) => x && typeof x === "object" && x.id && x.prompt)
          .slice(0, MAX_HISTORY_ITEMS)
          .map((x) => ({
            ...x,
            // 刷新页面后，遗留的 running 状态修正为已中断
            status: x.status === "running" ? "cancelled" : x.status || "completed",
            steers: Array.isArray(x.steers) ? x.steers : [],
            trace: Array.isArray(x.trace) ? x.trace : [],
            pending_approvals: Array.isArray(x.pending_approvals) ? x.pending_approvals : [],
            suggested_pages: Array.isArray(x.suggested_pages) ? x.suggested_pages : [],
          }));
        if (state.tasks.length) {
          state.selectedTaskId = state.tasks[0].id;
        }
      }
    } catch (_e) {
      state.tasks = [];
    }
  }

  function saveHistory() {
    try {
      const compact = state.tasks.slice(0, MAX_HISTORY_ITEMS).map((t) => ({
        id: t.id,
        reqId: t.reqId || "",
        prompt: String(t.prompt || ""),
        reply: String(t.reply || "").slice(0, MAX_PERSIST_REPLY_LEN),
        reasoning: String(t.reasoning || "").slice(0, 8000),
        error: String(t.error || ""),
        status: t.status || "completed",
        outputFormat: t.outputFormat || "markdown",
        mode: t.mode || "",
        model: t.model || "",
        createdAt: t.createdAt || Date.now(),
        elapsedMs: t.elapsedMs || 0,
        steers: Array.isArray(t.steers) ? t.steers.slice(0, 20) : [],
        trace: Array.isArray(t.trace)
          ? t.trace.slice(0, 16).map((trItem) => ({
              tool: trItem.tool,
              title: trItem.title,
              risk_level: trItem.risk_level,
              status: trItem.status,
              elapsed_ms: trItem.elapsed_ms,
              error: trItem.error || "",
            }))
          : [],
        pending_approvals: [],
        suggested_pages: Array.isArray(t.suggested_pages) ? t.suggested_pages.slice(0, 6) : [],
      }));
      localStorage.setItem(HISTORY_KEY_PREFIX + state.role, JSON.stringify(compact));
    } catch (_e) {}
  }

  loadHistory();

  // DOM 引用
  let elTrigger = null;
  let elTriggerBadge = null;
  let elDrawer = null;
  let elStatusPill = null;
  let elCtxTag = null;
  let elModelSelect = null;
  let elConfigPanel = null;
  let elConfigMsg = null;
  let elSidebar = null;
  let elSbList = null;
  let elSbSearch = null;
  let elSbTime = null;
  let elSbStatus = null;
  let elSbCount = null;
  let elTabLog = null;
  let elTabResult = null;
  let elTabSplit = null;
  let elResultBadge = null;
  let elResultTitle = null;
  let elResultTools = null;
  let elStageBody = null;
  let elPaneLog = null;
  let elPaneResult = null;
  let elSplitResize = null;
  let elMsgList = null;
  let elScrollBottomBtn = null;
  let elResultViewport = null;
  let elQueuePanel = null;
  let elQueueList = null;
  let elQueueCount = null;
  let elQuickBar = null;
  let elFmtSelect = null;
  let elInput = null;
  let elSendBtn = null;
  let elCancelBtn = null;
  let elCtxMenu = null;
  let elConfirmMask = null;
  let elToast = null;

  let confirmCallback = null;
  let dragQueueIdx = -1;

  function showToast(msg, tone = "info") {
    if (!elToast) return;
    elToast.textContent = String(msg || "");
    elToast.className = `ai-toast-bar show${tone === "ok" ? " is-ok" : tone === "danger" ? " is-danger" : ""}`;
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      if (elToast) elToast.classList.remove("show");
    }, 2600);
  }

  function triggerUiRefresh() {
    try {
      if (typeof window.refreshAll === "function") window.refreshAll();
      else if (typeof window.refreshActiveModel === "function") window.refreshActiveModel();
      else if (typeof window.refreshFromTeacher === "function") window.refreshFromTeacher();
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
    const badgeNum = state.pendingCount + state.queue.length;
    if (badgeNum > 0) {
      elTriggerBadge.hidden = false;
      elTriggerBadge.textContent = String(badgeNum);
    } else {
      elTriggerBadge.hidden = true;
    }
  }

  function recountPendingApprovals() {
    let n = 0;
    for (const t of state.tasks) {
      if (Array.isArray(t.pending_approvals)) {
        for (const ap of t.pending_approvals) {
          if (!ap._resolved) n += 1;
        }
      }
    }
    state.pendingCount = n;
    syncTriggerBadge();
  }

  // ==================== 尺寸、分屏与主题联动 ====================

  function getMaxDrawerWidth() {
    return Math.max(420, Math.min(1440, window.innerWidth - 16));
  }

  function applyDrawerGeometry() {
    if (!elDrawer) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    elDrawer.classList.toggle("is-max", state.sizePreset === "max");
    elDrawer.classList.toggle("is-wide", state.sizePreset === "wide");

    let targetW = state.drawerWidth;
    if (state.sizePreset === "max") {
      targetW = Math.max(420, vw - 16);
      elDrawer.style.width = `${targetW}px`;
      elDrawer.style.height = "";
    } else {
      targetW = Math.max(400, Math.min(getMaxDrawerWidth(), targetW));
      elDrawer.style.width = `${targetW}px`;
      if (state.drawerHeight && state.drawerHeight >= 380) {
        const clampedH = Math.max(380, Math.min(vh - 58, state.drawerHeight));
        elDrawer.style.height = `${clampedH}px`;
        elDrawer.style.bottom = "auto";
      } else {
        elDrawer.style.height = "";
        elDrawer.style.bottom = "";
      }
    }

    // 侧栏窄抽屉自动切浮层，宽抽屉内嵌
    const narrowDrawer = targetW < 680;
    elDrawer.classList.toggle("is-narrow-drawer", narrowDrawer);
    if (elSidebar) {
      elSidebar.classList.toggle("is-open", state.sidebarOpen);
      elSidebar.style.width = `${Math.max(180, Math.min(340, state.sidebarWidth))}px`;
    }

    // 宽抽屉（>=780px）支持分屏模式
    const canSplit = targetW >= 780;
    if (elTabSplit) elTabSplit.hidden = !canSplit;
    if (!canSplit && state.activeTab === "split") {
      state.activeTab = "log";
    }

    // 预设按钮高亮
    elDrawer.querySelectorAll("[data-ai-preset]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.aiPreset === state.sizePreset);
    });
    const sbToggle = document.getElementById("aiSidebarToggleBtn");
    if (sbToggle) sbToggle.classList.toggle("is-active", state.sidebarOpen);

    applyTabAndSplitLayout();
  }

  function applyTabAndSplitLayout() {
    if (!elStageBody || !elPaneLog || !elPaneResult) return;
    const isSplit = state.activeTab === "split" && elTabSplit && !elTabSplit.hidden;
    elStageBody.classList.toggle("is-split", isSplit);
    elPaneLog.classList.toggle("active", state.activeTab === "log" || isSplit);
    elPaneResult.classList.toggle("active", state.activeTab === "result" || isSplit);
    if (elSplitResize) elSplitResize.hidden = !isSplit;

    if (isSplit) {
      const pct = Math.max(26, Math.min(70, state.splitRatio));
      elPaneLog.style.flex = `0 0 ${pct}%`;
      elPaneResult.style.flex = "1 1 auto";
    } else {
      elPaneLog.style.flex = "";
      elPaneResult.style.flex = "";
    }

    if (elTabLog) elTabLog.classList.toggle("active", state.activeTab === "log");
    if (elTabResult) elTabResult.classList.toggle("active", state.activeTab === "result");
    if (elTabSplit) elTabSplit.classList.toggle("active", isSplit);

    if (elResultTools) {
      elResultTools.hidden = !(state.activeTab === "result" || isSplit);
    }
  }

  function setActiveTab(tab) {
    if (tab === "split" && elTabSplit && elTabSplit.hidden) {
      tab = "result";
    }
    state.activeTab = tab;
    applyTabAndSplitLayout();
    if (tab === "result" || tab === "split") {
      renderResultPage();
    }
  }

  function setSizePreset(preset) {
    state.sizePreset = preset;
    if (preset === "standard") {
      state.drawerWidth = Math.min(680, getMaxDrawerWidth());
      state.drawerHeight = 0;
    } else if (preset === "wide") {
      state.drawerWidth = Math.min(980, getMaxDrawerWidth());
      state.drawerHeight = 0;
    } else if (preset === "max") {
      state.drawerHeight = 0;
    }
    applyDrawerGeometry();
    savePrefs();
  }

  /** 主画面 data-theme 变更时同步刷新结果页 iframe 样式 */
  function syncIframeThemeIfPresent() {
    if (!elResultViewport) return;
    const iframe = elResultViewport.querySelector("iframe.ai-result-iframe");
    if (!iframe) return;
    const task = getSelectedTask();
    if (!task) return;
    const htmlDoc = extractHtmlReport(task.reply);
    if (!htmlDoc) return;
    iframe.srcdoc = injectHostThemeIntoHtml(htmlDoc);
  }

  // ==================== 历史筛选与增删 ====================

  function getFilteredTasks() {
    const q = String(state.filterQuery || "").trim().toLowerCase();
    const now = Date.now();
    const todayStart = new Date();
    todayStart.setHours(0, 0, 0, 0);
    const todayMs = todayStart.getTime();

    return state.tasks.filter((t) => {
      if (state.filterStatus !== "all") {
        const st = t.status === "pending_approval" ? "running" : t.status;
        if (st !== state.filterStatus) return false;
      }
      const ts = Number(t.createdAt || 0);
      if (state.filterTime === "today" && ts < todayMs) return false;
      if (state.filterTime === "24h" && now - ts > 86400000) return false;
      if (state.filterTime === "7d" && now - ts > 7 * 86400000) return false;
      if (q) {
        const hay = [
          t.prompt,
          t.reply,
          ...(t.steers || []).map((s) => s.text || s),
        ]
          .join("\n")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function getSelectedTask() {
    if (!state.tasks.length) return null;
    return state.tasks.find((t) => t.id === state.selectedTaskId) || state.tasks[0];
  }

  function selectTask(taskId, openResult = false) {
    if (!taskId) return;
    state.selectedTaskId = taskId;
    renderSidebar();
    renderResultPage();
    if (openResult) {
      if (state.activeTab === "log") {
        setActiveTab(elTabSplit && !elTabSplit.hidden ? "split" : "result");
      }
    }
    // 滚动日志气泡到对应任务卡片
    if (elMsgList) {
      const card = elMsgList.querySelector(`[data-task-id="${CSS.escape(taskId)}"]`);
      if (card) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    // 窄抽屉选中后自动收起浮层侧栏
    if (elDrawer && elDrawer.classList.contains("is-narrow-drawer") && state.sidebarOpen) {
      state.sidebarOpen = false;
      applyDrawerGeometry();
    }
  }

  function openConfirmDialog(title, desc, confirmLabel, onConfirm) {
    if (!elConfirmMask) {
      if (typeof onConfirm === "function") onConfirm();
      return;
    }
    const tEl = document.getElementById("aiConfirmTitle");
    const dEl = document.getElementById("aiConfirmDesc");
    const okBtn = document.getElementById("aiConfirmOkBtn");
    const cancelBtn = document.getElementById("aiConfirmCancelBtn");
    if (tEl) tEl.textContent = title;
    if (dEl) dEl.textContent = desc;
    if (okBtn) okBtn.textContent = confirmLabel || tr("确认删除");
    confirmCallback = onConfirm;
    elConfirmMask.hidden = false;
    elConfirmMask.classList.add("open");
    // 高危操作默认聚焦安全取消项
    if (cancelBtn) setTimeout(() => cancelBtn.focus(), 20);
  }

  function closeConfirmDialog() {
    if (!elConfirmMask) return;
    elConfirmMask.classList.remove("open");
    elConfirmMask.hidden = true;
    confirmCallback = null;
  }

  function requestDeleteTask(taskId) {
    const task = state.tasks.find((t) => t.id === taskId);
    if (!task) return;
    if (task.status === "running") {
      showToast(tr("运行中的任务不可删除，请先中止"), "danger");
      return;
    }
    openConfirmDialog(
      tr("删除历史指令"),
      `${tr("确认永久删除该条历史指令及结果？")}\n「${String(task.prompt || "").slice(0, 48)}」`,
      tr("确认删除"),
      () => {
        state.tasks = state.tasks.filter((t) => t.id !== taskId);
        if (state.selectedTaskId === taskId) {
          state.selectedTaskId = state.tasks[0] ? state.tasks[0].id : "";
        }
        saveHistory();
        recountPendingApprovals();
        renderAll();
        showToast(tr("已删除该条历史指令"), "ok");
      }
    );
  }

  function requestDeleteFilteredTasks() {
    const targets = getFilteredTasks().filter((t) => t.status !== "running");
    if (!targets.length) {
      showToast(tr("当前筛选结果中没有可删除的已完成记录"), "info");
      return;
    }
    openConfirmDialog(
      tr("批量删除筛选历史"),
      `${tr("确认删除当前筛选命中的")} ${targets.length} ${tr("条历史指令？（运行中任务将自动保留）")}`,
      tr("删除筛选记录"),
      () => {
        const dropIds = new Set(targets.map((t) => t.id));
        state.tasks = state.tasks.filter((t) => !dropIds.has(t.id));
        if (!state.tasks.some((t) => t.id === state.selectedTaskId)) {
          state.selectedTaskId = state.tasks[0] ? state.tasks[0].id : "";
        }
        saveHistory();
        recountPendingApprovals();
        renderAll();
        showToast(`${tr("已删除")} ${targets.length} ${tr("条历史记录")}`, "ok");
      }
    );
  }

  function requestClearAllHistory() {
    const removable = state.tasks.filter((t) => t.status !== "running");
    if (!removable.length) {
      showToast(tr("暂无可清空的历史记录"), "info");
      return;
    }
    openConfirmDialog(
      tr("清空全部历史指令"),
      `${tr("确认清空本端全部")} ${removable.length} ${tr("条历史指令与结果？此操作不可撤销。")}`,
      tr("清空全部"),
      () => {
        state.tasks = state.tasks.filter((t) => t.status === "running");
        state.selectedTaskId = state.tasks[0] ? state.tasks[0].id : "";
        saveHistory();
        recountPendingApprovals();
        renderAll();
        showToast(tr("已清空历史记录"), "ok");
      }
    );
  }

  // ==================== 渲染：侧栏、日志、独立结果页、队列 ====================

  function renderSidebar() {
    if (!elSbList) return;
    const filtered = getFilteredTasks();
    if (elSbCount) {
      elSbCount.textContent = filtered.length === state.tasks.length
        ? String(state.tasks.length)
        : `${filtered.length}/${state.tasks.length}`;
    }

    if (!filtered.length) {
      elSbList.innerHTML = `<div class="ai-sb-empty">${escapeHtml(
        state.tasks.length ? tr("无匹配的历史指令") : tr("暂无历史指令")
      )}</div>`;
      return;
    }

    const q = state.filterQuery;
    const parts = filtered.map((t) => {
      const selected = t.id === state.selectedTaskId;
      const isHtml = Boolean(extractHtmlReport(t.reply)) || t.outputFormat === "html";
      const steersHtml = (t.steers || []).length
        ? `<div class="ai-sb-steers">${t.steers
            .map((s) => `<div class="ai-sb-steer"><span class="ai-sb-steer-mark">↳</span>${highlightText(s.text || s, q)}</div>`)
            .join("")}</div>`
        : "";
      const summary = t.error
        ? `${tr("失败")}: ${t.error}`
        : t.status === "running"
        ? tr("Harness 正在分析执行...")
        : stripMarkdownSummary(t.reply) || "—";
      const delBtn =
        t.status === "running"
          ? ""
          : `<button type="button" class="ai-sb-del" data-sb-del="${escapeHtml(t.id)}" title="${escapeHtml(tr("删除"))}">×</button>`;
      const fmtTag = isHtml ? `<span class="ai-sb-badge is-html">HTML</span>` : "";

      return `
        <div class="ai-sb-item${selected ? " is-selected" : ""}" data-sb-id="${escapeHtml(t.id)}" tabindex="0">
          <div class="ai-sb-item-top">
            <div class="ai-sb-item-q">${highlightText(t.prompt, q)}</div>
            ${delBtn}
          </div>
          ${steersHtml}
          <div class="ai-sb-item-ans">${highlightText(summary, q)}</div>
          <div class="ai-sb-item-meta">
            <span>${escapeHtml(fmtTimeShort(t.createdAt))}</span>
            <span class="ai-sb-badges">${fmtTag}${statusBadgeHtml(t.status)}</span>
          </div>
        </div>
      `;
    });
    elSbList.innerHTML = parts.join("");
  }

  function renderStepCard(task) {
    const traces = Array.isArray(task.trace) ? task.trace : [];
    const steers = Array.isArray(task.steers) ? task.steers : [];
    const isRunning = task.status === "running";
    const isErr = task.status === "error";
    const isCancelled = task.status === "cancelled";

    const rows = [];
    if (isRunning) {
      rows.push(`
        <div class="ai-step-row active">
          <span class="ai-step-left">
            <span class="ai-step-ico active"><span class="ai-step-dots"><i></i><i></i><i></i><i></i></span></span>
            <span class="ai-step-label">${escapeHtml(tr("正在执行 DeepSeek + Harness 调度分析..."))}</span>
          </span>
          <span class="ai-step-time">${escapeHtml(tr("运行中"))}</span>
        </div>
      `);
    } else if (traces.length) {
      traces.forEach((trItem) => {
        const ok = trItem.status === "ok" || trItem.status === "approved_ok";
        const err = trItem.status === "error" || trItem.status === "rejected";
        const cls = err ? "err" : ok ? "done" : "pending";
        const ico = err ? "✕" : ok ? "✓" : "•";
        rows.push(`
          <div class="ai-step-row ${cls}">
            <span class="ai-step-left">
              <span class="ai-step-ico ${cls}">${ico}</span>
              <span class="ai-step-label">${escapeHtml(trItem.title || trItem.tool)} ${riskBadgeHtml(trItem.risk_level)}</span>
            </span>
            <span class="ai-step-time">${escapeHtml(String(trItem.elapsed_ms ?? 0))}ms</span>
          </div>
        `);
      });
    } else if (isErr || isCancelled) {
      rows.push(`
        <div class="ai-step-row err">
          <span class="ai-step-left">
            <span class="ai-step-ico err">✕</span>
            <span class="ai-step-label">${escapeHtml(isCancelled ? tr("任务已由操作员中止") : task.error || tr("执行失败"))}</span>
          </span>
        </div>
      `);
    }

    const steerHtml = steers.length
      ? `<div class="ai-step-sub-group">
          <div class="ai-step-sub-head">${escapeHtml(tr("附带补充/修正"))} (${steers.length})</div>
          ${steers
            .map(
              (s) =>
                `<div class="ai-step-sub-row"><span>↳ ${escapeHtml(s.text || s)}</span><span class="ai-step-time">${escapeHtml(
                  s.applied === false ? tr("已送达") : tr("已吸收")
                )}</span></div>`
            )
            .join("")}
        </div>`
      : "";

    if (!rows.length && !steerHtml) return "";

    const pct = isRunning ? 62 : 100;
    const summaryText = isRunning
      ? tr("执行进行中")
      : traces.length
      ? `${tr("Harness 执行步骤")} (${traces.length})`
      : isCancelled
      ? tr("已中止")
      : tr("执行状态");

    return `
      <details class="ai-step-card"${isRunning || steers.length ? " open" : ""}>
        <summary class="ai-step-head">
          <span>${escapeHtml(summaryText)}</span>
          <span class="ai-ack-pill ${isRunning ? "sending" : isErr || isCancelled ? "failed" : "acked"}">${escapeHtml(
            isRunning ? tr("执行中") : isCancelled ? tr("已中止") : isErr ? tr("异常") : `${task.elapsedMs ? `${(task.elapsedMs / 1000).toFixed(1)}s` : tr("完成")}`
          )}</span>
        </summary>
        <div class="ai-progress-track"><div class="ai-progress-fill${isRunning ? " is-anim" : ""}" style="width:${pct}%"></div></div>
        <div class="ai-step-list">${rows.join("")}${steerHtml}</div>
      </details>
    `;
  }

  function renderMessages() {
    if (!elMsgList) return;
    if (!state.tasks.length) {
      const roleHint =
        state.role === "trainee"
          ? tr("可直接查询联调状态、新能源策略与演练得分，或在审批后执行控机优化。")
          : tr("可直接巡检模型快照、越限告警、注入气象/故障（经审批），并生成独立 HTML/Markdown 诊断报告。");
      elMsgList.innerHTML = `<div class="ai-empty-hint"><div class="ai-empty-title">${escapeHtml(
        tr("Polar Microgrid AI 工作台")
      )}</div><div class="ai-empty-sub">${escapeHtml(roleHint)}</div></div>`;
      return;
    }

    // 日志按时间正序展示（旧在上、新在下）
    const ordered = [...state.tasks].reverse();
    const htmlParts = ordered.map((task) => {
      const isSelected = task.id === state.selectedTaskId;
      const isHtmlReport = Boolean(extractHtmlReport(task.reply));
      const fmtBadge = task.outputFormat === "html" || isHtmlReport ? `<span class="ai-fmt-tag">HTML</span>` : "";

      const reasoningHtml = task.reasoning
        ? `<details class="ai-trace-box is-reasoning"><summary>${escapeHtml(tr("思考过程"))}</summary><pre class="ai-reasoning-pre">${escapeHtml(task.reasoning)}</pre></details>`
        : "";

      const approvalsHtml =
        Array.isArray(task.pending_approvals) && task.pending_approvals.length
          ? `<div class="ai-approvals-wrap">${task.pending_approvals
              .map((ap) => {
                const resolved = ap._resolved;
                const argsPretty = escapeHtml(JSON.stringify(ap.arguments || {}, null, 2));
                const actions = resolved
                  ? `<div class="ai-approval-done ${resolved === "approved" ? "is-ok" : "is-rej"}">${escapeHtml(
                      resolved === "approved" ? tr("已批准执行") : tr("已拒绝执行")
                    )}</div>`
                  : `<div class="ai-approval-actions">
                       <button type="button" class="ai-btn-danger" data-ai-approve="${escapeHtml(ap.approval_id)}">${escapeHtml(tr("确认执行"))}</button>
                       <button type="button" class="ai-btn-ghost" data-ai-reject="${escapeHtml(ap.approval_id)}">${escapeHtml(tr("拒绝"))}</button>
                     </div>`;
                return `
                  <div class="ai-approval-card">
                    <div class="ai-approval-head">${riskBadgeHtml(ap.risk_level)}<strong>${escapeHtml(ap.title || ap.tool_name)}</strong></div>
                    <div class="ai-approval-desc">${escapeHtml(ap.description || "")}</div>
                    <pre class="ai-approval-args">${argsPretty}</pre>
                    ${actions}
                  </div>
                `;
              })
              .join("")}</div>`
          : "";

      const pagesHtml =
        Array.isArray(task.suggested_pages) && task.suggested_pages.length
          ? `<div class="ai-nav-chips">${task.suggested_pages
              .map(
                (p) =>
                  `<button type="button" class="ai-nav-chip" data-ai-nav="${escapeHtml(p)}">↗ ${escapeHtml(
                    tr(PAGE_LABELS[p] || p)
                  )}</button>`
              )
              .join("")}</div>`
          : "";

      const bodyHtml = task.error
        ? `<div class="ai-msg-err">${escapeHtml(task.error)}</div>`
        : task.status === "running" && !task.reply
        ? `<div class="ai-md-body"><p class="ai-md-p ai-muted-txt">${escapeHtml(tr("已受理指令，正在采集实时运行数据并推理..."))}</p></div>`
        : `<div class="ai-md-body">${renderMarkdownSafe(task.reply || "", { stripHtmlFence: isHtmlReport })}</div>`;

      const reportCardHtml = isHtmlReport
        ? `<div class="ai-file-card">
             <div class="ai-file-left">
               <span class="ai-file-badge">HTML</span>
               <div class="ai-file-info">
                 <div class="ai-file-name">${escapeHtml(String(task.prompt || "").slice(0, 34))}</div>
                 <div class="ai-file-meta">${escapeHtml(tr("交互式主题同步报告 · 点击在独立结果页浏览"))}</div>
               </div>
             </div>
             <button type="button" class="ai-btn-primary ai-btn-xs" data-open-result="${escapeHtml(task.id)}">${escapeHtml(tr("查看结果"))}</button>
           </div>`
        : "";

      const actBtns = `
        <div class="ai-msg-actions">
          <button type="button" class="ai-msg-act" data-open-result="${escapeHtml(task.id)}">${escapeHtml(tr("在结果页打开"))}</button>
          <button type="button" class="ai-msg-act" data-copy-task="${escapeHtml(task.id)}">${escapeHtml(tr("复制"))}</button>
          ${task.status !== "running" ? `<button type="button" class="ai-msg-act" data-retry-task="${escapeHtml(task.id)}">${escapeHtml(tr("重发"))}</button>` : ""}
        </div>
      `;

      return `
        <div class="ai-turn-group${isSelected ? " is-selected" : ""}" data-task-id="${escapeHtml(task.id)}">
          <div class="ai-msg-row is-user">
            <div class="ai-msg-bubble is-user">
              <div class="ai-msg-meta">${fmtBadge}<span>${escapeHtml(fmtTimeShort(task.createdAt))}</span></div>
              <div class="ai-user-text">${escapeHtml(task.prompt)}</div>
            </div>
          </div>
          <div class="ai-msg-row is-assistant">
            <div class="ai-msg-bubble is-assistant">
              ${renderStepCard(task)}
              ${reasoningHtml}
              ${bodyHtml}
              ${reportCardHtml}
              ${approvalsHtml}
              ${pagesHtml}
              ${actBtns}
            </div>
          </div>
        </div>
      `;
    });

    elMsgList.innerHTML = htmlParts.join("");
    elMsgList.scrollTop = elMsgList.scrollHeight;
    updateScrollBottomVisibility();
  }

  function renderResultPage() {
    if (!elResultViewport) return;
    const task = getSelectedTask();
    const hasResult = Boolean(task && (task.reply || task.error));

    if (elResultBadge) {
      const doneCount = state.tasks.filter((t) => t.status === "completed").length;
      elResultBadge.hidden = doneCount <= 0;
      elResultBadge.textContent = String(doneCount);
    }

    if (!task) {
      if (elResultTitle) elResultTitle.textContent = "—";
      elResultViewport.innerHTML = `<div class="ai-result-empty">${escapeHtml(tr("暂无可预览的结果，请先发送指令或在左侧历史中选择一条记录"))}</div>`;
      updateResultNavButtons();
      return;
    }

    if (elResultTitle) {
      elResultTitle.textContent = String(task.prompt || "—");
      elResultTitle.title = String(task.prompt || "");
    }

    const htmlDoc = extractHtmlReport(task.reply);
    const modeBtn = document.getElementById("aiResToggleModeBtn");
    if (modeBtn) {
      modeBtn.hidden = !htmlDoc;
      modeBtn.textContent = state.resultViewMode === "source" ? tr("网页视图") : tr("原文");
    }

    if (task.status === "running" && !task.reply) {
      elResultViewport.innerHTML = `<div class="ai-result-empty">${escapeHtml(tr("任务正在执行，完成后将自动呈现结果..."))}</div>`;
      updateResultNavButtons();
      return;
    }

    if (htmlDoc && state.resultViewMode !== "source") {
      const iframe = document.createElement("iframe");
      iframe.className = "ai-result-iframe";
      iframe.setAttribute("sandbox", "allow-same-origin allow-scripts allow-popups allow-modals");
      iframe.srcdoc = injectHostThemeIntoHtml(htmlDoc);
      elResultViewport.innerHTML = "";
      elResultViewport.appendChild(iframe);
    } else {
      const steersBlock = (task.steers || []).length
        ? `<div class="ai-res-steers">${task.steers
            .map((s) => `<span class="ai-res-steer-chip">↳ ${escapeHtml(s.text || s)}</span>`)
            .join("")}</div>`
        : "";
      const pagesHtml = (task.suggested_pages || []).length
        ? `<div class="ai-nav-chips">${task.suggested_pages
            .map(
              (p) =>
                `<button type="button" class="ai-nav-chip" data-ai-nav="${escapeHtml(p)}">↗ ${escapeHtml(
                  tr(PAGE_LABELS[p] || p)
                )}</button>`
            )
            .join("")}</div>`
        : "";
      const contentHtml = task.error
        ? `<div class="ai-msg-err">${escapeHtml(task.error)}</div>`
        : `<div class="ai-md-body">${renderMarkdownSafe(task.reply || "")}</div>`;

      elResultViewport.innerHTML = `
        <div class="ai-result-doc-view">
          <div class="ai-result-doc-head">
            <div class="ai-result-doc-q">${escapeHtml(task.prompt)}</div>
            <div class="ai-result-doc-meta">
              <span>${escapeHtml(fmtTimeShort(task.createdAt))}</span>
              ${statusBadgeHtml(task.status)}
              ${task.model ? `<span class="ai-sb-badge">${escapeHtml(task.model)}</span>` : ""}
              ${task.elapsedMs ? `<span class="ai-sb-badge">${(task.elapsedMs / 1000).toFixed(1)}s</span>` : ""}
            </div>
            ${steersBlock}
          </div>
          <div class="ai-result-text-card">
            ${contentHtml}
            ${pagesHtml}
          </div>
        </div>
      `;
    }
    updateResultNavButtons();
  }

  function updateResultNavButtons() {
    const prevBtn = document.getElementById("aiResPrevBtn");
    const nextBtn = document.getElementById("aiResNextBtn");
    const idx = state.tasks.findIndex((t) => t.id === state.selectedTaskId);
    // tasks[0] 是最新，prev 切较早一份 (idx+1)，next 切较新一份 (idx-1)
    if (prevBtn) prevBtn.disabled = idx < 0 || idx >= state.tasks.length - 1;
    if (nextBtn) nextBtn.disabled = idx <= 0;
  }

  function renderQueue() {
    if (!elQueuePanel || !elQueueList || !elQueueCount) return;
    elQueueCount.textContent = String(state.queue.length);
    elQueuePanel.classList.toggle("show", state.queue.length > 0);
    elQueuePanel.classList.toggle("collapsed", state.queueCollapsed);
    syncTriggerBadge();

    if (!state.queue.length) {
      elQueueList.innerHTML = "";
      return;
    }

    elQueueList.innerHTML = state.queue
      .map((item, idx) => {
        const fmt = item.outputFormat === "html" ? `<span class="ai-fmt-tag">HTML</span>` : "";
        return `
          <div class="ai-queue-item" draggable="true" data-q-idx="${idx}">
            <div class="ai-queue-main">
              <span class="ai-queue-idx">${idx + 1}.</span>
              ${fmt}
              <span class="ai-queue-text" title="${escapeHtml(item.text)}">${escapeHtml(item.text)}</span>
            </div>
            <div class="ai-queue-actions">
              <button type="button" class="ai-q-btn inject" data-q-act="steer" data-q-idx="${idx}" title="${escapeHtml(
                state.busy ? tr("直接插入当前运行任务") : tr("立即发送")
              )}">↳ ${escapeHtml(state.busy ? tr("插入当前") : tr("立即执行"))}</button>
              <button type="button" class="ai-q-btn" data-q-act="up" data-q-idx="${idx}" ${idx === 0 ? "disabled" : ""} title="${escapeHtml(tr("上移"))}">↑</button>
              <button type="button" class="ai-q-btn" data-q-act="down" data-q-idx="${idx}" ${idx === state.queue.length - 1 ? "disabled" : ""} title="${escapeHtml(tr("下移"))}">↓</button>
              <button type="button" class="ai-q-btn" data-q-act="edit" data-q-idx="${idx}" title="${escapeHtml(tr("撤回编辑"))}">✎</button>
              <button type="button" class="ai-q-btn del" data-q-act="del" data-q-idx="${idx}" title="${escapeHtml(tr("删除"))}">×</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderQuickActions() {
    if (!elQuickBar) return;
    const actions = (state.config && Array.isArray(state.config.quick_actions) && state.config.quick_actions) || [];
    elQuickBar.innerHTML = actions
      .map(
        (act) =>
          `<button type="button" class="ai-quick-chip" data-ai-prompt="${escapeHtml(act.prompt)}" title="${escapeHtml(
            act.prompt
          )}">${escapeHtml(tr(act.label))}</button>`
      )
      .join("");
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
      keyInput.placeholder = cfg.configured ? `${tr("已配置")} (${cfg.api_key_masked})` : "sk-...";
    }
    if (urlInput && cfg.base_url) urlInput.value = cfg.base_url;
    if (apprSel && cfg.approval_mode) apprSel.value = cfg.approval_mode;
    if (clearBtn) clearBtn.hidden = !cfg.configured || cfg.api_key_source !== "saved";

    renderQuickActions();
  }

  function renderAll() {
    renderSidebar();
    renderMessages();
    renderResultPage();
    renderQueue();
    syncHeaderContext();
    updateComposerButtons();
  }

  function updateComposerButtons() {
    if (elSendBtn) {
      elSendBtn.textContent = state.busy ? tr("加入队列") : tr("发送");
    }
    if (elCancelBtn) {
      elCancelBtn.hidden = !state.busy;
      elCancelBtn.textContent = tr("中止");
    }
  }

  function updateScrollBottomVisibility() {
    if (!elMsgList || !elScrollBottomBtn) return;
    const dist = elMsgList.scrollHeight - elMsgList.scrollTop - elMsgList.clientHeight;
    elScrollBottomBtn.classList.toggle("show", dist > 90);
  }

  // ==================== 核心业务动作：发送、排队、插队(Steer)、中止、审批 ====================

  function enqueueOrSend(rawText, customFormat) {
    const text = String(rawText != null ? rawText : elInput ? elInput.value : "").trim();
    if (!text) return;
    const fmt = customFormat || state.outputFormat || "markdown";
    if (elInput && rawText == null) {
      elInput.value = "";
      autoResizeInput();
    }
    state.inputHistIdx = -1;
    state.inputDraft = "";

    if (state.busy) {
      state.queue.push({ id: genId("q"), text, outputFormat: fmt, addedAt: Date.now() });
      renderQueue();
      showToast(`${tr("已加入等候队列")} (#${state.queue.length})`, "ok");
      return;
    }
    runTask(text, fmt);
  }

  async function runTask(text, outputFormat) {
    const reqId = genId("req");
    const taskId = genId("task");
    const task = {
      id: taskId,
      reqId,
      prompt: text,
      reply: "",
      reasoning: "",
      error: "",
      status: "running",
      outputFormat: outputFormat || "markdown",
      mode: "",
      model: "",
      createdAt: Date.now(),
      elapsedMs: 0,
      steers: [],
      trace: [],
      pending_approvals: [],
      suggested_pages: [],
    };

    state.tasks.unshift(task);
    if (state.tasks.length > MAX_HISTORY_ITEMS) state.tasks.length = MAX_HISTORY_ITEMS;
    state.selectedTaskId = taskId;
    state.busy = true;
    state.activeReqId = reqId;
    state.activeTaskId = taskId;
    const ac = new AbortController();
    state.activeAbort = ac;

    renderAll();

    const t0 = performance.now();
    try {
      const res = await apiJson("/api/ai/chat", {
        method: "POST",
        signal: ac.signal,
        body: JSON.stringify({
          message: text,
          session_id: state.sessionId || undefined,
          client_id: state.clientId,
          req_id: reqId,
          output_format: outputFormat || "markdown",
          context: detectRuntimeContext(),
        }),
      });
      if (res.session_id) {
        state.sessionId = res.session_id;
        try { sessionStorage.setItem(SESSION_KEY_PREFIX + state.role, res.session_id); } catch (_e) {}
      }
      task.elapsedMs = Math.round(performance.now() - t0);
      task.reply = res.reply || "";
      task.reasoning = res.reasoning || "";
      task.trace = Array.isArray(res.trace) ? res.trace : [];
      task.pending_approvals = Array.isArray(res.pending_approvals) ? res.pending_approvals : [];
      task.suggested_pages = Array.isArray(res.suggested_pages) ? res.suggested_pages : [];
      task.mode = res.mode || "";
      task.model = res.model || "";
      if (Array.isArray(res.applied_steers) && res.applied_steers.length) {
        const existing = new Set(task.steers.map((s) => s.text || s));
        res.applied_steers.forEach((txt) => {
          if (!existing.has(txt)) task.steers.push({ text: txt, applied: true });
        });
      }
      task.status = res.cancelled
        ? "cancelled"
        : task.pending_approvals.length
        ? "pending_approval"
        : "completed";

      if (res.refresh_ui) triggerUiRefresh();

      // 若输出 HTML 报告且当前选中该任务，提示/自动切换至结果视角
      if (extractHtmlReport(task.reply) && state.selectedTaskId === task.id) {
        state.resultViewMode = "rendered";
        if (state.activeTab === "log") {
          setActiveTab(elTabSplit && !elTabSplit.hidden ? "split" : "result");
        }
      }
    } catch (err) {
      task.elapsedMs = Math.round(performance.now() - t0);
      if (ac.signal.aborted || err.name === "AbortError") {
        task.status = "cancelled";
        task.reply = task.reply || tr("任务已由操作员中止。");
      } else {
        task.status = "error";
        task.error = String(err.message || err);
      }
    } finally {
      state.busy = false;
      state.activeReqId = "";
      state.activeTaskId = "";
      state.activeAbort = null;
      saveHistory();
      recountPendingApprovals();
      renderAll();
      // 自动顺延执行队列下一条（若当前没有阻塞中的高危审批）
      if (!state.pendingCount && state.queue.length > 0) {
        const nextItem = state.queue.shift();
        renderQueue();
        if (nextItem && nextItem.text) {
          setTimeout(() => runTask(nextItem.text, nextItem.outputFormat), 80);
        }
      }
    }
  }

  async function steerFromQueue(idx) {
    const item = state.queue[idx];
    if (!item) return;
    state.queue.splice(idx, 1);
    renderQueue();

    if (!state.busy || !state.activeReqId) {
      runTask(item.text, item.outputFormat);
      return;
    }

    const activeTask = state.tasks.find((t) => t.id === state.activeTaskId);
    try {
      const res = await apiJson("/api/ai/steer", {
        method: "POST",
        body: JSON.stringify({
          text: item.text,
          req_id: state.activeReqId,
          session_id: state.sessionId || undefined,
          client_id: state.clientId,
        }),
      });
      if (res.injected) {
        if (activeTask) {
          activeTask.steers.push({ text: item.text, applied: true, at: Date.now() });
          renderSidebar();
          renderMessages();
        }
        showToast(tr("已实时插入当前运行任务"), "ok");
      } else {
        // 原任务刚收尾，自动作为新指令直接发送或排到队首
        if (state.busy) {
          state.queue.unshift(item);
          renderQueue();
        } else {
          runTask(item.text, item.outputFormat);
        }
      }
    } catch (err) {
      state.queue.unshift(item);
      renderQueue();
      showToast(`${tr("插入失败")}: ${err.message || err}`, "danger");
    }
  }

  async function cancelActiveRun() {
    if (!state.busy) return;
    const reqId = state.activeReqId;
    try {
      await apiJson("/api/ai/cancel", {
        method: "POST",
        body: JSON.stringify({
          req_id: reqId || undefined,
          session_id: state.sessionId || undefined,
          client_id: state.clientId,
        }),
      });
    } catch (_e) {}
    if (state.activeAbort) {
      try { state.activeAbort.abort(); } catch (_e) {}
    }
    showToast(tr("已发送中止信号"), "danger");
  }

  async function handleApproval(approvalId, decision) {
    if (state.busy) {
      showToast(tr("当前有任务执行中，请稍候"), "info");
      return;
    }
    let ownerTask = null;
    state.tasks.forEach((t) => {
      if (Array.isArray(t.pending_approvals)) {
        t.pending_approvals.forEach((ap) => {
          if (ap.approval_id === approvalId) {
            ap._resolved = decision === "approve" ? "approved" : "rejected";
            ownerTask = t;
          }
        });
      }
    });
    recountPendingApprovals();

    const followId = genId("task");
    const reqId = genId("appr");
    const followTask = {
      id: followId,
      reqId,
      prompt: `${decision === "approve" ? tr("批准执行") : tr("拒绝执行")} · ${approvalId}`,
      reply: "",
      reasoning: "",
      error: "",
      status: "running",
      outputFormat: ownerTask ? ownerTask.outputFormat : state.outputFormat,
      createdAt: Date.now(),
      elapsedMs: 0,
      steers: [],
      trace: [],
      pending_approvals: [],
      suggested_pages: [],
    };
    state.tasks.unshift(followTask);
    state.selectedTaskId = followId;
    state.busy = true;
    state.activeReqId = reqId;
    state.activeTaskId = followId;
    const ac = new AbortController();
    state.activeAbort = ac;
    renderAll();

    const t0 = performance.now();
    try {
      const res = await apiJson("/api/ai/approve", {
        method: "POST",
        signal: ac.signal,
        body: JSON.stringify({
          approval_id: approvalId,
          decision,
          client_id: state.clientId,
          req_id: reqId,
        }),
      });
      followTask.elapsedMs = Math.round(performance.now() - t0);
      followTask.reply = res.reply || "";
      followTask.reasoning = res.reasoning || "";
      followTask.trace = Array.isArray(res.trace) ? res.trace : [];
      followTask.pending_approvals = Array.isArray(res.pending_approvals) ? res.pending_approvals : [];
      followTask.suggested_pages = Array.isArray(res.suggested_pages) ? res.suggested_pages : [];
      followTask.mode = res.mode || "";
      followTask.model = res.model || "";
      followTask.status = followTask.pending_approvals.length ? "pending_approval" : "completed";
      if (res.refresh_ui) triggerUiRefresh();
    } catch (err) {
      followTask.elapsedMs = Math.round(performance.now() - t0);
      followTask.status = "error";
      followTask.error = String(err.message || err);
    } finally {
      state.busy = false;
      state.activeReqId = "";
      state.activeTaskId = "";
      state.activeAbort = null;
      saveHistory();
      recountPendingApprovals();
      renderAll();
    }
  }

  async function resetSessionOnly() {
    if (state.busy) {
      await cancelActiveRun();
    }
    try {
      await apiJson("/api/ai/sessions/reset", {
        method: "POST",
        body: JSON.stringify({
          session_id: state.sessionId || undefined,
          client_id: state.clientId,
        }),
      });
    } catch (_e) {}
    state.sessionId = "";
    try { sessionStorage.removeItem(SESSION_KEY_PREFIX + state.role); } catch (_e) {}
    showToast(tr("已新建独立后端对话上下文"), "ok");
  }

  async function loadConfig() {
    try {
      state.config = await apiJson("/api/ai/config", { method: "GET" });
      renderConfigStatus();
    } catch (err) {
      if (elStatusPill) {
        elStatusPill.className = "ai-mode-pill is-error";
        elStatusPill.textContent = tr("离线");
        elStatusPill.title = String(err.message || err);
      }
    }
  }

  async function saveConfig(action = "save", clearKey = false) {
    const keyInput = document.getElementById("aiCfgApiKey");
    const urlInput = document.getElementById("aiCfgBaseUrl");
    const apprSel = document.getElementById("aiCfgApprovalMode");
    const payload = {
      action,
      clear_api_key: clearKey,
      base_url: urlInput ? urlInput.value.trim() : "",
      model: elModelSelect ? elModelSelect.value : "deepseek-chat",
      approval_mode: apprSel ? apprSel.value : "high_risk",
    };
    if (!clearKey && keyInput && keyInput.value.trim()) {
      payload.api_key = keyInput.value.trim();
    }
    if (elConfigMsg) {
      elConfigMsg.className = "ai-cfg-msg";
      elConfigMsg.textContent = action === "test" ? tr("正在测试 DeepSeek 连通性...") : tr("正在保存...");
    }
    try {
      const res = await apiJson("/api/ai/config", { method: "POST", body: JSON.stringify(payload) });
      state.config = res;
      renderConfigStatus();
      if (elConfigMsg) {
        elConfigMsg.className = "ai-cfg-msg is-ok";
        if (action === "test" && res.test_result) {
          elConfigMsg.textContent = `${tr("连接成功")} · ${res.test_result.model} (${res.test_result.elapsed_ms} ms)`;
        } else {
          elConfigMsg.textContent = clearKey ? tr("已清除已保存密钥") : tr("配置已保存");
        }
      }
    } catch (err) {
      if (elConfigMsg) {
        elConfigMsg.className = "ai-cfg-msg is-err";
        elConfigMsg.textContent = String(err.message || err);
      }
    }
  }

  // ==================== 结果页操作：打印、下载、新窗口 ====================

  function printSelectedResult() {
    const task = getSelectedTask();
    if (!task) return;
    const iframe = elResultViewport ? elResultViewport.querySelector("iframe.ai-result-iframe") : null;
    if (iframe && iframe.contentWindow) {
      try {
        iframe.contentWindow.focus();
        iframe.contentWindow.print();
        return;
      } catch (_e) {}
    }
    const w = window.open("", "_blank");
    if (!w) return;
    const htmlDoc = extractHtmlReport(task.reply);
    w.document.write(
      htmlDoc
        ? injectHostThemeIntoHtml(htmlDoc)
        : `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(task.prompt)}</title></head><body style="font-family:system-ui,sans-serif;padding:24px;"><h2>${escapeHtml(task.prompt)}</h2>${renderMarkdownSafe(task.reply || task.error || "")}</body></html>`
    );
    w.document.close();
    setTimeout(() => w.print(), 200);
  }

  function downloadSelectedResult() {
    const task = getSelectedTask();
    if (!task) return;
    const htmlDoc = extractHtmlReport(task.reply);
    const isHtml = Boolean(htmlDoc);
    const content = isHtml
      ? injectHostThemeIntoHtml(htmlDoc)
      : `# ${task.prompt}\n\n${task.reply || task.error || ""}\n`;
    const blob = new Blob([content], { type: isHtml ? "text/html;charset=utf-8" : "text/markdown;charset=utf-8" });
    const a = document.createElement("a");
    const stamp = new Date(task.createdAt || Date.now()).toISOString().replace(/[:T]/g, "-").slice(0, 16);
    a.href = URL.createObjectURL(blob);
    a.download = `polar-ai-result-${stamp}.${isHtml ? "html" : "md"}`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      URL.revokeObjectURL(a.href);
      a.remove();
    }, 300);
  }

  function openSelectedResultInWindow() {
    const task = getSelectedTask();
    if (!task) return;
    const htmlDoc = extractHtmlReport(task.reply);
    const content = htmlDoc
      ? injectHostThemeIntoHtml(htmlDoc)
      : `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(task.prompt)}</title></head><body style="font-family:system-ui,sans-serif;max-width:920px;margin:24px auto;padding:0 16px;"><h2>${escapeHtml(task.prompt)}</h2>${renderMarkdownSafe(task.reply || task.error || "")}</body></html>`;
    const blob = new Blob([content], { type: "text/html;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank");
    setTimeout(() => URL.revokeObjectURL(url), 15000);
  }

  async function safeCopyText(rawText) {
    const val = String(rawText ?? "");
    if (!val) return false;
    if (typeof window !== "undefined" && typeof window.__polarSafeCopyText === "function") {
      return Boolean(await window.__polarSafeCopyText(val));
    }
    if (
      typeof navigator !== "undefined"
      && navigator.clipboard
      && typeof navigator.clipboard.writeText === "function"
      && (typeof window === "undefined" || window.isSecureContext !== false)
    ) {
      try {
        await navigator.clipboard.writeText(val);
        return true;
      } catch (_err) {
        // 非安全上下文或权限受限时回退 execCommand
      }
    }
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    // 存在打开的 <dialog open> 时挂载到顶层 dialog 内避免 Top Layer 焦点拦截
    const openDialogs = document.querySelectorAll("dialog[open]");
    const mountHost = openDialogs.length
      ? openDialogs[openDialogs.length - 1]
      : (document.body || document.documentElement);
    const prevActive = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    mountHost.appendChild(ta);
    try {
      ta.focus({ preventScroll: true });
      ta.select();
      ta.setSelectionRange(0, val.length);
      return Boolean(document.execCommand && document.execCommand("copy"));
    } catch (_e) {
      return false;
    } finally {
      ta.remove();
      if (prevActive && prevActive.isConnected) {
        try {
          prevActive.focus({ preventScroll: true });
        } catch (_e) {}
      }
    }
  }

  function copyToClipboard(text, btn) {
    const val = String(text || "");
    if (!val) return;
    const done = () => {
      if (btn) {
        const old = btn.textContent;
        btn.classList.add("copied");
        btn.textContent = tr("已复制");
        setTimeout(() => {
          btn.classList.remove("copied");
          btn.textContent = old;
        }, 1200);
      } else {
        showToast(tr("已复制到剪贴板"), "ok");
      }
    };
    safeCopyText(val).then((ok) => {
      if (ok) done();
    }).catch(() => {});
  }

  // ==================== DOM 装配：顶栏按钮 + 可缩放工作台抽屉 ====================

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

    // 优先挂入 UX 增强后的可见顶栏枢纽组（#uxManualHub 正左侧）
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

  function autoResizeInput() {
    if (!elInput) return;
    elInput.style.height = "auto";
    elInput.style.height = `${Math.min(108, Math.max(34, elInput.scrollHeight))}px`;
  }

  function mountDrawer() {
    if (document.getElementById("polarAiDrawer")) return;

    const drawer = document.createElement("aside");
    drawer.id = "polarAiDrawer";
    drawer.className = "ai-assistant-drawer";
    drawer.setAttribute("role", "dialog");
    drawer.setAttribute("aria-label", tr("AI 助手"));
    drawer.hidden = true;

    drawer.innerHTML = `
      <div id="aiDrawerResizeLeft" class="ai-resize-left" title="${escapeHtml(tr("拖拽调节宽度，双击复位"))}"></div>
      <div id="aiDrawerResizeBottom" class="ai-resize-bottom" title="${escapeHtml(tr("拖拽调节高度，双击复位"))}"></div>
      <div id="aiDrawerResizeCorner" class="ai-resize-corner" title="${escapeHtml(tr("拖拽自由缩放窗口"))}"></div>

      <header class="ai-drawer-head">
        <div class="ai-drawer-title-row">
          <button type="button" id="aiSidebarToggleBtn" class="ai-icon-btn" title="${escapeHtml(tr("显隐历史指令栏"))}">☰</button>
          <span class="ai-drawer-title" id="aiDrawerTitleText">${escapeHtml(tr("AI 助手"))}</span>
          <span id="aiModePill" class="ai-mode-pill is-local">${escapeHtml(tr("本地诊断"))}</span>
          <span id="aiCtxTag" class="ai-ctx-tag">—</span>
        </div>
        <div class="ai-drawer-tools">
          <select id="aiModelQuickSelect" class="ai-model-select" aria-label="DeepSeek Model">
            <option value="deepseek-chat">deepseek-chat</option>
            <option value="deepseek-reasoner">deepseek-reasoner</option>
          </select>
          <div class="ai-preset-group" role="group" aria-label="${escapeHtml(tr("窗口尺寸"))}">
            <button type="button" class="ai-icon-btn" data-ai-preset="standard" id="aiPresetStdBtn" title="${escapeHtml(tr("标准窗口"))}">${escapeHtml(tr("标准"))}</button>
            <button type="button" class="ai-icon-btn" data-ai-preset="wide" id="aiPresetWideBtn" title="${escapeHtml(tr("宽屏分栏"))}">${escapeHtml(tr("宽屏"))}</button>
            <button type="button" class="ai-icon-btn" data-ai-preset="max" id="aiPresetMaxBtn" title="${escapeHtml(tr("最大化"))}">${escapeHtml(tr("全屏"))}</button>
          </div>
          <button type="button" id="aiConfigToggleBtn" class="ai-icon-btn">${escapeHtml(tr("配置"))}</button>
          <button type="button" id="aiResetBtn" class="ai-icon-btn" title="${escapeHtml(tr("新建独立后端上下文"))}">${escapeHtml(tr("新会话"))}</button>
          <button type="button" id="aiCloseBtn" class="ai-icon-btn is-close" title="Esc">×</button>
        </div>
      </header>

      <section id="aiConfigPanel" class="ai-config-panel" hidden>
        <div class="ai-cfg-grid">
          <label class="ai-cfg-field">
            <span id="aiCfgKeyLabel">DeepSeek API Key</span>
            <input id="aiCfgApiKey" type="password" autocomplete="off" placeholder="sk-..." />
          </label>
          <label class="ai-cfg-field">
            <span id="aiCfgUrlLabel">Base URL</span>
            <input id="aiCfgBaseUrl" type="url" value="https://api.deepseek.com" />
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
          <span id="aiConfigMsg" class="ai-cfg-msg"></span>
          <div class="ai-cfg-btns">
            <button type="button" id="aiCfgClearKeyBtn" class="ai-btn-ghost" hidden>${escapeHtml(tr("清除密钥"))}</button>
            <button type="button" id="aiCfgTestBtn" class="ai-btn-ghost">${escapeHtml(tr("测试连接"))}</button>
            <button type="button" id="aiCfgSaveBtn" class="ai-btn-primary">${escapeHtml(tr("保存配置"))}</button>
          </div>
        </div>
      </section>

      <div class="ai-workbench-body">
        <aside id="aiHistorySidebar" class="ai-sidebar is-open">
          <div class="ai-sb-head">
            <div class="ai-sb-head-left">
              <span id="aiSbTitleText" class="ai-sb-title">${escapeHtml(tr("历史指令"))}</span>
              <span id="aiSbCount" class="ai-sb-count">0</span>
            </div>
            <button type="button" id="aiSbClearBtn" class="ai-sb-head-btn" title="${escapeHtml(tr("清空全部历史"))}">${escapeHtml(tr("清空"))}</button>
          </div>
          <div class="ai-sb-filters">
            <div class="ai-sb-search-wrap">
              <input id="aiSbSearch" type="search" class="ai-sb-search" placeholder="${escapeHtml(tr("检索历史指令或结果..."))}" />
            </div>
            <div class="ai-sb-filter-row">
              <select id="aiSbTime" class="ai-sb-select" aria-label="${escapeHtml(tr("时间筛选"))}">
                <option value="all">${escapeHtml(tr("全部时间"))}</option>
                <option value="today">${escapeHtml(tr("今天"))}</option>
                <option value="24h">${escapeHtml(tr("近 24 小时"))}</option>
                <option value="7d">${escapeHtml(tr("近 7 天"))}</option>
              </select>
              <select id="aiSbStatus" class="ai-sb-select" aria-label="${escapeHtml(tr("状态筛选"))}">
                <option value="all">${escapeHtml(tr("全部状态"))}</option>
                <option value="completed">${escapeHtml(tr("已完成"))}</option>
                <option value="running">${escapeHtml(tr("执行中"))}</option>
                <option value="error">${escapeHtml(tr("失败"))}</option>
                <option value="cancelled">${escapeHtml(tr("已中止"))}</option>
              </select>
            </div>
          </div>
          <div id="aiSbList" class="ai-sb-list"></div>
          <div id="aiSidebarResize" class="ai-sb-resize" title="${escapeHtml(tr("拖拽调节侧栏宽度，双击复位"))}"></div>
        </aside>

        <main class="ai-workspace">
          <div class="ai-stage-tabbar">
            <div class="ai-tab-group" role="tablist">
              <button type="button" id="aiTabLog" class="ai-tab-btn active" role="tab">${escapeHtml(tr("日志"))}</button>
              <button type="button" id="aiTabResult" class="ai-tab-btn" role="tab">
                <span id="aiTabResultText">${escapeHtml(tr("结果"))}</span>
                <span id="aiResultBadge" class="ai-tab-pill" hidden>0</span>
              </button>
              <button type="button" id="aiTabSplit" class="ai-tab-btn" role="tab" hidden>${escapeHtml(tr("分屏"))}</button>
            </div>
            <div id="aiResultTools" class="ai-result-tools" hidden>
              <span id="aiResultTitle" class="ai-result-title">—</span>
              <button type="button" id="aiResPrevBtn" class="ai-icon-btn" title="${escapeHtml(tr("上一份"))}">◀</button>
              <button type="button" id="aiResNextBtn" class="ai-icon-btn" title="${escapeHtml(tr("下一份"))}">▶</button>
              <button type="button" id="aiResToggleModeBtn" class="ai-icon-btn" hidden>${escapeHtml(tr("原文"))}</button>
              <button type="button" id="aiResPrintBtn" class="ai-icon-btn" title="${escapeHtml(tr("打印"))}">${escapeHtml(tr("打印"))}</button>
              <button type="button" id="aiResDownloadBtn" class="ai-icon-btn" title="${escapeHtml(tr("下载"))}">${escapeHtml(tr("下载"))}</button>
              <button type="button" id="aiResWinBtn" class="ai-icon-btn" title="${escapeHtml(tr("新窗口打开"))}">↗</button>
            </div>
          </div>

          <div id="aiStageBody" class="ai-stage-body">
            <section id="aiPaneLog" class="ai-tab-pane active">
              <div id="aiMessageList" class="ai-messages" role="log" aria-live="polite"></div>
              <button type="button" id="aiScrollBottomBtn" class="ai-scroll-bottom-btn" title="${escapeHtml(tr("回到底部"))}">↓</button>
            </section>
            <div id="aiSplitResize" class="ai-split-resize" hidden title="${escapeHtml(tr("拖拽调节分屏比例，双击复位"))}"></div>
            <section id="aiPaneResult" class="ai-tab-pane">
              <div id="aiResultViewport" class="ai-result-viewport"></div>
            </section>
          </div>

          <footer class="ai-composer">
            <div id="aiQueuePanel" class="ai-queue-panel">
              <div id="aiQueueHead" class="ai-queue-head">
                <div class="ai-queue-head-left">
                  <span class="ai-queue-arrow">▾</span>
                  <span id="aiQueueTitleText" class="ai-queue-title">${escapeHtml(tr("等候执行队列"))}</span>
                  <span id="aiQueueCount" class="ai-queue-count">0</span>
                </div>
                <button type="button" id="aiQueueClearBtn" class="ai-sb-head-btn">${escapeHtml(tr("清空队列"))}</button>
              </div>
              <div id="aiQueueList" class="ai-queue-list"></div>
            </div>

            <div class="ai-quick-row">
              <div id="aiQuickBar" class="ai-quick-bar"></div>
              <select id="aiOutputFormat" class="ai-fmt-select" aria-label="${escapeHtml(tr("输出格式"))}">
                <option value="markdown">${escapeHtml(tr("文字"))}</option>
                <option value="html">${escapeHtml(tr("HTML 报告"))}</option>
              </select>
            </div>

            <div class="ai-input-row">
              <textarea id="aiInputBox" class="ai-input" rows="1" placeholder="${escapeHtml(
                tr("输入问题或调度指令（Enter 发送/排队，Shift+Enter 换行，↑/↓ 翻历史）...")
              )}"></textarea>
              <button type="button" id="aiCancelBtn" class="ai-btn-danger ai-input-btn" hidden>${escapeHtml(tr("中止"))}</button>
              <button type="button" id="aiSendBtn" class="ai-btn-primary ai-input-btn">${escapeHtml(tr("发送"))}</button>
            </div>
          </footer>
        </main>
      </div>

      <div id="aiSbCtxMenu" class="ai-ctx-menu" hidden>
        <button type="button" class="ai-ctx-item" data-ctx-act="open">${escapeHtml(tr("在结果页查看"))}</button>
        <button type="button" class="ai-ctx-item" data-ctx-act="refill">${escapeHtml(tr("填入输入框重发"))}</button>
        <button type="button" class="ai-ctx-item" data-ctx-act="enqueue">${escapeHtml(tr("加入执行队列"))}</button>
        <div class="ai-ctx-sep"></div>
        <button type="button" class="ai-ctx-item danger" data-ctx-act="del_one">${escapeHtml(tr("删除该条历史"))}</button>
        <button type="button" class="ai-ctx-item danger" data-ctx-act="del_filtered">${escapeHtml(tr("删除当前筛选结果"))}</button>
        <button type="button" class="ai-ctx-item danger" data-ctx-act="clear_all">${escapeHtml(tr("清空全部历史"))}</button>
      </div>

      <div id="aiConfirmMask" class="ai-confirm-mask" hidden>
        <div class="ai-confirm-box" role="alertdialog" aria-modal="true">
          <div id="aiConfirmTitle" class="ai-confirm-title"></div>
          <div id="aiConfirmDesc" class="ai-confirm-desc"></div>
          <div class="ai-confirm-actions">
            <button type="button" id="aiConfirmCancelBtn" class="ai-btn-ghost">${escapeHtml(tr("取消"))}</button>
            <button type="button" id="aiConfirmOkBtn" class="ai-btn-danger">${escapeHtml(tr("确认删除"))}</button>
          </div>
        </div>
      </div>

      <div id="aiToastBar" class="ai-toast-bar"></div>
    `;

    document.body.appendChild(drawer);
    elDrawer = drawer;
    elStatusPill = drawer.querySelector("#aiModePill");
    elCtxTag = drawer.querySelector("#aiCtxTag");
    elModelSelect = drawer.querySelector("#aiModelQuickSelect");
    elConfigPanel = drawer.querySelector("#aiConfigPanel");
    elConfigMsg = drawer.querySelector("#aiConfigMsg");
    elSidebar = drawer.querySelector("#aiHistorySidebar");
    elSbList = drawer.querySelector("#aiSbList");
    elSbSearch = drawer.querySelector("#aiSbSearch");
    elSbTime = drawer.querySelector("#aiSbTime");
    elSbStatus = drawer.querySelector("#aiSbStatus");
    elSbCount = drawer.querySelector("#aiSbCount");
    elTabLog = drawer.querySelector("#aiTabLog");
    elTabResult = drawer.querySelector("#aiTabResult");
    elTabSplit = drawer.querySelector("#aiTabSplit");
    elResultBadge = drawer.querySelector("#aiResultBadge");
    elResultTitle = drawer.querySelector("#aiResultTitle");
    elResultTools = drawer.querySelector("#aiResultTools");
    elStageBody = drawer.querySelector("#aiStageBody");
    elPaneLog = drawer.querySelector("#aiPaneLog");
    elPaneResult = drawer.querySelector("#aiPaneResult");
    elSplitResize = drawer.querySelector("#aiSplitResize");
    elMsgList = drawer.querySelector("#aiMessageList");
    elScrollBottomBtn = drawer.querySelector("#aiScrollBottomBtn");
    elResultViewport = drawer.querySelector("#aiResultViewport");
    elQueuePanel = drawer.querySelector("#aiQueuePanel");
    elQueueList = drawer.querySelector("#aiQueueList");
    elQueueCount = drawer.querySelector("#aiQueueCount");
    elQuickBar = drawer.querySelector("#aiQuickBar");
    elFmtSelect = drawer.querySelector("#aiOutputFormat");
    elInput = drawer.querySelector("#aiInputBox");
    elSendBtn = drawer.querySelector("#aiSendBtn");
    elCancelBtn = drawer.querySelector("#aiCancelBtn");
    elCtxMenu = drawer.querySelector("#aiSbCtxMenu");
    elConfirmMask = drawer.querySelector("#aiConfirmMask");
    elToast = drawer.querySelector("#aiToastBar");

    if (elFmtSelect) elFmtSelect.value = state.outputFormat;

    bindDrawerEvents(drawer);
    bindResizeHandles(drawer);
    applyDrawerGeometry();
    renderAll();
  }

  function bindResizeHandles(drawer) {
    const startDrag = (mode, startEvent) => {
      startEvent.preventDefault();
      const startX = startEvent.clientX;
      const startY = startEvent.clientY;
      const startW = drawer.getBoundingClientRect().width;
      const startH = drawer.getBoundingClientRect().height;
      const startSbW = elSidebar ? elSidebar.getBoundingClientRect().width : state.sidebarWidth;
      const stageRect = elStageBody ? elStageBody.getBoundingClientRect() : null;

      document.body.classList.add("is-ai-resizing");

      const onMove = (ev) => {
        if (mode === "left" || mode === "corner") {
          const dx = startX - ev.clientX;
          state.sizePreset = "custom";
          state.drawerWidth = Math.max(400, Math.min(getMaxDrawerWidth(), Math.round(startW + dx)));
        }
        if (mode === "bottom" || mode === "corner") {
          const dy = ev.clientY - startY;
          state.sizePreset = state.sizePreset === "max" ? "custom" : state.sizePreset;
          state.drawerHeight = Math.max(380, Math.min(window.innerHeight - 58, Math.round(startH + dy)));
        }
        if (mode === "sidebar") {
          const dx = ev.clientX - startX;
          state.sidebarWidth = Math.max(180, Math.min(340, Math.round(startSbW + dx)));
        }
        if (mode === "split" && stageRect && stageRect.width > 100) {
          const pct = ((ev.clientX - stageRect.left) / stageRect.width) * 100;
          state.splitRatio = Math.max(26, Math.min(70, Math.round(pct)));
        }
        applyDrawerGeometry();
      };

      const onUp = () => {
        document.body.classList.remove("is-ai-resizing");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        savePrefs();
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    };

    const leftH = drawer.querySelector("#aiDrawerResizeLeft");
    const botH = drawer.querySelector("#aiDrawerResizeBottom");
    const corH = drawer.querySelector("#aiDrawerResizeCorner");
    const sbH = drawer.querySelector("#aiSidebarResize");
    const spH = drawer.querySelector("#aiSplitResize");

    if (leftH) {
      leftH.addEventListener("mousedown", (e) => startDrag("left", e));
      leftH.addEventListener("dblclick", () => setSizePreset("standard"));
    }
    if (botH) {
      botH.addEventListener("mousedown", (e) => startDrag("bottom", e));
      botH.addEventListener("dblclick", () => {
        state.drawerHeight = 0;
        applyDrawerGeometry();
        savePrefs();
      });
    }
    if (corH) {
      corH.addEventListener("mousedown", (e) => startDrag("corner", e));
    }
    if (sbH) {
      sbH.addEventListener("mousedown", (e) => startDrag("sidebar", e));
      sbH.addEventListener("dblclick", () => {
        state.sidebarWidth = 228;
        applyDrawerGeometry();
        savePrefs();
      });
    }
    if (spH) {
      spH.addEventListener("mousedown", (e) => startDrag("split", e));
      spH.addEventListener("dblclick", () => {
        state.splitRatio = 44;
        applyDrawerGeometry();
        savePrefs();
      });
    }
  }

  function bindDrawerEvents(drawer) {
    drawer.querySelector("#aiCloseBtn").addEventListener("click", () => setOpen(false));
    drawer.querySelector("#aiSidebarToggleBtn").addEventListener("click", () => {
      state.sidebarOpen = !state.sidebarOpen;
      applyDrawerGeometry();
      savePrefs();
    });
    drawer.querySelectorAll("[data-ai-preset]").forEach((btn) => {
      btn.addEventListener("click", () => setSizePreset(btn.dataset.aiPreset));
    });
    drawer.querySelector("#aiConfigToggleBtn").addEventListener("click", () => {
      state.configOpen = !state.configOpen;
      elConfigPanel.hidden = !state.configOpen;
    });
    drawer.querySelector("#aiResetBtn").addEventListener("click", () => resetSessionOnly());

    elModelSelect.addEventListener("change", () => saveConfig("save", false));
    drawer.querySelector("#aiCfgSaveBtn").addEventListener("click", () => saveConfig("save", false));
    drawer.querySelector("#aiCfgTestBtn").addEventListener("click", () => saveConfig("test", false));
    drawer.querySelector("#aiCfgClearKeyBtn").addEventListener("click", () => saveConfig("save", true));

    // 分页签
    elTabLog.addEventListener("click", () => setActiveTab("log"));
    elTabResult.addEventListener("click", () => setActiveTab("result"));
    elTabSplit.addEventListener("click", () => setActiveTab("split"));

    // 结果工具栏
    drawer.querySelector("#aiResPrevBtn").addEventListener("click", () => {
      const idx = state.tasks.findIndex((t) => t.id === state.selectedTaskId);
      if (idx >= 0 && idx < state.tasks.length - 1) selectTask(state.tasks[idx + 1].id);
    });
    drawer.querySelector("#aiResNextBtn").addEventListener("click", () => {
      const idx = state.tasks.findIndex((t) => t.id === state.selectedTaskId);
      if (idx > 0) selectTask(state.tasks[idx - 1].id);
    });
    drawer.querySelector("#aiResToggleModeBtn").addEventListener("click", () => {
      state.resultViewMode = state.resultViewMode === "source" ? "rendered" : "source";
      renderResultPage();
    });
    drawer.querySelector("#aiResPrintBtn").addEventListener("click", printSelectedResult);
    drawer.querySelector("#aiResDownloadBtn").addEventListener("click", downloadSelectedResult);
    drawer.querySelector("#aiResWinBtn").addEventListener("click", openSelectedResultInWindow);

    // 历史侧栏搜索与筛选
    elSbSearch.addEventListener("input", () => {
      state.filterQuery = elSbSearch.value;
      renderSidebar();
    });
    elSbTime.addEventListener("change", () => {
      state.filterTime = elSbTime.value;
      renderSidebar();
    });
    elSbStatus.addEventListener("change", () => {
      state.filterStatus = elSbStatus.value;
      renderSidebar();
    });
    drawer.querySelector("#aiSbClearBtn").addEventListener("click", requestClearAllHistory);

    // 历史项点击、删除与右键菜单
    elSbList.addEventListener("click", (e) => {
      const delBtn = e.target.closest("[data-sb-del]");
      if (delBtn) {
        e.stopPropagation();
        requestDeleteTask(delBtn.dataset.sbDel);
        return;
      }
      const item = e.target.closest("[data-sb-id]");
      if (item) {
        selectTask(item.dataset.sbId, true);
      }
    });
    elSbList.addEventListener("contextmenu", (e) => {
      const item = e.target.closest("[data-sb-id]");
      if (!item || !elCtxMenu) return;
      e.preventDefault();
      state.ctxTaskId = item.dataset.sbId;
      elCtxMenu.hidden = false;
      elCtxMenu.classList.add("open");
      const mw = 172;
      const mh = 196;
      const left = Math.min(window.innerWidth - mw - 8, e.clientX);
      const top = Math.min(window.innerHeight - mh - 8, e.clientY);
      elCtxMenu.style.left = `${Math.max(8, left)}px`;
      elCtxMenu.style.top = `${Math.max(8, top)}px`;
    });

    elCtxMenu.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ctx-act]");
      if (!btn) return;
      const act = btn.dataset.ctxAct;
      const task = state.tasks.find((t) => t.id === state.ctxTaskId);
      hideCtxMenu();
      if (act === "open" && task) selectTask(task.id, true);
      else if (act === "refill" && task && elInput) {
        elInput.value = task.prompt;
        autoResizeInput();
        elInput.focus();
      } else if (act === "enqueue" && task) {
        state.queue.push({ id: genId("q"), text: task.prompt, outputFormat: task.outputFormat || state.outputFormat, addedAt: Date.now() });
        renderQueue();
        showToast(tr("已加入等候队列"), "ok");
      } else if (act === "del_one" && task) requestDeleteTask(task.id);
      else if (act === "del_filtered") requestDeleteFilteredTasks();
      else if (act === "clear_all") requestClearAllHistory();
    });

    // 确认对话框
    drawer.querySelector("#aiConfirmCancelBtn").addEventListener("click", closeConfirmDialog);
    drawer.querySelector("#aiConfirmOkBtn").addEventListener("click", () => {
      const cb = confirmCallback;
      closeConfirmDialog();
      if (typeof cb === "function") cb();
    });
    elConfirmMask.addEventListener("click", (e) => {
      if (e.target === elConfirmMask) closeConfirmDialog();
    });

    // 队列折叠、清空、操作按钮与拖拽排序
    drawer.querySelector("#aiQueueHead").addEventListener("click", (e) => {
      if (e.target.closest("#aiQueueClearBtn")) return;
      state.queueCollapsed = !state.queueCollapsed;
      renderQueue();
    });
    drawer.querySelector("#aiQueueClearBtn").addEventListener("click", (e) => {
      e.stopPropagation();
      if (!state.queue.length) return;
      state.queue = [];
      renderQueue();
      showToast(tr("已清空等候队列"), "ok");
    });

    elQueueList.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-q-act]");
      if (!btn) return;
      const idx = Number(btn.dataset.qIdx);
      const act = btn.dataset.qAct;
      if (Number.isNaN(idx) || idx < 0 || idx >= state.queue.length) return;
      if (act === "steer") {
        steerFromQueue(idx);
      } else if (act === "up" && idx > 0) {
        const tmp = state.queue[idx - 1];
        state.queue[idx - 1] = state.queue[idx];
        state.queue[idx] = tmp;
        renderQueue();
      } else if (act === "down" && idx < state.queue.length - 1) {
        const tmp = state.queue[idx + 1];
        state.queue[idx + 1] = state.queue[idx];
        state.queue[idx] = tmp;
        renderQueue();
      } else if (act === "edit") {
        const [item] = state.queue.splice(idx, 1);
        renderQueue();
        if (elInput && item) {
          elInput.value = item.text;
          autoResizeInput();
          elInput.focus();
        }
      } else if (act === "del") {
        state.queue.splice(idx, 1);
        renderQueue();
      }
    });

    elQueueList.addEventListener("dragstart", (e) => {
      const row = e.target.closest(".ai-queue-item");
      if (!row) return;
      dragQueueIdx = Number(row.dataset.qIdx);
      row.classList.add("is-dragging");
      e.dataTransfer.effectAllowed = "move";
    });
    elQueueList.addEventListener("dragover", (e) => {
      e.preventDefault();
      const row = e.target.closest(".ai-queue-item");
      elQueueList.querySelectorAll(".ai-queue-item").forEach((r) => r.classList.remove("drag-over-top", "drag-over-bottom"));
      if (!row) return;
      const rect = row.getBoundingClientRect();
      row.classList.add(e.clientY < rect.top + rect.height / 2 ? "drag-over-top" : "drag-over-bottom");
    });
    elQueueList.addEventListener("drop", (e) => {
      e.preventDefault();
      const row = e.target.closest(".ai-queue-item");
      if (!row || dragQueueIdx < 0) return;
      const targetIdx = Number(row.dataset.qIdx);
      if (!Number.isNaN(targetIdx) && targetIdx !== dragQueueIdx) {
        const [moved] = state.queue.splice(dragQueueIdx, 1);
        state.queue.splice(targetIdx, 0, moved);
        renderQueue();
      }
      dragQueueIdx = -1;
    });
    elQueueList.addEventListener("dragend", () => {
      dragQueueIdx = -1;
      elQueueList.querySelectorAll(".ai-queue-item").forEach((r) => r.classList.remove("is-dragging", "drag-over-top", "drag-over-bottom"));
    });

    // 快捷指令与输出格式
    elQuickBar.addEventListener("click", (e) => {
      const chip = e.target.closest("[data-ai-prompt]");
      if (chip) enqueueOrSend(chip.dataset.aiPrompt);
    });
    elFmtSelect.addEventListener("change", () => {
      state.outputFormat = elFmtSelect.value === "html" ? "html" : "markdown";
      savePrefs();
    });

    // 消息与结果页事件委托（审批、跳页、复制、查看结果、重发）
    const handleContentClick = (e) => {
      const apprBtn = e.target.closest("[data-ai-approve]");
      if (apprBtn) return handleApproval(apprBtn.dataset.aiApprove, "approve");
      const rejBtn = e.target.closest("[data-ai-reject]");
      if (rejBtn) return handleApproval(rejBtn.dataset.aiReject, "reject");
      const navBtn = e.target.closest("[data-ai-nav]");
      if (navBtn) return navigateToPage(navBtn.dataset.aiNav);
      const openResBtn = e.target.closest("[data-open-result]");
      if (openResBtn) return selectTask(openResBtn.dataset.openResult, true);
      const copyTaskBtn = e.target.closest("[data-copy-task]");
      if (copyTaskBtn) {
        const task = state.tasks.find((t) => t.id === copyTaskBtn.dataset.copyTask);
        if (task) copyToClipboard(task.reply || task.error || task.prompt, copyTaskBtn);
        return;
      }
      const retryBtn = e.target.closest("[data-retry-task]");
      if (retryBtn) {
        const task = state.tasks.find((t) => t.id === retryBtn.dataset.retryTask);
        if (task) enqueueOrSend(task.prompt, task.outputFormat);
        return;
      }
      const copyCodeBtn = e.target.closest(".ai-code-copy-btn");
      if (copyCodeBtn) {
        const codeEl = copyCodeBtn.parentElement ? copyCodeBtn.parentElement.querySelector("code") : null;
        if (codeEl) copyToClipboard(codeEl.textContent || "", copyCodeBtn);
      }
    };
    elMsgList.addEventListener("click", handleContentClick);
    elResultViewport.addEventListener("click", handleContentClick);

    elMsgList.addEventListener("scroll", updateScrollBottomVisibility);
    elScrollBottomBtn.addEventListener("click", () => {
      elMsgList.scrollTo({ top: elMsgList.scrollHeight, behavior: "smooth" });
    });

    // 发送、中止与输入框快捷键（Enter 发送/排队，↑/↓ 翻阅历史）
    elSendBtn.addEventListener("click", () => enqueueOrSend());
    elCancelBtn.addEventListener("click", () => cancelActiveRun());
    elInput.addEventListener("input", autoResizeInput);
    elInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        enqueueOrSend();
        return;
      }
      if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !e.shiftKey && !e.ctrlKey && !e.altKey) {
        const prompts = state.tasks.map((t) => t.prompt).filter(Boolean);
        if (!prompts.length) return;
        const pos = elInput.selectionStart;
        const atFirstLine = !elInput.value.slice(0, pos).includes("\n");
        const atLastLine = !elInput.value.slice(pos).includes("\n");
        if (e.key === "ArrowUp" && atFirstLine && elInput.selectionStart === elInput.selectionEnd) {
          e.preventDefault();
          if (state.inputHistIdx === -1) state.inputDraft = elInput.value;
          state.inputHistIdx = Math.min(prompts.length - 1, state.inputHistIdx + 1);
          elInput.value = prompts[state.inputHistIdx];
          autoResizeInput();
        } else if (e.key === "ArrowDown" && atLastLine && state.inputHistIdx >= 0) {
          e.preventDefault();
          state.inputHistIdx -= 1;
          elInput.value = state.inputHistIdx < 0 ? state.inputDraft : prompts[state.inputHistIdx];
          autoResizeInput();
        }
      }
    });
  }

  function hideCtxMenu() {
    if (!elCtxMenu) return;
    elCtxMenu.classList.remove("open");
    elCtxMenu.hidden = true;
  }

  function setOpen(nextOpen) {
    state.open = Boolean(nextOpen);
    if (elDrawer) {
      elDrawer.hidden = !state.open;
      elDrawer.classList.toggle("is-open", state.open);
    }
    syncTriggerBadge();
    if (state.open) {
      applyDrawerGeometry();
      syncHeaderContext();
      if (!state.config) loadConfig();
      if (elInput) setTimeout(() => elInput.focus(), 40);
    } else {
      hideCtxMenu();
      closeConfirmDialog();
    }
  }

  function applyLanguageRefresh() {
    const mapText = [
      ["topbarAiBtnText", "AI 助手"],
      ["aiDrawerTitleText", "AI 助手"],
      ["aiPresetStdBtn", "标准"],
      ["aiPresetWideBtn", "宽屏"],
      ["aiPresetMaxBtn", "全屏"],
      ["aiConfigToggleBtn", "配置"],
      ["aiResetBtn", "新会话"],
      ["aiCfgApprLabel", "审批策略"],
      ["aiCfgClearKeyBtn", "清除密钥"],
      ["aiCfgTestBtn", "测试连接"],
      ["aiCfgSaveBtn", "保存配置"],
      ["aiSbTitleText", "历史指令"],
      ["aiSbClearBtn", "清空"],
      ["aiTabLog", "日志"],
      ["aiTabResultText", "结果"],
      ["aiTabSplit", "分屏"],
      ["aiResPrintBtn", "打印"],
      ["aiResDownloadBtn", "下载"],
      ["aiQueueTitleText", "等候执行队列"],
      ["aiQueueClearBtn", "清空队列"],
      ["aiConfirmCancelBtn", "取消"],
    ];
    mapText.forEach(([id, label]) => {
      const el = document.getElementById(id);
      if (el) el.textContent = tr(label);
    });
    if (elTrigger) elTrigger.title = `${tr("AI 助手")} (Ctrl+I)`;
    if (elSbSearch) elSbSearch.placeholder = tr("检索历史指令或结果...");
    if (elInput) elInput.placeholder = tr("输入问题或调度指令（Enter 发送/排队，Shift+Enter 换行，↑/↓ 翻历史）...");
    const apprSel = document.getElementById("aiCfgApprovalMode");
    if (apprSel && apprSel.options.length >= 2) {
      apprSel.options[0].textContent = tr("高危控机需审批");
      apprSel.options[1].textContent = tr("全部写操作需审批");
    }
    if (elFmtSelect && elFmtSelect.options.length >= 2) {
      elFmtSelect.options[0].textContent = tr("文字");
      elFmtSelect.options[1].textContent = tr("HTML 报告");
    }
    if (elSbTime && elSbTime.options.length >= 4) {
      elSbTime.options[0].textContent = tr("全部时间");
      elSbTime.options[1].textContent = tr("今天");
      elSbTime.options[2].textContent = tr("近 24 小时");
      elSbTime.options[3].textContent = tr("近 7 天");
    }
    if (elSbStatus && elSbStatus.options.length >= 5) {
      elSbStatus.options[0].textContent = tr("全部状态");
      elSbStatus.options[1].textContent = tr("已完成");
      elSbStatus.options[2].textContent = tr("执行中");
      elSbStatus.options[3].textContent = tr("失败");
      elSbStatus.options[4].textContent = tr("已中止");
    }
    renderConfigStatus();
    renderAll();
  }

  function bindGlobalShortcutsAndObservers() {
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && String(e.key || "").toLowerCase() === "i") {
        e.preventDefault();
        setOpen(!state.open);
        return;
      }
      if (e.key === "Escape") {
        if (elConfirmMask && !elConfirmMask.hidden) {
          closeConfirmDialog();
          return;
        }
        if (elCtxMenu && !elCtxMenu.hidden) {
          hideCtxMenu();
          return;
        }
        if (state.open) setOpen(false);
      }
    });

    document.addEventListener("click", (e) => {
      if (elCtxMenu && !elCtxMenu.hidden && !e.target.closest("#aiSbCtxMenu")) {
        hideCtxMenu();
      }
      if (state.open && e.target instanceof Element && e.target.closest(".page-nav button[data-nav-page]")) {
        setTimeout(syncHeaderContext, 60);
      }
    });

    const modelSel = document.getElementById("modelSelector");
    if (modelSel) modelSel.addEventListener("change", () => setTimeout(syncHeaderContext, 60));

    window.addEventListener("resize", () => {
      if (state.open) applyDrawerGeometry();
    });

    // 监听主画面 <html data-theme> 换肤，同步刷新内嵌结果页 HTML iframe
    const mo = new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "attributes" && m.attributeName === "data-theme") {
          syncIframeThemeIfPresent();
          break;
        }
      }
    });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  function init() {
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
    ask: (prompt, format) => {
      setOpen(true);
      return enqueueOrSend(prompt, format);
    },
    setTab: setActiveTab,
    setSizePreset,
    getClientId: () => state.clientId,
    onLanguageChange: applyLanguageRefresh,
  };

  init();
})();
