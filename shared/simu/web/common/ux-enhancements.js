/**
 * 极地微电网 Web 前端通用人机交互增强引擎（UX Enhancements）
 * 提供：
 * 1. 全局快捷命令面板（Ctrl+K / Cmd+K）与 Alt+1~9 快捷切页；
 * 2. 异常/日志详情一键定位接线图设备（locateDeviceOnDiagram）与一键复制；
 * 3. 核心工程数据表表头三态点击排序（aria-sort）；
 * 4. 切页/切模型 2px 顶部微进度条反馈。
 */
(function initPolarUxEnhancements() {
  if (typeof document === "undefined" || typeof window === "undefined") return;
  if (window.__polarUxEnhancementsReady) return;
  window.__polarUxEnhancementsReady = true;

  const tr = (text) => (typeof translatePhrase === "function" ? translatePhrase(text) : text);

  /**
   * 顶部 2px 轻量加载进度条（切页 / 切模型时提供顺滑微反馈，消除白屏错觉）
   */
  let progressBarEl = null;
  let progressHideTimer = null;
  let progressClearTimer = null;
  function flashTopProgress() {
    if (!progressBarEl) {
      const main = document.querySelector(".page-main") || document.body;
      if (!main) return;
      progressBarEl = document.createElement("div");
      progressBarEl.className = "ux-top-progress";
      progressBarEl.setAttribute("aria-hidden", "true");
      main.prepend(progressBarEl);
    }
    clearTimeout(progressHideTimer);
    clearTimeout(progressClearTimer);
    progressBarEl.classList.remove("is-done");
    progressBarEl.classList.add("is-active");
    progressHideTimer = setTimeout(() => {
      progressBarEl.classList.add("is-done");
      progressClearTimer = setTimeout(() => {
        progressBarEl.classList.remove("is-active", "is-done");
      }, 220);
    }, 260);
  }

  function getCurrentSnapshotDevices() {
    if (typeof state === "undefined" || !state) return [];
    if (Array.isArray(state.snapshot?.devices)) return state.snapshot.devices;
    if (Array.isArray(state.localSnapshot?.devices)) return state.localSnapshot.devices;
    if (Array.isArray(state.devices)) return state.devices;
    return [];
  }

  /**
   * 统一跳转接线图并居中聚焦高亮目标设备
   */
  function locateDeviceOnDiagram(devName) {
    const targetName = String(devName || "").trim();
    if (!targetName) return false;
    if (typeof showPage === "function") {
      showPage("diagram");
    } else {
      document.querySelector('.page-nav button[data-nav-page="diagram"]')?.click();
    }
    let attempts = 0;
    const tryFocus = () => {
      attempts += 1;
      const canvas = document.getElementById("modelDiagramCanvas");
      if (canvas && canvas.querySelector("svg")) {
        if (typeof window.focusDiagramDeviceByName === "function") {
          const hit = window.focusDiagramDeviceByName(canvas, targetName);
          if (hit) return;
        }
        return;
      }
      if (attempts < 12) setTimeout(tryFocus, 80);
    };
    setTimeout(tryFocus, 70);
    if (typeof showUiToast === "function") {
      showUiToast(`${tr("定位接线图")}: ${targetName}`, "info", 1800);
    }
    return true;
  }
  window.locateDeviceOnDiagram = locateDeviceOnDiagram;

  /**
   * 从接线图或其它页面按设备名一键穿透到「实时量测」或「控制指令」并自动过滤定位（兼容教员端与学员端）
   */
  function jumpToDeviceMeasurements(devName) {
    const targetName = String(devName || "").trim();
    if (!targetName) return false;
    if (typeof showPage === "function") {
      showPage("measurements");
    } else {
      document.querySelector('.page-nav button[data-nav-page="measurements"]')?.click();
    }
    requestAnimationFrame(() => {
      if (typeof state !== "undefined" && state) {
        if ("measurementCompareFilter" in state) state.measurementCompareFilter = { dev_type: "all", dev_name: "" };
        if ("measurementCompareKeywordFilter" in state) state.measurementCompareKeywordFilter = targetName;
        if ("measurementFilter" in state) state.measurementFilter = { dev_type: "all", dev_name: "" };
        if ("measurementKeywordFilter" in state) state.measurementKeywordFilter = targetName;
      }
      const input = document.getElementById("measurementCompareKeywordFilter")
        || document.getElementById("traineeMeasurementKeywordFilter")
        || document.querySelector('[data-page="measurements"] input[type="search"]');
      if (input) {
        input.value = targetName;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (typeof renderMeasurementCompareTable === "function") renderMeasurementCompareTable();
      if (typeof renderMeasurements === "function") renderMeasurements();
    });
    return true;
  }

  function jumpToDeviceCommands(devName) {
    const targetName = String(devName || "").trim();
    if (!targetName) return false;
    const isTrainee = Boolean(document.getElementById("traineeRunToggle"));
    const targetPage = isTrainee ? "commands" : "runtime";
    if (typeof showPage === "function") {
      showPage(targetPage);
    } else {
      document.querySelector(`.page-nav button[data-nav-page="${targetPage}"]`)?.click();
    }
    requestAnimationFrame(() => {
      if (typeof state !== "undefined" && state) {
        if ("runtimeDeviceFilter" in state) state.runtimeDeviceFilter = { dev_type: "all", dev_name: "" };
        if ("runtimeCommandKeywordFilter" in state) state.runtimeCommandKeywordFilter = targetName;
        if ("controlFilter" in state) state.controlFilter = { dev_type: "all", dev_name: "" };
        if ("commandKeywordFilter" in state) state.commandKeywordFilter = targetName;
      }
      const input = document.getElementById("runtimeCommandKeywordFilter")
        || document.getElementById("commandKeywordFilter")
        || document.querySelector(`[data-page="${targetPage}"] input[type="search"]`);
      if (input) {
        input.value = targetName;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (typeof renderRuntimeDeviceTable === "function") renderRuntimeDeviceTable();
      if (typeof renderCombinedControlPage === "function") renderCombinedControlPage();
    });
    return true;
  }

  window.jumpToDeviceMeasurements = jumpToDeviceMeasurements;
  window.jumpToDeviceCommands = jumpToDeviceCommands;

  /**
   * 在接线图面板头部动态显示当前选中设备的快捷穿透入口（查看量测 / 查看控制）
   */
  function enhanceDiagramSelectionActions() {
    const canvas = document.getElementById("modelDiagramCanvas");
    const panelHead = canvas?.closest?.(".model-diagram-panel")?.querySelector?.(".panel-head");
    if (!canvas || !panelHead) return;
    let bar = panelHead.querySelector(".ux-diagram-selection-actions");
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "ux-diagram-selection-actions";
      bar.hidden = true;
      bar.innerHTML = `
        <span class="ux-diagram-selected-name"></span>
        <button type="button" class="compact-action-btn" data-ux-diagram-jump="measurements">${tr("查看量测")}</button>
        <button type="button" class="compact-action-btn" data-ux-diagram-jump="commands">${tr("查看控制")}</button>
      `;
      bar.addEventListener("click", (event) => {
        const btn = event.target instanceof Element ? event.target.closest("[data-ux-diagram-jump]") : null;
        if (!btn) return;
        const devName = String(canvas.dataset.selectedDeviceName || "").trim();
        if (!devName) return;
        if (btn.dataset.uxDiagramJump === "measurements") jumpToDeviceMeasurements(devName);
        else jumpToDeviceCommands(devName);
      });
      const summary = panelHead.querySelector("#modelDiagramSummary, span");
      if (summary) panelHead.insertBefore(bar, summary);
      else panelHead.appendChild(bar);
    }
    if (canvas.dataset.uxSelectionActionsBound !== "true") {
      canvas.dataset.uxSelectionActionsBound = "true";
      const syncBar = () => {
        const devName = String(canvas.dataset.selectedDeviceName || "").trim();
        bar.hidden = !devName;
        const labelEl = bar.querySelector(".ux-diagram-selected-name");
        if (labelEl) labelEl.textContent = devName;
      };
      canvas.addEventListener("ux-diagram-selection", syncBar);
      syncBar();
    }
  }

  /**
   * 兼容非 HTTPS（局域网 HTTP）与原生 <dialog open> Top Layer 的安全文本复制工具。
   */
  async function safeCopyText(rawText) {
    const val = String(rawText ?? "");
    if (!val) return false;
    if (
      typeof navigator !== "undefined"
      && navigator.clipboard
      && typeof navigator.clipboard.writeText === "function"
      && window.isSecureContext !== false
    ) {
      try {
        await navigator.clipboard.writeText(val);
        return true;
      } catch (_err) {
        // 权限受限、焦点受限或非安全上下文时回退至 execCommand
      }
    }
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    // 若存在打开的 <dialog open>，挂载至最顶层 dialog 内部避免 Top Layer 焦点拦截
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
    } catch (_err) {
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
  window.__polarSafeCopyText = safeCopyText;

  /**
   * 复制文本到剪贴板并给出轻量 Toast 反馈
   */
  async function copyTextWithFeedback(rawText) {
    const val = String(rawText || "").trim();
    if (!val) return;
    const ok = await safeCopyText(val);
    if (ok && typeof showUiToast === "function") {
      showUiToast(tr("已复制到剪贴板"), "ok", 1800);
    }
  }

  /**
   * 全局快捷命令面板（Ctrl+K / Cmd+K）
   */
  let paletteDialog = null;
  let paletteInput = null;
  let paletteList = null;
  let paletteItems = [];
  let paletteActiveIdx = 0;

  function buildCommandPaletteItems() {
    const items = [];
    // 1. 一级导航页签及常用二级视图
    document.querySelectorAll(".page-nav button[data-nav-page]").forEach((btn, idx) => {
      const page = btn.dataset.navPage;
      const label = (btn.textContent || "").trim();
      items.push({
        group: tr("页面"),
        label,
        hint: idx < 9 ? `Alt+${idx + 1}` : "Alt+0",
        keywords: `${label} ${page}`,
        run: () => {
          btn.click();
          flashTopProgress();
        },
      });
    });
    if (typeof showPage === "function") {
      items.push({
        group: tr("页面"),
        label: tr("人工修改"),
        hint: "model",
        keywords: "人工修改 manual changes model 电网模型",
        run: () => {
          showPage("manual-changes");
          flashTopProgress();
        },
      });
      if (!document.getElementById("traineeRunToggle")) {
        items.push({
          group: tr("页面"),
          label: tr("故障与模式"),
          hint: "faults",
          keywords: "故障与模式 设备故障 量测故障 运行模式 faults modes",
          run: () => {
            showPage("faults");
            flashTopProgress();
          },
        });
      }
    }
    // 2. 高频快捷动作
    items.push({
      group: tr("操作"),
      label: tr("适应画布"),
      hint: "F / 0",
      keywords: "diagram fit reset zoom 接线图 适应 画布 缩放",
      run: () => {
        const canvas = document.getElementById("modelDiagramCanvas");
        if (canvas && typeof resetDiagramViewport === "function") {
          resetDiagramViewport(canvas);
        } else {
          document.querySelector('.page-nav button[data-nav-page="diagram"]')?.click();
          setTimeout(() => {
            const c = document.getElementById("modelDiagramCanvas");
            if (c && typeof resetDiagramViewport === "function") resetDiagramViewport(c);
          }, 120);
        }
      },
    });
    items.push({
      group: tr("操作"),
      label: tr("切换侧栏"),
      hint: "Sidebar",
      keywords: "sidebar collapse expand 侧栏 收起 展开",
      run: () => document.getElementById("appSidebarToggle")?.click(),
    });
    items.push({
      group: tr("操作"),
      label: tr("切换日/夜风格"),
      hint: "Light / Dark",
      keywords: "theme light dark toggle 日夜 切换 浅色 深色",
      run: () => toggleLightDarkTheme(),
    });
    items.push({
      group: tr("操作"),
      label: tr("导出当前曲线 PNG"),
      hint: "PNG",
      keywords: "export png chart curve screenshot 导出 曲线 图片",
      run: () => exportVisibleChartPng(),
    });
    // 仿真时钟与接收快捷控制
    const clockActions = [
      ["start", "启动仿真", "start play run clock 启动 运行"],
      ["pause", "暂停仿真", "pause clock 暂停"],
      ["stop", "停止仿真", "stop clock 停止"],
      ["step", "单步推进", "step clock 单步"],
      ["faster", "仿真加速", "faster speed up 加速"],
      ["slower", "仿真减速", "slower speed down 减速"],
    ];
    for (const [act, zhLabel, kw] of clockActions) {
      const btn = document.querySelector(`#topbarClockControls button[data-clock="${act}"]`);
      if (btn) {
        items.push({
          group: tr("操作"),
          label: tr(zhLabel),
          hint: act,
          keywords: `${zhLabel} ${kw}`,
          run: () => {
            if (!btn.disabled) btn.click();
          },
        });
      }
    }
    const traineeToggle = document.getElementById("traineeRunToggle");
    if (traineeToggle) {
      items.push({
        group: tr("操作"),
        label: tr("切换接收状态"),
        hint: "Receive",
        keywords: "receive sync start stop trainee 接收 启动 停止",
        run: () => traineeToggle.click(),
      });
    }
    items.push({
      group: tr("操作"),
      label: tr("快捷键速查"),
      hint: "?",
      keywords: "shortcut hotkey help 快捷键 帮助",
      run: () => openShortcutsHelpDialog(),
    });
    items.push({
      group: tr("帮助"),
      label: tr("在线阅读说明书"),
      hint: "/manual",
      keywords: "manual docs help guide 软件说明书 使用手册 文档 帮助",
      run: () => window.open("/manual", "_blank", "noopener"),
    });
    items.push({
      group: tr("帮助"),
      label: tr("下载 HTML 版"),
      hint: "HTML",
      keywords: "manual download html 软件说明书 下载 网页",
      run: () => {
        const a = document.createElement("a");
        a.href = "/manual/download/html";
        a.download = "";
        document.body.appendChild(a);
        a.click();
        a.remove();
      },
    });
    items.push({
      group: tr("帮助"),
      label: tr("下载 PDF 版"),
      hint: "PDF",
      keywords: "manual download pdf 软件说明书 下载 文档",
      run: () => {
        const a = document.createElement("a");
        a.href = "/manual/download/pdf";
        a.download = "";
        document.body.appendChild(a);
        a.click();
        a.remove();
      },
    });
    // 3. 当前模型设备（直达接线图定位）
    const devices = getCurrentSnapshotDevices();
    const seenDev = new Set();
    for (let i = 0; i < devices.length && seenDev.size < 160; i += 1) {
      const d = devices[i];
      const name = String(d?.name || d?.dev_name || "").trim();
      const devType = String(d?.dev_type || d?.type || "").trim();
      if (!name || seenDev.has(name)) continue;
      seenDev.add(name);
      items.push({
        group: tr("设备"),
        label: name,
        hint: devType,
        keywords: `${name} ${devType} diagram 接线图`,
        run: () => locateDeviceOnDiagram(name),
      });
    }
    // 4. 14 套视觉风格一键切换（附 3 色色卡预览）
    if (typeof UI_THEME_PRESETS !== "undefined" && Array.isArray(UI_THEME_PRESETS)) {
      UI_THEME_PRESETS.forEach((preset) => {
        const label = typeof t === "function" ? t(`theme.${preset.id}`) : preset.label;
        items.push({
          group: tr("风格"),
          label,
          hint: preset.id,
          swatches: UX_THEME_SWATCHES[preset.id] || null,
          keywords: `${label} ${preset.label} ${preset.id} theme 风格`,
          run: () => {
            if (typeof applyUiTheme === "function") {
              applyUiTheme(preset.id, { persist: true, notify: true, redraw: true });
            }
          },
        });
      });
    }
    // 4. 3 种语言一键切换
    if (typeof SUPPORTED_LANGS !== "undefined" && Array.isArray(SUPPORTED_LANGS)) {
      SUPPORTED_LANGS.forEach((lang) => {
        items.push({
          group: tr("语言"),
          label: lang.label,
          hint: lang.code,
          keywords: `${lang.label} ${lang.code} lang language 语言`,
          run: () => {
            if (typeof applyUiLanguage === "function") {
              applyUiLanguage(lang.code, { persist: true, notify: true, redraw: true });
            }
          },
        });
      });
    }
    return items;
  }

  function renderPaletteList() {
    if (!paletteList || !paletteInput) return;
    const q = paletteInput.value.trim().toLowerCase();
    const all = buildCommandPaletteItems();
    paletteItems = q
      ? all.filter((it) => `${it.label} ${it.hint} ${it.keywords}`.toLowerCase().includes(q)).slice(0, 24)
      : all.slice(0, 18);
    if (paletteActiveIdx >= paletteItems.length) paletteActiveIdx = 0;
    paletteList.replaceChildren();
    if (!paletteItems.length) {
      const li = document.createElement("li");
      li.className = "ux-palette-empty";
      li.textContent = "—";
      paletteList.appendChild(li);
      return;
    }
    paletteItems.forEach((item, idx) => {
      const li = document.createElement("li");
      li.className = `ux-palette-item${idx === paletteActiveIdx ? " is-active" : ""}`;
      li.setAttribute("role", "option");
      const badge = document.createElement("span");
      badge.className = "ux-palette-group";
      badge.textContent = item.group;
      const title = document.createElement("span");
      title.className = "ux-palette-label";
      title.textContent = item.label;
      li.append(badge, title);
      if (Array.isArray(item.swatches) && item.swatches.length) {
        const sw = document.createElement("span");
        sw.className = "ux-palette-swatches";
        item.swatches.forEach((hex) => {
          const dot = document.createElement("span");
          dot.className = "ux-theme-swatch-dot";
          dot.style.background = hex;
          sw.appendChild(dot);
        });
        li.appendChild(sw);
      }
      const hint = document.createElement("span");
      hint.className = "ux-palette-hint";
      hint.textContent = item.hint || "";
      li.appendChild(hint);
      li.addEventListener("mouseenter", () => {
        paletteActiveIdx = idx;
        paletteList.querySelectorAll(".ux-palette-item").forEach((node, i) => {
          node.classList.toggle("is-active", i === idx);
        });
      });
      li.addEventListener("click", () => {
        closeCommandPalette();
        item.run();
      });
      paletteList.appendChild(li);
    });
  }

  function ensureCommandPalette() {
    if (paletteDialog) return;
    paletteDialog = document.createElement("dialog");
    paletteDialog.id = "uxCommandPalette";
    paletteDialog.className = "ux-command-palette";
    paletteDialog.innerHTML = `
      <div class="ux-palette-card">
        <div class="ux-palette-head">
          <input id="uxPaletteInput" type="search" autocomplete="off" placeholder="${tr("快速跳转或搜索命令、页签与设备…")}" />
          <kbd>Esc</kbd>
        </div>
        <ul id="uxPaletteList" class="ux-palette-list" role="listbox"></ul>
      </div>
    `;
    document.body.appendChild(paletteDialog);
    paletteInput = document.getElementById("uxPaletteInput");
    paletteList = document.getElementById("uxPaletteList");

    paletteDialog.addEventListener("click", (event) => {
      if (event.target === paletteDialog) closeCommandPalette();
    });
    paletteInput?.addEventListener("input", () => {
      paletteActiveIdx = 0;
      renderPaletteList();
    });
    paletteInput?.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        if (paletteItems.length) {
          paletteActiveIdx = (paletteActiveIdx + 1) % paletteItems.length;
          renderPaletteList();
        }
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        if (paletteItems.length) {
          paletteActiveIdx = (paletteActiveIdx - 1 + paletteItems.length) % paletteItems.length;
          renderPaletteList();
        }
      } else if (event.key === "Enter") {
        event.preventDefault();
        const item = paletteItems[paletteActiveIdx];
        if (item) {
          closeCommandPalette();
          item.run();
        }
      }
    });
  }

  function openCommandPalette() {
    ensureCommandPalette();
    if (!paletteDialog || paletteDialog.open) return;
    if (paletteInput) {
      paletteInput.placeholder = tr("快速跳转或搜索命令、页签与设备…");
      paletteInput.value = "";
    }
    paletteActiveIdx = 0;
    renderPaletteList();
    if (typeof paletteDialog.showModal === "function") {
      paletteDialog.showModal();
    }
    paletteInput?.focus();
  }

  function closeCommandPalette() {
    if (paletteDialog?.open) paletteDialog.close();
  }

  /**
   * 通用工程表格表头点击三态排序（不干扰列宽拖拽手柄）
   */
  const SORTABLE_TABLES = "table.measurement-compare-table, table.runtime-device-table, table.model-param-table, table.runtime-command-table";
  function parseCellSortValue(cell) {
    const raw = (cell?.textContent || "").trim();
    if (!raw || raw === "--" || raw === "—") return { num: null, text: "" };
    const cleaned = raw.replace(/[,%]/g, "").replace(/\s*(kW|kVar|kV|A|Hz|MPa|℃|m\/s|W\/m²|Nm3\/h|min|s)$/i, "").trim();
    const num = Number(cleaned);
    if (cleaned !== "" && Number.isFinite(num)) return { num, text: raw };
    return { num: null, text: raw };
  }

  function bindTableSorting() {
    document.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target || target.closest("input, select, button, .col-resizer, .runtime-log-col-resizer")) return;
      const th = target.closest("thead th");
      if (!th || th.hasAttribute("data-scada104-sort")) return;
      const table = th.closest(SORTABLE_TABLES);
      if (!table || table.classList.contains("scada104-table")) return;
      // 虚拟滚动表格由数据源分页切片渲染，禁止直接 DOM 行排序破坏 spacer 与切片顺序
      if (table.closest("[data-virtual-table]")) return;
      const tbody = table.tBodies && table.tBodies[0];
      if (!tbody || tbody.rows.length < 2) return;
      const row = th.parentElement;
      if (!row) return;
      const colIndex = Array.prototype.indexOf.call(row.children, th);
      if (colIndex < 0) return;

      const cur = th.getAttribute("aria-sort") || "none";
      const next = cur === "ascending" ? "descending" : (cur === "descending" ? "none" : "ascending");
      Array.from(row.children).forEach((cell) => cell.setAttribute("aria-sort", cell === th ? next : "none"));
      const rows = Array.from(tbody.rows).filter((r) => !r.classList.contains("virtual-table-spacer"));
      if (next === "none") {
        rows.sort((a, b) => Number(a.dataset.origIdx || 0) - Number(b.dataset.origIdx || 0));
      } else {
        rows.forEach((r, i) => {
          if (!r.dataset.origIdx) r.dataset.origIdx = String(i);
        });
        const dir = next === "ascending" ? 1 : -1;
        rows.sort((a, b) => {
          const va = parseCellSortValue(a.cells[colIndex]);
          const vb = parseCellSortValue(b.cells[colIndex]);
          if (va.num !== null && vb.num !== null) return (va.num - vb.num) * dir;
          if (va.num !== null) return -1 * dir;
          if (vb.num !== null) return 1 * dir;
          return va.text.localeCompare(vb.text, "zh-CN") * dir;
        });
      }
      tbody.append(...rows);
    });
  }

  /**
   * 为运行日志详情弹窗自动注入“复制文本”与“定位接线图”快捷按钮
   */
  function enhanceLogDetailDialog() {
    const dialog = document.getElementById("runtimeLogDetailDialog");
    if (!dialog) return;
    const actionBar = dialog.querySelector(".runtime-log-detail-actions, .dialog-actions, .runtime-log-detail-head, .dialog-head, .modal-head, header");
    if (!actionBar || actionBar.querySelector(".ux-log-copy-btn")) return;
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "compact-action-btn ux-log-copy-btn";
    copyBtn.textContent = tr("复制文本");
    copyBtn.addEventListener("click", () => {
      const metaText = dialog.querySelector("#runtimeLogDetailMeta, .runtime-log-detail-meta")?.textContent || "";
      const bodyText = dialog.querySelector("#runtimeLogDetailBody, .runtime-log-detail-content, pre")?.textContent || dialog.textContent || "";
      copyTextWithFeedback([metaText.trim(), bodyText.trim()].filter(Boolean).join("\n"));
    });
    const locateBtn = document.createElement("button");
    locateBtn.type = "button";
    locateBtn.className = "compact-action-btn ux-log-locate-btn";
    locateBtn.textContent = tr("定位接线图");
    locateBtn.addEventListener("click", () => {
      const targetText = [
        dialog.querySelector("#runtimeLogDetailMeta, .runtime-log-detail-meta")?.textContent || "",
        dialog.querySelector("#runtimeLogDetailBody")?.textContent || "",
      ].join(" ");
      const devices = getCurrentSnapshotDevices();
      const found = devices.find((d) => {
        const nm = String(d?.name || d?.dev_name || "").trim();
        return nm && targetText.includes(nm);
      });
      if (found) {
        if (dialog.open) dialog.close();
        locateDeviceOnDiagram(found.name || found.dev_name);
      } else if (typeof showUiToast === "function") {
        showUiToast(tr("未在日志对象中匹配到设备"), "warn", 1800);
      }
    });
    const closeBtn = actionBar.querySelector("button");
    if (closeBtn) {
      actionBar.insertBefore(copyBtn, closeBtn);
      actionBar.insertBefore(locateBtn, closeBtn);
    } else {
      actionBar.append(copyBtn, locateBtn);
    }
  }

  /**
   * 共享左侧导航边栏折叠/展开与持久化（双端通用）
   */
  const SPLIT_STATE_STORAGE_KEY = (() => {
    const isTrainee = Boolean(document.getElementById("traineeRunToggle"));
    return isTrainee ? "polarTraineeHorizontalSplitsV1" : "polarSimulatorHorizontalSplitsV1";
  })();

  function readHorizontalSplitStore() {
    try {
      const parsed = JSON.parse(localStorage.getItem(SPLIT_STATE_STORAGE_KEY) || "{}");
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch (_e) {}
    return {};
  }

  function writeHorizontalSplitEntry(key, entry) {
    try {
      const store = readHorizontalSplitStore();
      store[key] = entry;
      localStorage.setItem(SPLIT_STATE_STORAGE_KEY, JSON.stringify(store));
    } catch (_e) {}
  }

  let layoutResizeRaf = 0;
  let layoutResizeTimer = null;
  function dispatchLayoutResize(immediate = false) {
    if (immediate) {
      if (layoutResizeTimer) {
        clearTimeout(layoutResizeTimer);
        layoutResizeTimer = null;
      }
      if (layoutResizeRaf) cancelAnimationFrame(layoutResizeRaf);
      layoutResizeRaf = requestAnimationFrame(() => {
        layoutResizeRaf = 0;
        try {
          window.dispatchEvent(new Event("resize"));
        } catch (_e) {}
      });
      return;
    }
    if (layoutResizeTimer) return;
    layoutResizeTimer = setTimeout(() => {
      layoutResizeTimer = null;
      dispatchLayoutResize(true);
    }, 64);
  }

  function createColSplitterElement(side, onToggleHidden) {
    const splitter = document.createElement("div");
    splitter.className = `ux-col-splitter is-side-${side}`;
    splitter.setAttribute("role", "separator");
    splitter.setAttribute("aria-orientation", "vertical");
    splitter.setAttribute("tabindex", "0");
    splitter.title = tr("拖拽调整宽度，双击恢复默认");

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "ux-col-splitter-toggle";
    toggleBtn.setAttribute("aria-label", tr("隐藏面板"));
    toggleBtn.title = tr("隐藏面板");
    toggleBtn.innerHTML = `<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 2.5 4 6l3.5 3.5"/></svg>`;
    toggleBtn.addEventListener("pointerdown", (event) => {
      event.stopPropagation();
    });
    toggleBtn.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      onToggleHidden();
    });
    splitter.appendChild(toggleBtn);
    return { splitter, toggleBtn };
  }

  function updateSplitterToggleVisual(splitter, toggleBtn, side, hidden) {
    splitter.classList.toggle("is-target-hidden", Boolean(hidden));
    const label = tr(hidden ? "显示面板" : "隐藏面板");
    toggleBtn.title = label;
    toggleBtn.setAttribute("aria-label", label);
    toggleBtn.setAttribute("aria-pressed", hidden ? "true" : "false");
    // side="left": 展开时箭头朝左(收起)，隐藏时朝右(展开)；side="right" 相反
    const pointRight = side === "left" ? Boolean(hidden) : !Boolean(hidden);
    toggleBtn.classList.toggle("is-point-right", pointRight);
  }

  function initSharedSidebarToggle() {
    const toggleBtn = document.getElementById("appSidebarToggle");
    const sidebar = document.getElementById("appSidebar");
    const appBody = sidebar?.parentElement;

    const applyCollapsed = (collapsed, persist = true) => {
      document.documentElement.dataset.sidebarCollapsed = collapsed ? "true" : "false";
      if (toggleBtn) {
        toggleBtn.setAttribute("aria-expanded", collapsed ? "false" : "true");
        const label = tr(collapsed ? "展开侧栏" : "收起侧栏");
        toggleBtn.title = label;
        const span = toggleBtn.querySelector(".nav-label");
        if (span) span.textContent = label;
      }
      if (persist) {
        try {
          localStorage.setItem("polarSidebarCollapsed", collapsed ? "1" : "0");
        } catch (_e) {}
      }
      setTimeout(dispatchLayoutResize, 180);
    };

    if (toggleBtn && toggleBtn.dataset.bound !== "true") {
      toggleBtn.dataset.bound = "true";
      const initial = document.documentElement.dataset.sidebarCollapsed === "true";
      applyCollapsed(initial, false);
      toggleBtn.addEventListener("click", () => {
        document.documentElement.dataset.sidebarHidden = "false";
        const next = document.documentElement.dataset.sidebarCollapsed !== "true";
        applyCollapsed(next, true);
        if (sidebar) sidebar.dispatchEvent(new CustomEvent("ux-sidebar-sync"));
      });
    }

    if (!sidebar || !appBody || sidebar.dataset.uxSplitterBound === "true") return;
    sidebar.dataset.uxSplitterBound = "true";

    const DEFAULT_WIDTH = 196;
    const MIN_WIDTH = 156;
    const MAX_WIDTH = 320;
    const HIDE_THRESHOLD = 46;
    const COMPACT_THRESHOLD = 104;

    const store = readHorizontalSplitStore();
    const saved = store.__appSidebar || {};
    let expandedWidth = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Number(saved.size) || DEFAULT_WIDTH));
    let sidebarMode = "docked";
    try {
      const savedMode = localStorage.getItem("polarSidebarMode");
      if (savedMode === "overlay" || savedMode === "docked") sidebarMode = savedMode;
    } catch (_e) {}
    let isHidden = Boolean(saved.hidden);
    try {
      const savedHidden = localStorage.getItem("polarSidebarHidden");
      if (savedHidden === "1") isHidden = true;
      else if (savedHidden === "0") isHidden = false;
    } catch (_e) {}

    const { splitter, toggleBtn: hideBtn } = createColSplitterElement("left", () => {
      isHidden = !isHidden;
      applySidebarState(true);
    });
    splitter.classList.add("is-sidebar-splitter");

    // 悬浮隐藏时的最左缘 6px 感应热区（鼠标贴近自动滑出，离开平滑收起）
    let hoverCloseTimer = null;
    let edgeSensor = document.getElementById("uxSidebarHoverEdge");
    if (!edgeSensor) {
      edgeSensor = document.createElement("div");
      edgeSensor.id = "uxSidebarHoverEdge";
      edgeSensor.className = "ux-sidebar-edge-sensor";
      edgeSensor.setAttribute("aria-hidden", "true");
      document.body.appendChild(edgeSensor);
    }

    const setHoverPeek = (open) => {
      clearTimeout(hoverCloseTimer);
      if (open) {
        if (sidebarMode === "overlay" && isHidden) {
          document.documentElement.dataset.sidebarHoverOpen = "true";
        }
      } else {
        hoverCloseTimer = setTimeout(() => {
          delete document.documentElement.dataset.sidebarHoverOpen;
        }, 200);
      }
    };
    edgeSensor.addEventListener("mouseenter", () => setHoverPeek(true));
    sidebar.addEventListener("mouseenter", () => {
      if (sidebarMode === "overlay" && isHidden) setHoverPeek(true);
    });
    sidebar.addEventListener("mouseleave", () => {
      if (sidebarMode === "overlay" && isHidden) setHoverPeek(false);
    });

    // 左栏顶部注入全平台统一模式切换控制条（[悬浮 | 内嵌] + [<] 隐藏按钮）
    let topModeBar = document.getElementById("uxSidebarTopBar");
    let btnFloat = null;
    let btnDock = null;
    let topHideBtn = null;
    if (!topModeBar) {
      topModeBar = document.createElement("div");
      topModeBar.id = "uxSidebarTopBar";
      topModeBar.className = "ui-sidebar-bar ux-sidebar-top-bar";
      topModeBar.setAttribute("role", "group");
      topModeBar.setAttribute("aria-label", "Sidebar Mode");
      topModeBar.innerHTML =
        '<div class="ui-sidebar-mode-seg">' +
          '<button type="button" class="ui-sidebar-mode-btn" id="uxSbFloatBtn" data-ux-sb-mode="overlay">' +
            '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="10" height="16" rx="2"/><path d="M17 7h4M17 12h4M17 17h4"/></svg>' +
            '<span class="ux-sb-lbl"></span>' +
          '</button>' +
          '<button type="button" class="ui-sidebar-mode-btn" id="uxSbDockBtn" data-ux-sb-mode="docked">' +
            '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>' +
            '<span class="ux-sb-lbl"></span>' +
          '</button>' +
        '</div>' +
        '<button type="button" class="ui-sidebar-hide-btn" id="uxSidebarHideBtn">' +
          '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>' +
        '</button>';
      sidebar.prepend(topModeBar);
      btnFloat = topModeBar.querySelector("#uxSbFloatBtn");
      btnDock = topModeBar.querySelector("#uxSbDockBtn");
      topHideBtn = topModeBar.querySelector("#uxSidebarHideBtn");
      btnFloat?.addEventListener("click", () => {
        setSidebarMode("overlay", true);
        if (isHidden) setSidebarHidden(false, true);
      });
      btnDock?.addEventListener("click", () => {
        setSidebarMode("docked", true);
        if (isHidden) setSidebarHidden(false, true);
      });
      topHideBtn?.addEventListener("click", () => {
        setSidebarHidden(true, true);
      });
    } else {
      btnFloat = topModeBar.querySelector("#uxSbFloatBtn");
      btnDock = topModeBar.querySelector("#uxSbDockBtn");
      topHideBtn = topModeBar.querySelector("#uxSidebarHideBtn");
    }

    function syncSidebarControlsUi() {
      const isOverlay = sidebarMode === "overlay";
      const topBtn = document.getElementById("uxSidebarToggleBtn");
      if (topBtn) {
        const label = tr(isHidden ? "显示左栏" : "隐藏左栏");
        topBtn.title = `${label} (${tr(isOverlay ? "悬浮" : "内嵌")})`;
        topBtn.setAttribute("aria-label", label);
        topBtn.setAttribute("aria-pressed", isHidden ? "false" : "true");
        topBtn.classList.toggle("is-active", !isHidden);
        topBtn.classList.toggle("is-sidebar-hidden", isHidden);
        topBtn.classList.toggle("is-sidebar-overlay", isOverlay);
      }
      if (btnFloat) {
        const fTxt = tr("悬浮");
        btnFloat.classList.toggle("is-active", isOverlay);
        btnFloat.setAttribute("aria-pressed", String(isOverlay));
        btnFloat.title = fTxt;
        const lbl = btnFloat.querySelector(".ux-sb-lbl");
        if (lbl) lbl.textContent = fTxt;
      }
      if (btnDock) {
        const dTxt = tr("内嵌");
        btnDock.classList.toggle("is-active", !isOverlay);
        btnDock.setAttribute("aria-pressed", String(!isOverlay));
        btnDock.title = dTxt;
        const lbl = btnDock.querySelector(".ux-sb-lbl");
        if (lbl) lbl.textContent = dTxt;
      }
      if (topHideBtn) {
        const hideTxt = tr("隐藏左栏");
        topHideBtn.title = hideTxt;
        topHideBtn.setAttribute("aria-label", hideTxt);
      }
      document.querySelectorAll("[data-ux-sidebar-mode]").forEach((btn) => {
        btn.classList.toggle("is-active", btn.dataset.uxSidebarMode === sidebarMode);
      });
      const dispHideBtn = document.getElementById("uxDisplaySidebarHideBtn");
      if (dispHideBtn) {
        dispHideBtn.textContent = tr(isHidden ? "显示左栏" : "隐藏左栏");
        dispHideBtn.classList.toggle("is-active", isHidden);
      }
    }

    function applySidebarState(persist = false) {
      document.documentElement.style.setProperty("--app-sidebar-width", `${Math.round(expandedWidth)}px`);
      document.documentElement.dataset.sidebarMode = sidebarMode;
      document.documentElement.dataset.sidebarHidden = isHidden ? "true" : "false";
      if (sidebarMode === "overlay") {
        // 悬浮模式下始终展开完整文字标签，不以窄图标态悬浮
        if (document.documentElement.dataset.sidebarCollapsed === "true") {
          applyCollapsed(false, false);
        }
      }
      if (!isHidden) {
        delete document.documentElement.dataset.sidebarHoverOpen;
      }
      updateSplitterToggleVisual(splitter, hideBtn, "left", isHidden);
      syncSidebarControlsUi();
      if (persist) {
        writeHorizontalSplitEntry("__appSidebar", { size: Math.round(expandedWidth), hidden: isHidden });
        try {
          localStorage.setItem("polarSidebarMode", sidebarMode);
          localStorage.setItem("polarSidebarHidden", isHidden ? "1" : "0");
        } catch (_e) {}
      }
      setTimeout(dispatchLayoutResize, 60);
    }

    function setSidebarMode(nextMode, persist = true) {
      if (nextMode !== "docked" && nextMode !== "overlay") return;
      sidebarMode = nextMode;
      if (sidebarMode === "overlay") {
        delete document.documentElement.dataset.sidebarHoverOpen;
      }
      applySidebarState(persist);
    }

    function setSidebarHidden(nextHidden, persist = true) {
      isHidden = Boolean(nextHidden);
      if (isHidden) {
        delete document.documentElement.dataset.sidebarHoverOpen;
      }
      applySidebarState(persist);
    }

    window.__polarSidebarControl = {
      getState: () => ({ mode: sidebarMode, hidden: isHidden }),
      setMode: (mode) => setSidebarMode(mode, true),
      setHidden: (hidden) => setSidebarHidden(hidden, true),
      toggleHidden: () => setSidebarHidden(!isHidden, true),
      syncUi: () => syncSidebarControlsUi(),
    };

    // 悬浮模式展开时：点击工作区空白处、点击菜单项切页或按 Esc 自动隐藏
    sidebar.querySelectorAll(".page-nav button[data-nav-page]").forEach((navBtn) => {
      navBtn.addEventListener("click", () => {
        if (sidebarMode === "overlay") {
          setSidebarHidden(true, true);
        }
      });
    });
    document.addEventListener("click", (event) => {
      if (sidebarMode !== "overlay" || isHidden) return;
      const target = event.target;
      if (!(target instanceof Node) || !target.isConnected) return;
      if (sidebar.contains(target)) return;
      const topToggle = document.getElementById("uxSidebarToggleBtn");
      if (topToggle && topToggle.contains(target)) return;
      const displayHub = document.getElementById("uxDisplayHub");
      if (displayHub && displayHub.contains(target)) return;
      setSidebarHidden(true, true);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && sidebarMode === "overlay" && !isHidden) {
        setSidebarHidden(true, true);
      }
    });

    sidebar.addEventListener("ux-sidebar-sync", () => {
      isHidden = document.documentElement.dataset.sidebarHidden === "true";
      updateSplitterToggleVisual(splitter, hideBtn, "left", isHidden);
      syncSidebarControlsUi();
      writeHorizontalSplitEntry("__appSidebar", { size: Math.round(expandedWidth), hidden: isHidden });
      try {
        localStorage.setItem("polarSidebarHidden", isHidden ? "1" : "0");
      } catch (_e) {}
    });

    if (typeof appBody.insertBefore === "function") {
      appBody.insertBefore(splitter, sidebar.nextSibling);
    }
    applySidebarState(false);

    splitter.addEventListener("dblclick", () => {
      isHidden = false;
      expandedWidth = DEFAULT_WIDTH;
      applyCollapsed(false, true);
      applySidebarState(true);
    });

    splitter.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        isHidden = !isHidden;
        applySidebarState(true);
      } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        isHidden = false;
        applyCollapsed(false, true);
        expandedWidth = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, expandedWidth + (event.key === "ArrowRight" ? 16 : -16)));
        applySidebarState(true);
      }
    });

    splitter.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      if (event.target instanceof Element && event.target.closest(".ux-col-splitter-toggle")) return;
      event.preventDefault();
      const bodyRect = appBody.getBoundingClientRect();
      splitter.classList.add("is-dragging");
      document.body?.classList?.add("is-ux-col-resizing");
      try { splitter.setPointerCapture(event.pointerId); } catch (_e) {}

      const onMove = (moveEvent) => {
        const raw = moveEvent.clientX - bodyRect.left;
        if (raw <= HIDE_THRESHOLD) {
          isHidden = true;
          applySidebarState(false);
        } else if (raw <= COMPACT_THRESHOLD) {
          isHidden = false;
          applyCollapsed(true, false);
          applySidebarState(false);
        } else {
          isHidden = false;
          if (document.documentElement.dataset.sidebarCollapsed === "true") {
            applyCollapsed(false, false);
          }
          expandedWidth = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, raw));
          applySidebarState(false);
        }
      };

      const onUp = () => {
        splitter.classList.remove("is-dragging");
        document.body?.classList?.remove("is-ux-col-resizing");
        splitter.removeEventListener("pointermove", onMove);
        splitter.removeEventListener("pointerup", onUp);
        splitter.removeEventListener("pointercancel", onUp);
        try { localStorage.setItem("polarSidebarCollapsed", document.documentElement.dataset.sidebarCollapsed === "true" ? "1" : "0"); } catch (_e) {}
        applySidebarState(true);
      };

      splitter.addEventListener("pointermove", onMove);
      splitter.addEventListener("pointerup", onUp);
      splitter.addEventListener("pointercancel", onUp);
    });

    initModernSidebarInteractions(sidebar);
  }

  /**
   * 侧边栏 6 项高质感交互引擎（遵循 web-ui-design/sidebar-interactions.md）：
   * ① 滑动指示器  ② 零跳动折叠图标轨  ③ 手风琴分组菜单
   * ④ 折叠态浮出式菜单  ⑤ 外缘拖拽调宽联动  ⑥ 拖拽排序 + Alt+↑/↓ 键盘微调
   */
  function initModernSidebarInteractions(sidebar) {
    if (!sidebar || sidebar.dataset.uxModernSidebarBound === "true") return;
    const navEl = sidebar.querySelector(".page-nav");
    if (!navEl) return;
    sidebar.dataset.uxModernSidebarBound = "true";

    const roleKey = document.getElementById("traineeRunToggle") ? "trainee" : "simulator";
    const ACCORDION_STORAGE_KEY = `polarSidebarAccordion:${roleKey}`;
    const ORDER_STORAGE_KEY = `polarSidebarNavOrder:${roleKey}`;

    const GROUP_DEFS = [
      { id: "monitor", zh: "监控概览", pages: ["screen", "overview", "diagram"] },
      { id: "control", zh: "运行控制", pages: ["measurements", "runtime", "commands", "renewable", "drills", "curves"] },
      { id: "system", zh: "模型系统", pages: ["model", "parameters", "logs", "history", "scada104"] },
    ];

    const rawButtons = Array.from(navEl.querySelectorAll("button[data-nav-page]"));
    if (!rawButtons.length) return;

    // 1. 读取已持久化的分组展开状态与自定义排序
    let savedAccState = {};
    try {
      const parsed = JSON.parse(localStorage.getItem(ACCORDION_STORAGE_KEY) || "{}");
      if (parsed && typeof parsed === "object") savedAccState = parsed;
    } catch (_e) {}

    let savedOrder = null;
    try {
      const parsed = JSON.parse(localStorage.getItem(ORDER_STORAGE_KEY) || "null");
      if (parsed && typeof parsed === "object") savedOrder = parsed;
    } catch (_e) {}

    // 2. 为导航按钮补充极简 6 点拖拽句柄（不干扰点击切页）
    const ensureDragHandle = (btn) => {
      if (btn.querySelector(".ux-nav-drag-handle")) return;
      const handle = document.createElement("span");
      handle.className = "ux-nav-drag-handle";
      handle.setAttribute("aria-hidden", "true");
      handle.title = tr("拖拽排序（Alt+↑/↓）");
      handle.innerHTML = '<svg viewBox="0 0 12 16" width="10" height="14" fill="currentColor" aria-hidden="true"><circle cx="3.5" cy="3.5" r="1.15"/><circle cx="8.5" cy="3.5" r="1.15"/><circle cx="3.5" cy="8" r="1.15"/><circle cx="8.5" cy="8" r="1.15"/><circle cx="3.5" cy="12.5" r="1.15"/><circle cx="8.5" cy="12.5" r="1.15"/></svg>';
      btn.appendChild(handle);
    };
    rawButtons.forEach((btn) => {
      btn.classList.add("ux-sortable-nav-item");
      ensureDragHandle(btn);
    });

    // 3. 构建手风琴分组 DOM（无损移动原有 button 节点，保留所有已绑定事件）
    const buttonByPage = new Map();
    rawButtons.forEach((btn) => {
      const page = btn.dataset.navPage || "";
      if (page) buttonByPage.set(page, btn);
    });

    const assignedPages = new Set();
    const groupNodes = new Map();

    // ① 滑动指示器元素（纯 GPU translate3d + height 合成）
    const indicatorEl = document.createElement("div");
    indicatorEl.className = "ux-nav-indicator";
    indicatorEl.setAttribute("aria-hidden", "true");
    navEl.prepend(indicatorEl);

    const persistAccordionState = () => {
      const payload = {};
      groupNodes.forEach(({ groupEl }, gid) => {
        payload[gid] = groupEl.classList.contains("is-open");
      });
      try {
        localStorage.setItem(ACCORDION_STORAGE_KEY, JSON.stringify(payload));
      } catch (_e) {}
    };

    const persistNavOrder = () => {
      const payload = {};
      groupNodes.forEach(({ innerEl }, gid) => {
        payload[gid] = Array.from(innerEl.querySelectorAll("button[data-nav-page]"))
          .map((b) => b.dataset.navPage || "")
          .filter(Boolean);
      });
      try {
        localStorage.setItem(ORDER_STORAGE_KEY, JSON.stringify(payload));
      } catch (_e) {}
    };

    const setGroupOpen = (gid, open, persist = true) => {
      const entry = groupNodes.get(gid);
      if (!entry) return;
      entry.groupEl.classList.toggle("is-open", Boolean(open));
      entry.headerBtn.setAttribute("aria-expanded", open ? "true" : "false");
      entry.headerBtn.title = tr(open ? "收起分组" : "展开分组");
      if (persist) persistAccordionState();
      requestAnimationFrame(() => syncIndicator(false));
    };

    GROUP_DEFS.forEach((def, groupIndex) => {
      const orderedBtns = [];
      const customPages = Array.isArray(savedOrder?.[def.id]) ? savedOrder[def.id] : null;
      if (customPages) {
        customPages.forEach((p) => {
          const btn = buttonByPage.get(p);
          if (btn && !assignedPages.has(p)) {
            assignedPages.add(p);
            orderedBtns.push(btn);
          }
        });
      }
      def.pages.forEach((p) => {
        const btn = buttonByPage.get(p);
        if (btn && !assignedPages.has(p)) {
          assignedPages.add(p);
          orderedBtns.push(btn);
        }
      });
      // 最后一组兜底收编任何新增未分类页面
      if (groupIndex === GROUP_DEFS.length - 1) {
        rawButtons.forEach((btn) => {
          const p = btn.dataset.navPage || "";
          if (p && !assignedPages.has(p)) {
            assignedPages.add(p);
            orderedBtns.push(btn);
          }
        });
      }
      if (!orderedBtns.length) return;

      const hasActive = orderedBtns.some((b) => b.classList.contains("is-active"));
      const initialOpen = hasActive || savedAccState[def.id] !== false;

      const groupEl = document.createElement("div");
      groupEl.className = `ux-acc-group${initialOpen ? " is-open" : ""}`;
      groupEl.dataset.accGroup = def.id;

      const headerBtn = document.createElement("button");
      headerBtn.type = "button";
      headerBtn.className = "ux-acc-header";
      headerBtn.setAttribute("aria-expanded", initialOpen ? "true" : "false");
      headerBtn.title = tr(initialOpen ? "收起分组" : "展开分组");
      headerBtn.innerHTML = `<svg class="ux-acc-caret" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 2.5L7.5 6 4 9.5"/></svg><span class="ux-acc-title" data-ux-zh="${def.zh}">${tr(def.zh)}</span>`;

      const childrenEl = document.createElement("div");
      childrenEl.className = "ux-acc-children";
      const innerEl = document.createElement("div");
      innerEl.className = "ux-acc-inner";

      orderedBtns.forEach((btn) => innerEl.appendChild(btn));
      childrenEl.appendChild(innerEl);
      groupEl.append(headerBtn, childrenEl);
      navEl.appendChild(groupEl);

      headerBtn.addEventListener("click", () => {
        const nextOpen = !groupEl.classList.contains("is-open");
        setGroupOpen(def.id, nextOpen, true);
      });

      childrenEl.addEventListener("transitionend", (event) => {
        if (event.propertyName === "grid-template-rows") {
          syncIndicator(false);
        }
      });

      groupNodes.set(def.id, { def, groupEl, headerBtn, childrenEl, innerEl });
    });

    // 4. ① 滑动指示器定位与自校准
    let indicatorReady = false;
    function syncIndicator(instant = false) {
      const activeEl = navEl.querySelector("button[data-nav-page].is-active");
      if (!activeEl) {
        indicatorEl.classList.remove("is-ready");
        indicatorEl.style.opacity = "0";
        return;
      }
      const parentGroup = activeEl.closest(".ux-acc-group");
      const isCollapsedRail = document.documentElement.dataset.sidebarCollapsed === "true"
        && document.documentElement.dataset.sidebarMode !== "overlay";
      if (parentGroup && !parentGroup.classList.contains("is-open") && !isCollapsedRail) {
        indicatorEl.style.opacity = "0";
        return;
      }
      const navRect = navEl.getBoundingClientRect();
      const itemRect = activeEl.getBoundingClientRect();
      if (itemRect.height <= 0 || navRect.height <= 0) {
        indicatorEl.style.opacity = "0";
        return;
      }
      const y = itemRect.top - navRect.top + navEl.scrollTop;
      const shouldSkipTransition = instant || !indicatorReady;
      if (shouldSkipTransition) indicatorEl.style.transition = "none";
      indicatorEl.style.transform = `translate3d(0, ${Math.round(y)}px, 0)`;
      indicatorEl.style.height = `${Math.round(itemRect.height)}px`;
      indicatorEl.style.opacity = "";
      indicatorEl.classList.add("is-ready");
      if (shouldSkipTransition) {
        indicatorEl.getBoundingClientRect();
        indicatorEl.style.transition = "";
        indicatorReady = true;
      }
    }

    // 监听激活态切换：若目标项位于已折叠分组则自动展开并滑动追随
    let activeSyncRaf = 0;
    const scheduleIndicatorSync = (instant = false) => {
      if (activeSyncRaf) cancelAnimationFrame(activeSyncRaf);
      activeSyncRaf = requestAnimationFrame(() => {
        activeSyncRaf = 0;
        const activeEl = navEl.querySelector("button[data-nav-page].is-active");
        const parentGroup = activeEl?.closest(".ux-acc-group");
        if (parentGroup && !parentGroup.classList.contains("is-open")) {
          const gid = parentGroup.dataset.accGroup;
          if (gid) setGroupOpen(gid, true, true);
        }
        syncIndicator(instant);
      });
    };

    if (typeof MutationObserver === "function") {
      const navClassObserver = new MutationObserver(() => scheduleIndicatorSync(false));
      navEl.querySelectorAll("button[data-nav-page]").forEach((btn) => {
        navClassObserver.observe(btn, { attributes: true, attributeFilter: ["class"] });
      });
    }
    if (typeof ResizeObserver === "function") {
      const navResizeObserver = new ResizeObserver(() => syncIndicator(true));
      navResizeObserver.observe(navEl);
    }
    navEl.addEventListener("scroll", () => syncIndicator(true), { passive: true });
    window.addEventListener("resize", () => syncIndicator(true));
    sidebar.addEventListener("transitionend", (event) => {
      if (event.propertyName === "width" || event.propertyName === "flex-basis") {
        syncIndicator(true);
      }
    });

    // 5. ② 折叠态原生 title 暂存（防与浮出菜单重叠）+ ④ 浮出式分组菜单（Body Portal）
    const isCollapsedRailMode = () => (
      document.documentElement.dataset.sidebarCollapsed === "true"
      && document.documentElement.dataset.sidebarMode !== "overlay"
      && document.documentElement.dataset.sidebarHidden !== "true"
    );

    const syncCollapsedNativeTitles = () => {
      const collapsed = isCollapsedRailMode();
      navEl.querySelectorAll("button[data-nav-page]").forEach((btn) => {
        if (collapsed) {
          if (btn.hasAttribute("title") && !btn.dataset.uxOrigTitle) {
            btn.dataset.uxOrigTitle = btn.getAttribute("title") || "";
          }
          btn.removeAttribute("title");
        } else if (btn.dataset.uxOrigTitle) {
          btn.setAttribute("title", btn.dataset.uxOrigTitle);
          delete btn.dataset.uxOrigTitle;
        }
      });
    };

    let flyoutEl = document.getElementById("uxSidebarFlyout");
    if (!flyoutEl) {
      flyoutEl = document.createElement("div");
      flyoutEl.id = "uxSidebarFlyout";
      flyoutEl.className = "ux-sidebar-flyout";
      flyoutEl.setAttribute("role", "menu");
      flyoutEl.hidden = true;
      document.body.appendChild(flyoutEl);
    }

    let flyoutCloseTimer = null;
    let flyoutTriggerBtn = null;

    const closeFlyout = () => {
      clearTimeout(flyoutCloseTimer);
      flyoutTriggerBtn = null;
      if (flyoutEl) {
        flyoutEl.classList.remove("is-open");
        flyoutEl.hidden = true;
      }
    };

    const scheduleCloseFlyout = () => {
      clearTimeout(flyoutCloseTimer);
      flyoutCloseTimer = setTimeout(closeFlyout, 150);
    };

    const openFlyoutForButton = (triggerBtn) => {
      if (!isCollapsedRailMode() || !triggerBtn) {
        closeFlyout();
        return;
      }
      clearTimeout(flyoutCloseTimer);
      flyoutTriggerBtn = triggerBtn;

      const groupEl = triggerBtn.closest(".ux-acc-group");
      const gid = groupEl?.dataset.accGroup || "";
      const groupEntry = groupNodes.get(gid);
      const groupBtns = groupEl
        ? Array.from(groupEl.querySelectorAll("button[data-nav-page]"))
        : [triggerBtn];

      flyoutEl.replaceChildren();
      if (groupEntry) {
        const titleEl = document.createElement("div");
        titleEl.className = "ux-flyout-head";
        titleEl.textContent = tr(groupEntry.def.zh);
        flyoutEl.appendChild(titleEl);
      }

      const listEl = document.createElement("div");
      listEl.className = "ux-flyout-list";
      groupBtns.forEach((origBtn) => {
        const itemBtn = document.createElement("button");
        itemBtn.type = "button";
        itemBtn.className = "ux-flyout-item";
        itemBtn.setAttribute("role", "menuitem");
        if (origBtn.classList.contains("is-active")) itemBtn.classList.add("is-active");
        if (origBtn === triggerBtn) itemBtn.classList.add("is-hovered-origin");

        const iconSvg = origBtn.querySelector("svg.nav-icon");
        if (iconSvg) {
          const iconClone = iconSvg.cloneNode(true);
          iconClone.classList.add("ux-flyout-icon");
          itemBtn.appendChild(iconClone);
        }
        const labelSpan = document.createElement("span");
        labelSpan.className = "ux-flyout-label";
        labelSpan.textContent = origBtn.querySelector(".nav-label")?.textContent?.trim()
          || origBtn.dataset.uxOrigTitle
          || origBtn.title
          || origBtn.dataset.navPage
          || "";
        itemBtn.appendChild(labelSpan);

        itemBtn.addEventListener("click", () => {
          closeFlyout();
          origBtn.click();
        });
        listEl.appendChild(itemBtn);
      });
      flyoutEl.appendChild(listEl);

      // 定位贴合侧栏右缘（留 6px 呼吸间隙，并做视口上下边界防溢出）
      flyoutEl.hidden = false;
      const r = triggerBtn.getBoundingClientRect();
      const sidebarRect = sidebar.getBoundingClientRect();
      const fh = flyoutEl.offsetHeight || 120;
      const fw = flyoutEl.offsetWidth || 180;
      const anchorRight = sidebarRect.right > 0 ? Math.min(r.right, sidebarRect.right) : r.right;
      const top = Math.min(window.innerHeight - fh - 8, Math.max(8, r.top - 6));
      const left = Math.min(window.innerWidth - fw - 8, anchorRight + 6);
      flyoutEl.style.top = `${Math.round(top)}px`;
      flyoutEl.style.left = `${Math.round(left)}px`;
      requestAnimationFrame(() => flyoutEl.classList.add("is-open"));
    };

    flyoutEl.addEventListener("mouseenter", () => clearTimeout(flyoutCloseTimer));
    flyoutEl.addEventListener("mouseleave", scheduleCloseFlyout);

    navEl.addEventListener("mouseover", (event) => {
      if (!isCollapsedRailMode()) return;
      const btn = event.target instanceof Element ? event.target.closest("button[data-nav-page]") : null;
      if (btn && btn !== flyoutTriggerBtn) {
        openFlyoutForButton(btn);
      } else if (btn) {
        clearTimeout(flyoutCloseTimer);
      }
    });
    navEl.addEventListener("mouseleave", () => {
      if (isCollapsedRailMode()) scheduleCloseFlyout();
    });
    navEl.addEventListener("focusin", (event) => {
      if (!isCollapsedRailMode()) return;
      const btn = event.target instanceof Element ? event.target.closest("button[data-nav-page]") : null;
      if (btn) openFlyoutForButton(btn);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && flyoutEl && !flyoutEl.hidden) {
        closeFlyout();
      }
    });

    // 监听侧栏折叠/模式/语言同步，刷新图标轨提示与分组文案
    if (typeof MutationObserver === "function") {
      const rootSidebarObserver = new MutationObserver(() => {
        syncCollapsedNativeTitles();
        if (!isCollapsedRailMode()) closeFlyout();
        scheduleIndicatorSync(true);
      });
      rootSidebarObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-sidebar-collapsed", "data-sidebar-mode", "data-sidebar-hidden", "lang"],
      });
    }

    const syncSidebarGroupLabels = () => {
      groupNodes.forEach(({ def, headerBtn, groupEl }) => {
        const titleNode = headerBtn.querySelector(".ux-acc-title");
        if (titleNode) titleNode.textContent = tr(def.zh);
        headerBtn.title = tr(groupEl.classList.contains("is-open") ? "收起分组" : "展开分组");
      });
      navEl.querySelectorAll(".ux-nav-drag-handle").forEach((handle) => {
        handle.title = tr("拖拽排序（Alt+↑/↓）");
      });
    };
    window.addEventListener("polar-lang-change", syncSidebarGroupLabels);

    // 6. ⑥ 拖拽排序（Pointer Events + 插入指示线 + Alt+↑/↓ 键盘微调 + 持久化）
    let dragState = null;

    const clearDropIndicators = () => {
      navEl.querySelectorAll(".ux-sortable-nav-item.drop-before, .ux-sortable-nav-item.drop-after").forEach((el) => {
        el.classList.remove("drop-before", "drop-after");
      });
    };

    const cleanupDrag = () => {
      if (!dragState) return;
      dragState.sourceBtn.classList.remove("is-dragging");
      if (dragState.ghostEl) dragState.ghostEl.remove();
      clearDropIndicators();
      document.body?.classList?.remove("is-ux-nav-dragging");
      window.removeEventListener("pointermove", onDragMove);
      window.removeEventListener("pointerup", onDragEnd);
      window.removeEventListener("pointercancel", onDragEnd);
      dragState = null;
    };

    const onDragMove = (event) => {
      if (!dragState) return;
      const dx = event.clientX - dragState.startX;
      const dy = event.clientY - dragState.startY;
      if (!dragState.active) {
        if (Math.hypot(dx, dy) < 5) return;
        dragState.active = true;
        dragState.sourceBtn.classList.add("is-dragging");
        document.body?.classList?.add("is-ux-nav-dragging");

        const ghost = document.createElement("div");
        ghost.className = "ux-nav-drag-ghost";
        ghost.textContent = dragState.sourceBtn.querySelector(".nav-label")?.textContent?.trim() || "";
        document.body.appendChild(ghost);
        dragState.ghostEl = ghost;
      }
      if (dragState.ghostEl) {
        dragState.ghostEl.style.transform = `translate3d(${Math.round(event.clientX + 12)}px, ${Math.round(event.clientY - 14)}px, 0)`;
      }

      clearDropIndicators();
      dragState.targetBtn = null;
      dragState.insertAfter = false;

      const hit = document.elementFromPoint(event.clientX, event.clientY);
      const targetBtn = hit instanceof Element ? hit.closest("#appSidebar .page-nav button[data-nav-page]") : null;
      if (!targetBtn || targetBtn === dragState.sourceBtn) return;

      const rect = targetBtn.getBoundingClientRect();
      const after = event.clientY > rect.top + rect.height / 2;
      targetBtn.classList.add(after ? "drop-after" : "drop-before");
      dragState.targetBtn = targetBtn;
      dragState.insertAfter = after;
    };

    const onDragEnd = () => {
      if (!dragState) return;
      const { active, sourceBtn, targetBtn, insertAfter } = dragState;
      cleanupDrag();
      if (!active) return;

      // 防止刚松手触发一次意外 click
      sourceBtn.dataset.uxSuppressClickUntil = String(Date.now() + 180);

      if (targetBtn && targetBtn.parentElement && targetBtn !== sourceBtn) {
        if (insertAfter) {
          targetBtn.parentElement.insertBefore(sourceBtn, targetBtn.nextSibling);
        } else {
          targetBtn.parentElement.insertBefore(sourceBtn, targetBtn);
        }
        persistNavOrder();
        syncIndicator(false);
      }
    };

    navEl.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || isCollapsedRailMode()) return;
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      const handle = target.closest(".ux-nav-drag-handle");
      if (!handle) return;
      const sourceBtn = handle.closest("button[data-nav-page]");
      if (!sourceBtn) return;
      event.preventDefault();
      dragState = {
        sourceBtn,
        startX: event.clientX,
        startY: event.clientY,
        active: false,
        ghostEl: null,
        targetBtn: null,
        insertAfter: false,
      };
      window.addEventListener("pointermove", onDragMove);
      window.addEventListener("pointerup", onDragEnd);
      window.addEventListener("pointercancel", onDragEnd);
    });

    navEl.addEventListener("click", (event) => {
      const btn = event.target instanceof Element ? event.target.closest("button[data-nav-page]") : null;
      if (!btn) return;
      const until = Number(btn.dataset.uxSuppressClickUntil || 0);
      if (until && Date.now() < until) {
        event.preventDefault();
        event.stopImmediatePropagation();
        delete btn.dataset.uxSuppressClickUntil;
      }
    }, true);

    // Alt + ↑ / ↓ 键盘排序微调（可访问性）
    navEl.addEventListener("keydown", (event) => {
      if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
      const btn = event.target instanceof Element ? event.target.closest("button[data-nav-page]") : null;
      if (!btn || !btn.parentElement) return;
      const siblings = Array.from(btn.parentElement.querySelectorAll(":scope > button[data-nav-page]"));
      const idx = siblings.indexOf(btn);
      if (idx < 0) return;
      const nextIdx = event.key === "ArrowUp" ? idx - 1 : idx + 1;
      if (nextIdx < 0 || nextIdx >= siblings.length) return;
      event.preventDefault();
      if (event.key === "ArrowUp") {
        btn.parentElement.insertBefore(btn, siblings[nextIdx]);
      } else {
        btn.parentElement.insertBefore(btn, siblings[nextIdx].nextSibling);
      }
      btn.focus();
      persistNavOrder();
      syncIndicator(false);
    });

    // 首次无过渡精确定位与状态同步
    syncCollapsedNativeTitles();
    syncSidebarGroupLabels();
    requestAnimationFrame(() => syncIndicator(true));
  }

  /**
   * 通用页面内部左右分栏纵向分隔条引擎（双端所有两栏页面自动接入）
   */
  const HORIZONTAL_SPLIT_SPECS = [
    { selector: ".model-page-layout", key: "model", side: "left", defaultSize: 280, minSize: 160, maxSize: 520 },
    { selector: ".curve-page-layout", key: "curves", side: "left", defaultSize: 280, minSize: 160, maxSize: 520 },
    { selector: ".fault-split-layout", key: "faults", side: "left", defaultSize: 280, minSize: 160, maxSize: 520 },
    { selector: ".mode-page-layout", key: "modes", side: "left", defaultSize: 280, minSize: 160, maxSize: 520 },
    { selector: ".runtime-page-layout", key: "runtime", side: "left", defaultSize: 280, minSize: 160, maxSize: 520 },
    { selector: ".measurement-page-layout", key: "measurements", side: "left", defaultSize: 280, minSize: 160, maxSize: 520 },
    { selector: ".renewable-page-layout", key: "renewable", side: "left", defaultSize: 340, minSize: 240, maxSize: 540 },
    { selector: ".renewable-trend-workspace", key: "renewable-trend", side: "left", defaultSize: 224, minSize: 150, maxSize: 380 },
    { selector: ".overview-main-grid", key: "overview-boundary", side: "right", defaultSize: 300, minSize: 190, maxSize: 480 },
    { selector: ".parameter-page-layout", key: "parameters", side: "right", defaultSize: 340, minSize: 210, maxSize: 520 },
  ];

  function resolveSplitStorageKey(container, spec) {
    const faultPanel = container.closest?.("[data-fault-panel]")?.getAttribute("data-fault-panel");
    if (faultPanel) return `${spec.key}:${faultPanel}`;
    const pageName = container.closest?.("[data-page]")?.getAttribute("data-page");
    return pageName ? `${pageName}:${spec.key}` : spec.key;
  }

  function bindGridHorizontalSplitter(container, spec) {
    if (!container || container.dataset.uxSplitBound === "true") return;
    const directChildren = Array.from(container.children || []).filter(
      (child) => !child.classList?.contains("ux-col-splitter"),
    );
    if (directChildren.length !== 2) return;
    const [leftPane, rightPane] = directChildren;
    const targetPane = spec.side === "left" ? leftPane : rightPane;
    container.dataset.uxSplitBound = "true";
    container.classList.add("ux-has-col-splitter", `is-side-${spec.side}`);
    targetPane.classList.add("ux-collapsible-pane");

    const storageKey = resolveSplitStorageKey(container, spec);
    const store = readHorizontalSplitStore();
    const saved = store[storageKey] || {};
    const HIDE_THRESHOLD = 72;
    let currentSize = Math.min(spec.maxSize, Math.max(spec.minSize, Number(saved.size) || spec.defaultSize));
    let isHidden = Boolean(saved.hidden);

    const { splitter, toggleBtn } = createColSplitterElement(spec.side, () => {
      isHidden = !isHidden;
      applyState(true);
    });

    function applyState(persist = false) {
      container.style.setProperty("--ux-split-size", `${Math.round(currentSize)}px`);
      container.classList.toggle("is-pane-hidden", isHidden);
      targetPane.setAttribute("aria-hidden", isHidden ? "true" : "false");
      updateSplitterToggleVisual(splitter, toggleBtn, spec.side, isHidden);
      if (persist) {
        writeHorizontalSplitEntry(storageKey, { size: Math.round(currentSize), hidden: isHidden });
      }
      setTimeout(dispatchLayoutResize, 60);
    }

    if (typeof container.insertBefore === "function") {
      container.insertBefore(splitter, rightPane);
    }
    applyState(false);

    splitter.addEventListener("dblclick", () => {
      isHidden = false;
      currentSize = spec.defaultSize;
      applyState(true);
    });

    splitter.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        isHidden = !isHidden;
        applyState(true);
      } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        const sign = spec.side === "left"
          ? (event.key === "ArrowRight" ? 1 : -1)
          : (event.key === "ArrowLeft" ? 1 : -1);
        isHidden = false;
        currentSize = Math.min(spec.maxSize, Math.max(spec.minSize, currentSize + sign * 20));
        applyState(true);
      }
    });

    splitter.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      if (event.target instanceof Element && event.target.closest(".ux-col-splitter-toggle")) return;
      event.preventDefault();
      const rect = container.getBoundingClientRect();
      const maxAllowed = Math.min(spec.maxSize, Math.max(spec.minSize, rect.width - 260));
      splitter.classList.add("is-dragging");
      document.body?.classList?.add("is-ux-col-resizing");
      try { splitter.setPointerCapture(event.pointerId); } catch (_e) {}

      const onMove = (moveEvent) => {
        const raw = spec.side === "left"
          ? (moveEvent.clientX - rect.left)
          : (rect.right - moveEvent.clientX);
        if (raw < HIDE_THRESHOLD) {
          isHidden = true;
          applyState(false);
        } else {
          isHidden = false;
          currentSize = Math.min(maxAllowed, Math.max(spec.minSize, raw));
          applyState(false);
        }
      };

      const onUp = () => {
        splitter.classList.remove("is-dragging");
        document.body?.classList?.remove("is-ux-col-resizing");
        splitter.removeEventListener("pointermove", onMove);
        splitter.removeEventListener("pointerup", onUp);
        splitter.removeEventListener("pointercancel", onUp);
        applyState(true);
      };

      splitter.addEventListener("pointermove", onMove);
      splitter.addEventListener("pointerup", onUp);
      splitter.addEventListener("pointercancel", onUp);
    });
  }

  function enhanceAllHorizontalSplitters() {
    for (const spec of HORIZONTAL_SPLIT_SPECS) {
      document.querySelectorAll(spec.selector).forEach((container) => {
        if (container.dataset.uxSplitBound !== "true") {
          bindGridHorizontalSplitter(container, spec);
        }
      });
    }
  }
  window.refreshUxSplitters = enhanceAllHorizontalSplitters;

  /**
   * 为所有 .table-filter-bar 自动注入轻量「清空筛选」按钮（仅在存在激活筛选时显示）
   */
  function filterBarHasActiveValue(bar) {
    const inputs = bar.querySelectorAll('input[type="search"], input[type="text"]');
    for (const input of inputs) {
      if (String(input.value || "").trim() !== "") return true;
    }
    const selects = bar.querySelectorAll("select");
    for (const sel of selects) {
      const firstVal = sel.options?.[0]?.value ?? "all";
      if (sel.value !== firstVal && sel.value !== "all" && sel.value !== "") return true;
    }
    const checkboxes = bar.querySelectorAll('input[type="checkbox"]');
    for (const box of checkboxes) {
      if (box.checked) return true;
    }
    return false;
  }

  function enhanceTableFilterClearButtons() {
    document.querySelectorAll(".table-filter-bar").forEach((bar) => {
      if (bar.dataset.uxClearFilterBound === "true") {
        const btn = bar.querySelector(".ux-clear-filter-btn");
        if (btn) btn.hidden = !filterBarHasActiveValue(bar);
        return;
      }
      bar.dataset.uxClearFilterBound = "true";
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "compact-action-btn ux-clear-filter-btn";
      clearBtn.textContent = tr("清空筛选");
      clearBtn.hidden = !filterBarHasActiveValue(bar);
      const syncVisibility = () => {
        clearBtn.hidden = !filterBarHasActiveValue(bar);
      };
      bar.addEventListener("input", syncVisibility);
      bar.addEventListener("change", syncVisibility);
      clearBtn.addEventListener("click", () => {
        bar.querySelectorAll('input[type="search"], input[type="text"]').forEach((input) => {
          if (input.value !== "") {
            input.value = "";
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });
        bar.querySelectorAll("select").forEach((sel) => {
          const resetVal = Array.from(sel.options || []).some((o) => o.value === "all")
            ? "all"
            : (sel.options?.[0]?.value ?? "");
          if (sel.value !== resetVal) {
            sel.value = resetVal;
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });
        bar.querySelectorAll('input[type="checkbox"]').forEach((box) => {
          if (box.checked) {
            box.checked = false;
            box.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });
        syncVisibility();
      });
      bar.appendChild(clearBtn);
    });
  }

  /**
   * 全局快捷键速查弹窗（按 ? 打开）
   */
  let shortcutsDialog = null;
  function openShortcutsHelpDialog() {
    if (!shortcutsDialog) {
      shortcutsDialog = document.createElement("dialog");
      shortcutsDialog.id = "uxShortcutsHelpDialog";
      shortcutsDialog.className = "ux-shortcuts-dialog";
      shortcutsDialog.addEventListener("click", (event) => {
        if (event.target === shortcutsDialog) shortcutsDialog.close();
      });
      document.body.appendChild(shortcutsDialog);
    }
    const rows = [
      ["Ctrl+K", tr("打开全局快捷命令面板")],
      ["Alt+1 ~ Alt+0", tr("快速切换左侧主页面")],
      ["?", tr("打开或关闭快捷键速查")],
      ["+ / -", tr("接线图放大 / 缩小")],
      ["0 / F", tr("接线图适应画布")],
      ["Esc", tr("关闭弹窗或取消当前操作")],
    ];
    shortcutsDialog.innerHTML = `
      <div class="ux-shortcuts-card">
        <div class="ux-shortcuts-head">
          <h3>${tr("快捷键速查")}</h3>
          <button type="button" class="compact-action-btn" data-close-shortcuts>${tr("关闭")}</button>
        </div>
        <dl class="ux-shortcuts-list">
          ${rows.map(([keys, desc]) => `<div><dt><kbd>${keys}</kbd></dt><dd>${desc}</dd></div>`).join("")}
        </dl>
      </div>
    `;
    shortcutsDialog.querySelector("[data-close-shortcuts]")?.addEventListener("click", () => shortcutsDialog.close());
    if (shortcutsDialog.open) shortcutsDialog.close();
    else if (typeof shortcutsDialog.showModal === "function") shortcutsDialog.showModal();
  }

  /* ==========================================================================
   * 2026-11-27 双端全维度交互、可视化与运行效率增强模块
   * 覆盖：14 风格色卡预览与日/夜快切、标签滚轮步进、通用 CSV/PNG 导出与曲线框选缩放、
   *       主页 KPI+Sparkline+进度条+卡片穿透、接线图快搜/Minimap/图例/热力/默认选中、
   *       顶栏越限 Top-3 摘要与实时性能可观测胶囊。
   * ========================================================================== */

  const UX_THEME_SWATCHES = Object.freeze({
    "minimalist-light": ["#f8fafc", "#ffffff", "#2563eb"],
    "arctic-frost": ["#f0f6fb", "#ffffff", "#0284c7"],
    "warm-paper": ["#f6f2e9", "#fffdf8", "#15803d"],
    "slate-daylight": ["#edf1f5", "#fafbfd", "#1d4ed8"],
    "bento-grid": ["#f5f5f7", "#ffffff", "#0071e3"],
    editorial: ["#faf9f6", "#ffffff", "#9f1239"],
    "precision-dark": ["#0b0f19", "#111827", "#38bdf8"],
    "ocean-slate": ["#071422", "#0d2036", "#38bdf8"],
    "nord-dark": ["#242933", "#2e3440", "#88c0d0"],
    "industrial-amber": ["#121110", "#1c1a18", "#f59e0b"],
    glassmorphism: ["#0f172a", "#1e293b", "#60a5fa"],
    "sci-fi-cyan": ["#040812", "#081121", "#00e5ff"],
    "sci-fi-purple": ["#090614", "#120c24", "#c084fc"],
    "sci-fi-matrix": ["#040d08", "#081810", "#00e676"],
  });

  const UX_THEME_GROUPS = Object.freeze([
    {
      labelKey: "theme.group.light",
      fallback: "浅色风格",
      ids: ["minimalist-light", "arctic-frost", "warm-paper", "slate-daylight", "bento-grid", "editorial"],
    },
    {
      labelKey: "theme.group.dark",
      fallback: "深色工程",
      ids: ["precision-dark", "ocean-slate", "nord-dark", "industrial-amber", "glassmorphism"],
    },
    {
      labelKey: "theme.group.scifi",
      fallback: "科幻战情",
      ids: ["sci-fi-cyan", "sci-fi-purple", "sci-fi-matrix"],
    },
  ]);

  const LAST_LIGHT_THEME_KEY = "polarLastLightTheme";
  const LAST_DARK_THEME_KEY = "polarLastDarkTheme";

  function rememberThemeByScheme(themeId) {
    const scheme = document.documentElement.dataset.colorScheme === "dark" ? "dark" : "light";
    try {
      localStorage.setItem(scheme === "dark" ? LAST_DARK_THEME_KEY : LAST_LIGHT_THEME_KEY, themeId);
    } catch (_e) {}
  }

  /**
   * 顶栏一键在最近使用的浅色/深色主题间切换
   */
  function toggleLightDarkTheme() {
    const isDark = document.documentElement.dataset.colorScheme === "dark";
    let target = isDark ? "minimalist-light" : "ocean-slate";
    try {
      const stored = localStorage.getItem(isDark ? LAST_LIGHT_THEME_KEY : LAST_DARK_THEME_KEY);
      if (stored && UX_THEME_SWATCHES[stored]) target = stored;
    } catch (_e) {}
    if (typeof applyUiTheme === "function") {
      applyUiTheme(target, { persist: true, notify: true, redraw: true });
    } else {
      const sel = document.getElementById("themeSelector");
      if (sel) {
        sel.value = target;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
    syncThemeQuickButtons();
    syncTopbarHubReadouts();
    renderDisplayHubSwatches(document.getElementById("uxDisplayHubSwatches"));
  }

  let themePopoverEl = null;

  function renderThemeSwatchDots(themeId) {
    const colors = UX_THEME_SWATCHES[themeId] || UX_THEME_SWATCHES["minimalist-light"];
    return `<span class="ux-theme-swatches">${colors
      .map((c) => `<span class="ux-theme-swatch-dot" style="background:${c}"></span>`)
      .join("")}</span>`;
  }

  function syncThemeQuickButtons() {
    const currentId = document.documentElement.dataset.theme || "minimalist-light";
    const isDark = document.documentElement.dataset.colorScheme === "dark";
    rememberThemeByScheme(currentId);
    const swatchBtn = document.getElementById("uxThemeSwatchBtn");
    if (swatchBtn) {
      swatchBtn.innerHTML = renderThemeSwatchDots(currentId);
    }
    const toggleBtn = document.getElementById("uxDayNightToggleBtn");
    if (toggleBtn) {
      toggleBtn.innerHTML = isDark
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
    }
    if (themePopoverEl && !themePopoverEl.hidden) {
      themePopoverEl.querySelectorAll(".ux-theme-card").forEach((card) => {
        card.classList.toggle("is-active", card.dataset.themeId === currentId);
      });
    }
  }

  function openOrToggleThemePopover(anchorBtn) {
    if (!themePopoverEl) {
      themePopoverEl = document.createElement("div");
      themePopoverEl.id = "uxThemeSwatchPopover";
      themePopoverEl.className = "ux-theme-popover";
      themePopoverEl.hidden = true;
      document.body.appendChild(themePopoverEl);
      document.addEventListener("click", (event) => {
        if (themePopoverEl.hidden) return;
        const target = event.target;
        if (target instanceof Node && (themePopoverEl.contains(target) || anchorBtn.contains(target))) return;
        themePopoverEl.hidden = true;
      });
      document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && themePopoverEl && !themePopoverEl.hidden) {
          themePopoverEl.hidden = true;
        }
      });
    }
    if (!themePopoverEl.hidden) {
      themePopoverEl.hidden = true;
      return;
    }
    const currentId = document.documentElement.dataset.theme || "minimalist-light";
    const groupsHtml = UX_THEME_GROUPS.map((g) => {
      const groupTitle = typeof t === "function" ? t(g.labelKey) : tr(g.fallback);
      const cardsHtml = g.ids
        .map((id) => {
          const name = typeof t === "function" ? t(`theme.${id}`) : id;
          const activeCls = id === currentId ? " is-active" : "";
          return `<button type="button" class="ux-theme-card${activeCls}" data-theme-id="${id}"><span>${name}</span>${renderThemeSwatchDots(id)}</button>`;
        })
        .join("");
      return `<div class="ux-theme-group-title">${groupTitle}</div><div class="ux-theme-grid">${cardsHtml}</div>`;
    }).join("");
    themePopoverEl.innerHTML = `
      <div class="ux-theme-popover-head">
        <strong>${tr("视觉风格预览")} (14)</strong>
        <button type="button" class="compact-action-btn" data-ux-theme-close>${tr("关闭")}</button>
      </div>
      ${groupsHtml}
    `;
    themePopoverEl.querySelector("[data-ux-theme-close]")?.addEventListener("click", () => {
      themePopoverEl.hidden = true;
    });
    themePopoverEl.querySelectorAll(".ux-theme-card").forEach((card) => {
      card.addEventListener("click", () => {
        const nextId = card.dataset.themeId;
        if (nextId && typeof applyUiTheme === "function") {
          applyUiTheme(nextId, { persist: true, notify: true, redraw: true });
        } else if (nextId) {
          const sel = document.getElementById("themeSelector");
          if (sel) {
            sel.value = nextId;
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          }
        }
        syncThemeQuickButtons();
        themePopoverEl.hidden = true;
      });
    });
    const rect = anchorBtn.getBoundingClientRect();
    themePopoverEl.hidden = false;
    const popWidth = themePopoverEl.offsetWidth || 420;
    const left = Math.max(8, Math.min(window.innerWidth - popWidth - 8, rect.right - popWidth));
    themePopoverEl.style.top = `${Math.round(rect.bottom + 6)}px`;
    themePopoverEl.style.left = `${Math.round(left)}px`;
  }

  function enhanceTopbarThemeQuickControls() {
    const switcher = document.querySelector(".theme-switcher");
    if (!switcher || document.getElementById("uxThemeSwatchBtn")) return;
    const swatchBtn = document.createElement("button");
    swatchBtn.id = "uxThemeSwatchBtn";
    swatchBtn.type = "button";
    swatchBtn.className = "ux-theme-quick-btn";
    swatchBtn.title = tr("风格色卡");
    swatchBtn.setAttribute("aria-label", tr("风格色卡"));
    swatchBtn.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      openOrToggleThemePopover(swatchBtn);
    });

    const toggleBtn = document.createElement("button");
    toggleBtn.id = "uxDayNightToggleBtn";
    toggleBtn.type = "button";
    toggleBtn.className = "ux-theme-quick-btn";
    toggleBtn.title = tr("切换日/夜风格");
    toggleBtn.setAttribute("aria-label", tr("切换日/夜风格"));
    toggleBtn.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      toggleLightDarkTheme();
    });

    switcher.parentElement?.insertBefore(swatchBtn, switcher);
    switcher.parentElement?.insertBefore(toggleBtn, swatchBtn);
    const themeSel = document.getElementById("themeSelector");
    themeSel?.addEventListener("change", () => setTimeout(syncThemeQuickButtons, 0));
    syncThemeQuickButtons();
    syncTopbarHubReadouts();
    renderDisplayHubSwatches(document.getElementById("uxDisplayHubSwatches"));
  }

  /**
   * 2. .model-param-tabs 鼠标滚轮横滚 + 左右紧凑步进按钮 + 激活项自动居中
   */
  function enhanceHorizontalTabsScroll() {
    const modelParamWrap = document.getElementById("modelParamTable");
    if (modelParamWrap && modelParamWrap.dataset.uxTabsObserverBound !== "true" && typeof MutationObserver === "function") {
      modelParamWrap.dataset.uxTabsObserverBound = "true";
      let tabsSyncRaf = 0;
      const tabsObserver = new MutationObserver(() => {
        if (tabsSyncRaf) return;
        tabsSyncRaf = requestAnimationFrame(() => {
          tabsSyncRaf = 0;
          enhanceHorizontalTabsScroll();
        });
      });
      tabsObserver.observe(modelParamWrap, { childList: true, subtree: true });
    }
    document.querySelectorAll(".model-param-tabs").forEach((tabs) => {
      if (tabs.dataset.uxWheelScrollBound === "true") return;
      tabs.dataset.uxWheelScrollBound = "true";
      const parent = tabs.parentElement;
      if (!parent) return;
      const shell = document.createElement("div");
      shell.className = "ux-tabs-scroll-shell";
      const leftBtn = document.createElement("button");
      leftBtn.type = "button";
      leftBtn.className = "ux-tabs-step-btn";
      leftBtn.textContent = "‹";
      leftBtn.title = tr("向左滚动分类标签");
      leftBtn.setAttribute("aria-label", tr("向左滚动分类标签"));
      const rightBtn = document.createElement("button");
      rightBtn.type = "button";
      rightBtn.className = "ux-tabs-step-btn";
      rightBtn.textContent = "›";
      rightBtn.title = tr("向右滚动分类标签");
      rightBtn.setAttribute("aria-label", tr("向右滚动分类标签"));

      parent.insertBefore(shell, tabs);
      shell.append(leftBtn, tabs, rightBtn);

      const syncStepButtons = () => {
        const overflow = tabs.scrollWidth > tabs.clientWidth + 4;
        leftBtn.hidden = !overflow;
        rightBtn.hidden = !overflow;
        if (overflow) {
          leftBtn.disabled = tabs.scrollLeft <= 2;
          rightBtn.disabled = tabs.scrollLeft + tabs.clientWidth >= tabs.scrollWidth - 2;
        }
      };

      tabs.addEventListener(
        "wheel",
        (event) => {
          if (tabs.scrollWidth <= tabs.clientWidth + 2) return;
          const delta = Math.abs(event.deltaY) >= Math.abs(event.deltaX) ? event.deltaY : event.deltaX;
          if (!delta) return;
          event.preventDefault();
          tabs.scrollLeft += delta * 1.15;
          syncStepButtons();
        },
        { passive: false },
      );

      leftBtn.addEventListener("click", () => {
        tabs.scrollBy({ left: -240, behavior: "smooth" });
        setTimeout(syncStepButtons, 220);
      });
      rightBtn.addEventListener("click", () => {
        tabs.scrollBy({ left: 240, behavior: "smooth" });
        setTimeout(syncStepButtons, 220);
      });
      tabs.addEventListener("scroll", syncStepButtons, { passive: true });
      tabs.addEventListener("click", (event) => {
        const tabBtn = event.target instanceof Element ? event.target.closest("button") : null;
        if (tabBtn && typeof tabBtn.scrollIntoView === "function") {
          setTimeout(() => {
            tabBtn.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
            syncStepButtons();
          }, 30);
        }
      });
      if (typeof ResizeObserver === "function") {
        new ResizeObserver(syncStepButtons).observe(tabs);
      }
      if (typeof MutationObserver === "function") {
        new MutationObserver(syncStepButtons).observe(tabs, { childList: true });
      }
      syncStepButtons();
    });
  }

  /**
   * 3. 通用表格导出 CSV（覆盖模型参数、控制指令、运行日志及 IEC104 四遥点表）
   */
  function csvCellEscape(value) {
    const str = String(value ?? "").replace(/\r?\n/g, " ").trim();
    return /[",]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
  }

  function triggerBlobDownload(filename, blob) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function exportTableElementToCsv(table, prefix = "export") {
    if (!table) return false;
    const rows = [];
    const headerCells = Array.from(table.querySelectorAll("thead tr:last-child th"));
    const keepIndexes = [];
    const headerRow = [];
    headerCells.forEach((th, idx) => {
      if (th.hidden || th.style.display === "none") return;
      const label = (th.textContent || "").replace(/[▲▼]/g, "").trim();
      if (label === "操作" || label === "Actions" || label === "Действия") return;
      keepIndexes.push(idx);
      headerRow.push(csvCellEscape(label));
    });
    if (headerRow.length) rows.push(headerRow.join(","));

    const bodyRows = Array.from(table.querySelectorAll("tbody tr")).filter(
      (trEl) => !trEl.hidden && trEl.style.display !== "none" && !trEl.classList.contains("virtual-spacer-row"),
    );
    for (const trEl of bodyRows) {
      const cells = Array.from(trEl.children);
      if (!cells.length || (cells.length === 1 && cells[0].colSpan > 1)) continue;
      const out = (keepIndexes.length ? keepIndexes : cells.map((_, i) => i)).map((idx) => {
        const cell = cells[idx];
        if (!cell) return "";
        const field = cell.querySelector("input, select");
        if (field) {
          if (field.tagName === "SELECT") {
            return csvCellEscape(field.options?.[field.selectedIndex]?.text || field.value);
          }
          if (field.type === "checkbox") return field.checked ? "1" : "0";
          return csvCellEscape(field.value);
        }
        return csvCellEscape(cell.textContent || "");
      });
      rows.push(out.join(","));
    }
    if (rows.length <= 1) {
      if (typeof showUiToast === "function") showUiToast(tr("无数据可导出"), "warn", 1800);
      return false;
    }
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const csvText = `\uFEFF${rows.join("\r\n")}`;
    triggerBlobDownload(`${prefix}-${ts}.csv`, new Blob([csvText], { type: "text/csv;charset=utf-8;" }));
    if (typeof showUiToast === "function") showUiToast(`${tr("已导出 CSV")} (${rows.length - 1})`, "ok", 1800);
    return true;
  }

  function enhanceGenericTableCsvExports() {
    const targets = [
      { page: "model", panelSel: ".model-param-panel", tableSel: "table", prefix: "model-params" },
      { page: "runtime", panelSel: ".panel", tableSel: "table", prefix: "runtime-commands" },
      { page: "commands", panelSel: ".panel", tableSel: "table", prefix: "trainee-commands" },
      { page: "logs", panelSel: ".panel", tableSel: "table", prefix: "runtime-logs" },
      { page: "history", panelSel: ".panel", tableSel: "table", prefix: "trainee-logs" },
      { page: "scada104", panelSel: ".scada104-card, .panel", tableSel: "#scada104PointsTable, table", prefix: "iec104-points" },
    ];
    for (const cfg of targets) {
      const section = document.querySelector(`.page-section[data-page="${cfg.page}"]`);
      if (!section) continue;
      section.querySelectorAll(cfg.panelSel).forEach((panel) => {
        const table = panel.querySelector(cfg.tableSel);
        const actions = panel.querySelector(".panel-actions, .table-filter-bar, .card-actions");
        if (!table || !actions || actions.querySelector(".ux-generic-csv-btn")) return;
        // 避免与已有 CSV 导出按钮重复
        if (actions.querySelector('[id*="Csv"], [id*="csv"]')) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "compact-action-btn ux-generic-csv-btn";
        btn.textContent = tr("导出 CSV");
        btn.addEventListener("click", () => {
          const liveTable = panel.querySelector(cfg.tableSel) || table;
          exportTableElementToCsv(liveTable, cfg.prefix);
        });
        actions.appendChild(btn);
      });
    }
  }

  /**
   * 4. 曲线图画布：导出高清 PNG + 导出 CSV + Shift 框选/Ctrl 滚轮局部缩放与双击复原
   */
  function exportCanvasToPng(canvas, prefix = "curve") {
    if (!canvas || !canvas.width || !canvas.height) {
      if (typeof showUiToast === "function") showUiToast(tr("无数据可导出"), "warn", 1800);
      return false;
    }
    const out = document.createElement("canvas");
    out.width = canvas.width;
    out.height = canvas.height;
    const ctx = out.getContext("2d");
    if (!ctx) return false;
    const palette = typeof chartThemePalette === "function" ? chartThemePalette() : null;
    ctx.fillStyle = palette?.bg || getComputedStyle(document.documentElement).getPropertyValue("--surface") || "#ffffff";
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(canvas, 0, 0);
    const dataUrl = out.toDataURL("image/png");
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = `${prefix}-${ts}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    if (typeof showUiToast === "function") showUiToast(tr("已导出 PNG"), "ok", 1800);
    return true;
  }

  function exportVisibleChartPng() {
    const activePage = document.querySelector(".page-section.is-active") || document;
    const canvas = Array.from(activePage.querySelectorAll("canvas")).find(
      (c) => !c.classList.contains("ux-overview-sparkline") && !c.classList.contains("ux-diagram-minimap-canvas") && c.offsetWidth > 120,
    );
    return exportCanvasToPng(canvas, canvas?.id || "chart");
  }

  function exportCurveSeriesCsv(canvasId) {
    if (typeof state === "undefined" || !state) return false;
    const rows = [];
    if ((canvasId === "curveChart" || canvasId === "curveEditorChart") && state.curveSeries) {
      const keys = Array.isArray(state.selectedCurveKeys) && state.selectedCurveKeys.length
        ? state.selectedCurveKeys
        : Object.keys(state.curveSeries).slice(0, 4);
      const lists = keys.map((k) => (Array.isArray(state.curveSeries[k]) ? state.curveSeries[k] : []));
      const maxLen = Math.max(0, ...lists.map((a) => a.length));
      if (!maxLen) return false;
      rows.push(["index", ...keys.map(csvCellEscape)].join(","));
      for (let i = 0; i < maxLen; i += 1) {
        rows.push([i, ...lists.map((arr) => (arr[i] ?? ""))].join(","));
      }
    } else if (canvasId === "curveDisplayChart" && typeof curveDisplaySeriesMap === "function") {
      const map = curveDisplaySeriesMap() || {};
      const keys = Array.isArray(state.selectedCurveDisplayKeys) && state.selectedCurveDisplayKeys.length
        ? state.selectedCurveDisplayKeys
        : Object.keys(map).slice(0, 4);
      const lists = keys.map((k) => (Array.isArray(map[k]) ? map[k] : []));
      const maxLen = Math.max(0, ...lists.map((a) => a.length));
      if (!maxLen) return false;
      rows.push(["index", ...keys.map(csvCellEscape)].join(","));
      for (let i = 0; i < maxLen; i += 1) {
        rows.push([i, ...lists.map((arr) => (arr[i]?.value ?? arr[i] ?? ""))].join(","));
      }
    } else if ((canvasId === "runtimeTraceChart" || canvasId === "commandTraceChart") && Array.isArray(state.runtimeTraceHistory || state.commandTraceHistory)) {
      const h = Array.isArray(state.runtimeTraceHistory) ? state.runtimeTraceHistory : (state.commandTraceHistory || []);
      if (!h.length) return false;
      rows.push("time,value");
      h.forEach((pt) => rows.push(`${csvCellEscape(pt.label || pt.sim_time || pt.t || "")},${pt.value ?? ""}`));
    } else if (canvasId === "measurementTraceChart" && Array.isArray(state.measurementTraceHistory)) {
      const h = state.measurementTraceHistory;
      if (!h.length) return false;
      rows.push("time,meas,truth");
      h.forEach((pt) => rows.push(`${csvCellEscape(pt.label || pt.sim_time || pt.t || "")},${pt.meas ?? pt.value ?? ""},${pt.truth ?? ""}`));
    } else {
      return false;
    }
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    triggerBlobDownload(`${canvasId}-${ts}.csv`, new Blob([`\uFEFF${rows.join("\r\n")}`], { type: "text/csv;charset=utf-8;" }));
    if (typeof showUiToast === "function") showUiToast(`${tr("已导出 CSV")} (${rows.length - 1})`, "ok", 1800);
    return true;
  }

  function enhanceCurveCanvases() {
    const canvasIds = [
      "curveEditorChart",
      "curveChart",
      "curveDisplayChart",
      "runtimeTraceChart",
      "commandTraceChart",
      "measurementTraceChart",
      "renewableTrendChart",
    ];
    canvasIds.forEach((id) => {
      const canvas = document.getElementById(id);
      const host = canvas?.parentElement;
      if (!canvas || !host || host.dataset.uxChartToolsBound === "true") return;
      host.dataset.uxChartToolsBound = "true";
      host.classList.add("ux-chart-stage-host");
      host.style.overflow = "hidden";

      const tools = document.createElement("div");
      tools.className = "ux-chart-tools";
      tools.innerHTML = `
        <button type="button" class="compact-action-btn" data-ux-chart-act="reset" hidden title="${tr("重置缩放")}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg></button>
        <button type="button" class="compact-action-btn" data-ux-chart-act="csv" title="${tr("导出 CSV")}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg><span>CSV</span></button>
        <button type="button" class="compact-action-btn" data-ux-chart-act="png" title="${tr("导出 PNG")}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.5"/><path d="m21 15-5-5-6 6"/></svg><span>PNG</span></button>
      `;
      const zoomBadge = document.createElement("div");
      zoomBadge.className = "ux-chart-zoom-stats";
      zoomBadge.hidden = true;

      // 优先将导出/重置工具条流式嵌入所属面板的标题控制栏末尾，彻底杜绝遮挡图例或曲线
      const panel = host.closest(".renewable-trend-panel, .panel, section");
      const inlineSlot = panel?.querySelector(
        ".renewable-trend-head-meta, .panel-head .panel-actions, .curve-toolbar, .panel-head",
      );
      if (inlineSlot && !inlineSlot.querySelector(".ux-chart-tools")) {
        tools.classList.add("is-inline");
        inlineSlot.appendChild(tools);
      } else {
        host.appendChild(tools);
      }
      host.appendChild(zoomBadge);

      // 若容器内包含水平图例条，绑定滚轮横向滚动提升浏览效率
      const legendBar = host.querySelector(".renewable-trend-inline-legend");
      if (legendBar && legendBar.dataset.uxWheelBound !== "true") {
        legendBar.dataset.uxWheelBound = "true";
        legendBar.addEventListener(
          "wheel",
          (ev) => {
            if (legendBar.scrollWidth <= legendBar.clientWidth + 2) return;
            if (Math.abs(ev.deltaY) >= Math.abs(ev.deltaX)) {
              ev.preventDefault();
              legendBar.scrollLeft += ev.deltaY;
            }
          },
          { passive: false },
        );
      }

      let zoomStart = 0;
      let zoomEnd = 1;
      let brushEl = null;
      let brushOriginX = 0;

      const resetBtn = tools.querySelector('[data-ux-chart-act="reset"]');
      const applyCanvasZoom = (s, e) => {
        zoomStart = Math.max(0, Math.min(0.95, s));
        zoomEnd = Math.max(zoomStart + 0.05, Math.min(1, e));
        const span = zoomEnd - zoomStart;
        const zoomed = span < 0.99;
        if (!zoomed) {
          canvas.style.transform = "";
          canvas.style.transformOrigin = "";
          if (resetBtn) resetBtn.hidden = true;
          zoomBadge.hidden = true;
          return;
        }
        const scaleX = Math.min(12, 1 / span);
        const shiftPct = -(zoomStart * 100);
        canvas.style.transformOrigin = "0 50%";
        canvas.style.transform = `scaleX(${scaleX.toFixed(3)}) translateX(${shiftPct.toFixed(2)}%)`;
        if (resetBtn) resetBtn.hidden = false;
        zoomBadge.hidden = false;
        zoomBadge.textContent = `${tr("缩放区间")} ${(zoomStart * 100).toFixed(0)}%–${(zoomEnd * 100).toFixed(0)}% (${scaleX.toFixed(1)}x)`;
      };

      tools.addEventListener("click", (event) => {
        const btn = event.target instanceof Element ? event.target.closest("[data-ux-chart-act]") : null;
        if (!btn) return;
        const act = btn.dataset.uxChartAct;
        if (act === "png") exportCanvasToPng(canvas, id);
        else if (act === "csv") {
          if (!exportCurveSeriesCsv(id) && typeof showUiToast === "function") {
            showUiToast(tr("无数据可导出"), "warn", 1800);
          }
        } else if (act === "reset") {
          applyCanvasZoom(0, 1);
        }
      });

      // Shift + 左键拖拽框选局部放大，不干扰教员端原曲线拖拽编辑
      host.addEventListener(
        "pointerdown",
        (event) => {
          if (!event.shiftKey || event.button !== 0) return;
          const rect = host.getBoundingClientRect();
          if (rect.width <= 10) return;
          event.preventDefault();
          event.stopPropagation();
          brushOriginX = Math.max(0, Math.min(rect.width, event.clientX - rect.left));
          brushEl = document.createElement("div");
          brushEl.className = "ux-chart-brush";
          brushEl.style.left = `${brushOriginX}px`;
          brushEl.style.width = "0px";
          host.appendChild(brushEl);

          const onMove = (ev) => {
            if (!brushEl) return;
            const curX = Math.max(0, Math.min(rect.width, ev.clientX - rect.left));
            const left = Math.min(brushOriginX, curX);
            const width = Math.abs(curX - brushOriginX);
            brushEl.style.left = `${left}px`;
            brushEl.style.width = `${width}px`;
          };
          const onUp = (ev) => {
            window.removeEventListener("pointermove", onMove);
            window.removeEventListener("pointerup", onUp);
            if (!brushEl) return;
            const curX = Math.max(0, Math.min(rect.width, ev.clientX - rect.left));
            const left = Math.min(brushOriginX, curX);
            const right = Math.max(brushOriginX, curX);
            brushEl.remove();
            brushEl = null;
            if (right - left >= 16) {
              const curSpan = zoomEnd - zoomStart;
              const nextS = zoomStart + (left / rect.width) * curSpan;
              const nextE = zoomStart + (right / rect.width) * curSpan;
              applyCanvasZoom(nextS, nextE);
            }
          };
          window.addEventListener("pointermove", onMove);
          window.addEventListener("pointerup", onUp);
        },
        true,
      );

      // Ctrl + 滚轮缩放，双击重置
      host.addEventListener(
        "wheel",
        (event) => {
          if (!event.ctrlKey) return;
          event.preventDefault();
          const rect = host.getBoundingClientRect();
          const ratio = rect.width > 0 ? Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) : 0.5;
          const curSpan = zoomEnd - zoomStart;
          const factor = event.deltaY < 0 ? 0.72 : 1.38;
          const nextSpan = Math.max(0.08, Math.min(1, curSpan * factor));
          const anchor = zoomStart + ratio * curSpan;
          let nextS = anchor - ratio * nextSpan;
          let nextE = nextS + nextSpan;
          if (nextS < 0) {
            nextE -= nextS;
            nextS = 0;
          }
          if (nextE > 1) {
            nextS = Math.max(0, nextS - (nextE - 1));
            nextE = 1;
          }
          applyCanvasZoom(nextS, nextE);
        },
        { passive: false },
      );

      host.addEventListener("dblclick", () => {
        if (zoomEnd - zoomStart < 0.99) applyCanvasZoom(0, 1);
      });
      canvas.title = canvas.title || tr("Shift+框选放大 / 双击重置");
    });
  }

  /**
   * 5. 主页 Overview：紧凑微电网实时 KPI + 近 60 步 Sparkline + 能量流卡片微型进度条 + 点击穿透
   */
  const overviewSparkHistory = [];
  const OVERVIEW_SPARK_MAX = 60;
  let lastOverviewSig = "";

  function escapeUxHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  const OVERVIEW_GROUP_PENETRATION_MAP = Object.freeze({
    dcWind: "DCWindGen",
    acWind: "ACWindGen",
    dcSolar: "DCPVGen",
    acSolar: "ACPVGen",
    dcStorage: "DCStorageGen",
    acStorage: "ACStorageGen",
    dcGridFollowingStorage: "DCStorageGen",
    acGridFollowingStorage: "ACStorageGen",
    dcGridFormingStorage: "DCStorageGen",
    acGridFormingStorage: "ACStorageGen",
    dcLoad: "DCLoad",
    acLoad: "ACLoad",
    diesel: "ACDieselGen",
    electrolyzer: "ACE2Hydro",
    fuelCell: "Hydro2DcE",
    hydrogenStorage: "HydroStorage",
  });

  function ensureOverviewLiveEnhancements() {
    const energyPanel = document.querySelector('.page-section[data-page="overview"] .overview-energy-panel');
    if (!energyPanel) return;
    if (!energyPanel.querySelector(".ux-overview-live-strip")) {
      const strip = document.createElement("div");
      strip.className = "ux-overview-live-strip";
      strip.innerHTML = `
        <div class="ux-overview-kpi-group">
          <div class="ux-overview-kpi"><span data-ux-zh="绿电占比"></span><strong id="uxKpiGreenShare">--</strong></div>
          <div class="ux-overview-kpi"><span data-ux-zh="总发电"></span><strong id="uxKpiTotalGen">--</strong></div>
          <div class="ux-overview-kpi"><span data-ux-zh="总负荷"></span><strong id="uxKpiTotalLoad">--</strong></div>
          <div class="ux-overview-kpi"><span data-ux-zh="母线电压"></span><strong id="uxKpiBusVoltage">--</strong></div>
          <div class="ux-overview-kpi"><span data-ux-zh="综合 SOC"></span><strong id="uxKpiAvgSoc">--</strong></div>
          <div class="ux-overview-kpi"><span data-ux-zh="储氢余量"></span><strong id="uxKpiHydrogen">--</strong></div>
        </div>
        <div class="ux-overview-sparkline-wrap">
          <span class="ux-overview-sparkline-legend">
            <span><i class="ux-spark-dot" style="background:var(--green)"></i><em data-ux-zh="绿电出力" style="font-style:normal"></em></span>
            <span><i class="ux-spark-dot" style="background:var(--teal)"></i><em data-ux-zh="净负荷" style="font-style:normal"></em></span>
          </span>
          <canvas id="uxOverviewSparkline" class="ux-overview-sparkline" width="264" height="48"></canvas>
        </div>
      `;
      energyPanel.prepend(strip);
      syncDynamicUxI18n(strip);
    }

    // 为能量流卡片挂载底部微型进度条与点击穿透事件
    energyPanel.querySelectorAll("[data-overview-group]").forEach((groupEl) => {
      const groupKey = groupEl.dataset.overviewGroup || "";
      const card = groupEl.querySelector(".energy-device-card");
      if (!card) return;
      if (!card.querySelector(".ux-energy-meter")) {
        const meter = document.createElement("div");
        meter.className = "ux-energy-meter";
        meter.innerHTML = '<div class="ux-energy-meter-fill"></div>';
        card.appendChild(meter);
      }
      if (card.dataset.uxPenetrationBound !== "true" && OVERVIEW_GROUP_PENETRATION_MAP[groupKey]) {
        card.dataset.uxPenetrationBound = "true";
        card.classList.add("ux-card-clickable");
        card.title = tr("点击查看同类量测（Alt+点击查看控制）");
        card.addEventListener("click", (event) => {
          const targetKeyword = OVERVIEW_GROUP_PENETRATION_MAP[groupKey];
          if (event.altKey) jumpToDeviceCommands(targetKeyword);
          else jumpToDeviceMeasurements(targetKeyword);
        });
      }
    });
  }

  function extractLiveOverviewMetrics() {
    const snap = typeof state !== "undefined" ? (state.snapshot || state.localSnapshot || null) : null;
    const overviewSection = document.querySelector('.page-section[data-page="overview"]');

    let renewableKw = 0;
    let dieselKw = 0;
    let loadKw = 0;
    let minPu = Infinity;
    let maxPu = -Infinity;
    const socList = [];
    const h2List = [];
    const violations = [];

    // 1. 优先从页面已由核心业务模块精准聚合的能量流卡片读取发电 / 负荷 / 储能 SOC / 储氢余量，保证与下方卡片 100% 一致
    if (overviewSection) {
      const readGroupPower = (key) => {
        const el = overviewSection.querySelector(`[data-overview-group="${key}"]`);
        if (!el || el.hidden) return 0;
        const val = parseNumericReading(el.querySelector("[data-overview-power]")?.textContent);
        return Number.isFinite(val) ? val : 0;
      };
      const dcWind = Math.max(0, readGroupPower("dcWind"));
      const acWind = Math.max(0, readGroupPower("acWind"));
      const dcSolar = Math.max(0, readGroupPower("dcSolar"));
      const acSolar = Math.max(0, readGroupPower("acSolar"));
      renewableKw = dcWind + acWind + dcSolar + acSolar;
      dieselKw = Math.max(0, readGroupPower("diesel"));
      const dcLoad = Math.abs(readGroupPower("dcLoad"));
      const acLoad = Math.abs(readGroupPower("acLoad"));
      const elecLoad = Math.max(0, readGroupPower("electrolyzer"));
      loadKw = dcLoad + acLoad + elecLoad;

      ["dcStorage", "acStorage", "dcGridFollowingStorage", "acGridFollowingStorage", "dcGridFormingStorage", "acGridFormingStorage"].forEach((key) => {
        const el = overviewSection.querySelector(`[data-overview-group="${key}"]`);
        if (!el || el.hidden) return;
        const txt = `${el.querySelector("[data-overview-soc]")?.textContent || ""} ${el.querySelector("[data-overview-meta]")?.textContent || ""}`;
        const m = txt.match(/SOC\s*(\d+(?:\.\d+)?)\s*%/i);
        if (m) socList.push(Number(m[1]));
      });

      const h2El = overviewSection.querySelector('[data-overview-group="hydrogenStorage"]');
      if (h2El && !h2El.hidden) {
        const socVal = parseNumericReading(h2El.querySelector("[data-overview-soc]")?.textContent);
        const presVal = parseNumericReading(h2El.querySelector("[data-overview-gas-pressure]")?.textContent);
        if (Number.isFinite(socVal)) h2List.push(socVal);
        else if (Number.isFinite(presVal)) h2List.push(presVal);
      }
    }

    // 2. 从真实快照 measurements.scada / definitions 或数组提取母线电压极值（p.u.）与越限节点列表
    if (snap) {
      let measRows = [];
      if (Array.isArray(snap.measurements)) {
        measRows = snap.measurements;
      } else if (Array.isArray(snap.measurements?.scada)) {
        measRows = snap.measurements.scada;
      } else if (Array.isArray(snap.measurements?.real)) {
        measRows = snap.measurements.real;
      } else if (Array.isArray(snap.scada_measurements)) {
        measRows = snap.scada_measurements;
      }
      const measDefs = Array.isArray(snap.measurements?.definitions) ? snap.measurements.definitions : null;
      for (let i = 0; i < measRows.length; i += 1) {
        const rawRow = measRows[i];
        const defRow = measDefs ? measDefs[i] : null;
        const row = (rawRow && typeof rawRow === "object") ? rawRow : (defRow ? { ...defRow, value: rawRow } : null);
        if (!row || typeof row !== "object") continue;
        const mKey = String(row.key || row.meas_type || row.field || defRow?.meas_type || row.name || "").toLowerCase();
        const devName = String(row.dev_name || defRow?.dev_name || row.device || row.name || "");
        const devType = String(row.dev_type || defRow?.dev_type || row.type || "");
        const val = Number(row.value ?? row.meas ?? row.val ?? row.v);
        if (!Number.isFinite(val)) continue;
        if ((/(?:^|_)(?:v_pu|u_pu|vm_pu|voltage_pu|u_mag)(?:$|_)/.test(mKey) || (/node/i.test(devType) && /(?:^|\.)v$|u_pu|v_pu/.test(mKey))) && val > 0.1 && val < 2.5) {
          if (val < minPu) minPu = val;
          if (val > maxPu) maxPu = val;
          if (val < 0.93 || val > 1.07) {
            violations.push({ name: devName || devType, score: Math.abs(val - 1), text: `${val.toFixed(3)} p.u.` });
          }
        }
        if (/loading|load_ratio/.test(mKey)) {
          const pct = val <= 2 ? val * 100 : val;
          if (pct >= 85) {
            violations.push({ name: devName || devType, score: pct / 100, text: `${pct.toFixed(0)}%` });
          }
        }
      }

      // 兼容结构化设备数组
      const devices = Array.isArray(snap.devices) ? snap.devices : [];
      for (let i = 0; i < devices.length; i += 1) {
        const d = devices[i];
        if (!d || typeof d !== "object") continue;
        const type = String(d.dev_type || d.type || "");
        const name = String(d.name || d.dev_name || "");
        const m = d.measurements || d.meas || d.state || d;
        const vpu = Number(m.v_pu ?? m.u_pu ?? m.vm_pu ?? d.v_pu);
        if (Number.isFinite(vpu) && vpu > 0.1 && vpu < 2.5) {
          if (vpu < minPu) minPu = vpu;
          if (vpu > maxPu) maxPu = vpu;
          if (vpu < 0.93 || vpu > 1.07) {
            violations.push({ name: name || type, score: Math.abs(vpu - 1), text: `${vpu.toFixed(3)} p.u.` });
          }
        }
      }
    }

    const totalGen = renewableKw + dieselKw;
    const greenShare = loadKw > 1e-4
      ? Math.max(0, Math.min(100, ((loadKw - dieselKw) / loadKw) * 100))
      : (totalGen > 1e-4 ? Math.min(100, (renewableKw / totalGen) * 100) : null);
    const avgSoc = socList.length ? socList.reduce((a, b) => a + b, 0) / socList.length : null;
    const avgH2 = h2List.length ? h2List.reduce((a, b) => a + b, 0) / h2List.length : null;
    violations.sort((a, b) => b.score - a.score);
    return {
      step: snap?.clock?.step_count ?? snap?.step_count ?? snap?.sim_time ?? document.getElementById("simTime")?.textContent ?? "",
      renewableKw,
      totalGen,
      loadKw,
      greenShare,
      minPu: Number.isFinite(minPu) ? minPu : null,
      maxPu: Number.isFinite(maxPu) ? maxPu : null,
      avgSoc,
      avgH2,
      violations: violations.slice(0, 3),
    };
  }

  function parseNumericReading(textVal) {
    const m = String(textVal || "").match(/-?\d+(?:\.\d+)?/);
    return m ? Number(m[0]) : NaN;
  }

  function drawOverviewSparkline() {
    const canvas = document.getElementById("uxOverviewSparkline");
    if (!canvas || !overviewSparkHistory.length) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    const styles = getComputedStyle(document.documentElement);
    const greenColor = styles.getPropertyValue("--green").trim() || "#0d9488";
    const tealColor = styles.getPropertyValue("--teal").trim() || "#2563eb";
    const maxVal = Math.max(
      1,
      ...overviewSparkHistory.map((pt) => Math.max(pt.green, pt.load)),
    );
    const drawLine = (key, color) => {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      overviewSparkHistory.forEach((pt, idx) => {
        const x = overviewSparkHistory.length === 1 ? w / 2 : (idx / (overviewSparkHistory.length - 1)) * (w - 8) + 4;
        const y = h - 5 - (Math.max(0, pt[key]) / maxVal) * (h - 10);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    };
    drawLine("load", tealColor);
    drawLine("green", greenColor);
  }

  function updateOverviewLiveStripAndMeters(metrics) {
    const overviewSection = document.querySelector('.page-section[data-page="overview"]');
    if (!overviewSection || !overviewSection.classList.contains("is-active")) return;
    ensureOverviewLiveEnhancements();

    if (metrics) {
      const greenEl = document.getElementById("uxKpiGreenShare");
      const genEl = document.getElementById("uxKpiTotalGen");
      const loadEl = document.getElementById("uxKpiTotalLoad");
      const busEl = document.getElementById("uxKpiBusVoltage");
      const socEl = document.getElementById("uxKpiAvgSoc");
      const h2El = document.getElementById("uxKpiHydrogen");

      if (greenEl) {
        greenEl.textContent = metrics.greenShare == null ? "—" : `${metrics.greenShare.toFixed(1)}%`;
        greenEl.className = metrics.greenShare != null && metrics.greenShare >= 60 ? "is-ok" : "";
      }
      if (genEl) genEl.textContent = `${metrics.totalGen.toFixed(1)} kW`;
      if (loadEl) loadEl.textContent = `${metrics.loadKw.toFixed(1)} kW`;
      if (busEl) {
        if (metrics.minPu == null) {
          busEl.textContent = "—";
          busEl.className = "";
        } else {
          busEl.textContent = `${metrics.minPu.toFixed(3)}–${metrics.maxPu.toFixed(3)} p.u.`;
          busEl.className = metrics.minPu < 0.93 || metrics.maxPu > 1.07 ? "is-danger" : (metrics.minPu < 0.95 || metrics.maxPu > 1.05 ? "is-warn" : "is-ok");
        }
      }
      if (socEl) {
        socEl.textContent = metrics.avgSoc == null ? "—" : `${metrics.avgSoc.toFixed(1)}%`;
        socEl.className = metrics.avgSoc != null ? (metrics.avgSoc < 20 ? "is-danger" : metrics.avgSoc < 35 ? "is-warn" : "is-ok") : "";
      }
      if (h2El) {
        h2El.textContent = metrics.avgH2 == null ? "—" : (metrics.avgH2 <= 100 ? `${metrics.avgH2.toFixed(1)}%` : `${metrics.avgH2.toFixed(1)}`);
      }
      const sig = `${metrics.step}|${metrics.totalGen.toFixed(1)}|${metrics.loadKw.toFixed(1)}`;
      if (sig !== lastOverviewSig) {
        lastOverviewSig = sig;
        overviewSparkHistory.push({ green: metrics.renewableKw, load: metrics.loadKw });
        if (overviewSparkHistory.length > OVERVIEW_SPARK_MAX) overviewSparkHistory.shift();
      }
      drawOverviewSparkline();
    }

    // 同步能量流卡片底部微型进度条
    overviewSection.querySelectorAll("[data-overview-group]").forEach((groupEl) => {
      if (groupEl.hidden) return;
      const fill = groupEl.querySelector(".ux-energy-meter-fill");
      if (!fill) return;
      const socTxt = groupEl.querySelector("[data-overview-soc]")?.textContent || groupEl.querySelector("[data-overview-meta]")?.textContent || "";
      const socMatch = socTxt.match(/SOC\s*(\d+(?:\.\d+)?)\s*%/i) || (groupEl.querySelector("[data-overview-soc]") ? socTxt.match(/(\d+(?:\.\d+)?)/) : null);
      let pct = NaN;
      if (socMatch) {
        pct = Number(socMatch[1]);
      } else {
        const curP = Math.abs(parseNumericReading(groupEl.querySelector("[data-overview-power]")?.textContent));
        const maxP = Math.abs(parseNumericReading(groupEl.querySelector("[data-overview-max-available]")?.textContent));
        const targetP = Math.abs(parseNumericReading(groupEl.querySelector("[data-overview-target]")?.textContent));
        const denom = Math.max(maxP || 0, targetP || 0, 1);
        if (Number.isFinite(curP)) pct = Math.min(100, (curP / denom) * 100);
      }
      if (!Number.isFinite(pct)) pct = 0;
      const clamped = Math.max(0, Math.min(100, pct));
      fill.style.width = `${clamped.toFixed(1)}%`;
      fill.classList.remove("is-ok", "is-warn", "is-danger");
      if (socMatch) {
        fill.classList.add(clamped < 20 ? "is-danger" : clamped < 35 ? "is-warn" : "is-ok");
      } else if (clamped >= 92) {
        fill.classList.add("is-danger");
      } else if (clamped >= 78) {
        fill.classList.add("is-warn");
      } else if (clamped > 0) {
        fill.classList.add("is-ok");
      }
    });
  }

  /**
   * 5.5 能流总览底部面板分页标签化（双端统一：将左右并排的控制指令与运行事件合为全宽分页标签）
   */
  function enhanceOverviewBottomTabs() {
    const bottomGrid = document.querySelector('.page-section[data-page="overview"] .overview-bottom-grid');
    if (!bottomGrid || bottomGrid.dataset.uxBottomTabbed === "true") return;
    const panels = Array.from(bottomGrid.children).filter(
      (el) => el.matches("section.panel"),
    );
    if (panels.length < 2) return;
    bottomGrid.dataset.uxBottomTabbed = "true";
    bottomGrid.classList.add("ux-overview-bottom-tabbed");

    const colSplitter = bottomGrid.querySelector("#overviewBottomColumnSplitter, .overview-bottom-column-splitter");
    if (colSplitter) colSplitter.hidden = true;

    const storageKey = document.getElementById("traineeRunToggle")
      ? "polarOverviewBottomTab:trainee"
      : "polarOverviewBottomTab:simulator";

    const tabBar = document.createElement("div");
    tabBar.className = "ux-overview-bottom-tabbar";
    tabBar.setAttribute("role", "tablist");
    tabBar.setAttribute("aria-label", tr("能流总览底部视图"));

    const tabList = document.createElement("div");
    tabList.className = "sub-tabs ux-overview-bottom-tabs";
    tabBar.appendChild(tabList);

    const iconCommandSvg = '<svg class="ux-overview-tab-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/></svg>';
    const iconEventSvg = '<svg class="ux-overview-tab-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h10"/></svg>';

    const tabButtons = [];
    panels.forEach((panel, idx) => {
      const head = panel.querySelector(":scope > .panel-head");
      const titleEl = head?.querySelector("h2");
      const countEl = head?.querySelector(":scope > span");
      const isEventPanel = panel.classList.contains("overview-events-panel");
      const tabKey = isEventPanel ? "events" : `commands-${idx}`;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sub-tab ux-overview-bottom-tab";
      btn.setAttribute("role", "tab");
      btn.dataset.overviewBottomTab = tabKey;
      btn.innerHTML = isEventPanel ? iconEventSvg : iconCommandSvg;
      if (titleEl) {
        titleEl.classList.add("ux-overview-tab-title");
        btn.appendChild(titleEl);
      } else {
        const fallback = document.createElement("span");
        fallback.className = "ux-overview-tab-title";
        fallback.textContent = isEventPanel ? tr("最新运行事件") : tr("当前控制指令");
        btn.appendChild(fallback);
      }
      if (countEl) {
        countEl.classList.add("ux-overview-tab-badge");
        btn.appendChild(countEl);
      }
      if (head) head.hidden = true;
      panel.classList.add("ux-overview-bottom-pane");
      panel.setAttribute("role", "tabpanel");
      panel.dataset.overviewBottomPane = tabKey;
      tabList.appendChild(btn);
      tabButtons.push({ btn, panel, key: tabKey });
    });

    const activate = (targetIdx, { persist = true } = {}) => {
      const safeIdx = targetIdx >= 0 && targetIdx < tabButtons.length ? targetIdx : 0;
      tabButtons.forEach(({ btn, panel }, idx) => {
        const active = idx === safeIdx;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
        btn.tabIndex = active ? 0 : -1;
        panel.hidden = !active;
        panel.classList.toggle("is-active", active);
      });
      if (persist) {
        try {
          localStorage.setItem(storageKey, tabButtons[safeIdx].key);
        } catch (_e) {}
      }
    };

    tabButtons.forEach(({ btn }, idx) => {
      btn.addEventListener("click", () => activate(idx, { persist: true }));
      btn.addEventListener("keydown", (event) => {
        if (event.key === "ArrowRight") {
          event.preventDefault();
          const next = (idx + 1) % tabButtons.length;
          activate(next, { persist: true });
          tabButtons[next].btn.focus();
        } else if (event.key === "ArrowLeft") {
          event.preventDefault();
          const prev = (idx - 1 + tabButtons.length) % tabButtons.length;
          activate(prev, { persist: true });
          tabButtons[prev].btn.focus();
        }
      });
    });

    let initialIdx = 0;
    try {
      const savedKey = localStorage.getItem(storageKey);
      if (savedKey) {
        const found = tabButtons.findIndex((item) => item.key === savedKey);
        if (found >= 0) initialIdx = found;
      }
    } catch (_e) {}

    bottomGrid.prepend(tabBar);
    activate(initialIdx, { persist: false });
  }

  /**
   * 6. 接线图增强：设备快搜框 + 右下角可拖拽 Minimap + 紧凑图例 + 负载热力色与越限脉冲 + 首次默认选中
   */
  let lastDiagramHeatSig = "";

  function renderDiagramMinimap(canvasHost, minimapCanvas) {
    const svg = canvasHost.querySelector("svg");
    if (!svg || !minimapCanvas) return;
    const ctx = minimapCanvas.getContext("2d");
    if (!ctx) return;
    const w = minimapCanvas.width;
    const h = minimapCanvas.height;
    ctx.clearRect(0, 0, w, h);

    const vb = svg.viewBox?.baseVal;
    const svgW = vb && vb.width > 0 ? vb.width : (svg.clientWidth || 1000);
    const svgH = vb && vb.height > 0 ? vb.height : (svg.clientHeight || 600);
    const vbX = vb ? vb.x : 0;
    const vbY = vb ? vb.y : 0;

    const styles = getComputedStyle(document.documentElement);
    const nodeColor = styles.getPropertyValue("--muted").trim() || "#64748b";
    const accentColor = styles.getPropertyValue("--teal").trim() || "#2563eb";
    const dangerColor = styles.getPropertyValue("--red").trim() || "#dc2626";

    const scale = Math.min((w - 10) / svgW, (h - 10) / svgH);
    const ox = (w - svgW * scale) / 2;
    const oy = (h - svgH * scale) / 2;

    // 缓存当前 SVG 节点的几何 bbox，避免每 1.2s 触发 260 次同步 getBBox() 强制重排
    if (!svg.__uxMinimapBoxes) {
      const cached = [];
      const nodes = svg.querySelectorAll("[data-device-name], [data-dev-name], [id]");
      for (let i = 0; i < nodes.length && cached.length < 260; i += 1) {
        const el = nodes[i];
        if (typeof el.getBBox !== "function") continue;
        const tag = String(el.tagName || "").toLowerCase();
        if (tag === "defs" || tag === "symbol" || tag === "clippath") continue;
        if (!el.dataset?.deviceName && !el.dataset?.devName && tag !== "g") continue;
        let box;
        try {
          box = el.getBBox();
        } catch (_e) {
          continue;
        }
        if (!box || (box.width <= 0 && box.height <= 0)) continue;
        cached.push({ el, x: box.x, y: box.y, width: box.width, height: box.height });
      }
      svg.__uxMinimapBoxes = cached;
    }
    const cachedBoxes = svg.__uxMinimapBoxes || [];
    for (let i = 0; i < cachedBoxes.length; i += 1) {
      const item = cachedBoxes[i];
      const rx = ox + (item.x - vbX) * scale;
      const ry = oy + (item.y - vbY) * scale;
      const rw = Math.max(2, item.width * scale);
      const rh = Math.max(2, item.height * scale);
      const isDanger = item.el.classList.contains("ux-diagram-heat-danger");
      ctx.fillStyle = isDanger ? dangerColor : nodeColor;
      ctx.globalAlpha = isDanger ? 0.9 : 0.45;
      ctx.fillRect(rx, ry, rw, rh);
    }

    // 绘制当前画布可见视口框
    ctx.globalAlpha = 1;
    const hostRect = canvasHost.getBoundingClientRect();
    const svgRect = svg.getBoundingClientRect();
    if (svgRect.width > 10 && svgRect.height > 10) {
      const visLeft = Math.max(0, (hostRect.left - svgRect.left) / svgRect.width);
      const visTop = Math.max(0, (hostRect.top - svgRect.top) / svgRect.height);
      const visW = Math.min(1, hostRect.width / svgRect.width);
      const visH = Math.min(1, hostRect.height / svgRect.height);
      ctx.strokeStyle = accentColor;
      ctx.lineWidth = 2;
      ctx.strokeRect(
        ox + visLeft * svgW * scale,
        oy + visTop * svgH * scale,
        Math.max(8, visW * svgW * scale),
        Math.max(6, visH * svgH * scale),
      );
    }
  }

  function enhanceDiagramHudAndMinimap() {
    const canvasHost = document.getElementById("modelDiagramCanvas");
    if (!canvasHost) return;
    // 清理可能挂载在父面板容器上（压盖 panel-head）的旧版 HUD 元素
    const parentPanel = canvasHost.closest(".model-diagram-panel") || canvasHost.parentElement;
    if (parentPanel && parentPanel !== canvasHost) {
      parentPanel.querySelectorAll(":scope > .ux-diagram-hud, :scope > .ux-diagram-legend, :scope > .ux-diagram-minimap").forEach((el) => el.remove());
    }
    const stage = canvasHost;
    if (getComputedStyle(stage).position === "static") {
      stage.style.position = "relative";
    }
    // 页面已自带原生设备定位输入框（如工具条“定位设备…”）时，不再叠加重复搜索浮框避免双框与遮挡
    const hasNativeLocateInput = Boolean(
      parentPanel?.querySelector('input[type="search"]:not(.ux-diagram-search-input), input[placeholder*="定位设备"], input[placeholder*="Locate"]'),
    );
    if (hasNativeLocateInput) {
      stage.querySelector(".ux-diagram-hud")?.remove();
    } else if (!stage.querySelector(".ux-diagram-hud")) {
      const hud = document.createElement("div");
      hud.className = "ux-diagram-hud";
      hud.innerHTML = `
        <div class="ux-diagram-search-wrap">
          <input type="search" class="ux-diagram-search-input" placeholder="${tr("搜索接线图设备…")}" aria-label="${tr("搜索接线图设备…")}" />
          <ul class="ux-diagram-search-results" hidden></ul>
        </div>
      `;
      stage.appendChild(hud);

      const input = hud.querySelector(".ux-diagram-search-input");
      const list = hud.querySelector(".ux-diagram-search-results");
      if (input && list) {
        const updateSearch = () => {
          const q = String(input.value || "").trim().toLowerCase();
          if (!q) {
            list.hidden = true;
            return;
          }
          const matches = getCurrentSnapshotDevices()
            .map((d) => ({ name: String(d?.name || d?.dev_name || "").trim(), type: String(d?.dev_type || d?.type || "") }))
            .filter((d) => d.name && `${d.name} ${d.type}`.toLowerCase().includes(q))
            .slice(0, 12);
          list.replaceChildren();
          if (!matches.length) {
            list.hidden = true;
            return;
          }
          matches.forEach((m, idx) => {
            const li = document.createElement("li");
            if (idx === 0) li.classList.add("is-active");
            li.innerHTML = `<span>${escapeUxHtml(m.name)}</span><small>${escapeUxHtml(m.type)}</small>`;
            li.addEventListener("click", () => {
              if (typeof window.focusDiagramDeviceByName === "function") {
                window.focusDiagramDeviceByName(canvasHost, m.name);
              }
              list.hidden = true;
            });
            list.appendChild(li);
          });
          list.hidden = false;
        };
        input.addEventListener("input", updateSearch);
        input.addEventListener("keydown", (event) => {
          if (event.key === "Enter") {
            const first = list.querySelector("li");
            if (first) first.click();
          } else if (event.key === "Escape") {
            list.hidden = true;
            input.blur();
          }
        });
        if (!window.__uxDiagramHudDocClickBound) {
          window.__uxDiagramHudDocClickBound = true;
          document.addEventListener("click", (event) => {
            if (!(event.target instanceof Node)) return;
            document.querySelectorAll(".ux-diagram-hud").forEach((h) => {
              if (!h.contains(event.target)) {
                const l = h.querySelector(".ux-diagram-search-results");
                if (l) l.hidden = true;
              }
            });
          });
        }
      }
    }

    if (!stage.querySelector(".ux-diagram-legend")) {
      const legend = document.createElement("div");
      legend.className = "ux-diagram-legend";
      legend.innerHTML = `
        <span class="ux-diagram-legend-item"><i class="ux-spark-dot" style="background:var(--teal)"></i>${tr("电/氢流")}</span>
        <span class="ux-diagram-legend-item"><i class="ux-spark-dot" style="background:var(--green)"></i>${tr("正常")}</span>
        <span class="ux-diagram-legend-item"><i class="ux-spark-dot" style="background:var(--amber)"></i>${tr("重载")}</span>
        <span class="ux-diagram-legend-item"><i class="ux-spark-dot" style="background:var(--red)"></i>${tr("越限")}</span>
      `;
      stage.appendChild(legend);
    }

    if (!stage.querySelector(".ux-diagram-minimap")) {
      const mini = document.createElement("div");
      mini.className = "ux-diagram-minimap";
      mini.innerHTML = `
        <button type="button" class="ux-diagram-minimap-toggle" title="${tr("收起缩略图")}">${tr("缩略图")}</button>
        <canvas class="ux-diagram-minimap-canvas" width="312" height="200"></canvas>
      `;
      stage.appendChild(mini);
      const toggleBtn = mini.querySelector(".ux-diagram-minimap-toggle");
      const miniCanvas = mini.querySelector(".ux-diagram-minimap-canvas");
      if (toggleBtn) {
        toggleBtn.addEventListener("click", (event) => {
          event.stopPropagation();
          const collapsed = mini.classList.toggle("is-collapsed");
          toggleBtn.title = collapsed ? tr("展开缩略图") : tr("收起缩略图");
        });
      }
      if (miniCanvas) {
        miniCanvas.addEventListener("click", (event) => {
          const svg = canvasHost.querySelector("svg");
          if (!svg) return;
          const rect = miniCanvas.getBoundingClientRect();
          const rx = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
          const ry = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
          if (canvasHost.scrollWidth > canvasHost.clientWidth) {
            canvasHost.scrollLeft = rx * canvasHost.scrollWidth - canvasHost.clientWidth / 2;
          }
          if (canvasHost.scrollHeight > canvasHost.clientHeight) {
            canvasHost.scrollTop = ry * canvasHost.scrollHeight - canvasHost.clientHeight / 2;
          }
          renderDiagramMinimap(canvasHost, miniCanvas);
        });
      }
    }
  }

  function updateDiagramLiveEnhancements(metrics) {
    const diagSection = document.querySelector('.page-section[data-page="diagram"]');
    if (!diagSection || !diagSection.classList.contains("is-active")) return;
    enhanceDiagramHudAndMinimap();
    const canvasHost = document.getElementById("modelDiagramCanvas");
    const svg = canvasHost?.querySelector("svg");
    if (!canvasHost || !svg) return;

    // 首次进入且无选中对象时，自动选中首条越限设备或首条主力电源/母线（对齐最新 Skill 4.3）
    if (!canvasHost.dataset.selectedDeviceName && canvasHost.dataset.uxAutoSelectedOnce !== "true") {
      const devices = getCurrentSnapshotDevices();
      const firstViolation = metrics?.violations?.[0]?.name || "";
      const fallbackDev = devices.find((d) => /Wind|PV|Storage|Diesel|Node/i.test(String(d?.dev_type || d?.type || "")))?.name
        || devices[0]?.name
        || "";
      const pick = firstViolation || fallbackDev;
      if (pick) {
        canvasHost.dataset.uxAutoSelectedOnce = "true";
        canvasHost.dataset.selectedDeviceName = pick;
        canvasHost.dispatchEvent(new CustomEvent("ux-diagram-selection", { detail: { name: pick } }));
      }
    }

    // 支路负载热力着色与越限脉冲（按步号签名跳过无变化帧）
    const sig = String(metrics?.step ?? "");
    if (sig && sig !== lastDiagramHeatSig) {
      lastDiagramHeatSig = sig;
      const dangerSet = new Set();
      const warnSet = new Set();
      (metrics?.violations || []).forEach((v) => {
        if (v?.name) dangerSet.add(String(v.name).trim());
      });
      getCurrentSnapshotDevices().forEach((d) => {
        const name = String(d?.name || d?.dev_name || "").trim();
        if (!name) return;
        const m = d.measurements || d.meas || d.state || d;
        const vpu = Number(m.v_pu ?? m.u_pu ?? m.vm_pu ?? d.v_pu);
        const lr = Number(m.loading_percent ?? m.load_ratio ?? d.loading_percent);
        const pct = Number.isFinite(lr) ? (lr <= 2 ? lr * 100 : lr) : NaN;
        if ((Number.isFinite(vpu) && (vpu < 0.93 || vpu > 1.07)) || (Number.isFinite(pct) && pct >= 95)) {
          dangerSet.add(name);
        } else if ((Number.isFinite(vpu) && (vpu < 0.95 || vpu > 1.05)) || (Number.isFinite(pct) && pct >= 80)) {
          warnSet.add(name);
        }
      });
      svg.querySelectorAll("[data-device-name], [data-dev-name]").forEach((el) => {
        const name = el.dataset.deviceName || el.dataset.devName || "";
        el.classList.toggle("ux-diagram-heat-danger", dangerSet.has(name));
        el.classList.toggle("ux-diagram-heat-warn", !dangerSet.has(name) && warnSet.has(name));
      });
    }

    const miniCanvas = canvasHost.parentElement?.querySelector(".ux-diagram-minimap:not(.is-collapsed) .ux-diagram-minimap-canvas");
    if (miniCanvas) renderDiagramMinimap(canvasHost, miniCanvas);
  }

  /**
   * 7. 实时性能延迟可观测胶囊 & 顶栏越限 Top-3 摘要浮层
   */
  const perfStats = {
    lastLatencyMs: 0,
    maxLatencyMs: 0,
    samples: 0,
    errors: 0,
  };

  function installFetchLatencyProbe() {
    if (typeof window.fetch !== "function" || window.__polarFetchProbeInstalled) return;
    window.__polarFetchProbeInstalled = true;
    const nativeFetch = window.fetch.bind(window);
    window.fetch = function wrappedPolarFetch(input, init) {
      const url = typeof input === "string" ? input : String(input?.url || "");
      const track = /\/api\/(?:snapshot|trainee\/ui-frame|measurements\/delta|simulator104\/status)/.test(url);
      if (!track) return nativeFetch(input, init);
      const t0 = typeof performance !== "undefined" ? performance.now() : Date.now();
      return nativeFetch(input, init)
        .then((resp) => {
          const dt = Math.round((typeof performance !== "undefined" ? performance.now() : Date.now()) - t0);
          perfStats.lastLatencyMs = dt;
          perfStats.maxLatencyMs = Math.max(perfStats.maxLatencyMs, dt);
          perfStats.samples += 1;
          if (!resp.ok) perfStats.errors += 1;
          updatePerfPillDisplay();
          return resp;
        })
        .catch((err) => {
          if (err?.name !== "AbortError") {
            perfStats.errors += 1;
            updatePerfPillDisplay();
          }
          throw err;
        });
    };
  }

  function updatePerfPillDisplay() {
    const pill = document.getElementById("uxPerfTelemetryPill");
    if (!pill) return;
    const dot = pill.querySelector(".ux-perf-dot");
    const textEl = pill.querySelector(".ux-perf-text");
    const ms = perfStats.lastLatencyMs;
    if (textEl) textEl.textContent = perfStats.samples ? `${ms}ms` : "—";
    if (dot) {
      dot.classList.remove("is-warn", "is-danger");
      if (perfStats.errors > 0 && ms > 800) dot.classList.add("is-danger");
      else if (ms > 300) dot.classList.add("is-warn");
    }
    pill.title = `${tr("查看性能状态")} · ${ms}ms (max ${perfStats.maxLatencyMs}ms, req ${perfStats.samples}, err ${perfStats.errors})`;
    syncTopbarHubReadouts();
  }

  function ensurePerfPillAndAlertPopover() {
    const utilityGroup = document.querySelector(".topbar-utility-group");
    if (utilityGroup && !document.getElementById("uxPerfTelemetryPill")) {
      const pill = document.createElement("button");
      pill.id = "uxPerfTelemetryPill";
      pill.type = "button";
      pill.className = "ux-perf-pill";
      pill.title = tr("查看性能状态");
      pill.innerHTML = '<span class="ux-perf-dot" aria-hidden="true"></span><span class="ux-perf-text" data-i18n-skip="true">—</span>';
      pill.addEventListener("click", () => {
        if (typeof showUiToast === "function") {
          showUiToast(`API ${perfStats.lastLatencyMs}ms / max ${perfStats.maxLatencyMs}ms / req ${perfStats.samples} / err ${perfStats.errors}`, "info", 2600);
        }
      });
      utilityGroup.prepend(pill);
    }

    const alertBadge = document.getElementById("topbarAlertBadge");
    if (alertBadge && alertBadge.dataset.uxAlertPopoverBound !== "true") {
      alertBadge.dataset.uxAlertPopoverBound = "true";
      const pop = document.createElement("div");
      pop.id = "uxAlertTop3Popover";
      pop.className = "ux-alert-summary-popover";
      pop.hidden = true;
      document.body.appendChild(pop);

      const showTop3 = () => {
        const metrics = extractLiveOverviewMetrics();
        const items = metrics?.violations || [];
        if (!items.length) return;
        pop.innerHTML = `
          <div class="ux-alert-summary-head">
            <span>${tr("越限 Top-3")}</span>
            <button type="button" class="compact-action-btn" data-close-alert-pop>${tr("关闭")}</button>
          </div>
          <ul class="ux-alert-summary-list">
            ${items.map((it) => `<li class="ux-alert-summary-item" data-jump-dev="${escapeUxHtml(it.name)}"><strong>${escapeUxHtml(it.name)}</strong><span>${escapeUxHtml(it.text)}</span></li>`).join("")}
          </ul>
        `;
        pop.querySelector("[data-close-alert-pop]")?.addEventListener("click", () => {
          pop.hidden = true;
        });
        pop.querySelectorAll("[data-jump-dev]").forEach((li) => {
          li.addEventListener("click", () => {
            pop.hidden = true;
            locateDeviceOnDiagram(li.dataset.jumpDev);
          });
        });
        const rect = alertBadge.getBoundingClientRect();
        pop.hidden = false;
        pop.style.top = `${Math.round(rect.bottom + 6)}px`;
        pop.style.left = `${Math.max(8, Math.min(window.innerWidth - 320, rect.right - 310))}px`;
      };
      alertBadge.addEventListener("mouseenter", showTop3);
      document.addEventListener("click", (event) => {
        if (!pop.hidden && event.target instanceof Node && !pop.contains(event.target) && !alertBadge.contains(event.target)) {
          pop.hidden = true;
        }
      });
    }
  }

  let liveEnhanceTimerId = null;

  /**
   * 8. 动态注入节点三语同步 + 双端顶栏极简三胶囊聚合架构（模型管理 / 时钟管理 / 显示管理）
   */
  function syncDynamicUxI18n(root = document) {
    if (!root || typeof root.querySelectorAll !== "function") return;
    root.querySelectorAll("[data-ux-zh]").forEach((el) => {
      const zh = el.dataset.uxZh || "";
      if (!zh) return;
      el.textContent = tr(zh);
    });
    const swatchContainer = document.getElementById("uxDisplayHubSwatches");
    if (swatchContainer) renderDisplayHubSwatches(swatchContainer, true);
  }

  function renderDisplayHubSwatches(container, forceRebuild = false) {
    if (!container) return;
    const currentId = document.documentElement.dataset.theme || "minimalist-light";
    if (!forceRebuild && container.dataset.uxSwatchesBuilt === "true") {
      container.querySelectorAll(".ux-theme-card").forEach((card) => {
        card.classList.toggle("is-active", card.dataset.themeId === currentId);
      });
      return;
    }
    container.dataset.uxSwatchesBuilt = "true";
    container.innerHTML = UX_THEME_GROUPS.map((g) => {
      const groupTitle = typeof t === "function" ? t(g.labelKey) : tr(g.fallback);
      const cardsHtml = g.ids
        .map((id) => {
          const name = typeof t === "function" ? t(`theme.${id}`) : id;
          const activeCls = id === currentId ? " is-active" : "";
          return `<button type="button" class="ux-theme-card${activeCls}" data-theme-id="${id}"><span>${name}</span>${renderThemeSwatchDots(id)}</button>`;
        })
        .join("");
      return `<div class="ux-theme-group-title">${groupTitle}</div><div class="ux-theme-grid">${cardsHtml}</div>`;
    }).join("");
    container.querySelectorAll(".ux-theme-card").forEach((card) => {
      card.addEventListener("click", () => {
        const nextId = card.dataset.themeId;
        if (!nextId) return;
        if (typeof applyUiTheme === "function") {
          applyUiTheme(nextId, { persist: true, notify: true, redraw: true });
        } else {
          const sel = document.getElementById("themeSelector");
          if (sel) {
            sel.value = nextId;
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          }
        }
        syncThemeQuickButtons();
        syncTopbarHubReadouts();
        renderDisplayHubSwatches(container, false);
      });
    });
  }

  const topbarHubInstances = [];

  function closeAllTopbarHubs(exceptHub = null) {
    topbarHubInstances.forEach((hub) => {
      if (hub === exceptHub) return;
      hub.classList.remove("is-open", "is-pinned");
      const trig = hub.querySelector(".ux-hub-trigger");
      trig?.setAttribute("aria-expanded", "false");
      const active = document.activeElement;
      if (active && hub.contains(active) && typeof active.blur === "function") {
        active.blur();
      }
    });
  }

  function bindHubHoverAndPin(hub, trigger) {
    if (!hub || !trigger) return;
    topbarHubInstances.push(hub);
    let closeTimer = null;
    const openHub = (pin = false) => {
      clearTimeout(closeTimer);
      closeAllTopbarHubs(hub);
      hub.classList.add("is-open");
      if (pin) hub.classList.add("is-pinned");
      trigger.setAttribute("aria-expanded", "true");
    };
    const scheduleClose = () => {
      clearTimeout(closeTimer);
      closeTimer = setTimeout(() => {
        if (hub.classList.contains("is-pinned")) return;
        const active = document.activeElement;
        if (active && hub.contains(active) && (active.tagName === "SELECT" || active.tagName === "INPUT")) return;
        hub.classList.remove("is-open");
        trigger.setAttribute("aria-expanded", "false");
      }, 260);
    };
    hub.addEventListener("mouseenter", () => openHub(false));
    hub.addEventListener("mouseleave", scheduleClose);
    const popover = hub.querySelector(".ux-hub-popover");
    popover?.addEventListener("pointerdown", () => {
      // 用户在悬浮面板内开始点击/下拉选择时自动锁定面板，避免展开原生下拉列表时触发 mouseleave 误关
      openHub(true);
    });
    trigger.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (hub.classList.contains("is-open") && hub.classList.contains("is-pinned")) {
        hub.classList.remove("is-open", "is-pinned");
        trigger.setAttribute("aria-expanded", "false");
      } else {
        openHub(true);
      }
    });
  }

  function syncTopbarHubReadouts() {
    const isTrainee = Boolean(document.getElementById("traineeRunToggle"));
    // 1. 模型胶囊当前值同步
    const modelSel = document.getElementById("modelSelector");
    const activeModelSpan = document.getElementById("activeModelName");
    const modelName = (
      modelSel?.options?.[modelSel.selectedIndex]?.text
      || activeModelSpan?.textContent
      || "—"
    ).trim();
    const modelPrimary = document.getElementById("uxModelHubName");
    if (modelPrimary) modelPrimary.textContent = modelName || "—";
    const crestModel = document.getElementById("uxCrestModel");
    if (crestModel) crestModel.textContent = modelName || "—";

    const modelSub = document.getElementById("uxModelHubSub");
    const modelDot = document.getElementById("uxModelHubDot");
    if (isTrainee) {
      const connText = (document.getElementById("connectionText")?.textContent || "").trim();
      const connDot = document.getElementById("connectionDot");
      if (modelSub) modelSub.textContent = connText || "—";
      if (modelDot) {
        const cls = connDot?.className || "";
        const st = connDot?.dataset?.state || "";
        if (/connected|ok|running/i.test(cls + st) || /已连接|接收中|Connected/i.test(connText)) {
          modelDot.dataset.state = "connected";
        } else if (/error|fail|disconnect|中断|失败/i.test(cls + st + connText)) {
          modelDot.dataset.state = "error";
        } else if (/重连|等待|连接中|Connecting|Reconnect/i.test(connText)) {
          modelDot.dataset.state = "warn";
        } else {
          modelDot.dataset.state = "stopped";
        }
      }
    } else {
      const modeSel = document.getElementById("simulationModeSelector");
      const modeTxt = (modeSel?.options?.[modeSel.selectedIndex]?.text || "").trim();
      const svcStateEl = document.getElementById("modelServiceState");
      const svcState = svcStateEl?.dataset?.state || "";
      const svcTxt = (svcStateEl?.textContent || "").trim();
      if (modelSub) modelSub.textContent = modeTxt || svcTxt || "—";
      if (modelDot) {
        modelDot.dataset.state = svcState === "running"
          ? "running"
          : ((svcState === "error" || svcState === "failed") ? "error" : ((svcState === "starting" || svcState === "stopping") ? "paused" : "stopped"));
      }
    }

    // 2. 时钟胶囊当前值同步
    const simTimeEl = document.getElementById("simTime");
    const clockTimeEl = document.getElementById("uxClockHubTime");
    if (clockTimeEl && simTimeEl) {
      clockTimeEl.textContent = (simTimeEl.textContent || "00:00:00").trim();
    }
    const speedSrc = document.getElementById("overviewClockSpeed") || document.getElementById("simSpeed");
    const clockSpeedEl = document.getElementById("uxClockHubSpeed");
    if (clockSpeedEl && speedSrc) {
      clockSpeedEl.textContent = (speedSrc.textContent || "x1").trim();
    }
    const clockDot = document.getElementById("uxClockHubDot");
    if (clockDot) {
      const rawClockState = (
        document.getElementById("topbarClockControls")?.dataset?.clockState
        || document.getElementById("simState")?.textContent
        || ""
      ).trim().toLowerCase();
      clockDot.dataset.state = rawClockState === "running" ? "running" : (rawClockState === "paused" ? "paused" : "stopped");
    }

    // 3. 显示胶囊当前值同步（仅主题变化时重绘 3 色点避免每拍重建 DOM）
    const curTheme = document.documentElement.dataset.theme || "minimalist-light";
    const swatchSlot = document.getElementById("uxDisplayHubSwatchDots");
    if (swatchSlot && swatchSlot.dataset.uxSwatchTheme !== curTheme) {
      swatchSlot.dataset.uxSwatchTheme = curTheme;
      swatchSlot.innerHTML = renderThemeSwatchDots(curTheme);
    }
    const curLang = document.documentElement.lang || "zh-CN";
    const langCodeMap = { "zh-CN": "中", "en-US": "EN", "ru-RU": "RU" };
    const langShortEl = document.getElementById("uxDisplayHubLang");
    if (langShortEl) langShortEl.textContent = langCodeMap[curLang] || "中";
    const perfShortEl = document.getElementById("uxDisplayHubPerf");
    if (perfShortEl) perfShortEl.textContent = perfStats.samples ? `${perfStats.lastLatencyMs}ms` : "—";
    const perfDotEl = document.getElementById("uxDisplayHubPerfDot");
    if (perfDotEl) {
      perfDotEl.classList.remove("is-warn", "is-danger");
      if (perfStats.errors > 0 && perfStats.lastLatencyMs > 800) perfDotEl.classList.add("is-danger");
      else if (perfStats.lastLatencyMs > 300) perfDotEl.classList.add("is-warn");
    }
  }

  function initCompactTopbarHubs() {
    const topbar = document.querySelector("header.topbar");
    if (!topbar || topbar.dataset.uxHubCollapsed === "true") return;
    if (!document.getElementById("themeSelector") || !document.getElementById("langSelector")) return;
    topbar.dataset.uxHubCollapsed = "true";
    topbar.classList.add("ux-topbar-compact");

    const isTrainee = Boolean(document.getElementById("traineeRunToggle"));

    // 左侧容器：左栏显隐开关 + 系统品牌 + 「模型管理」胶囊（左右视觉天平对称，确保中央主桥严格居中）
    const leftGroup = document.createElement("div");
    leftGroup.className = "ux-topbar-left";
    topbar.prepend(leftGroup);

    const brandEl = topbar.querySelector(".brand");
    if (brandEl && !document.getElementById("uxSidebarToggleBtn")) {
      const sbToggle = document.createElement("button");
      sbToggle.id = "uxSidebarToggleBtn";
      sbToggle.type = "button";
      sbToggle.className = "ux-sidebar-topbar-btn";
      sbToggle.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>';
      sbToggle.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        window.__polarSidebarControl?.toggleHidden();
      });
      brandEl.prepend(sbToggle);
    }
    if (brandEl) leftGroup.appendChild(brandEl);

    const hubsWrap = document.createElement("div");
    hubsWrap.className = "ux-topbar-hubs";

    // 按需告警徽章紧邻三胶囊左侧（演练徽章挂至左侧模型胶囊旁空白区，避免与中央主桥标题重叠）
    const alertBadge = document.getElementById("topbarAlertBadge");
    if (alertBadge) hubsWrap.appendChild(alertBadge);

    const chevronSvg = '<svg class="ux-hub-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>';

    // ---------------- 分块 ①：模型管理胶囊 ----------------
    const modelHub = document.createElement("div");
    modelHub.id = "uxModelHub";
    modelHub.className = "ux-hub";
    const modelTrigger = document.createElement("button");
    modelTrigger.id = "uxModelHubTrigger";
    modelTrigger.type = "button";
    modelTrigger.className = "ux-hub-trigger";
    modelTrigger.setAttribute("aria-haspopup", "true");
    modelTrigger.setAttribute("aria-expanded", "false");
    modelTrigger.innerHTML = `
      <span id="uxModelHubDot" class="ux-hub-dot" data-state="stopped" aria-hidden="true"></span>
      <span id="uxModelHubName" class="ux-hub-primary">—</span>
      <span class="ux-hub-sep" aria-hidden="true">·</span>
      <span id="uxModelHubSub" class="ux-hub-sub">—</span>
      ${chevronSvg}
    `;
    const modelPop = document.createElement("div");
    modelPop.id = "uxModelHubPopover";
    modelPop.className = "ux-hub-popover";

    const modelHead = document.createElement("div");
    modelHead.className = "ux-hub-popover-head";
    const modelTitle = document.createElement("span");
    modelTitle.className = "ux-hub-popover-title";
    modelTitle.dataset.uxZh = isTrainee ? "模型与接收" : "模型与运行";
    const modelMeta = document.createElement("span");
    modelMeta.className = "ux-hub-popover-meta";
    modelHead.append(modelTitle, modelMeta);
    modelPop.appendChild(modelHead);

    const modelSwitcher = document.querySelector(".model-switcher");
    if (modelSwitcher) {
      const row1 = document.createElement("div");
      row1.className = "ux-hub-row";
      const lbl1 = document.createElement("span");
      lbl1.className = "ux-hub-row-label";
      lbl1.dataset.uxZh = "当前模型";
      row1.append(lbl1, modelSwitcher);
      modelPop.appendChild(row1);
    }

    if (isTrainee) {
      const diagBtn = document.getElementById("openTraineeDiagnosticsBtn");
      if (diagBtn) {
        const diagP = diagBtn.closest("p");
        modelMeta.appendChild(diagBtn);
        if (diagP && !diagP.textContent?.trim()) diagP.remove();
      }
      const actions = document.createElement("div");
      actions.className = "ux-hub-actions";
      const runToggle = document.getElementById("traineeRunToggle");
      const initBtn = document.getElementById("modelInitializeButton");
      const mgmtBtn = document.getElementById("modelManagementButton");
      if (runToggle) actions.appendChild(runToggle);
      if (initBtn) actions.appendChild(initBtn);
      if (mgmtBtn) actions.appendChild(mgmtBtn);
      modelPop.appendChild(actions);
    } else {
      const svcState = document.getElementById("modelServiceState");
      if (svcState) modelMeta.appendChild(svcState);
      const modeSwitcher = document.querySelector(".simulation-mode-switcher");
      if (modeSwitcher) {
        const row2 = document.createElement("div");
        row2.className = "ux-hub-row";
        const lbl2 = document.createElement("span");
        lbl2.className = "ux-hub-row-label";
        lbl2.dataset.uxZh = "仿真模式";
        row2.append(lbl2, modeSwitcher);
        modelPop.appendChild(row2);
      }
      const actions = document.createElement("div");
      actions.className = "ux-hub-actions";
      const svcToggle = document.getElementById("modelServiceToggle");
      const mgmtBtn = document.getElementById("modelManagementButton");
      const linkBtn = document.getElementById("traineeLinkButton");
      if (svcToggle) actions.appendChild(svcToggle);
      if (mgmtBtn) actions.appendChild(mgmtBtn);
      if (linkBtn) actions.appendChild(linkBtn);
      modelPop.appendChild(actions);
    }
    modelHub.classList.add("is-left-anchored");
    modelHub.append(modelTrigger, modelPop);
    bindHubHoverAndPin(modelHub, modelTrigger);
    leftGroup.appendChild(modelHub);
    const drillBadge = document.getElementById("topbarDrillBadge");
    if (drillBadge) {
      const drillHub = document.createElement("div");
      drillHub.id = "uxDrillHub";
      drillHub.className = "ux-hub is-left-anchored ux-drill-hub";
      const drillPop = document.createElement("div");
      drillPop.id = "uxDrillQuickPopover";
      drillPop.className = "ux-hub-popover ux-drill-quick-popover";
      drillPop.setAttribute("role", "dialog");
      drillHub.append(drillBadge, drillPop);
      bindHubHoverAndPin(drillHub, drillBadge);
      leftGroup.appendChild(drillHub);
    }

    // 清理旧的空 .model-toolbar 容器
    const oldModelToolbar = topbar.querySelector(".model-toolbar");
    if (oldModelToolbar) oldModelToolbar.classList.add("ux-hub-hidden-slot");

    // ---------------- 分块 ②：时钟管理胶囊 ----------------
    const clockHub = document.createElement("div");
    clockHub.id = "uxClockHub";
    clockHub.className = "ux-hub";
    const clockTrigger = document.createElement("button");
    clockTrigger.id = "uxClockHubTrigger";
    clockTrigger.type = "button";
    clockTrigger.className = "ux-hub-trigger";
    clockTrigger.setAttribute("aria-haspopup", "true");
    clockTrigger.setAttribute("aria-expanded", "false");
    clockTrigger.innerHTML = `
      <span id="uxClockHubDot" class="ux-hub-dot" data-state="stopped" aria-hidden="true"></span>
      <span id="uxClockHubTime" class="ux-hub-primary ux-hub-mono">00:00:00</span>
      <span class="ux-hub-sep" aria-hidden="true">·</span>
      <span id="uxClockHubSpeed" class="ux-hub-sub ux-hub-mono">x1</span>
      ${isTrainee ? "" : chevronSvg}
    `;
    clockHub.appendChild(clockTrigger);

    const oldClockStrip = topbar.querySelector(".clock-strip");
    if (oldClockStrip) oldClockStrip.classList.add("ux-hub-hidden-slot");

    const topbarClockControls = document.getElementById("topbarClockControls");
    const clockPopover = document.getElementById("clockControlPopover");
    if (!isTrainee && clockPopover) {
      const clockPop = document.createElement("div");
      clockPop.id = "uxClockHubPopover";
      clockPop.className = "ux-hub-popover";
      clockPop.appendChild(clockPopover);
      clockHub.appendChild(clockPop);
      if (topbarClockControls) topbarClockControls.classList.add("ux-hub-hidden-slot");
      bindHubHoverAndPin(clockHub, clockTrigger);
    }
    hubsWrap.appendChild(clockHub);

    // ---------------- 分块 ③：显示管理胶囊 ----------------
    const displayHub = document.createElement("div");
    displayHub.id = "uxDisplayHub";
    displayHub.className = "ux-hub";
    const displayTrigger = document.createElement("button");
    displayTrigger.id = "uxDisplayHubTrigger";
    displayTrigger.type = "button";
    displayTrigger.className = "ux-hub-trigger";
    displayTrigger.setAttribute("aria-haspopup", "true");
    displayTrigger.setAttribute("aria-expanded", "false");
    displayTrigger.innerHTML = `
      <span id="uxDisplayHubSwatchDots">${renderThemeSwatchDots(document.documentElement.dataset.theme || "minimalist-light")}</span>
      <span class="ux-hub-sep" aria-hidden="true">·</span>
      <span id="uxDisplayHubLang" class="ux-hub-primary">中</span>
      <span class="ux-hub-sep" aria-hidden="true">·</span>
      <span id="uxDisplayHubPerfDot" class="ux-perf-dot" aria-hidden="true"></span>
      <span id="uxDisplayHubPerf" class="ux-hub-sub ux-hub-mono">—</span>
      ${chevronSvg}
    `;

    const displayPop = document.createElement("div");
    displayPop.id = "uxDisplayHubPopover";
    displayPop.className = "ux-hub-popover ux-hub-display-popover";

    const displayHead = document.createElement("div");
    displayHead.className = "ux-hub-popover-head";
    const displayTitle = document.createElement("span");
    displayTitle.className = "ux-hub-popover-title";
    displayTitle.dataset.uxZh = "显示与工具";
    displayHead.appendChild(displayTitle);
    const perfPill = document.getElementById("uxPerfTelemetryPill");
    if (perfPill) displayHead.appendChild(perfPill);
    displayPop.appendChild(displayHead);

    const quickBar = document.createElement("div");
    quickBar.className = "ux-hub-quick-bar";
    const cmdBtn = document.getElementById("uxCommandPaletteButton");
    if (cmdBtn) quickBar.appendChild(cmdBtn);
    const dayNightBtn = document.getElementById("uxDayNightToggleBtn");
    if (dayNightBtn) {
      dayNightBtn.classList.add("compact-action-btn");
      quickBar.appendChild(dayNightBtn);
    }
    // 保留独立的旧色卡按钮隐藏（色卡已直接内嵌在显示管理面板中，一跳直达）
    const oldSwatchBtn = document.getElementById("uxThemeSwatchBtn");
    if (oldSwatchBtn) oldSwatchBtn.classList.add("ux-hub-hidden-slot");
    displayPop.appendChild(quickBar);

    const langSwitcher = document.querySelector(".lang-switcher");
    if (langSwitcher) {
      const langRow = document.createElement("div");
      langRow.className = "ux-hub-row";
      langRow.appendChild(langSwitcher);
      displayPop.appendChild(langRow);
    }
    const themeSwitcher = document.querySelector(".theme-switcher");
    if (themeSwitcher) {
      const themeRow = document.createElement("div");
      themeRow.className = "ux-hub-row";
      themeRow.appendChild(themeSwitcher);
      displayPop.appendChild(themeRow);
    }

    // 左栏模式（内嵌 / 悬浮）与显隐控制行
    const sidebarRow = document.createElement("div");
    sidebarRow.className = "ux-hub-row ux-sidebar-mode-row";
    sidebarRow.innerHTML = `
      <span class="ux-hub-row-label" data-ux-zh="左栏"></span>
      <div class="ux-sidebar-mode-seg" role="group" aria-label="左栏模式">
        <button type="button" data-ux-sidebar-mode="docked"><span data-ux-zh="内嵌"></span></button>
        <button type="button" data-ux-sidebar-mode="overlay"><span data-ux-zh="悬浮"></span></button>
      </div>
      <button id="uxDisplaySidebarHideBtn" type="button" class="compact-action-btn ux-sidebar-disp-hide"></button>
    `;
    sidebarRow.querySelectorAll("[data-ux-sidebar-mode]").forEach((btn) => {
      btn.addEventListener("click", (event) => {
        event.stopPropagation();
        window.__polarSidebarControl?.setMode(btn.dataset.uxSidebarMode);
      });
    });
    sidebarRow.querySelector("#uxDisplaySidebarHideBtn")?.addEventListener("click", (event) => {
      event.stopPropagation();
      window.__polarSidebarControl?.toggleHidden();
    });
    displayPop.appendChild(sidebarRow);

    const swatchesBox = document.createElement("div");
    swatchesBox.id = "uxDisplayHubSwatches";
    swatchesBox.className = "ux-hub-display-swatches";
    renderDisplayHubSwatches(swatchesBox);
    displayPop.appendChild(swatchesBox);

    displayHub.append(displayTrigger, displayPop);
    bindHubHoverAndPin(displayHub, displayTrigger);
    hubsWrap.appendChild(displayHub);

    // 4. 软件说明书胶囊（在线阅读 + HTML/PDF 一键下载，双端共享）
    const manualHub = document.createElement("div");
    manualHub.id = "uxManualHub";
    manualHub.className = "ux-hub ux-manual-hub";
    const manualTrigger = document.createElement("button");
    manualTrigger.id = "uxManualTrigger";
    manualTrigger.type = "button";
    manualTrigger.className = "ux-hub-trigger ux-manual-trigger";
    manualTrigger.setAttribute("aria-haspopup", "true");
    manualTrigger.setAttribute("aria-expanded", "false");
    manualTrigger.title = tr("软件说明书");
    manualTrigger.innerHTML = `
      <svg class="ux-manual-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="M8 7h8M8 11h6"/></svg>
      <span class="ux-manual-text" data-ux-zh="说明书">${tr("说明书")}</span>
      <svg class="ux-hub-caret" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>
    `;
    const manualPop = document.createElement("div");
    manualPop.id = "uxManualPopover";
    manualPop.className = "ux-hub-popover ux-hub-popover-right ux-manual-popover";
    manualPop.innerHTML = `
      <div class="ux-hub-head"><span data-ux-zh="软件说明书">${tr("软件说明书")}</span></div>
      <div class="ux-manual-menu">
        <a id="uxManualReadLink" class="ux-manual-link is-primary" href="/manual" target="_blank" rel="noopener">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>
          <span class="ux-manual-link-body">
            <strong data-ux-zh="在线阅读说明书">${tr("在线阅读说明书")}</strong>
            <small>/manual</small>
          </span>
        </a>
        <a id="uxManualDownloadHtmlLink" class="ux-manual-link" href="/manual/download/html" download>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
          <span class="ux-manual-link-body">
            <strong data-ux-zh="下载 HTML 版">${tr("下载 HTML 版")}</strong>
            <small data-ux-zh="离线自包含网页文档">${tr("离线自包含网页文档")}</small>
          </span>
        </a>
        <a id="uxManualDownloadPdfLink" class="ux-manual-link" href="/manual/download/pdf" download>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M12 18v-6M9 15l3 3 3-3"/></svg>
          <span class="ux-manual-link-body">
            <strong data-ux-zh="下载 PDF 版">${tr("下载 PDF 版")}</strong>
            <small data-ux-zh="高清矢量排版打印版">${tr("高清矢量排版打印版")}</small>
          </span>
        </a>
      </div>
    `;
    manualPop.querySelectorAll("a.ux-manual-link").forEach((link) => {
      link.addEventListener("click", () => {
        setTimeout(() => closeAllTopbarHubs(), 80);
      });
    });
    manualHub.append(manualTrigger, manualPop);
    bindHubHoverAndPin(manualHub, manualTrigger);
    hubsWrap.appendChild(manualHub);

    const oldUtility = topbar.querySelector(".topbar-utility-group");
    if (oldUtility) oldUtility.classList.add("ux-hub-hidden-slot");

    // 全站共享中央梯形主桥徽标（从大屏提升至顶栏，各页面共享）
    const crestWrap = document.createElement("div");
    crestWrap.id = "uxTopbarCrest";
    crestWrap.className = "ux-topbar-crest";
    const crestTitleZh = isTrainee ? "极地微电网智能调控大屏" : "极地微电网仿真主控大屏";
    crestWrap.innerHTML = `
      <div class="ux-crest-plate">
        <span class="ux-crest-wing left" aria-hidden="true"></span>
        <span id="uxCrestTitle" class="ux-crest-title" data-ux-zh="${crestTitleZh}"></span>
        <span id="uxCrestModel" class="ux-crest-model">—</span>
        <span class="ux-crest-wing right" aria-hidden="true"></span>
      </div>
    `;
    topbar.appendChild(crestWrap);

    // 全站各页面共享「全屏显示 / 退出全屏」图标按钮（位于顶栏最右侧）
    const FULLSCREEN_ENTER_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>';
    const FULLSCREEN_EXIT_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>';
    const immBtn = document.createElement("button");
    immBtn.id = "scImmersiveToggle";
    immBtn.type = "button";
    immBtn.className = "ux-topbar-immersive-btn";

    const isNativeFullscreen = () => Boolean(document.fullscreenElement || document.webkitFullscreenElement);
    const isAppFullscreen = () => document.documentElement.dataset.scadaImmersive === "true" || isNativeFullscreen();

    const syncFullscreenButtonUi = (forcedActive = null) => {
      const active = typeof forcedActive === "boolean" ? forcedActive : isAppFullscreen();
      const label = tr(active ? "退出全屏" : "全屏显示");
      immBtn.classList.toggle("is-active", active);
      immBtn.setAttribute("aria-pressed", active ? "true" : "false");
      immBtn.title = label;
      immBtn.setAttribute("aria-label", label);
      immBtn.dataset.uxTitleZh = active ? "退出全屏" : "全屏显示";
      immBtn.innerHTML = active ? FULLSCREEN_EXIT_SVG : FULLSCREEN_ENTER_SVG;
    };

    let fsExiting = false;

    const enterFullscreen = async () => {
      fsExiting = false;
      document.documentElement.dataset.scadaImmersive = "true";
      document.documentElement.dataset.appFullscreen = "true";
      syncFullscreenButtonUi(true);
      const root = document.documentElement;
      const req = root.requestFullscreen || root.webkitRequestFullscreen;
      if (typeof req === "function" && !isNativeFullscreen()) {
        try {
          await req.call(root);
        } catch (_err) {
          // 无头或受限权限环境优雅保持页面内全屏态
        }
      }
      if (fsExiting && isNativeFullscreen()) {
        const exitFn = document.exitFullscreen || document.webkitExitFullscreen;
        if (typeof exitFn === "function") {
          try { await exitFn.call(document); } catch (_err) {}
        }
        syncFullscreenButtonUi(false);
      } else if (!fsExiting) {
        syncFullscreenButtonUi(true);
      }
      window.dispatchEvent(new Event("resize"));
    };

    const exitFullscreen = async () => {
      fsExiting = true;
      delete document.documentElement.dataset.scadaImmersive;
      delete document.documentElement.dataset.appFullscreen;
      syncFullscreenButtonUi(false);
      const exitFn = document.exitFullscreen || document.webkitExitFullscreen;
      if (typeof exitFn === "function" && isNativeFullscreen()) {
        try {
          await exitFn.call(document);
        } catch (_err) {}
      }
      syncFullscreenButtonUi(false);
      window.dispatchEvent(new Event("resize"));
    };

    immBtn.addEventListener("click", () => {
      if (isAppFullscreen()) {
        exitFullscreen();
      } else {
        enterFullscreen();
      }
    });

    const handleNativeFullscreenChange = () => {
      if (fsExiting) {
        if (isNativeFullscreen()) {
          const exitFn = document.exitFullscreen || document.webkitExitFullscreen;
          if (typeof exitFn === "function") {
            try { exitFn.call(document); } catch (_err) {}
          }
        }
        return;
      }
      if (!isNativeFullscreen() && document.documentElement.dataset.appFullscreen === "true") {
        // 用户按 Esc 或系统键退出原生全屏时自动同步页面状态
        delete document.documentElement.dataset.scadaImmersive;
        delete document.documentElement.dataset.appFullscreen;
        syncFullscreenButtonUi(false);
      } else if (isNativeFullscreen()) {
        document.documentElement.dataset.scadaImmersive = "true";
        document.documentElement.dataset.appFullscreen = "true";
        syncFullscreenButtonUi(true);
      }
      window.dispatchEvent(new Event("resize"));
    };
    document.addEventListener("fullscreenchange", handleNativeFullscreenChange);
    document.addEventListener("webkitfullscreenchange", handleNativeFullscreenChange);
    window.__syncFullscreenButtonUi = syncFullscreenButtonUi;
    syncFullscreenButtonUi();
    hubsWrap.appendChild(immBtn);

    topbar.appendChild(hubsWrap);

    // 全局点击外部或 Esc 收起悬浮面板（兼容内部按钮点击后自刷新导致原 SVG target 脱离 DOM 的场景）
    document.addEventListener("click", (event) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (target.isConnected === false) return;
      const path = typeof event.composedPath === "function" ? event.composedPath() : null;
      if (topbarHubInstances.some((h) => h.contains(target) || (path && path.includes(h)))) return;
      closeAllTopbarHubs();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeAllTopbarHubs();
    });

    // 监听语言、主题、模型与仿真模式切换，实时刷新胶囊读数与动态标签
    document.getElementById("langSelector")?.addEventListener("change", () => {
      setTimeout(() => {
        syncDynamicUxI18n(document);
        syncTopbarHubReadouts();
        window.__polarSidebarControl?.syncUi();
        window.__syncFullscreenButtonUi?.();
      }, 20);
    });
    document.getElementById("themeSelector")?.addEventListener("change", () => {
      setTimeout(() => {
        syncTopbarHubReadouts();
        renderDisplayHubSwatches(swatchesBox);
      }, 10);
    });
    document.getElementById("modelSelector")?.addEventListener("change", () => setTimeout(syncTopbarHubReadouts, 20));
    document.getElementById("simulationModeSelector")?.addEventListener("change", () => setTimeout(syncTopbarHubReadouts, 20));

    // 对仿真时钟、倍率与连接态节点建立零延迟观察，避免 1.2s 轮询造成胶囊显示滞后
    if (typeof MutationObserver === "function") {
      let readoutSyncRaf = 0;
      const scheduleReadoutSync = () => {
        if (readoutSyncRaf) return;
        readoutSyncRaf = requestAnimationFrame(() => {
          readoutSyncRaf = 0;
          syncTopbarHubReadouts();
        });
      };
      const clockObs = new MutationObserver(scheduleReadoutSync);
      ["simTime", "simSpeed", "overviewClockSpeed", "simState", "connectionText", "modelServiceState", "activeModelName"].forEach((id) => {
        const node = document.getElementById(id);
        if (node) clockObs.observe(node, { childList: true, characterData: true, subtree: true, attributes: true });
      });
    }

    syncDynamicUxI18n(topbar);
    syncTopbarHubReadouts();
    window.__polarSidebarControl?.syncUi();
    window.__syncUxI18n = () => {
      syncDynamicUxI18n(document);
      syncTopbarHubReadouts();
      window.__polarSidebarControl?.syncUi();
      window.__syncFullscreenButtonUi?.();
    };
  }

  function runActivePageEnhancementTick() {
    if (document.hidden) return;
    syncTopbarHubReadouts();
    const overviewActive = Boolean(document.querySelector('.page-section[data-page="overview"].is-active'));
    const diagramActive = Boolean(document.querySelector('.page-section[data-page="diagram"].is-active'));
    if (!overviewActive && !diagramActive) return;
    if (overviewActive) ensureOverviewLiveEnhancements();
    const metrics = extractLiveOverviewMetrics();
    if (overviewActive) updateOverviewLiveStripAndMeters(metrics);
    if (diagramActive) updateDiagramLiveEnhancements(metrics);
  }

  /**
   * 顶栏注入轻量 Ctrl+K 快捷入口按钮、全局快捷键与导航进度条监听
   */
  function initGlobalShortcutsAndChrome() {
    installFetchLatencyProbe();
    initSharedSidebarToggle();
    enhanceTopbarThemeQuickControls();
    ensurePerfPillAndAlertPopover();
    const utilityGroup = document.querySelector(".topbar-utility-group");
    if (utilityGroup && !document.getElementById("uxCommandPaletteButton")) {
      const btn = document.createElement("button");
      btn.id = "uxCommandPaletteButton";
      btn.type = "button";
      btn.className = "ux-palette-trigger";
      btn.title = `${tr("快捷命令")} (Ctrl+K)`;
      btn.innerHTML = `<span data-i18n-skip="true">Ctrl+K</span>`;
      btn.addEventListener("click", openCommandPalette);
      utilityGroup.prepend(btn);
    }
    initCompactTopbarHubs();
    enhanceAllHorizontalSplitters();
    enhanceHorizontalTabsScroll();
    enhanceTableFilterClearButtons();
    enhanceGenericTableCsvExports();
    enhanceCurveCanvases();
    enhanceDiagramSelectionActions();
    ensureOverviewLiveEnhancements();
    enhanceOverviewBottomTabs();
    enhanceDiagramHudAndMinimap();

    const pageMain = document.querySelector(".page-main");
    if (pageMain && typeof MutationObserver === "function") {
      let splitSyncRaf = 0;
      const splitObserver = new MutationObserver(() => {
        if (splitSyncRaf) return;
        splitSyncRaf = requestAnimationFrame(() => {
          splitSyncRaf = 0;
          enhanceAllHorizontalSplitters();
          enhanceHorizontalTabsScroll();
          enhanceTableFilterClearButtons();
          enhanceGenericTableCsvExports();
          enhanceCurveCanvases();
          enhanceDiagramSelectionActions();
          enhanceOverviewBottomTabs();
          runActivePageEnhancementTick();
        });
      });
      splitObserver.observe(pageMain, { childList: true });
    }

    document.querySelectorAll(".page-nav button[data-nav-page]").forEach((btn) => {
      btn.addEventListener("click", () => {
        flashTopProgress();
      });
    });
    const modelSel = document.getElementById("modelSelector");
    modelSel?.addEventListener("change", () => {
      flashTopProgress();
      overviewSparkHistory.length = 0;
      lastOverviewSig = "";
      lastDiagramHeatSig = "";
      const canvasHost = document.getElementById("modelDiagramCanvas");
      if (canvasHost) delete canvasHost.dataset.uxAutoSelectedOnce;
    });

    if (!liveEnhanceTimerId) {
      liveEnhanceTimerId = setInterval(runActivePageEnhancementTick, 1200);
      runActivePageEnhancementTick();
    }

    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && String(event.key).toLowerCase() === "k") {
        event.preventDefault();
        if (paletteDialog?.open) closeCommandPalette();
        else openCommandPalette();
        return;
      }
      if (event.altKey && !event.ctrlKey && !event.metaKey) {
        const digit = event.key === "0" ? 10 : Number(event.key);
        if (Number.isInteger(digit) && digit >= 1 && digit <= 10) {
          const navBtns = document.querySelectorAll(".page-nav button[data-nav-page]");
          const targetBtn = navBtns[digit - 1];
          if (targetBtn) {
            event.preventDefault();
            targetBtn.click();
          }
        }
        return;
      }
      if (event.key === "?" && !event.ctrlKey && !event.metaKey && !event.altKey) {
        const active = document.activeElement;
        const isTyping = active && (
          active.tagName === "INPUT"
          || active.tagName === "TEXTAREA"
          || active.tagName === "SELECT"
          || active.isContentEditable
        );
        if (!isTyping) {
          event.preventDefault();
          openShortcutsHelpDialog();
        }
      }
    });

    bindTableSorting();
    enhanceLogDetailDialog();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initGlobalShortcutsAndChrome, { once: true });
  } else {
    initGlobalShortcutsAndChrome();
  }
})();

/* === QINLING_UNIFIED_PREFS_START === */
/* 全平台统一「语言 + 界面风格」偏好切换控件（14 套标准主题 + 中/英/俄三语 + 跨 iframe 联动） */
(function (global) {
  "use strict";

  const THEMES = [
    // 浅色 6 套
    { id: "minimalist-light", group: "light", bg: "#F8FAFC", accent: "#2563EB", zh: "极简明亮", en: "Light", ru: "Светлая" },
    { id: "arctic-frost",     group: "light", bg: "#F0F9FF", accent: "#0284C7", zh: "极地冰霜", en: "Arctic", ru: "Арктика" },
    { id: "warm-paper",       group: "light", bg: "#FAF8F5", accent: "#B45309", zh: "暖纸阅读", en: "Warm", ru: "Тёплая" },
    { id: "slate-daylight",   group: "light", bg: "#F1F5F9", accent: "#4F46E5", zh: "岩灰日光", en: "Daylight", ru: "Дневная" },
    { id: "bento-grid",       group: "light", bg: "#F5F5F7", accent: "#0071E3", zh: "便当网格", en: "Bento", ru: "Бенто" },
    { id: "editorial",        group: "light", bg: "#FDFBF7", accent: "#1C1917", zh: "编辑杂志", en: "Editorial", ru: "Журнал" },
    // 暗色 8 套
    { id: "precision-dark",   group: "dark",  bg: "#0B0F19", accent: "#38BDF8", zh: "精密暗黑", en: "Dark", ru: "Тёмная" },
    { id: "ocean-slate",      group: "dark",  bg: "#0C1929", accent: "#22D3EE", zh: "深海蓝灰", en: "Ocean", ru: "Океан" },
    { id: "nord-dark",        group: "dark",  bg: "#242933", accent: "#88C0D0", zh: "北欧霜夜", en: "Nord", ru: "Норд" },
    { id: "industrial-amber", group: "dark",  bg: "#141210", accent: "#F59E0B", zh: "工业琥珀", en: "Amber", ru: "Янтарь" },
    { id: "glassmorphism",    group: "dark",  bg: "#0F172A", accent: "#60A5FA", zh: "极光毛玻璃", en: "Glass", ru: "Стекло" },
    { id: "sci-fi-cyan",      group: "dark",  bg: "#071022", accent: "#67E8F9", zh: "星际青岚", en: "Sci-Fi Cyan", ru: "Неон-циан" },
    { id: "sci-fi-purple",    group: "dark",  bg: "#090614", accent: "#C084FC", zh: "幻紫星云", en: "Sci-Fi Purple", ru: "Неон-пурпур" },
    { id: "sci-fi-matrix",    group: "dark",  bg: "#06120B", accent: "#34D399", zh: "矩阵翠绿", en: "Matrix", ru: "Матрица" },
  ];

  const THEME_MAP = Object.fromEntries(THEMES.map((t) => [t.id, t]));
  const THEME_ALIASES = {
    "ethereal-scifi": "sci-fi-cyan",
    "ethereal-aurora": "sci-fi-cyan",
    "celestial-aurora": "sci-fi-cyan",
    "celestial-mist": "arctic-frost",
    "sci-fi": "sci-fi-cyan",
    "neo-brutalism": "minimalist-light",
    "nordic-frost": "arctic-frost",
    "blueprint-light": "slate-daylight",
    "obsidian-amber": "industrial-amber",
    "nord-slate": "nord-dark",
    "sci-fi-crimson": "sci-fi-purple",
    "light": "minimalist-light",
    "dark": "precision-dark",
  };

  const LANGS = [
    { id: "zh-CN", label: "中文", code: "中" },
    { id: "en-US", label: "EN",   code: "EN" },
    { id: "ru-RU", label: "RU",   code: "RU" },
  ];

  const LABELS = {
    "zh-CN": { title: "语言与界面风格", light: "浅色", dark: "暗色" },
    "en-US": { title: "Language & Theme", light: "Light", dark: "Dark" },
    "ru-RU": { title: "Язык и тема", light: "Светлые", dark: "Тёмные" },
  };

  function normalizeTheme(id, fallback = "precision-dark") {
    const raw = String(id || "").trim();
    if (THEME_MAP[raw]) return raw;
    if (THEME_ALIASES[raw]) return THEME_ALIASES[raw];
    return THEME_MAP[fallback] ? fallback : "precision-dark";
  }

  function normalizeLang(lang, fallback = "zh-CN") {
    const raw = String(lang || "").trim();
    if (raw === "zh-CN" || raw === "en-US" || raw === "ru-RU") return raw;
    if (raw.toLowerCase().startsWith("en")) return "en-US";
    if (raw.toLowerCase().startsWith("ru")) return "ru-RU";
    if (raw.toLowerCase().startsWith("zh")) return "zh-CN";
    return fallback;
  }

  function ensureStyle() {
    if (document.getElementById("ql-prefs-style")) return;
    const style = document.createElement("style");
    style.id = "ql-prefs-style";
    style.textContent = `
.ql-prefs-mount{display:inline-flex;align-items:center;position:relative;flex-shrink:0}
.ql-prefs-btn{display:inline-flex !important;align-items:center !important;gap:5px !important;height:28px !important;min-height:28px !important;padding:0 8px !important;margin:0 !important;border-radius:6px !important;border:1px solid var(--border-color,rgba(148,163,184,0.26)) !important;background:var(--bg-subtle,rgba(148,163,184,0.12)) !important;color:var(--text-primary,inherit) !important;font:600 12px/1 var(--font-ui,var(--font-sans,"Inter","Microsoft YaHei",system-ui,sans-serif)) !important;cursor:pointer !important;white-space:nowrap !important;box-shadow:none !important;transition:border-color 140ms ease,background 140ms ease,color 140ms ease !important}
.ql-prefs-btn:hover,.ql-prefs-btn[aria-expanded="true"]{border-color:var(--accent,#38BDF8) !important;color:var(--accent,#38BDF8) !important;background:var(--bg-hover,rgba(56,189,248,0.12)) !important}
.ql-prefs-dot{width:8px;height:8px;border-radius:50%;flex-shrink:0;box-shadow:0 0 0 2px rgba(148,163,184,0.22)}
.ql-prefs-globe{width:14px;height:14px;flex-shrink:0;stroke:currentColor;fill:none;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round;opacity:.88}
.ql-prefs-code{font-size:11.5px;font-weight:600;letter-spacing:.02em;min-width:14px;text-align:center}
.ql-prefs-caret{width:11px;height:11px;flex-shrink:0;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;opacity:.65;transition:transform 150ms ease}
.ql-prefs-btn[aria-expanded="true"] .ql-prefs-caret{transform:rotate(180deg);opacity:1}
.ql-prefs-pop{position:fixed;z-index:99999;width:276px;max-width:calc(100vw - 16px);padding:8px;border-radius:10px;border:1px solid var(--border-strong,var(--border-color,rgba(148,163,184,0.28)));background:var(--bg-surface-solid,var(--bg-surface,#111827));color:var(--text-primary,#F8FAFC);box-shadow:0 16px 40px rgba(2,6,23,0.42);backdrop-filter:blur(14px);font-family:var(--font-ui,var(--font-sans,"Inter","Microsoft YaHei",system-ui,sans-serif));box-sizing:border-box}
.ql-prefs-pop[hidden]{display:none !important}
.ql-prefs-lang{display:grid;grid-template-columns:repeat(3,1fr);gap:3px;padding:3px;border-radius:7px;background:var(--bg-subtle,rgba(148,163,184,0.12));margin-bottom:8px}
.ql-prefs-lang-btn{height:26px !important;min-height:26px !important;padding:0 4px !important;margin:0 !important;border:0 !important;border-radius:5px !important;background:transparent !important;color:var(--text-secondary,#94A3B8) !important;font:600 12px/1 inherit !important;cursor:pointer !important;box-shadow:none !important;transition:background 120ms ease,color 120ms ease !important}
.ql-prefs-lang-btn:hover{color:var(--text-primary,#F8FAFC) !important;background:rgba(148,163,184,0.14) !important}
.ql-prefs-lang-btn.is-active{background:var(--accent,#38BDF8) !important;color:var(--accent-contrast,#0B0F19) !important}
.ql-prefs-group-lbl{font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--text-tertiary,var(--text-secondary,#94A3B8));padding:4px 2px 4px;line-height:1.2}
.ql-prefs-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;margin-bottom:6px}
.ql-prefs-grid:last-of-type{margin-bottom:0}
.ql-prefs-item{display:flex !important;align-items:center !important;gap:6px !important;height:28px !important;min-height:28px !important;padding:0 7px !important;margin:0 !important;border-radius:6px !important;border:1px solid var(--border-color,rgba(148,163,184,0.2)) !important;background:var(--bg-subtle,rgba(148,163,184,0.08)) !important;color:var(--text-primary,#F8FAFC) !important;font:500 11.5px/1 inherit !important;text-align:left !important;cursor:pointer !important;overflow:hidden !important;box-shadow:none !important;transition:border-color 120ms ease,background 120ms ease !important}
.ql-prefs-item:hover{border-color:var(--accent,#38BDF8) !important}
.ql-prefs-item.is-active{border-color:var(--accent,#38BDF8) !important;background:var(--bg-selected,rgba(56,189,248,0.16)) !important;font-weight:600 !important}
.ql-prefs-sw{display:inline-flex;align-items:center;flex-shrink:0;gap:1px}
.ql-prefs-sw i{display:inline-block;width:9px;height:9px;border-radius:50%;border:1px solid rgba(148,163,184,0.35)}
.ql-prefs-sw i:last-child{margin-left:-3px}
.ql-prefs-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0}
.ql-prefs-foot{margin-top:7px;padding-top:7px;border-top:1px solid var(--border-color,rgba(148,163,184,0.2));display:flex;align-items:center;gap:6px;flex-wrap:wrap}
html[data-ql-embedded="1"] .ql-prefs-mount,
html[data-ql-embedded="1"] #portal-ai-btn,
html[data-ql-embedded="1"] #open-ai-assistant,
html[data-ql-embedded="1"] .pas-ai-trigger-btn,
html[data-ql-embedded="1"] .pas-ai-fab,
html[data-ql-embedded="1"] #topbarAiAssistantBtn,
html[data-ql-embedded="1"] #aiAssistantBtn,
html[data-ql-embedded="1"] #aiFabBtn,
html[data-ql-embedded="1"] #btn-ai-assist,
html[data-ql-embedded="1"] #ai-assistant-fab,
html[data-ql-embedded="1"] #aiFabWrap,
html[data-ql-embedded="1"] #topbar-ai-assistant,
html[data-ql-embedded="1"] .polar-ai-trigger,
html[data-ql-embedded="1"] .polar-ai-fab,
html[data-ql-embedded="1"] #polarAiFab{display:none !important}
`;
    document.head.appendChild(style);
  }

  function detectEmbedded() {
    let embedded = false;
    try { embedded = window.self !== window.top; } catch (_) { embedded = true; }
    if (embedded) document.documentElement.dataset.qlEmbedded = "1";
    else delete document.documentElement.dataset.qlEmbedded;
    return embedded;
  }

  function mount(opts) {
    ensureStyle();
    detectEmbedded();
    const mountEl = typeof opts.mountEl === "string" ? document.querySelector(opts.mountEl) : opts.mountEl;
    if (!mountEl) return null;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ql-prefs-btn";
    btn.setAttribute("aria-haspopup", "dialog");
    btn.setAttribute("aria-expanded", "false");
    btn.innerHTML =
      '<span class="ql-prefs-dot" aria-hidden="true"></span>' +
      '<svg class="ql-prefs-globe" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>' +
      '<span class="ql-prefs-code">中</span>' +
      '<svg class="ql-prefs-caret" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

    mountEl.innerHTML = "";
    mountEl.classList.add("ql-prefs-mount");
    mountEl.appendChild(btn);

    const pop = document.createElement("div");
    pop.className = "ql-prefs-pop";
    pop.setAttribute("role", "dialog");
    pop.hidden = true;
    document.body.appendChild(pop);

    const getCurLang = () => normalizeLang(opts.getLang ? opts.getLang() : document.documentElement.lang);
    const getCurTheme = () => normalizeTheme(opts.getTheme ? opts.getTheme() : document.documentElement.getAttribute("data-theme"));

    function themeLabel(t, lang) {
      if (lang === "en-US") return t.en;
      if (lang === "ru-RU") return t.ru;
      return t.zh;
    }

    function render() {
      const lang = getCurLang();
      const theme = getCurTheme();
      const tMeta = THEME_MAP[theme] || THEMES[0];
      const lbl = LABELS[lang] || LABELS["zh-CN"];
      const lObj = LANGS.find((x) => x.id === lang) || LANGS[0];

      btn.title = `${lbl.title} · ${themeLabel(tMeta, lang)} / ${lObj.label}`;
      btn.querySelector(".ql-prefs-dot").style.background = tMeta.accent;
      btn.querySelector(".ql-prefs-code").textContent = lObj.code;

      const lightHtml = THEMES.filter((t) => t.group === "light").map((t) =>
        `<button type="button" class="ql-prefs-item${t.id === theme ? " is-active" : ""}" data-ql-theme="${t.id}" title="${themeLabel(t, lang)}">` +
        `<span class="ql-prefs-sw"><i style="background:${t.bg}"></i><i style="background:${t.accent}"></i></span>` +
        `<span class="ql-prefs-name">${themeLabel(t, lang)}</span></button>`
      ).join("");
      const darkHtml = THEMES.filter((t) => t.group === "dark").map((t) =>
        `<button type="button" class="ql-prefs-item${t.id === theme ? " is-active" : ""}" data-ql-theme="${t.id}" title="${themeLabel(t, lang)}">` +
        `<span class="ql-prefs-sw"><i style="background:${t.bg}"></i><i style="background:${t.accent}"></i></span>` +
        `<span class="ql-prefs-name">${themeLabel(t, lang)}</span></button>`
      ).join("");

      const langHtml = LANGS.map((l) =>
        `<button type="button" class="ql-prefs-lang-btn${l.id === lang ? " is-active" : ""}" data-ql-lang="${l.id}">${l.label}</button>`
      ).join("");

      const foot = typeof opts.renderFooter === "function" ? opts.renderFooter(lang, theme) : "";
      pop.innerHTML =
        `<div class="ql-prefs-lang" role="group" aria-label="Language">${langHtml}</div>` +
        `<div class="ql-prefs-group-lbl">${lbl.light}</div><div class="ql-prefs-grid">${lightHtml}</div>` +
        `<div class="ql-prefs-group-lbl">${lbl.dark}</div><div class="ql-prefs-grid">${darkHtml}</div>` +
        (foot ? `<div class="ql-prefs-foot">${foot}</div>` : "");

      if (typeof opts.onFooterMounted === "function") opts.onFooterMounted(pop, close);
    }

    function position() {
      const r = btn.getBoundingClientRect();
      const popW = 276;
      let left = r.right - popW;
      if (left < 8) left = 8;
      if (left + popW > window.innerWidth - 8) left = Math.max(8, window.innerWidth - popW - 8);
      let top = r.bottom + 6;
      pop.style.left = `${Math.round(left)}px`;
      pop.style.top = `${Math.round(top)}px`;
      const pr = pop.getBoundingClientRect();
      if (pr.bottom > window.innerHeight - 8) {
        top = Math.max(8, r.top - pr.height - 6);
        pop.style.top = `${Math.round(top)}px`;
      }
    }

    function open() {
      render();
      pop.hidden = false;
      btn.setAttribute("aria-expanded", "true");
      position();
    }

    function close() {
      if (pop.hidden) return;
      pop.hidden = true;
      btn.setAttribute("aria-expanded", "false");
    }

    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (pop.hidden) open();
      else close();
    });

    pop.addEventListener("click", (ev) => {
      const lBtn = ev.target?.closest?.("[data-ql-lang]");
      if (lBtn) {
        ev.stopPropagation();
        const nextLang = lBtn.getAttribute("data-ql-lang");
        if (opts.setLang) opts.setLang(nextLang, { source: "user" });
        render();
        return;
      }
      const tBtn = ev.target?.closest?.("[data-ql-theme]");
      if (tBtn) {
        ev.stopPropagation();
        const nextTheme = tBtn.getAttribute("data-ql-theme");
        if (opts.setTheme) opts.setTheme(nextTheme, { source: "user" });
        render();
      }
    });

    document.addEventListener("click", (ev) => {
      if (pop.hidden) return;
      if (!pop.contains(ev.target) && !btn.contains(ev.target)) close();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") close();
    });
    window.addEventListener("resize", () => { if (!pop.hidden) position(); });

    if (opts.listenMessage !== false) {
      window.addEventListener("message", (ev) => {
        const data = ev?.data;
        if (!data || data.type !== "qinling:sync-prefs") return;
        if (data.theme && opts.setTheme) {
          const nt = normalizeTheme(data.theme, getCurTheme());
          if (nt !== getCurTheme()) opts.setTheme(nt, { source: "portal" });
        }
        if (data.lang && opts.setLang) {
          const nl = normalizeLang(data.lang, getCurLang());
          if (nl !== getCurLang()) opts.setLang(nl, { source: "portal" });
        }
        render();
      });
    }

    render();
    return { sync: render, open, close, btn, pop };
  }

  global.QinlingPrefs = { THEMES, THEME_MAP, THEME_ALIASES, LANGS, normalizeTheme, normalizeLang, mount };
})(window);

(function mountSimulatorUnifiedPrefs() {
  function boot() {
    if (!window.QinlingPrefs) return;
    const hub = document.getElementById("uxDisplayHub");
    const parent = hub?.parentElement || document.querySelector(".topbar-actions, .topbar-right, .topbar-hubs");
    if (!parent || document.querySelector(".ql-prefs-mount")) return;
    if (hub) hub.style.display = "none";
    const host = document.createElement("div");
    host.className = "ql-prefs-mount";
    if (hub) parent.insertBefore(host, hub);
    else parent.appendChild(host);

    const setT = (next) => {
      const nt = window.QinlingPrefs.normalizeTheme(next, "minimalist-light");
      const sel = document.getElementById("themeSelector");
      if (sel) {
        sel.value = nt;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      } else {
        document.documentElement.dataset.theme = nt;
        try { localStorage.setItem("polarUiTheme", nt); } catch (_) {}
      }
    };
    const setL = (next) => {
      const nl = window.QinlingPrefs.normalizeLang(next, "zh-CN");
      const sel = document.getElementById("langSelector");
      if (sel) {
        sel.value = nl;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      } else {
        document.documentElement.lang = nl;
        try { localStorage.setItem("polarUiLang", nl); } catch (_) {}
      }
    };
    const widget = window.QinlingPrefs.mount({
      mountEl: host,
      getTheme: () => document.documentElement.dataset.theme || localStorage.getItem("polarUiTheme") || "minimalist-light",
      setTheme: setT,
      getLang: () => document.getElementById("langSelector")?.value || localStorage.getItem("polarUiLang") || document.documentElement.lang || "zh-CN",
      setLang: setL,
      renderFooter: (lang) => {
        const lbl = lang === "en-US" ? "Command Palette (Ctrl+K)" : lang === "ru-RU" ? "Команды (Ctrl+K)" : "命令面板 (Ctrl+K)";
        return '<button type="button" class="ql-prefs-item" data-ql-sim-cmdk="1" style="flex:1;justify-content:center">' + lbl + "</button>";
      },
      onFooterMounted: (pop, close) => {
        pop.querySelector("[data-ql-sim-cmdk]")?.addEventListener("click", () => {
          close();
          document.getElementById("uxCommandPaletteButton")?.click();
        });
      },
    });
    document.getElementById("themeSelector")?.addEventListener("change", () => widget?.sync());
    document.getElementById("langSelector")?.addEventListener("change", () => widget?.sync());
  }
  const run = () => { boot(); setTimeout(boot, 250); setTimeout(boot, 700); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run, { once: true });
  else run();
})();
/* === QINLING_UNIFIED_PREFS_END === */
