/**
 * 极地微电网模拟台 · 多学员分组演练与自动打分模块（/drills）
 * 升级特性：
 * 1. setActive 幂等守卫 + document.hidden 后台停轮询 + 失败退避防 Toast 刷屏；
 * 2. AbortController 超时与 epoch 版本号防旧轮询回滚新操作；
 * 3. <select>/复选框/表格增量签名更新（聚焦不重写），彻底消除 1.5s 下拉闪关与丢焦点；
 * 4. 顶栏演练速览浮层（留在当前大屏/接线图直接切组巡检）、工况预设下拉、编辑态指示与取消、侧栏在考角标与三语实时重绘。
 */
(function initDrillAssessmentModule() {
  if (typeof document === "undefined" || typeof window === "undefined") return;

  const REFRESH_INTERVAL_MS = 1500;
  const BACKGROUND_POLL_MS = 5000;
  const FETCH_TIMEOUT_MS = 10000;

  const WEATHER_PRESETS = Object.freeze({
    blizzard: { wind: 27.0, solar: 0.0, temp: -36.0, label: "暴风雪切出" },
    polar_night: { wind: 0.8, solar: 0.0, temp: -42.0, label: "极夜极寒静风" },
    cold_gale: { wind: 13.5, solar: 120.0, temp: -28.0, label: "寒潮强风高发" },
    polar_day: { wind: 6.5, solar: 620.0, temp: -6.0, label: "极昼晴好微风" },
    cold_wave: { wind: 9.0, solar: 40.0, temp: -34.0, label: "低气压寒流" },
  });

  const get = (id) => document.getElementById(id);
  const tr = (phrase) => (typeof translatePhrase === "function" ? translatePhrase(phrase) : phrase);
  const apiBase = () => (typeof controlPlaneApiBase === "string" && controlPlaneApiBase ? controlPlaneApiBase.replace(/\/$/, "") : "");

  /**
   * 兼容非 HTTPS（局域网 HTTP）与原生 <dialog open> Top Layer 的安全剪贴板复制。
   */
  async function safeCopyText(rawText) {
    const val = String(rawText ?? "");
    if (!val) return false;
    if (typeof window.__polarSafeCopyText === "function") {
      return Boolean(await window.__polarSafeCopyText(val));
    }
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
        // 非安全上下文或权限受限时回退至 execCommand
      }
    }
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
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

  let isActive = false;
  let activeTab = "live";
  let refreshTimerId = null;
  let bgPollTimerId = null;
  let refreshInFlight = false;
  let pollController = null;
  let overviewEpoch = 0;
  let consecutivePollErrors = 0;
  let latestOverview = null;
  let selectedGroupIds = new Set();
  let hasInitializedGroupSelection = false;
  let selectedSessionId = "";
  let editingGroupId = "";
  let editingScenarioId = "";
  let boundRoot = null;
  let topbarBound = false;

  function toast(message, kind = "info", duration = 2600) {
    if (typeof showUiToast === "function") {
      showUiToast(message, kind, duration);
    }
  }

  async function confirmDanger(title, message, targetLabel = "") {
    if (typeof confirmDangerousAction === "function") {
      return confirmDangerousAction({ title, message, target: targetLabel });
    }
    if (typeof window.showDangerConfirm === "function") {
      return window.showDangerConfirm({ title, message, target: targetLabel });
    }
    return window.confirm(`${title}\n${message}`);
  }

  function escapeText(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function apiJson(path, { method = "GET", body = null, timeoutMs = FETCH_TIMEOUT_MS, signal = null } = {}) {
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    let timer = null;
    if (controller) {
      timer = setTimeout(() => controller.abort(), timeoutMs);
      if (signal) {
        if (signal.aborted) controller.abort();
        else signal.addEventListener("abort", () => controller.abort(), { once: true });
      }
    }
    try {
      const opts = { method, headers: { Accept: "application/json" } };
      if (controller) opts.signal = controller.signal;
      if (body !== null) {
        opts.headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(body);
      }
      const resp = await fetch(`${apiBase()}${path}`, opts);
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.error || `HTTP ${resp.status}`);
      }
      return data;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function abortInFlightPoll() {
    if (pollController) {
      try { pollController.abort(); } catch (_e) {}
      pollController = null;
    }
  }

  function formatRestoreTime(metrics) {
    if (!metrics) return "—";
    if (!metrics.outage_detected) return tr("未失电");
    if (metrics.restored && metrics.restore_sim_minutes !== null && metrics.restore_sim_minutes !== undefined) {
      return `${Number(metrics.restore_sim_minutes).toFixed(1)} min (${Number(metrics.restore_wall_seconds || 0).toFixed(0)}s)`;
    }
    return tr("未恢复");
  }

  function localizeNote(entry) {
    if (!entry) return "—";
    const key = entry.note_key || "";
    const p = entry.note_params || {};
    const lang = (document.documentElement.lang || "zh-CN").toLowerCase();
    if (lang.startsWith("zh")) return entry.note || "—";
    if (lang.startsWith("ru")) {
      const ru = {
        no_outage: "Потерь питания не зафиксировано",
        unrestored: "Питание не восстановлено к окончанию учений",
        restored_fast: `Питание восстановлено за ${p.min ?? 0} мин (в норме)`,
        restored_over: `Восстановление ${p.min ?? 0} мин (+${p.over ?? 0} мин сверх нормы)`,
        no_violation: "0 нарушений границ напряжения/SOC",
        has_violation: `Зафиксировано ${p.count ?? 0} нарушений границ`,
        no_renewable: "Нет доступной генерации ВИЭ (макс. балл)",
        curt_good: `Ограничение ВИЭ ${p.pct ?? 0}% (эффективно)`,
        curt_high: `Ограничение ВИЭ ${p.pct ?? 0}% (есть резерв)`,
        fuel_zero: "Нулевой расход топлива (отлично)",
        fuel_good: `Расход ${p.liters ?? 0} л (${p.intensity ?? 0} л/кВт·ч)`,
        fuel_high: `Расход ${p.liters ?? 0} л (${p.intensity ?? 0} л/кВт·ч), усильте СНЭ/H2`,
      };
      return ru[key] || entry.note || "—";
    }
    const en = {
      no_outage: "Zero supply outage throughout drill",
      unrestored: "Supply remained unrestored at finish",
      restored_fast: `Restored within ${p.min ?? 0} sim min (full score)`,
      restored_over: `Restored in ${p.min ?? 0} sim min (+${p.over ?? 0} min over grace)`,
      no_violation: "0 voltage / overload / SOC limit violations",
      has_violation: `${p.count ?? 0} limit violations recorded`,
      no_renewable: "No available wind/PV (full score)",
      curt_good: `Curtailment ${p.pct ?? 0}% (well utilized)`,
      curt_high: `Curtailment ${p.pct ?? 0}% (excess green power available)`,
      fuel_zero: "Near-zero diesel fuel consumed",
      fuel_good: `Fuel ${p.liters ?? 0} L (${p.intensity ?? 0} L/kWh, economical)`,
      fuel_high: `Fuel ${p.liters ?? 0} L (${p.intensity ?? 0} L/kWh), prioritize BESS/H2`,
    };
    return en[key] || entry.note || "—";
  }

  function gradeClass(scoreVal) {
    const n = Number(scoreVal || 0);
    if (n >= 90) return "is-grade-a";
    if (n >= 80) return "is-grade-b";
    if (n >= 60) return "is-grade-c";
    return "is-grade-d";
  }

  function formatTraineeLinkBadge(link) {
    if (!link || !link.online) {
      return `<span class="drill-link-pill is-offline">${escapeText(tr("未接入"))}</span>`;
    }
    const modeMap = {
      closed_loop: tr("在线 · 闭环"),
      open_loop: tr("在线 · 开环"),
      manual: link.receive_active ? tr("在线 · 接收中") : tr("在线 · 待命"),
    };
    const label = modeMap[link.renewable_mode] || tr("在线");
    const cls = link.renewable_mode === "closed_loop" ? "is-auto" : "is-online";
    const sub = link.command_count > 0 ? `<small class="drill-sub-text">${escapeText(tr("指令"))} ${link.command_count}</small>` : "";
    return `<span class="drill-link-pill ${cls}">${escapeText(label)}</span>${sub}`;
  }

  function syncSidebarDrillIndicator(activeSession) {
    const navBtn = document.querySelector('.page-nav button[data-nav-page="drills"]');
    if (!navBtn) return;
    navBtn.classList.toggle("has-drill-live", Boolean(activeSession));
    navBtn.classList.remove("has-drill-attention");
  }

  async function patrolGroupModel(modelId, targetPage = "") {
    if (!modelId) return;
    if (typeof setActiveModel === "function") {
      try {
        await setActiveModel(modelId, true);
      } catch (err) {
        toast(`${tr("切换模型失败")}：${err.message}`, "error", 3200);
        return;
      }
    }
    if (targetPage) {
      if (typeof showPage === "function") {
        showPage(targetPage);
      } else {
        document.querySelector(`.page-nav button[data-nav-page="${targetPage}"]`)?.click();
      }
    }
    toast(`${tr("已切换至小组模型")} ${modelId}`, "info", 2200);
  }

  function renderTopbarDrillBadge(data) {
    const badge = get("topbarDrillBadge");
    const textEl = get("topbarDrillBadgeText");
    const hub = get("uxDrillHub");
    const pop = get("uxDrillQuickPopover");
    if (!badge || !textEl) return;

    if (!topbarBound) {
      topbarBound = true;
      badge.addEventListener("dblclick", () => {
        if (typeof showPage === "function") showPage("drills");
      });
      if (pop && pop.dataset.uxDrillPopBound !== "true") {
        pop.dataset.uxDrillPopBound = "true";
        pop.addEventListener("click", async (event) => {
          const t = event.target instanceof Element ? event.target : null;
          if (!t) return;
          const jumpDrills = t.closest("[data-drill-pop-open]");
          if (jumpDrills) {
            if (typeof showPage === "function") showPage("drills");
            hub?.classList.remove("is-open", "is-pinned");
            return;
          }
          const sampleBtn = t.closest("[data-drill-pop-sample]");
          if (sampleBtn) {
            sampleBtn.disabled = true;
            try {
              const res = await apiJson("/api/drills/sessions/sample", { method: "POST", body: {} });
              overviewEpoch += 1;
              renderAll(res);
              toast(tr("已刷新实时采样与得分"), "ok", 1600);
            } catch (err) {
              toast(err.message, "error");
            } finally {
              sampleBtn.disabled = false;
            }
            return;
          }
          const switchBtn = t.closest("[data-drill-pop-switch-model]");
          if (switchBtn) {
            const mid = switchBtn.dataset.drillPopSwitchModel || "";
            const page = switchBtn.dataset.drillPopPage || "";
            hub?.classList.remove("is-open", "is-pinned");
            await patrolGroupModel(mid, page);
          }
        });
      }
    }

    const active = data?.active_session || null;
    syncSidebarDrillIndicator(active);
    if (!active) {
      badge.hidden = true;
      if (hub) hub.hidden = true;
      return;
    }

    const groups = [...(active.groups || [])].sort((a, b) => Number(a.rank || 99) - Number(b.rank || 99));
    const onlineCnt = groups.filter((g) => g.trainee_link?.online).length;
    const maxElapsed = groups.reduce((acc, g) => Math.max(acc, Number(g.metrics?.sim_elapsed_minutes || 0)), 0);
    const remain = Math.max(0, Number(active.duration_minutes || 30) - maxElapsed);
    textEl.textContent = `${tr("演练中")} · ${onlineCnt}/${groups.length} · ${tr("剩")}${remain.toFixed(0)}m`;
    badge.title = `${active.title} (${active.scenario_name}) · ${onlineCnt}/${groups.length} ${tr("在线")}`;
    badge.classList.remove("is-attention");
    badge.classList.add("is-running");
    badge.hidden = false;
    if (hub) hub.hidden = false;

    if (pop) {
      const curModel = typeof state !== "undefined" ? String(state?.activeModelId || "") : "";
      const popSig = `${active.id}|${onlineCnt}|${remain.toFixed(0)}|${curModel}|${document.documentElement.lang}|${groups.map((g) => `${g.group_id}:${g.score?.total_score}:${g.trainee_link?.online}:${g.trainee_link?.renewable_mode}`).join(",")}`;
      if (pop.dataset.renderSig !== popSig) {
        pop.dataset.renderSig = popSig;
        pop.innerHTML = `
          <div class="ux-hub-popover-head">
            <span class="ux-hub-popover-title">${escapeText(active.scenario_name)}</span>
            <span class="ux-hub-popover-meta">${escapeText(tr("剩"))} ${remain.toFixed(0)}m</span>
          </div>
          <div class="drill-pop-list">
            ${groups
              .map((g) => {
                const isCur = curModel && g.model_id === curModel;
                const onlineCls = g.trainee_link?.online ? "is-online" : "is-offline";
                return `
                  <div class="drill-pop-row ${isCur ? "is-current" : ""}">
                    <div class="drill-pop-info">
                      <span class="drill-pop-dot ${onlineCls}" aria-hidden="true"></span>
                      <strong>#${escapeText(g.rank)} ${escapeText(g.group_name)}</strong>
                      <small class="mono-cell">${escapeText(g.model_id)}</small>
                    </div>
                    <div class="drill-pop-actions">
                      <span class="drill-score-badge ${gradeClass(g.score?.total_score)}">${Number(g.score?.total_score || 0).toFixed(1)}</span>
                      <button type="button" class="compact-action-btn" data-drill-pop-switch-model="${escapeText(g.model_id)}" title="${escapeText(tr("留在当前页切换至此小组模型"))}">${escapeText(tr("巡视"))}</button>
                    </div>
                  </div>
                `;
              })
              .join("")}
          </div>
          <div class="ux-hub-actions">
            <button type="button" class="compact-action-btn" data-drill-pop-sample>${escapeText(tr("立即采样"))}</button>
            <button type="button" class="compact-action-btn primary" data-drill-pop-open>${escapeText(tr("演练监控台"))}</button>
          </div>
        `;
      }
    }
  }

  function setActiveTab(tabKey) {
    const valid = ["live", "setup", "reports"];
    activeTab = valid.includes(tabKey) ? tabKey : "live";
    document.querySelectorAll("[data-drill-tab]").forEach((btn) => {
      const matched = btn.dataset.drillTab === activeTab;
      btn.classList.toggle("is-active", matched);
      btn.setAttribute("aria-selected", matched ? "true" : "false");
    });
    document.querySelectorAll("[data-drill-pane]").forEach((pane) => {
      pane.hidden = pane.dataset.drillPane !== activeTab;
    });
    if (latestOverview) {
      renderActiveTabOnly(latestOverview, { force: true });
    }
  }

  function renderSummaryBar(data) {
    const sum = data?.summary || {};
    const active = data?.active_session || null;
    const setTxt = (id, val) => {
      const node = get(id);
      if (node && node.textContent !== String(val)) node.textContent = String(val);
    };
    setTxt("drillSummaryStatus", active ? tr("演练进行中") : tr("待命"));
    const statusEl = get("drillSummaryStatus");
    if (statusEl) {
      statusEl.className = `drill-status-pill ${active ? "is-running" : "is-idle"}`;
    }
    setTxt("drillSummaryGroups", `${sum.group_count || 0}`);
    setTxt("drillSummaryOnline", `${sum.online_trainee_count || 0} / ${sum.group_count || 0}`);
    setTxt("drillSummaryScenarios", `${sum.scenario_count || 0}`);
    setTxt("drillSummarySessions", `${sum.finished_session_count || 0}`);
    setTxt("drillSummaryActiveTitle", active ? `${active.title}` : "—");

    const finishBtn = get("drillFinishBtn");
    const sampleBtn = get("drillSampleNowBtn");
    if (finishBtn) finishBtn.disabled = !active;
    if (sampleBtn) sampleBtn.disabled = !active;

    renderTopbarDrillBadge(data);
  }

  function syncSelectOptions(selectEl, options, { preferredValue = "", force = false } = {}) {
    if (!selectEl) return;
    const optionsKey = JSON.stringify(options);
    if (!force && selectEl.dataset.optionsKey === optionsKey) return;
    if (!force && selectEl.matches(":focus")) return;
    const prev = preferredValue || selectEl.value;
    selectEl.innerHTML = options
      .map((o) => `<option value="${escapeText(o.value)}">${escapeText(o.label)}</option>`)
      .join("");
    selectEl.dataset.optionsKey = optionsKey;
    if (prev && options.some((o) => o.value === prev)) {
      selectEl.value = prev;
    } else if (options.length) {
      selectEl.value = options[0].value;
    }
  }

  function renderLaunchSelectors(data, { force = false } = {}) {
    const scenarios = data?.scenarios || [];
    const groups = data?.groups || [];

    const scnSel = get("drillLaunchScenarioSelect");
    if (scnSel) {
      const opts = scenarios.map((s) => ({
        value: s.id,
        label: `${s.name} (${tr(s.difficulty || "中级")})`,
      }));
      syncSelectOptions(scnSel, opts, { force });
      const chosen = scenarios.find((s) => s.id === scnSel.value) || scenarios[0];
      const durInput = get("drillLaunchDuration");
      if (durInput && chosen && !durInput.dataset.userEdited && !durInput.matches(":focus")) {
        durInput.value = String(chosen.duration_minutes || 30);
      }
    }

    // 仅首次默认全选，避免用户手动清空选择后被定时器强制弹回
    if (!hasInitializedGroupSelection && groups.length) {
      groups.forEach((g) => selectedGroupIds.add(g.id));
      hasInitializedGroupSelection = true;
    } else {
      const validIds = new Set(groups.map((g) => g.id));
      Array.from(selectedGroupIds).forEach((id) => {
        if (!validIds.has(id)) selectedGroupIds.delete(id);
      });
    }

    const groupPicker = get("drillLaunchGroupPicker");
    if (groupPicker) {
      const chipsKey = JSON.stringify([
        document.documentElement.lang,
        groups.map((g) => [g.id, g.name, g.model_id, g.service_state, Boolean(g.trainee_link?.online), selectedGroupIds.has(g.id)]),
      ]);
      if (force || groupPicker.dataset.optionsKey !== chipsKey) {
        groupPicker.dataset.optionsKey = chipsKey;
        groupPicker.innerHTML = groups.length
          ? groups
              .map((g) => {
                const checked = selectedGroupIds.has(g.id) ? "checked" : "";
                const stateCls = g.service_state === "running" ? "is-ok" : "is-muted";
                const onlineDot = g.trainee_link?.online
                  ? `<i class="drill-chip-online-dot" title="${escapeText(tr("在线"))}"></i>`
                  : "";
                return `
                  <label class="drill-group-chip ${checked ? "is-checked" : ""}">
                    <input type="checkbox" data-drill-pick-group="${escapeText(g.id)}" ${checked} />
                    ${onlineDot}
                    <span class="drill-chip-name">${escapeText(g.name)}</span>
                    <small class="drill-chip-model ${stateCls}">${escapeText(g.model_id)}</small>
                  </label>
                `;
              })
              .join("")
          : `<span class="drill-empty-inline">—</span>`;
      }
    }

    const startBtn = get("drillStartBtn");
    if (startBtn && !startBtn.dataset.busy) {
      startBtn.disabled = groups.length === 0 || scenarios.length === 0;
    }
  }

  function renderLiveMonitor(data, { force = false } = {}) {
    const tbody = get("drillLiveTableBody");
    const active = data?.active_session || null;
    const headMeta = get("drillLiveSessionMeta");
    if (!tbody) return;

    if (!active) {
      if (headMeta) headMeta.textContent = tr("暂无进行中的演练场次");
      const emptySig = `empty|${document.documentElement.lang}`;
      if (force || tbody.dataset.renderSig !== emptySig) {
        tbody.dataset.renderSig = emptySig;
        tbody.innerHTML = `<tr><td colspan="11" class="drill-empty-cell">${escapeText(tr("暂无进行中的演练场次"))}</td></tr>`;
      }
      return;
    }

    if (headMeta) {
      headMeta.textContent = `${active.scenario_name} · ${active.started_at} · ${tr("目标时长")} ${active.duration_minutes} min`;
    }

    const groups = [...(active.groups || [])].sort((a, b) => Number(a.rank || 99) - Number(b.rank || 99));
    const sig = JSON.stringify([
      document.documentElement.lang,
      active.id,
      groups.map((g) => [
        g.group_id, g.rank, g.model_id, g.trainee_link?.online, g.trainee_link?.renewable_mode,
        g.trainee_link?.command_count, g.metrics?.last_simu_time, g.metrics?.sim_elapsed_minutes,
        g.metrics?.violation_count, g.metrics?.curtailment_rate_pct, g.metrics?.fuel_liters,
        g.metrics?.outage_detected, g.metrics?.restored, g.score?.total_score,
      ]),
    ]);
    if (!force && tbody.dataset.renderSig === sig) return;
    tbody.dataset.renderSig = sig;

    tbody.innerHTML = groups
      .map((g) => {
        const m = g.metrics || {};
        const s = g.score || {};
        return `
          <tr>
            <td class="mono-cell drill-col-center"><strong>#${escapeText(g.rank)}</strong></td>
            <td>
              <strong>${escapeText(g.group_name)}</strong>
              <small class="drill-sub-text">${escapeText((g.members || []).join("、") || "—")}</small>
            </td>
            <td class="mono-cell">
              <strong>${escapeText(g.model_id)}</strong>
              <small class="drill-sub-text">${escapeText((g.service_url || "").replace(/^https?:\/\//, "") || "—")}</small>
            </td>
            <td>${formatTraineeLinkBadge(g.trainee_link)}</td>
            <td class="mono-cell numeric-cell">${escapeText(m.last_simu_time || "00:00:00")} <small class="drill-sub-text">${Number(m.sim_elapsed_minutes || 0).toFixed(1)}m</small></td>
            <td class="mono-cell numeric-cell">${escapeText(formatRestoreTime(m))}</td>
            <td class="mono-cell numeric-cell ${Number(m.violation_count || 0) > 0 ? "is-warn-num" : ""}">${escapeText(m.violation_count || 0)}</td>
            <td class="mono-cell numeric-cell">${Number(m.curtailment_rate_pct || 0).toFixed(2)}%</td>
            <td class="mono-cell numeric-cell">${Number(m.fuel_liters || 0).toFixed(2)} L</td>
            <td class="mono-cell numeric-cell"><span class="drill-score-badge ${gradeClass(s.total_score)}">${Number(s.total_score || 0).toFixed(1)}</span></td>
            <td class="drill-action-cell">
              <button type="button" class="compact-action-btn" data-drill-patrol-model="${escapeText(g.model_id)}" data-drill-patrol-page="screen" title="${escapeText(tr("切换到该小组模型查看大屏"))}">${escapeText(tr("大屏"))}</button>
              <button type="button" class="compact-action-btn" data-drill-patrol-model="${escapeText(g.model_id)}" data-drill-patrol-page="diagram" title="${escapeText(tr("切换到该小组模型查看接线图"))}">${escapeText(tr("接线图"))}</button>
              <button type="button" class="compact-action-btn" data-drill-patrol-model="${escapeText(g.model_id)}" data-drill-patrol-page="runtime" title="${escapeText(tr("切换到该小组模型追加控制或故障"))}">${escapeText(tr("加故障"))}</button>
              <button type="button" class="compact-action-btn" data-drill-inspect-group="${escapeText(g.group_id)}" data-drill-inspect-session="${escapeText(active.id)}">${escapeText(tr("详情"))}</button>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  function syncGroupEditUi() {
    const badge = get("drillGroupEditBadge");
    const cancelBtn = get("drillCancelGroupEditBtn");
    const saveBtn = get("drillSaveGroupBtn");
    const isEditing = Boolean(editingGroupId);
    if (badge) badge.hidden = !isEditing;
    if (cancelBtn) cancelBtn.hidden = !isEditing;
    if (saveBtn) saveBtn.textContent = isEditing ? tr("更新小组") : tr("保存小组");
  }

  function resetGroupForm() {
    editingGroupId = "";
    if (get("drillGroupIdInput")) get("drillGroupIdInput").value = "";
    if (get("drillGroupNameInput")) get("drillGroupNameInput").value = "";
    if (get("drillGroupMembersInput")) get("drillGroupMembersInput").value = "";
    if (get("drillGroupCloneSelect")) get("drillGroupCloneSelect").value = "";
    if (get("drillGroupModelSelect")) get("drillGroupModelSelect").disabled = false;
    syncGroupEditUi();
  }

  function syncScenarioEditUi() {
    const badge = get("drillScenarioEditBadge");
    const cancelBtn = get("drillCancelScenarioEditBtn");
    const saveBtn = get("drillSaveScenarioBtn");
    const isEditing = Boolean(editingScenarioId);
    if (badge) badge.hidden = !isEditing;
    if (cancelBtn) cancelBtn.hidden = !isEditing;
    if (saveBtn) saveBtn.textContent = isEditing ? tr("更新考题") : tr("保存考题");
  }

  function resetScenarioForm() {
    editingScenarioId = "";
    if (get("drillScenarioIdInput")) get("drillScenarioIdInput").value = "";
    if (get("drillScenarioNameInput")) get("drillScenarioNameInput").value = "";
    if (get("drillScenarioDifficultySelect")) get("drillScenarioDifficultySelect").value = "中级";
    if (get("drillScenarioDurationInput")) get("drillScenarioDurationInput").value = "30";
    if (get("drillScenarioWeatherPresetSelect")) get("drillScenarioWeatherPresetSelect").value = "";
    if (get("drillScenarioWindInput")) get("drillScenarioWindInput").value = "";
    if (get("drillScenarioSolarInput")) get("drillScenarioSolarInput").value = "";
    if (get("drillScenarioTempInput")) get("drillScenarioTempInput").value = "";
    if (get("drillScenarioFaultModeSelect")) get("drillScenarioFaultModeSelect").value = "";
    syncScenarioEditUi();
  }

  function renderSetupTables(data, { force = false } = {}) {
    const models = data?.available_models || [];
    const groups = data?.groups || [];
    const scenarios = data?.scenarios || [];

    const modelOpts = models.map((m) => ({
      value: m.id,
      label: `${m.name} (${m.service_state === "running" ? tr("运行中") : tr("已停止")})`,
    }));
    syncSelectOptions(get("drillGroupModelSelect"), modelOpts, { force });

    const cloneOpts = [
      { value: "", label: tr("不克隆（直接绑定所选模型）") },
      ...models.map((m) => ({ value: m.id, label: m.name })),
    ];
    syncSelectOptions(get("drillGroupCloneSelect"), cloneOpts, { force });

    const grpBody = get("drillGroupsTableBody");
    if (grpBody) {
      const sig = JSON.stringify([document.documentElement.lang, editingGroupId, groups.map((g) => [g.id, g.name, g.members, g.model_id, g.access_link, g.service_url])]);
      if (force || grpBody.dataset.renderSig !== sig) {
        grpBody.dataset.renderSig = sig;
        grpBody.innerHTML = groups.length
          ? groups
              .map((g) => {
                const linkTxt = g.service_url || g.access_link || "";
                const editCls = editingGroupId === g.id ? "is-editing" : "";
                return `
                  <tr class="${editCls}">
                    <td><strong>${escapeText(g.name)}</strong></td>
                    <td>${escapeText((g.members || []).join("、") || "—")}</td>
                    <td class="mono-cell">${escapeText(g.model_id)}</td>
                    <td class="mono-cell">${escapeText(linkTxt || "—")}</td>
                    <td class="drill-action-cell">
                      ${linkTxt ? `<button type="button" class="compact-action-btn" data-drill-copy-link="${escapeText(linkTxt)}">${escapeText(tr("复制"))}</button>` : ""}
                      <button type="button" class="compact-action-btn" data-drill-edit-group="${escapeText(g.id)}">${escapeText(tr("编辑"))}</button>
                      <button type="button" class="compact-action-btn danger-outline" data-drill-delete-group="${escapeText(g.id)}" data-drill-name="${escapeText(g.name)}">${escapeText(tr("删除"))}</button>
                    </td>
                  </tr>`;
              })
              .join("")
          : `<tr><td colspan="5" class="drill-empty-cell">—</td></tr>`;
      }
    }

    const scnBody = get("drillScenariosTableBody");
    if (scnBody) {
      const sig = JSON.stringify([document.documentElement.lang, editingScenarioId, scenarios.map((s) => [s.id, s.name, s.difficulty, s.duration_minutes, s.weather_preset, (s.device_faults || []).length])]);
      if (force || scnBody.dataset.renderSig !== sig) {
        scnBody.dataset.renderSig = sig;
        scnBody.innerHTML = scenarios.length
          ? scenarios
              .map((s) => {
                const w = s.weather_preset || {};
                const weatherTxt = w.enabled
                  ? `${Number(w.wind_speed_mps || 0)} m/s · ${Number(w.solar_irradiance_w_m2 || 0)} W/m² · ${Number(w.air_temp_c || 0)}℃`
                  : tr("沿用当前");
                const faultCnt = (s.device_faults || []).length;
                const editCls = editingScenarioId === s.id ? "is-editing" : "";
                return `
                  <tr class="${editCls}">
                    <td><strong>${escapeText(s.name)}</strong></td>
                    <td>${escapeText(tr(s.difficulty || "中级"))}</td>
                    <td class="mono-cell numeric-cell">${escapeText(s.duration_minutes || 30)} min</td>
                    <td class="mono-cell">${escapeText(weatherTxt)}</td>
                    <td class="mono-cell numeric-cell">${faultCnt}</td>
                    <td class="drill-action-cell">
                      <button type="button" class="compact-action-btn" data-drill-quick-launch="${escapeText(s.id)}">${escapeText(tr("开考"))}</button>
                      <button type="button" class="compact-action-btn" data-drill-edit-scenario="${escapeText(s.id)}">${escapeText(tr("编辑"))}</button>
                      <button type="button" class="compact-action-btn danger-outline" data-drill-delete-scenario="${escapeText(s.id)}" data-drill-name="${escapeText(s.name)}">${escapeText(tr("删除"))}</button>
                    </td>
                  </tr>`;
              })
              .join("")
          : `<tr><td colspan="6" class="drill-empty-cell">—</td></tr>`;
      }
    }
    syncGroupEditUi();
    syncScenarioEditUi();
  }

  function renderReportsPane(data, { force = false } = {}) {
    const sessions = data?.sessions || [];
    const sessBody = get("drillSessionsTableBody");
    const rankBody = get("drillRankTableBody");
    const exportCsvBtn = get("drillExportCsvBtn");
    const exportHtmlBtn = get("drillExportHtmlBtn");
    const reportTitle = get("drillSelectedReportTitle");

    if (!selectedSessionId || !sessions.some((s) => s.id === selectedSessionId)) {
      selectedSessionId = sessions[0]?.id || "";
    }

    if (sessBody) {
      const sig = JSON.stringify([document.documentElement.lang, selectedSessionId, sessions.map((s) => [s.id, s.title, s.status, s.started_at, (s.groups || []).length, s.groups?.[0]?.score?.total_score])]);
      if (force || sessBody.dataset.renderSig !== sig) {
        sessBody.dataset.renderSig = sig;
        sessBody.innerHTML = sessions.length
          ? sessions
              .map((s) => {
                const isSel = s.id === selectedSessionId;
                const best = [...(s.groups || [])].sort((a, b) => Number(a.rank || 99) - Number(b.rank || 99))[0];
                const topScore = best ? `${Number(best.score?.total_score || 0).toFixed(1)}` : "—";
                const stLabel = s.status === "running" ? tr("演练进行中") : tr("已评定");
                return `
                  <tr class="${isSel ? "is-selected" : ""}" data-drill-select-session="${escapeText(s.id)}">
                    <td><strong>${escapeText(s.title)}</strong></td>
                    <td>${escapeText(s.scenario_name)}</td>
                    <td class="mono-cell numeric-cell">${escapeText((s.groups || []).length)}</td>
                    <td class="mono-cell numeric-cell">${escapeText(topScore)}</td>
                    <td><span class="drill-status-pill ${s.status === "running" ? "is-running" : "is-done"}">${escapeText(stLabel)}</span></td>
                    <td class="mono-cell numeric-cell">${escapeText(s.started_at || "—")}</td>
                    <td class="drill-action-cell">
                      <button type="button" class="compact-action-btn danger-outline" data-drill-delete-session="${escapeText(s.id)}" data-drill-name="${escapeText(s.title)}">${escapeText(tr("删除"))}</button>
                    </td>
                  </tr>`;
              })
              .join("")
          : `<tr><td colspan="7" class="drill-empty-cell">${escapeText(tr("暂无历史成绩单"))}</td></tr>`;
      }
    }

    const activeReport = sessions.find((s) => s.id === selectedSessionId) || null;
    if (exportCsvBtn) {
      exportCsvBtn.disabled = !activeReport;
      exportCsvBtn.dataset.sessionId = activeReport?.id || "";
    }
    if (exportHtmlBtn) {
      exportHtmlBtn.disabled = !activeReport;
      exportHtmlBtn.dataset.sessionId = activeReport?.id || "";
    }
    if (reportTitle) {
      reportTitle.textContent = activeReport ? `${activeReport.title}（${activeReport.scenario_name}）` : tr("请选择演练场次");
    }

    if (rankBody) {
      const rankGroups = [...(activeReport?.groups || [])].sort((a, b) => Number(a.rank || 99) - Number(b.rank || 99));
      const rSig = JSON.stringify([document.documentElement.lang, activeReport?.id, rankGroups.map((g) => [g.group_id, g.rank, g.metrics?.violation_count, g.metrics?.fuel_liters, g.score?.total_score])]);
      if (force || rankBody.dataset.renderSig !== rSig) {
        rankBody.dataset.renderSig = rSig;
        rankBody.innerHTML = rankGroups.length
          ? rankGroups
              .map((g) => {
                const m = g.metrics || {};
                const s = g.score || {};
                return `
                  <tr>
                    <td class="mono-cell drill-col-center"><strong>#${escapeText(g.rank)}</strong></td>
                    <td>
                      <strong>${escapeText(g.group_name)}</strong>
                      <small class="drill-sub-text">${escapeText((g.members || []).join("、") || "—")}</small>
                    </td>
                    <td class="mono-cell">${escapeText(g.model_id)}</td>
                    <td class="mono-cell numeric-cell">${escapeText(formatRestoreTime(m))}</td>
                    <td class="mono-cell numeric-cell ${Number(m.violation_count || 0) > 0 ? "is-warn-num" : ""}">${escapeText(m.violation_count || 0)}</td>
                    <td class="mono-cell numeric-cell">${Number(m.curtailment_rate_pct || 0).toFixed(2)}%</td>
                    <td class="mono-cell numeric-cell">${Number(m.fuel_liters || 0).toFixed(2)} L</td>
                    <td class="mono-cell numeric-cell">
                      <span class="drill-score-badge ${gradeClass(s.total_score)}">${Number(s.total_score || 0).toFixed(1)} · ${escapeText(tr(s.grade || ""))}</span>
                    </td>
                    <td class="drill-action-cell">
                      <button type="button" class="compact-action-btn" data-drill-inspect-group="${escapeText(g.group_id)}" data-drill-inspect-session="${escapeText(activeReport.id)}">${escapeText(tr("成绩单"))}</button>
                    </td>
                  </tr>`;
              })
              .join("")
          : `<tr><td colspan="9" class="drill-empty-cell">${escapeText(tr("暂无历史成绩单"))}</td></tr>`;
      }
    }
  }

  function openScoreDetailDialog(sessionId, groupId) {
    const dlg = get("drillScoreDetailDialog");
    if (!dlg || !latestOverview) return;
    const session = (latestOverview.sessions || []).find((s) => s.id === sessionId) || latestOverview.active_session;
    const grp = (session?.groups || []).find((g) => g.group_id === groupId);
    if (!session || !grp) return;

    const m = grp.metrics || {};
    const s = grp.score || {};
    const bd = s.breakdown || {};
    const setTxt = (id, v) => { const el = get(id); if (el) el.textContent = String(v); };

    setTxt("drillDetailTitle", `${grp.group_name} · ${tr("演练成绩单")}`);
    setTxt("drillDetailSub", `${session.title} ｜ ${tr("绑定模型")}: ${grp.model_id} ｜ ${tr("排名")} #${grp.rank}`);
    setTxt("drillDetailTotalScore", `${Number(s.total_score || 0).toFixed(1)}`);
    setTxt("drillDetailGrade", tr(s.grade || "—"));

    const breakdownWrap = get("drillDetailBreakdown");
    const items = [
      { label: tr("恢复供电耗时"), val: formatRestoreTime(m), entry: bd.restore, defMax: 30 },
      { label: tr("越限次数"), val: `${m.violation_count || 0}`, entry: bd.violation, defMax: 25 },
      { label: tr("弃风弃光率"), val: `${Number(m.curtailment_rate_pct || 0).toFixed(2)}%`, entry: bd.curtailment, defMax: 25 },
      { label: tr("耗油量"), val: `${Number(m.fuel_liters || 0).toFixed(2)} L`, entry: bd.fuel, defMax: 20 },
    ];
    if (breakdownWrap) {
      breakdownWrap.innerHTML = items
        .map((it) => {
          const sc = Number(it.entry?.score ?? 0);
          const mx = Number(it.entry?.max ?? it.defMax);
          const pct = mx > 0 ? Math.min(100, Math.max(0, (sc / mx) * 100)) : 0;
          const note = localizeNote(it.entry);
          return `
            <div class="drill-breakdown-card">
              <div class="drill-bd-top"><span>${escapeText(it.label)}</span><strong>${sc.toFixed(1)} / ${mx}</strong></div>
              <div class="drill-bd-bar"><i style="width:${pct.toFixed(0)}%"></i></div>
              <div class="drill-bd-foot"><span class="mono-cell">${escapeText(it.val)}</span><small title="${escapeText(note)}">${escapeText(note)}</small></div>
            </div>`;
        })
        .join("");
    }

    const localizedSummary = items.map((it) => localizeNote(it.entry)).join("；");
    setTxt("drillDetailComment", localizedSummary || s.summary_comment || "—");

    const alertsWrap = get("drillDetailAlerts");
    if (alertsWrap) {
      const evs = m.violation_events || [];
      alertsWrap.innerHTML = evs.length
        ? evs
            .map((e) => `<li><span class="mono-cell">[${escapeText(e.simu_time || "")}]</span> <strong>${escapeText(e.target || e.type || "")}</strong> — ${escapeText(e.result || "")}</li>`)
            .join("")
        : `<li class="drill-empty-inline">${escapeText(tr("演练期间无越限告警记录"))}</li>`;
    }

    if (typeof dlg.showModal === "function" && !dlg.open) {
      dlg.showModal();
    }
  }

  function renderActiveTabOnly(data, { force = false } = {}) {
    if (activeTab === "live") {
      renderLaunchSelectors(data, { force });
      renderLiveMonitor(data, { force });
    } else if (activeTab === "setup") {
      renderSetupTables(data, { force });
    } else if (activeTab === "reports") {
      renderReportsPane(data, { force });
    }
  }

  function renderAll(data, { force = false } = {}) {
    latestOverview = data;
    renderSummaryBar(data);
    renderActiveTabOnly(data, { force });
  }

  async function refresh({ silent = false } = {}) {
    if (refreshInFlight) return;
    if (silent && document.hidden) return;
    refreshInFlight = true;
    const reqEpoch = overviewEpoch;
    abortInFlightPoll();
    pollController = typeof AbortController !== "undefined" ? new AbortController() : null;
    try {
      const data = await apiJson("/api/drills/overview", { signal: pollController?.signal });
      if (reqEpoch !== overviewEpoch) return;
      consecutivePollErrors = 0;
      renderAll(data);
    } catch (err) {
      if (err?.name === "AbortError") return;
      consecutivePollErrors += 1;
      if (!silent || consecutivePollErrors === 1) {
        toast(`${tr("加载演练数据失败")}：${err.message}`, "error", 3200);
      }
    } finally {
      refreshInFlight = false;
    }
  }

  async function pollTopbarOnly() {
    if (isActive || document.hidden || refreshInFlight) return;
    const reqEpoch = overviewEpoch;
    try {
      const data = await apiJson("/api/drills/overview?session_limit=5", { timeoutMs: 5000 });
      if (reqEpoch !== overviewEpoch) return;
      latestOverview = data;
      renderTopbarDrillBadge(data);
    } catch (_err) {}
  }

  function bindEvents() {
    const root = document.querySelector('section[data-page="drills"]');
    if (!root || boundRoot === root) return;
    boundRoot = root;

    root.addEventListener("click", async (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;

      const tabBtn = target.closest("[data-drill-tab]");
      if (tabBtn) {
        setActiveTab(tabBtn.dataset.drillTab);
        return;
      }

      const inspectBtn = target.closest("[data-drill-inspect-group]");
      if (inspectBtn) {
        openScoreDetailDialog(inspectBtn.dataset.drillInspectSession, inspectBtn.dataset.drillInspectGroup);
        return;
      }

      const patrolBtn = target.closest("[data-drill-patrol-model]");
      if (patrolBtn) {
        await patrolGroupModel(patrolBtn.dataset.drillPatrolModel || "", patrolBtn.dataset.drillPatrolPage || "screen");
        return;
      }

      const copyBtn = target.closest("[data-drill-copy-link]");
      if (copyBtn) {
        const text = copyBtn.dataset.drillCopyLink || "";
        if (text) {
          const ok = await safeCopyText(text);
          if (ok) {
            toast(`${tr("已复制访问链接")}：${text}`, "ok", 2000);
          } else {
            toast(text, "info", 2800);
          }
        }
        return;
      }

      const quickLaunchBtn = target.closest("[data-drill-quick-launch]");
      if (quickLaunchBtn) {
        const sid = quickLaunchBtn.dataset.drillQuickLaunch || "";
        setActiveTab("live");
        const scnSel = get("drillLaunchScenarioSelect");
        if (scnSel && sid) {
          scnSel.value = sid;
          scnSel.dispatchEvent(new Event("change", { bubbles: true }));
        }
        toast(tr("已预选该考题，确认参演小组后点击「一键开考」"), "info", 2400);
        return;
      }

      const delGrpBtn = target.closest("[data-drill-delete-group]");
      if (delGrpBtn && !delGrpBtn.disabled) {
        const ok = await confirmDanger(tr("删除学员小组"), `${tr("确认删除小组")}「${delGrpBtn.dataset.drillName}」？`, delGrpBtn.dataset.drillName);
        if (!ok) return;
        delGrpBtn.disabled = true;
        overviewEpoch += 1;
        abortInFlightPoll();
        try {
          const data = await apiJson("/api/drills/groups/delete", { method: "POST", body: { id: delGrpBtn.dataset.drillDeleteGroup } });
          if (editingGroupId === delGrpBtn.dataset.drillDeleteGroup) resetGroupForm();
          renderAll(data, { force: true });
          toast(tr("已删除小组"), "ok");
        } catch (err) {
          toast(err.message, "error");
        } finally {
          delGrpBtn.disabled = false;
        }
        return;
      }

      const editGrpBtn = target.closest("[data-drill-edit-group]");
      if (editGrpBtn) {
        const g = (latestOverview?.groups || []).find((x) => x.id === editGrpBtn.dataset.drillEditGroup);
        if (g) {
          editingGroupId = g.id;
          get("drillGroupIdInput").value = g.id;
          get("drillGroupNameInput").value = g.name || "";
          get("drillGroupMembersInput").value = (g.members || []).join("、");
          get("drillGroupModelSelect").value = g.model_id || "";
          get("drillGroupCloneSelect").value = "";
          get("drillGroupModelSelect").disabled = false;
          renderSetupTables(latestOverview, { force: true });
          get("drillGroupNameInput")?.focus();
        }
        return;
      }

      const delScnBtn = target.closest("[data-drill-delete-scenario]");
      if (delScnBtn && !delScnBtn.disabled) {
        const ok = await confirmDanger(tr("删除故障考题"), `${tr("确认删除考题")}「${delScnBtn.dataset.drillName}」？`, delScnBtn.dataset.drillName);
        if (!ok) return;
        delScnBtn.disabled = true;
        overviewEpoch += 1;
        abortInFlightPoll();
        try {
          const data = await apiJson("/api/drills/scenarios/delete", { method: "POST", body: { id: delScnBtn.dataset.drillDeleteScenario } });
          if (editingScenarioId === delScnBtn.dataset.drillDeleteScenario) resetScenarioForm();
          renderAll(data, { force: true });
          toast(tr("已删除考题"), "ok");
        } catch (err) {
          toast(err.message, "error");
        } finally {
          delScnBtn.disabled = false;
        }
        return;
      }

      const editScnBtn = target.closest("[data-drill-edit-scenario]");
      if (editScnBtn) {
        const s = (latestOverview?.scenarios || []).find((x) => x.id === editScnBtn.dataset.drillEditScenario);
        if (s) {
          const w = s.weather_preset || {};
          editingScenarioId = s.id;
          get("drillScenarioIdInput").value = s.id;
          get("drillScenarioNameInput").value = s.name || "";
          get("drillScenarioDifficultySelect").value = s.difficulty || "中级";
          get("drillScenarioDurationInput").value = String(s.duration_minutes || 30);
          if (get("drillScenarioWeatherPresetSelect")) get("drillScenarioWeatherPresetSelect").value = "";
          get("drillScenarioWindInput").value = String(w.enabled ? w.wind_speed_mps ?? 10 : "");
          get("drillScenarioSolarInput").value = String(w.enabled ? w.solar_irradiance_w_m2 ?? 0 : "");
          get("drillScenarioTempInput").value = String(w.enabled ? w.air_temp_c ?? -20 : "");
          get("drillScenarioFaultModeSelect").value = (s.device_faults || [])[0]?.mode || "";
          renderSetupTables(latestOverview, { force: true });
          get("drillScenarioNameInput")?.focus();
        }
        return;
      }

      const delSessBtn = target.closest("[data-drill-delete-session]");
      if (delSessBtn && !delSessBtn.disabled) {
        const ok = await confirmDanger(tr("删除演练成绩单"), `${tr("确认删除历史场次")}「${delSessBtn.dataset.drillName}」？`, delSessBtn.dataset.drillName);
        if (!ok) return;
        delSessBtn.disabled = true;
        overviewEpoch += 1;
        abortInFlightPoll();
        try {
          const data = await apiJson("/api/drills/sessions/delete", { method: "POST", body: { session_id: delSessBtn.dataset.drillDeleteSession } });
          renderAll(data, { force: true });
          toast(tr("已删除成绩单"), "ok");
        } catch (err) {
          toast(err.message, "error");
        } finally {
          delSessBtn.disabled = false;
        }
        return;
      }

      const selRow = target.closest("tr[data-drill-select-session]");
      if (selRow) {
        selectedSessionId = selRow.dataset.drillSelectSession || "";
        if (latestOverview) renderReportsPane(latestOverview, { force: true });
      }
    });

    root.addEventListener("change", (event) => {
      const target = event.target;
      if (!(target instanceof HTMLInputElement || target instanceof HTMLSelectElement)) return;
      if (target.matches("[data-drill-pick-group]")) {
        const gid = target.dataset.drillPickGroup;
        if (target.checked) selectedGroupIds.add(gid);
        else selectedGroupIds.delete(gid);
        target.closest(".drill-group-chip")?.classList.toggle("is-checked", target.checked);
      } else if (target.id === "drillLaunchScenarioSelect") {
        const scn = (latestOverview?.scenarios || []).find((s) => s.id === target.value);
        const dur = get("drillLaunchDuration");
        if (scn && dur) {
          dur.value = String(scn.duration_minutes || 30);
          delete dur.dataset.userEdited;
        }
      } else if (target.id === "drillLaunchDuration") {
        target.dataset.userEdited = "true";
      } else if (target.id === "drillGroupCloneSelect") {
        const modelSel = get("drillGroupModelSelect");
        if (modelSel) modelSel.disabled = Boolean(target.value);
      } else if (target.id === "drillScenarioWeatherPresetSelect") {
        const preset = WEATHER_PRESETS[target.value];
        if (preset) {
          if (get("drillScenarioWindInput")) get("drillScenarioWindInput").value = String(preset.wind);
          if (get("drillScenarioSolarInput")) get("drillScenarioSolarInput").value = String(preset.solar);
          if (get("drillScenarioTempInput")) get("drillScenarioTempInput").value = String(preset.temp);
          const nameInput = get("drillScenarioNameInput");
          if (nameInput && !nameInput.value.trim()) nameInput.value = `${tr(preset.label)}`;
        }
      }
    });

    get("drillSelectAllGroupsBtn")?.addEventListener("click", () => {
      hasInitializedGroupSelection = true;
      (latestOverview?.groups || []).forEach((g) => selectedGroupIds.add(g.id));
      if (latestOverview) renderLaunchSelectors(latestOverview, { force: true });
    });

    get("drillClearGroupsBtn")?.addEventListener("click", () => {
      hasInitializedGroupSelection = true;
      selectedGroupIds.clear();
      if (latestOverview) renderLaunchSelectors(latestOverview, { force: true });
    });

    get("drillCancelGroupEditBtn")?.addEventListener("click", () => {
      resetGroupForm();
      if (latestOverview) renderSetupTables(latestOverview, { force: true });
    });

    get("drillCancelScenarioEditBtn")?.addEventListener("click", () => {
      resetScenarioForm();
      if (latestOverview) renderSetupTables(latestOverview, { force: true });
    });

    get("drillStartBtn")?.addEventListener("click", async () => {
      const scenarioId = get("drillLaunchScenarioSelect")?.value || "";
      const groupIds = Array.from(selectedGroupIds);
      const durationMinutes = Number(get("drillLaunchDuration")?.value) || 30;
      const title = (get("drillLaunchTitle")?.value || "").trim();
      if (!scenarioId || !groupIds.length) {
        toast(tr("请先选择考题并勾选至少一个学员小组"), "warn");
        return;
      }
      if (latestOverview?.active_session) {
        const ok = await confirmDanger(
          tr("覆盖当前演练并重新开考"),
          tr("当前已有进行中的演练场次，确认立即自动收卷当前场次并开启新演练？"),
          latestOverview.active_session.title,
        );
        if (!ok) return;
      }
      const btn = get("drillStartBtn");
      if (btn) {
        btn.disabled = true;
        btn.dataset.busy = "1";
      }
      overviewEpoch += 1;
      abortInFlightPoll();
      try {
        const data = await apiJson("/api/drills/sessions/start", {
          method: "POST",
          timeoutMs: 30000,
          body: { scenario_id: scenarioId, group_ids: groupIds, duration_minutes: durationMinutes, title },
        });
        selectedSessionId = data.session?.id || selectedSessionId;
        renderAll(data, { force: true });
        toast(tr("演练已开考，后台正在自动采集打分"), "ok", 3000);
      } catch (err) {
        toast(`${tr("开考失败")}：${err.message}`, "error", 4000);
      } finally {
        if (btn) {
          delete btn.dataset.busy;
          btn.disabled = false;
        }
      }
    });

    get("drillSampleNowBtn")?.addEventListener("click", async () => {
      const btn = get("drillSampleNowBtn");
      if (!btn || btn.disabled) return;
      btn.disabled = true;
      overviewEpoch += 1;
      abortInFlightPoll();
      try {
        const data = await apiJson("/api/drills/sessions/sample", { method: "POST", body: {} });
        renderAll(data, { force: true });
        toast(tr("已刷新实时采样与得分"), "ok", 1600);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = !latestOverview?.active_session;
      }
    });

    get("drillFinishBtn")?.addEventListener("click", async () => {
      const active = latestOverview?.active_session;
      if (!active) return;
      const ok = await confirmDanger(tr("结束演练并生成成绩单"), tr("确认立即收卷、暂停参演模型时钟并评定各组最终成绩？"), active.title);
      if (!ok) return;
      const btn = get("drillFinishBtn");
      if (btn) btn.disabled = true;
      overviewEpoch += 1;
      abortInFlightPoll();
      try {
        const data = await apiJson("/api/drills/sessions/finish", { method: "POST", body: { session_id: active.id, pause_clock: true } });
        selectedSessionId = data.session?.id || active.id;
        renderAll(data, { force: true });
        setActiveTab("reports");
        toast(tr("已收卷并生成最终成绩单"), "ok", 3000);
      } catch (err) {
        toast(`${tr("收卷失败")}：${err.message}`, "error");
        if (btn) btn.disabled = false;
      }
    });

    get("drillSaveGroupBtn")?.addEventListener("click", async () => {
      const btn = get("drillSaveGroupBtn");
      if (!btn || btn.disabled) return;
      const payload = {
        id: (get("drillGroupIdInput")?.value || "").trim(),
        name: (get("drillGroupNameInput")?.value || "").trim(),
        members: (get("drillGroupMembersInput")?.value || "").trim(),
        model_id: get("drillGroupModelSelect")?.value || "",
        clone_from_model: get("drillGroupCloneSelect")?.value || "",
      };
      if (!payload.name) {
        toast(tr("请输入小组名称"), "warn");
        return;
      }
      btn.disabled = true;
      overviewEpoch += 1;
      abortInFlightPoll();
      try {
        const data = await apiJson("/api/drills/groups/save", { method: "POST", timeoutMs: 25000, body: payload });
        resetGroupForm();
        if (data.group?.id) selectedGroupIds.add(data.group.id);
        renderAll(data, { force: true });
        toast(tr("学员小组已保存"), "ok");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    get("drillSaveScenarioBtn")?.addEventListener("click", async () => {
      const btn = get("drillSaveScenarioBtn");
      if (!btn || btn.disabled) return;
      const windRaw = (get("drillScenarioWindInput")?.value || "").trim();
      const solarRaw = (get("drillScenarioSolarInput")?.value || "").trim();
      const tempRaw = (get("drillScenarioTempInput")?.value || "").trim();
      const faultMode = get("drillScenarioFaultModeSelect")?.value || "";
      const weatherEnabled = windRaw !== "" || solarRaw !== "" || tempRaw !== "";
      const windNum = windRaw === "" ? 10 : Number(windRaw);
      const solarNum = solarRaw === "" ? 0 : Number(solarRaw);
      const tempNum = tempRaw === "" ? -20 : Number(tempRaw);
      if (weatherEnabled && (!Number.isFinite(windNum) || !Number.isFinite(solarNum) || !Number.isFinite(tempNum))) {
        toast(tr("气象参数必须为有效数字"), "warn");
        return;
      }
      const payload = {
        id: (get("drillScenarioIdInput")?.value || "").trim(),
        name: (get("drillScenarioNameInput")?.value || "").trim(),
        difficulty: get("drillScenarioDifficultySelect")?.value || "中级",
        duration_minutes: Math.max(1, Number(get("drillScenarioDurationInput")?.value) || 30),
        weather_preset: {
          enabled: weatherEnabled,
          wind_speed_mps: windNum,
          solar_irradiance_w_m2: solarNum,
          air_temp_c: tempNum,
          duration_minutes: Math.max(1, Number(get("drillScenarioDurationInput")?.value) || 30),
        },
        device_faults: faultMode ? [{ mode: faultMode, duration_minutes: 15, label: faultMode }] : [],
      };
      if (!payload.name) {
        toast(tr("请输入考题名称"), "warn");
        return;
      }
      btn.disabled = true;
      overviewEpoch += 1;
      abortInFlightPoll();
      try {
        const data = await apiJson("/api/drills/scenarios/save", { method: "POST", body: payload });
        resetScenarioForm();
        renderAll(data, { force: true });
        toast(tr("故障考题已保存"), "ok");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    get("drillExportCsvBtn")?.addEventListener("click", () => {
      const sid = get("drillExportCsvBtn")?.dataset.sessionId;
      if (!sid) return;
      window.location.href = `${apiBase()}/api/drills/sessions/${encodeURIComponent(sid)}/report?format=csv&download=1`;
    });

    get("drillExportHtmlBtn")?.addEventListener("click", () => {
      const sid = get("drillExportHtmlBtn")?.dataset.sessionId;
      if (!sid) return;
      window.open(`${apiBase()}/api/drills/sessions/${encodeURIComponent(sid)}/report?format=html`, "_blank", "noopener");
    });

    const dlg = get("drillScoreDetailDialog");
    get("closeDrillDetailBtn")?.addEventListener("click", () => dlg?.close());
    get("confirmDrillDetailBtn")?.addEventListener("click", () => dlg?.close());
    dlg?.addEventListener("click", (e) => {
      if (e.target === dlg) dlg.close();
    });
  }

  function setActive(active) {
    const next = Boolean(active);
    if (isActive === next && (!next || refreshTimerId !== null)) return;
    isActive = next;
    if (refreshTimerId !== null) {
      clearInterval(refreshTimerId);
      refreshTimerId = null;
    }
    if (isActive) {
      bindEvents();
      setActiveTab(activeTab);
      refresh({ silent: false });
      refreshTimerId = setInterval(() => {
        if (!document.hidden) refresh({ silent: true });
      }, REFRESH_INTERVAL_MS);
    } else {
      abortInFlightPoll();
    }
  }

  function onLanguageChange() {
    if (latestOverview) {
      renderAll(latestOverview, { force: true });
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      if (isActive) refresh({ silent: true });
      else pollTopbarOnly();
    }
  });

  window.DrillAssessmentModule = {
    setActive,
    refresh,
    setActiveTab,
    onLanguageChange,
  };

  if (document.querySelector('section[data-page="drills"].is-active')) {
    setActive(true);
  } else {
    setTimeout(pollTopbarOnly, 600);
  }
  bgPollTimerId = setInterval(pollTopbarOnly, BACKGROUND_POLL_MS);
})();
