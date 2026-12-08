/* 台股籌碼與分點回測實驗室 — 前端主程式 (v2.0) */
(function () {
  "use strict";

  const state = {
    activeTab: "rank", // rank | deep | sandbox | trackB
    trackA: null,
    trackB: null,
    sandbox: null,
    selectedStrategyId: null,
    selectedHorizon: "T+5",
    rankHorizon: "T+5",
    feeDiscount: 2.8, // 折
    slippagePct: 0.2, // %
    tradeQuery: "",
    brokerQuery: "",
    excludeEtf: true,
    expandedBroker: null,
    equityChart: null,
    scatterChart: null,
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
    }
  }

  function initTheme() {
    applyTheme(safeGet("tw_lab_theme", "dark"));
    document.getElementById("themeToggle")?.addEventListener("click", () => {
      applyTheme(document.documentElement.classList.contains("dark") ? "light" : "dark");
    });
  }

  /* ---------------- 資料載入 ---------------- */
  async function loadJson(url) {
    try {
      const r = await fetch(`${url}?t=${Date.now()}`, { cache: "no-store" });
      return r.ok ? await r.json() : null;
    } catch (_e) { return null; }
  }

  async function initData() {
    const [realA, realB, realSb] = await Promise.all([
      loadJson("data/results/summary.json"),
      loadJson("data/results/track_b.json"),
      loadJson("data/results/sandbox_pool.json"),
    ]);

    state.trackA = (realA && realA.ready && realA.strategies?.length) ? realA : window.DEMO_TRACK_A;
    state.trackB = (realB && typeof realB.days_count === "number") ? realB : window.DEMO_TRACK_B;
    state.sandbox = (realSb && realSb.rows?.length) ? realSb : window.DEMO_SANDBOX;

    if (state.trackA.strategies?.length) state.selectedStrategyId = state.trackA.strategies[0].id;

    renderStatusBanner(realA);
    renderRank();
    renderDeep();
    runSandbox();
    renderTrackB();
  }

  function renderStatusBanner(realA) {
    const banner = document.getElementById("statusBanner");
    const textEl = document.getElementById("statusText");
    const metaEl = document.getElementById("statusMeta");
    const a = state.trackA;

    if (a.is_demo) {
      banner.className = "rounded-xl border border-amber-300 dark:border-amber-700/70 bg-amber-50 dark:bg-amber-950/30 text-amber-900 dark:text-amber-200 px-4 py-3 text-xs sm:text-sm flex flex-wrap items-center justify-between gap-2";
      const extra = realA && !realA.ready && realA.message ? `（${realA.message}）` : "";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-amber-500"></span><span><strong>預覽模式（離線示範資料）</strong>：${esc(extra || "待自動排程回補滿 25 個交易日後將自動切換為真實回測數據。")}</span>`;
      metaEl.textContent = "DEMO MODE";
    } else {
      banner.className = "rounded-xl border border-emerald-300/80 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200 px-4 py-3 text-xs sm:text-sm flex flex-wrap items-center justify-between gap-2";
      const rng = a.date_range?.length === 2 ? `${a.date_range[0]} ～ ${a.date_range[1]}` : "—";
      const bench = typeof a.benchmark_total_ret === "number" ? ` · 大盤基準 ${fmtPct(a.benchmark_total_ret)}` : "";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-emerald-500"></span><span><strong>真實歷史回測資料</strong>：已載入 ${a.days_count} 個交易日（${rng}${bench}）</span>`;
      metaEl.textContent = `更新時間：${a.generated_at}`;
    }
  }

  /* ---------------- 主頁籤切換 ---------------- */
  function setTab(tab) {
    state.activeTab = tab;
    const map = { rank: ["tabBtnRank", "panelRank"], deep: ["tabBtnDeep", "panelDeep"], sandbox: ["tabBtnSandbox", "panelSandbox"], trackB: ["tabBtnTrackB", "panelTrackB"] };
    const activeCls = "px-3.5 py-2 rounded-lg text-xs sm:text-sm font-semibold transition bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm";
    const idleCls = "px-3.5 py-2 rounded-lg text-xs sm:text-sm font-semibold transition text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white";

    Object.entries(map).forEach(([k, [btnId, panelId]]) => {
      const btn = document.getElementById(btnId);
      const panel = document.getElementById(panelId);
      if (k === tab) {
        btn.className = activeCls;
        panel.classList.remove("hidden");
      } else {
        btn.className = idleCls;
        panel.classList.add("hidden");
      }
    });
    if (tab === "rank") renderScatterChart();
    if (tab === "deep") renderEquityChart();
  }

  /* ---------------- 分頁 1：策略總覽與排行 ---------------- */
  function renderRank() {
    const a = state.trackA;
    if (!a?.strategies?.length) return;

    const hEl = document.getElementById("rankHorizonPills");
    hEl.innerHTML = ["T+1", "T+3", "T+5", "T+10"].map((h) => {
      const cls = h === state.rankHorizon
        ? "px-3 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-3 py-1 rounded-lg text-xs font-medium text-slate-500 dark:text-slate-400";
      return `<button type="button" data-rh="${h}" class="${cls} transition">${h}</button>`;
    }).join("");
    hEl.querySelectorAll("button[data-rh]").forEach((b) => b.addEventListener("click", () => {
      state.rankHorizon = b.getAttribute("data-rh");
      renderRank();
    }));

    const bench = typeof a.benchmark_total_ret === "number" ? a.benchmark_total_ret : 0;
    const rows = a.strategies.map((s) => ({ s, r: s.horizons[state.rankHorizon] }))
      .filter((x) => x.r)
      .sort((x, y) => y.r.total_ret_pct - x.r.total_ret_pct);

    const tbody = document.getElementById("rankTableBody");
    tbody.innerHTML = rows.map(({ s, r }) => {
      const alpha = +(r.total_ret_pct - bench).toFixed(2);
      return `
        <tr data-jump="${esc(s.id)}" class="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50 transition">
          <td class="py-3 px-2">
            <div class="font-bold text-slate-900 dark:text-white">${esc(s.name)}</div>
            <div class="text-[11px] text-slate-400">${esc(s.tag)}</div>
          </td>
          <td class="py-3 px-2 font-mono font-bold text-right ${twCls(r.total_ret_pct)}">${fmtPct(r.total_ret_pct)}</td>
          <td class="py-3 px-2 font-mono font-semibold text-right ${twCls(alpha)}">${fmtPct(alpha)}</td>
          <td class="py-3 px-2 font-mono text-right tw-down">${fmtPct(r.mdd_pct, false)}</td>
          <td class="py-3 px-2 font-mono text-right ${r.win_rate_pct >= 50 ? "tw-up" : "tw-down"}">${fmtRate(r.win_rate_pct)}</td>
          <td class="py-3 px-2 font-mono text-right">${r.profit_factor ?? "—"}</td>
          <td class="py-3 px-2 font-mono text-right">${r.sharpe_est ?? "—"}</td>
          <td class="py-3 px-2 font-mono text-right">${r.trades} 筆 <span class="text-amber-500 text-[11px]">(漏${r.missed_limit_up})</span></td>
          <td class="py-3 px-2 text-center">
            <span class="px-2 py-0.5 rounded-full text-[11px] ${r.low_sample ? "bg-amber-500/15 text-amber-600 dark:text-amber-300" : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"}">
              ${r.low_sample ? "樣本<30" : "達標"}
            </span>
          </td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll("tr[data-jump]").forEach((tr) => tr.addEventListener("click", () => {
      state.selectedStrategyId = tr.getAttribute("data-jump");
      state.selectedHorizon = state.rankHorizon;
      renderDeep();
      setTab("deep");
    }));

    renderScatterChart();
  }

  function renderScatterChart() {
    const canvas = document.getElementById("scatterChart");
    if (!canvas || typeof Chart === "undefined" || !state.trackA?.strategies) return;
    const isDark = document.documentElement.classList.contains("dark");
    const gridColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.12)";
    const textColor = isDark ? "#94a3b8" : "#475569";

    const pts = state.trackA.strategies.map((s) => {
      const r = s.horizons[state.rankHorizon];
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
          pointRadius: 7,
          pointHoverRadius: 9,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.raw.label}｜報酬 ${fmtPct(ctx.raw.y)}｜MDD ${ctx.raw.x}%`,
            },
          },
        },
        scales: {
          x: { title: { display: true, text: "最大回撤 MDD (%)（越靠右風險越小）", color: textColor }, grid: { color: gridColor }, ticks: { color: textColor } },
          y: { title: { display: true, text: "累計淨報酬 (%)", color: textColor }, grid: { color: gridColor }, ticks: { color: textColor } },
        },
      },
    });
  }

  /* ---------------- 分頁 2：單一策略深度檢驗 ---------------- */
  function calcAdjustedTradeRet(t) {
    // 若後端提供 raw_ret，以即時滑桿重算；否則用 net_ret 推算差額
    const baseFeePct = 0.1425 * 0.28 * 2;
    const newFeePct = 0.1425 * (state.feeDiscount / 10) * 2;
    const baseSlipPct = 0.2 * 2;
    const newSlipPct = state.slippagePct * 2;
    const taxPct = t.is_etf ? 0.1 : 0.3;
    if (typeof t.raw_ret === "number") {
      return +(t.raw_ret - newFeePct - newSlipPct - taxPct).toFixed(2);
    }
    const diff = (newFeePct - baseFeePct) + (newSlipPct - baseSlipPct);
    return +(t.net_ret - diff).toFixed(2);
  }

  function getCurrentStrategy() {
    const list = state.trackA?.strategies || [];
    return list.find((s) => s.id === state.selectedStrategyId) || list[0];
  }

  function renderDeep() {
    const a = state.trackA;
    if (!a?.strategies?.length) return;

    const pillsEl = document.getElementById("strategyPills");
    pillsEl.innerHTML = a.strategies.map((s) => {
      const cls = s.id === state.selectedStrategyId
        ? "px-3 py-1.5 rounded-xl text-xs font-semibold bg-rose-600 text-white shadow-sm"
        : "px-3 py-1.5 rounded-xl text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
      return `<button type="button" data-sid="${esc(s.id)}" class="${cls} transition">${esc(s.name)}</button>`;
    }).join("");
    pillsEl.querySelectorAll("button[data-sid]").forEach((b) => b.addEventListener("click", () => {
      state.selectedStrategyId = b.getAttribute("data-sid");
      renderDeep();
    }));

    const hEl = document.getElementById("horizonPills");
    hEl.innerHTML = ["T+1", "T+3", "T+5", "T+10"].map((h) => {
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
    const res = strat.horizons[state.selectedHorizon];
    if (!res) return;

    document.getElementById("strategyDescBox").innerHTML = `
      <div><span class="font-semibold text-slate-800 dark:text-slate-100">策略條件：</span>${esc(strat.desc)}</div>
      <span class="px-2 py-0.5 rounded-md text-xs font-medium bg-slate-200/80 dark:bg-slate-800">${esc(strat.tag)}</span>
    `;

    // 成本壓力測試摘要
    const singleRoundCost = (0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.3).toFixed(3);
    const estAdjAvg = res.recent_trades?.length
      ? (res.recent_trades.reduce((acc, t) => acc + calcAdjustedTradeRet(t), 0) / res.recent_trades.length).toFixed(2)
      : "—";
    document.getElementById("costImpactSummary").innerHTML = `
      現股一買一賣總摩擦成本：<strong class="text-rose-500">${singleRoundCost}%</strong><br/>
      近期明細調整後均報酬：<strong class="${twCls(estAdjAvg)}">${estAdjAvg === "—" ? "—" : fmtPct(estAdjAvg)}</strong>
    `;

    const warnEl = document.getElementById("sampleWarningA");
    if (res.low_sample) {
      warnEl.classList.remove("hidden");
      warnEl.textContent = `⚠️ 樣本數提醒：目前僅觸發 ${res.trades} 筆交易（低於 30 筆統計門檻），績效僅供初期觀察參考。`;
    } else warnEl.classList.add("hidden");

    const kpis = [
      { label: "累計淨報酬", val: fmtPct(res.total_ret_pct), cls: twCls(res.total_ret_pct), sub: `單筆均報酬 ${fmtPct(res.avg_ret_pct)}` },
      { label: "最大回撤 (MDD)", val: fmtPct(res.mdd_pct, false), cls: "tw-down", sub: `夏普估算 ${res.sharpe_est ?? "—"}` },
      { label: "交易勝率", val: fmtRate(res.win_rate_pct), cls: res.win_rate_pct >= 50 ? "tw-up" : "tw-down", sub: `獲利因子 ${res.profit_factor}` },
      { label: "均賺 / 均賠", val: `${fmtPct(res.avg_win_pct)} / ${fmtPct(res.avg_loss_pct, false)}`, cls: "text-slate-900 dark:text-white text-base sm:text-lg", sub: "單筆平均損益對比" },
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

    // 多空分段
    const rgOrder = [
      { key: "多頭", badge: "bg-rose-500/10 text-rose-600 dark:text-rose-400" },
      { key: "盤整", badge: "bg-slate-500/10 text-slate-600 dark:text-slate-300" },
      { key: "空頭", badge: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
    ];
    document.getElementById("regimeCards").innerHTML = rgOrder.map((r) => {
      const d = (res.regime_stats || {})[r.key] || { trades: 0, win_rate: null, avg_ret: null };
      return `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3 space-y-1.5">
          <div class="flex items-center justify-between"><span class="px-2 py-0.5 rounded text-xs font-semibold ${r.badge}">${r.key}段</span><span class="text-xs font-mono text-slate-400">${d.trades} 筆</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">均報酬</span><span class="font-bold font-mono ${twCls(d.avg_ret)}">${fmtPct(d.avg_ret)}</span></div>
          <div class="flex justify-between text-xs"><span class="text-slate-500">勝率</span><span class="font-semibold font-mono">${fmtRate(d.win_rate)}</span></div>
        </div>
      `;
    }).join("");

    // 月度報酬分佈
    const mList = res.monthly_returns || [];
    document.getElementById("monthlyGrid").innerHTML = mList.length ? mList.map((m) => `
      <div class="rounded-lg border border-slate-200/80 dark:border-slate-800 px-2.5 py-1.5 text-center font-mono">
        <div class="text-[10px] text-slate-400">${esc(m.ym)}</div>
        <div class="text-xs font-bold ${twCls(m.ret_pct)}">${fmtPct(m.ret_pct)}</div>
      </div>
    `).join("") : `<span class="text-xs text-slate-400">尚無月度分佈資料</span>`;

    renderHeatmap(strat.heatmap);
    renderTradesTable(res.recent_trades || []);
    renderEquityChart();
  }

  function renderHeatmap(hm) {
    const el = document.getElementById("heatmapContainer");
    if (!hm?.rows) { el.innerHTML = `<div class="text-xs text-slate-400 py-4">暫無熱力圖</div>`; return; }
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

  function renderTradesTable(trades) {
    const tbody = document.getElementById("tradesTableBody");
    const q = state.tradeQuery.trim().toLowerCase();
    const list = q ? trades.filter((t) => `${t.code} ${t.name} ${t.reason} ${t.regime}`.toLowerCase().includes(q)) : trades;
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-slate-400">查無符合條件之模擬交易紀錄</td></tr>`;
      return;
    }
    tbody.innerHTML = list.map((t) => {
      const adj = calcAdjustedTradeRet(t);
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
          <td class="py-2 px-2 font-medium whitespace-nowrap"><span class="font-mono text-slate-500 mr-1">${esc(t.code)}</span>${esc(t.name)}</td>
          <td class="py-2 px-2 font-mono text-slate-500">${esc(t.signal_date)}</td>
          <td class="py-2 px-2 font-mono">${esc(t.entry_date)}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(t.entry_px).toFixed(2)}</td>
          <td class="py-2 px-2 font-mono">${esc(t.exit_date)}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(t.exit_px).toFixed(2)}</td>
          <td class="py-2 px-2 text-xs"><span class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">${esc(t.reason)}</span></td>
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
    const curve = strat?.horizons[state.selectedHorizon]?.equity_curve || [];
    const isDark = document.documentElement.classList.contains("dark");
    const gridColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.12)";
    const textColor = isDark ? "#94a3b8" : "#475569";

    if (state.equityChart) state.equityChart.destroy();
    state.equityChart = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels: curve.map((p) => p.date),
        datasets: [
          { label: "策略淨報酬 (%)", data: curve.map((p) => p.ret_pct), borderColor: "#ef4444", borderWidth: 2, pointRadius: 0, tension: 0.2, fill: false },
          { label: "大盤基準 (%)", data: curve.map((p) => p.bench_pct ?? null), borderColor: "#38bdf8", borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0, tension: 0.2, fill: false },
          { label: "回撤 MDD (%)", data: curve.map((p) => p.dd_pct), borderColor: "#10b981", backgroundColor: "rgba(16, 185, 129, 0.18)", borderWidth: 1.2, pointRadius: 0, tension: 0.2, fill: true },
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
    const trades = strat?.horizons[state.selectedHorizon]?.recent_trades || [];
    if (!trades.length) return;
    const header = ["代號", "名稱", "訊號日", "進場日", "進場價", "出場日", "出場價", "出場原因", "環境", "調整後淨報酬(%)"];
    const lines = [header.join(",")].concat(trades.map((t) => [
      t.code, `"${t.name}"`, t.signal_date, t.entry_date, t.entry_px, t.exit_date, t.exit_px, `"${t.reason}"`, t.regime, calcAdjustedTradeRet(t)
    ].join(",")));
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

  /* ---------------- 分頁 3：自訂濾網即時沙盒 ---------------- */
  function runSandbox() {
    const sb = state.sandbox;
    if (!sb?.rows) return;
    const minF = Number(document.getElementById("sbForeign").value) || 0;
    const minT = Number(document.getElementById("sbTrust").value) || 0;
    const minVol = Number(document.getElementById("sbVol").value) || 0;
    const minVr5 = Number(document.getElementById("sbVr5").value) || 0;
    const pctMin = Number(document.getElementById("sbPctMin").value);
    const pctMax = Number(document.getElementById("sbPctMax").value);
    const horizonKey = document.getElementById("sbHorizon").value;
    const aboveMa20 = document.getElementById("sbAboveMa20").checked;
    const noEtf = document.getElementById("sbNoEtf").checked;
    const hIdx = { r1: 13, r3: 14, r5: 15, r10: 16 }[horizonKey] ?? 15;

    const roundCostStock = 0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.3;
    const roundCostEtf = 0.1425 * (state.feeDiscount / 10) * 2 + state.slippagePct * 2 + 0.1;

    const matched = [];
    let missedLocked = 0;
    for (const r of sb.rows) {
      // [0:dt, 1:code, 2:name, 3:pct, 4:vol, 5:vr5, 6:f, 7:t, 8:inst, 9:above_ma20, 10:mb_chg, 11:dt_ratio, 12:locked, 13:r1, 14:r3, 15:r5, 16:r10]
      if (noEtf && String(r[1]).startsWith("00")) continue;
      if (r[6] < minF || r[7] < minT || r[4] < minVol || r[5] < minVr5) continue;
      if (r[3] < pctMin || r[3] > pctMax) continue;
      if (aboveMa20 && r[9] !== 1) continue;
      if (r[12] === 1) { missedLocked += 1; continue; }
      const rawRet = r[hIdx];
      if (rawRet === null || rawRet === undefined) continue;
      const cost = String(r[1]).startsWith("00") ? roundCostEtf : roundCostStock;
      matched.push({ dt: r[0], code: r[1], name: r[2], pct: r[3], vol: r[4], f: r[6], t: r[7], netRet: +(rawRet - cost).toFixed(2) });
    }

    const n = matched.length;
    const wins = matched.filter((x) => x.netRet > 0).length;
    const wr = n ? (wins / n * 100) : null;
    const avgRet = n ? (matched.reduce((a, b) => a + b.netRet, 0) / n) : null;
    const sumRet = n ? matched.reduce((a, b) => a + b.netRet, 0) : 0;

    const kpis = [
      { label: "符合成交筆數", val: `${n} 筆`, cls: "text-slate-900 dark:text-white", sub: n < 30 ? "樣本 < 30 僅供參考" : "樣本達標" },
      { label: "一字漲停錯過", val: `${missedLocked} 筆`, cls: "text-amber-500", sub: "已自動剔除" },
      { label: "扣成本勝率", val: fmtRate(wr), cls: (wr ?? 0) >= 50 ? "tw-up" : "tw-down", sub: `勝 ${wins} / 負 ${n - wins}` },
      { label: "單筆平均淨報酬", val: fmtPct(avgRet), cls: twCls(avgRet), sub: "已扣手續費/稅/滑價" },
      { label: "等權累積單利", val: fmtPct(sumRet / 5), cls: twCls(sumRet), sub: "以 5 檔分倉估算" },
    ];
    document.getElementById("sandboxKpis").innerHTML = kpis.map((k) => `
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-3.5 shadow-sm">
        <div class="text-xs text-slate-500">${k.label}</div>
        <div class="mt-1 text-xl font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="mt-1 text-[11px] text-slate-400">${k.sub}</div>
      </div>
    `).join("");

    const tbody = document.getElementById("sandboxTableBody");
    const show = matched.slice(-50).reverse();
    tbody.innerHTML = show.length ? show.map((m) => `
      <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
        <td class="py-2 px-2 font-mono text-slate-500">${esc(m.dt)}</td>
        <td class="py-2 px-2 font-medium"><span class="font-mono text-slate-400 mr-1">${esc(m.code)}</span>${esc(m.name)}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.pct)}">${fmtPct(m.pct)}</td>
        <td class="py-2 px-2 font-mono text-right">${m.vol.toLocaleString()}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.f)}">${m.f.toLocaleString()}</td>
        <td class="py-2 px-2 font-mono text-right ${twCls(m.t)}">${m.t.toLocaleString()}</td>
        <td class="py-2 px-2 text-center text-xs text-emerald-500">可成交</td>
        <td class="py-2 px-2 font-mono font-bold text-right ${twCls(m.netRet)}">${fmtPct(m.netRet)}</td>
      </tr>
    `).join("") : `<tr><td colspan="8" class="py-6 text-center text-slate-400">此條件過嚴，請放寬門檻後再按「立即執行回測」</td></tr>`;
  }

  /* ---------------- 分頁 4：軌道 B 分點 DNA 與事件研究 ---------------- */
  function renderTrackB() {
    const b = state.trackB;
    if (!b) return;
    const target = b.unlock_target_days || 30;
    const pct = Math.min(100, Math.round((b.days_count / target) * 100));
    const rng = b.date_range?.length === 2 ? `${b.date_range[0]} ～ ${b.date_range[1]}` : "尚未有資料";

    document.getElementById("trackBProgressCard").innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="flex items-center gap-2">
            <h2 class="text-base font-bold">主站 v6.6 冷備份唯讀同步進度</h2>
            <span class="px-2 py-0.5 rounded-full text-xs font-semibold ${b.sample_warning ? "bg-amber-500/15 text-amber-600 dark:text-amber-300" : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"}">
              ${b.sample_warning ? "樣本累積中／僅供參考" : "樣本達標（≥30天）"}
            </span>
          </div>
          <p class="text-xs text-slate-500 dark:text-slate-400 mt-1">
            已同步 <strong>${b.days_count}</strong> 個交易日（${rng}）· 每日 22:00 自動更新，滿 30 天自動解鎖高信度統計。
          </p>
        </div>
        <div class="text-right font-mono">
          <div class="text-xl font-bold">${b.days_count} / ${target} <span class="text-xs font-normal text-slate-400">天</span></div>
          <div class="text-[11px] text-slate-400">完成度 ${pct}%</div>
        </div>
      </div>
      <div class="w-full h-2.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
        <div class="h-full rounded-full bg-gradient-to-r from-rose-500 to-amber-500 transition-all" style="width:${pct}%"></div>
      </div>
    `;

    renderBrokerTable();
    renderCobuyAndEvents();
  }

  function renderBrokerTable() {
    const b = state.trackB;
    const rawList = (state.excludeEtf && b.brokers_no_etf) ? b.brokers_no_etf : (b.brokers || []);
    const q = state.brokerQuery.trim().toLowerCase();
    const list = q ? rawList.filter((x) => `${x.name} ${x.role} ${x.hq || ""}`.toLowerCase().includes(q)) : rawList;

    const tbody = document.getElementById("brokerTableBody");
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-slate-400">尚無符合條件之 VIP 分點統計</td></tr>`;
      return;
    }

    tbody.innerHTML = list.map((br) => {
      const codeStr = (br.hq || br.b) ? `<span class="text-[11px] font-mono text-slate-400 ml-1">${esc(br.hq)}-${esc(br.b)}</span>` : "";
      const dumpCls = br.reverse_dump_pct !== null && br.reverse_dump_pct >= 60 ? "text-amber-600 dark:text-amber-400 font-bold" : "";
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
          <td class="py-2.5 px-2 font-mono text-right">${br.buy_events} 筆</td>
          <td class="py-2.5 px-2 font-mono text-right ${dumpCls}">${fmtRate(br.reverse_dump_pct)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${fmtRate(br.open_high_close_low_pct)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t1_avg_ret)}">${fmtPct(br.t1_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t3_avg_ret)}">${fmtPct(br.t3_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twCls(br.t5_avg_ret)}">${fmtPct(br.t5_avg_ret)}</td>
          <td class="py-2.5 px-2 text-center">
            <span class="px-2 py-0.5 rounded-full text-[11px] ${br.low_sample ? "bg-amber-500/15 text-amber-600 dark:text-amber-300" : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"}">
              ${br.low_sample ? "累積中(<30)" : "達標"}
            </span>
          </td>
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

  function renderCobuyAndEvents() {
    const b = state.trackB;
    const cobuy = (state.excludeEtf && b.cobuy_no_etf) ? b.cobuy_no_etf : (b.cobuy_top || []);
    document.getElementById("cobuyList").innerHTML = cobuy.length ? cobuy.map((c) => `
      <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div>
          <div class="font-semibold">${esc(c.pair)}</div>
          <div class="text-[11px] text-slate-400">聯手 ${c.count} 次 ${c.low_sample ? "· 樣本 < 30 僅供參考" : ""}</div>
        </div>
        <div class="flex items-center gap-3 font-mono">
          <span>T+1 <strong class="${twCls(c.t1_avg_ret)}">${fmtPct(c.t1_avg_ret)}</strong></span>
          <span>T+3 <strong class="${twCls(c.t3_avg_ret)}">${fmtPct(c.t3_avg_ret)}</strong></span>
        </div>
      </div>
    `).join("") : `<div class="text-xs text-slate-400 py-4 text-center">累積中，待 2 家以上 VIP 分點同日聯手買超後自動呈現</div>`;

    const evMap = b.events || {};
    const evList = Object.values(evMap);
    document.getElementById("eventStudyCards").innerHTML = evList.map((d) => `
      <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3.5 space-y-2">
        <div class="flex items-center justify-between">
          <span class="font-bold text-sm">${esc(d.label || "事件")}</span>
          <span class="text-xs font-mono text-slate-400">${d.count} 筆</span>
        </div>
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
    document.getElementById("tabBtnSandbox").addEventListener("click", () => setTab("sandbox"));
    document.getElementById("tabBtnTrackB").addEventListener("click", () => setTab("trackB"));

    const feeSlider = document.getElementById("feeDiscSlider");
    const slipSlider = document.getElementById("slipSlider");
    const updateCost = () => {
      state.feeDiscount = Number(feeSlider.value);
      state.slippagePct = Number(slipSlider.value);
      document.getElementById("feeDiscVal").textContent = `${state.feeDiscount.toFixed(1)} 折`;
      document.getElementById("slipVal").textContent = `${state.slippagePct.toFixed(2)}%`;
      renderDeep();
      runSandbox();
    };
    feeSlider?.addEventListener("input", updateCost);
    slipSlider?.addEventListener("input", updateCost);
    document.getElementById("resetCostBtn")?.addEventListener("click", () => {
      feeSlider.value = "2.8";
      slipSlider.value = "0.2";
      updateCost();
    });

    document.getElementById("tradeSearch")?.addEventListener("input", (e) => {
      state.tradeQuery = e.target.value || "";
      const s = getCurrentStrategy();
      if (s) renderTradesTable(s.horizons[state.selectedHorizon]?.recent_trades || []);
    });
    document.getElementById("exportCsvBtn")?.addEventListener("click", exportCurrentTradesCsv);
    document.getElementById("runSandboxBtn")?.addEventListener("click", runSandbox);

    document.getElementById("brokerSearch")?.addEventListener("input", (e) => {
      state.brokerQuery = e.target.value || "";
      renderBrokerTable();
    });
    document.getElementById("brokerExcludeEtf")?.addEventListener("change", (e) => {
      state.excludeEtf = e.target.checked;
      renderBrokerTable();
      renderCobuyAndEvents();
    });

    setTab("rank");
    initData();
  });
})();
