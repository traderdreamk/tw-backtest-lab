/* 台股籌碼與分點回測實驗室 — 前端主程式 (v4.4 除權息精準還原＋極速瘦身94%＋真90日沙盒) */
(function () {
  "use strict";

  const state = {
    activeTab: "rank", // rank | deep | port | sandbox | trackB
    trackA: null,
    trackASource: "demo", // index | legacy | demo
    trackB: null,
    sandbox: null,
    sandboxLoaded: false,
    sandboxPending: null,
    sandboxLoading: false,
    detailCache: new Map(),
    detailPending: new Map(),
    deepLoadingSid: null,
    portfolioData: null,
    portfolioPending: null,
    portLoading: false,
    selectedStrategyId: null,
    selectedHorizon: "T+5",
    rankHorizon: "T+5",
    rankGroupFilter: "全部",
    useRegimeFilter: false,
    sizingMode: "whole_lot", // whole_lot | whole_lot_10m | research_equal
    exitMode: "fixed",       // fixed | trailing | r7105
    feeDiscount: 2.8,
    slippagePct: 0.2,
    lockSuccessRate: 65,
    tradeQuery: "",
    brokerQuery: "",
    brokerRoleFilter: "全部",
    excludeEtf: true,
    expandedBroker: null,
    portSelected: new Set(["inst_sync_breakout", "foreign_pullback_buy", "quiet_new_high"]),
    equityChart: null,
    scatterChart: null,
    portChart: null,
  };

  /* ---------------- 安全工具函式 ---------------- */
  function safeGet(k, fb) { try { const v = localStorage.getItem(k); return v !== null ? v : fb; } catch (_e) { return fb; } }
  function safeSet(k, v) { try { localStorage.setItem(k, v); } catch (_e) {} }
  function esc(s) { return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
  function fmtPct(v, plus = true) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    return `${plus && n > 0 ? "+" : ""}${n.toFixed(2)}%`;
  }
  function fmtRate(v) { return (v === null || v === undefined || Number.isNaN(Number(v))) ? "—" : `${Number(v).toFixed(1)}%`; }
  function twCls(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v)) || Number(v) === 0) return "tw-flat";
    return Number(v) > 0 ? "tw-up" : "tw-down";
  }
  function formatPositionQty(shares) {
    const s = Math.max(0, Math.round(Number(shares) || 0));
    if (s < 1000) return `${s.toLocaleString()}股`;
    if (s % 1000 === 0) return `${s / 1000}張`;
    return `${s.toLocaleString()}股`;
  }
  function parseOptionalNum(raw, fallback) {
    const s = String(raw ?? "").trim();
    if (s === "") return fallback;
    const n = Number(s);
    return Number.isFinite(n) ? n : fallback;
  }
  function isLimitUpHindsightStrat(strat) {
    return Boolean(strat && (strat.limit_up_hindsight || strat.id === "main_first_limit" || strat.id === "main_all_limit"));
  }
  function setNoticeVisible(id, message) {
    const el = document.getElementById(id);
    if (!el) return;
    if (message) {
      el.textContent = message;
      el.classList.remove("hidden");
    } else {
      el.textContent = "";
      el.classList.add("hidden");
    }
  }

  /* ---------------- 主題切換 ---------------- */
  function applyTheme(mode) {
    const html = document.documentElement;
    const icon = document.getElementById("themeIcon");
    if (mode === "light") { html.classList.remove("dark"); if (icon) icon.textContent = "🌙 深色"; }
    else { html.classList.add("dark"); if (icon) icon.textContent = "☀️ 淺色"; }
    safeSet("tw_lab_theme", mode);
    if (state.trackA) {
      if (state.activeTab === "deep") renderEquityChart();
      if (state.activeTab === "rank") renderScatterChart();
      if (state.activeTab === "port") renderPortfolio();
    }
  }

  function initTheme() {
    applyTheme(safeGet("tw_lab_theme", "dark"));
    document.getElementById("themeToggle")?.addEventListener("click", () => {
      applyTheme(document.documentElement.classList.contains("dark") ? "light" : "dark");
    });
  }

  /* ---------------- 載入資料（v4.4 輕量首頁索引＋按需懶載入＋快取） ---------------- */
  async function loadJson(url) {
    try {
      const r = await fetch(`${url}?t=${Date.now()}`, { cache: "no-store" });
      return r.ok ? await r.json() : null;
    } catch (_e) { return null; }
  }

  async function loadTrackAData(fetcher = loadJson) {
    const idx = await fetcher("data/results/summary_index.json");
    if (idx && idx.ready && idx.strategies?.length) {
      return { data: idx, source: "index", rawUnready: null };
    }
    const legacy = await fetcher("data/results/summary.json");
    if (legacy && legacy.ready && legacy.strategies?.length) {
      return { data: legacy, source: "legacy", rawUnready: null };
    }
    return { data: window.DEMO_TRACK_A, source: "demo", rawUnready: idx || legacy || null };
  }

  async function ensureStrategyDetail(sid, fetcher = loadJson) {
    if (!sid || state.trackASource !== "index") return null;
    if (state.detailCache.has(sid)) return state.detailCache.get(sid);
    if (state.detailPending.has(sid)) return state.detailPending.get(sid);

    state.deepLoadingSid = sid;
    setNoticeVisible("deepLoadingNotice", "⏳ 正在按需載入策略深度明細（權益曲線／月報酬／近期交易／熱力圖）...");
    const req = (async () => {
      const detail = await fetcher(`data/results/details/${sid}.json`);
      if (detail && detail.id) {
        state.detailCache.set(sid, detail);
      }
      return detail;
    })().finally(() => {
      state.detailPending.delete(sid);
      if (state.deepLoadingSid === sid) {
        state.deepLoadingSid = null;
        setNoticeVisible("deepLoadingNotice", "");
      }
      if (state.selectedStrategyId === sid && state.activeTab === "deep") {
        renderDeep();
      }
    });
    state.detailPending.set(sid, req);
    return req;
  }

  async function ensurePortfolioData(fetcher = loadJson) {
    if (state.portfolioData?.dates?.length) return state.portfolioData;
    if (state.trackA?.portfolio?.dates?.length) {
      state.portfolioData = state.trackA.portfolio;
      return state.portfolioData;
    }
    if (state.portfolioPending) return state.portfolioPending;

    state.portLoading = true;
    setNoticeVisible("portLoadingNotice", "⏳ 正在按需載入多策略日報酬序列（data/results/portfolio.json）...");
    const req = (async () => {
      let p = await fetcher("data/results/portfolio.json");
      if (!p?.dates?.length && state.trackASource === "index") {
        const legacy = await fetcher("data/results/summary.json");
        if (legacy?.portfolio?.dates?.length) p = legacy.portfolio;
      }
      if (!p?.dates?.length) p = window.DEMO_TRACK_A?.portfolio || null;
      if (p?.dates?.length) state.portfolioData = p;
      return state.portfolioData;
    })().finally(() => {
      state.portfolioPending = null;
      state.portLoading = false;
      setNoticeVisible("portLoadingNotice", "");
      if (state.activeTab === "port") renderPortfolio();
    });
    state.portfolioPending = req;
    return req;
  }

  async function ensureSandboxData(fetcher = loadJson) {
    if (state.sandboxLoaded && state.sandbox?.rows) return state.sandbox;
    if (state.sandboxPending) return state.sandboxPending;

    state.sandboxLoading = true;
    setNoticeVisible("sandboxLoadingNotice", "⏳ 正在按需載入近 90 個交易日完整沙盒股池...");
    const req = (async () => {
      const realSb = await fetcher("data/results/sandbox_pool.json");
      state.sandbox = (realSb && realSb.rows?.length) ? realSb : window.DEMO_SANDBOX;
      state.sandboxLoaded = true;
      return state.sandbox;
    })().finally(() => {
      state.sandboxPending = null;
      state.sandboxLoading = false;
      setNoticeVisible("sandboxLoadingNotice", "");
      if (state.activeTab === "sandbox" || state.sandboxLoaded) runSandbox();
    });
    state.sandboxPending = req;
    return req;
  }

  async function initData() {
    const [loadedA, realB] = await Promise.all([
      loadTrackAData(),
      loadJson("data/results/track_b.json"),
    ]);

    state.trackA = loadedA.data;
    state.trackASource = loadedA.source;
    state.trackB = (realB && typeof realB.days_count === "number") ? realB : window.DEMO_TRACK_B;
    state.portfolioData = state.trackA?.portfolio?.dates?.length ? state.trackA.portfolio : null;

    if (state.trackA.strategies?.length) state.selectedStrategyId = state.trackA.strategies[0].id;

    renderStatusBanner(loadedA.rawUnready || (loadedA.source === "demo" ? null : loadedA.data));
    renderSizingPills();
    renderRank();
    renderTrackB();
    if (state.activeTab === "deep") {
      renderDeep();
      ensureStrategyDetail(state.selectedStrategyId);
    } else if (state.activeTab === "port") {
      ensurePortfolioData();
      renderPortfolio();
    } else if (state.activeTab === "sandbox") {
      ensureSandboxData();
    }
  }

  function renderStatusBanner(realA) {
    const banner = document.getElementById("statusBanner");
    const textEl = document.getElementById("statusText");
    const metaEl = document.getElementById("statusMeta");
    const healthEl = document.getElementById("healthProgressWrap");
    const a = state.trackA;

    if (a.is_demo) {
      banner.className = "rounded-2xl border border-amber-300 dark:border-amber-700/70 bg-amber-50 dark:bg-amber-950/30 text-amber-900 dark:text-amber-200 px-4 py-3.5 text-xs sm:text-sm space-y-2";
      const extra = realA && !realA.ready && realA.message ? `（${realA.message}）` : "";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-amber-500"></span><span><strong>預覽模式（離線示範資料）</strong>：${esc(extra || "待自動衝刺排程補滿 25 個交易日後將自動切換為真實數據。")}</span>`;
      metaEl.textContent = "DEMO MODE";
      healthEl.innerHTML = "";
    } else {
      banner.className = "rounded-2xl border border-emerald-300/80 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200 px-4 py-3.5 text-xs sm:text-sm space-y-2";
      const targetDays = a.data_health?.target_days || 1220;
      const daysCount = a.data_health?.days_count || a.days_count || 0;
      const pct = Math.min(100, +(daysCount / targetDays * 100).toFixed(1));
      const progressNote = daysCount >= 1200
        ? "（已達 5 年跨多空 2022–2026 基準，每日盤後持續更新）"
        : (daysCount >= 490
          ? "（已突破 2 年，持續往 5 年跨多空 2022–2026 回補）"
          : (daysCount >= 245 ? "（已突破 1 年門檻，持續自動回補）" : "（自動分批回補中）"));
      const extraCnt = a.data_health?.extra_days_count || 0;
      const rng = a.date_range?.length === 2 ? `${a.date_range[0]} ～ ${a.date_range[1]}` : "—";
      const bench = typeof a.benchmark_total_ret === "number" ? ` · 全市場等權重基準 ${fmtPct(a.benchmark_total_ret)}` : "";
      const caMeta = a.corp_actions_meta;
      const caBadge = caMeta?.loaded
        ? ` · 官方除權息／減資 <strong>${Number(caMeta.events_count || 0).toLocaleString()}</strong> 筆`
        : " · 除權息：±10.5% 安全網模式";
      const srcBadge = state.trackASource === "index" ? " · 輕量按需載入" : "";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-emerald-500"></span><span><strong>真實歷史回測</strong>：已累積 ${daysCount} / ${targetDays} 交易日（${rng}${bench}）</span>`;
      metaEl.textContent = `更新時間：${a.generated_at}${srcBadge}`;
      healthEl.innerHTML = `
        <div class="flex flex-wrap items-center justify-between text-[11px] opacity-85">
          <span>5 年跨多空自動回補進度：<strong>${pct}%</strong> ${progressNote}</span>
          <span>含融資/當沖進階欄位：<strong>${extraCnt}</strong> 天${caBadge}</span>
        </div>
        <div class="relative w-full h-1.5 rounded-full bg-emerald-900/15 dark:bg-emerald-950 overflow-hidden">
          <div class="h-full rounded-full bg-emerald-500 transition-all" style="width:${pct}%"></div>
          <div class="absolute top-0 bottom-0 w-0.5 bg-white/80 dark:bg-slate-300/70" style="left:50%" title="2.5年里程碑 (610交易日)"></div>
        </div>
      `;
    }
  }

  /* ---------------- 頁籤切換 ---------------- */
  function setTab(tab) {
    state.activeTab = tab;
    const map = {
      rank: ["tabBtnRank", "panelRank"],
      deep: ["tabBtnDeep", "panelDeep"],
      port: ["tabBtnPort", "panelPort"],
      sandbox: ["tabBtnSandbox", "panelSandbox"],
      trackB: ["tabBtnTrackB", "panelTrackB"],
    };
    const activeCls = "px-3.5 py-2 rounded-lg text-xs sm:text-sm font-semibold transition bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm";
    const idleCls = "px-3.5 py-2 rounded-lg text-xs sm:text-sm font-semibold transition text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white";

    Object.entries(map).forEach(([k, [btnId, panelId]]) => {
      const btn = document.getElementById(btnId);
      const panel = document.getElementById(panelId);
      if (k === tab) { btn.className = activeCls; panel.classList.remove("hidden"); }
      else { btn.className = idleCls; panel.classList.add("hidden"); }
    });
    if (tab === "rank") renderScatterChart();
    if (tab === "deep") {
      renderDeep();
      ensureStrategyDetail(state.selectedStrategyId);
    }
    if (tab === "port") {
      ensurePortfolioData();
      renderPortfolio();
    }
    if (tab === "sandbox") {
      ensureSandboxData();
      if (state.sandboxLoaded) runSandbox();
    }
  }

  function _pickBucketRes(obj, horizonKey, opts = state) {
    if (!obj) return null;
    const f = Boolean(opts.useRegimeFilter);
    const exitMode = opts.exitMode || "fixed";
    const sizingMode = opts.sizingMode || "whole_lot";
    const pick = (kFiltered, kRaw) => {
      if (f && obj[kFiltered] && obj[kFiltered][horizonKey]) return obj[kFiltered][horizonKey];
      if (obj[kRaw] && obj[kRaw][horizonKey]) return obj[kRaw][horizonKey];
      return null;
    };
    if (exitMode === "r7105") {
      if (sizingMode === "whole_lot_10m") {
        const hit = pick("horizons_r7105_10m_filtered", "horizons_r7105_10m");
        if (hit) return hit;
      }
      if (sizingMode === "research_equal") {
        const hit = pick("horizons_r7105_research_filtered", "horizons_r7105_research");
        if (hit) return hit;
      }
      const hit = pick("horizons_r7105_filtered", "horizons_r7105");
      if (hit) return hit;
    }
    if (exitMode === "trailing") {
      if (sizingMode === "whole_lot_10m") {
        const hit = pick("horizons_trailing_10m_filtered", "horizons_trailing_10m");
        if (hit) return hit;
      }
      if (sizingMode === "research_equal") {
        const hit = pick("horizons_trailing_research_filtered", "horizons_trailing_research");
        if (hit) return hit;
      }
      const hit = pick("horizons_trailing_filtered", "horizons_trailing");
      if (hit) return hit;
    }
    if (sizingMode === "whole_lot_10m") {
      const hit = pick("horizons_10m_filtered", "horizons_10m");
      if (hit) return hit;
    }
    if (sizingMode === "research_equal") {
      const hit = pick("horizons_research_filtered", "horizons_research");
      if (hit) return hit;
    }
    return pick("horizons_filtered", "horizons");
  }

  function getStratHorizonRes(s, horizonKey, opts = state) {
    const base = _pickBucketRes(s, horizonKey, opts);
    if (!base) return null;
    const detObj = opts.detailObj || (s?.id && state.detailCache?.get(s.id)) || null;
    if (!detObj) return base;
    const extra = _pickBucketRes(detObj, horizonKey, opts);
    return extra ? Object.assign({}, base, extra) : base;
  }

  function getFixedBaselineHorizonRes(s, horizonKey, sizingMode = state.sizingMode) {
    if (!s) return null;
    if (sizingMode === "whole_lot_10m" && s.horizons_10m?.[horizonKey]) return s.horizons_10m[horizonKey];
    if (sizingMode === "research_equal" && s.horizons_research?.[horizonKey]) return s.horizons_research[horizonKey];
    return s.horizons?.[horizonKey] || null;
  }

  function renderSizingPills() {
    const opts = [
      { key: "whole_lot", label: "100萬整張" },
      { key: "whole_lot_10m", label: "1,000萬整張" },
      { key: "research_equal", label: "零股等額研究" },
    ];
    ["globalSizingPills", "deepSizingPills", "portSizingPills"].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.innerHTML = opts.map((o) => {
        const cls = state.sizingMode === o.key
          ? "px-2.5 py-1 rounded-lg text-xs font-semibold bg-amber-500 text-white shadow-sm"
          : "px-2.5 py-1 rounded-lg text-xs font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white";
        return `<button type="button" data-smode="${o.key}" class="${cls} transition">${o.label}</button>`;
      }).join("");
      el.querySelectorAll("button[data-smode]").forEach((btn) => btn.addEventListener("click", () => {
        state.sizingMode = btn.getAttribute("data-smode");
        renderSizingPills();
        renderRank();
        renderDeep();
        renderPortfolio();
      }));
    });
    const exitOpts = [
      { key: "fixed", label: "固定停損利(T+1)" },
      { key: "trailing", label: "移動停利(-10%)" },
      { key: "r7105", label: "🔥 7-10-5發動日" },
    ];
    ["globalExitPills", "deepExitPills"].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.innerHTML = exitOpts.map((o) => {
        const cls = state.exitMode === o.key
          ? "px-2.5 py-1 rounded-lg text-xs font-semibold bg-emerald-600 text-white shadow-sm"
          : "px-2.5 py-1 rounded-lg text-xs font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white";
        return `<button type="button" data-emode="${o.key}" class="${cls} transition">${o.label}</button>`;
      }).join("");
      el.querySelectorAll("button[data-emode]").forEach((btn) => btn.addEventListener("click", () => {
        state.exitMode = btn.getAttribute("data-emode");
        renderSizingPills();
        renderRank();
        renderDeep();
      }));
    });
  }

  /* ---------------- 分頁 1：策略總覽與排行 ---------------- */
  function renderRank() {
    const a = state.trackA;
    if (!a?.strategies?.length) return;

    const hEl = document.getElementById("rankHorizonPills");
    hEl.innerHTML = ["T+1", "T+3", "T+5", "T+10", "T+20"].map((h) => {
      const cls = h === state.rankHorizon
        ? "px-3 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-3 py-1 rounded-lg text-xs font-medium text-slate-500 dark:text-slate-400";
      return `<button type="button" data-rh="${h}" class="${cls} transition">${h}</button>`;
    }).join("");
    hEl.querySelectorAll("button[data-rh]").forEach((b) => b.addEventListener("click", () => {
      state.rankHorizon = b.getAttribute("data-rh");
      renderRank();
    }));

    const gEl = document.getElementById("rankGroupPills");
    if (gEl) {
      const mCnt = a.strategies.filter((s) => s.group === "主站動能").length;
      const wCnt = a.strategies.length - mCnt;
      const groups = [
        { key: "全部", label: `全部策略 (${a.strategies.length})` },
        { key: "主站動能", label: `🔥 主站動能 (${mCnt})` },
        { key: "籌碼波段", label: `📈 籌碼波段 (${wCnt})` },
      ];
      gEl.innerHTML = groups.map((g) => {
        const cls = state.rankGroupFilter === g.key
          ? "px-3 py-1 rounded-full text-xs font-semibold bg-rose-600 text-white shadow-sm"
          : "px-3 py-1 rounded-full text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
        return `<button type="button" data-rg="${g.key}" class="${cls} transition">${g.label}</button>`;
      }).join("");
      gEl.querySelectorAll("button[data-rg]").forEach((btn) => btn.addEventListener("click", () => {
        state.rankGroupFilter = btn.getAttribute("data-rg");
        renderRank();
      }));
    }

    const rows = a.strategies
      .filter((s) => state.rankGroupFilter === "全部" || (s.group || "籌碼波段") === state.rankGroupFilter)
      .map((s) => ({ s, r: getStratHorizonRes(s, state.rankHorizon) }))
      .filter((x) => x.r)
      .sort((x, y) => y.r.total_ret_pct - x.r.total_ret_pct);

    const tbody = document.getElementById("rankTableBody");
    tbody.innerHTML = rows.map(({ s, r }) => {
      const wf = r.walk_forward?.verdict || r.wf_verdict || "—";
      const wfShort = wf.includes("皆正") ? "前後穩健" : (wf.includes("轉弱") ? "後半轉弱" : (wf.includes("轉強") ? "近期轉強" : (wf.includes("累積") ? "累積中" : "偏弱")));
      const wfCls = wfShort === "前後穩健" ? "bg-rose-500/15 text-rose-600 dark:text-rose-300" : (wfShort === "累積中" ? "bg-amber-500/15 text-amber-600 dark:text-amber-300" : "bg-slate-500/15 text-slate-500 dark:text-slate-400");
      const cagr = typeof r.cagr_pct === "number" ? fmtPct(r.cagr_pct) : "—";
      const calmar = typeof r.calmar_ratio === "number" ? r.calmar_ratio.toFixed(2) : "—";
      const streak = typeof r.max_losing_streak === "number" ? `${r.max_losing_streak}連虧` : "—";
      const kelly = typeof r.half_kelly_pct === "number" ? (r.trades < 100 ? `${r.half_kelly_pct.toFixed(1)}%*` : `${r.half_kelly_pct.toFixed(1)}%`) : "—";
      return `
        <tr data-jump="${esc(s.id)}" class="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50 transition">
          <td class="py-3 px-2"><div class="font-bold text-slate-900 dark:text-white flex items-center gap-1.5">${s.group === "主站動能" ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-amber-500/20 text-amber-600 dark:text-amber-300">動能</span>` : ""}${esc(s.name)}${(state.exitMode === "r7105" && (s.limit_up_hindsight || s.id === "main_first_limit" || s.id === "main_all_limit")) ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-rose-500/15 text-rose-600 dark:text-rose-300" title="此策略條件要求收盤鎖死漲停，日K回測不含盤中鎖不住之假突破試錯虧損，請至深檢頁搭配盤中鎖板成功率滑桿檢視">含鎖板偏差</span>` : ""}</div><div class="text-[11px] text-slate-400">${esc(s.tag)}</div></td>
          <td class="py-3 px-2 font-mono font-bold text-right ${twCls(r.total_ret_pct)}">${fmtPct(r.total_ret_pct)}</td>
          <td class="py-3 px-2 font-mono font-semibold text-right ${twCls(r.cagr_pct)}">${cagr}</td>
          <td class="py-3 px-2 font-mono text-right tw-down">${fmtPct(r.mdd_pct, false)}</td>
          <td class="py-3 px-2 font-mono text-right"><span>${calmar}</span> <span class="text-slate-400 text-[11px]">/ ${r.sharpe_est ?? "—"}</span></td>
          <td class="py-3 px-2 font-mono text-right"><span class="${r.win_rate_pct >= 50 ? "tw-up" : "tw-down"}">${fmtRate(r.win_rate_pct)}</span> <span class="text-slate-400 text-[11px]">/ ${r.profit_factor ?? "—"}</span></td>
          <td class="py-3 px-2 font-mono text-right"><span class="tw-down">${streak}</span> <span class="text-slate-400 text-[11px]">/ ${kelly}</span></td>
          <td class="py-3 px-2 font-mono text-right">${r.trades} 筆 <span class="text-amber-500 text-[11px]">(漏${r.missed_limit_up})</span></td>
          <td class="py-3 px-2 text-center"><span class="px-2 py-0.5 rounded-full text-[11px] font-medium ${wfCls}" title="${esc(wf)}">${wfShort}</span></td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll("tr[data-jump]").forEach((tr) => tr.addEventListener("click", () => {
      state.selectedStrategyId = tr.getAttribute("data-jump");
      state.selectedHorizon = state.rankHorizon;
      setTab("deep");
    }));

    const rNotice = document.getElementById("r7105NoticeRank");
    if (rNotice) {
      if (state.exitMode === "r7105") {
        rNotice.classList.remove("hidden");
        rNotice.innerHTML = `<strong>🔥 7-10-5 發動日模式（固定本金單利校準版）：</strong>以發動當天（T 日）切入（排除一字鎖），次日開盤賣 50%、剩餘採 +10%／回落 -5%／破 5MA 或前低／硬停損 -7%。<strong>防失真校準：</strong>本模式採<strong>固定基準本金（單利不滾雪球，賺錢落袋、賠錢縮倉）</strong>避免複利滾出虛假大單；標註「含鎖板偏差」之漲停策略請點入深檢頁，拖動「盤中鎖板成功率」滑桿試算假突破 -2% 耗損後的真實期望值。`;
      } else {
        rNotice.classList.add("hidden");
      }
    }
    renderScatterChart();
  }

  function renderScatterChart() {
    const canvas = document.getElementById("scatterChart");
    if (!canvas || typeof Chart === "undefined" || !state.trackA?.strategies) return;
    const isDark = document.documentElement.classList.contains("dark");
    const gridColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.12)";
    const textColor = isDark ? "#94a3b8" : "#475569";

    const pts = state.trackA.strategies
      .filter((s) => state.rankGroupFilter === "全部" || (s.group || "籌碼波段") === state.rankGroupFilter)
      .map((s) => {
        const r = getStratHorizonRes(s, state.rankHorizon);
        return { x: r ? r.mdd_pct : 0, y: r ? r.total_ret_pct : 0, label: s.name };
      });

    if (state.scatterChart) state.scatterChart.destroy();
    state.scatterChart = new Chart(canvas.getContext("2d"), {
      type: "scatter",
      data: {
        datasets: [{
          label: `策略 (${state.rankHorizon})`,
          data: pts,
          backgroundColor: pts.map((p) => p.y >= 0 ? "#ef4444" : "#10b981"),
          pointRadius: 7, pointHoverRadius: 9,
        }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (ctx) => `${ctx.raw.label}｜報酬 ${fmtPct(ctx.raw.y)}｜MDD ${ctx.raw.x}%` } } },
        scales: {
          x: { title: { display: true, text: "最大回撤 MDD (%)（越靠右風險越小）", color: textColor }, grid: { color: gridColor }, ticks: { color: textColor } },
          y: { title: { display: true, text: "累計淨報酬 (%)", color: textColor }, grid: { color: gridColor }, ticks: { color: textColor } },
        },
      },
    });
  }

  /* ---------------- 分頁 2：單一策略深度檢驗 ---------------- */
  function calcAdjustedTradeRet(t, feeDiscount = state.feeDiscount, slippagePct = state.slippagePct) {
    const baseFeePct = 0.1425 * 0.28 * 2;
    const newFeePct = 0.1425 * (feeDiscount / 10) * 2;
    const baseSlipPct = 0.2 * 2;
    const newSlipPct = slippagePct * 2;
    const taxPct = t.is_etf ? 0.1 : 0.3;
    if (typeof t.raw_ret === "number") return +(t.raw_ret - newFeePct - newSlipPct - taxPct).toFixed(2);
    return +(t.net_ret - ((newFeePct - baseFeePct) + (newSlipPct - baseSlipPct))).toFixed(2);
  }

  function calcLockStressMetrics(avgRetPct, lockSuccessRate, singleRoundCost) {
    const p = Math.max(0.05, Math.min(1.0, Number(lockSuccessRate) / 100));
    const failLoss = -(2.0 + Number(singleRoundCost));
    const baseWinAvg = typeof avgRetPct === "number" ? avgRetPct : 0;
    const blendedAvg = +(p * baseWinAvg + (1 - p) * failLoss).toFixed(2);
    const beRate = baseWinAvg > 0 ? Math.ceil((Math.abs(failLoss) / (baseWinAvg + Math.abs(failLoss))) * 100) : null;
    const beStr = beRate !== null && beRate <= 100 ? `≥ ${beRate}%` : "無法兩平";
    return { blendedAvg, beRate, beStr, failLoss: +failLoss.toFixed(3) };
  }

  function getCurrentStrategy() {
    const list = state.trackA?.strategies || [];
    return list.find((s) => s.id === state.selectedStrategyId) || list[0];
  }

  function renderDeepCostAndTrades() {
    const strat = getCurrentStrategy();
    if (!strat) return;
    const res = getStratHorizonRes(strat, state.selectedHorizon);
    if (!res) return;

    const singleRoundCost = (0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.3).toFixed(3);
    const estAdjAvg = res.recent_trades?.length
      ? (res.recent_trades.reduce((acc, t) => acc + calcAdjustedTradeRet(t), 0) / res.recent_trades.length).toFixed(2)
      : "—";
    const costEl = document.getElementById("costImpactSummary");
    if (costEl) {
      costEl.innerHTML = `
        現股一買一賣總摩擦成本：<strong class="text-rose-500">${singleRoundCost}%</strong><br/>
        近期明細調整後均報酬：<strong class="${twCls(estAdjAvg)}">${estAdjAvg === "—" ? "—" : fmtPct(estAdjAvg)}</strong>
      `;
    }
    const lockWrap = document.getElementById("r7105LockStressWrap");
    const lockBox = document.getElementById("lockRateImpactBox");
    if (lockWrap && lockBox) {
      if (state.exitMode === "r7105" && isLimitUpHindsightStrat(strat)) {
        lockWrap.classList.remove("hidden");
        const { blendedAvg, beStr } = calcLockStressMetrics(res.avg_ret_pct, state.lockSuccessRate, singleRoundCost);
        lockBox.innerHTML = `
          含試錯實戰預期均報：<strong class="${twCls(blendedAvg)}">${fmtPct(blendedAvg)}</strong><br/>
          損益兩平鎖板率需：<strong class="text-amber-600 dark:text-amber-300">${beStr}</strong>
        `;
      } else {
        lockWrap.classList.add("hidden");
      }
    }
    renderTradesTable(res.recent_trades || []);
  }

  function normalizeYearlyRow(y, benchMap = state.trackA?.yearly_benchmark) {
    if (Array.isArray(y)) {
      const yr = String(y[0] ?? "");
      return {
        year: yr,
        ret_pct: y[1],
        bench_ret_pct: (benchMap && typeof benchMap[yr] === "number") ? benchMap[yr] : null,
        mdd_pct: y[2],
        trades: y[3],
        win_rate_pct: y[4],
      };
    }
    return y;
  }

  function renderYearlyStats(yearlyList) {
    const tbody = document.getElementById("yearlyStatsBody");
    if (!tbody) return;
    if (!yearlyList || !yearlyList.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="py-4 text-center text-xs text-slate-400">待下一次 v4.4 回測重算後顯示 2022～2026 逐年多空成績單</td></tr>`;
      return;
    }
    tbody.innerHTML = yearlyList.map((raw) => {
      const y = normalizeYearlyRow(raw);
      const excess = (typeof y.ret_pct === "number" && typeof y.bench_ret_pct === "number")
        ? +(y.ret_pct - y.bench_ret_pct).toFixed(2)
        : null;
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition font-mono">
          <td class="py-2 px-2 font-bold text-slate-800 dark:text-slate-100">${esc(y.year)}</td>
          <td class="py-2 px-2 text-right font-bold ${twCls(y.ret_pct)}">${fmtPct(y.ret_pct)}</td>
          <td class="py-2 px-2 text-right ${twCls(y.bench_ret_pct)}">${fmtPct(y.bench_ret_pct)}</td>
          <td class="py-2 px-2 text-right font-semibold ${twCls(excess)}">${fmtPct(excess)}</td>
          <td class="py-2 px-2 text-right tw-down">${fmtPct(y.mdd_pct, false)}</td>
          <td class="py-2 px-2 text-right text-slate-700 dark:text-slate-300">${y.trades} 筆 <span class="text-slate-400 text-[11px]">/ ${fmtRate(y.win_rate_pct)}</span></td>
        </tr>
      `;
    }).join("");
  }

  function renderDeep() {
    const a = state.trackA;
    if (!a?.strategies?.length) return;

    const pillsEl = document.getElementById("strategyPills");
    pillsEl.innerHTML = a.strategies.map((s) => {
      const cls = s.id === state.selectedStrategyId
        ? "px-3 py-1.5 rounded-xl text-xs font-semibold bg-rose-600 text-white shadow-sm"
        : "px-3 py-1.5 rounded-xl text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
      const prefix = s.group === "主站動能" ? "🔥 " : ""; return `<button type="button" data-sid="${esc(s.id)}" class="${cls} transition">${prefix}${esc(s.name)}</button>`;
    }).join("");
    pillsEl.querySelectorAll("button[data-sid]").forEach((b) => b.addEventListener("click", () => {
      state.selectedStrategyId = b.getAttribute("data-sid");
      renderDeep();
      ensureStrategyDetail(state.selectedStrategyId);
    }));

    const hEl = document.getElementById("horizonPills");
    hEl.innerHTML = ["T+1", "T+3", "T+5", "T+10", "T+20"].map((h) => {
      const cls = h === state.selectedHorizon
        ? "px-3 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-3 py-1 rounded-lg text-xs font-medium text-slate-500 dark:text-slate-400";
      return `<button type="button" data-h="${h}" class="${cls} transition">${h}</button>`;
    }).join("");
    hEl.querySelectorAll("button[data-h]").forEach((b) => b.addEventListener("click", () => {
      state.selectedHorizon = b.getAttribute("data-h");
      renderDeep();
    }));

    const strat = getCurrentStrategy();
    const res = getStratHorizonRes(strat, state.selectedHorizon);
    if (!res) return;

    const modeTag = state.useRegimeFilter ? ` · 空頭／急殺段已避開 ${res.skipped_bear || 0} 次訊號` : "";
    document.getElementById("strategyDescBox").innerHTML = `
      <div><span class="font-semibold text-slate-800 dark:text-slate-100">策略條件：</span>${esc(strat.desc)}${esc(modeTag)}</div>
      <span class="px-2 py-0.5 rounded-md text-xs font-medium bg-slate-200/80 dark:bg-slate-800">${esc(strat.tag)}</span>
    `;

    const rDeepNotice = document.getElementById("r7105NoticeDeep");
    if (rDeepNotice) {
      if (state.exitMode === "r7105") {
        rDeepNotice.classList.remove("hidden");
        rDeepNotice.innerHTML = `<strong>🔥 7-10-5 發動日模式（固定本金單利＋同倉合併統計）：</strong>T 日非一字鎖切入 → 次日開盤賣 50% → 剩餘部位 +10%／回落 -5%／破 5MA 或前低／硬停損 -7%。<strong>每筆進場（含賣半＋尾倉）合併計算為 1 筆部位層級交易</strong>，消除筆數與 t 值膨脹；若檢視漲停類策略，請使用上方「盤中鎖板成功率」滑桿評估假突破 -2% 試錯耗損。`;
      } else {
        rDeepNotice.classList.add("hidden");
      }
    }
    const warnEl = document.getElementById("sampleWarningA");
    if (res.low_sample) {
      warnEl.classList.remove("hidden");
      warnEl.textContent = `⚠️ 樣本數提醒：目前僅觸發 ${res.trades} 筆交易（低於 30 筆統計門檻），績效僅供初期觀察參考。`;
    } else warnEl.classList.add("hidden");

    const kpis = [
      { label: "總淨值報酬 (MTM)", val: fmtPct(res.total_ret_pct), cls: twCls(res.total_ret_pct), sub: typeof res.realized_pnl_pct === "number" ? `已實現 ${fmtPct(res.realized_pnl_pct)}｜未實現 ${fmtPct(res.unrealized_pnl_pct)}` : `單筆均報酬 ${fmtPct(res.avg_ret_pct)}` },
      { label: "最大回撤 (MDD)", val: fmtPct(res.mdd_pct, false), cls: "tw-down", sub: `夏普估算 ${res.sharpe_est ?? "—"}` },
      { label: "交易勝率", val: fmtRate(res.win_rate_pct), cls: res.win_rate_pct >= 50 ? "tw-up" : "tw-down", sub: `獲利因子 ${res.profit_factor}` },
      { label: "均賺 / 均賠", val: (typeof res.avg_win_pct === "number" && typeof res.avg_loss_pct === "number") ? `${fmtPct(res.avg_win_pct)} / ${fmtPct(res.avg_loss_pct, false)}` : "載入中…", cls: "text-slate-900 dark:text-white text-base sm:text-lg", sub: "單筆平均損益對比" },
      { label: "總成交筆數", val: `${res.trades} 筆`, cls: "text-slate-900 dark:text-white", sub: res.low_sample ? "樣本 < 30 筆" : "樣本達標" },
      { label: "一字漲停錯過", val: `${res.missed_limit_up} 筆`, cls: "text-amber-600 dark:text-amber-400", sub: "隔日鎖死買不到" },
    ];
    document.getElementById("kpiGridA").innerHTML = kpis.map((k) => `
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-3.5 shadow-sm">
        <div class="text-xs text-slate-500 dark:text-slate-400">${k.label}</div>
        <div class="mt-1 text-xl font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="mt-1 text-[11px] text-slate-400">${k.sub}</div>
      </div>
    `).join("");

    // v4.4 機構級量化風控與寫實成交防護列
    const kellyReliable = res.half_kelly_reliable ?? (res.trades >= 100);
    const riskCards = [
      { label: "年化報酬率 (CAGR)", val: typeof res.cagr_pct === "number" ? fmtPct(res.cagr_pct) : "—", cls: twCls(res.cagr_pct), sub: "以 MTM 總淨值 252 日折算" },
      { label: "卡爾瑪比率 (Calmar)", val: typeof res.calmar_ratio === "number" ? res.calmar_ratio.toFixed(2) : "—", cls: (res.calmar_ratio || 0) >= 1 ? "tw-up" : "text-slate-700 dark:text-slate-200", sub: "年化報酬 ÷ |最大回撤|" },
      { label: "歷史最大連虧", val: typeof res.max_losing_streak === "number" ? `${res.max_losing_streak} 連敗` : "—", cls: "tw-down", sub: "心理抗壓底線指標" },
      { label: "半凱利參考倉位", val: typeof res.half_kelly_pct === "number" ? `${res.half_kelly_pct.toFixed(1)}%` : "—", cls: "text-sky-600 dark:text-sky-400", sub: kellyReliable ? "樣本 ≥ 100 筆參考上限" : "樣本 < 100 筆，僅供觀察" },
      { label: "歸因：扣費前均報 / 摩擦損耗", val: typeof res.raw_avg_ret_pct === "number" ? `${fmtPct(res.raw_avg_ret_pct)} / -${Number(res.est_friction_drag_pct || 0).toFixed(1)}%` : "載入中…", cls: "text-slate-700 dark:text-slate-200 text-sm", sub: `無錢${res.skipped_unaffordable ?? 0}｜限額${res.impact_capped ?? 0}｜跌停${res.limit_down_delayed ?? 0}｜還原${res.corp_action_adjusted ?? 0}｜結算${res.corp_action_settled ?? 0}` },
      { label: "統計顯著性 (t 檢定)", val: typeof res.t_stat === "number" ? `t = ${res.t_stat.toFixed(2)}` : "—", cls: (res.t_stat || 0) >= 2.0 ? "tw-up" : ((res.t_stat || 0) <= -2.0 ? "tw-down" : "text-slate-700 dark:text-slate-200"), sub: `${res.stat_sig || "—"}（t≥2.0 具統計優勢）` },
      { label: "年化 Alpha / Beta / IR", val: typeof res.annual_alpha_pct === "number" ? `${fmtPct(res.annual_alpha_pct)} / β${Number(res.beta_est || 0).toFixed(2)}` : "—", cls: twCls(res.annual_alpha_pct), sub: `資訊比率 IR：${typeof res.info_ratio === "number" ? res.info_ratio.toFixed(2) : "—"}` },
      (() => {
        const eb = res.exit_breakdown || {};
        const tot = Math.max(1, res.trades || 0);
        const slPct = Math.round(((eb.stop_loss || 0) / tot) * 100);
        const tpCnt = (eb.take_profit || 0) + (eb.trailing_stop || 0) + (eb.split_t1 || 0);
        const tpPct = Math.round((tpCnt / tot) * 100);
        const ma5Cnt = eb.ma5_break || 0;
        const hzPct = Math.round((((eb.horizon_close || 0) + ma5Cnt) / tot) * 100);
        const extraSub = (eb.split_t1 || ma5Cnt) ? `｜分批${eb.split_t1 || 0}｜破5MA ${ma5Cnt}` : "";
        return { label: "出場原因結構", val: res.exit_breakdown ? `停損${slPct}% · 利${tpPct}% · 破/期${hzPct}%` : "載入中…", cls: "text-slate-700 dark:text-slate-200 text-sm", sub: res.exit_breakdown ? `損${eb.stop_loss || 0}｜利${eb.take_profit || 0}｜移${eb.trailing_stop || 0}${extraSub}｜期${eb.horizon_close || 0}` : "按需載入明細後顯示" };
      })(),
    ];
    document.getElementById("riskStripA").innerHTML = riskCards.map((k) => `
      <div class="rounded-xl border border-slate-200/80 dark:border-slate-800/80 bg-slate-50/80 dark:bg-slate-900/50 px-3.5 py-2.5">
        <div class="text-[11px] text-slate-500 dark:text-slate-400">${k.label}</div>
        <div class="mt-0.5 text-base font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="text-[10px] text-slate-400">${k.sub}</div>
      </div>
    `).join("");

    // Walk-Forward 驗證卡
    const wf = res.walk_forward;
    if (wf) {
      document.getElementById("walkForwardBox").innerHTML = `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3 space-y-2.5 text-xs">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-slate-500">切分點：<strong class="font-mono text-slate-700 dark:text-slate-200">${esc(wf.split_date)}</strong></span>
            <span class="px-2 py-0.5 rounded-full font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-300">${esc(wf.verdict)}</span>
          </div>
          <div class="grid grid-cols-2 gap-2.5">
            <div class="rounded-lg bg-white dark:bg-slate-900 p-2.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[11px] text-slate-400">前半段（樣本內）· ${wf.first_half.trades} 筆</div>
              <div class="mt-1 flex justify-between font-mono"><span>均報酬</span><strong class="${twCls(wf.first_half.avg_ret)}">${fmtPct(wf.first_half.avg_ret)}</strong></div>
              <div class="flex justify-between font-mono"><span>勝率</span><strong>${fmtRate(wf.first_half.win_rate)}</strong></div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 p-2.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[11px] text-slate-400">後半段（樣本外）· ${wf.second_half.trades} 筆</div>
              <div class="mt-1 flex justify-between font-mono"><span>均報酬</span><strong class="${twCls(wf.second_half.avg_ret)}">${fmtPct(wf.second_half.avg_ret)}</strong></div>
              <div class="flex justify-between font-mono"><span>勝率</span><strong>${fmtRate(wf.second_half.win_rate)}</strong></div>
            </div>
          </div>
        </div>
      `;
    } else if (state.trackASource === "index" && !state.detailCache.has(strat.id)) {
      document.getElementById("walkForwardBox").innerHTML = `<div class="rounded-xl bg-slate-50/70 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800 px-3 py-4 text-xs text-slate-400 text-center">⏳ 載入前後段樣本外驗證中...</div>`;
    }

    const rgOrder = [
      { key: "多頭", badge: "bg-rose-500/10 text-rose-600 dark:text-rose-400" },
      { key: "盤整", badge: "bg-slate-500/10 text-slate-600 dark:text-slate-300" },
      { key: "空頭", badge: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
    ];
    document.getElementById("regimeCards").innerHTML = rgOrder.map((r) => {
      const d = (res.regime_stats || {})[r.key] || { trades: 0, win_rate: null, avg_ret: null };
      return `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-2.5 space-y-1">
          <div class="flex items-center justify-between"><span class="px-1.5 py-0.5 rounded text-[11px] font-semibold ${r.badge}">${r.key}</span><span class="text-[11px] font-mono text-slate-400">${d.trades}筆</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">均報酬</span><span class="font-bold font-mono ${twCls(d.avg_ret)}">${fmtPct(d.avg_ret)}</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">勝率</span><span class="font-semibold font-mono">${fmtRate(d.win_rate)}</span></div>
        </div>
      `;
    }).join("");

    const mList = res.monthly_returns || [];
    document.getElementById("monthlyGrid").innerHTML = mList.length ? mList.map((m) => `
      <div class="rounded-lg border border-slate-200/80 dark:border-slate-800 px-2.5 py-1.5 text-center font-mono">
        <div class="text-[10px] text-slate-400">${esc(m.ym)}</div>
        <div class="text-xs font-bold ${twCls(m.ret_pct)}">${fmtPct(m.ret_pct)}</div>
      </div>
    `).join("") : `<span class="text-xs text-slate-400">${state.trackASource === "index" && !state.detailCache.has(strat.id) ? "⏳ 載入月度分佈資料中..." : "尚無月度分佈資料"}</span>`;

    const eqSub = document.getElementById("equitySubTitle");
    if (eqSub) {
      const capLabel = state.sizingMode === "whole_lot_10m"
        ? "基準資金 1,000 萬元 · 嚴格整張最多 5 檔（單筆 ≤ 3% 日成交額）"
        : (state.sizingMode === "research_equal"
          ? "基準資金 100 萬元 · 零股等額研究（1 元低消、最多 5 檔）"
          : "基準資金 100 萬元 · 嚴格整張最多 5 檔");
      const entryLabel = state.exitMode === "r7105"
        ? "T 日發動日切入（固定本金單利・7-10-5 同倉合併統計）"
        : (state.exitMode === "trailing" ? "T+1 開盤進場（移動停利 -10%）" : "T+1 開盤進場（固定停損利）");
      eqSub.textContent = `${capLabel} · ${entryLabel} · 官方除權息／減資精準還原（±10.5% 安全網）＆一字跌停延後出場`;
    }
    const entryCol = document.getElementById("entryDateColHead");
    if (entryCol) {
      entryCol.textContent = state.exitMode === "r7105" ? "進場日 (T日確認)" : "進場日 (T+1開)";
    }
    const trTitle = document.getElementById("tradesTitle");
    if (trTitle) {
      const cnt = (res.recent_trades || []).length;
      trTitle.textContent = `近期模擬交易明細（最新 ${cnt || 20} 筆）`;
    }

    renderYearlyStats(res.yearly_stats || []);
    renderOpenPositions(res.open_positions || []);
    renderHeatmap(strat.heatmap || state.detailCache.get(strat.id)?.heatmap);
    renderDeepCostAndTrades();
    renderEquityChart();
  }

  function renderOpenPositions(openList) {
    const box = document.getElementById("openPositionsBox");
    if (!box) return;
    if (!openList || !openList.length) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-bold text-sky-900 dark:text-sky-200">期末尚未平倉部位（共 ${openList.length} 檔，浮動損益已計入總淨值與權益曲線）</h3>
        <span class="text-[11px] text-sky-700 dark:text-sky-300">未實現部位不計入已實現勝率</span>
      </div>
      <div class="flex flex-wrap gap-2 text-xs font-mono">
        ${openList.map((p) => `
          <div class="rounded-xl border border-sky-200/80 dark:border-sky-800 bg-white dark:bg-slate-900 px-3 py-1.5">
            <strong>${esc(p.code)} ${esc(p.name)}</strong> (${formatPositionQty(p.shares)}) · 進 ${Number(p.entry_px).toFixed(2)} → 現 ${Number(p.last_px).toFixed(2)}
            <span class="ml-1 font-bold ${twCls(p.unrealized_pct)}">${fmtPct(p.unrealized_pct)}</span>
          </div>
        `).join("")}
      </div>
    `;
  }

  function renderHeatmap(hm) {
    const el = document.getElementById("heatmapContainer");
    if (!hm?.rows) {
      el.innerHTML = `<div class="text-xs text-slate-400 py-4">${state.trackASource === "index" && state.deepLoadingSid ? "⏳ 載入熱力圖中..." : "暫無熱力圖"}</div>`;
      return;
    }
    const headers = hm.x_labels.map((x) => `<th class="py-1.5 px-2 text-center font-mono text-xs text-slate-500">${esc(x)}</th>`).join("");
    const rowsHtml = hm.rows.map((r) => {
      const cells = r.cells.map((c) => {
        let bg = "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300";
        if (c.ret >= 15) bg = "bg-rose-600 text-white";
        else if (c.ret >= 5) bg = "bg-rose-500/80 text-white";
        else if (c.ret > 0) bg = "bg-rose-500/20 text-rose-700 dark:text-rose-300";
        else if (c.ret <= -10) bg = "bg-emerald-700 text-white";
        else if (c.ret < 0) bg = "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300";
        return `<td class="p-1"><div class="rounded-lg py-2 px-1.5 text-center ${bg}" title="MDD ${c.mdd}%｜${c.trades}筆"><div class="font-mono font-bold text-xs">${fmtPct(c.ret)}</div><div class="text-[10px] opacity-80 font-mono">MDD ${c.mdd}%</div></div></td>`;
      }).join("");
      return `<tr><td class="py-1.5 px-2 font-mono text-xs text-slate-500 whitespace-nowrap">停損 ${r.stop_loss}%</td>${cells}</tr>`;
    }).join("");
    el.innerHTML = `<table class="w-full border-collapse min-w-[360px]"><thead><tr><th class="py-1.5 px-2 text-left text-xs text-slate-400">停損 ＼ 持有</th>${headers}</tr></thead><tbody>${rowsHtml}</tbody></table>`;
  }

  function formatTradeReasonHtml(t) {
    const main = `<span class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">${esc(t.reason)}</span>`;
    if (!Array.isArray(t.legs) || t.legs.length <= 1) return main;
    const legLines = t.legs.map((lg, idx) => {
      const label = idx === 0 ? "分批1" : (idx === t.legs.length - 1 ? "尾倉" : `分批${idx + 1}`);
      const qtyStr = typeof lg.shares === "number" ? ` ${formatPositionQty(lg.shares)}` : "";
      const retStr = typeof lg.net_ret === "number"
        ? ` <span class="${twCls(lg.net_ret)} font-semibold">(${fmtPct(lg.net_ret)})</span>`
        : "";
      return `<div>${label}${qtyStr}: ${esc(lg.exit_date)} @${Number(lg.exit_px).toFixed(2)} ${esc(lg.reason)}${retStr}</div>`;
    }).join("");
    return `${main}<div class="mt-1 space-y-0.5 text-[11px] font-mono text-slate-500 dark:text-slate-400">${legLines}</div>`;
  }

  function renderTradesTable(trades) {
    const tbody = document.getElementById("tradesTableBody");
    const q = state.tradeQuery.trim().toLowerCase();
    const list = q ? trades.filter((t) => {
      const legText = Array.isArray(t.legs) ? t.legs.map((lg) => `${lg.reason} ${lg.exit_date}`).join(" ") : "";
      return `${t.code} ${t.name} ${t.reason} ${t.regime} ${legText}`.toLowerCase().includes(q);
    }) : trades;
    if (!list.length) {
      const msg = (state.trackASource === "index" && state.deepLoadingSid)
        ? "⏳ 載入近期交易明細中..."
        : "查無符合條件之模擬交易紀錄";
      tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-slate-400">${msg}</td></tr>`;
      return;
    }
    tbody.innerHTML = list.map((t) => {
      const adj = calcAdjustedTradeRet(t);
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition align-top">
          <td class="py-2 px-2 font-medium whitespace-nowrap"><span class="font-mono text-slate-500 mr-1">${esc(t.code)}</span>${esc(t.name)}</td>
          <td class="py-2 px-2 font-mono text-slate-500">${esc(t.signal_date)}</td>
          <td class="py-2 px-2 font-mono">${esc(t.entry_date)}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(t.entry_px).toFixed(2)}</td>
          <td class="py-2 px-2 font-mono">${esc(t.exit_date)}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(t.exit_px).toFixed(2)}</td>
          <td class="py-2 px-2 text-xs">${formatTradeReasonHtml(t)}</td>
          <td class="py-2 px-2 text-xs">${esc(t.regime)}</td>
          <td class="py-2 px-2 font-mono font-bold text-right ${twCls(adj)}">${fmtPct(adj)}</td>
        </tr>
      `;
    }).join("");
  }

  function renderEquityChart() {
    const canvas = document.getElementById("equityChart");
    if (!canvas || typeof Chart === "undefined") return;
    const strat = getCurrentStrategy();
    const curve = getStratHorizonRes(strat, state.selectedHorizon)?.equity_curve || [];
    const isCompact = curve.length > 0 && Array.isArray(curve[0]);
    const sharedDates = state.trackA?.chart_dates || state.portfolioData?.dates || state.trackA?.portfolio?.dates || [];
    const sharedBench = state.trackA?.benchmark_curve || [];
    const labels = isCompact ? sharedDates.slice(0, curve.length) : curve.map((p) => p.date);
    const retData = isCompact ? curve.map((p) => p[0]) : curve.map((p) => p.ret_pct);
    const benchData = isCompact ? sharedBench.slice(0, curve.length) : curve.map((p) => p.bench_pct ?? null);
    const ddData = isCompact ? curve.map((p) => p[1]) : curve.map((p) => p.dd_pct);

    const isDark = document.documentElement.classList.contains("dark");
    const gridColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.12)";
    const textColor = isDark ? "#94a3b8" : "#475569";

    if (state.equityChart) state.equityChart.destroy();
    state.equityChart = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "策略淨報酬 (%)", data: retData, borderColor: "#ef4444", borderWidth: 2, pointRadius: 0, tension: 0.2, fill: false },
          { label: "全市場等權重基準 (%)", data: benchData, borderColor: "#38bdf8", borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0, tension: 0.2, fill: false },
          { label: "回撤 MDD (%)", data: ddData, borderColor: "#10b981", backgroundColor: "rgba(16, 185, 129, 0.18)", borderWidth: 1.2, pointRadius: 0, tension: 0.2, fill: true },
        ],
      },
      options: {
        responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtPct(ctx.parsed.y)}` } } },
        scales: {
          x: { grid: { display: false }, ticks: { color: textColor, maxTicksLimit: 8, font: { size: 11 } } },
          y: { grid: { color: gridColor }, ticks: { color: textColor, font: { size: 11 }, callback: (v) => `${v}%` } },
        },
      },
    });
  }

  function exportCurrentTradesCsv() {
    const strat = getCurrentStrategy();
    const trades = getStratHorizonRes(strat, state.selectedHorizon)?.recent_trades || [];
    if (!trades.length) return;
    const header = ["代號", "名稱", "訊號日", "進場日", "進場價", "出場日", "出場價", "出場原因", "分批明細", "環境", "調整後淨報酬(%)"];
    const lines = [header.join(",")].concat(trades.map((t) => {
      const legsStr = Array.isArray(t.legs) && t.legs.length > 1
        ? t.legs.map((lg) => `${lg.exit_date}@${lg.exit_px}(${lg.reason}:${lg.net_ret}%)`).join(" | ")
        : "";
      return [
        t.code, `"${t.name}"`, t.signal_date, t.entry_date, t.entry_px, t.exit_date, t.exit_px, `"${t.reason}"`, `"${legsStr}"`, t.regime, calcAdjustedTradeRet(t)
      ].join(",");
    }));
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${strat.id}_${state.selectedHorizon}_trades.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  /* ---------------- 分頁 3：多策略混搭室 ---------------- */
  function pearsonCorr(a, b) {
    const n = Math.min(a.length, b.length);
    if (n < 5) return 0;
    let ma = 0, mb = 0;
    for (let i = 0; i < n; i++) { ma += a[i]; mb += b[i]; }
    ma /= n; mb /= n;
    let num = 0, da = 0, db = 0;
    for (let i = 0; i < n; i++) {
      const xa = a[i] - ma, xb = b[i] - mb;
      num += xa * xb; da += xa * xa; db += xb * xb;
    }
    return (da > 1e-9 && db > 1e-9) ? +(num / Math.sqrt(da * db)).toFixed(2) : 0;
  }

  function renderPortfolio() {
    const a = state.trackA;
    const p = state.portfolioData || a?.portfolio;
    if (!a?.strategies?.length || !p?.dates?.length) return;

    const cbWrap = document.getElementById("portCheckboxes");
    cbWrap.innerHTML = a.strategies.map((s) => {
      const checked = state.portSelected.has(s.id) ? "checked" : "";
      const activeCls = checked ? "border-rose-500 bg-rose-500/10 text-rose-700 dark:text-rose-300" : "border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-600 dark:text-slate-400";
      return `
        <label class="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border text-xs font-semibold cursor-pointer transition ${activeCls}">
          <input type="checkbox" data-psid="${esc(s.id)}" ${checked} class="accent-rose-500 w-3.5 h-3.5" />
          <span>${esc(s.name)}</span>
        </label>
      `;
    }).join("");

    cbWrap.querySelectorAll("input[data-psid]").forEach((inp) => inp.addEventListener("change", () => {
      const id = inp.getAttribute("data-psid");
      if (inp.checked) state.portSelected.add(id);
      else if (state.portSelected.size > 1) state.portSelected.delete(id);
      else inp.checked = true;
      renderPortfolio();
    }));

    const modeRetsMap = (p.strategy_daily_rets_by_mode && p.strategy_daily_rets_by_mode[state.sizingMode]) || p.strategy_daily_rets || {};
    const selectedIds = Array.from(state.portSelected).filter((id) => modeRetsMap[id]);
    const nDays = p.dates.length;
    let eq = 100, peak = 100, maxDd = 0, bEq = 100;
    const portCurve = [], benchCurve = [], blendedDaily = [];

    for (let i = 0; i < nDays; i++) {
      const avgDaily = selectedIds.length
        ? selectedIds.reduce((sum, id) => sum + (modeRetsMap[id][i] || 0), 0) / selectedIds.length
        : 0;
      blendedDaily.push(avgDaily);
      eq *= (1 + avgDaily / 100);
      bEq *= (1 + (p.benchmark_daily_rets[i] || 0) / 100);
      if (eq > peak) peak = eq;
      const dd = (eq - peak) / peak * 100;
      if (dd < maxDd) maxDd = dd;
      portCurve.push(+(eq - 100).toFixed(2));
      benchCurve.push(+(bEq - 100).toFixed(2));
    }

    const totalRet = +(eq - 100).toFixed(2);
    const meanD = blendedDaily.reduce((x, y) => x + y, 0) / nDays;
    const stdD = Math.sqrt(blendedDaily.reduce((x, y) => x + (y - meanD) ** 2, 0) / nDays);
    const sharpe = stdD > 1e-9 ? +((meanD / stdD) * Math.sqrt(252)).toFixed(2) : 0;

    const avgSingleMdd = selectedIds.length
      ? +(selectedIds.reduce((s, id) => {
          const st = a.strategies.find((x) => x.id === id);
          return s + (getFixedBaselineHorizonRes(st, "T+5", state.sizingMode)?.mdd_pct || 0);
        }, 0) / selectedIds.length).toFixed(2)
      : 0;

    document.getElementById("portKpis").innerHTML = [
      { label: "混搭組合累計報酬", val: fmtPct(totalRet), cls: twCls(totalRet), sub: `共混搭 ${selectedIds.length} 組策略` },
      { label: "組合最大回撤 MDD", val: fmtPct(maxDd, false), cls: "tw-down", sub: `單策略平均 MDD ${avgSingleMdd}%` },
      { label: "組合年化夏普估算", val: `${sharpe}`, cls: sharpe >= 1 ? "tw-up" : "text-slate-900 dark:text-white", sub: "越高代表單位風險報酬越佳" },
      { label: "對比等權基準超額報酬", val: fmtPct(totalRet - (benchCurve[nDays - 1] || 0)), cls: twCls(totalRet - (benchCurve[nDays - 1] || 0)), sub: `全市場等權重基準 ${fmtPct(benchCurve[nDays - 1] || 0)}` },
    ].map((k) => `
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-3.5 shadow-sm">
        <div class="text-xs text-slate-500">${k.label}</div>
        <div class="mt-1 text-xl font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="mt-1 text-[11px] text-slate-400">${k.sub}</div>
      </div>
    `).join("");

    const canvas = document.getElementById("portChart");
    if (canvas && typeof Chart !== "undefined") {
      const isDark = document.documentElement.classList.contains("dark");
      const gridColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.12)";
      const textColor = isDark ? "#94a3b8" : "#475569";
      if (state.portChart) state.portChart.destroy();
      state.portChart = new Chart(canvas.getContext("2d"), {
        type: "line",
        data: {
          labels: p.dates,
          datasets: [
            { label: "混搭組合 (%)", data: portCurve, borderColor: "#ef4444", borderWidth: 2.2, pointRadius: 0, tension: 0.2 },
            { label: "全市場等權重基準 (%)", data: benchCurve, borderColor: "#38bdf8", borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0, tension: 0.2 },
          ],
        },
        options: {
          responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
          plugins: { legend: { display: false } },
          scales: {
            x: { grid: { display: false }, ticks: { color: textColor, maxTicksLimit: 8, font: { size: 11 } } },
            y: { grid: { color: gridColor }, ticks: { color: textColor, font: { size: 11 }, callback: (v) => `${v}%` } },
          },
        },
      });
    }

    const strats = a.strategies;
    const head = strats.map((s) => `<th class="p-1.5 text-[11px] font-medium text-center text-slate-500 whitespace-nowrap">${esc(s.name.slice(0, 4))}</th>`).join("");
    const body = strats.map((s1) => {
      const cells = strats.map((s2) => {
        const c = s1.id === s2.id ? 1.0 : pearsonCorr(modeRetsMap[s1.id] || [], modeRetsMap[s2.id] || []);
        let bg = "bg-slate-100 dark:bg-slate-800 text-slate-500";
        if (s1.id === s2.id) bg = "bg-slate-200 dark:bg-slate-700 text-slate-400";
        else if (c >= 0.65) bg = "bg-rose-500/40 text-rose-800 dark:text-rose-200 font-bold";
        else if (c >= 0.35) bg = "bg-rose-500/15 text-rose-700 dark:text-rose-300";
        else if (c <= 0.15) bg = "bg-sky-500/20 text-sky-700 dark:text-sky-300 font-semibold";
        return `<td class="p-1"><div class="rounded py-1.5 text-center font-mono text-[11px] ${bg}">${c.toFixed(2)}</div></td>`;
      }).join("");
      return `<tr><td class="p-1.5 text-xs font-medium whitespace-nowrap text-slate-600 dark:text-slate-300">${esc(s1.name)}</td>${cells}</tr>`;
    }).join("");
    document.getElementById("corrMatrixWrap").innerHTML = `<table class="w-full border-collapse min-w-[600px]"><thead><tr><th></th>${head}</tr></thead><tbody>${body}</tbody></table>`;
  }

  /* ---------------- 分頁 4：自訂濾網即時沙盒 ---------------- */
  function decodeSandboxRows(sb) {
    if (!sb || !Array.isArray(sb.rows)) return [];
    if (Array.isArray(sb.dates) && Array.isArray(sb.stocks)) {
      const dates = sb.dates;
      const stocks = sb.stocks;
      return sb.rows.map((r) => {
        const st = stocks[r[1]] || ["", ""];
        const flg = Number(r[9]) || 0;
        return {
          dt: dates[r[0]] || "",
          code: String(st[0] ?? ""),
          name: String(st[1] ?? ""),
          pct: Number(r[2]),
          vol: Number(r[3]),
          vr5: Number(r[4]),
          f: Number(r[5]),
          t: Number(r[6]),
          mb: Number(r[7]),
          dtRatio: Number(r[8]),
          aboveMa20: (flg & 1) === 1,
          locked: (flg & 2) === 2,
          r1: r[10],
          r3: r[11],
          r5: r[12],
          r10: r[13],
        };
      });
    }
    return sb.rows.map((r) => ({
      dt: String(r[0] ?? ""),
      code: String(r[1] ?? ""),
      name: String(r[2] ?? ""),
      pct: Number(r[3]),
      vol: Number(r[4]),
      vr5: Number(r[5]),
      f: Number(r[6]),
      t: Number(r[7]),
      aboveMa20: Number(r[9]) === 1,
      mb: Number(r[10]),
      dtRatio: Number(r[11]),
      locked: Number(r[12]) === 1,
      r1: r[13],
      r3: r[14],
      r5: r[15],
      r10: r[16],
    }));
  }

  function runSandbox() {
    const sb = state.sandbox;
    if (!sb?.rows) return;
    const rows = decodeSandboxRows(sb);
    const metaEl = document.getElementById("sandboxPoolMeta");
    if (metaEl) {
      const rng = (sb.date_range && sb.date_range.length === 2) ? `${sb.date_range[0]} ～ ${sb.date_range[1]}` : "—";
      const tDays = typeof sb.trading_days === "number" ? sb.trading_days : new Set(rows.map((x) => x.dt)).size;
      const totSig = typeof sb.total_signals === "number" ? sb.total_signals : rows.length;
      metaEl.textContent = `真實涵蓋區間：${rng}（共 ${tDays} 個交易日｜總訊號池 ${totSig.toLocaleString()} 筆）`;
    }

    const minF = parseOptionalNum(document.getElementById("sbForeign").value, -999999);
    const minT = parseOptionalNum(document.getElementById("sbTrust").value, -999999);
    const minVol = parseOptionalNum(document.getElementById("sbVol").value, 0);
    const minVr5 = parseOptionalNum(document.getElementById("sbVr5").value, 0);
    const pctMin = parseOptionalNum(document.getElementById("sbPctMin").value, -100);
    const pctMax = parseOptionalNum(document.getElementById("sbPctMax").value, 100);
    const mbMax = parseOptionalNum(document.getElementById("sbMbMax").value, 999999999);
    const dtMax = parseOptionalNum(document.getElementById("sbDtMax").value, 100);
    const horizonKey = document.getElementById("sbHorizon").value;
    const aboveMa20 = document.getElementById("sbAboveMa20").checked;
    const noEtf = document.getElementById("sbNoEtf").checked;
    const hKey = ({ r1: "r1", r3: "r3", r5: "r5", r10: "r10" })[horizonKey] || "r5";

    const roundCostStock = 0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.3;
    const roundCostEtf = 0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.1;

    const matched = [];
    let missedLocked = 0;
    for (const r of rows) {
      if (noEtf && r.code.startsWith("00")) continue;
      if (r.f < minF || r.t < minT || r.vol < minVol || r.vr5 < minVr5) continue;
      if (r.pct < pctMin || r.pct > pctMax) continue;
      if (r.mb > mbMax || r.dtRatio > dtMax) continue;
      if (aboveMa20 && !r.aboveMa20) continue;
      if (r.locked) { missedLocked += 1; continue; }
      const rawRet = r[hKey];
      if (rawRet === null || rawRet === undefined) continue;
      const cost = r.code.startsWith("00") ? roundCostEtf : roundCostStock;
      matched.push({ dt: r.dt, code: r.code, name: r.name, pct: r.pct, vol: r.vol, f: r.f, t: r.t, mb: r.mb, netRet: +(Number(rawRet) - cost).toFixed(2) });
    }

    const n = matched.length;
    const wins = matched.filter((x) => x.netRet > 0).length;
    const wr = n ? (wins / n * 100) : null;
    const avgRet = n ? (matched.reduce((a, b) => a + b.netRet, 0) / n) : null;
    const sumRet = n ? matched.reduce((a, b) => a + b.netRet, 0) : 0;

    document.getElementById("sandboxKpis").innerHTML = [
      { label: "符合成交筆數", val: `${n} 筆`, cls: "text-slate-900 dark:text-white", sub: n < 30 ? "樣本 < 30 僅供參考" : "樣本達標" },
      { label: "一字漲停錯過", val: `${missedLocked} 筆`, cls: "text-amber-500", sub: "已自動剔除" },
      { label: "扣成本勝率", val: fmtRate(wr), cls: (wr ?? 0) >= 50 ? "tw-up" : "tw-down", sub: `勝 ${wins} / 負 ${n - wins}` },
      { label: "單筆平均淨報酬", val: fmtPct(avgRet), cls: twCls(avgRet), sub: "已扣手續費/稅/滑價" },
      { label: "等權累積單利", val: fmtPct(sumRet / 5), cls: twCls(sumRet), sub: "以 5 檔分倉估算" },
    ].map((k) => `
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-3.5 shadow-sm">
        <div class="text-xs text-slate-500">${k.label}</div>
        <div class="mt-1 text-xl font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="mt-1 text-[11px] text-slate-400">${k.sub}</div>
      </div>
    `).join("");

    const show = matched.slice(-50).reverse();
    document.getElementById("sandboxTableBody").innerHTML = show.length ? show.map((m) => `
      <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
        <td class="py-2 px-2 font-mono text-slate-500">${esc(m.dt)}</td>
        <td class="py-2 px-2 font-medium"><span class="font-mono text-slate-400 mr-1">${esc(m.code)}</span>${esc(m.name)}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.pct)}">${fmtPct(m.pct)}</td>
        <td class="py-2 px-2 font-mono text-right">${m.vol.toLocaleString()}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.f)}">${m.f.toLocaleString()}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.t)}">${m.t.toLocaleString()}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.mb)}">${m.mb.toLocaleString()}</td>
        <td class="py-2 px-2 font-mono font-bold text-right ${twCls(m.netRet)}">${fmtPct(m.netRet)}</td>
      </tr>
    `).join("") : `<tr><td colspan="8" class="py-6 text-center text-slate-400">此條件過嚴，請放寬門檻後再按「立即執行回測」</td></tr>`;
  }

  /* ---------------- 分頁 5：軌道 B 分點 DNA 與集保 ---------------- */
  function renderTrackB() {
    const b = state.trackB;
    if (!b) return;
    const target = b.unlock_target_days || 30;
    const pct = Math.min(100, Math.round((b.days_count / target) * 100));
    const rng = b.date_range?.length === 2 ? `${b.date_range[0]} ～ ${b.date_range[1]}` : "尚未有資料";
    const brCount = b.broker_count || (b.brokers ? b.brokers.length : 27);
    const countBadge = document.getElementById("brokerCountBadge");
    if (countBadge) countBadge.textContent = String(brCount);

    const archDays = typeof b.archive_days_count === "number" ? b.archive_days_count : b.days_count;
    const bfDays = typeof b.broker_backfill_days === "number" ? b.broker_backfill_days : 0;
    const breakdown = bfDays > 0
      ? `（主站每日冷備份 ${archDays} 天 ＋ 歷史自動追溯 ${bfDays} 天）`
      : `（含自動分批歷史追溯排程，每 4 小時補 3 天，目標近 45 個交易日）`;

    document.getElementById("trackBProgressCard").innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="flex items-center gap-2">
            <h2 class="text-base font-bold">軌道 B：VIP 分點歷史追溯與冷備份同步進度</h2>
            <span class="px-2 py-0.5 rounded-full text-xs font-semibold ${b.sample_warning ? "bg-amber-500/15 text-amber-600 dark:text-amber-300" : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"}">
              ${b.sample_warning ? "樣本累積中／僅供參考" : "樣本達標（≥30天）"}
            </span>
          </div>
          <p class="text-xs text-slate-500 dark:text-slate-400 mt-1">
            目前追蹤 <strong>${brCount}</strong> 家 VIP 分點，已累計 <strong>${b.days_count}</strong> 個交易日（${rng}）${breakdown}
          </p>
        </div>
        <div class="text-right font-mono">
          <div class="text-xl font-bold">${b.days_count} / ${target} <span class="text-xs font-normal text-slate-400">天</span></div>
          <div class="text-[11px] text-slate-400">解鎖進度 ${pct}%</div>
        </div>
      </div>
      <div class="w-full h-2.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
        <div class="h-full rounded-full bg-gradient-to-r from-rose-500 to-amber-500 transition-all" style="width:${pct}%"></div>
      </div>
    `;

    renderLimitUpBrokerCompare();
    renderBrokerRolePills();
    renderBrokerTable();
    renderTdcc();
    renderCobuyAndEvents();
  }

  function renderLimitUpBrokerCompare() {
    const box = document.getElementById("limitUpBrokerCompareBox");
    const list = state.trackB?.limit_up_broker_compare || [];
    if (!box) return;
    if (!list.length) {
      box.innerHTML = `
        <div>
          <h2 class="text-sm sm:text-base font-bold">鎖漲停隔日對照：波段主力（凱基信義／三多／富邦新店＋外資）vs 純隔日沖</h2>
          <p class="text-xs text-slate-500 dark:text-slate-400">待下一次軌道 B 同步更新後將自動顯示鎖漲停分點派系對照統計。</p>
        </div>`;
      return;
    }
    box.innerHTML = `
      <div>
        <h2 class="text-sm sm:text-base font-bold">🔥 鎖漲停隔日對照：波段主力／外資鎖碼 vs 純隔日沖鎖板</h2>
        <p class="text-xs text-slate-500 dark:text-slate-400">直接對照「凱基信義／凱基三多／富邦新店＋外資」鎖漲停，與「純隔日沖」鎖漲停的隔日跳空、開高倒貨率與 T+3 續航力（供決定隔天開盤要全出或留一半跑 7-10-5）</p>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
        ${list.map((c) => {
          const badge = c.key === "swing_foreign_only"
            ? "bg-rose-500/15 text-rose-600 dark:text-rose-300"
            : (c.key === "pure_daytrade_only" ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" : "bg-amber-500/15 text-amber-700 dark:text-amber-300");
          return `
            <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3.5 space-y-2">
              <div class="flex items-center justify-between gap-2">
                <span class="px-2 py-0.5 rounded-full text-xs font-bold ${badge}">${esc(c.label)}</span>
                <span class="text-[11px] font-mono text-slate-400">${c.samples} 筆${c.low_sample ? " (累積中)" : ""}</span>
              </div>
              <p class="text-[11px] text-slate-500 dark:text-slate-400 leading-relaxed">${esc(c.desc)}</p>
              <div class="grid grid-cols-2 gap-2 pt-1 text-xs font-mono">
                <div class="rounded-lg bg-white dark:bg-slate-900 p-2 border border-slate-200/60 dark:border-slate-800">
                  <div class="text-[10px] text-slate-400">隔日開盤跳空</div>
                  <div class="font-bold ${twCls(c.avg_t1_gap_pct)}">${fmtPct(c.avg_t1_gap_pct)}</div>
                </div>
                <div class="rounded-lg bg-white dark:bg-slate-900 p-2 border border-slate-200/60 dark:border-slate-800">
                  <div class="text-[10px] text-slate-400">開高走低倒貨率</div>
                  <div class="font-bold ${(c.ohcl_pct || 0) >= 60 ? "tw-down" : "text-slate-700 dark:text-slate-200"}">${fmtRate(c.ohcl_pct)}</div>
                </div>
                <div class="rounded-lg bg-white dark:bg-slate-900 p-2 border border-slate-200/60 dark:border-slate-800">
                  <div class="text-[10px] text-slate-400">鎖板→T+1收盤</div>
                  <div class="font-bold ${twCls(c.t1_close_vs_c0_pct)}">${fmtPct(c.t1_close_vs_c0_pct)}</div>
                </div>
                <div class="rounded-lg bg-white dark:bg-slate-900 p-2 border border-slate-200/60 dark:border-slate-800">
                  <div class="text-[10px] text-slate-400">鎖板→T+3收盤</div>
                  <div class="font-bold ${twCls(c.t3_vs_c0_pct)}">${fmtPct(c.t3_vs_c0_pct)}</div>
                </div>
              </div>
            </div>
          `;
        }).join("")}
      </div>
    `;
  }

  function renderBrokerRolePills() {
    const b = state.trackB;
    const wrap = document.getElementById("brokerRolePills");
    if (!wrap || !b) return;
    const rawList = (state.excludeEtf && b.brokers_no_etf) ? b.brokers_no_etf : (b.brokers || []);
    const roleCounts = {};
    rawList.forEach((x) => {
      const r = x.role || "VIP";
      roleCounts[r] = (roleCounts[r] || 0) + 1;
    });
    const roles = ["全部", ...(b.roles && b.roles.length ? b.roles : Object.keys(roleCounts))];
    wrap.innerHTML = roles.map((r) => {
      const cnt = r === "全部" ? rawList.length : (roleCounts[r] || 0);
      const active = state.brokerRoleFilter === r;
      const cls = active
        ? "px-3 py-1 rounded-full text-xs font-semibold bg-rose-600 text-white shadow-sm"
        : "px-3 py-1 rounded-full text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
      return `<button type="button" data-brole="${esc(r)}" class="${cls} transition">${esc(r)} <span class="opacity-75 font-mono">(${cnt})</span></button>`;
    }).join("");

    wrap.querySelectorAll("button[data-brole]").forEach((btn) => btn.addEventListener("click", () => {
      state.brokerRoleFilter = btn.getAttribute("data-brole");
      renderBrokerRolePills();
      renderBrokerTable();
    }));
  }

  function gradeBadgeHtml(code, label) {
    const map = {
      daytrade_warn: "bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30",
      swing_star: "bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30",
      neutral: "bg-sky-500/15 text-sky-700 dark:text-sky-300",
      accumulating: "bg-slate-200/80 dark:bg-slate-800 text-slate-500 dark:text-slate-400",
    };
    return `<span class="px-2 py-0.5 rounded-full text-[11px] font-semibold ${map[code] || map.accumulating}">${esc(label || "觀察中")}</span>`;
  }

  function renderBrokerTable() {
    const b = state.trackB;
    const rawList = (state.excludeEtf && b.brokers_no_etf) ? b.brokers_no_etf : (b.brokers || []);
    const q = state.brokerQuery.trim().toLowerCase();
    const roleF = state.brokerRoleFilter;
    const list = rawList.filter((x) => {
      if (roleF !== "全部" && x.role !== roleF) return false;
      if (q && !`${x.name} ${x.role} ${x.grade_label || ""} ${x.hq || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const tbody = document.getElementById("brokerTableBody");
    if (!list.length) { tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-slate-400">尚無符合條件之 VIP 分點統計</td></tr>`; return; }

    tbody.innerHTML = list.map((br) => {
      const codeStr = (br.hq || br.b) ? `<span class="text-[11px] font-mono text-slate-400 ml-1">${esc(br.hq)}-${esc(br.b)}</span>` : "";
      const dumpCls = br.reverse_dump_pct !== null && br.reverse_dump_pct >= 55 ? "text-amber-600 dark:text-amber-400 font-bold" : "";
      const isExp = state.expandedBroker === br.name;
      const buys = br.latest_buys || [];
      const detailRow = isExp ? `
        <tr class="bg-slate-50/90 dark:bg-slate-950/60">
          <td colspan="9" class="px-4 py-3 text-xs">
            <div class="font-semibold text-slate-600 dark:text-slate-300 mb-2">最新一日焦點買超（${state.excludeEtf ? "已排除 ETF" : "含 ETF"}）：</div>
            <div class="flex flex-wrap gap-2">
              ${buys.length ? buys.map((x) => `<span class="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 font-mono">${esc(x.code)} ${esc(x.name)} <strong class="tw-up">+${Number(x.net).toLocaleString()}張</strong></span>`).join("") : "<span class='text-slate-400'>無買超紀錄</span>"}
            </div>
          </td>
        </tr>` : "";

      return `
        <tr data-bname="${esc(br.name)}" class="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
          <td class="py-2.5 px-2 font-semibold whitespace-nowrap">${isExp ? "▾" : "▸"} ${esc(br.name)}${codeStr}</td>
          <td class="py-2.5 px-2"><span class="px-2 py-0.5 rounded-md text-xs bg-slate-100 dark:bg-slate-800">${esc(br.role)}</span></td>
          <td class="py-2.5 px-2 text-center">${gradeBadgeHtml(br.grade_code, br.grade_label)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${br.buy_events} 筆 <span class="text-slate-400 text-[11px]">/ ${br.active_days ?? "—"}天</span></td>
          <td class="py-2.5 px-2 font-mono text-right ${dumpCls}">${fmtRate(br.reverse_dump_pct)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${fmtRate(br.open_high_close_low_pct)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t1_avg_ret)}">${fmtPct(br.t1_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t3_avg_ret)}">${fmtPct(br.t3_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t5_avg_ret)}">${fmtPct(br.t5_avg_ret)}</td>
        </tr>
        ${detailRow}
      `;
    }).join("");

    tbody.querySelectorAll("tr[data-bname]").forEach((tr) => tr.addEventListener("click", () => {
      const name = tr.getAttribute("data-bname");
      state.expandedBroker = state.expandedBroker === name ? null : name;
      renderBrokerTable();
    }));
  }

  function renderTdcc() {
    const td = state.trackB?.tdcc;
    const box = document.getElementById("tdccBox");
    if (!td || !td.ready) {
      box.innerHTML = `<div class="rounded-xl bg-slate-50 dark:bg-slate-950/50 border border-slate-200/70 dark:border-slate-800 px-4 py-3 text-xs text-slate-500">目前已同步 <strong>${td?.weeks_count || 0}</strong> 週集保快照；待主站累積滿 2 週週五集保資料（<code>tdcc/YYYYMMDD.json.gz</code>）後，將自動算出千張大戶籌碼集中與發散排行。</div>`;
      return;
    }
    const renderList = (arr, isAcc) => arr.length ? arr.map((x) => `
      <div class="flex items-center justify-between text-xs py-1.5 border-b border-slate-100 dark:border-slate-800/60 font-mono">
        <span class="font-bold">${esc(x.code)} <span class="text-slate-400 font-normal">千張比 ${x.big1000_pct}%</span></span>
        <span>大戶 <strong class="${isAcc ? "tw-up" : "tw-down"}">${x.big1000_chg > 0 ? "+" : ""}${x.big1000_chg}%</strong> · 人數 ${x.holders_chg > 0 ? "+" : ""}${x.holders_chg}</span>
      </div>
    `).join("") : `<div class="text-xs text-slate-400 py-2">本週無符合標的</div>`;

    box.innerHTML = `
      <div class="text-xs text-slate-500 mb-2">比較區間：${esc(td.prev_week)} → ${esc(td.latest_week)}（累計 ${td.weeks_count} 週）</div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 p-3"><div class="text-xs font-bold tw-up mb-1.5">大戶吃貨集中（千張↑ 股東人數↓）</div>${renderList(td.top_accumulating, true)}</div>
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 p-3"><div class="text-xs font-bold tw-down mb-1.5">大戶倒貨發散（千張↓ 股東人數↑）</div>${renderList(td.top_distributing, false)}</div>
      </div>
    `;
  }

  function renderCobuyAndEvents() {
    const b = state.trackB;
    const cobuy = (state.excludeEtf && b.cobuy_no_etf) ? b.cobuy_no_etf : (b.cobuy_top || []);
    document.getElementById("cobuyList").innerHTML = cobuy.length ? cobuy.map((c) => `
      <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div><div class="font-semibold">${esc(c.pair)}</div><div class="text-[11px] text-slate-400">聯手 ${c.count} 次 ${c.low_sample ? "· 樣本 < 30 僅供參考" : ""}</div></div>
        <div class="flex items-center gap-3 font-mono"><span>T+1 <strong class="${twCls(c.t1_avg_ret)}">${fmtPct(c.t1_avg_ret)}</strong></span><span>T+3 <strong class="${twCls(c.t3_avg_ret)}">${fmtPct(c.t3_avg_ret)}</strong></span></div>
      </div>
    `).join("") : `<div class="text-xs text-slate-400 py-4 text-center">累積中，待 2 家以上 VIP 分點同日聯手買超後自動呈現</div>`;

    const evList = Object.values(b.events || {});
    document.getElementById("eventStudyCards").innerHTML = evList.map((d) => `
      <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3.5 space-y-2">
        <div class="flex items-center justify-between"><span class="font-bold text-sm">${esc(d.label || "事件")}</span><span class="text-xs font-mono text-slate-400">${d.count} 筆</span></div>
        <div class="grid grid-cols-3 gap-2 text-center font-mono">
          <div class="rounded-lg bg-white dark:bg-slate-900 py-1.5 border border-slate-200/60 dark:border-slate-800"><div class="text-[10px] text-slate-400">T+1</div><div class="text-xs font-bold ${twCls(d.t1_avg_ret)}">${fmtPct(d.t1_avg_ret)}</div></div>
          <div class="rounded-lg bg-white dark:bg-slate-900 py-1.5 border border-slate-200/60 dark:border-slate-800"><div class="text-[10px] text-slate-400">T+3</div><div class="text-xs font-bold ${twCls(d.t3_avg_ret)}">${fmtPct(d.t3_avg_ret)}</div></div>
          <div class="rounded-lg bg-white dark:bg-slate-900 py-1.5 border border-slate-200/60 dark:border-slate-800"><div class="text-[10px] text-slate-400">T+5</div><div class="text-xs font-bold ${twCls(d.t5_avg_ret)}">${fmtPct(d.t5_avg_ret)}</div></div>
        </div>
        ${d.low_sample ? `<div class="text-[11px] text-amber-600 dark:text-amber-400">※ 樣本 < 30 筆，僅供觀察</div>` : ""}
      </div>
    `).join("");

    const etfs = b.etf_anomalies || [];
    document.getElementById("etfAnomalyList").innerHTML = etfs.length ? etfs.map((e) => `
      <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 px-3 py-2 flex items-center justify-between text-xs">
        <div><span class="font-mono font-bold">${esc(e.code)}</span> <span class="text-slate-500">${esc(e.name)}</span><div class="text-[10px] text-slate-400 font-mono">淨值 ${e.nav}</div></div>
        <div class="font-mono font-bold text-sm ${twCls(e.premium_pct)}">${fmtPct(e.premium_pct)}</div>
      </div>
    `).join("") : `<div class="text-xs text-slate-400 py-4 text-center col-span-2">暫無 ETF 折溢價資料</div>`;
  }

  /* ---------------- 事件綁定 ---------------- */
  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    document.getElementById("tabBtnRank").addEventListener("click", () => setTab("rank"));
    document.getElementById("tabBtnDeep").addEventListener("click", () => setTab("deep"));
    document.getElementById("tabBtnPort").addEventListener("click", () => setTab("port"));
    document.getElementById("tabBtnSandbox").addEventListener("click", () => setTab("sandbox"));
    document.getElementById("tabBtnTrackB").addEventListener("click", () => setTab("trackB"));

    const syncRegimeToggle = (val) => {
      state.useRegimeFilter = val;
      const g = document.getElementById("globalRegimeFilter");
      const d = document.getElementById("deepRegimeFilter");
      if (g) g.checked = val;
      if (d) d.checked = val;
      renderRank();
      renderDeep();
    };
    document.getElementById("globalRegimeFilter")?.addEventListener("change", (e) => syncRegimeToggle(e.target.checked));
    document.getElementById("deepRegimeFilter")?.addEventListener("change", (e) => syncRegimeToggle(e.target.checked));

    const feeSlider = document.getElementById("feeDiscSlider");
    const slipSlider = document.getElementById("slipSlider");
    const updateCost = () => {
      state.feeDiscount = Number(feeSlider.value);
      state.slippagePct = Number(slipSlider.value);
      document.getElementById("feeDiscVal").textContent = `${state.feeDiscount.toFixed(1)} 折`;
      document.getElementById("slipVal").textContent = `${state.slippagePct.toFixed(2)}%`;
      renderDeepCostAndTrades();
      runSandbox();
    };
    feeSlider?.addEventListener("input", updateCost);
    slipSlider?.addEventListener("input", updateCost);
    const lockSlider = document.getElementById("lockRateSlider");
    lockSlider?.addEventListener("input", () => {
      state.lockSuccessRate = Number(lockSlider.value);
      const lv = document.getElementById("lockRateVal");
      if (lv) lv.textContent = `${state.lockSuccessRate}%`;
      renderDeepCostAndTrades();
    });
    document.getElementById("resetCostBtn")?.addEventListener("click", () => {
      feeSlider.value = "2.8"; slipSlider.value = "0.2";
      if (lockSlider) { lockSlider.value = "65"; state.lockSuccessRate = 65; const lv = document.getElementById("lockRateVal"); if (lv) lv.textContent = "65%"; }
      updateCost();
    });

    document.getElementById("tradeSearch")?.addEventListener("input", (e) => {
      state.tradeQuery = e.target.value || "";
      const s = getCurrentStrategy();
      if (s) renderTradesTable(getStratHorizonRes(s, state.selectedHorizon)?.recent_trades || []);
    });
    document.getElementById("exportCsvBtn")?.addEventListener("click", exportCurrentTradesCsv);
    document.getElementById("runSandboxBtn")?.addEventListener("click", runSandbox);

    document.getElementById("brokerSearch")?.addEventListener("input", (e) => {
      state.brokerQuery = e.target.value || "";
      renderBrokerTable();
    });
    document.getElementById("brokerExcludeEtf")?.addEventListener("change", (e) => {
      state.excludeEtf = e.target.checked;
      renderBrokerRolePills();
      renderBrokerTable();
      renderCobuyAndEvents();
    });

    setTab("rank");
    initData();
  });

  globalThis.__TW_LAB_TEST_API__ = {
    calcAdjustedTradeRet,
    calcLockStressMetrics,
    getStratHorizonRes,
    getFixedBaselineHorizonRes,
    formatPositionQty,
    parseOptionalNum,
    isLimitUpHindsightStrat,
    loadTrackAData,
    ensureStrategyDetail,
    ensurePortfolioData,
    formatTradeReasonHtml,
    decodeSandboxRows,
    normalizeYearlyRow,
    _getState: () => state,
  };
})();
