/* 台股籌碼與分點回測實驗室 — 前端主程式 (v5.8 量化研究備忘錄 Prompt＋Quiet Luxury 靜奢深淺雙主題) */
(function () {
  "use strict";

  const HORIZON_LIST = ["T+1", "T+3", "T+5", "T+10", "T+20", "T+40", "T+60", "T+90"];
  const MACRO_PULSE_SITE_URL = "https://traderdreamk.github.io/tw-macro-pulse/";
  const MACRO_PULSE_API_URL = "https://raw.githubusercontent.com/traderdreamk/tw-macro-pulse/main/data/api/market_pulse_api.json";
  const FUNDAMENTAL_SITE_URL = "https://traderdreamk.github.io/tw-fundamental-lab/";
  const FUNDAMENTAL_API_URL = "https://raw.githubusercontent.com/traderdreamk/tw-fundamental-lab/main/data/api/fundamental_api.json";
  const MACRO_PULSE_TIMEOUT_MS = 5000;
  const PULSE_STAGE_LABELS = {
    ice: "🧊 冰點",
    startup: "🌱 啟動",
    main_rally: "🔥 主升",
    climax: "⚡ 高潮分歧",
    ebb: "🌊 退潮",
  };
  const PULSE_MAINLINE_LABELS = {
    mainline: "🔥 主線明確",
    dual: "⚖️ 雙軌輪動",
    fan: "🌀 電風扇亂轉",
  };

  const state = {
    activeTab: "rank", // rank | deep | port | sandbox | trackB
    trackA: null,
    trackASource: "demo", // index | legacy | demo
    trackB: null,
    marketPulse: null,
    fundamental: null,
    sandbox: null,
    sandboxLoaded: false,
    sandboxPending: null,
    sandboxLoading: false,
    sandboxSelectedStrategies: new Set(),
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
    rankStatFilter: "全部",
    rankSortBy: "total_ret", // total_ret | sharpe | calmar | oos_cagr
    useRegimeFilter: false,
    sizingMode: "whole_lot", // whole_lot | whole_lot_10m | research_equal
    exitMode: "fixed",       // fixed | trailing | catastrophe_sl20 | r7105
    feeDiscount: 2.8,
    slippagePct: 0.2,
    lockSuccessRate: 65,
    tradeQuery: "",
    brokerQuery: "",
    brokerTierFilter: "all", // all | pure_daytrade | hq_hedging | swing_inst
    brokerRoleFilter: "全部",
    brokerSortBy: "t5_alpha", // t5_alpha | t5_ret | buy_events
    excludeEtf: true,
    expandedBroker: null,
    portAllocMode: "equal", // equal | risk_parity | rp_rolling60 | low_corr
    portSelected: new Set(["inst_sync_breakout", "foreign_pullback_buy", "quiet_new_high"]),
    equityChart: null,
    scatterChart: null,
    portChart: null,
  };

  const POST_CLOSE_STRAT_IDS = new Set([
    "road_healthy_turnover",
    "inst_sync_breakout",
    "trust_streak_start",
    "volume_surge_momentum",
    "foreign_pullback_buy",
    "chip_squeeze_turn",
    "triple_inst_resonance",
    "quiet_new_high",
    "margin_drop_inst_buy",
    "rs_leader_breakout",
    "rs_pullback_inst",
    "rs_trust_combo",
    "rs_chip_clean",
    "chip_squeeze_clean",
  ]);

  /* ---------------- 安全工具函式 ---------------- */
  function safeGet(k, fb) { try { const v = localStorage.getItem(k); return v !== null ? v : fb; } catch (_e) { return fb; } }
  function safeSet(k, v) { try { localStorage.setItem(k, v); } catch (_e) {} }
  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
  const esc = escHtml;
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
  function usesPostCloseDataStrat(strat) {
    if (!strat) return false;
    if (typeof strat.uses_post_close_data === "boolean") return strat.uses_post_close_data;
    return POST_CLOSE_STRAT_IDS.has(strat.id);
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

  function getQlChartColors() {
    const isDark = document.documentElement.classList.contains("dark");
    return isDark
      ? {
        bg: "#111318",
        grid: "rgba(148, 153, 166, 0.14)",
        text: "#9499A6",
        up: "#F87171",
        down: "#4ADE80",
        downFill: "rgba(74, 222, 128, 0.12)",
        bench: "#C8C3B8",
      }
      : {
        bg: "#FFFFFF",
        grid: "rgba(111, 109, 102, 0.14)",
        text: "#6F6D66",
        up: "#B91C1C",
        down: "#15803D",
        downFill: "rgba(21, 128, 61, 0.10)",
        bench: "#6F6D66",
      };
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
      if (state.activeTab === "sandbox" || state.sandboxLoaded) {
        renderSandboxStrategyPills();
        runSandbox();
      }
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

    renderDynamicSpanLabels(loadedA.data);
    renderStatusBanner(loadedA.rawUnready || (loadedA.source === "demo" ? null : loadedA.data));
    renderSizingPills();
    renderRank();
    renderSandboxStrategyPills();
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

  function computeHistorySpanMeta(dateRange, daysCount = 0, spanYearsHint = null) {
    let startYear = null;
    let endYear = null;
    let spanYears = null;
    if (Array.isArray(dateRange) && dateRange.length >= 2 && dateRange[0] && dateRange[1]) {
      const m0 = String(dateRange[0]).trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
      const m1 = String(dateRange[1]).trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
      if (m0 && m1) {
        startYear = Number(m0[1]);
        endYear = Number(m1[1]);
        const t0 = Date.UTC(Number(m0[1]), Number(m0[2]) - 1, Number(m0[3]));
        const t1 = Date.UTC(Number(m1[1]), Number(m1[2]) - 1, Number(m1[3]));
        if (t1 >= t0) {
          spanYears = +(((t1 - t0) / 86400000 + 1) / 365.25).toFixed(1);
        }
      }
    }
    if (spanYears === null && typeof spanYearsHint === "number" && Number.isFinite(spanYearsHint) && spanYearsHint > 0) {
      spanYears = +spanYearsHint.toFixed(1);
    }
    if (spanYears === null && Number(daysCount) > 0) {
      spanYears = +(Number(daysCount) / 243).toFixed(1);
    }
    if (spanYears === null || spanYears <= 0) {
      return {
        spanYears: null,
        displayYears: null,
        shortLabel: "歷史多年度",
        rangeYearsLabel: "",
        fullLabel: "歷史多年度",
        startYear: null,
        endYear: null,
      };
    }
    const rounded = Math.round(spanYears);
    const displayYears = Math.abs(spanYears - rounded) < 0.15 ? String(rounded) : spanYears.toFixed(1);
    const shortLabel = `${displayYears} 年`;
    const rangeYearsLabel = (startYear && endYear)
      ? (startYear === endYear ? String(startYear) : `${startYear}–${endYear}`)
      : "";
    const fullLabel = rangeYearsLabel ? `${shortLabel}（${rangeYearsLabel}）` : shortLabel;
    return { spanYears, displayYears, shortLabel, rangeYearsLabel, fullLabel, startYear, endYear };
  }

  function renderDynamicSpanLabels(trackA) {
    const a = trackA || state.trackA;
    if (!a) return;
    const span = computeHistorySpanMeta(a.date_range, a.data_health?.days_count || a.days_count || 0, a.span_years);
    const setTxt = (id, txt) => {
      const el = document.getElementById(id);
      if (el) el.textContent = txt;
    };
    setTxt("headerSpanBadge", span.fullLabel);
    setTxt("equityChartTitle", `總帳戶淨值報酬（MTM）vs ${span.shortLabel}全市場等權重基準＆回撤曲線`);
    setTxt("equityBenchLegendLabel", `${span.fullLabel} 全市場等權重基準 (%)`);
    setTxt("yearlyStatsTitle", `逐年多空成績單（${span.fullLabel} 策略 vs 全市場基準）`);
    setTxt("monthlyHeatmapTitle", `基金級月度損益日曆熱力圖（${span.fullLabel} × 1～12 月＋全年）`);
    setTxt("monthlyHeatmapDesc", `標準自營基金 ${span.shortLabel}月報酬矩陣（台灣紅漲綠跌；手機版可橫向捲動且首欄年份固定），空月顯示「—」，全年採月報酬幾何連乘`);
    setTxt("portChartTitle", `混搭投資組合 vs ${span.shortLabel}全市場等權重基準累計報酬曲線`);
    setTxt("portBenchLegendLabel", `${span.fullLabel} 全市場等權重基準 (%)`);
    setTxt("footerSpanLabel", `${span.shortLabel} `);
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
      const targetDays = a.data_health?.target_days || 1940;
      const daysCount = a.data_health?.days_count || a.days_count || 0;
      const pct = Math.min(100, +(daysCount / targetDays * 100).toFixed(1));
      const span = computeHistorySpanMeta(a.date_range, daysCount, a.span_years);
      const targetLabel = targetDays >= 1900 ? "8 年長週期（2019–2026）" : (targetDays >= 1200 ? "5 年跨多空" : "歷史多年度");
      const progressNote = targetDays >= 1900
        ? (daysCount >= 1900
          ? "（已達 8 年無倖存偏差 2019–2026 基準，每日盤後持續更新）"
          : (daysCount >= 1200
            ? "（已達 5 年跨多空基準，持續往 2019–2026 共 8 年長週期回補）"
            : (daysCount >= 490 ? "（已突破 2 年，持續往 2019–2026 回補）" : "（自動分批回補中）")))
        : (daysCount >= 1200
          ? `（已達 ${span.fullLabel} 基準，每日盤後持續更新）`
          : (daysCount >= 490
            ? "（已突破 2 年，持續往歷史多年度目標回補）"
            : (daysCount >= 245 ? "（已突破 1 年門檻，持續自動回補）" : "（自動分批回補中）")));
      const extraCnt = a.data_health?.extra_days_count || 0;
      const rng = a.date_range?.length === 2 ? `${a.date_range[0]} ～ ${a.date_range[1]}` : "—";
      const bench = typeof a.benchmark_total_ret === "number" ? ` · 全市場等權重基準 ${fmtPct(a.benchmark_total_ret)}` : "";
      const caMeta = a.corp_actions_meta;
      const caBadge = caMeta?.loaded
        ? ` · 官方除權息／減資 <strong>${Number(caMeta.events_count || 0).toLocaleString()}</strong> 筆`
        : " · 除權息：±10.5% 安全網模式";
      const srcBadge = state.trackASource === "index" ? " · 輕量按需載入" : "";
      const milestoneLeft = targetDays >= 1900 ? Math.round((1220 / targetDays) * 100) : 50;
      const milestoneTitle = targetDays >= 1900 ? "5年里程碑 (1,220交易日)" : "2.5年里程碑 (610交易日)";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-emerald-500"></span><span><strong>真實歷史回測（${esc(span.fullLabel)}）</strong>：已累積 ${daysCount} / ${targetDays} 交易日（${esc(rng)}${bench}）</span>`;
      metaEl.textContent = `更新時間：${a.generated_at}${srcBadge}`;
      healthEl.innerHTML = `
        <div class="flex flex-wrap items-center justify-between text-[11px] opacity-85">
          <span>${targetLabel}自動回補進度：<strong>${pct}%</strong> ${progressNote}</span>
          <span>含融資/當沖進階欄位：<strong>${extraCnt}</strong> 天${caBadge}</span>
        </div>
        <div class="relative w-full h-1.5 rounded-full bg-emerald-900/15 dark:bg-emerald-950 overflow-hidden">
          <div class="h-full rounded-full bg-emerald-500 transition-all" style="width:${pct}%"></div>
          <div class="absolute top-0 bottom-0 w-0.5 bg-white/80 dark:bg-slate-300/70" style="left:${milestoneLeft}%" title="${milestoneTitle}"></div>
        </div>
      `;
    }
  }

  /* ---------------- v5.5 站 #3 短線動能水溫膠囊 v2.0（非同步唯讀、5000ms 逾時、嚴格正規化與靜默降級） ---------------- */
  function _toFinitePulseNum(v) {
    if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  function normalizeMarketPulseApi(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    const temperature = _toFinitePulseNum(raw.temperature);
    if (temperature === null || temperature < 0 || temperature > 100) return null;

    const stage = typeof raw.stage === "string" ? raw.stage.trim().slice(0, 32) : "";
    const rawStageLabel = typeof raw.stage_label === "string" ? raw.stage_label.trim().slice(0, 40) : "";
    const stageLabel = rawStageLabel || PULSE_STAGE_LABELS[stage] || stage || "觀察中";
    const bearOverride = raw.bear_override === true;
    const tradeDate = typeof raw.trade_date === "string" ? raw.trade_date.trim().slice(0, 16) : "";
    const tempEma3 = _toFinitePulseNum(raw.temp_ema3);

    const sent = raw.sentiment && typeof raw.sentiment === "object" && !Array.isArray(raw.sentiment)
      ? raw.sentiment
      : {};
    const lockRaw = _toFinitePulseNum(sent.lock_rate);
    const prevRetRaw = _toFinitePulseNum(sent.prev_lu_close_ret);
    const prevWinRaw = _toFinitePulseNum(sent.prev_lu_win_rate);
    const luRaw = _toFinitePulseNum(sent.lu);
    const brokenRaw = _toFinitePulseNum(sent.broken);

    const ml = raw.mainline && typeof raw.mainline === "object" && !Array.isArray(raw.mainline)
      ? raw.mainline
      : {};
    const mainlineMode = typeof ml.mode === "string" ? ml.mode.trim().slice(0, 24) : "";
    const rawMlLabel = typeof ml.label === "string" ? ml.label.trim().slice(0, 40) : "";
    const mainlineLabel = rawMlLabel || PULSE_MAINLINE_LABELS[mainlineMode] || "";
    const top3Sectors = Array.isArray(ml.top3_sectors)
      ? ml.top3_sectors
        .slice(0, 3)
        .map((s) => {
          if (!s || typeof s !== "object" || Array.isArray(s)) return null;
          const name = typeof s.name === "string" ? s.name.trim().slice(0, 32) : "";
          if (!name) return null;
          const sharePct = _toFinitePulseNum(s.share_pct);
          return { name, sharePct: sharePct !== null ? +sharePct.toFixed(1) : null };
        })
        .filter(Boolean)
      : [];

    const labRegime = typeof raw.lab_regime === "string" ? raw.lab_regime.trim().slice(0, 24) : "";
    const labRegimeZh = typeof raw.lab_regime_zh === "string" ? raw.lab_regime_zh.trim().slice(0, 24) : "";
    const actionAdvice = typeof raw.action_advice === "string" ? raw.action_advice.trim().slice(0, 200) : "";

    // v2.0: 維持率 (margin_maint_ratio)
    let marginMaintRatio = null;
    if (raw.margin_maint_ratio && typeof raw.margin_maint_ratio === "object" && !Array.isArray(raw.margin_maint_ratio)) {
      const mm = raw.margin_maint_ratio;
      const allVal = _toFinitePulseNum(mm.all);
      const twseVal = _toFinitePulseNum(mm.twse);
      const otcVal = _toFinitePulseNum(mm.otc);
      const validDaysVal = _toFinitePulseNum(mm.valid_days);
      const pctileVal = _toFinitePulseNum(mm.pctile);
      if (allVal !== null || pctileVal !== null) {
        marginMaintRatio = {
          twse: twseVal !== null ? +twseVal.toFixed(1) : null,
          otc: otcVal !== null ? +otcVal.toFixed(1) : null,
          all: allVal !== null ? +allVal.toFixed(1) : null,
          validDays: validDaysVal !== null ? Math.round(validDaysVal) : null,
          pctile: pctileVal !== null ? Math.round(pctileVal) : null,
        };
      }
    }

    // v2.0: 高標核按鈕 (high_board_nuke)
    let highBoardNuke = null;
    if (raw.high_board_nuke && typeof raw.high_board_nuke === "object" && !Array.isArray(raw.high_board_nuke)) {
      const hn = raw.high_board_nuke;
      const baseVal = _toFinitePulseNum(hn.today_base);
      const cntVal = _toFinitePulseNum(hn.today_nuke_cnt);
      const avg20Val = _toFinitePulseNum(hn.avg20_nuke_rate);
      const alertVal = hn.alert === true;
      if (baseVal !== null || cntVal !== null || avg20Val !== null || alertVal) {
        highBoardNuke = {
          todayBase: baseVal !== null ? Math.round(baseVal) : null,
          todayNukeCnt: cntVal !== null ? Math.round(cntVal) : 0,
          alert: alertVal,
          avg20NukeRate: avg20Val !== null ? +avg20Val.toFixed(1) : null,
        };
      }
    }

    // v2.0: 純 14 家隔日沖留倉金額 (vip.dt_pure_overnight_yi)
    const vipObj = raw.vip && typeof raw.vip === "object" && !Array.isArray(raw.vip) ? raw.vip : {};
    const dtPureRaw = _toFinitePulseNum(vipObj.dt_pure_overnight_yi);
    const dtPureOvernightYi = dtPureRaw !== null ? +dtPureRaw.toFixed(2) : null;

    return {
      tradeDate,
      temperature: +temperature.toFixed(1),
      tempEma3: tempEma3 !== null ? +tempEma3.toFixed(1) : null,
      stage,
      stageLabel,
      bearOverride,
      lockRate: lockRaw !== null ? +lockRaw.toFixed(1) : null,
      prevLuCloseRet: prevRetRaw !== null ? +prevRetRaw.toFixed(2) : null,
      prevLuWinRate: prevWinRaw !== null ? +prevWinRaw.toFixed(1) : null,
      lu: luRaw !== null ? Math.round(luRaw) : null,
      broken: brokenRaw !== null ? Math.round(brokenRaw) : null,
      mainlineMode,
      mainlineLabel,
      top3Sectors,
      labRegime,
      labRegimeZh,
      actionAdvice,
      marginMaintRatio,
      highBoardNuke,
      dtPureOvernightYi,
    };
  }

  function renderMarketPulsePillHtml(pulse) {
    if (!pulse) return "";
    let pillCls = "bg-sky-500/15 border-sky-500/35 text-sky-700 dark:text-sky-200 hover:bg-sky-500/25";
    if (pulse.bearOverride) {
      pillCls = "bg-amber-500/15 border-amber-500/40 text-amber-800 dark:text-amber-200 hover:bg-amber-500/25";
    } else if (pulse.stage === "main_rally" || pulse.stage === "climax" || pulse.temperature >= 60) {
      pillCls = "bg-rose-500/15 border-rose-500/35 text-rose-700 dark:text-rose-200 hover:bg-rose-500/25";
    } else if (pulse.stage === "startup" || pulse.temperature >= 40) {
      pillCls = "bg-amber-500/15 border-amber-500/35 text-amber-700 dark:text-amber-200 hover:bg-amber-500/25";
    }

    const tempStr = Number(pulse.temperature).toFixed(1);
    const lockStr = pulse.lockRate !== null ? `${pulse.lockRate.toFixed(1)}%` : "—";
    const prevRetStr = pulse.prevLuCloseRet !== null ? fmtPct(pulse.prevLuCloseRet) : "—";
    const prevRetCls = twCls(pulse.prevLuCloseRet);
    const mainlineTxt = pulse.mainlineLabel || "—";
    const bearBadge = pulse.bearOverride === true
      ? ` <span class="px-1.5 py-0.5 rounded-full text-[10px] font-bold bg-amber-500/25 text-amber-900 dark:text-amber-100">空頭反彈</span>`
      : "";

    const titleParts = [
      `鎖板率 ${lockStr}`,
      `昨漲停均報 ${prevRetStr}`,
      `主線模式 ${mainlineTxt}`,
    ];
    if (pulse.tradeDate) titleParts.push(`資料日 ${pulse.tradeDate}`);
    if (pulse.bearOverride) titleParts.push("空頭結構下之短線反彈警戒");

    // v2.0 micro-badges
    let maintBadgeHtml = "";
    const mm = pulse.marginMaintRatio;
    if (mm && mm.all !== null) {
      const pctSuffix = mm.pctile !== null ? ` (P${mm.pctile})` : "";
      const isAlert = mm.all < 140;
      const maintCls = isAlert
        ? "bg-rose-500/20 border-rose-500/50 text-rose-700 dark:text-rose-200 font-bold"
        : "bg-slate-200/70 dark:bg-slate-800 border-slate-300/70 dark:border-slate-700 text-slate-700 dark:text-slate-200 font-medium";
      const maintText = `維持率 ${mm.all}%${pctSuffix}`;
      maintBadgeHtml = `<span data-pulse-maint class="inline-flex items-center px-2 py-0.5 rounded-full border text-[11px] font-mono tabular-nums ${maintCls}" title="${escHtml(`全市場融資維持率 ${mm.all}%${mm.twse !== null ? `｜上市 ${mm.twse}%` : ""}${mm.otc !== null ? `｜上櫃 ${mm.otc}%` : ""}${isAlert ? "｜低於 140% 斷頭警戒" : ""}`)}">${escHtml(maintText)}</span>`;
      titleParts.push(maintText);
    }

    let nukeBadgeHtml = "";
    const hn = pulse.highBoardNuke;
    if (hn && (hn.alert === true || (hn.todayNukeCnt !== null && hn.todayNukeCnt > 0))) {
      const nukeCnt = hn.todayNukeCnt !== null ? hn.todayNukeCnt : 0;
      const nukeText = `💣 高標核按鈕 ${nukeCnt}檔`;
      const nukeTip = `高標核按鈕 ${nukeCnt}檔${hn.todayBase !== null ? ` / 基準 ${hn.todayBase}檔` : ""}${hn.avg20NukeRate !== null ? `｜20日均核率 ${hn.avg20NukeRate}%` : ""}`;
      nukeBadgeHtml = `<span data-pulse-nuke class="inline-flex items-center px-2 py-0.5 rounded-full border text-[11px] font-bold bg-rose-500/20 border-rose-500/50 text-rose-700 dark:text-rose-200" title="${escHtml(nukeTip)}">${escHtml(nukeText)}</span>`;
      titleParts.push(nukeText);
    }

    const dtPureHtml = pulse.dtPureOvernightYi !== null
      ? `<div class="text-[11px] text-slate-600 dark:text-slate-300 font-mono">純 14 家隔日沖留倉：<strong class="${twCls(pulse.dtPureOvernightYi)}">${escHtml(String(pulse.dtPureOvernightYi))} 億</strong> <span class="font-sans text-slate-400">（與總公司區隔）</span></div>`
      : "";
    if (pulse.dtPureOvernightYi !== null) {
      titleParts.push(`純14家隔日沖留倉 ${pulse.dtPureOvernightYi}億`);
    }

    titleParts.push("點擊另開動能水溫與輪動戰情室");
    const titleAttr = escHtml(titleParts.join("｜"));

    const sectorHtml = pulse.top3Sectors && pulse.top3Sectors.length
      ? `<div class="text-[11px] text-slate-500 dark:text-slate-400">強勢前 3：${pulse.top3Sectors.map((s) => `${escHtml(s.name)}${s.sharePct !== null ? ` (${escHtml(s.sharePct.toFixed(1))}%)` : ""}`).join(" · ")}</div>`
      : "";
    const adviceHtml = pulse.actionAdvice
      ? `<div class="text-[11px] text-slate-600 dark:text-slate-300 leading-snug">${escHtml(pulse.actionAdvice)}</div>`
      : "";

    return `
      <div class="relative inline-flex flex-wrap items-center gap-2 group max-w-full">
        <a href="${MACRO_PULSE_SITE_URL}"
           target="_blank" rel="noopener noreferrer"
           title="${titleAttr}"
           class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-semibold transition ${pillCls}">
          <span>🌡️ 動能水溫 <span class="font-mono tabular-nums">${escHtml(tempStr)}</span> · ${escHtml(pulse.stageLabel)}</span>${bearBadge}<span class="opacity-70 text-[10px]" aria-hidden="true">↗</span>
        </a>
        ${maintBadgeHtml}
        ${nukeBadgeHtml}
        <button type="button" data-pulse-toggle aria-expanded="false"
                class="text-[11px] font-medium px-2 py-0.5 rounded-full border border-slate-300/70 dark:border-slate-700/80 bg-white/75 dark:bg-slate-900/75 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition">
          明細 ▾
        </button>
        <span class="hidden lg:inline text-[11px] opacity-80 font-mono">
          鎖板率 ${escHtml(lockStr)} · 昨漲停均報 <span class="${prevRetCls} font-semibold">${escHtml(prevRetStr)}</span> · 主線 ${escHtml(mainlineTxt)}
        </span>
        <div data-pulse-panel
             class="hidden group-hover:block group-focus-within:block w-full sm:w-auto sm:min-w-[340px] sm:max-w-md sm:absolute sm:left-0 sm:top-full sm:mt-1.5 sm:z-20 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 shadow-lg p-3 text-xs space-y-1.5">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 pb-1.5">
            <span class="font-bold">站 #3 短線鎖漲情緒週期對照</span>
            <span class="font-mono text-[11px] text-slate-500 dark:text-slate-400">${escHtml(pulse.tradeDate || "最新")}</span>
          </div>
          <div class="grid grid-cols-3 gap-2 text-center font-mono">
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/70 px-2 py-1.5">
              <div class="text-[10px] text-slate-500 dark:text-slate-400 font-sans">鎖板率</div>
              <div class="font-bold">${escHtml(lockStr)}</div>
            </div>
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/70 px-2 py-1.5">
              <div class="text-[10px] text-slate-500 dark:text-slate-400 font-sans">昨漲停均報</div>
              <div class="font-bold ${prevRetCls}">${escHtml(prevRetStr)}</div>
            </div>
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/70 px-2 py-1.5">
              <div class="text-[10px] text-slate-500 dark:text-slate-400 font-sans">主線模式</div>
              <div class="font-semibold text-[11px] font-sans">${escHtml(mainlineTxt)}</div>
            </div>
          </div>
          ${dtPureHtml}
          ${sectorHtml}
          ${adviceHtml}
          <div class="text-[11px] text-slate-500 dark:text-slate-400 pt-0.5">
            對照說明：可併讀本站「中長線多空狀態機」與站 #3「短線鎖漲情緒週期」${pulse.labRegimeZh ? `（同步狀態：${escHtml(pulse.labRegimeZh)}）` : ""}。
          </div>
        </div>
      </div>
    `.trim();
  }

  function renderMarketPulsePill(pulse) {
    const slot = document.getElementById("marketPulseSlot");
    if (!slot) return;
    if (!pulse) {
      slot.innerHTML = "";
      slot.classList.add("hidden");
      return;
    }
    slot.innerHTML = renderMarketPulsePillHtml(pulse);
    slot.classList.remove("hidden");
    const toggleBtn = slot.querySelector?.("[data-pulse-toggle]");
    const panel = slot.querySelector?.("[data-pulse-panel]");
    if (toggleBtn && panel) {
      toggleBtn.addEventListener("click", () => {
        const isOpen = toggleBtn.getAttribute("aria-expanded") === "true";
        const nextOpen = !isOpen;
        toggleBtn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
        toggleBtn.textContent = nextOpen ? "收合 ▴" : "明細 ▾";
        if (nextOpen) {
          panel.classList.remove("hidden");
          panel.classList.add("block");
        } else {
          panel.classList.remove("block");
          panel.classList.add("hidden");
        }
      });
    }
  }

  async function fetchMarketPulseApi(fetchImpl = globalThis.fetch, timeoutMs = MACRO_PULSE_TIMEOUT_MS) {
    if (typeof fetchImpl !== "function") return null;
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    let timer = null;
    try {
      const url = `${MACRO_PULSE_API_URL}?t=${Date.now()}`;
      const fetchOpts = { cache: "no-store" };
      if (ctrl) fetchOpts.signal = ctrl.signal;
      const timeoutPromise = new Promise((_resolve, reject) => {
        timer = setTimeout(() => {
          if (ctrl) ctrl.abort();
          reject(new Error("timeout"));
        }, timeoutMs);
      });
      const resp = await Promise.race([
        Promise.resolve().then(() => fetchImpl(url, fetchOpts)),
        timeoutPromise,
      ]);
      if (!resp || !resp.ok) return null;
      const data = await resp.json();
      return normalizeMarketPulseApi(data);
    } catch (_e) {
      return null;
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
  }

  async function loadMarketPulseInBackground(fetchImpl) {
    try {
      const pulse = await fetchMarketPulseApi(fetchImpl);
      state.marketPulse = pulse;
      renderMarketPulsePill(pulse);
      return pulse;
    } catch (_e) {
      state.marketPulse = null;
      renderMarketPulsePill(null);
      return null;
    }
  }

  /* ---------------- v5.5 站 #4 白話基本面 API v2.0（唯讀、5000ms 逾時、靜默降級與位元解碼） ---------------- */
  const FUND_VERDICT_LABELS = {
    1: "🔥真業績",
    2: "🌱轉機",
    3: "⚖️穩健",
    4: "⚡鈍化",
    5: "💨空氣局",
  };
  const FUND_RULERS = ["PE", "PB", "PSR"];
  const FUND_RED_FLAGS = [
    [1, "現金流"],
    [2, "本業純度"],
    [4, "高設質"],
    [8, "內部人賣股"],
    [16, "財務壓力"],
  ];
  const FUND_DB_LABELS = {
    1: "📦真接單",
    2: "⚖️存貨穩",
    3: "🚨塞貨",
  };
  const FUND_SEPS_LABELS = {
    1: "🚀自結優",
    2: "⚖️自結平",
    3: "🚨自結雷",
  };
  const FUND_SEAS_LABELS = {
    1: "⚡超季節",
    2: "📉旺季不旺",
  };

  function decodeFundamentalEntry(arr) {
    if (!Array.isArray(arr) || arr.length < 4) return null;
    const vm = _toFinitePulseNum(arr[0]);
    if (vm === null || vm < 0) return null;
    const vmInt = Math.floor(vm);
    const verdictCode = Math.floor(vmInt / 10);
    const verdict = FUND_VERDICT_LABELS[verdictCode] || "";
    const ruler = FUND_RULERS[vmInt % 10] || "PE";

    const vpRaw = _toFinitePulseNum(arr[1]);
    const vp = vpRaw !== null && vpRaw >= 0 && vpRaw <= 100 ? Math.round(vpRaw) : null;

    const rmRaw = _toFinitePulseNum(arr[2]);
    const rm = rmRaw !== null && rmRaw > 0 ? Math.floor(rmRaw) : 0;
    const redFlags = [];
    for (const [bit, label] of FUND_RED_FLAGS) {
      if (rm & bit) redFlags.push(label);
    }

    const ryRaw = _toFinitePulseNum(arr[3]);
    const ry = ryRaw !== null ? Math.round(ryRaw) : null;

    // 向下相容 4 欄缺 fl
    const flRaw = arr.length >= 5 ? _toFinitePulseNum(arr[4]) : 0;
    const fl = flRaw !== null && flRaw > 0 ? Math.floor(flRaw) : 0;

    const db = fl & 3;
    const dbLabel = FUND_DB_LABELS[db] || "";
    const hasCb = Boolean(fl & 4);
    const hasSpo = Boolean(fl & 8);
    const seps = (fl >> 4) & 3;
    const sepsLabel = FUND_SEPS_LABELS[seps] || "";
    const seas = (fl >> 6) & 3;
    const seasLabel = FUND_SEAS_LABELS[seas] || "";

    return {
      vm: vmInt,
      verdictCode,
      verdict,
      ruler,
      vp,
      rm,
      redFlags,
      ry,
      fl,
      db,
      dbLabel,
      hasCb,
      hasSpo,
      seps,
      sepsLabel,
      seas,
      seasLabel,
    };
  }

  function normalizeFundamentalApi(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    if (!raw.s || typeof raw.s !== "object" || Array.isArray(raw.s)) return null;
    const decoded = Object.create(null);
    let count = 0;
    for (const [code, arr] of Object.entries(raw.s)) {
      if (!/^\d{4,6}$/.test(code)) continue;
      const entry = decodeFundamentalEntry(arr);
      if (entry) {
        decoded[code] = entry;
        count += 1;
      }
    }
    if (count === 0) return null;
    return {
      schemaVersion: _toFinitePulseNum(raw.schema_version) ?? 2,
      revYm: typeof raw.rev_ym === "string" ? raw.rev_ym.trim().slice(0, 16) : "",
      finPeriod: typeof raw.fin_period === "string" ? raw.fin_period.trim().slice(0, 16) : "",
      s: decoded,
      count,
    };
  }

  function renderFundamentalBadgeHtml(code, fundData = state.fundamental) {
    const safeCode = String(code ?? "").trim();
    if (!safeCode || !fundData?.s) return "";
    const entry = fundData.s[safeCode];
    if (!entry || !entry.verdict) return "";

    const hasWarnRed = entry.rm > 0 || entry.db === 3 || entry.seps === 3;
    const warnIcons = `${hasWarnRed ? "🔴" : ""}${entry.hasSpo ? "📢" : ""}`;

    let cls = "bg-slate-200/70 dark:bg-slate-800 border-slate-300/70 dark:border-slate-700 text-slate-700 dark:text-slate-200";
    if (entry.verdictCode === 1) {
      cls = "bg-rose-500/15 border-rose-500/35 text-rose-700 dark:text-rose-200";
    } else if (entry.verdictCode === 2) {
      cls = "bg-amber-500/15 border-amber-500/35 text-amber-700 dark:text-amber-200";
    } else if (entry.verdictCode === 5) {
      cls = "bg-emerald-500/15 border-emerald-500/35 text-emerald-700 dark:text-emerald-200";
    }

    const tipParts = [`${entry.verdict}｜${entry.ruler}${entry.vp !== null ? ` P${entry.vp}` : ""}`];
    if (entry.ry !== null) tipParts.push(`營收YoY ${entry.ry > 0 ? "+" : ""}${entry.ry}%`);
    if (entry.redFlags.length) tipParts.push(`紅燈：${entry.redFlags.join("/")}`);
    if (entry.dbLabel) tipParts.push(entry.dbLabel);
    if (entry.hasCb) tipParts.push("🎫CB");
    if (entry.hasSpo) tipParts.push("📢現增");
    if (entry.sepsLabel) tipParts.push(entry.sepsLabel);
    if (entry.seasLabel) tipParts.push(entry.seasLabel);
    tipParts.push("點擊另開白話基本面");

    const href = `${FUNDAMENTAL_SITE_URL}?code=${encodeURIComponent(safeCode)}`;
    const titleAttr = escHtml(tipParts.join("｜"));
    return `<a href="${href}" target="_blank" rel="noopener noreferrer" data-fund-badge="${escHtml(safeCode)}" title="${titleAttr}" class="inline-flex items-center gap-0.5 ml-1 px-1.5 py-0.5 rounded-full border text-[10px] font-sans font-semibold leading-none align-middle hover:opacity-85 transition ${cls}">${escHtml(entry.verdict)}${warnIcons ? `<span aria-hidden="true">${warnIcons}</span>` : ""}</a>`;
  }

  async function fetchFundamentalApi(fetchImpl = globalThis.fetch, timeoutMs = MACRO_PULSE_TIMEOUT_MS) {
    if (typeof fetchImpl !== "function") return null;
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    let timer = null;
    try {
      const url = `${FUNDAMENTAL_API_URL}?t=${Date.now()}`;
      const fetchOpts = { cache: "no-store" };
      if (ctrl) fetchOpts.signal = ctrl.signal;
      const timeoutPromise = new Promise((_resolve, reject) => {
        timer = setTimeout(() => {
          if (ctrl) ctrl.abort();
          reject(new Error("timeout"));
        }, timeoutMs);
      });
      const resp = await Promise.race([
        Promise.resolve().then(() => fetchImpl(url, fetchOpts)),
        timeoutPromise,
      ]);
      if (!resp || !resp.ok) return null;
      const data = await resp.json();
      return normalizeFundamentalApi(data);
    } catch (_e) {
      return null;
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
  }

  async function loadFundamentalInBackground(fetchImpl) {
    try {
      const fund = await fetchFundamentalApi(fetchImpl);
      state.fundamental = fund;
      if (fund && state.trackB && state.activeTab === "trackB") {
        renderBrokerTable();
        renderSbl();
        renderTdcc();
        renderCobuyAndEvents();
      }
      return fund;
    } catch (_e) {
      state.fundamental = null;
      return null;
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
      renderSandboxStrategyPills();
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
    if (exitMode === "catastrophe_sl20") {
      if (sizingMode === "whole_lot_10m") {
        const hit = pick("horizons_catastrophe_sl20_10m_filtered", "horizons_catastrophe_sl20_10m");
        if (hit) return hit;
      }
      if (sizingMode === "research_equal") {
        const hit = pick("horizons_catastrophe_sl20_research_filtered", "horizons_catastrophe_sl20_research");
        if (hit) return hit;
      }
      const hit = pick("horizons_catastrophe_sl20_filtered", "horizons_catastrophe_sl20");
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

  function renderExitPillsHtml(activeMode = state.exitMode) {
    const exitOpts = [
      { key: "fixed", label: "固定停損利(T+1)", title: "T+1 開盤進場，固定停損 -7% / 停利 +15% ＋ 到期出場" },
      { key: "trailing", label: "移動停利(-10%)", title: "T+1 開盤進場，初始停損 -8% / 高點回落 -10% 移動停利" },
      {
        key: "catastrophe_sl20",
        label: "🛡️ 寬停損無封頂 (-20%)",
        title: "8 年實證推薦：解除 +15% 封頂、保留右尾主升飆股（T+1 開盤進場，-20% 災難停損＋到期出場）",
      },
      { key: "r7105", label: "🔥 7-10-5發動日", title: "T 日收盤進場，次日開盤賣半＋移動停利（盤後籌碼策略含前視偏差）" },
    ];
    return exitOpts.map((o) => {
      const active = activeMode === o.key;
      const activeCls = o.key === "catastrophe_sl20"
        ? "bg-sky-600 text-white shadow-sm"
        : "bg-emerald-600 text-white shadow-sm";
      const cls = active
        ? `px-2.5 py-1 rounded-lg text-xs font-semibold ${activeCls}`
        : "px-2.5 py-1 rounded-lg text-xs font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white";
      return `<button type="button" data-emode="${esc(o.key)}" aria-pressed="${active ? "true" : "false"}" title="${esc(o.title)}" class="${cls} whitespace-nowrap transition">${esc(o.label)}</button>`;
    }).join("");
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
    ["globalExitPills", "deepExitPills"].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.innerHTML = renderExitPillsHtml(state.exitMode);
      el.querySelectorAll("button[data-emode]").forEach((btn) => btn.addEventListener("click", () => {
        state.exitMode = btn.getAttribute("data-emode");
        renderSizingPills();
        renderRank();
        renderDeep();
      }));
    });
  }

  function statGradeBadgeHtml(grade, fdrQ) {
    const g = String(grade || "noise");
    const qText = (typeof fdrQ === "number" && Number.isFinite(fdrQ)) ? `FDR q=${fdrQ.toFixed(4)}` : "尚未校正";
    const metaMap = {
      robust: { label: "🛡 穩健", cls: "bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30", tip: `robust：FDR < 0.05 且 OOS 正報酬（${qText}）` },
      pass: { label: "✅ 通過", cls: "bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/30", tip: `pass：FDR < 0.05 但 OOS 偏弱或樣本少（${qText}）` },
      borderline: { label: "⚠️ 邊緣", cls: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30", tip: `borderline：raw p < 0.05 但未通過多重檢定 FDR（${qText}）` },
      noise: { label: "⬜ 雜訊", cls: "bg-slate-200/80 dark:bg-slate-800 text-slate-500 dark:text-slate-400", tip: `noise：統計未顯著或樣本不足（${qText}）` },
    };
    const m = metaMap[g] || metaMap.noise;
    return `<span class="px-2 py-0.5 rounded-full text-[11px] font-semibold whitespace-nowrap ${m.cls}" title="${esc(m.tip)}">${m.label}</span>`;
  }

  /* ---------------- 分頁 1：策略總覽與排行 ---------------- */
  function renderRank() {
    const a = state.trackA;
    if (!a?.strategies?.length) return;

    const hEl = document.getElementById("rankHorizonPills");
    hEl.innerHTML = HORIZON_LIST.map((h) => {
      const cls = h === state.rankHorizon
        ? "px-3 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-3 py-1 rounded-lg text-xs font-medium text-slate-500 dark:text-slate-400";
      return `<button type="button" data-rh="${h}" class="${cls} shrink-0 whitespace-nowrap transition">${h}</button>`;
    }).join("");
    hEl.querySelectorAll("button[data-rh]").forEach((b) => b.addEventListener("click", () => {
      state.rankHorizon = b.getAttribute("data-rh");
      renderRank();
    }));

    const gEl = document.getElementById("rankGroupPills");
    if (gEl) {
      const mCnt = a.strategies.filter((s) => s.group === "主站動能").length;
      const wCnt = a.strategies.filter((s) => (s.group || "籌碼波段") === "籌碼波段").length;
      const rsCnt = a.strategies.filter((s) => s.group === "RS強勢").length;
      const mfCnt = a.strategies.filter((s) => s.group === "多因子波段").length;
      const groups = [
        { key: "全部", label: `全部策略 (${a.strategies.length})` },
        { key: "主站動能", label: `🔥 主站動能 (${mCnt})` },
        { key: "籌碼波段", label: `📈 籌碼波段 (${wCnt})` },
        { key: "RS強勢", label: `⚡ RS 強勢 (${rsCnt})` },
        { key: "多因子波段", label: `🧬 多因子波段 (${mfCnt})` },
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

    const sfEl = document.getElementById("rankStatFilterPills");
    if (sfEl) {
      const sfOpts = [
        { key: "全部", label: "全部統計" },
        { key: "robust", label: "🛡 穩健" },
        { key: "pass", label: "✅ 過 FDR" },
        { key: "borderline", label: "⚠️ 邊緣" },
      ];
      sfEl.innerHTML = sfOpts.map((o) => {
        const cls = state.rankStatFilter === o.key
          ? "px-2.5 py-1 rounded-full text-[11px] font-semibold bg-sky-600 text-white shadow-sm"
          : "px-2.5 py-1 rounded-full text-[11px] font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
        return `<button type="button" data-sf="${o.key}" class="${cls} transition">${o.label}</button>`;
      }).join("");
      sfEl.querySelectorAll("button[data-sf]").forEach((btn) => btn.addEventListener("click", () => {
        state.rankStatFilter = btn.getAttribute("data-sf");
        renderRank();
      }));
    }

    const sortEl = document.getElementById("rankSortPills");
    if (sortEl) {
      const sOpts = [
        { key: "total_ret", label: "淨報酬" },
        { key: "sharpe", label: "Sharpe" },
        { key: "calmar", label: "Calmar" },
        { key: "oos_cagr", label: "OOS年化" },
      ];
      sortEl.innerHTML = sOpts.map((o) => {
        const cls = state.rankSortBy === o.key
          ? "px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
          : "px-2.5 py-1 rounded-lg text-[11px] font-medium text-slate-500 dark:text-slate-400";
        return `<button type="button" data-rsort="${o.key}" class="${cls} transition">${o.label}</button>`;
      }).join("");
      sortEl.querySelectorAll("button[data-rsort]").forEach((btn) => btn.addEventListener("click", () => {
        state.rankSortBy = btn.getAttribute("data-rsort");
        renderRank();
      }));
    }

    const getSortVal = (r) => {
      if (state.rankSortBy === "sharpe") return r.sharpe ?? r.sharpe_est ?? -999;
      if (state.rankSortBy === "calmar") return r.calmar ?? r.calmar_ratio ?? -999;
      if (state.rankSortBy === "oos_cagr") {
        const v = r.oos_cagr ?? r.oos_check?.oos_cagr;
        return typeof v === "number" ? v : -999;
      }
      return typeof r.total_ret_pct === "number" ? r.total_ret_pct : -999;
    };

    const rows = a.strategies
      .filter((s) => state.rankGroupFilter === "全部" || (s.group || "籌碼波段") === state.rankGroupFilter)
      .map((s) => ({ s, r: getStratHorizonRes(s, state.rankHorizon) }))
      .filter((x) => {
        if (!x.r) return false;
        if (state.rankStatFilter === "全部") return true;
        const g = x.r.stat_grade || "noise";
        if (state.rankStatFilter === "pass") return g === "robust" || g === "pass";
        return g === state.rankStatFilter;
      })
      .sort((x, y) => getSortVal(y.r) - getSortVal(x.r));

    const tbody = document.getElementById("rankTableBody");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-xs text-slate-400">目前篩選條件下無符合策略，請放寬統計分級或族群篩選。</td></tr>`;
    } else {
      tbody.innerHTML = rows.map(({ s, r }) => {
        const cagr = typeof r.cagr_pct === "number" ? fmtPct(r.cagr_pct) : "—";
        const calmar = typeof r.calmar_ratio === "number" ? r.calmar_ratio.toFixed(2) : (typeof r.calmar === "number" ? r.calmar.toFixed(2) : "—");
        const sharpe = typeof (r.sharpe ?? r.sharpe_est) === "number" ? (r.sharpe ?? r.sharpe_est).toFixed(2) : "—";
        const uw = typeof r.max_underwater_days === "number" ? `${r.max_underwater_days}日` : "—";
        const oosV = r.oos_cagr ?? r.oos_check?.oos_cagr;
        const oosStr = typeof oosV === "number" ? fmtPct(oosV) : "—";
        const capWan = typeof r.suggested_max_pos_wan === "number" ? `${Math.round(r.suggested_max_pos_wan).toLocaleString()}萬` : "—";
        const groupBadge = s.group === "主站動能"
          ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-amber-500/20 text-amber-600 dark:text-amber-300">動能</span>`
          : (s.group === "RS強勢"
            ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-sky-500/20 text-sky-600 dark:text-sky-300">RS</span>`
            : (s.group === "多因子波段"
              ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-violet-500/20 text-violet-600 dark:text-violet-300">多因子</span>`
              : ""));
        const slipWarn = r.slip_2x_pos === false ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-medium bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" title="滑價翻倍至 0.40% 單邊後淨報酬轉負">2×轉負</span>` : "";
        const top5Warn = (r.high_top5_reliance === true || r.ex_top5_stats?.high_top5_reliance === true)
          ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30" title="前 5 大獲利個股占總淨損益 ≥ 90%，高度仰賴少數飆股">高度仰賴少數飆股</span>`
          : "";
        const lockWarn = (state.exitMode === "r7105" && isLimitUpHindsightStrat(s))
          ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-rose-500/15 text-rose-600 dark:text-rose-300" title="此策略條件要求收盤鎖死漲停，日K回測不含盤中鎖不住之假突破試錯虧損，請至深檢頁搭配盤中鎖板成功率滑桿檢視">含鎖板偏差</span>`
          : "";
        const postCloseWarn = (state.exitMode === "r7105" && (r.post_close_lookahead || usesPostCloseDataStrat(s)))
          ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300" title="此策略含盤後 15:00 後才公布之三大法人／當沖／融資條件，於 7-10-5 當日 13:30 收盤進場屬含前視理論上限，實戰請以 T+1 開盤（固定停損利／移動停利）口徑為主">含盤後籌碼前視</span>`
          : "";
        return `
          <tr data-jump="${esc(s.id)}" class="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50 transition">
            <td class="py-3 px-2"><div class="font-bold text-slate-900 dark:text-white flex items-center gap-1.5 flex-wrap">${groupBadge}${esc(s.name)}${top5Warn}${lockWarn}${postCloseWarn}${slipWarn}</div><div class="text-[11px] text-slate-400">${esc(s.tag)}</div></td>
            <td class="py-3 px-2 font-mono font-bold text-right ${twCls(r.total_ret_pct)}">${fmtPct(r.total_ret_pct)}</td>
            <td class="py-3 px-2 font-mono font-semibold text-right ${twCls(r.cagr_pct)}">${cagr}</td>
            <td class="py-3 px-2 font-mono text-right"><span class="tw-down">${fmtPct(r.mdd_pct, false)}</span> <span class="text-slate-400 text-[11px]">/ ${uw}</span></td>
            <td class="py-3 px-2 font-mono text-right"><span class="font-semibold ${Number(sharpe) >= 1 ? "tw-up" : ""}">${sharpe}</span> <span class="text-slate-400 text-[11px]">/ ${calmar}</span></td>
            <td class="py-3 px-2 font-mono text-right"><span class="${r.win_rate_pct >= 50 ? "tw-up" : "tw-down"}">${fmtRate(r.win_rate_pct)}</span> <span class="text-slate-400 text-[11px]">/ ${r.profit_factor ?? "—"}</span></td>
            <td class="py-3 px-2 font-mono text-right"><span class="${twCls(oosV)}">${oosStr}</span> <span class="text-slate-400 text-[11px]">/ ${capWan}</span></td>
            <td class="py-3 px-2 font-mono text-right">${r.trades} 筆 <span class="text-amber-500 text-[11px]">(漏${r.missed_limit_up})</span></td>
            <td class="py-3 px-2 text-center">${statGradeBadgeHtml(r.stat_grade, r.fdr_q)}</td>
          </tr>
        `;
      }).join("");
    }

    tbody.querySelectorAll("tr[data-jump]").forEach((tr) => tr.addEventListener("click", () => {
      state.selectedStrategyId = tr.getAttribute("data-jump");
      state.selectedHorizon = state.rankHorizon;
      setTab("deep");
    }));

    const rNotice = document.getElementById("r7105NoticeRank");
    if (rNotice) {
      if (state.exitMode === "r7105") {
        const pcCnt = a.strategies.filter(usesPostCloseDataStrat).length;
        rNotice.className = "rounded-xl border border-amber-300 dark:border-amber-700/70 bg-amber-50 dark:bg-amber-950/40 px-4 py-2.5 text-xs sm:text-sm text-amber-800 dark:text-amber-200";
        rNotice.innerHTML = `<strong>🔥 7-10-5 發動日模式（固定本金單利校準版）：</strong>以發動當天（T 日 13:30 收盤）切入（排除一字鎖），次日開盤賣 50%、剩餘採 +10%／回落 -5%／破 5MA 或前低／硬停損 -7%。<strong>誠實偏差揭露：</strong>本模式採固定基準本金（單利不滾雪球）；標註「<strong>含鎖板偏差</strong>」之漲停策略請至深檢頁拖動鎖板成功率滑桿；標註「<strong>含盤後籌碼前視</strong>」之 ${pcCnt} 組策略條件包含盤後 15:00+ 才公布之法人／當沖／融資資料，於 T 日收盤進場屬<strong>理論上限（含隔夜跳空前視）</strong>，零前視實戰評估請切換回「固定停損利(T+1)」、「移動停利(-10%)」或「寬停損無封頂 (-20%)」。`;
      } else if (state.exitMode === "catastrophe_sl20") {
        rNotice.className = "rounded-xl border border-sky-300 dark:border-sky-700/70 bg-sky-50 dark:bg-sky-950/40 px-4 py-2.5 text-xs sm:text-sm text-sky-800 dark:text-sky-200";
        rNotice.innerHTML = `<strong>🛡️ 寬停損無封頂 (-20%) — 8 年實證推薦：</strong>解除 +15% 停利封頂、保留右尾主升飆股（T+1 開盤零前視進場，僅於觸及 -20% 災難停損或持有期屆滿出場，維持一字漲停排除與一字跌停順延砍倉及精確 2× 滑價）。可點選任一策略至「單一策略深度檢驗」查看 9 組出場變體對照表（含 <code>catastrophe_sl15</code> -15% 寬停損）。`;
      } else {
        rNotice.className = "hidden";
      }
    }
    renderScatterChart();
  }

  function renderScatterChart() {
    const canvas = document.getElementById("scatterChart");
    if (!canvas || typeof Chart === "undefined" || !state.trackA?.strategies) return;
    const ql = getQlChartColors();
    const gridColor = ql.grid;
    const textColor = ql.text;

    const pts = state.trackA.strategies
      .filter((s) => state.rankGroupFilter === "全部" || (s.group || "籌碼波段") === state.rankGroupFilter)
      .map((s) => ({ s, r: getStratHorizonRes(s, state.rankHorizon) }))
      .filter((x) => {
        if (!x.r) return false;
        if (state.rankStatFilter === "全部") return true;
        const g = x.r.stat_grade || "noise";
        if (state.rankStatFilter === "pass") return g === "robust" || g === "pass";
        return g === state.rankStatFilter;
      })
      .map(({ s, r }) => ({ x: r.mdd_pct, y: r.total_ret_pct, label: s.name }));

    if (state.scatterChart) state.scatterChart.destroy();
    state.scatterChart = new Chart(canvas.getContext("2d"), {
      type: "scatter",
      data: {
        datasets: [{
          label: `策略 (${state.rankHorizon})`,
          data: pts,
          backgroundColor: pts.map((p) => p.y >= 0 ? ql.up : ql.down),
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

  function renderYearlyStats(yearlyList, loading = false) {
    const tbody = document.getElementById("yearlyStatsBody");
    if (!tbody) return;
    const titleEl = document.getElementById("yearlyStatsTitle");
    if (!yearlyList || !yearlyList.length) {
      const msg = loading
        ? "⏳ 載入逐年成績單中..."
        : "待下一次 v5.7 回測重算後顯示歷史多年度逐年多空成績單";
      tbody.innerHTML = `<tr><td colspan="6" class="py-4 text-center text-xs text-slate-400">${msg}</td></tr>`;
      return;
    }
    const normalized = yearlyList.map((raw) => normalizeYearlyRow(raw));
    if (titleEl && normalized.length) {
      const yFirst = String(normalized[0].year || "");
      const yLast = String(normalized[normalized.length - 1].year || "");
      const yrRange = yFirst === yLast ? yFirst : `${yFirst}–${yLast}`;
      titleEl.textContent = `逐年多空成績單（${normalized.length} 年：${yrRange} 策略 vs 全市場基準）`;
    }
    tbody.innerHTML = normalized.map((y) => {
      const excess = (typeof y.ret_pct === "number" && typeof y.bench_ret_pct === "number")
        ? +(y.ret_pct - y.bench_ret_pct).toFixed(2)
        : null;
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition font-mono">
          <td class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/70 dark:border-slate-800 py-2 px-2 font-bold text-slate-800 dark:text-slate-100 whitespace-nowrap">${esc(y.year)}</td>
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
      const prefix = s.group === "主站動能" ? "🔥 " : (s.group === "RS強勢" ? "⚡ " : (s.group === "多因子波段" ? "🧬 " : ""));
      return `<button type="button" data-sid="${esc(s.id)}" class="${cls} transition">${prefix}${esc(s.name)}</button>`;
    }).join("");
    pillsEl.querySelectorAll("button[data-sid]").forEach((b) => b.addEventListener("click", () => {
      state.selectedStrategyId = b.getAttribute("data-sid");
      renderDeep();
      ensureStrategyDetail(state.selectedStrategyId);
    }));

    const hEl = document.getElementById("horizonPills");
    hEl.innerHTML = HORIZON_LIST.map((h) => {
      const cls = h === state.selectedHorizon
        ? "px-3 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-3 py-1 rounded-lg text-xs font-medium text-slate-500 dark:text-slate-400";
      return `<button type="button" data-h="${h}" class="${cls} shrink-0 whitespace-nowrap transition">${h}</button>`;
    }).join("");
    hEl.querySelectorAll("button[data-h]").forEach((b) => b.addEventListener("click", () => {
      state.selectedHorizon = b.getAttribute("data-h");
      renderDeep();
    }));

    const strat = getCurrentStrategy();
    const res = getStratHorizonRes(strat, state.selectedHorizon);
    if (!res) return;

    const isPostCloseR7105 = state.exitMode === "r7105" && (res.post_close_lookahead || usesPostCloseDataStrat(strat));
    const isLockR7105 = state.exitMode === "r7105" && isLimitUpHindsightStrat(strat);
    const modeTag = state.useRegimeFilter ? ` · 空頭／急殺段已避開 ${res.skipped_bear || 0} 次訊號` : "";
    const biasBadge = isPostCloseR7105
      ? `<span class="px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300">含盤後籌碼前視</span>`
      : (isLockR7105 ? `<span class="px-2 py-0.5 rounded-md text-xs font-semibold bg-rose-500/15 text-rose-600 dark:text-rose-300">含鎖板偏差</span>` : "");
    const top5Badge = (res.ex_top5_stats?.high_top5_reliance || res.high_top5_reliance)
      ? `<span class="px-2 py-0.5 rounded-md text-xs font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30">⚠️ 高度仰賴少數飆股</span>`
      : "";
    document.getElementById("strategyDescBox").innerHTML = `
      <div><span class="font-semibold text-slate-800 dark:text-slate-100">策略條件：</span>${esc(strat.desc)}${esc(modeTag)}</div>
      <div class="flex items-center gap-2 flex-wrap">${statGradeBadgeHtml(res.stat_grade, res.fdr_q)}${top5Badge}${biasBadge}<span class="px-2 py-0.5 rounded-md text-xs font-medium bg-slate-200/80 dark:bg-slate-800">${esc(strat.tag)}</span></div>
    `;

    const rDeepNotice = document.getElementById("r7105NoticeDeep");
    if (rDeepNotice) {
      if (state.exitMode === "r7105") {
        rDeepNotice.className = "rounded-xl border border-amber-300 dark:border-amber-700/70 bg-amber-50 dark:bg-amber-950/40 px-4 py-2.5 text-xs sm:text-sm text-amber-800 dark:text-amber-200";
        const extraBiasNote = isPostCloseR7105
          ? `<strong>⚠️ 盤後籌碼前視揭露：</strong>本策略包含須待盤後 15:00～21:00 才公布之三大法人／當沖／融資條件，在 7-10-5 模式於 T 日 13:30 收盤進場屬<strong>含隔夜跳空前視之理論上限</strong>，不可當作即時實盤績效，零前視評估請切回「固定停損利(T+1)」、「移動停利(-10%)」或「寬停損無封頂 (-20%)」。`
          : `若檢視漲停類策略，請使用上方「盤中鎖板成功率」滑桿評估假突破 -2% 試錯耗損。`;
        rDeepNotice.innerHTML = `<strong>🔥 7-10-5 發動日模式（固定本金單利＋同倉合併統計）：</strong>T 日非一字鎖切入 → 次日開盤賣 50% → 剩餘部位 +10%／回落 -5%／破 5MA 或前低／硬停損 -7%。每筆進場（含賣半＋尾倉）合併計算為 1 筆部位層級交易，消除筆數與 t 值膨脹。${extraBiasNote}`;
      } else if (state.exitMode === "catastrophe_sl20") {
        rDeepNotice.className = "rounded-xl border border-sky-300 dark:border-sky-700/70 bg-sky-50 dark:bg-sky-950/40 px-4 py-2.5 text-xs sm:text-sm text-sky-800 dark:text-sky-200";
        rDeepNotice.innerHTML = `<strong>🛡️ 寬停損無封頂 (-20%) — 8 年實證推薦：</strong>解除 +15% 封頂、保留右尾主升飆股（T+1 開盤零前視進場，僅在觸及 -20% 災難停損或持有期屆滿出場；維持一字漲停跳過進場、一字跌停延後出場、除權息／減資／面額分割精準還原與精確 2× 滑價）。下方「出場變體與風控參數敏感度比較」表並列 <code>catastrophe_sl15</code> (-15%)、<code>catastrophe_sl20</code> (-20%) 與 <code>fixed_sl7</code> (-7%/+15%)。`;
      } else {
        rDeepNotice.className = "hidden";
      }
    }
    const warnEl = document.getElementById("sampleWarningA");
    if (res.low_sample) {
      warnEl.classList.remove("hidden");
      warnEl.textContent = `⚠️ 樣本數提醒：目前僅觸發 ${res.trades} 筆交易（低於 30 筆統計門檻），績效僅供初期觀察參考。`;
    } else warnEl.classList.add("hidden");

    const sharpeV = res.sharpe ?? res.sharpe_est;
    const calmarV = res.calmar ?? res.calmar_ratio;
    const kpis = [
      { label: "總淨值報酬 (MTM)", val: fmtPct(res.total_ret_pct), cls: twCls(res.total_ret_pct), sub: typeof res.realized_pnl_pct === "number" ? `已實現 ${fmtPct(res.realized_pnl_pct)}｜未實現 ${fmtPct(res.unrealized_pnl_pct)}` : `單筆均報酬 ${fmtPct(res.avg_ret_pct)}` },
      { label: "最大回撤 (MDD)", val: fmtPct(res.mdd_pct, false), cls: "tw-down", sub: `最長水下 ${res.max_underwater_days ?? "—"} 交易日` },
      { label: "交易勝率", val: fmtRate(res.win_rate_pct), cls: res.win_rate_pct >= 50 ? "tw-up" : "tw-down", sub: `獲利因子 ${res.profit_factor}` },
      { label: "單筆期望值 / 盈虧比", val: (typeof res.avg_win_pct === "number" && typeof res.avg_loss_pct === "number") ? `${fmtPct(res.expectancy_pct ?? res.avg_ret_pct)}` : fmtPct(res.avg_ret_pct), cls: twCls(res.expectancy_pct ?? res.avg_ret_pct), sub: (typeof res.avg_win_pct === "number" && typeof res.avg_loss_pct === "number") ? `賺 ${fmtPct(res.avg_win_pct)} / 賠 ${fmtPct(res.avg_loss_pct, false)}` : "按需載入明細" },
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

    // v5.0.1 自營級量化風控與寫實成交防護列
    const riskCards = [
      { label: "年化 CAGR / Calmar", val: `${typeof res.cagr_pct === "number" ? fmtPct(res.cagr_pct) : "—"} / ${typeof calmarV === "number" ? calmarV.toFixed(2) : "—"}`, cls: twCls(res.cagr_pct), sub: "以 MTM 總淨值 252 日折算" },
      { label: "Sharpe (Rf=1.5%) / Sortino", val: `${typeof sharpeV === "number" ? sharpeV.toFixed(2) : "—"} / ${typeof res.sortino === "number" ? res.sortino.toFixed(2) : "—"}`, cls: (sharpeV || 0) >= 1 ? "tw-up" : "text-slate-700 dark:text-slate-200", sub: "風險調整後超額報酬品質" },
      { label: "最大連敗 / 平均曝險", val: `${res.max_consecutive_losses ?? res.max_losing_streak ?? "—"} 連敗 / ${typeof res.exposure_pct === "number" ? `${res.exposure_pct.toFixed(1)}%` : "—"}`, cls: "text-slate-700 dark:text-slate-200", sub: `年化換手次數：${typeof res.annual_turnover === "number" ? `${res.annual_turnover.toFixed(1)}×` : "—"}` },
      { label: "統計顯著性 (t / FDR q)", val: typeof res.t_stat === "number" ? `t=${res.t_stat.toFixed(2)} / q=${typeof res.fdr_q === "number" ? res.fdr_q.toFixed(3) : "—"}` : "—", cls: (res.stat_grade === "robust" || res.stat_grade === "pass") ? "tw-up" : ((res.t_stat || 0) <= -2.0 ? "tw-down" : "text-slate-700 dark:text-slate-200"), sub: `BH-FDR 分級：${esc(res.stat_grade || "noise")}` },
      { label: "歸因：扣費前均報 / 摩擦損耗", val: typeof res.raw_avg_ret_pct === "number" ? `${fmtPct(res.raw_avg_ret_pct)} / -${Number(res.est_friction_drag_pct || 0).toFixed(1)}%` : "載入中…", cls: "text-slate-700 dark:text-slate-200 text-sm", sub: `無錢${res.skipped_unaffordable ?? 0}｜限額${res.impact_capped ?? 0}｜跌停${res.limit_down_delayed ?? 0}｜還原${res.corp_action_adjusted ?? 0}｜結算${res.corp_action_settled ?? 0}` },
      { label: "年化 Alpha / Beta / IR", val: typeof res.annual_alpha_pct === "number" ? `${fmtPct(res.annual_alpha_pct)} / β${Number(res.beta_est || 0).toFixed(2)}` : "—", cls: twCls(res.annual_alpha_pct), sub: `資訊比率 IR：${typeof res.info_ratio === "number" ? res.info_ratio.toFixed(2) : "—"}` },
      { label: "半凱利參考倉位", val: typeof res.half_kelly_pct === "number" ? `${res.half_kelly_pct.toFixed(1)}%` : "—", cls: "text-sky-600 dark:text-sky-400", sub: (res.half_kelly_reliable ?? (res.trades >= 100)) ? "樣本 ≥ 100 筆參考上限" : "樣本 < 100 筆，僅供觀察" },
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

    // v5.0 OOS 樣本外檢定卡
    const oosBox = document.getElementById("oosCheckBox");
    if (oosBox) {
      const oos = res.oos_check;
      if (oos) {
        const decayStr = typeof oos.oos_decay_ratio === "number" ? `${oos.oos_decay_ratio.toFixed(2)}×` : "—";
        oosBox.innerHTML = `
          <div class="flex items-center justify-between gap-2">
            <div>
              <h3 class="text-sm font-bold">樣本外檢定（OOS Check）</h3>
              <p class="text-[11px] text-slate-500 dark:text-slate-400">IS ≤ ${esc(oos.is_end_date || "2024-12-31")}｜OOS ≥ ${esc(oos.oos_start_date || "2025-01-01")}</p>
            </div>
            ${statGradeBadgeHtml(res.stat_grade, res.fdr_q)}
          </div>
          <div class="grid grid-cols-2 gap-2 text-xs font-mono">
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">IS 年化 (${oos.is_trades ?? 0} 筆)</div>
              <div class="text-base font-bold ${twCls(oos.is_cagr)}">${fmtPct(oos.is_cagr)}</div>
              <div class="text-[10px] text-slate-400">勝率 ${fmtRate(oos.is_win_rate)}</div>
            </div>
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">OOS 年化 (${oos.oos_trades ?? 0} 筆)</div>
              <div class="text-base font-bold ${twCls(oos.oos_cagr)}">${fmtPct(oos.oos_cagr)}</div>
              <div class="text-[10px] text-slate-400">勝率 ${fmtRate(oos.oos_win_rate)}</div>
            </div>
          </div>
          <div class="flex justify-between text-xs text-slate-500 dark:text-slate-400 font-mono">
            <span>衰退比 (OOS ÷ IS)</span>
            <strong class="text-slate-800 dark:text-slate-100">${decayStr}</strong>
          </div>
        `;
      } else {
        oosBox.innerHTML = `<div class="text-xs text-slate-400 py-6 text-center">${state.trackASource === "index" && !state.detailCache.has(strat.id) ? "⏳ 載入 OOS 樣本外檢定中..." : "暫無 OOS 切分資料"}</div>`;
      }
    }

    // v5.0 資金胃納量估算卡
    const capBox = document.getElementById("capacityCardBox");
    if (capBox) {
      const cap = res.capacity_est;
      if (cap) {
        capBox.innerHTML = `
          <div>
            <h3 class="text-sm font-bold">執行胃納量估算（Capacity）</h3>
            <p class="text-[11px] text-slate-500 dark:text-slate-400">成交標的 5 日均成交額中位數 × ${cap.participation_pct ?? 2}% 參與率</p>
          </div>
          <div class="grid grid-cols-2 gap-2 text-xs font-mono">
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">單筆建議上限</div>
              <div class="text-base font-bold text-sky-600 dark:text-sky-400">${Math.round(cap.suggested_max_pos_wan || 0).toLocaleString()} 萬</div>
            </div>
            <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">5 檔總胃納參考</div>
              <div class="text-base font-bold text-slate-800 dark:text-slate-100">${Math.round(cap.suggested_total_cap_wan || 0).toLocaleString()} 萬</div>
            </div>
          </div>
          <div class="flex justify-between text-xs text-slate-500 dark:text-slate-400 font-mono">
            <span>中位 5 日均額</span>
            <strong class="text-slate-700 dark:text-slate-200">${Math.round(cap.median_5d_turnover_wan || 0).toLocaleString()} 萬（${cap.samples ?? 0} 筆）</strong>
          </div>
        `;
      } else {
        capBox.innerHTML = `<div class="text-xs text-slate-400 py-6 text-center">${state.trackASource === "index" && !state.detailCache.has(strat.id) ? "⏳ 載入胃納量估算中..." : "暫無胃納量資料"}</div>`;
      }
    }

    // v5.0 滑價壓力測試表
    const slipBody = document.getElementById("slippageStressBody");
    if (slipBody) {
      const ss = res.slippage_stress;
      if (ss?.scenarios?.length) {
        slipBody.innerHTML = ss.scenarios.map((sc) => {
          const is2x = Number(sc.mult) === 2.0;
          const badge = is2x
            ? (sc.total_ret_pct > 0
              ? ` <span class="px-1 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-600 dark:text-rose-300">存活</span>`
              : ` <span class="px-1 py-0.5 rounded text-[10px] bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">轉負</span>`)
            : "";
          return `
            <tr>
              <td class="py-1.5 px-1 font-semibold">${esc(sc.label)}${badge}</td>
              <td class="py-1.5 px-1 text-right text-slate-500">${Number(sc.slippage_pct).toFixed(2)}%</td>
              <td class="py-1.5 px-1 text-right font-bold ${twCls(sc.total_ret_pct)}">${fmtPct(sc.total_ret_pct)}</td>
              <td class="py-1.5 px-1 text-right ${twCls(sc.cagr_pct)}">${fmtPct(sc.cagr_pct)}</td>
              <td class="py-1.5 px-1 text-right ${twCls(sc.avg_ret_pct)}">${fmtPct(sc.avg_ret_pct)}</td>
            </tr>
          `;
        }).join("");
      } else {
        slipBody.innerHTML = `<tr><td colspan="5" class="py-4 text-center text-xs text-slate-400 font-sans">${state.trackASource === "index" && !state.detailCache.has(strat.id) ? "⏳ 載入滑價壓力測試中..." : "暫無壓力測試資料"}</td></tr>`;
      }
    }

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

    const adviceEl = document.getElementById("regimeAdviceBadge");
    if (adviceEl) adviceEl.textContent = res.regime_advice || "盤勢判讀中";

    const rgOrder = [
      { key: "bull", zh: "多頭", badge: "bg-rose-500/10 text-rose-600 dark:text-rose-400" },
      { key: "sideways", zh: "盤整", badge: "bg-slate-500/10 text-slate-600 dark:text-slate-300" },
      { key: "bear", zh: "空頭", badge: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
    ];
    document.getElementById("regimeCards").innerHTML = rgOrder.map((r) => {
      const d = (res.regime_stats || {})[r.key] || (res.regime_stats || {})[r.zh] || { trades: 0, win_rate: null, avg_ret: null, pnl_contrib_pct: null };
      const contribStr = typeof d.pnl_contrib_pct === "number" ? fmtPct(d.pnl_contrib_pct) : "—";
      return `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-2.5 space-y-1">
          <div class="flex items-center justify-between"><span class="px-1.5 py-0.5 rounded text-[11px] font-semibold ${r.badge}">${r.zh}</span><span class="text-[11px] font-mono text-slate-400">${d.trades}筆</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">均報酬</span><span class="font-bold font-mono ${twCls(d.avg_ret)}">${fmtPct(d.avg_ret)}</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">勝率</span><span class="font-semibold font-mono">${fmtRate(d.win_rate)}</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">總淨損益貢獻</span><span class="font-semibold font-mono ${twCls(d.pnl_contrib_pct)}">${contribStr}</span></div>
        </div>
      `;
    }).join("");

    const mList = res.monthly_returns || [];
    const monthlyLoading = state.trackASource === "index" && !state.detailCache.has(strat.id);
    const monthlyEl = document.getElementById("monthlyGrid");
    if (monthlyEl) {
      monthlyEl.innerHTML = renderMonthlyCalendarHtml(mList, monthlyLoading);
    }

    const eqSub = document.getElementById("equitySubTitle");
    if (eqSub) {
      const capLabel = state.sizingMode === "whole_lot_10m"
        ? "基準資金 1,000 萬元 · 嚴格整張最多 5 檔（單筆 ≤ 3% 日成交額）"
        : (state.sizingMode === "research_equal"
          ? "基準資金 100 萬元 · 零股等額研究（1 元低消、最多 5 檔）"
          : "基準資金 100 萬元 · 嚴格整張最多 5 檔");
      const entryLabel = state.exitMode === "r7105"
        ? "T 日發動日切入（固定本金單利・7-10-5 同倉合併統計）"
        : (state.exitMode === "catastrophe_sl20"
          ? "T+1 開盤進場（寬停損 -20% 無 +15% 封頂）"
          : (state.exitMode === "trailing" ? "T+1 開盤進場（移動停利 -10%）" : "T+1 開盤進場（固定停損利）"));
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

    const ex5Box = document.getElementById("exTop5CardBox");
    if (ex5Box) {
      ex5Box.innerHTML = renderExTop5CardHtml(res.ex_top5_stats, monthlyLoading);
    }
    renderYearlyStats(res.yearly_stats || [], monthlyLoading);
    renderOpenPositions(res.open_positions || []);
    renderHeatmap(strat.heatmap || state.detailCache.get(strat.id)?.heatmap);
    const rsBox = document.getElementById("riskSensitivityBox");
    if (rsBox) {
      const rsList = strat.risk_sensitivity || state.detailCache.get(strat.id)?.risk_sensitivity || [];
      rsBox.innerHTML = renderRiskSensitivityHtml(rsList, monthlyLoading);
    }
    renderDeepCostAndTrades();
    renderEquityChart();
  }

  function renderExTop5CardHtml(ex5, loading = false) {
    if (!ex5 || typeof ex5 !== "object") {
      return `
        <div>
          <h3 class="text-sm font-bold">前 5 股集中度（ex_top5）</h3>
          <p class="text-[11px] text-slate-500 dark:text-slate-400">剔除前 5 大獲利個股後檢驗是否仰賴單一飆股</p>
        </div>
        <div class="text-xs text-slate-400 py-5 text-center">${loading ? "⏳ 載入前 5 股集中度中..." : "暫無去飆股集中度資料"}</div>
      `;
    }
    const share = (ex5.top5_pnl_share_pct === null || ex5.top5_pnl_share_pct === undefined || !Number.isFinite(Number(ex5.top5_pnl_share_pct)))
      ? null
      : Number(ex5.top5_pnl_share_pct);
    const highRel = Boolean(ex5.high_top5_reliance === true || (share !== null && share >= 90));
    const shareText = share === null ? "—（淨損益 ≤ 0）" : `${share.toFixed(1)}%`;
    const shareCls = share === null ? "text-slate-500" : (highRel ? "text-amber-600 dark:text-amber-300" : "text-slate-800 dark:text-slate-100");
    const exAmt = Number(ex5.ex_top5_realized_pnl);
    const exAmtStr = Number.isFinite(exAmt)
      ? `${exAmt > 0 ? "+" : ""}${Math.round(exAmt).toLocaleString()} 元`
      : "—";
    const warnBadge = highRel
      ? `<span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30 whitespace-nowrap">⚠️ 高度仰賴少數飆股</span>`
      : `<span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-sky-500/15 text-sky-700 dark:text-sky-300 whitespace-nowrap">分散度相對健康</span>`;
    const chips = Array.isArray(ex5.top5_stocks) && ex5.top5_stocks.length
      ? ex5.top5_stocks.map((st) => {
          const code = Array.isArray(st) ? st[0] : (st?.code || "");
          const name = Array.isArray(st) ? st[1] : (st?.name || "");
          const pnl = Number(Array.isArray(st) ? st[2] : (st?.pnl || 0));
          const pStr = Number.isFinite(pnl) ? `${pnl > 0 ? "+" : ""}${Math.round(pnl / 10000).toLocaleString()}萬` : "";
          return `<span class="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px] font-mono text-slate-700 dark:text-slate-200">${esc(code)} ${esc(name)} <span class="${twCls(pnl)}">${esc(pStr)}</span></span>`;
        }).join("")
      : `<span class="text-[11px] text-slate-400">尚無獲利個股明細</span>`;
    return `
      <div class="flex items-start justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold">前 5 股集中度（ex_top5）</h3>
          <p class="text-[11px] text-slate-500 dark:text-slate-400">前 5 大獲利個股占已實現總淨損益比重</p>
        </div>
        ${warnBadge}
      </div>
      <div class="grid grid-cols-2 gap-2 text-xs font-mono">
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2.5 border border-slate-200/60 dark:border-slate-800">
          <div class="text-[10px] text-slate-400">前 5 股占比</div>
          <div class="text-base font-bold ${shareCls}">${shareText}</div>
        </div>
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2.5 border border-slate-200/60 dark:border-slate-800">
          <div class="text-[10px] text-slate-400">剔除後已實現損益</div>
          <div class="text-sm font-bold ${twCls(exAmt)}">${exAmtStr}</div>
        </div>
      </div>
      <div class="flex flex-wrap gap-1">${chips}</div>
    `;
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
    el.innerHTML = `<table class="w-full border-collapse min-w-[540px]"><thead><tr><th class="py-1.5 px-2 text-left text-xs text-slate-400">停損 ＼ 持有</th>${headers}</tr></thead><tbody>${rowsHtml}</tbody></table>`;
  }

  /* ---------------- v5.1 基金級「年 × 月」損益日曆熱力圖與 ATR 風控敏感度 ---------------- */
  function buildMonthlyCalendarMatrix(monthlyList) {
    const byYear = new Map();
    for (const m of (Array.isArray(monthlyList) ? monthlyList : [])) {
      const ym = String(m?.ym || "").trim();
      const hit = ym.match(/^(\d{4})-(\d{2})$/);
      if (!hit) continue;
      const year = hit[1];
      const monthIdx = Number(hit[2]) - 1;
      if (monthIdx < 0 || monthIdx > 11) continue;
      const val = Number(m.ret_pct);
      if (!Number.isFinite(val)) continue;
      if (!byYear.has(year)) {
        byYear.set(year, Array(12).fill(null));
      }
      byYear.get(year)[monthIdx] = +val.toFixed(2);
    }
    const years = Array.from(byYear.keys()).sort().map((year) => {
      const months = byYear.get(year);
      let prod = 1.0;
      let hasAny = false;
      for (const v of months) {
        if (typeof v === "number" && Number.isFinite(v)) {
          prod *= (1 + v / 100);
          hasAny = true;
        }
      }
      const ytd = hasAny ? +((prod - 1) * 100).toFixed(2) : null;
      return { year, months, ytd };
    });
    return { years };
  }

  function _monthHeatCls(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) {
      return "bg-slate-100/70 dark:bg-slate-800/40 text-slate-400";
    }
    const n = Number(val);
    if (n >= 8) return "bg-rose-600 text-white font-bold";
    if (n >= 4) return "bg-rose-500/80 text-white font-semibold";
    if (n > 0) return "bg-rose-500/18 text-rose-700 dark:text-rose-300 font-medium";
    if (n === 0) return "bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400";
    if (n <= -8) return "bg-emerald-700 text-white font-bold";
    if (n <= -4) return "bg-emerald-500/80 text-white font-semibold";
    return "bg-emerald-500/18 text-emerald-700 dark:text-emerald-300 font-medium";
  }

  function renderMonthlyCalendarHtml(monthlyList, loading = false) {
    const { years } = buildMonthlyCalendarMatrix(monthlyList);
    if (!years.length) {
      return `<div class="text-xs text-slate-400 py-4 text-center">${loading ? "⏳ 載入月度日曆熱力圖中..." : "尚無月度分佈資料"}</div>`;
    }
    const headMonths = Array.from({ length: 12 }, (_, idx) => `<th class="py-1.5 px-1 text-center font-mono text-[11px] text-slate-500 whitespace-nowrap">${idx + 1}月</th>`).join("");
    const rowsHtml = years.map((row) => {
      const cells = row.months.map((v, idx) => {
        if (v === null) {
          return `<td class="p-0.5"><div class="rounded py-1.5 px-1 text-center font-mono text-[11px] bg-slate-100/50 dark:bg-slate-800/30 text-slate-400">—</div></td>`;
        }
        const tip = `${row.year}-${String(idx + 1).padStart(2, "0")}：${fmtPct(v)}`;
        return `<td class="p-0.5"><div class="rounded py-1.5 px-1 text-center font-mono text-[11px] ${_monthHeatCls(v)}" title="${esc(tip)}">${fmtPct(v)}</div></td>`;
      }).join("");
      const ytdCls = _monthHeatCls(row.ytd);
      const ytdText = row.ytd === null ? "—" : fmtPct(row.ytd);
      return `
        <tr>
          <td class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/70 dark:border-slate-800 py-1.5 px-2 font-mono text-xs font-bold text-slate-700 dark:text-slate-200 whitespace-nowrap">${esc(row.year)}</td>
          ${cells}
          <td class="p-0.5 pl-1"><div class="rounded py-1.5 px-1.5 text-center font-mono text-[11px] font-bold border border-slate-300/60 dark:border-slate-700/80 ${ytdCls}" title="${esc(row.year)} 全年幾何累計：${esc(ytdText)}">${ytdText}</div></td>
        </tr>
      `;
    }).join("");
    return `
      <table class="w-full border-collapse min-w-[780px]">
        <thead>
          <tr class="border-b border-slate-200 dark:border-slate-800">
            <th class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/70 dark:border-slate-800 py-1.5 px-2 text-left text-[11px] font-semibold text-slate-500 whitespace-nowrap">年份</th>
            ${headMonths}
            <th class="py-1.5 px-2 text-center text-[11px] font-bold text-slate-600 dark:text-slate-300 whitespace-nowrap">全年</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-100/70 dark:divide-slate-800/50">${rowsHtml}</tbody>
      </table>
    `;
  }

  function analyzeRiskSensitivity(list) {
    const valid = (Array.isArray(list) ? list : []).filter((x) => x && Number(x.trades) > 0);
    if (!valid.length) return { bestMddKey: null, bestSharpeKey: null };
    let bestMddItem = null;
    let bestSharpeItem = null;
    for (const item of valid) {
      const mddV = Number(item.mdd);
      if (Number.isFinite(mddV)) {
        if (!bestMddItem || mddV > Number(bestMddItem.mdd)) bestMddItem = item;
      }
      const shV = Number(item.sharpe);
      if (Number.isFinite(shV)) {
        if (!bestSharpeItem || shV > Number(bestSharpeItem.sharpe)) bestSharpeItem = item;
      }
    }
    return {
      bestMddKey: bestMddItem ? (bestMddItem.key || bestMddItem.label) : null,
      bestSharpeKey: bestSharpeItem ? (bestSharpeItem.key || bestSharpeItem.label) : null,
    };
  }

  function renderRiskSensitivityHtml(list, loading = false) {
    const arr = Array.isArray(list) ? list : [];
    if (!arr.length) {
      return `<div class="text-xs text-slate-400 py-4 text-center">${loading ? "⏳ 載入風控敏感度對照表中..." : "待下一次 v5.7 回測重算後顯示 9 組 T+60 長波段風控與精確 2× 滑價對照"}</div>`;
    }
    const { bestMddKey, bestSharpeKey } = analyzeRiskSensitivity(arr);
    const rowsHtml = arr.map((r) => {
      const idKey = r.key || r.label;
      const isAtr = String(r.label || "").includes("ATR");
      const isCat = idKey === "catastrophe_sl20" || idKey === "catastrophe_sl15" || String(r.label || "").includes("災難停損");
      const mddBadge = (bestMddKey && idKey === bestMddKey)
        ? ` <span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/30 whitespace-nowrap">🛡 最抗回撤</span>`
        : "";
      const shBadge = (bestSharpeKey && idKey === bestSharpeKey)
        ? ` <span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30 whitespace-nowrap">🏆 最高夏普</span>`
        : "";
      const hasExact2x = typeof r.exact_2x_cagr === "number" && Number.isFinite(r.exact_2x_cagr);
      const exact2xBadge = hasExact2x
        ? (r.exact_2x_positive === true
          ? ` <span class="px-1 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-600 dark:text-rose-300">存活</span>`
          : ` <span class="px-1 py-0.5 rounded text-[10px] bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">轉負</span>`)
        : "";
      const exact2xHtml = hasExact2x
        ? `<span class="${twCls(r.exact_2x_cagr)}">${fmtPct(r.exact_2x_cagr)}</span>${exact2xBadge}`
        : `<span class="text-slate-400">—</span>`;
      const hasTop5 = r.top5_pnl_share_pct !== null && r.top5_pnl_share_pct !== undefined && Number.isFinite(Number(r.top5_pnl_share_pct));
      const highTop5 = Boolean(r.high_top5_reliance === true || (hasTop5 && Number(r.top5_pnl_share_pct) >= 90));
      const top5Warn = highTop5
        ? ` <span class="px-1 py-0.5 rounded text-[10px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30 whitespace-nowrap">高度仰賴少數飆股</span>`
        : "";
      const top5Html = hasTop5
        ? `<span class="${highTop5 ? "text-amber-600 dark:text-amber-300 font-bold" : "text-slate-700 dark:text-slate-200"}">${Number(r.top5_pnl_share_pct).toFixed(1)}%</span>${top5Warn}`
        : `<span class="text-slate-400">—</span>`;
      const rowBg = (mddBadge || shBadge)
        ? "bg-slate-50/90 dark:bg-slate-800/40"
        : (isCat ? "bg-sky-50/50 dark:bg-sky-950/20" : "");
      const labelCls = isCat
        ? "text-sky-700 dark:text-sky-300"
        : (isAtr ? "text-violet-700 dark:text-violet-300" : "text-slate-800 dark:text-slate-100");
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition ${rowBg}">
          <td class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/60 dark:border-slate-800/70 py-2 px-2 font-semibold whitespace-nowrap ${labelCls}">${esc(r.label)}${mddBadge}${shBadge}</td>
          <td class="py-2 px-2 font-mono font-bold text-right ${twCls(r.cagr)}">${fmtPct(r.cagr)}</td>
          <td class="py-2 px-2 font-mono text-right whitespace-nowrap">${exact2xHtml}</td>
          <td class="py-2 px-2 font-mono font-semibold text-right tw-down">${fmtPct(r.mdd, false)}</td>
          <td class="py-2 px-2 font-mono font-bold text-right ${Number(r.sharpe) >= 1 ? "tw-up" : "text-slate-700 dark:text-slate-200"}">${typeof r.sharpe === "number" && Number.isFinite(r.sharpe) ? r.sharpe.toFixed(2) : "—"}</td>
          <td class="py-2 px-2 font-mono text-right whitespace-nowrap">${top5Html}</td>
          <td class="py-2 px-2 font-mono text-right ${(r.win_rate || 0) >= 50 ? "tw-up" : "tw-down"}">${fmtRate(r.win_rate)}</td>
          <td class="py-2 px-2 font-mono text-right text-slate-600 dark:text-slate-300">${fmtRate(r.stop_rate)}</td>
          <td class="py-2 px-2 font-mono text-right text-slate-700 dark:text-slate-300">${Number(r.trades || 0).toLocaleString()} 筆</td>
        </tr>
      `;
    }).join("");
    return `
      <table class="w-full text-xs sm:text-sm text-left border-collapse min-w-[920px]">
        <thead>
          <tr class="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400">
            <th class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/60 dark:border-slate-800/70 py-2 px-2">風控設定（基準：100萬整張・T+60・空手避險・T+1開）</th>
            <th class="py-2 px-2 text-right">年化 CAGR</th>
            <th class="py-2 px-2 text-right">精確 2× CAGR</th>
            <th class="py-2 px-2 text-right">最大回撤 MDD</th>
            <th class="py-2 px-2 text-right">Sharpe</th>
            <th class="py-2 px-2 text-right">前 5 股集中度</th>
            <th class="py-2 px-2 text-right">勝率</th>
            <th class="py-2 px-2 text-right">停損/風控出場率</th>
            <th class="py-2 px-2 text-right">成交筆數</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-100 dark:divide-slate-800/70">${rowsHtml}</tbody>
      </table>
    `;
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

    const ql = getQlChartColors();
    const gridColor = ql.grid;
    const textColor = ql.text;

    if (state.equityChart) state.equityChart.destroy();
    state.equityChart = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "策略淨報酬 (%)", data: retData, borderColor: ql.up, borderWidth: 2, pointRadius: 0, tension: 0.2, fill: false },
          { label: "全市場等權重基準 (%)", data: benchData, borderColor: ql.bench, borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0, tension: 0.2, fill: false },
          { label: "回撤 MDD (%)", data: ddData, borderColor: ql.down, backgroundColor: ql.downFill, borderWidth: 1.2, pointRadius: 0, tension: 0.2, fill: true },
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
    const csvCell = (v) => {
      const s = String(v ?? "");
      return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, "\"\"")}"` : s;
    };
    const header = ["代號", "名稱", "訊號日", "進場日", "進場價", "出場日", "出場價", "出場原因", "分批明細", "環境", "調整後淨報酬(%)"];
    const lines = [header.join(",")].concat(trades.map((t) => {
      const legsStr = Array.isArray(t.legs) && t.legs.length > 1
        ? t.legs.map((lg) => `${lg.exit_date}@${lg.exit_px}(${lg.reason}:${lg.net_ret}%)`).join(" | ")
        : "";
      return [
        t.code, t.name, t.signal_date, t.entry_date, t.entry_px, t.exit_date, t.exit_px, t.reason, legsStr, t.regime, calcAdjustedTradeRet(t)
      ].map(csvCell).join(",");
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

  /* ---------------- 分頁 3：多策略混搭室（v5.7 19×19 相關性＋靜態／滾動 60 日風險平價 RP_rolling60） ---------------- */
  function pearsonCorr(a, b) {
    const n = Math.min(a.length, b.length);
    if (n < 5) return 0;
    let ma = 0, mb = 0;
    for (let i = 0; i < n; i++) {
      const va = Number(a[i]), vb = Number(b[i]);
      ma += Number.isFinite(va) ? va : 0;
      mb += Number.isFinite(vb) ? vb : 0;
    }
    ma /= n; mb /= n;
    let num = 0, da = 0, db = 0;
    for (let i = 0; i < n; i++) {
      const va = Number(a[i]), vb = Number(b[i]);
      const xa = (Number.isFinite(va) ? va : 0) - ma;
      const xb = (Number.isFinite(vb) ? vb : 0) - mb;
      num += xa * xb; da += xa * xa; db += xb * xb;
    }
    return (da > 1e-9 && db > 1e-9) ? +(num / Math.sqrt(da * db)).toFixed(2) : 0;
  }

  function calcAnnualVolPct(arr) {
    if (!Array.isArray(arr) || arr.length < 2) return 0;
    const vals = arr.map((x) => { const n = Number(x); return Number.isFinite(n) ? n : 0; });
    const n = vals.length;
    const mean = vals.reduce((s, x) => s + x, 0) / n;
    const v = vals.reduce((s, x) => s + (x - mean) ** 2, 0) / (n - 1);
    return (Number.isFinite(v) && v > 0) ? +(Math.sqrt(v) * Math.sqrt(252)).toFixed(2) : 0;
  }

  function computePortfolioWeights(selectedIds, modeRetsMap, allocMode = "equal", annualVolMap = {}) {
    const ids = (selectedIds || []).filter(Boolean);
    const out = {};
    if (!ids.length) return out;
    if (allocMode === "risk_parity") {
      const invVols = {};
      let sumInv = 0;
      for (const id of ids) {
        let vol = Number(annualVolMap?.[id]);
        if (!(Number.isFinite(vol) && vol > 1e-6) && modeRetsMap?.[id]) vol = calcAnnualVolPct(modeRetsMap[id]);
        if (Number.isFinite(vol) && vol > 1e-6) {
          const iv = 1 / vol;
          invVols[id] = iv;
          sumInv += iv;
        } else {
          invVols[id] = 0;
        }
      }
      if (Number.isFinite(sumInv) && sumInv > 0) {
        for (const id of ids) out[id] = invVols[id] / sumInv;
        return out;
      }
    }
    const eqW = 1 / ids.length;
    for (const id of ids) out[id] = eqW;
    return out;
  }

  function computeRolling60WeightsSeries(selectedIds, modeRetsMap, window = 60) {
    const ids = (selectedIds || []).filter(Boolean);
    const win = Math.max(2, Math.floor(Number(window) || 60));
    if (!ids.length) return { dailyWeights: [], avgWeights: {}, latestWeights: {} };
    const nDays = Math.max(0, ...ids.map((id) => (modeRetsMap?.[id] || []).length));
    const eqW = 1 / ids.length;
    const makeEq = () => {
      const o = {};
      for (const id of ids) o[id] = eqW;
      return o;
    };
    const dailyWeights = [];
    const sumWeights = {};
    for (const id of ids) sumWeights[id] = 0;

    // 嚴格零前視：第 i 日僅讀取 [i - window, i - 1] 已實現日報酬標準差倒數配權
    for (let i = 0; i < nDays; i++) {
      let wDay;
      if (i < win) {
        wDay = makeEq();
      } else {
        const invVols = {};
        let sumInv = 0;
        const start = i - win;
        for (const id of ids) {
          const arr = modeRetsMap?.[id] || [];
          let sum = 0;
          for (let j = start; j < i; j++) {
            const raw = Number(arr[j]);
            sum += Number.isFinite(raw) ? raw : 0;
          }
          const mean = sum / win;
          let sq = 0;
          for (let j = start; j < i; j++) {
            const raw = Number(arr[j]);
            const val = Number.isFinite(raw) ? raw : 0;
            const d = val - mean;
            sq += d * d;
          }
          const std = Math.sqrt(sq / (win - 1));
          if (Number.isFinite(std) && std > 1e-6) {
            const iv = 1 / std;
            invVols[id] = iv;
            sumInv += iv;
          } else {
            invVols[id] = 0;
          }
        }
        if (Number.isFinite(sumInv) && sumInv > 0) {
          wDay = {};
          for (const id of ids) wDay[id] = invVols[id] / sumInv;
        } else {
          wDay = makeEq();
        }
      }
      dailyWeights.push(wDay);
      for (const id of ids) sumWeights[id] += wDay[id];
    }

    const avgWeights = {};
    for (const id of ids) avgWeights[id] = nDays > 0 ? (sumWeights[id] / nDays) : eqW;
    const latestWeights = nDays > 0 ? { ...dailyWeights[nDays - 1] } : makeEq();
    return { dailyWeights, avgWeights, latestWeights };
  }

  function selectLowCorrPack(strategies, corrMatrix, sharpeMap, opts = {}) {
    const maxCorr = typeof opts.maxCorr === "number" ? opts.maxCorr : 0.35;
    const minCount = typeof opts.minCount === "number" ? opts.minCount : 3;
    const maxCount = typeof opts.maxCount === "number" ? opts.maxCount : 5;
    const hasMatrix = Boolean(corrMatrix && typeof corrMatrix === "object");
    const ranked = (strategies || [])
      .map((s) => {
        const rawSh = Number(sharpeMap?.[s.id]);
        return { id: s.id, sharpe: Number.isFinite(rawSh) ? rawSh : -999 };
      })
      .sort((a, b) => b.sharpe - a.sharpe);
    const picked = [];
    for (const cand of ranked) {
      if (picked.length >= maxCount) break;
      const ok = picked.every((pid) => {
        const rawC = corrMatrix?.[pid]?.[cand.id] ?? corrMatrix?.[cand.id]?.[pid];
        const c = (typeof rawC === "number" && Number.isFinite(rawC)) ? rawC : (hasMatrix ? 1.0 : 0);
        return c < maxCorr;
      });
      if (ok) picked.push(cand.id);
    }
    if (picked.length < minCount) {
      for (const cand of ranked) {
        if (picked.length >= Math.min(minCount, ranked.length)) break;
        if (!picked.includes(cand.id)) picked.push(cand.id);
      }
    }
    return picked;
  }

  function calcPortfolioStats(selectedIds, weightsOrSeries, modeRetsMap, benchDaily, rfAnnualPct = 1.5) {
    const isSeries = Array.isArray(weightsOrSeries);
    const nDays = Math.max(
      benchDaily?.length || 0,
      ...selectedIds.map((id) => (modeRetsMap?.[id] || []).length),
      0
    );
    if (nDays === 0) {
      return { totalRet: 0, cagr: 0, maxDd: 0, sharpe: 0, calmar: 0, maxUnderwaterDays: 0, portCurve: [], benchCurve: [], blendedDaily: [] };
    }
    let eq = 100, peak = 100, maxDd = 0, bEq = 100;
    let curUw = 0, maxUw = 0;
    const portCurve = [], benchCurve = [], blendedDaily = [];
    for (let i = 0; i < nDays; i++) {
      const wDay = isSeries
        ? (weightsOrSeries[i] || weightsOrSeries[weightsOrSeries.length - 1] || {})
        : weightsOrSeries;
      let dayR = 0;
      for (const id of selectedIds) {
        const wVal = Number(wDay?.[id]);
        const rVal = Number((modeRetsMap?.[id] || [])[i]);
        if (Number.isFinite(wVal) && Number.isFinite(rVal)) {
          dayR += wVal * rVal;
        }
      }
      const bVal = Number(benchDaily?.[i]);
      const bDayR = Number.isFinite(bVal) ? bVal : 0;
      blendedDaily.push(dayR);
      eq *= (1 + dayR / 100);
      bEq *= (1 + bDayR / 100);
      if (eq >= peak - 1e-9) {
        if (eq > peak) peak = eq;
        curUw = 0;
      } else {
        curUw += 1;
        if (curUw > maxUw) maxUw = curUw;
      }
      const dd = peak > 0 ? (eq - peak) / peak * 100 : 0;
      if (dd < maxDd) maxDd = dd;
      portCurve.push(+(eq - 100).toFixed(2));
      benchCurve.push(+(bEq - 100).toFixed(2));
    }
    const totalRet = +(eq - 100).toFixed(2);
    const cagr = +((Math.max(eq / 100, 0.01) ** (252 / nDays) - 1) * 100).toFixed(2);
    const rfDaily = rfAnnualPct / 252;
    const ex = blendedDaily.map((r) => r - rfDaily);
    const meanEx = ex.reduce((x, y) => x + y, 0) / nDays;
    const denom = nDays > 1 ? nDays - 1 : 1;
    const stdEx = Math.sqrt(ex.reduce((x, y) => x + (y - meanEx) ** 2, 0) / denom);
    const sharpe = stdEx > 1e-9 ? +((meanEx / stdEx) * Math.sqrt(252)).toFixed(2) : 0;
    const calmar = maxDd < -0.1 ? +(cagr / Math.abs(maxDd)).toFixed(2) : (cagr > 0 ? 9.99 : 0);
    return { totalRet, cagr, maxDd: +maxDd.toFixed(2), sharpe, calmar, maxUnderwaterDays: maxUw, portCurve, benchCurve, blendedDaily };
  }

  function renderPortfolio() {
    const a = state.trackA;
    const p = state.portfolioData || a?.portfolio;
    if (!a?.strategies?.length || !p?.dates?.length) return;

    const modeRetsMap = (p.strategy_daily_rets_by_mode && p.strategy_daily_rets_by_mode[state.sizingMode]) || p.strategy_daily_rets || {};
    const corrMatrix = (p.correlation_matrix_by_mode && p.correlation_matrix_by_mode[state.sizingMode]) || p.correlation_matrix || null;
    const annualVolMap = (p.annual_vol_by_mode && p.annual_vol_by_mode[state.sizingMode]) || p.annual_vol || {};
    const sharpeMap = {};
    for (const s of a.strategies) {
      const base = getFixedBaselineHorizonRes(s, "T+5", state.sizingMode);
      const sv = base?.sharpe ?? base?.sharpe_est;
      sharpeMap[s.id] = (typeof sv === "number" && Number.isFinite(sv)) ? sv : -999;
    }

    const allocEl = document.getElementById("portAllocPills");
    if (allocEl) {
      const allocOpts = [
        { key: "equal", label: "等權重" },
        { key: "risk_parity", label: "⚖️ 靜態風險平價" },
        { key: "rp_rolling60", label: "🔄 滾動60日風險平價" },
        { key: "low_corr", label: "🧩 低相關精選包" },
      ];
      allocEl.innerHTML = allocOpts.map((o) => {
        const cls = state.portAllocMode === o.key
          ? "px-2.5 py-1 rounded-lg text-xs font-semibold bg-rose-600 text-white shadow-sm"
          : "px-2.5 py-1 rounded-lg text-xs font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white";
        return `<button type="button" data-palloc="${o.key}" class="${cls} transition">${o.label}</button>`;
      }).join("");
      allocEl.querySelectorAll("button[data-palloc]").forEach((btn) => btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-palloc");
        state.portAllocMode = mode;
        if (mode === "low_corr") {
          const packMatrix = corrMatrix || (() => {
            const m = {};
            for (const s1 of a.strategies) {
              m[s1.id] = {};
              for (const s2 of a.strategies) {
                m[s1.id][s2.id] = s1.id === s2.id ? 1.0 : pearsonCorr(modeRetsMap[s1.id] || [], modeRetsMap[s2.id] || []);
              }
            }
            return m;
          })();
          const picked = selectLowCorrPack(a.strategies, packMatrix, sharpeMap, { maxCorr: 0.35, minCount: 3, maxCount: 5 });
          state.portSelected = new Set(picked);
        }
        renderPortfolio();
      }));
    }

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

    const selectedIds = Array.from(state.portSelected).filter((id) => modeRetsMap[id]);
    const benchDaily = p.benchmark_daily_rets || [];
    const rfPct = a.config?.risk_free_rate_pct ?? 1.5;
    let displayWeights = {};
    let stats;
    let eqStats = null;
    if (state.portAllocMode === "rp_rolling60") {
      const rp60 = computeRolling60WeightsSeries(selectedIds, modeRetsMap, 60);
      displayWeights = rp60.latestWeights;
      stats = calcPortfolioStats(selectedIds, rp60.dailyWeights, modeRetsMap, benchDaily, rfPct);
      const eqW = computePortfolioWeights(selectedIds, modeRetsMap, "equal", annualVolMap);
      eqStats = calcPortfolioStats(selectedIds, eqW, modeRetsMap, benchDaily, rfPct);
    } else {
      const weightMode = state.portAllocMode === "risk_parity" ? "risk_parity" : "equal";
      displayWeights = computePortfolioWeights(selectedIds, modeRetsMap, weightMode, annualVolMap);
      stats = calcPortfolioStats(selectedIds, displayWeights, modeRetsMap, benchDaily, rfPct);
    }

    const eqMddDeltaPct = (eqStats && eqStats.maxDd < -0.1)
      ? +(((Math.abs(eqStats.maxDd) - Math.abs(stats.maxDd)) / Math.abs(eqStats.maxDd)) * 100).toFixed(1)
      : null;
    const eqSharpeDelta = eqStats ? +(stats.sharpe - eqStats.sharpe).toFixed(2) : null;

    const wBar = document.getElementById("portWeightsBar");
    if (wBar) {
      const modeLbl = state.portAllocMode === "rp_rolling60"
        ? "滾動60日風險平價（零前視，最新一日權重）"
        : (state.portAllocMode === "risk_parity" ? "靜態風險平價權重" : (state.portAllocMode === "low_corr" ? "低相關精選包（等權）" : "等權重配置"));
      const allNegSharpe = state.portAllocMode === "low_corr" && selectedIds.length > 0 && selectedIds.every((id) => Number(sharpeMap[id]) <= 0);
      const negWarn = allNegSharpe
        ? `<span class="px-2 py-0.5 rounded font-sans text-[11px] font-semibold bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">⚠️ 基準固定停損利 T+5 皆為負夏普，以下為低相關相對抗跌組合</span>`
        : "";
      const rpCompareChip = (state.portAllocMode === "rp_rolling60" && eqStats)
        ? `<span class="px-2 py-0.5 rounded font-sans text-[11px] font-semibold bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/30">vs 等權重：MDD ${eqMddDeltaPct !== null ? (eqMddDeltaPct >= 0 ? `降低 ${eqMddDeltaPct}%` : `加深 ${Math.abs(eqMddDeltaPct)}%`) : "—"}｜Sharpe ${eqSharpeDelta >= 0 ? `+${eqSharpeDelta.toFixed(2)}` : eqSharpeDelta.toFixed(2)}（等權 ${eqStats.sharpe.toFixed(2)}）</span>`
        : "";
      wBar.innerHTML = `<span class="text-slate-500 font-sans font-semibold mr-1">${modeLbl}：</span>` + selectedIds.map((id) => {
        const st = a.strategies.find((x) => x.id === id);
        const vol = annualVolMap[id] ?? calcAnnualVolPct(modeRetsMap[id] || []);
        const wPct = ((displayWeights[id] || 0) * 100).toFixed(1);
        return `<span class="px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700">${esc(st?.name || id)} <strong class="text-rose-500">${wPct}%</strong> <span class="text-slate-400">Vol ${Number(vol).toFixed(1)}%</span></span>`;
      }).join("") + rpCompareChip + negWarn;
    }

    const portSub = document.getElementById("portChartSubTitle");
    if (portSub) {
      portSub.textContent = state.portAllocMode === "rp_rolling60"
        ? "滾動 60 日風險平價（RP_rolling60，嚴格僅使用 t−60～t−1 波動倒數，前 60 日等權重熱身）"
        : (state.portAllocMode === "risk_parity"
          ? "靜態風險平價（年化波動率倒數）每日再平衡模擬"
          : (state.portAllocMode === "low_corr" ? "低相關精選包（相關 < 0.35 最高夏普 3～5 組）每日再平衡" : "等權重每日再平衡模擬"));
    }

    const avgSingleMdd = selectedIds.length
      ? +(selectedIds.reduce((s, id) => {
          const st = a.strategies.find((x) => x.id === id);
          return s + (getFixedBaselineHorizonRes(st, "T+5", state.sizingMode)?.mdd_pct || 0);
        }, 0) / selectedIds.length).toFixed(2)
      : 0;
    const mddReductionPct = avgSingleMdd < -0.1
      ? +(((Math.abs(avgSingleMdd) - Math.abs(stats.maxDd)) / Math.abs(avgSingleMdd)) * 100).toFixed(1)
      : 0;
    const benchFinal = stats.benchCurve[stats.benchCurve.length - 1] || 0;
    const mddSub = (state.portAllocMode === "rp_rolling60" && eqStats)
      ? `等權 MDD ${eqStats.maxDd}%（${eqMddDeltaPct !== null ? (eqMddDeltaPct >= 0 ? `降低 ${eqMddDeltaPct}%` : `加深 ${Math.abs(eqMddDeltaPct)}%`) : "—"}）`
      : "相較單一策略平均回撤";
    const sharpeSub = (state.portAllocMode === "rp_rolling60" && eqStats)
      ? `vs 等權 ${eqStats.sharpe.toFixed(2)}（${eqSharpeDelta >= 0 ? `+${eqSharpeDelta.toFixed(2)}` : eqSharpeDelta.toFixed(2)}）`
      : "Rf=1.5% 超額夏普";

    document.getElementById("portKpis").innerHTML = [
      { label: "混搭組合累計報酬", val: fmtPct(stats.totalRet), cls: twCls(stats.totalRet), sub: `CAGR ${fmtPct(stats.cagr)} · ${selectedIds.length} 組` },
      { label: "組合最大回撤 MDD", val: fmtPct(stats.maxDd, false), cls: "tw-down", sub: `單策略均 MDD ${avgSingleMdd}%` },
      { label: "分散化效益（MDD 降幅）", val: `${mddReductionPct > 0 ? "降低 " : ""}${mddReductionPct}%`, cls: mddReductionPct > 0 ? "tw-up" : "text-slate-700 dark:text-slate-200", sub: mddSub },
      { label: "組合年化 Sharpe", val: `${stats.sharpe}`, cls: stats.sharpe >= 1 ? "tw-up" : "text-slate-900 dark:text-white", sub: sharpeSub },
      { label: "組合 Calmar / 水下", val: `${stats.calmar}`, cls: stats.calmar >= 1 ? "tw-up" : "text-slate-900 dark:text-white", sub: `最長水下 ${stats.maxUnderwaterDays} 交易日` },
      { label: "對比基準超額報酬", val: fmtPct(stats.totalRet - benchFinal), cls: twCls(stats.totalRet - benchFinal), sub: `等權基準 ${fmtPct(benchFinal)}` },
    ].map((k) => `
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-3.5 shadow-sm">
        <div class="text-xs text-slate-500">${k.label}</div>
        <div class="mt-1 text-lg sm:text-xl font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="mt-1 text-[11px] text-slate-400">${k.sub}</div>
      </div>
    `).join("");

    const canvas = document.getElementById("portChart");
    if (canvas && typeof Chart !== "undefined") {
      const ql = getQlChartColors();
      const gridColor = ql.grid;
      const textColor = ql.text;
      if (state.portChart) state.portChart.destroy();
      state.portChart = new Chart(canvas.getContext("2d"), {
        type: "line",
        data: {
          labels: p.dates,
          datasets: [
            { label: "混搭組合 (%)", data: stats.portCurve, borderColor: ql.up, borderWidth: 2.2, pointRadius: 0, tension: 0.2 },
            { label: "全市場等權重基準 (%)", data: stats.benchCurve, borderColor: ql.bench, borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0, tension: 0.2 },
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
    const head = strats.map((s) => `<th class="p-1 text-[10px] font-medium text-center text-slate-500 whitespace-nowrap" title="${esc(s.name)}">${esc(s.name.slice(0, 4))}</th>`).join("");
    const body = strats.map((s1) => {
      const cells = strats.map((s2) => {
        const c = s1.id === s2.id
          ? 1.0
          : (corrMatrix?.[s1.id]?.[s2.id] ?? pearsonCorr(modeRetsMap[s1.id] || [], modeRetsMap[s2.id] || []));
        let bg = "bg-slate-100 dark:bg-slate-800 text-slate-500";
        if (s1.id === s2.id) bg = "bg-slate-200 dark:bg-slate-700 text-slate-400";
        else if (c >= 0.65) bg = "bg-rose-500/40 text-rose-800 dark:text-rose-200 font-bold";
        else if (c >= 0.30) bg = "bg-rose-500/15 text-rose-700 dark:text-rose-300";
        else bg = "bg-sky-500/20 text-sky-700 dark:text-sky-300 font-semibold";
        const tip = `${s1.name} × ${s2.name}：${Number(c).toFixed(2)}${s1.id !== s2.id && c < 0.3 ? "（低相關互補）" : ""}`;
        return `<td class="p-0.5"><div class="rounded py-1 px-0.5 text-center font-mono text-[10px] ${bg}" title="${esc(tip)}">${Number(c).toFixed(2)}</div></td>`;
      }).join("");
      return `<tr><td class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/70 dark:border-slate-800 p-1 pr-2 text-[11px] font-medium whitespace-nowrap text-slate-600 dark:text-slate-300">${esc(s1.name)}</td>${cells}</tr>`;
    }).join("");
    document.getElementById("corrMatrixWrap").innerHTML = `<table class="w-full border-collapse min-w-[860px]"><thead><tr><th class="sticky left-0 z-10 bg-white dark:bg-slate-900 border-r border-slate-200/70 dark:border-slate-800 p-1 text-[10px] text-left text-slate-400 whitespace-nowrap">策略</th>${head}</tr></thead><tbody>${body}</tbody></table>`;
  }

  /* ---------------- 分頁 4：自訂濾網即時沙盒（v5.1 多條件 AND 疊加） ---------------- */
  function decodeSandboxRows(sb) {
    if (!sb || !Array.isArray(sb.rows)) return [];
    if (Array.isArray(sb.dates) && Array.isArray(sb.stocks)) {
      const dates = sb.dates;
      const stocks = sb.stocks;
      const dateRegimes = Array.isArray(sb.date_regimes) ? sb.date_regimes : null;
      return sb.rows.map((r) => {
        const st = stocks[r[1]] || ["", ""];
        const flg = Number(r[9]) || 0;
        const rsRaw = r.length > 15 ? r[15] : null;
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
          smask: r.length > 14 ? (Number(r[14]) || 0) : 0,
          rs: (rsRaw !== null && rsRaw !== undefined && Number.isFinite(Number(rsRaw))) ? Number(rsRaw) : null,
          regime: dateRegimes ? (dateRegimes[r[0]] ?? null) : null,
        };
      });
    }
    return sb.rows.map((r) => {
      const rsRaw = r.length > 18 ? r[18] : null;
      return {
        dt: String(r[0] ?? ""),
        code: String(r[1] ?? ""),
        name: String(r[2] ?? ""),
        pct: Number(r[3]),
        vol: Number(r[4]),
        vr5: Number(r[5]),
        f: Number(r[6]),
        t: Number(r[7]),
        mb: Number(r[10]),
        dtRatio: Number(r[11]),
        aboveMa20: Number(r[9]) === 1,
        locked: Number(r[12]) === 1,
        r1: r[13],
        r3: r[14],
        r5: r[15],
        r10: r[16],
        smask: r.length > 17 ? (Number(r[17]) || 0) : 0,
        rs: (rsRaw !== null && rsRaw !== undefined && Number.isFinite(Number(rsRaw))) ? Number(rsRaw) : null,
        regime: null,
      };
    });
  }

  function filterSandboxRows(rows, criteria = {}, opts = {}) {
    const list = Array.isArray(rows) ? rows : [];
    const minF = typeof criteria.minF === "number" ? criteria.minF : -999999;
    const minT = typeof criteria.minT === "number" ? criteria.minT : -999999;
    const minVol = typeof criteria.minVol === "number" ? criteria.minVol : 0;
    const minVr5 = typeof criteria.minVr5 === "number" ? criteria.minVr5 : 0;
    const pctMin = typeof criteria.pctMin === "number" ? criteria.pctMin : -100;
    const pctMax = typeof criteria.pctMax === "number" ? criteria.pctMax : 100;
    const mbMax = typeof criteria.mbMax === "number" ? criteria.mbMax : 999999999;
    const dtMax = typeof criteria.dtMax === "number" ? criteria.dtMax : 100;
    const minRs = typeof criteria.minRs === "number" ? criteria.minRs : 0;
    const aboveMa20 = Boolean(criteria.aboveMa20);
    const noEtf = Boolean(criteria.noEtf);
    const nonBearOnly = Boolean(criteria.nonBearOnly);
    const hKey = ({ r1: "r1", r3: "r3", r5: "r5", r10: "r10" })[criteria.horizonKey] || "r5";

    const roundCostStock = typeof opts.roundCostStock === "number" ? opts.roundCostStock : 0.7798;
    const roundCostEtf = typeof opts.roundCostEtf === "number" ? opts.roundCostEtf : 0.5798;
    const strategyIds = Array.isArray(opts.strategyIds) ? opts.strategyIds : [];
    const strategyNameMap = opts.strategyNameMap || {};
    const selectedIds = Array.isArray(criteria.selectedStrategyIds)
      ? criteria.selectedStrategyIds
      : Array.from(criteria.selectedStrategyIds || []);

    const hasStratTags = strategyIds.length > 0;
    const hasRsData = list.some((r) => typeof r.rs === "number" && r.rs > 0);
    const hasRegimeData = typeof opts.hasRegimeData === "boolean"
      ? opts.hasRegimeData
      : list.some((r) => r.regime !== null && r.regime !== undefined && r.regime !== "");

    let requiredMask = 0;
    const degradedNotes = [];
    if (selectedIds.length > 0) {
      if (hasStratTags) {
        for (const sid of selectedIds) {
          const idx = strategyIds.indexOf(sid);
          if (idx >= 0 && idx < 31) {
            requiredMask |= (1 << idx);
          }
        }
      } else {
        degradedNotes.push("目前股池為舊版格式，尚未內建策略標籤，已暫時忽略策略交集條件");
      }
    }
    if (nonBearOnly && !hasRegimeData) {
      degradedNotes.push("目前股池尚未內建每日多空環境，已暫時忽略非空頭濾網");
    }
    if (minRs > 0 && !hasRsData) {
      degradedNotes.push("目前股池尚未內建 RS 評級欄位，已暫時忽略 RS 門檻");
    }

    const matched = [];
    let missedLocked = 0;
    for (const r of list) {
      if (noEtf && r.code.startsWith("00")) continue;
      if (r.f < minF || r.t < minT || r.vol < minVol || r.vr5 < minVr5) continue;
      if (r.pct < pctMin || r.pct > pctMax) continue;
      if (r.mb > mbMax || r.dtRatio > dtMax) continue;
      if (aboveMa20 && !r.aboveMa20) continue;
      if (minRs > 0 && hasRsData && (r.rs === null || r.rs < minRs)) continue;
      if (nonBearOnly && hasRegimeData && r.regime === "空頭") continue;
      if (requiredMask > 0 && ((r.smask & requiredMask) !== requiredMask)) continue;
      if (r.locked) { missedLocked += 1; continue; }
      const rawRet = r[hKey];
      if (rawRet === null || rawRet === undefined) continue;
      const cost = r.code.startsWith("00") ? roundCostEtf : roundCostStock;
      matched.push({
        dt: r.dt, code: r.code, name: r.name, pct: r.pct, vol: r.vol,
        f: r.f, t: r.t, mb: r.mb, rs: r.rs, regime: r.regime,
        netRet: +(Number(rawRet) - cost).toFixed(2),
      });
    }

    const summaryTags = [];
    if (selectedIds.length > 0 && hasStratTags) {
      summaryTags.push(`策略AND(${selectedIds.map((id) => strategyNameMap[id] || id).join(" ∩ ")})`);
    }
    if (nonBearOnly && hasRegimeData) summaryTags.push("非空頭環境");
    if (minRs > 0 && hasRsData) summaryTags.push(`RS≥${minRs}`);
    if (minF > -999999) summaryTags.push(`外資≥${minF}張`);
    if (minT > -999999) summaryTags.push(`投信≥${minT}張`);
    if (minVol > 0) summaryTags.push(`量≥${minVol}張`);
    if (minVr5 > 0) summaryTags.push(`量比≥${minVr5}`);
    if (pctMin > -100 || pctMax < 100) summaryTags.push(`漲幅${pctMin}%~${pctMax}%`);
    if (mbMax < 99999) summaryTags.push(`融資≤${mbMax}張`);
    if (dtMax < 100) summaryTags.push(`當沖≤${dtMax}%`);
    if (aboveMa20) summaryTags.push("站上20MA");
    if (noEtf) summaryTags.push("排除ETF");

    const summaryText = summaryTags.length
      ? `命中 ${matched.length.toLocaleString()} / ${list.length.toLocaleString()} 筆｜AND 條件：${summaryTags.join(" ＋ ")}`
      : `命中 ${matched.length.toLocaleString()} / ${list.length.toLocaleString()} 筆｜未套用額外門檻（全股池）`;

    return {
      matched,
      missedLocked,
      totalPool: list.length,
      summaryTags,
      summaryText,
      degradedNotes,
    };
  }

  function renderSandboxStrategyPills() {
    const wrap = document.getElementById("sbStrategyPills");
    if (!wrap) return;
    const strats = state.trackA?.strategies || [];
    const sbIds = Array.isArray(state.sandbox?.strategy_ids) ? state.sandbox.strategy_ids : null;
    if (!strats.length) {
      wrap.innerHTML = `<span class="text-[11px] text-slate-400">載入策略清單中...</span>`;
      return;
    }
    if (state.sandboxLoaded && !sbIds) {
      wrap.innerHTML = `<span class="text-[11px] text-amber-600 dark:text-amber-400">目前股池為舊版格式（未含策略位元遮罩），待下次 v5.7 回測重算後啟用多策略交集疊加；仍可使用下方價量／籌碼條件。</span>`;
      return;
    }
    const selectable = sbIds
      ? strats.filter((s) => sbIds.includes(s.id))
      : strats;
    wrap.innerHTML = selectable.map((s) => {
      const active = state.sandboxSelectedStrategies.has(s.id);
      const cls = active
        ? "px-2.5 py-1 rounded-full text-[11px] font-semibold bg-rose-600 text-white shadow-sm"
        : "px-2.5 py-1 rounded-full text-[11px] font-medium bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-rose-400";
      return `<button type="button" data-sbsid="${esc(s.id)}" class="${cls} transition">${esc(s.name)}</button>`;
    }).join("");
    wrap.querySelectorAll("button[data-sbsid]").forEach((btn) => btn.addEventListener("click", () => {
      const sid = btn.getAttribute("data-sbsid");
      if (state.sandboxSelectedStrategies.has(sid)) state.sandboxSelectedStrategies.delete(sid);
      else state.sandboxSelectedStrategies.add(sid);
      renderSandboxStrategyPills();
      runSandbox();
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
      const modeTag = Array.isArray(sb.strategy_ids) ? `｜支援 ${sb.strategy_ids.length} 策略交集` : "";
      metaEl.textContent = `真實涵蓋區間：${rng}（共 ${tDays} 個交易日｜總訊號池 ${totSig.toLocaleString()} 筆${modeTag}）`;
    }

    const criteria = {
      minF: parseOptionalNum(document.getElementById("sbForeign").value, -999999),
      minT: parseOptionalNum(document.getElementById("sbTrust").value, -999999),
      minVol: parseOptionalNum(document.getElementById("sbVol").value, 0),
      minVr5: parseOptionalNum(document.getElementById("sbVr5").value, 0),
      pctMin: parseOptionalNum(document.getElementById("sbPctMin").value, -100),
      pctMax: parseOptionalNum(document.getElementById("sbPctMax").value, 100),
      mbMax: parseOptionalNum(document.getElementById("sbMbMax").value, 999999999),
      dtMax: parseOptionalNum(document.getElementById("sbDtMax").value, 100),
      minRs: parseOptionalNum(document.getElementById("sbRsMin")?.value, 0),
      horizonKey: document.getElementById("sbHorizon").value,
      aboveMa20: document.getElementById("sbAboveMa20").checked,
      noEtf: document.getElementById("sbNoEtf").checked,
      nonBearOnly: Boolean(document.getElementById("sbNonBearOnly")?.checked),
      selectedStrategyIds: Array.from(state.sandboxSelectedStrategies),
    };

    const roundCostStock = 0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.3;
    const roundCostEtf = 0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.1;
    const strategyNameMap = {};
    for (const s of (state.trackA?.strategies || [])) strategyNameMap[s.id] = s.name;

    const { matched, missedLocked, totalPool, summaryTags, degradedNotes } = filterSandboxRows(rows, criteria, {
      strategyIds: Array.isArray(sb.strategy_ids) ? sb.strategy_ids : [],
      strategyNameMap,
      roundCostStock,
      roundCostEtf,
      hasRegimeData: Array.isArray(sb.date_regimes) && sb.date_regimes.length > 0,
    });

    const sumEl = document.getElementById("sandboxFilterSummary");
    if (sumEl) {
      const tagsHtml = summaryTags.length
        ? summaryTags.map((tg) => `<span class="px-2 py-0.5 rounded-full text-[11px] font-medium bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700">${esc(tg)}</span>`).join(" ")
        : `<span class="text-slate-400">無額外條件（全股池）</span>`;
      const warnHtml = degradedNotes.length
        ? `<div class="mt-1.5 text-[11px] text-amber-600 dark:text-amber-400">※ ${degradedNotes.map(esc).join("；")}</div>`
        : "";
      sumEl.innerHTML = `<div class="flex flex-wrap items-center gap-1.5"><span class="font-bold text-slate-800 dark:text-slate-100 mr-1">命中 <span class="font-mono text-rose-500">${matched.length.toLocaleString()}</span> / ${totalPool.toLocaleString()} 筆</span>${tagsHtml}</div>${warnHtml}`;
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
    `).join("") : `<tr><td colspan="8" class="py-6 text-center text-slate-400">此條件過嚴，請按「一鍵放寬門檻」或取消部分條件後再試</td></tr>`;
  }

  /* ---------------- 分頁 5：軌道 B 分點 DNA 與集保（v5.0） ---------------- */
  function sortBrokers(list, sortBy = "t5_alpha") {
    const arr = Array.isArray(list) ? list.slice() : [];
    const pickVal = (x) => {
      if (sortBy === "t5_alpha") return x.t5_alpha_pct ?? x.alpha_pct;
      if (sortBy === "t5_ret") return x.t5_avg_ret;
      return x.buy_events;
    };
    arr.sort((a, b) => {
      const va = pickVal(a);
      const vb = pickVal(b);
      const ha = typeof va === "number" && Number.isFinite(va);
      const hb = typeof vb === "number" && Number.isFinite(vb);
      if (ha && hb) return vb - va;
      if (ha) return -1;
      if (hb) return 1;
      return (b.buy_events || 0) - (a.buy_events || 0);
    });
    return arr;
  }

  function renderDerivativesEnv() {
    const box = document.getElementById("derivativesEnvBox");
    if (!box) return;
    const env = state.trackB?.derivatives_env;
    const latest = env?.latest;
    if (!env || !latest) {
      box.innerHTML = `
        <div>
          <h3 class="text-sm font-bold">大盤衍生品籌碼環境（近 20 日趨勢）</h3>
          <p class="text-xs text-slate-500 dark:text-slate-400 mt-1">待下一次軌道 B 同步主站冷備份 v7.6 進階欄位後自動呈現台指外資未平倉、小台／微台散戶多空比與十大特定法人淨額。</p>
        </div>`;
      return;
    }
    const trend = Array.isArray(env.trend_20d) ? env.trend_20d.slice(-6).reverse() : [];
    const fmtNum = (v, unit = "") => (typeof v === "number" && Number.isFinite(v)) ? `${v > 0 ? "+" : ""}${Math.round(v).toLocaleString()}${unit}` : "—";
    const fmtPlain = (v, dec = 0) => (typeof v === "number" && Number.isFinite(v)) ? v.toLocaleString(undefined, { maximumFractionDigits: dec }) : "—";
    box.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold">大盤衍生品籌碼環境摘要（近 20 日趨勢）</h3>
          <p class="text-[11px] text-slate-500 dark:text-slate-400">已覆蓋 ${env.days_count ?? 0} / ${env.archive_days_count ?? 0} 個冷備份交易日（最新：${esc(latest.date || "—")}）</p>
        </div>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono">
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2 border border-slate-200/70 dark:border-slate-800">
          <div class="text-[10px] text-slate-400">加權 / 櫃買</div>
          <div class="font-bold">${fmtPlain(latest.taiex)}</div>
          <div class="text-[10px] text-slate-400">OTC ${fmtPlain(latest.otc, 1)}</div>
        </div>
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2 border border-slate-200/70 dark:border-slate-800">
          <div class="text-[10px] text-slate-400">外資台指淨 OI</div>
          <div class="font-bold ${twCls(latest.txForeignOiNet)}">${fmtNum(latest.txForeignOiNet, "口")}</div>
        </div>
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2 border border-slate-200/70 dark:border-slate-800">
          <div class="text-[10px] text-slate-400">小台 / 微台散戶比</div>
          <div class="font-bold ${twCls(latest.mtxRetailRatio)}">${fmtPct(latest.mtxRetailRatio)}</div>
          <div class="text-[10px] ${twCls(latest.tmfRetailRatio)}">微台 ${fmtPct(latest.tmfRetailRatio)}</div>
        </div>
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2 border border-slate-200/70 dark:border-slate-800">
          <div class="text-[10px] text-slate-400">十大特法近月淨額</div>
          <div class="font-bold ${twCls(latest.top10SpecNearNet)}">${fmtNum(latest.top10SpecNearNet, "口")}</div>
        </div>
      </div>
      ${trend.length ? `<div class="overflow-x-auto scroll-thin"><table class="w-full text-[11px] font-mono text-left border-collapse"><thead><tr class="text-slate-400 border-b border-slate-200 dark:border-slate-800"><th class="py-1">日期</th><th class="py-1 text-right">外資OI</th><th class="py-1 text-right">小台散戶比</th><th class="py-1 text-right">微台散戶比</th><th class="py-1 text-right">十大特法</th></tr></thead><tbody class="divide-y divide-slate-100 dark:divide-slate-800/60">${trend.map((r) => `<tr><td class="py-1 text-slate-500">${esc(r.date)}</td><td class="py-1 text-right ${twCls(r.txForeignOiNet)}">${fmtNum(r.txForeignOiNet)}</td><td class="py-1 text-right ${twCls(r.mtxRetailRatio)}">${fmtPct(r.mtxRetailRatio)}</td><td class="py-1 text-right ${twCls(r.tmfRetailRatio)}">${fmtPct(r.tmfRetailRatio)}</td><td class="py-1 text-right ${twCls(r.top10SpecNearNet)}">${fmtNum(r.top10SpecNearNet)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    `;
  }

  function renderSblTracker() {
    const box = document.getElementById("sblTrackerBox");
    if (!box) return;
    const sbl = state.trackB?.sbl_tracker;
    const fin = state.trackB?.financial_snapshot;
    if (!sbl) {
      box.innerHTML = `
        <div>
          <h3 class="text-sm font-bold">借券＆季財報追蹤累積進度（SBL / Financials）</h3>
          <p class="text-xs text-slate-500 dark:text-slate-400 mt-1">每日單次唯讀擷取主站借券餘額與 v7.8 季財報 6 欄快照累積中（+0 額外外部請求）。</p>
        </div>`;
      return;
    }
    const target = sbl.unlock_target_days || 20;
    const pct = Math.min(100, Math.round(((sbl.days_count || 0) / target) * 100));
    const incTop = (sbl.top_sbl_increase || []).slice(0, 4);
    const covTop = (sbl.top_sbl_cover || []).slice(0, 4);
    const finCov = Number(fin?.covered_stocks ?? sbl.fin_covered_stocks ?? 0);
    const finPeriod = fin?.latest_period ?? sbl.fin_latest_period ?? null;
    const finDays = Number(fin?.days_count ?? sbl.fin_days_count ?? 0);
    const fin3Up = Number(fin?.three_rates_up_count ?? sbl.three_rates_up_count ?? 0);
    const finBanner = finCov > 0
      ? `v7.8 季財報 6 欄已覆蓋 <strong>${finCov.toLocaleString()}</strong> 檔（期別 <code>${esc(finPeriod || "—")}</code>｜三率三升 <strong>${fin3Up.toLocaleString()}</strong> 檔｜累積 ${finDays} 天）`
      : `v7.8 季財報 6 欄承接就緒（待主站 21:30 排程寫入後自動累積，缺欄優雅降級為 null）`;
    box.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold">借券＆季財報追蹤累積進度（SBL / v7.8 Financials）</h3>
          <p class="text-[11px] text-slate-500 dark:text-slate-400">借券已累積 <strong>${sbl.days_count || 0} / ${target}</strong> 天（總樣本 ${(sbl.total_samples || 0).toLocaleString()} 筆${sbl.latest_date ? `｜最新 ${esc(sbl.latest_date)} 共 ${sbl.latest_stocks_count || 0} 檔` : ""}）</p>
        </div>
        <span class="px-2 py-0.5 rounded-full text-[11px] font-semibold ${sbl.ready ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300" : "bg-amber-500/15 text-amber-600 dark:text-amber-300"}">${sbl.ready ? "樣本達標" : "誠實累積中"}</span>
      </div>
      <div class="w-full h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden"><div class="h-full rounded-full bg-sky-500" style="width:${pct}%"></div></div>
      <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 border border-slate-200/70 dark:border-slate-800 px-2.5 py-1.5 text-[11px] text-slate-600 dark:text-slate-300">${finBanner}</div>
      ${(incTop.length || covTop.length) ? `<div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] font-mono">
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2 border border-slate-200/70 dark:border-slate-800"><div class="font-sans font-semibold text-emerald-600 dark:text-emerald-400 mb-1">單日借券大增（偏空籌碼）</div>${incTop.length ? incTop.map((x) => `<div class="flex justify-between gap-1 items-center"><span class="min-w-0">${esc(x.code)} ${esc(x.name)}${renderFundamentalBadgeHtml(x.code)}</span><strong class="tw-down shrink-0">+${Number(x.sbl_chg).toLocaleString()}</strong></div>`).join("") : "<div class='text-slate-400'>無資料</div>"}</div>
        <div class="rounded-lg bg-slate-50 dark:bg-slate-950/60 p-2 border border-slate-200/70 dark:border-slate-800"><div class="font-sans font-semibold text-rose-600 dark:text-rose-400 mb-1">單日借券大減（回補訊號）</div>${covTop.length ? covTop.map((x) => `<div class="flex justify-between gap-1 items-center"><span class="min-w-0">${esc(x.code)} ${esc(x.name)}${renderFundamentalBadgeHtml(x.code)}</span><strong class="tw-up shrink-0">${Number(x.sbl_chg).toLocaleString()}</strong></div>`).join("") : "<div class='text-slate-400'>無資料</div>"}</div>
      </div>` : `<div class="text-xs text-slate-400">尚未擷取到借券快照（主站連線恢復後將於每日盤後自動累積）。</div>`}
    `;
  }

  function renderSectorAttributionHtml(sa) {
    const sectors = Array.isArray(sa?.sectors) ? sa.sectors : [];
    const evalDays = Number(sa?.days_evaluated ?? 0);
    const verDays = Number(sa?.verifiable_t5_days ?? 0);
    const covDays = Number(sa?.sector_coverage_days ?? 0);
    const totEv = Number(sa?.total_events ?? 0);
    const totSamples = Number(sa?.total_t5_samples ?? 0);
    const rng = (Array.isArray(sa?.date_range) && sa.date_range.length === 2) ? `${sa.date_range[0]} ～ ${sa.date_range[1]}` : "—";
    if (!sa || !sectors.length) {
      return `
        <div>
          <h2 class="text-sm sm:text-base font-bold">近月產業族群籌碼歸因（Sector Attribution）</h2>
          <p class="text-xs text-slate-500 dark:text-slate-400 mt-1">待下一次軌道 B 同步含 <code>sector</code> 欄位之冷備份後，自動彙整各產業 VIP／法人買超事件之 T+5 報酬、勝率與超額 Alpha。</p>
        </div>`;
    }
    const showList = sectors.slice(0, 15);
    const rowsHtml = showList.map((row) => {
      const nT5 = Number(row.t5_samples || 0);
      const isLow = Boolean(row.low_sample || nT5 < 10);
      const warnTag = isLow
        ? ` <span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-500/20 text-amber-700 dark:text-amber-300 whitespace-nowrap">⚠️ 小樣本 &lt;10</span>`
        : "";
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
          <td class="py-2 px-2 font-semibold whitespace-nowrap">${esc(row.sector)}${warnTag}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(row.events || 0).toLocaleString()} <span class="text-slate-400 text-[11px]">/ ${nT5}</span></td>
          <td class="py-2 px-2 font-mono font-bold text-right ${twCls(row.t5_avg_ret)}">${fmtPct(row.t5_avg_ret)}</td>
          <td class="py-2 px-2 font-mono text-right ${(row.t5_win_rate || 0) >= 50 ? "tw-up" : "tw-down"}">${fmtRate(row.t5_win_rate)}</td>
          <td class="py-2 px-2 font-mono font-bold text-right ${twCls(row.t5_alpha_pct)}">${fmtPct(row.t5_alpha_pct)}</td>
        </tr>
      `;
    }).join("");
    return `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-sm sm:text-base font-bold">近月產業族群籌碼歸因（Sector Attribution，排除 ETF）</h2>
          <p class="text-[11px] text-slate-500 dark:text-slate-400">區間 ${esc(rng)}｜評估 <strong>${evalDays}</strong> 天（含產業標籤 ${covDays} 天｜可驗證 T+5 共 <strong>${verDays}</strong> 天）｜總事件 <strong>${totEv.toLocaleString()}</strong> 筆 / T+5 樣本 <strong>${totSamples.toLocaleString()}</strong> 筆（&lt; 10 筆標記小樣本警示）</p>
        </div>
      </div>
      <div class="overflow-x-auto scroll-thin">
        <table class="w-full text-xs sm:text-sm text-left border-collapse min-w-[540px]">
          <thead>
            <tr class="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400">
              <th class="py-2 px-2">產業族群</th>
              <th class="py-2 px-2 text-right">買超事件 / T+5樣本</th>
              <th class="py-2 px-2 text-right">T+5 平均報酬</th>
              <th class="py-2 px-2 text-right">T+5 勝率</th>
              <th class="py-2 px-2 text-right">T+5 超額 Alpha</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800/70">${rowsHtml}</tbody>
        </table>
      </div>
    `;
  }

  function renderSectorAttribution() {
    const box = document.getElementById("sectorAttributionBox");
    if (!box) return;
    box.innerHTML = renderSectorAttributionHtml(state.trackB?.sector_attribution);
  }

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
            目前追蹤 <strong>${brCount}</strong> 家 VIP 分點，已累計 <strong>${b.days_count}</strong> 個交易日（${esc(rng)}）${breakdown}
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

    renderDerivativesEnv();
    renderSblTracker();
    renderLimitUpBrokerCompare();
    renderBrokerTierSummary();
    renderBrokerSortPills();
    renderBrokerTierPills();
    renderBrokerRolePills();
    renderBrokerTable();
    renderSectorAttribution();
    renderTdcc();
    renderCobuyAndEvents();
  }

  const BROKER_TIER_META = {
    pure_daytrade: {
      key: "pure_daytrade",
      shortLabel: "純隔日沖",
      label: "純隔日沖",
      desc: "經典 14 家隔日沖分點（排除總公司 ETF／權證避險雜訊）",
      badgeCls: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30",
      activeBtnCls: "bg-emerald-600 text-white shadow-sm",
      cardRingCls: "border-emerald-500/70 ring-1 ring-emerald-500/30",
    },
    hq_hedging: {
      key: "hq_hedging",
      shortLabel: "總公司避險",
      label: "總公司避險單",
      desc: "5 家券商總公司帳戶（常混入權證／ETF 造市與避險單）",
      badgeCls: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30",
      activeBtnCls: "bg-amber-600 text-white shadow-sm",
      cardRingCls: "border-amber-500/70 ring-1 ring-amber-500/30",
    },
    swing_inst: {
      key: "swing_inst",
      shortLabel: "波段外資",
      label: "波段外資主力",
      desc: "5 家外資券商 ＋ 3 家波段型代表分點（凱基信義／三多／富邦新店）",
      badgeCls: "bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30",
      activeBtnCls: "bg-rose-600 text-white shadow-sm",
      cardRingCls: "border-rose-500/70 ring-1 ring-rose-500/30",
    },
  };
  const BROKER_TIER_ORDER = ["pure_daytrade", "hq_hedging", "swing_inst"];
  const PURE_DAYTRADE_SET = new Set([
    "凱基台北", "凱基松山", "凱基市政", "凱基站前", "凱基永和", "凱基城中",
    "元大土城永寧", "富邦建國", "國票安和", "國票敦北法人",
    "永豐金敦北", "群益金鼎大安", "統一台中", "統一城中",
  ]);
  const HQ_HEDGING_SET = new Set(["凱基", "元大", "富邦", "統一", "群益金鼎"]);
  const SWING_INST_SET = new Set([
    "美林", "大摩摩根士丹利", "小摩摩根大通", "高盛", "瑞銀",
    "凱基信義", "富邦新店", "凱基三多",
  ]);

  function inferBrokerTier(br) {
    if (br?.broker_tier && BROKER_TIER_META[br.broker_tier]) {
      return {
        key: br.broker_tier,
        zh: br.broker_tier_zh || BROKER_TIER_META[br.broker_tier].label,
      };
    }
    const norm = String(br?.name || "")
      .replace(/（示範）|\(示範\)/g, "")
      .replace(/[\s\-－—–_]+/g, "")
      .trim();
    let key = "pure_daytrade";
    if (HQ_HEDGING_SET.has(norm)) key = "hq_hedging";
    else if (PURE_DAYTRADE_SET.has(norm)) key = "pure_daytrade";
    else if (SWING_INST_SET.has(norm)) key = "swing_inst";
    else if (br?.role === "外資券商" || br?.role === "波段型分點") key = "swing_inst";
    return { key, zh: BROKER_TIER_META[key].label };
  }

  function computeBrokerTierSummaryFallback(list) {
    const arr = Array.isArray(list) ? list : [];
    const wAvg = (rows, valKey, wKey, dec = 2) => {
      let num = 0;
      let den = 0;
      rows.forEach((r) => {
        const v = r?.[valKey];
        const w = Number(r?.[wKey] || 0);
        if (typeof v === "number" && Number.isFinite(v) && w > 0) {
          num += v * w;
          den += w;
        }
      });
      return den > 0 ? +(num / den).toFixed(dec) : null;
    };
    const out = {};
    BROKER_TIER_ORDER.forEach((tk) => {
      const grp = arr.filter((x) => inferBrokerTier(x).key === tk);
      out[tk] = {
        broker_tier: tk,
        broker_tier_zh: BROKER_TIER_META[tk].label,
        broker_count: grp.length,
        buy_events: grp.reduce((acc, x) => acc + Number(x.buy_events || 0), 0),
        t1_samples: grp.reduce((acc, x) => acc + Number(x.t1_samples || 0), 0),
        t5_samples: grp.reduce((acc, x) => acc + Number(x.t5_samples || 0), 0),
        t1_avg_ret: wAvg(grp, "t1_avg_ret", "t1_samples", 2),
        t5_avg_ret: wAvg(grp, "t5_avg_ret", "t5_samples", 2),
        t5_alpha_pct: wAvg(grp, "t5_alpha_pct", "t5_samples", 2),
        t5_win_rate: wAvg(grp, "t5_win_rate", "t5_samples", 1),
        beat_market_rate: wAvg(grp, "beat_market_rate", "t5_samples", 1),
        reverse_dump_pct: wAvg(grp, "reverse_dump_pct", "t1_samples", 1),
      };
    });
    return out;
  }

  function filterBrokersList(list, opts = {}) {
    const arr = Array.isArray(list) ? list : [];
    const tierF = opts.tierFilter || "all";
    const roleF = opts.roleFilter || "全部";
    const q = String(opts.query || "").trim().toLowerCase();
    return arr.filter((x) => {
      const tier = inferBrokerTier(x);
      if (tierF !== "all" && tier.key !== tierF) return false;
      if (roleF !== "全部" && x.role !== roleF) return false;
      if (q && !`${x.name} ${x.role} ${tier.zh} ${x.grade_label || ""} ${x.hq || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }

  function renderBrokerTierPillsHtml(list, activeTier = "all", tierSummary = null) {
    const arr = Array.isArray(list) ? list : [];
    const counts = { all: arr.length, pure_daytrade: 0, hq_hedging: 0, swing_inst: 0 };
    arr.forEach((x) => {
      const k = inferBrokerTier(x).key;
      if (k in counts) counts[k] += 1;
    });
    const opts = [
      { key: "all", label: "全部", cnt: counts.all, activeCls: "bg-slate-900 dark:bg-white text-white dark:text-slate-900 shadow-sm" },
      ...BROKER_TIER_ORDER.map((tk) => ({
        key: tk,
        label: BROKER_TIER_META[tk].shortLabel,
        cnt: counts[tk] || Number(tierSummary?.[tk]?.broker_count || 0),
        activeCls: BROKER_TIER_META[tk].activeBtnCls,
      })),
    ];
    return opts.map((o) => {
      const active = activeTier === o.key;
      const cls = active
        ? `min-h-[32px] px-3 py-1 rounded-full text-xs font-semibold ${o.activeCls}`
        : "min-h-[32px] px-3 py-1 rounded-full text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
      return `<button type="button" data-btier="${esc(o.key)}" aria-pressed="${active ? "true" : "false"}" class="${cls} transition">${esc(o.label)} <span class="opacity-80 font-mono">(${o.cnt})</span></button>`;
    }).join("");
  }

  function renderBrokerTierSummaryHtml(tierSummary, activeTier = "all") {
    const ts = tierSummary || {};
    return BROKER_TIER_ORDER.map((tk) => {
      const meta = BROKER_TIER_META[tk];
      const row = ts[tk] || {};
      const active = activeTier === tk;
      const samples = Number(row.t1_samples ?? 0);
      const t5Samples = Number(row.t5_samples ?? 0);
      const brCnt = Number(row.broker_count ?? 0);
      const dumpPct = row.reverse_dump_pct;
      const ring = active ? meta.cardRingCls : "border-slate-200/80 dark:border-slate-800";
      return `
        <div class="rounded-xl border ${ring} bg-slate-50/70 dark:bg-slate-950/50 p-3 space-y-2 transition">
          <div class="flex items-start justify-between gap-2">
            <div>
              <span class="px-2 py-0.5 rounded-full text-[11px] font-bold ${meta.badgeCls}">${esc(row.broker_tier_zh || meta.label)}</span>
              <div class="text-[11px] text-slate-500 dark:text-slate-400 mt-1 leading-snug">${esc(meta.desc)}</div>
            </div>
            <button type="button" data-btier-card="${esc(tk)}" aria-pressed="${active ? "true" : "false"}"
                    class="shrink-0 min-h-[28px] px-2 py-0.5 rounded-lg text-[11px] font-semibold border transition ${active ? meta.activeBtnCls + " border-transparent" : "border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"}">
              ${active ? "顯示全部" : "篩選此組"}
            </button>
          </div>
          <div class="text-[11px] font-mono text-slate-500 dark:text-slate-400">
            分點 <strong>${brCnt}</strong> 家 · T+1 樣本 <strong>${samples.toLocaleString()}</strong> / T+5 <strong>${t5Samples.toLocaleString()}</strong>
          </div>
          <div class="grid grid-cols-3 gap-1.5 text-[11px] font-mono">
            <div class="rounded-lg bg-white dark:bg-slate-900 px-2 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+1 均報</div>
              <div class="font-bold ${twCls(row.t1_avg_ret)}">${fmtPct(row.t1_avg_ret)}</div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 px-2 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+5 均報</div>
              <div class="font-bold ${twCls(row.t5_avg_ret)}">${fmtPct(row.t5_avg_ret)}</div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 px-2 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+5 Alpha</div>
              <div class="font-bold ${twCls(row.t5_alpha_pct)}">${fmtPct(row.t5_alpha_pct)}</div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 px-2 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+5 勝率</div>
              <div class="font-bold ${(Number(row.t5_win_rate || 0) >= 50) ? "tw-up" : "tw-down"}">${fmtRate(row.t5_win_rate)}</div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 px-2 py-1.5 border border-slate-200/60 dark:border-slate-800 col-span-2">
              <div class="text-[10px] text-slate-400">隔日反手倒貨率</div>
              <div class="font-bold ${(typeof dumpPct === "number" && dumpPct >= 55) ? "text-amber-600 dark:text-amber-400" : "text-slate-700 dark:text-slate-200"}">${fmtRate(dumpPct)}</div>
            </div>
          </div>
        </div>
      `;
    }).join("");
  }

  function applyBrokerTierFilter(nextTier) {
    state.brokerTierFilter = nextTier;
    state.brokerRoleFilter = "全部";
    renderBrokerTierSummary();
    renderBrokerTierPills();
    renderBrokerRolePills();
    renderBrokerTable();
  }

  function renderBrokerTierSummary() {
    const b = state.trackB;
    const box = document.getElementById("brokerTierSummaryBox");
    if (!box || !b) return;
    const rawList = (state.excludeEtf && b.brokers_no_etf) ? b.brokers_no_etf : (b.brokers || []);
    const ts = state.excludeEtf
      ? (b.tier_summary || computeBrokerTierSummaryFallback(rawList))
      : (b.tier_summary_all || b.tier_summary || computeBrokerTierSummaryFallback(rawList));
    box.innerHTML = renderBrokerTierSummaryHtml(ts, state.brokerTierFilter);
    box.querySelectorAll("button[data-btier-card]").forEach((btn) => btn.addEventListener("click", () => {
      const tk = btn.getAttribute("data-btier-card") || "all";
      applyBrokerTierFilter(state.brokerTierFilter === tk ? "all" : tk);
    }));
  }

  function renderBrokerTierPills() {
    const b = state.trackB;
    const wrap = document.getElementById("brokerTierPills");
    if (!wrap || !b) return;
    const rawList = (state.excludeEtf && b.brokers_no_etf) ? b.brokers_no_etf : (b.brokers || []);
    const ts = state.excludeEtf ? b.tier_summary : (b.tier_summary_all || b.tier_summary);
    wrap.innerHTML = renderBrokerTierPillsHtml(rawList, state.brokerTierFilter, ts);
    wrap.querySelectorAll("button[data-btier]").forEach((btn) => btn.addEventListener("click", () => {
      applyBrokerTierFilter(btn.getAttribute("data-btier") || "all");
    }));
  }

  function renderBrokerSortPills() {
    const wrap = document.getElementById("brokerSortPills");
    if (!wrap) return;
    const opts = [
      { key: "t5_alpha", label: "T+5 超額 Alpha" },
      { key: "t5_ret", label: "T+5 絕對報酬" },
      { key: "buy_events", label: "買超樣本" },
    ];
    wrap.innerHTML = opts.map((o) => {
      const cls = state.brokerSortBy === o.key
        ? "px-2.5 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-2.5 py-1 rounded-lg text-xs font-medium text-slate-500 dark:text-slate-400";
      return `<button type="button" data-bsort="${o.key}" class="${cls} transition">${o.label}</button>`;
    }).join("");
    wrap.querySelectorAll("button[data-bsort]").forEach((btn) => btn.addEventListener("click", () => {
      state.brokerSortBy = btn.getAttribute("data-bsort");
      renderBrokerSortPills();
      renderBrokerTable();
    }));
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
      return `<button type="button" data-brole="${esc(r)}" aria-pressed="${active ? "true" : "false"}" class="${cls} transition">${esc(r)} <span class="opacity-75 font-mono">(${cnt})</span></button>`;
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
    const filtered = filterBrokersList(rawList, {
      tierFilter: state.brokerTierFilter,
      roleFilter: state.brokerRoleFilter,
      query: state.brokerQuery,
    });
    const list = sortBrokers(filtered, state.brokerSortBy);

    const tbody = document.getElementById("brokerTableBody");
    if (!list.length) { tbody.innerHTML = `<tr><td colspan="11" class="py-6 text-center text-slate-400">尚無符合條件之 VIP 分點統計</td></tr>`; return; }

    tbody.innerHTML = list.map((br) => {
      const codeStr = (br.hq || br.b) ? `<span class="text-[11px] font-mono text-slate-400 ml-1">${esc(br.hq)}-${esc(br.b)}</span>` : "";
      const tier = inferBrokerTier(br);
      const tierMeta = BROKER_TIER_META[tier.key];
      const dumpCls = br.reverse_dump_pct !== null && br.reverse_dump_pct >= 55 ? "text-amber-600 dark:text-amber-400 font-bold" : "";
      const isExp = state.expandedBroker === br.name;
      const buys = br.latest_buys || [];
      const alphaVal = br.t5_alpha_pct ?? br.alpha_pct;
      const detailRow = isExp ? `
        <tr class="bg-slate-50/90 dark:bg-slate-950/60">
          <td colspan="11" class="px-4 py-3 text-xs">
            <div class="font-semibold text-slate-600 dark:text-slate-300 mb-2">最新一日焦點買超（${state.excludeEtf ? "已排除 ETF" : "含 ETF"}）：</div>
            <div class="flex flex-wrap gap-2">
              ${buys.length ? buys.map((x) => `<span class="inline-flex flex-wrap items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 font-mono"><span>${esc(x.code)} ${esc(x.name)}</span>${renderFundamentalBadgeHtml(x.code)} <strong class="tw-up">+${Number(x.net).toLocaleString()}張</strong></span>`).join("") : "<span class='text-slate-400'>無買超紀錄</span>"}
            </div>
          </td>
        </tr>` : "";

      return `
        <tr data-bname="${esc(br.name)}" class="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
          <td class="py-2.5 px-2 font-semibold whitespace-nowrap">${isExp ? "▾" : "▸"} ${esc(br.name)}${codeStr}</td>
          <td class="py-2.5 px-2"><div class="flex flex-wrap items-center gap-1"><span class="px-2 py-0.5 rounded-md text-xs bg-slate-100 dark:bg-slate-800 whitespace-nowrap">${esc(br.role)}</span><span class="px-1.5 py-0.5 rounded-full text-[10px] font-semibold whitespace-nowrap ${tierMeta.badgeCls}">${esc(tier.zh)}</span></div></td>
          <td class="py-2.5 px-2 text-center">${gradeBadgeHtml(br.grade_code, br.grade_label)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${br.buy_events} 筆 <span class="text-slate-400 text-[11px]">/ ${br.active_days ?? "—"}天</span></td>
          <td class="py-2.5 px-2 font-mono text-right ${dumpCls}">${fmtRate(br.reverse_dump_pct)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${fmtRate(br.open_high_close_low_pct)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t1_avg_ret)}">${fmtPct(br.t1_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t3_avg_ret)}">${fmtPct(br.t3_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t5_avg_ret)}">${fmtPct(br.t5_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(alphaVal)}">${fmtPct(alphaVal)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${fmtRate(br.beat_market_rate)}</td>
        </tr>
        ${detailRow}
      `;
    }).join("");

    tbody.querySelectorAll("tr[data-bname]").forEach((tr) => tr.addEventListener("click", (ev) => {
      if (ev.target?.closest?.("a")) return;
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
      <div class="flex flex-wrap items-center justify-between gap-1 text-xs py-1.5 border-b border-slate-100 dark:border-slate-800/60 font-mono">
        <span class="font-bold">${esc(x.code)}${renderFundamentalBadgeHtml(x.code)} <span class="text-slate-400 font-normal">千張比 ${x.big1000_pct}%</span></span>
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
        <div><span class="font-mono font-bold">${esc(e.code)}</span> <span class="text-slate-500">${esc(e.name)}</span>${renderFundamentalBadgeHtml(e.code)}<div class="text-[10px] text-slate-400 font-mono">淨值 ${e.nav}</div></div>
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
    document.getElementById("sbClearStrategiesBtn")?.addEventListener("click", () => {
      state.sandboxSelectedStrategies.clear();
      renderSandboxStrategyPills();
      runSandbox();
    });
    document.getElementById("sbResetRelaxBtn")?.addEventListener("click", () => {
      const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
      setVal("sbForeign", "-999999");
      setVal("sbTrust", "-999999");
      setVal("sbVol", "0");
      setVal("sbVr5", "0");
      setVal("sbPctMin", "-100");
      setVal("sbPctMax", "100");
      setVal("sbMbMax", "99999");
      setVal("sbDtMax", "100");
      setVal("sbRsMin", "0");
      const maEl = document.getElementById("sbAboveMa20");
      if (maEl) maEl.checked = false;
      const etfEl = document.getElementById("sbNoEtf");
      if (etfEl) etfEl.checked = true;
      runSandbox();
    });
    document.getElementById("sbNonBearOnly")?.addEventListener("change", runSandbox);
    document.getElementById("sbRsMin")?.addEventListener("change", runSandbox);

    document.getElementById("brokerSearch")?.addEventListener("input", (e) => {
      state.brokerQuery = e.target.value || "";
      renderBrokerTable();
    });
    document.getElementById("brokerExcludeEtf")?.addEventListener("change", (e) => {
      state.excludeEtf = e.target.checked;
      renderBrokerTierSummary();
      renderBrokerTierPills();
      renderBrokerRolePills();
      renderBrokerTable();
      renderCobuyAndEvents();
    });

    document.getElementById("copyStrategyMemoBtn")?.addEventListener("click", async (e) => {
      const strat = getCurrentStrategy();
      if (!strat) {
        showToast("尚未載入策略資料，請稍後再試", true);
        return;
      }
      const detObj = state.detailCache?.get(strat.id) || null;
      const promptText = buildStrategyMemoPrompt(strat, {
        exitMode: state.exitMode,
        sizingMode: state.sizingMode,
        useRegimeFilter: state.useRegimeFilter,
        selectedHorizon: state.selectedHorizon,
        spanYears: state.trackA?.span_years,
        dateRange: state.trackA?.date_range,
        daysCount: state.trackA?.days_count,
        currentRegimeZh: state.trackA?.current_regime_zh,
        benchmarkTotalRet: state.trackA?.benchmark_total_ret,
        yearlyBenchmark: state.trackA?.yearly_benchmark,
        portfolioData: state.portfolioData || state.trackA?.portfolio,
        detailObj: detObj,
      });
      await copyTextToClipboard(promptText, e.currentTarget, `已複製「${strat.name}」策略體檢備忘錄 Prompt（${promptText.length.toLocaleString()} 字）`);
    });

    document.getElementById("copyBrokerMemoBtn")?.addEventListener("click", async (e) => {
      if (!state.trackB) {
        showToast("尚未載入軌道 B 分點資料，請稍後再試", true);
        return;
      }
      const promptText = buildBrokerDnaMemoPrompt(state.trackB);
      await copyTextToClipboard(promptText, e.currentTarget, `已複製 27 VIP 分點 DNA 體檢報告 Prompt（${promptText.length.toLocaleString()} 字）`);
    });

    const toastEl = document.getElementById("toastRegion");
    toastEl?.addEventListener("focusin", () => {
      clearTimeout(_toastTimer);
    });
    toastEl?.addEventListener("focusout", () => {
      if (toastEl.matches?.(":popover-open") || toastEl.classList.contains("ql-toast-open")) {
        clearTimeout(_toastTimer);
        _toastTimer = setTimeout(hideToast, 2500);
      }
    });
    document.getElementById("toastCloseBtn")?.addEventListener("click", () => {
      hideToast(true);
    });

    setTab("rank");
    initData().finally(() => {
      loadMarketPulseInBackground();
      loadFundamentalInBackground();
    });
  });

  /* ---------------- v5.8 量化研究備忘錄 Prompt 生成器 ＋ 可近性剪貼簿／Toast ---------------- */
  let _toastTimer = null;
  let _toastTriggerEl = null;

  function hideToast(restoreFocus = false) {
    clearTimeout(_toastTimer);
    const toast = document.getElementById("toastRegion");
    if (!toast) return;
    if (typeof toast.hidePopover === "function") {
      try { toast.hidePopover(); } catch (_e) { /* already closed */ }
    }
    toast.classList.remove("ql-toast-open");
    if (restoreFocus && _toastTriggerEl && typeof _toastTriggerEl.focus === "function") {
      try { _toastTriggerEl.focus({ preventScroll: true }); } catch (_e) {}
    }
  }

  function showToast(message, isError = false, triggerEl = null) {
    const toast = document.getElementById("toastRegion");
    const content = document.getElementById("toastContent");
    if (!toast || !content) return;
    clearTimeout(_toastTimer);
    _toastTriggerEl = triggerEl || document.activeElement || null;
    toast.setAttribute("data-error", isError ? "true" : "false");
    content.textContent = String(message || "");
    if (typeof toast.showPopover === "function") {
      try {
        if (!toast.matches?.(":popover-open")) toast.showPopover();
      } catch (_e) {
        toast.classList.add("ql-toast-open");
      }
    } else {
      toast.classList.add("ql-toast-open");
    }
    _toastTimer = setTimeout(() => {
      const focusedInside = toast.contains?.(document.activeElement);
      if (!focusedInside) hideToast(false);
    }, isError ? 5000 : 3500);
  }

  function legacyCopyText(text) {
    const prevFocus = document.activeElement;
    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.cssText = "position:fixed;inset-block-start:0;opacity:0;pointer-events:none;";
    document.body.appendChild(field);
    field.select();
    let ok = false;
    try {
      ok = Boolean(document.execCommand && document.execCommand("copy"));
    } catch (_e) {
      ok = false;
    } finally {
      field.remove();
      try { prevFocus?.focus?.({ preventScroll: true }); } catch (_e) {}
    }
    return ok;
  }

  async function copyTextToClipboard(text, triggerEl = null, successMsg = "已複製至剪貼簿") {
    const prevFocus = triggerEl || document.activeElement;
    let ok = false;
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
        ok = true;
      } else {
        ok = legacyCopyText(text);
      }
    } catch (_e) {
      ok = legacyCopyText(text);
    }
    try { prevFocus?.focus?.({ preventScroll: true }); } catch (_e) {}
    if (ok) showToast(successMsg, false, prevFocus);
    else showToast("複製失敗，請確認瀏覽器剪貼簿權限後重試", true, prevFocus);
    return ok;
  }

  function _memoNum(v, digits = 2, suffix = "") {
    if (typeof v !== "number" || !Number.isFinite(v)) return "N/A";
    return `${v.toFixed(digits)}${suffix}`;
  }

  function _memoSignedPct(v, digits = 2) {
    if (typeof v !== "number" || !Number.isFinite(v)) return "N/A";
    return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
  }

  const QUANT_MEMO_DELIVERY_PROTOCOL = `## 跨 AI 環境自適應交付協議（請自動判斷你的執行環境）
1. **情境 A（支援即時預覽 Artifact / Canvas，如 Claude Artifacts、Gemini Canvas）**：
   - 請直接產出一份**單檔自包含 HTML**：**預設為 Quiet Luxury 淺色紙本**（白底黑字方便列印：背景 \`#F6F5F1\`、卡片 \`#FFFFFF\`、細框線 \`#E6E4DD\`、墨黑主字 \`#141518\`、次字 \`#6F6D66\`），並於右上角提供「深色／淺色切換鈕」（暗色 \`#090A0D\` / \`#111318\`）；嚴守台股**紅漲綠跌** \`#B91C1C\` / \`#15803D\` 與等寬對齊數字 \`tabular-nums\`。
   - **圖表強制優先使用原生內嵌 \`<svg>\`**（含清楚的數字標籤、圖例與 \`viewBox\` 自適應縮放，防止手機瀏覽器列印或轉存 PDF 時出現空白畫布）；避免依賴外部 CDN 才能顯示的 \`<canvas>\` 圖表。
   - 「列印／存為 PDF」按鈕須**偵測受限 \`iframe\` 沙盒**（如 \`window.self !== window.top\` 或列印被阻擋時），禁止使用瀏覽器原生彈窗，改以頁內提示橫幅／Modal 引導使用者一鍵複製完整 HTML 並貼至 \`https://traderdreamk.github.io/tw-fundamental-lab/report-pdf.html\` 轉存 PDF；非沙盒環境則呼叫 \`window.print()\` 並搭配 \`@media print\` 排版最佳化。
2. **情境 B（ChatGPT / 可輸出檔案但無即時畫布）**：
   - 請將上述單檔 Quiet Luxury HTML（含原生內嵌 \`<svg>\` 與沙盒防呆列印鈕）打包提供下載連結（或在回覆中提供完整可另存為 \`.html\` 的單一程式碼區塊），亦可直接貼至 \`https://traderdreamk.github.io/tw-fundamental-lab/report-pdf.html\` 轉存 PDF。
3. **情境 C（純文字對話環境）**：
   - 以結構清晰的 Markdown 表格輸出所有章節與重點數字，並附上 ASCII 趨勢對比與關鍵結論摘要，避免遺漏任何風險揭露。`;

  function _computeRecentRp60Summary(portfolioData, sid) {
    if (!portfolioData || !sid) return null;
    const series = portfolioData.daily_returns?.[sid];
    if (!Array.isArray(series) || series.length < 20) return null;
    const tail = series.slice(-60).map((x) => Number(x)).filter((x) => Number.isFinite(x));
    if (tail.length < 20) return null;
    let eq = 1.0;
    let peak = 1.0;
    let mdd = 0.0;
    for (const r of tail) {
      eq *= (1 + r / 100);
      if (eq > peak) peak = eq;
      const dd = (eq / peak - 1) * 100;
      if (dd < mdd) mdd = dd;
    }
    const mean = tail.reduce((a, b) => a + b, 0) / tail.length;
    const variance = tail.reduce((a, b) => a + (b - mean) ** 2, 0) / tail.length;
    const sd = Math.sqrt(variance);
    const annRet = (eq ** (252 / tail.length) - 1) * 100;
    const annVol = sd * Math.sqrt(252);
    const sharpe = annVol > 0 ? (annRet - 1.5) / annVol : null;
    return {
      days: tail.length,
      cumRetPct: +((eq - 1) * 100).toFixed(2),
      annRetPct: +annRet.toFixed(2),
      annVolPct: +annVol.toFixed(2),
      mddPct: +mdd.toFixed(2),
      sharpe: sharpe !== null && Number.isFinite(sharpe) ? +sharpe.toFixed(2) : null,
    };
  }

  function buildStrategyMemoPrompt(strategyData, context = {}) {
    const s = strategyData && typeof strategyData === "object" ? strategyData : null;
    const ctx = context && typeof context === "object" ? context : {};
    const det = (ctx.detailObj && typeof ctx.detailObj === "object") ? ctx.detailObj : s;
    const exitMode = ctx.exitMode || "catastrophe_sl20";
    const sizingMode = ctx.sizingMode || "whole_lot";
    const useRegimeFilter = Boolean(ctx.useRegimeFilter);
    const selectedH = ctx.selectedHorizon || "T+60";

    const exitLabelMap = {
      catastrophe_sl20: "🛡️ 寬停損無封頂 (-20% 災難停損＋到期出場)",
      fixed: "固定停損利 (-7% / +15%)",
      trailing: "移動停利 (-10% / 初始 -8%)",
      r7105: "🔥 7-10-5 發動日模式（固定本金單利）",
      pure_time: "純時間持有（無封頂）",
    };
    const sizingLabelMap = {
      whole_lot: "100 萬整張（嚴格整張、最多 5 檔）",
      whole_lot_10m: "1,000 萬整張（單筆 ≤ 3% 日成交額上限）",
      research_equal: "零股等額研究（1 元低消、5,000 元門檻）",
    };

    const name = s?.name || "N/A";
    const id = s?.id || "N/A";
    const group = s?.group || "N/A";
    const tag = s?.tag || "N/A";
    const desc = s?.desc || "N/A";
    const spanStr = typeof ctx.spanYears === "number" ? `${ctx.spanYears.toFixed(1)} 年` : "N/A";
    const rangeStr = Array.isArray(ctx.dateRange) && ctx.dateRange.length === 2 ? `${ctx.dateRange[0]} ～ ${ctx.dateRange[1]}` : "N/A";
    const daysStr = typeof ctx.daysCount === "number" ? `${ctx.daysCount} 交易日` : "N/A";
    const regimeZh = ctx.currentRegimeZh || "N/A";
    const benchStr = _memoSignedPct(ctx.benchmarkTotalRet);

    const bucketOpts = { exitMode, sizingMode, useRegimeFilter, detailObj: det };
    const horizonRows = HORIZON_LIST.map((hk) => {
      const r = s ? getStratHorizonRes(s, hk, bucketOpts) : null;
      if (!r) return `| ${hk} | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |`;
      const sh = typeof r.sharpe === "number" ? r.sharpe : r.sharpe_est;
      const cal = typeof r.calmar === "number" ? r.calmar : r.calmar_ratio;
      const oosCagr = r.oos_check?.oos_cagr ?? r.oos_cagr;
      return `| ${hk} | ${_memoSignedPct(r.total_ret_pct)} | ${_memoSignedPct(r.cagr_pct)} | ${_memoNum(r.mdd_pct, 2, "%")} | ${_memoNum(sh, 2)} | ${_memoNum(cal, 2)} | ${_memoNum(r.win_rate_pct, 1, "%")} | ${r.trades ?? "N/A"} | ${typeof r.fdr_q === "number" ? r.fdr_q.toFixed(4) : "N/A"} | ${r.stat_grade || "N/A"} / OOS ${_memoSignedPct(oosCagr)} |`;
    }).join("\n");

    const cur = s ? getStratHorizonRes(s, selectedH, bucketOpts) : null;
    const oos = cur?.oos_check || null;
    const ex5 = cur?.ex_top5_stats || null;
    const cap = cur?.capacity_est || null;
    const slip = cur?.slippage_stress || null;

    const top5StocksStr = Array.isArray(ex5?.top5_stocks) && ex5.top5_stocks.length
      ? ex5.top5_stocks.map((st) => Array.isArray(st) ? `${st[0]} ${st[1]}(${Number(st[2]).toLocaleString()}元)` : `${st.code || ""} ${st.name || ""}`).join("、")
      : "N/A";

    const yearlyList = Array.isArray(cur?.yearly_stats) ? cur.yearly_stats : [];
    const yearlyRows = yearlyList.length
      ? yearlyList.map((raw) => {
        const y = normalizeYearlyRow(raw, ctx.yearlyBenchmark);
        const ex = (typeof y.ret_pct === "number" && typeof y.bench_ret_pct === "number")
          ? _memoSignedPct(y.ret_pct - y.bench_ret_pct)
          : "N/A";
        return `| ${y.year ?? "N/A"} | ${_memoSignedPct(y.ret_pct)} | ${_memoSignedPct(y.bench_ret_pct)} | ${ex} | ${_memoNum(y.mdd_pct, 2, "%")} | ${y.trades ?? "N/A"} | ${_memoNum(y.win_rate_pct, 1, "%")} |`;
      }).join("\n")
      : "| N/A | N/A | N/A | N/A | N/A | N/A | N/A |";

    const rsList = Array.isArray(det?.risk_sensitivity)
      ? det.risk_sensitivity
      : (Array.isArray(s?.risk_sensitivity) ? s.risk_sensitivity : []);
    const rsRows = rsList.length
      ? rsList.map((r) => `| ${r.label || r.key || "N/A"} | ${_memoSignedPct(r.cagr)} | ${_memoSignedPct(r.exact_2x_cagr)} | ${_memoNum(r.mdd, 2, "%")} | ${_memoNum(r.sharpe, 2)} | ${_memoNum(r.win_rate, 1, "%")} | ${_memoNum(r.stop_rate, 1, "%")} | ${r.trades ?? "N/A"} | ${_memoNum(r.top5_pnl_share_pct, 1, "%")} |`).join("\n")
      : "| N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |";

    const rp60 = _computeRecentRp60Summary(ctx.portfolioData, s?.id);
    const rp60Block = rp60
      ? `近 ${rp60.days} 交易日累計報酬 ${_memoSignedPct(rp60.cumRetPct)}｜年化 ${_memoSignedPct(rp60.annRetPct)}｜年化波動 ${_memoNum(rp60.annVolPct, 2, "%")}｜區間 MDD ${_memoNum(rp60.mddPct, 2, "%")}｜Sharpe ${_memoNum(rp60.sharpe, 2)}`
      : "N/A（尚未載入 portfolio.json 日報酬序列或交易日不足 20 日）";

    const biasNotes = [];
    if (s?.limit_up_hindsight) biasNotes.push("含收盤鎖漲停後見之明偏差（limit_up_hindsight=true）");
    if (exitMode === "r7105" && (cur?.post_close_lookahead || s?.uses_post_close_data)) {
      biasNotes.push("7-10-5 模式於 T 日收盤進場使用盤後 15:00+ 公布資料，屬含盤後籌碼前視之理論上限");
    }
    const biasLine = biasNotes.length ? biasNotes.join("；") : "無額外前視標記（仍須留意台股現存股倖存者偏差與日 K 撮合限制）";

    return `# 角色設定與任務
你現在是一位在頂級台股自營部任職 15 年的**機構量化研究員兼風控審計師**。
請根據下方來自《台股籌碼與分點回測實驗室 v5.8》的真實歷史硬數據，為策略 **「${name}」（\`${id}\`）** 撰寫一份冷靜、客觀、不留情面的 **《策略自營體檢備忘錄》**。
嚴禁腦補或編造下方未提供的數字；任何標記為 \`N/A\` 的欄位請如實揭露資料缺口。

## 一、策略與測試環境總覽
- **策略名稱／代號**：${name}（\`${id}\`）
- **類型／標籤**：${group}｜${tag}
- **條件說明**：${desc}
- **目前口徑**：${exitLabelMap[exitMode] || exitMode}｜${sizingLabelMap[sizingMode] || sizingMode}｜空頭／急殺空手濾網：${useRegimeFilter ? "開啟" : "關閉"}｜焦點持有期：${selectedH}
- **歷史跨度**：${spanStr}（${rangeStr}，共 ${daysStr}）
- **大盤基準總報酬**：${benchStr}｜**最新大盤狀態機**：${regimeZh}
- **偏差與前視揭露**：${biasLine}

## 二、全持有期高原數據（T+1 ～ T+90）
| 持有期 | 累計淨報酬 | 年化 CAGR | MDD | Sharpe | Calmar | 勝率 | 筆數 | BH-FDR q | 統計等級 / OOS 年化 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
${horizonRows}

## 三、焦點持有期（${selectedH}）深度審計硬數據
- **樣本內外切分（IS ≤ 2024 / OOS ≥ 2025）**：IS 年化 ${_memoSignedPct(oos?.is_cagr)}（勝率 ${_memoNum(oos?.is_win_rate, 1, "%")}，${oos?.is_trades ?? "N/A"} 筆） vs OOS 年化 ${_memoSignedPct(oos?.oos_cagr)}（勝率 ${_memoNum(oos?.oos_win_rate, 1, "%")}，${oos?.oos_trades ?? "N/A"} 筆）｜衰退比 ${_memoNum(oos?.oos_decay_ratio, 2)}
- **前 5 股集中度（ex_top5）**：Top 5 獲利占比 ${_memoNum(ex5?.top5_pnl_share_pct, 1, "%")}｜剔除前 5 股後已實現損益 ${typeof ex5?.ex_top5_realized_pnl === "number" ? `${ex5.ex_top5_realized_pnl.toLocaleString()} 元` : "N/A"}（${_memoSignedPct(ex5?.ex_top5_realized_pnl_pct)}）｜高度仰賴少數飆股：${ex5?.high_top5_reliance === true ? "是（⚠️）" : (ex5?.high_top5_reliance === false ? "否" : "N/A")}
- **前 5 大貢獻個股**：${top5StocksStr}
- **資金胃納量估算**：單筆建議上限 ${typeof cap?.suggested_max_pos_wan === "number" ? `${cap.suggested_max_pos_wan} 萬元` : (typeof cur?.suggested_max_pos_wan === "number" ? `${cur.suggested_max_pos_wan} 萬元` : "N/A")}｜2× 滑價壓力測試是否存活：${slip?.positive_at_2x === true ? "是" : (slip?.positive_at_2x === false ? "否" : "N/A")}
- **近期 RP60 滾動健康度（最新 60 日表現）**：${rp60Block}

## 四、2019–2026 逐年多空成績單（${selectedH}）
| 年份 | 策略報酬 | 大盤基準 | 超額報酬 | 年度 MDD | 筆數 | 勝率 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
${yearlyRows}

## 五、T+60 長波段 9 組出場變體風控敏感度對照表（100 萬整張・空頭空手・T+1 開）
| 出場變體 | CAGR | 精確 2× CAGR | MDD | Sharpe | 勝率 | 停損率 | 筆數 | Top5 占比 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
${rsRows}

## 必備報告架構（6 大章節，繁體中文台灣用語）
1. **策略真實性與過擬合鑑定**（結合 BH-FDR \`q\` 值、IS/OOS 衰退比、\`ex_top5\` 與 Top 5 集中度判斷是真 Alpha 還是少數飆股倖存假象）
2. **參數高原與出場變體診斷**（對比 \`T+1..T+90\` 高原形狀，以及 9 組變體中 \`catastrophe_sl20\`／\`catastrophe_sl15\` 與 \`fixed -7%/+15%\` 的右尾損益差異）
3. **分年度與熊市耐壓表現**（拆解 2020 疫情、2022 升息空頭與 2023–2026 多頭輪動各年度超額報酬與回撤表現）
4. **近期 RP60 是否衰退或回神**（結合近 60 日滾動表現與當前大盤狀態「${regimeZh}」判定策略當下適配度）
5. **毒舌量化審計師 3 大致命漏洞**（直指最可能導致實盤虧損的 3 個結構性破口，例如流動性、集中度、盤後前視或回撤心理承受極限）
6. **實盤資金配置與停用紅線**（給出單筆建議倉位上限、組合配權角色、以及明確的「減碼／暫停／徹底淘汰」量化觸發條件）

## 必備 3 張圖表
1. **持有期高原柱狀圖**（\`T+1 ～ T+90\` 年化 CAGR 或累計淨報酬，標示 OOS 為負或 FDR 未過區間）
2. **2019–2026 逐年報酬對比圖**（策略 vs 全市場基準，嚴守台股紅漲綠跌）
3. **9 組出場變體 Sharpe × MDD 散佈圖**（突顯 \`catastrophe_sl20\` / \`catastrophe_sl15\` 與 \`fixed_sl7\` 位置差異）

${QUANT_MEMO_DELIVERY_PROTOCOL}`;
  }

  function buildBrokerDnaMemoPrompt(trackBData) {
    const b = trackBData && typeof trackBData === "object" ? trackBData : null;
    const days = typeof b?.days_count === "number" ? b.days_count : null;
    const target = typeof b?.unlock_target_days === "number" ? b.unlock_target_days : 30;
    const rangeStr = Array.isArray(b?.date_range) && b.date_range.length === 2 ? `${b.date_range[0]} ～ ${b.date_range[1]}` : "N/A";
    const archDays = typeof b?.archive_days_count === "number" ? b.archive_days_count : "N/A";
    const bfDays = typeof b?.broker_backfill_days === "number" ? b.broker_backfill_days : "N/A";
    const brCount = typeof b?.broker_count === "number"
      ? b.broker_count
      : (Array.isArray(b?.brokers_no_etf) ? b.brokers_no_etf.length : (Array.isArray(b?.brokers) ? b.brokers.length : "N/A"));
    const sampleNote = b?.sample_warning === true || (days !== null && days < target)
      ? `⚠️ 短樣本警示：目前僅累積 ${days ?? "N/A"} 天（未達 ${target} 天解鎖門檻），統計結果極易受單一盤勢影響，僅供初步觀察。`
      : `已達 ${target} 天門檻（目前 ${days ?? "N/A"} 天），惟仍屬近期樣本窗口，須留意跨多空週期穩定性。`;

    const ts = b?.tier_summary || null;
    const tierOrder = [
      ["pure_daytrade", "純隔日沖（14 家）"],
      ["hq_hedging", "總公司避險單（5 家）"],
      ["swing_inst", "波段外資主力（8 家）"],
    ];
    const tierRows = tierOrder.map(([k, fallbackLbl]) => {
      const t = ts?.[k];
      if (!t) return `| ${fallbackLbl} | N/A | N/A | N/A | N/A | N/A | N/A | N/A |`;
      return `| ${t.broker_tier_zh || fallbackLbl} | ${t.broker_count ?? "N/A"} | ${t.buy_events ?? t.t5_samples ?? "N/A"} | ${_memoSignedPct(t.t1_avg_ret)} | ${_memoSignedPct(t.t5_avg_ret)} | ${_memoSignedPct(t.t5_alpha_pct)} | ${_memoNum(t.t5_win_rate, 1, "%")} | ${_memoNum(t.reverse_dump_pct, 1, "%")} |`;
    }).join("\n");

    const list = Array.isArray(b?.brokers_no_etf)
      ? b.brokers_no_etf.slice()
      : (Array.isArray(b?.brokers) ? b.brokers.slice() : []);

    const formatBrokerRow = (x) => `| ${x.name || "N/A"} | ${x.broker_tier_zh || inferBrokerTier(x).zh} | ${x.grade_label || "N/A"} | ${x.buy_events ?? "N/A"} / ${x.active_days ?? "N/A"} 天 | ${_memoNum(x.reverse_dump_pct, 1, "%")} | ${_memoNum(x.open_high_close_low_pct, 1, "%")} | ${_memoSignedPct(x.t1_avg_ret)} | ${_memoSignedPct(x.t5_avg_ret)} | ${_memoSignedPct(x.t5_alpha_pct)} | ${_memoNum(x.t5_win_rate, 1, "%")} |`;

    const topDump = list
      .filter((x) => typeof x?.reverse_dump_pct === "number" && Number.isFinite(x.reverse_dump_pct))
      .sort((a, c) => c.reverse_dump_pct - a.reverse_dump_pct)
      .slice(0, 8);
    const topDumpRows = topDump.length
      ? topDump.map(formatBrokerRow).join("\n")
      : "| N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |";

    const topAlpha = list
      .filter((x) => typeof x?.t5_alpha_pct === "number" && Number.isFinite(x.t5_alpha_pct))
      .sort((a, c) => c.t5_alpha_pct - a.t5_alpha_pct)
      .slice(0, 8);
    const topAlphaRows = topAlpha.length
      ? topAlpha.map(formatBrokerRow).join("\n")
      : "| N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |";

    return `# 角色設定與任務
你現在是一位專精台股籌碼微結構與券商分點行為的**資深自營部籌碼研究員**。
請根據下方來自《台股籌碼與分點回測實驗室 v5.8》軌道 B 的真實分點統計數據，撰寫一份直白、精準、可直接用於實盤籌碼過濾的 **《27 VIP 分點月度行為健檢與攻防報告》**。
嚴禁編造任何未提供之數據；\`N/A\` 欄位請誠實標示。

## 一、樣本範圍與累積天數揭露
- **追蹤分點總數**：${brCount} 家（已依動能站實證切割為純隔日沖 14 / 總公司避險單 5 / 波段外資主力 8）
- **統計口徑**：排除 ETF（純看個股）、各分點每日公開買賣超前 15 名榜單、超額 Alpha 已扣除同期大盤等權基準報酬
- **累積交易天數**：${days ?? "N/A"} 天（解鎖目標 ${target} 天｜區間：${rangeStr}｜主站冷備份 ${archDays} 天＋歷史追溯 ${bfDays} 天）
- **信賴度註記**：${sampleNote}

## 二、三軌結構統計摘要（tier_summary）
| 群組 | 家數 | 買超事件/樣本 | T+1 均報酬 | T+5 均報酬 | T+5 超額 Alpha | T+5 勝率 | 隔日反手倒貨率 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
${tierRows}

## 三、反手倒貨率最高 Top 8 分點明細
| 分點 | 群組 | 評級 | 樣本/天數 | 反手倒貨率 | 開高走低率 | T+1 均報 | T+5 均報 | T+5 Alpha | T+5 勝率 |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
${topDumpRows}

## 四、T+5 超額 Alpha 最佳 Top 8 分點明細
| 分點 | 群組 | 評級 | 樣本/天數 | 反手倒貨率 | 開高走低率 | T+1 均報 | T+5 均報 | T+5 Alpha | T+5 勝率 |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
${topAlphaRows}

## 必備報告架構（5 大章節，繁體中文台灣用語）
1. **三軌結構比較**（對比 14 家純隔日沖 vs 5 家總公司避險單 vs 8 家波段外資主力之 T+1/T+5 均報、Alpha、勝率與隔日反手倒貨率差異）
2. **毒王倒貨名單**（深度點評反手率最高 Top 8 分點，拆解其隔日開高倒貨慣性與散戶追價陷阱）
3. **近期變質／轉強分點點名**（從 Alpha Top 8 與跨群組對照中，找出表現優於同儕或反常偏弱的關鍵分點）
4. **樣本天數信賴度警示**（誠實評估目前 ${days ?? "N/A"} 天累積樣本與「前 15 名榜單」統計偏差，提醒哪些結論暫不可過度解讀）
5. **實盤籌碼過濾規則建議**（給出可落地的「見哪幾家避追／鎖漲停隔日應對／波段主力確認」檢查清單）

## 必備 2 張圖表
1. **三軌反手率與 T+5 Alpha 對比圖**（並列呈現 14 / 5 / 8 三群組之隔日反手倒貨率與 T+5 超額 Alpha）
2. **27 分點反手率 vs T+5 Alpha 象限圖**（標註「高反手＋負 Alpha 毒王區」與「低反手＋正 Alpha 波段區」，嚴守台股紅漲綠跌）

${QUANT_MEMO_DELIVERY_PROTOCOL}`;
  }

  globalThis.__TW_LAB_TEST_API__ = {
    HORIZON_LIST,
    MACRO_PULSE_API_URL,
    MACRO_PULSE_TIMEOUT_MS,
    FUNDAMENTAL_SITE_URL,
    FUNDAMENTAL_API_URL,
    escHtml,
    normalizeMarketPulseApi,
    renderMarketPulsePillHtml,
    fetchMarketPulseApi,
    loadMarketPulseInBackground,
    decodeFundamentalEntry,
    normalizeFundamentalApi,
    renderFundamentalBadgeHtml,
    fetchFundamentalApi,
    loadFundamentalInBackground,
    computeHistorySpanMeta,
    renderDynamicSpanLabels,
    renderYearlyStats,
    renderExTop5CardHtml,
    calcAdjustedTradeRet,
    calcLockStressMetrics,
    getStratHorizonRes,
    getFixedBaselineHorizonRes,
    renderExitPillsHtml,
    formatPositionQty,
    parseOptionalNum,
    isLimitUpHindsightStrat,
    usesPostCloseDataStrat,
    loadTrackAData,
    ensureStrategyDetail,
    ensurePortfolioData,
    formatTradeReasonHtml,
    buildMonthlyCalendarMatrix,
    renderMonthlyCalendarHtml,
    analyzeRiskSensitivity,
    renderRiskSensitivityHtml,
    decodeSandboxRows,
    filterSandboxRows,
    normalizeYearlyRow,
    statGradeBadgeHtml,
    computePortfolioWeights,
    computeRolling60WeightsSeries,
    selectLowCorrPack,
    calcPortfolioStats,
    sortBrokers,
    inferBrokerTier,
    filterBrokersList,
    renderBrokerTierPillsHtml,
    renderBrokerTierSummaryHtml,
    renderSectorAttributionHtml,
    getQlChartColors,
    buildStrategyMemoPrompt,
    buildBrokerDnaMemoPrompt,
    showToast,
    _getState: () => state,
  };
})();
