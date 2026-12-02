/**
 * 极地微电网学员台 · 演练考核与双端双向联调模块（/drills）
 * 升级特性：
 * 1. setActive 幂等守卫 + document.hidden 后台停轮询 + AbortController 超时与 epoch 防回滚；
 * 2. <select> 与表格按签名增量更新（聚焦不重写），彻底消除 1.5s 下拉闪关与丢焦点；
 * 3. 一键接入演练复用统一状态重置函数 applyJoinedDrillModelState()，并记忆历史教员地址；
 * 4. 顶栏演练速览浮层（在调控页悬停即可边处置边看分与考题）、成绩单详情弹窗（含越限明细）、左右栏联动历史场次与三语实时重绘。
 */
(function initTraineeDrillModule() {
  if (typeof document === "undefined" || typeof window === "undefined") return;

  const ACTIVE_POLL_MS = 1500;
  const BG_POLL_MS = 4000;
  const FETCH_TIMEOUT_MS = 8000;
  const HUB_STORAGE_KEY = "polarTraineeDrillHub";
  const HUB_HISTORY_KEY = "polarTraineeDrillHubHistory";
  const GROUP_STORAGE_KEY = "polarTraineeDrillGroupId";

  const get = (id) => document.getElementById(id);
  const tr = (phrase) => (typeof translatePhrase === "function" ? translatePhrase(phrase) : phrase);
  const baseUrl = () => (typeof apiBase === "string" && apiBase ? apiBase.replace(/\/$/, "") : location.origin);

  let isActive = false;
  let activeTimerId = null;
  let bgTimerId = null;
  let pollInFlight = false;
  let pollController = null;
  let statusEpoch = 0;
  let latestStatus = null;
  let selectedSessionId = "";
  let userSelectedSession = false;
  let boundRoot = null;
  let topbarBound = false;

  function toast(message, kind = "info", duration = 2600) {
    if (typeof showUiToast === "function") {
      showUiToast(message, kind, duration);
    }
  }

  function escapeText(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function currentTeacherHub() {
    const input = get("traineeDrillHubInput");
    const fromInput = (input?.value || "").trim();
    if (fromInput) return fromInput.replace(/\/+$/, "");
    try {
      const saved = (localStorage.getItem(HUB_STORAGE_KEY) || "").trim();
      if (saved) return saved.replace(/\/+$/, "");
    } catch (_e) {}
    return "http://127.0.0.1:18710";
  }

  function saveTeacherHub(url) {
    const clean = String(url || "").trim().replace(/\/+$/, "");
    if (!clean) return;
    try {
      localStorage.setItem(HUB_STORAGE_KEY, clean);
      const raw = JSON.parse(localStorage.getItem(HUB_HISTORY_KEY) || "[]");
      const list = Array.isArray(raw) ? raw.filter((x) => x && x !== clean) : [];
      list.unshift(clean);
      localStorage.setItem(HUB_HISTORY_KEY, JSON.stringify(list.slice(0, 6)));
      renderHubHistoryDatalist();
    } catch (_e) {}
  }

  function renderHubHistoryDatalist() {
    const dl = get("traineeDrillHubHistory");
    if (!dl) return;
    let items = ["http://127.0.0.1:18710"];
    try {
      const saved = JSON.parse(localStorage.getItem(HUB_HISTORY_KEY) || "[]");
      if (Array.isArray(saved) && saved.length) {
        items = Array.from(new Set([...saved, "http://127.0.0.1:18710"]));
      }
    } catch (_e) {}
    dl.innerHTML = items.map((u) => `<option value="${escapeText(u)}"></option>`).join("");
  }

  function savedGroupId() {
    try { return (localStorage.getItem(GROUP_STORAGE_KEY) || "").trim(); } catch (_e) { return ""; }
  }

  function saveGroupId(gid) {
    if (!gid) return;
    try { localStorage.setItem(GROUP_STORAGE_KEY, String(gid)); } catch (_e) {}
  }

  function gradeClass(scoreVal) {
    const n = Number(scoreVal || 0);
    if (n >= 90) return "is-grade-a";
    if (n >= 80) return "is-grade-b";
    if (n >= 60) return "is-grade-c";
    return "is-grade-d";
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

  function findMyRun(session, matchedGroupId) {
    if (!session || !Array.isArray(session.groups)) return null;
    if (matchedGroupId) {
      const byId = session.groups.find((g) => g.group_id === matchedGroupId);
      if (byId) return byId;
    }
    const localTeacherBase = String(latestStatus?.local_receive_state?.teacher_api_base || "").trim().replace(/\/+$/, "");
    if (localTeacherBase) {
      const byUrl = session.groups.find((g) => String(g.service_url || "").trim().replace(/\/+$/, "") === localTeacherBase);
      if (byUrl) return byUrl;
    }
    return null;
  }

  function syncSelectOptions(selectEl, options, { preferredValue = "", force = false } = {}) {
    if (!selectEl) return;
    const key = JSON.stringify(options);
    if (!force && selectEl.dataset.optionsKey === key) return;
    if (!force && selectEl.matches(":focus")) return;
    const prev = preferredValue || selectEl.value;
    selectEl.innerHTML = options
      .map((o) => `<option value="${escapeText(o.value)}">${escapeText(o.label)}</option>`)
      .join("");
    selectEl.dataset.optionsKey = key;
    if (prev && options.some((o) => o.value === prev)) {
      selectEl.value = prev;
    } else if (options.length) {
      selectEl.value = options[0].value;
    }
  }

  function jumpToPage(page) {
    if (typeof showPage === "function") {
      showPage(page);
    } else {
      document.querySelector(`.page-nav button[data-nav-page="${page}"]`)?.click();
    }
  }

  function syncSidebarDrillIndicator(active, isJoined) {
    const navBtn = document.querySelector('.page-nav button[data-nav-page="drills"]');
    if (!navBtn) return;
    navBtn.classList.toggle("has-drill-live", Boolean(active && isJoined));
    navBtn.classList.toggle("has-drill-attention", Boolean(active && !isJoined));
  }

  function renderTopbarBadge(data) {
    const badge = get("topbarDrillBadge");
    const textEl = get("topbarDrillBadgeText");
    const hub = get("uxDrillHub");
    const pop = get("uxDrillQuickPopover");
    if (!badge || !textEl) return;

    if (!topbarBound) {
      topbarBound = true;
      badge.addEventListener("dblclick", () => jumpToPage("drills"));
      if (pop && pop.dataset.uxDrillPopBound !== "true") {
        pop.dataset.uxDrillPopBound = "true";
        pop.addEventListener("click", (event) => {
          const t = event.target instanceof Element ? event.target : null;
          const jumpEl = t?.closest("[data-trainee-pop-jump]");
          if (jumpEl) {
            hub?.classList.remove("is-open", "is-pinned");
            jumpToPage(jumpEl.dataset.traineePopJump || "drills");
          }
        });
      }
    }

    const active = data?.active_session || null;
    if (!data?.connected || !active) {
      badge.hidden = true;
      if (hub) hub.hidden = true;
      syncSidebarDrillIndicator(null, false);
      return;
    }

    const myRun = findMyRun(active, data.matched_group_id);
    const receiveActive = Boolean(data.local_receive_state?.active);
    const isJoined = Boolean(myRun && receiveActive);
    syncSidebarDrillIndicator(active, isJoined);

    if (isJoined) {
      const elapsed = Number(myRun.metrics?.sim_elapsed_minutes || 0);
      const remain = Math.max(0, Number(active.duration_minutes || 30) - elapsed);
      const score = Number(myRun.score?.total_score || 0).toFixed(1);
      textEl.textContent = `${tr("演练中")} · ${score}${tr("分")} · ${tr("剩")}${remain.toFixed(0)}m`;
      badge.classList.remove("is-attention");
      badge.classList.add("is-running");
    } else {
      textEl.textContent = `${tr("教员已开考")} · ${tr("点此接入")}`;
      badge.classList.remove("is-running");
      badge.classList.add("is-attention");
    }
    badge.title = `${active.title} · ${myRun ? myRun.group_name : active.scenario_name}`;
    badge.hidden = false;
    if (hub) hub.hidden = false;

    if (pop) {
      const scn = active.scenario_snapshot || {};
      const w = scn.weather_preset || {};
      const wTxt = w.enabled
        ? `${Number(w.wind_speed_mps || 0)}m/s · ${Number(w.solar_irradiance_w_m2 || 0)}W/m² · ${Number(w.air_temp_c || 0)}℃`
        : tr("沿用当前");
      const bd = myRun?.score?.breakdown || {};
      const popSig = `${active.id}|${isJoined}|${myRun?.score?.total_score}|${myRun?.metrics?.violation_count}|${myRun?.metrics?.fuel_liters}|${document.documentElement.lang}`;
      if (pop.dataset.renderSig !== popSig) {
        pop.dataset.renderSig = popSig;
        pop.innerHTML = `
          <div class="ux-hub-popover-head">
            <span class="ux-hub-popover-title">${escapeText(active.scenario_name)}</span>
            <span class="ux-hub-popover-meta">${escapeText(myRun ? `#${myRun.rank} · ${Number(myRun.score?.total_score || 0).toFixed(1)}${tr("分")}` : tr("待接入"))}</span>
          </div>
          <div class="drill-pop-meta-line">${escapeText(tr("气象"))}: ${escapeText(wTxt)} ｜ ${escapeText(tr("注入故障"))}: ${(scn.device_faults || []).length}</div>
          ${myRun ? `
            <div class="drill-pop-kpis">
              <span>${escapeText(tr("恢复供电耗时"))}: <strong>${Number(bd.restore?.score ?? 0).toFixed(1)}</strong>/${bd.restore?.max ?? 30}</span>
              <span>${escapeText(tr("越限次数"))}: <strong>${Number(bd.violation?.score ?? 0).toFixed(1)}</strong>/${bd.violation?.max ?? 25}</span>
              <span>${escapeText(tr("弃风弃光率"))}: <strong>${Number(bd.curtailment?.score ?? 0).toFixed(1)}</strong>/${bd.curtailment?.max ?? 25}</span>
              <span>${escapeText(tr("耗油量"))}: <strong>${Number(bd.fuel?.score ?? 0).toFixed(1)}</strong>/${bd.fuel?.max ?? 20}</span>
            </div>
          ` : ""}
          <div class="ux-hub-actions drill-pop-quick-grid">
            <button type="button" class="compact-action-btn" data-trainee-pop-jump="screen">${escapeText(tr("大屏"))}</button>
            <button type="button" class="compact-action-btn" data-trainee-pop-jump="diagram">${escapeText(tr("接线图"))}</button>
            <button type="button" class="compact-action-btn" data-trainee-pop-jump="commands">${escapeText(tr("控制指令"))}</button>
            <button type="button" class="compact-action-btn" data-trainee-pop-jump="renewable">${escapeText(tr("新能源控制"))}</button>
            <button type="button" class="compact-action-btn primary" data-trainee-pop-jump="drills">${escapeText(tr("演练考核"))}</button>
          </div>
        `;
      }
    }
  }

  function renderControlModePill(data) {
    const pill = get("traineeDrillControlModePill");
    const renDot = get("traineeDrillRenewableStateBadge");
    const recv = Boolean(data?.local_receive_state?.active);

    if (renDot) {
      renDot.className = "drill-shortcut-dot";
      if (data?.renewable_mode === "closed_loop") {
        renDot.classList.add("is-auto");
        renDot.title = tr("已联调 · 新能源闭环");
      } else if (data?.renewable_mode === "open_loop") {
        renDot.classList.add("is-online");
        renDot.title = tr("已联调 · 开环试算");
      } else {
        renDot.title = tr("未启用自动调控");
      }
    }

    if (!pill) return;
    if (!data?.connected) {
      pill.className = "drill-link-pill is-offline";
      pill.textContent = tr("教员台未连接");
      return;
    }
    if (!recv) {
      pill.className = "drill-link-pill is-offline";
      pill.textContent = tr("未启动接收");
      return;
    }
    if (data.renewable_mode === "closed_loop") {
      pill.className = "drill-link-pill is-auto";
      pill.textContent = tr("已联调 · 新能源闭环");
    } else if (data.renewable_mode === "open_loop") {
      pill.className = "drill-link-pill is-online";
      pill.textContent = tr("已联调 · 开环试算");
    } else {
      pill.className = "drill-link-pill is-online";
      pill.textContent = tr("已联调 · 手动调控");
    }
  }

  function openDetailDialog(sessionId, groupId) {
    const dlg = get("traineeDrillDetailDialog");
    if (!dlg || !latestStatus) return;
    const sessions = Array.isArray(latestStatus.sessions) ? latestStatus.sessions : [];
    const session = sessions.find((s) => s.id === sessionId) || latestStatus.active_session;
    const grp = (session?.groups || []).find((g) => g.group_id === groupId);
    if (!session || !grp) return;

    const m = grp.metrics || {};
    const s = grp.score || {};
    const bd = s.breakdown || {};
    const setTxt = (id, v) => { const el = get(id); if (el) el.textContent = String(v); };

    setTxt("traineeDrillDetailTitle", `${grp.group_name} · ${tr("演练成绩单")}`);
    setTxt("traineeDrillDetailSub", `${session.title} ｜ ${tr("绑定模型")}: ${grp.model_id} ｜ ${tr("排名")} #${grp.rank}`);
    setTxt("traineeDrillDetailTotalScore", `${Number(s.total_score || 0).toFixed(1)}`);
    setTxt("traineeDrillDetailGrade", tr(s.grade || "—"));

    const breakdownWrap = get("traineeDrillDetailBreakdown");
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
    setTxt("traineeDrillDetailComment", items.map((it) => localizeNote(it.entry)).join("；") || s.summary_comment || "—");

    const alertsWrap = get("traineeDrillDetailAlerts");
    if (alertsWrap) {
      const evs = m.violation_events || [];
      alertsWrap.innerHTML = evs.length
        ? evs
            .map((e) => `<li><span class="mono-cell">[${escapeText(e.simu_time || "")}]</span> <strong>${escapeText(e.target || e.type || "")}</strong> — ${escapeText(e.result || "")}</li>`)
            .join("")
        : `<li class="drill-empty-inline">${escapeText(tr("演练期间无越限告警记录"))}</li>`;
    }
    if (typeof dlg.showModal === "function" && !dlg.open) dlg.showModal();
  }

  function renderPage(data, { force = false } = {}) {
    latestStatus = data;
    renderTopbarBadge(data);
    if (!get("traineeDrillStatus")) return;

    const active = data?.active_session || null;
    const sessions = Array.isArray(data?.sessions) ? data.sessions : [];
    const groups = Array.isArray(data?.groups) ? data.groups : [];
    const matchedGroupId = data?.matched_group_id || "";

    const hubInput = get("traineeDrillHubInput");
    if (hubInput && !hubInput.matches(":focus") && data?.teacher_hub) {
      hubInput.value = data.teacher_hub;
    }

    // 增量更新小组下拉框（聚焦不重写）
    const grpSel = get("traineeDrillGroupSelect");
    if (grpSel) {
      const grpOpts = groups.length
        ? groups.map((g) => {
            const st = g.service_state === "running" ? tr("运行中") : tr("已停止");
            const inActive = active && (active.groups || []).some((rg) => rg.group_id === g.id);
            const tag = inActive ? ` · ${tr("在考")}` : "";
            return { value: g.id, label: `${g.name} [${g.model_id} · ${st}${tag}]` };
          })
        : [{ value: "", label: tr("暂无可用演练小组") }];
      syncSelectOptions(grpSel, grpOpts, { preferredValue: grpSel.value || matchedGroupId || savedGroupId(), force });
    }

    // 根据当前是否已接入所选小组动态切换主按钮文案与样式
    const joinBtn = get("traineeDrillJoinBtn");
    const chosenGroupId = grpSel?.value || matchedGroupId || "";
    const alreadyJoinedChosen = Boolean(
      data?.connected
      && data?.local_receive_state?.active
      && chosenGroupId
      && chosenGroupId === matchedGroupId
    );
    if (joinBtn && !joinBtn.dataset.busy) {
      joinBtn.disabled = !data?.connected || !groups.length;
      if (alreadyJoinedChosen) {
        joinBtn.textContent = tr("重新同步");
        joinBtn.classList.remove("primary");
      } else if (data?.local_receive_state?.active && matchedGroupId && chosenGroupId && chosenGroupId !== matchedGroupId) {
        joinBtn.textContent = tr("切换并接入");
        joinBtn.classList.add("primary");
      } else {
        joinBtn.textContent = tr("一键接入演练");
        joinBtn.classList.add("primary");
      }
    }

    // 场次下拉同步（若用户未手动切历史，则优先跟踪活跃场次；否则左右两栏统一展示所选历史场次）
    if (!selectedSessionId || !sessions.some((s) => s.id === selectedSessionId) || (!userSelectedSession && active && selectedSessionId !== active.id)) {
      selectedSessionId = active?.id || sessions[0]?.id || "";
    }
    const sessSel = get("traineeDrillSessionSelect");
    if (sessSel) {
      const sessOpts = sessions.length
        ? sessions.map((s) => ({
            value: s.id,
            label: `[${s.status === "running" ? tr("进行中") : tr("已评定")}] ${s.title}`,
          }))
        : [{ value: "", label: tr("暂无演练场次") }];
      syncSelectOptions(sessSel, sessOpts, { preferredValue: selectedSessionId, force });
    }

    const displaySession = sessions.find((s) => s.id === selectedSessionId) || active || sessions[0] || null;
    const myRun = findMyRun(displaySession, matchedGroupId || chosenGroupId);

    // 顶部单行摘要条
    const stEl = get("traineeDrillStatus");
    if (stEl) {
      if (!data?.connected) {
        stEl.textContent = tr("未连接");
        stEl.className = "drill-status-pill is-idle";
      } else if (displaySession?.status === "running") {
        stEl.textContent = tr("演练进行中");
        stEl.className = "drill-status-pill is-running";
      } else if (displaySession) {
        stEl.textContent = tr("已评定");
        stEl.className = "drill-status-pill is-done";
      } else {
        stEl.textContent = tr("待命");
        stEl.className = "drill-status-pill is-idle";
      }
    }

    const setTxt = (id, txt) => {
      const el = get(id);
      if (el && el.textContent !== String(txt)) el.textContent = String(txt);
    };
    const matchedGrpObj = data?.matched_group || groups.find((g) => g.id === chosenGroupId) || null;
    setTxt("traineeDrillGroupName", myRun?.group_name || matchedGrpObj?.name || "—");
    setTxt("traineeDrillScenarioName", displaySession?.scenario_name || "—");
    if (displaySession && myRun) {
      const elapsed = Number(myRun.metrics?.sim_elapsed_minutes || 0).toFixed(1);
      setTxt("traineeDrillProgress", `${elapsed} / ${displaySession.duration_minutes || 30} min`);
      setTxt("traineeDrillRank", `#${myRun.rank || 1} / ${(displaySession.groups || []).length}`);
      setTxt("traineeDrillScore", `${Number(myRun.score?.total_score || 0).toFixed(1)} (${tr(myRun.score?.grade || "—")})`);
    } else {
      setTxt("traineeDrillProgress", "—");
      setTxt("traineeDrillRank", "—");
      setTxt("traineeDrillScore", "—");
    }

    // 弹性多徽章考题工况任务条
    const banner = get("traineeDrillTaskBanner");
    if (banner) {
      let bannerHtml = "";
      if (!data?.connected) {
        bannerHtml = `<span class="drill-banner-tag is-warn">${escapeText(tr("无法连接教员台"))} (${escapeText(data?.teacher_hub || currentTeacherHub())})</span>`;
      } else if (displaySession) {
        const scn = displaySession.scenario_snapshot || {};
        const w = scn.weather_preset || {};
        const wTxt = w.enabled
          ? `${w.label ? `${w.label} ` : ""}${Number(w.wind_speed_mps || 0)}m/s · ${Number(w.solar_irradiance_w_m2 || 0)}W/m² · ${Number(w.air_temp_c || 0)}℃`
          : tr("沿用当前");
        const fCnt = (scn.device_faults || []).length;
        const recvActive = Boolean(data.local_receive_state?.active);
        const recvTag = recvActive
          ? `<span class="drill-banner-tag is-ok">${escapeText(tr("已接入"))} ${escapeText(data.local_receive_state.teacher_model_name || data.local_receive_state.teacher_model_id || "")}</span>`
          : `<span class="drill-banner-tag is-warn">${escapeText(tr("当前未开启接收，请点击「一键接入演练」"))}</span>`;
        bannerHtml = `
          <span class="drill-banner-tag"><strong>${escapeText(displaySession.title)}</strong></span>
          <span class="drill-banner-tag mono-cell">${escapeText(tr("气象"))}: ${escapeText(wTxt)}</span>
          <span class="drill-banner-tag ${fCnt > 0 ? "is-danger" : ""}">${escapeText(tr("注入故障"))}: ${fCnt} ${escapeText(tr("项"))}</span>
          ${recvTag}
        `;
      } else {
        bannerHtml = `<span class="drill-banner-tag">${escapeText(tr("已连接教员台"))} ${escapeText(data.teacher_hub)}</span><span class="drill-banner-tag">${escapeText(tr("暂无进行中的演练场次，可先选择小组一键接入待命"))}</span>`;
      }
      if (force || banner.dataset.renderSig !== bannerHtml) {
        banner.dataset.renderSig = bannerHtml;
        banner.innerHTML = bannerHtml;
      }
    }

    renderControlModePill(data);

    // 左侧：本组四项考核指标表（增量签名更新）
    const metricsBody = get("traineeDrillMetricsBody");
    const commentBox = get("traineeDrillCommentBox");
    if (metricsBody) {
      if (!myRun) {
        const emptySig = `empty|${document.documentElement.lang}`;
        if (force || metricsBody.dataset.renderSig !== emptySig) {
          metricsBody.dataset.renderSig = emptySig;
          metricsBody.innerHTML = `<tr><td colspan="4" class="drill-empty-cell">${escapeText(tr("暂无本组演练数据，请选择所属小组并点击「一键接入演练」"))}</td></tr>`;
        }
        if (commentBox) commentBox.hidden = true;
      } else {
        const m = myRun.metrics || {};
        const s = myRun.score || {};
        const bd = s.breakdown || {};
        const rows = [
          { name: tr("恢复供电耗时"), val: formatRestoreTime(m), score: Number(bd.restore?.score ?? 0), max: Number(bd.restore?.max ?? 30), note: localizeNote(bd.restore) },
          { name: tr("越限次数"), val: `${m.violation_count || 0} ${tr("次")}`, score: Number(bd.violation?.score ?? 0), max: Number(bd.violation?.max ?? 25), note: localizeNote(bd.violation) },
          { name: tr("弃风弃光率"), val: `${Number(m.curtailment_rate_pct || 0).toFixed(2)}%`, score: Number(bd.curtailment?.score ?? 0), max: Number(bd.curtailment?.max ?? 25), note: localizeNote(bd.curtailment) },
          { name: tr("耗油量"), val: `${Number(m.fuel_liters || 0).toFixed(2)} L`, score: Number(bd.fuel?.score ?? 0), max: Number(bd.fuel?.max ?? 20), note: localizeNote(bd.fuel) },
        ];
        const mSig = JSON.stringify([document.documentElement.lang, displaySession?.id, myRun.group_id, rows]);
        if (force || metricsBody.dataset.renderSig !== mSig) {
          metricsBody.dataset.renderSig = mSig;
          metricsBody.innerHTML = rows
            .map((r) => {
              const pct = r.max > 0 ? Math.max(0, Math.min(100, (r.score / r.max) * 100)) : 0;
              const barCls = pct >= 85 ? "is-high" : pct >= 60 ? "is-mid" : "is-low";
              return `
                <tr>
                  <td><strong>${escapeText(r.name)}</strong></td>
                  <td class="mono-cell numeric-cell">${escapeText(r.val)}</td>
                  <td class="mono-cell numeric-cell">
                    <div class="drill-score-meter">
                      <span><strong>${r.score.toFixed(1)}</strong> / ${r.max}</span>
                      <i class="drill-meter-track"><b class="drill-meter-fill ${barCls}" style="width:${pct.toFixed(0)}%"></b></i>
                    </div>
                  </td>
                  <td class="drill-note-cell">${escapeText(r.note)}</td>
                </tr>
              `;
            })
            .join("");
        }
        if (commentBox) {
          commentBox.hidden = false;
          const summaryTxt = rows.map((r) => r.note).join("；");
          commentBox.innerHTML = `<strong>${escapeText(tr("综合评定"))} (${Number(s.total_score || 0).toFixed(1)} · ${escapeText(tr(s.grade || ""))}): </strong>${escapeText(summaryTxt)}`;
        }
      }
    }

    // 右侧：导出按钮与排行榜（与选中场次完全同步）
    const csvBtn = get("traineeDrillExportCsvBtn");
    const htmlBtn = get("traineeDrillExportHtmlBtn");
    if (csvBtn) {
      csvBtn.disabled = !displaySession;
      csvBtn.dataset.sessionId = displaySession?.id || "";
    }
    if (htmlBtn) {
      htmlBtn.disabled = !displaySession;
      htmlBtn.dataset.sessionId = displaySession?.id || "";
    }

    const rankBody = get("traineeDrillRankBody");
    if (rankBody) {
      const rankGroups = [...(displaySession?.groups || [])].sort((a, b) => Number(a.rank || 99) - Number(b.rank || 99));
      const rSig = JSON.stringify([
        document.documentElement.lang,
        displaySession?.id,
        myRun?.group_id,
        rankGroups.map((g) => [g.group_id, g.rank, g.metrics?.violation_count, g.metrics?.fuel_liters, g.metrics?.curtailment_rate_pct, g.score?.total_score]),
      ]);
      if (force || rankBody.dataset.renderSig !== rSig) {
        rankBody.dataset.renderSig = rSig;
        rankBody.innerHTML = rankGroups.length
          ? rankGroups
              .map((g) => {
                const m = g.metrics || {};
                const s = g.score || {};
                const isMine = myRun && g.group_id === myRun.group_id;
                return `
                  <tr class="${isMine ? "is-selected" : ""}">
                    <td class="mono-cell drill-col-center"><strong>#${escapeText(g.rank)}</strong></td>
                    <td>
                      <strong>${escapeText(g.group_name)}</strong>
                      ${isMine ? `<span class="drill-mine-tag">${escapeText(tr("本组"))}</span>` : ""}
                    </td>
                    <td class="mono-cell numeric-cell">${escapeText(formatRestoreTime(m))}</td>
                    <td class="mono-cell numeric-cell ${Number(m.violation_count || 0) > 0 ? "is-warn-num" : ""}">${escapeText(m.violation_count || 0)}</td>
                    <td class="mono-cell numeric-cell">${Number(m.curtailment_rate_pct || 0).toFixed(2)}%</td>
                    <td class="mono-cell numeric-cell">${Number(m.fuel_liters || 0).toFixed(2)} L</td>
                    <td class="mono-cell numeric-cell"><span class="drill-score-badge ${gradeClass(s.total_score)}">${Number(s.total_score || 0).toFixed(1)}</span></td>
                    <td>${escapeText(tr(s.grade || "—"))}</td>
                    <td class="drill-action-cell">
                      <button type="button" class="compact-action-btn" data-trainee-inspect-group="${escapeText(g.group_id)}" data-trainee-inspect-session="${escapeText(displaySession.id)}">${escapeText(tr("详情"))}</button>
                    </td>
                  </tr>
                `;
              })
              .join("")
          : `<tr><td colspan="9" class="drill-empty-cell">${escapeText(tr("暂无演练成绩记录"))}</td></tr>`;
      }
    }
  }

  function abortInFlightPoll() {
    if (pollController) {
      try { pollController.abort(); } catch (_e) {}
      pollController = null;
    }
  }

  async function fetchDrillStatus({ silent = true, force = false } = {}) {
    if (pollInFlight && !force) return;
    if (force) abortInFlightPoll();
    pollInFlight = true;
    const reqEpoch = statusEpoch;
    pollController = typeof AbortController !== "undefined" ? new AbortController() : null;
    let timer = null;
    if (pollController) {
      timer = setTimeout(() => pollController.abort(), FETCH_TIMEOUT_MS);
    }
    try {
      const modelId = (typeof state !== "undefined" && state?.activeModelId) ? state.activeModelId : "";
      const hub = currentTeacherHub();
      const gid = (get("traineeDrillGroupSelect")?.value || savedGroupId() || "").trim();
      const qs = new URLSearchParams();
      if (modelId) qs.set("model_id", modelId);
      if (hub) qs.set("teacher_hub", hub);
      if (gid) qs.set("group_id", gid);
      const opts = { headers: { Accept: "application/json" } };
      if (pollController) opts.signal = pollController.signal;
      const resp = await fetch(`${baseUrl()}/api/trainee/drills/status?${qs.toString()}`, opts);
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
      if (reqEpoch !== statusEpoch) return;
      if (data.connected && data.teacher_hub) saveTeacherHub(data.teacher_hub);
      renderPage(data, { force });
    } catch (err) {
      if (err?.name === "AbortError") return;
      if (!silent) toast(`${tr("获取演练状态失败")}：${err.message}`, "error", 3000);
    } finally {
      if (timer) clearTimeout(timer);
      pollInFlight = false;
    }
  }

  async function joinSelectedDrillGroup() {
    const grpSel = get("traineeDrillGroupSelect");
    const groupId = (grpSel?.value || "").trim();
    const teacherHub = currentTeacherHub();
    if (!groupId) {
      toast(tr("请先选择要接入的演练小组"), "warn");
      return;
    }
    saveTeacherHub(teacherHub);
    saveGroupId(groupId);

    const btn = get("traineeDrillJoinBtn");
    if (btn) {
      btn.disabled = true;
      btn.dataset.busy = "1";
      btn.textContent = tr("接入中...");
    }
    statusEpoch += 1;
    abortInFlightPoll();
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), 30000) : null;
    try {
      const localModelId = (typeof state !== "undefined" && state?.activeModelId) ? state.activeModelId : "";
      const resp = await fetch(`${baseUrl()}/api/trainee/drills/join`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        signal: controller?.signal,
        body: JSON.stringify({
          model_id: localModelId,
          teacher_hub: teacherHub,
          group_id: groupId,
        }),
      });
      const result = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(result.error || `HTTP ${resp.status}`);

      // 使用统一状态重置入口与学员台核心状态机完全同步
      if (typeof applyJoinedDrillModelState === "function") {
        await applyJoinedDrillModelState(result);
      }
      if (typeof addRuntimeLog === "function") {
        addRuntimeLog(
          "演练联调",
          result.joined_group?.name || groupId,
          "一键接入成功",
          `已拉取模型 ${result.joined_group?.model_id || ""} 并启动实时接收`,
          "ok",
        );
      }

      userSelectedSession = false;
      toast(`${tr("已接入演练小组")}：${result.joined_group?.name || groupId}`, "ok", 3200);
      await fetchDrillStatus({ silent: true, force: true });
    } catch (err) {
      toast(`${tr("接入演练失败")}：${err.message}`, "error", 4000);
    } finally {
      if (timer) clearTimeout(timer);
      if (btn) {
        delete btn.dataset.busy;
        btn.disabled = false;
      }
      if (latestStatus) renderPage(latestStatus, { force: true });
    }
  }

  function bindEvents() {
    const root = document.querySelector('section[data-page="drills"]');
    if (!root || boundRoot === root) return;
    boundRoot = root;
    renderHubHistoryDatalist();

    get("traineeDrillRefreshBtn")?.addEventListener("click", () => {
      saveTeacherHub(currentTeacherHub());
      fetchDrillStatus({ silent: false, force: true });
    });

    get("traineeDrillHubInput")?.addEventListener("change", () => {
      saveTeacherHub(currentTeacherHub());
      fetchDrillStatus({ silent: false, force: true });
    });

    get("traineeDrillGroupSelect")?.addEventListener("change", (e) => {
      saveGroupId(e.target?.value || "");
      if (latestStatus) renderPage(latestStatus, { force: true });
    });

    get("traineeDrillJoinBtn")?.addEventListener("click", joinSelectedDrillGroup);

    get("traineeDrillSessionSelect")?.addEventListener("change", (e) => {
      selectedSessionId = e.target?.value || "";
      userSelectedSession = Boolean(selectedSessionId && selectedSessionId !== latestStatus?.active_session?.id);
      if (latestStatus) renderPage(latestStatus, { force: true });
    });

    get("traineeDrillExportCsvBtn")?.addEventListener("click", () => {
      const sid = get("traineeDrillExportCsvBtn")?.dataset.sessionId;
      if (!sid) return;
      const hub = encodeURIComponent(currentTeacherHub());
      window.location.href = `${baseUrl()}/api/trainee/drills/report?session_id=${encodeURIComponent(sid)}&format=csv&download=1&teacher_hub=${hub}`;
    });

    get("traineeDrillExportHtmlBtn")?.addEventListener("click", () => {
      const sid = get("traineeDrillExportHtmlBtn")?.dataset.sessionId;
      if (!sid) return;
      const hub = encodeURIComponent(currentTeacherHub());
      window.open(`${baseUrl()}/api/trainee/drills/report?session_id=${encodeURIComponent(sid)}&format=html&download=0&teacher_hub=${hub}`, "_blank", "noopener");
    });

    root.addEventListener("click", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      const jumpBtn = target.closest("[data-trainee-drill-jump]");
      if (jumpBtn) {
        jumpToPage(jumpBtn.dataset.traineeDrillJump || "screen");
        return;
      }
      const inspectBtn = target.closest("[data-trainee-inspect-group]");
      if (inspectBtn) {
        openDetailDialog(inspectBtn.dataset.traineeInspectSession, inspectBtn.dataset.traineeInspectGroup);
      }
    });

    const dlg = get("traineeDrillDetailDialog");
    get("closeTraineeDrillDetailBtn")?.addEventListener("click", () => dlg?.close());
    get("confirmTraineeDrillDetailBtn")?.addEventListener("click", () => dlg?.close());
    dlg?.addEventListener("click", (e) => {
      if (e.target === dlg) dlg.close();
    });
  }

  function setActive(active) {
    const next = Boolean(active);
    if (isActive === next && (!next || activeTimerId !== null)) return;
    isActive = next;
    if (activeTimerId !== null) {
      clearInterval(activeTimerId);
      activeTimerId = null;
    }
    if (isActive) {
      bindEvents();
      fetchDrillStatus({ silent: true, force: true });
      activeTimerId = setInterval(() => {
        if (!document.hidden) fetchDrillStatus({ silent: true });
      }, ACTIVE_POLL_MS);
    }
  }

  function onLanguageChange() {
    if (latestStatus) {
      renderPage(latestStatus, { force: true });
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      fetchDrillStatus({ silent: true });
    }
  });

  window.TraineeDrillModule = {
    setActive,
    refresh: () => fetchDrillStatus({ silent: true }),
    joinSelectedDrillGroup,
    onLanguageChange,
  };

  if (document.querySelector('section[data-page="drills"].is-active')) {
    setActive(true);
  } else {
    setTimeout(() => {
      if (!document.hidden) fetchDrillStatus({ silent: true });
    }, 700);
  }
  bgTimerId = setInterval(() => {
    if (!isActive && !document.hidden) {
      fetchDrillStatus({ silent: true });
    }
  }, BG_POLL_MS);
})();
