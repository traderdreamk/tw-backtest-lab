/* 台股籌碼與分點回測實驗室 — 前端主程式 (v1.0) */
(function () {
  "use strict";

  const state = {
    activeTab: "A",
    trackA: null,
    trackB: null,
    selectedStrategyId: null,
    selectedHorizon: "T+5",
    brokerQuery: "",
    chartInstance: null,
  };

  /* ---------------- 安全工具函式 ---------------- */
  function safeStorageGet(key, fallback) {
    try {
      const val = window.localStorage.getItem(key);
      return val !== null ? val : fallback;
    } catch (_e) {
      return fallback;
    }
  }

  function safeStorageSet(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (_e) {
      // 隱私瀏覽或權限受限時靜默略過
    }
  }

  function fmtPct(v, showPlus = true) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const num = Number(v);
    const sign = showPlus && num > 0 ? "+" : "";
    return `${sign}${num.toFixed(2)}%`;
  }

  function fmtRate(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    return `${Number(v).toFixed(1)}%`;
  }

  function twColorClass(v) {
    if (v === null || v === undefined || Number.isNaN(Number(v)) || Number(v) === 0) return "tw-flat";
    return Number(v) > 0 ? "tw-up" : "tw-down";
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /* ---------------- 深淺色主題切換 ---------------- */
  function applyTheme(mode) {
    const html = document.documentElement;
    const icon = document.getElementById("themeIcon");
    if (mode === "light") {
      html.classList.remove("dark");
      if (icon) icon.textContent = "🌙 深色";
    } else {
      html.classList.add("dark");
      if (icon) icon.textContent = "☀️ 淺色";
    }
    safeStorageSet("tw_lab_theme", mode);
    if (state.trackA && state.activeTab === "A") {
      renderEquityChart();
    }
  }

  function initTheme() {
    const saved = safeStorageGet("tw_lab_theme", "dark");
    applyTheme(saved);
    const btn = document.getElementById("themeToggle");
    if (btn) {
      btn.addEventListener("click", () => {
        const isDark = document.documentElement.classList.contains("dark");
        applyTheme(isDark ? "light" : "dark");
      });
    }
  }

  /* ---------------- 載入真實資料或離線示範 ---------------- */
  async function loadJsonSafe(url) {
    try {
      const resp = await fetch(`${url}?t=${Date.now()}`, { cache: "no-store" });
      if (!resp.ok) return null;
      return await resp.json();
    } catch (_e) {
      return null;
    }
  }

  async function initData() {
    const [realA, realB] = await Promise.all([
      loadJsonSafe("data/results/summary.json"),
      loadJsonSafe("data/results/track_b.json"),
    ]);

    state.trackA = realA && realA.ready && realA.strategies && realA.strategies.length > 0
      ? realA
      : window.DEMO_TRACK_A;

    state.trackB = realB && typeof realB.days_count === "number"
      ? realB
      : window.DEMO_TRACK_B;

    if (state.trackA.strategies && state.trackA.strategies.length > 0) {
      state.selectedStrategyId = state.trackA.strategies[0].id;
    }

    renderStatusBanner(realA);
    renderTrackA();
    renderTrackB();
  }

  function renderStatusBanner(realA) {
    const banner = document.getElementById("statusBanner");
    const textEl = document.getElementById("statusText");
    const metaEl = document.getElementById("statusMeta");
    const a = state.trackA;

    if (a.is_demo) {
      banner.className = "rounded-xl border border-amber-300 dark:border-amber-700/70 bg-amber-50 dark:bg-amber-950/30 text-amber-900 dark:text-amber-200 px-4 py-3 text-xs sm:text-sm flex flex-wrap items-center justify-between gap-2";
      const extraMsg = realA && !realA.ready && realA.message ? `（${realA.message}）` : "";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-amber-500"></span><span><strong>預覽模式（離線示範資料）</strong>：尚未累積滿 25 個真實交易日${escapeHtml(extraMsg)}，待自動排程回補完成後將自動切換為真實數據。</span>`;
      metaEl.textContent = "DEMO MODE";
    } else {
      banner.className = "rounded-xl border border-emerald-300/80 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200 px-4 py-3 text-xs sm:text-sm flex flex-wrap items-center justify-between gap-2";
      const rangeStr = a.date_range && a.date_range.length === 2 ? `${a.date_range[0]} ～ ${a.date_range[1]}` : "—";
      textEl.innerHTML = `<span class="inline-block w-2 h-2 rounded-full bg-emerald-500"></span><span><strong>真實歷史回測資料</strong>：已載入 ${a.days_count} 個交易日（${rangeStr}）</span>`;
      metaEl.textContent = `更新時間：${a.generated_at}`;
    }
  }

  /* ---------------- 頁籤切換 ---------------- */
  function setTab(tab) {
    state.activeTab = tab;
    const btnA = document.getElementById("tabBtnA");
    const btnB = document.getElementById("tabBtnB");
    const panelA = document.getElementById("panelA");
    const panelB = document.getElementById("panelB");

    const activeCls = "px-4 py-2 rounded-lg text-sm font-semibold transition bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm";
    const idleCls = "px-4 py-2 rounded-lg text-sm font-semibold transition text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white";

    if (tab === "A") {
      btnA.className = activeCls;
      btnB.className = idleCls;
      btnA.setAttribute("aria-selected", "true");
      btnB.setAttribute("aria-selected", "false");
      panelA.classList.remove("hidden");
      panelB.classList.add("hidden");
      renderEquityChart();
    } else {
      btnB.className = activeCls;
      btnA.className = idleCls;
      btnB.setAttribute("aria-selected", "true");
      btnA.setAttribute("aria-selected", "false");
      panelB.classList.remove("hidden");
      panelA.classList.add("hidden");
    }
  }

  /* ---------------- 軌道 A 繪製 ---------------- */
  function getCurrentStrategy() {
    const list = state.trackA?.strategies || [];
    return list.find((s) => s.id === state.selectedStrategyId) || list[0];
  }

  function renderTrackA() {
    const a = state.trackA;
    if (!a || !a.strategies || a.strategies.length === 0) return;

    // 1. 策略按鈕
    const pillsEl = document.getElementById("strategyPills");
    pillsEl.innerHTML = a.strategies.map((s) => {
      const active = s.id === state.selectedStrategyId;
      const cls = active
        ? "px-3 py-1.5 rounded-xl text-xs sm:text-sm font-semibold bg-rose-600 text-white shadow-sm"
        : "px-3 py-1.5 rounded-xl text-xs sm:text-sm font-medium bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700";
      return `<button type="button" data-sid="${escapeHtml(s.id)}" class="${cls} transition">${escapeHtml(s.name)} <span class="opacity-75 text-[11px]">${escapeHtml(s.tag)}</span></button>`;
    }).join("");

    pillsEl.querySelectorAll("button[data-sid]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedStrategyId = btn.getAttribute("data-sid");
        renderTrackA();
      });
    });

    // 2. 持有週期按鈕
    const horizons = ["T+1", "T+3", "T+5", "T+10"];
    const hEl = document.getElementById("horizonPills");
    hEl.innerHTML = horizons.map((h) => {
      const active = h === state.selectedHorizon;
      const cls = active
        ? "px-3 py-1 rounded-lg text-xs sm:text-sm font-semibold bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm"
        : "px-3 py-1 rounded-lg text-xs sm:text-sm font-medium text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white";
      return `<button type="button" data-h="${h}" class="${cls} transition">${h}</button>`;
    }).join("");

    hEl.querySelectorAll("button[data-h]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedHorizon = btn.getAttribute("data-h");
        renderTrackA();
      });
    });

    const strat = getCurrentStrategy();
    const res = strat.horizons[state.selectedHorizon];

    // 3. 策略條件描述與交易參數
    document.getElementById("strategyDescBox").innerHTML = `
      <div><span class="font-semibold text-slate-800 dark:text-slate-100">篩選條件：</span>${escapeHtml(strat.desc)}</div>
      <span class="px-2 py-0.5 rounded-md text-xs font-medium bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300">${escapeHtml(strat.tag)}</span>
    `;

    const cfg = a.config || {};
    document.getElementById("costParamsBar").innerHTML = `
      <span>進場：<strong>T+1 開盤價</strong>（剔除一字漲停）</span>
      <span>手續費：<strong>0.1425% × ${(cfg.fee_discount * 10).toFixed(1)} 折</strong>（低消 ${cfg.min_fee} 元）</span>
      <span>證交稅：<strong>現股 0.3% / ETF 0.1%</strong></span>
      <span>單邊滑價：<strong>${(cfg.slippage * 100).toFixed(1)}%</strong></span>
      <span>風控：<strong>停損 ${cfg.stop_loss_pct}% / 停利 +${cfg.take_profit_pct}% / 上限 ${cfg.max_positions} 檔</strong></span>
    `;

    // 4. 樣本數不足提示
    const warnEl = document.getElementById("sampleWarningA");
    if (res.low_sample) {
      warnEl.classList.remove("hidden");
      warnEl.textContent = `⚠️ 樣本數提醒：此條件組合目前僅觸發 ${res.trades} 筆交易（低於 30 筆統計門檻），勝率與報酬率僅供初步觀察參考，請勿過度解讀。`;
    } else {
      warnEl.classList.add("hidden");
    }

    // 5. KPI 卡片
    const kpis = [
      { label: "累計淨報酬率", val: fmtPct(res.total_ret_pct), cls: twColorClass(res.total_ret_pct), sub: `單筆均報酬 ${fmtPct(res.avg_ret_pct)}` },
      { label: "最大回撤 (MDD)", val: fmtPct(res.mdd_pct, false), cls: "tw-down", sub: "過程最大資金回檔" },
      { label: "交易勝率", val: fmtRate(res.win_rate_pct), cls: res.win_rate_pct >= 50 ? "tw-up" : "tw-down", sub: `獲利因子 ${res.profit_factor}` },
      { label: "總成交筆數", val: `${res.trades} 筆`, cls: "text-slate-900 dark:text-white", sub: res.low_sample ? "樣本 < 30 筆" : "樣本達標 (≥30)" },
      { label: "一字漲停錯過", val: `${res.missed_limit_up} 筆`, cls: "text-amber-600 dark:text-amber-400", sub: "隔日開盤鎖死買不到" },
      { label: "研究區間", val: `${a.days_count} 天`, cls: "text-slate-900 dark:text-white", sub: a.date_range ? `${a.date_range[0].slice(5)}~${a.date_range[1].slice(5)}` : "—" },
    ];

    document.getElementById("kpiGridA").innerHTML = kpis.map((k) => `
      <div class="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 p-3.5 shadow-sm">
        <div class="text-xs text-slate-500 dark:text-slate-400">${k.label}</div>
        <div class="mt-1 text-xl sm:text-2xl font-bold font-mono ${k.cls}">${k.val}</div>
        <div class="mt-1 text-[11px] text-slate-400 dark:text-slate-500">${k.sub}</div>
      </div>
    `).join("");

    // 6. 多空頭分段卡片
    const rgOrder = [
      { key: "多頭", badge: "bg-rose-500/10 text-rose-600 dark:text-rose-400" },
      { key: "盤整", badge: "bg-slate-500/10 text-slate-600 dark:text-slate-300" },
      { key: "空頭", badge: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
    ];
    document.getElementById("regimeCards").innerHTML = rgOrder.map((r) => {
      const d = (res.regime_stats || {})[r.key] || { trades: 0, win_rate: null, avg_ret: null };
      return `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3 space-y-2">
          <div class="flex items-center justify-between">
            <span class="px-2 py-0.5 rounded-md text-xs font-semibold ${r.badge}">${r.key}段</span>
            <span class="text-xs font-mono text-slate-400">${d.trades} 筆</span>
          </div>
          <div class="flex items-baseline justify-between">
            <span class="text-xs text-slate-500">單筆均報酬</span>
            <span class="text-base font-bold font-mono ${twColorClass(d.avg_ret)}">${fmtPct(d.avg_ret)}</span>
          </div>
          <div class="flex items-baseline justify-between">
            <span class="text-xs text-slate-500">勝率</span>
            <span class="text-sm font-semibold font-mono">${fmtRate(d.win_rate)}</span>
          </div>
        </div>
      `;
    }).join("");

    // 7. 2D 參數敏感度熱力圖
    renderHeatmap(strat.heatmap);

    // 8. 近期交易明細
    const tbody = document.getElementById("tradesTableBody");
    const trades = res.recent_trades || [];
    if (trades.length === 0) {
      tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-slate-400">此條件組合尚無已完成之模擬交易紀錄</td></tr>`;
    } else {
      tbody.innerHTML = trades.map((t) => `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
          <td class="py-2 px-2 font-medium whitespace-nowrap"><span class="font-mono text-slate-500 dark:text-slate-400 mr-1">${escapeHtml(t.code)}</span>${escapeHtml(t.name)}</td>
          <td class="py-2 px-2 font-mono text-slate-500 dark:text-slate-400">${escapeHtml(t.signal_date)}</td>
          <td class="py-2 px-2 font-mono">${escapeHtml(t.entry_date)}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(t.entry_px).toFixed(2)}</td>
          <td class="py-2 px-2 font-mono">${escapeHtml(t.exit_date)}</td>
          <td class="py-2 px-2 font-mono text-right">${Number(t.exit_px).toFixed(2)}</td>
          <td class="py-2 px-2 text-xs"><span class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">${escapeHtml(t.reason)}</span></td>
          <td class="py-2 px-2 text-xs">${escapeHtml(t.regime)}</td>
          <td class="py-2 px-2 font-mono font-bold text-right ${twColorClass(t.net_ret)}">${fmtPct(t.net_ret)}</td>
        </tr>
      `).join("");
    }

    // 9. 權益曲線
    renderEquityChart();
  }

  function renderHeatmap(hm) {
    const el = document.getElementById("heatmapContainer");
    if (!hm || !hm.rows) {
      el.innerHTML = `<div class="text-xs text-slate-400 py-4">暫無熱力圖資料</div>`;
      return;
    }
    const headers = hm.x_labels.map((x) => `<th class="py-1.5 px-2 text-center font-mono text-xs text-slate-500">${escapeHtml(x)}</th>`).join("");
    const rowsHtml = hm.rows.map((r) => {
      const cells = r.cells.map((c) => {
        let bg = "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300";
        if (c.ret >= 15) bg = "bg-rose-600 text-white";
        else if (c.ret >= 6) bg = "bg-rose-500/80 text-white";
        else if (c.ret > 0) bg = "bg-rose-500/20 text-rose-700 dark:text-rose-300";
        else if (c.ret <= -10) bg = "bg-emerald-700 text-white";
        else if (c.ret < 0) bg = "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300";
        return `
          <td class="p-1">
            <div class="rounded-lg py-2 px-1.5 text-center ${bg}" title="MDD ${c.mdd}%｜${c.trades}筆">
              <div class="font-mono font-bold text-xs">${fmtPct(c.ret)}</div>
              <div class="text-[10px] opacity-80 font-mono">MDD ${c.mdd}%</div>
            </div>
          </td>`;
      }).join("");
      return `<tr><td class="py-1.5 px-2 font-mono text-xs text-slate-500 whitespace-nowrap">停損 ${r.stop_loss}%</td>${cells}</tr>`;
    }).join("");

    el.innerHTML = `
      <table class="w-full border-collapse min-w-[360px]">
        <thead><tr><th class="py-1.5 px-2 text-left text-xs text-slate-400">停損 ＼ 持有</th>${headers}</tr></thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;
  }

  function renderEquityChart() {
    const canvas = document.getElementById("equityChart");
    if (!canvas || typeof Chart === "undefined") return;
    const strat = getCurrentStrategy();
    if (!strat) return;
    const curve = strat.horizons[state.selectedHorizon]?.equity_curve || [];

    const isDark = document.documentElement.classList.contains("dark");
    const gridColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.12)";
    const textColor = isDark ? "#94a3b8" : "#475569";

    if (state.chartInstance) {
      state.chartInstance.destroy();
    }

    state.chartInstance = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels: curve.map((p) => p.date),
        datasets: [
          {
            label: "累計報酬 (%)",
            data: curve.map((p) => p.ret_pct),
            borderColor: "#ef4444",
            backgroundColor: "rgba(239, 68, 68, 0.08)",
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.2,
            fill: false,
          },
          {
            label: "回撤 MDD (%)",
            data: curve.map((p) => p.dd_pct),
            borderColor: "#10b981",
            backgroundColor: "rgba(16, 185, 129, 0.18)",
            borderWidth: 1.5,
            pointRadius: 0,
            tension: 0.2,
            fill: true,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${fmtPct(ctx.parsed.y)}`,
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: textColor, maxTicksLimit: 8, font: { size: 11 } },
          },
          y: {
            grid: { color: gridColor },
            ticks: {
              color: textColor,
              font: { size: 11 },
              callback: (v) => `${v}%`,
            },
          },
        },
      },
    });
  }

  /* ---------------- 軌道 B 繪製 ---------------- */
  function renderTrackB() {
    const b = state.trackB;
    if (!b) return;

    const target = b.unlock_target_days || 30;
    const pct = Math.min(100, Math.round((b.days_count / target) * 100));
    const rangeStr = b.date_range && b.date_range.length === 2 ? `${b.date_range[0]} ～ ${b.date_range[1]}` : "尚未有資料";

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
            已唯讀同步 <strong>${b.days_count}</strong> 個交易日（${rangeStr}）· 每日 22:00 自動隨主站冷備份成長，滿 30 天自動解鎖高信度分點 DNA 統計。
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

    // 共同買超組合
    const cobuyEl = document.getElementById("cobuyList");
    const cobuy = b.cobuy_top || [];
    if (cobuy.length === 0) {
      cobuyEl.innerHTML = `<div class="text-xs text-slate-400 py-4 text-center">冷備份天數累積中，待 2 家以上 VIP 分點同日買超後自動呈現</div>`;
    } else {
      cobuyEl.innerHTML = cobuy.map((c) => `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm">
          <div>
            <div class="font-semibold">${escapeHtml(c.pair)}</div>
            <div class="text-[11px] text-slate-400">聯手次數：${c.count} 次 ${c.low_sample ? "· 樣本 < 30 僅供參考" : ""}</div>
          </div>
          <div class="flex items-center gap-4 font-mono text-xs">
            <div><span class="text-slate-400">T+1 </span><span class="font-bold ${twColorClass(c.t1_avg_ret)}">${fmtPct(c.t1_avg_ret)}</span></div>
            <div><span class="text-slate-400">T+3 </span><span class="font-bold ${twColorClass(c.t3_avg_ret)}">${fmtPct(c.t3_avg_ret)}</span></div>
            <div><span class="text-slate-400">勝率 </span><span class="font-semibold">${fmtRate(c.t3_win_rate)}</span></div>
          </div>
        </div>
      `).join("");
    }

    // 注意／處置事件研究
    const ev = b.events || {};
    const evCards = [
      { key: "notice", title: "注意股（Notice）", desc: "收盤列注意後隔日開盤進場統計" },
      { key: "disposal", title: "處置股（Disposal）", desc: "列分盤交易處置後統計" },
    ];
    document.getElementById("eventStudyCards").innerHTML = evCards.map((item) => {
      const d = ev[item.key] || { count: 0, t1_avg_ret: null, t3_avg_ret: null, t5_avg_ret: null, low_sample: true };
      return `
        <div class="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3.5 space-y-2">
          <div class="flex items-center justify-between">
            <span class="font-bold text-sm">${item.title}</span>
            <span class="text-xs font-mono text-slate-400">${d.count} 筆</span>
          </div>
          <p class="text-[11px] text-slate-400">${item.desc}</p>
          <div class="grid grid-cols-3 gap-2 pt-1 text-center font-mono">
            <div class="rounded-lg bg-white dark:bg-slate-900 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+1</div>
              <div class="text-xs font-bold ${twColorClass(d.t1_avg_ret)}">${fmtPct(d.t1_avg_ret)}</div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+3</div>
              <div class="text-xs font-bold ${twColorClass(d.t3_avg_ret)}">${fmtPct(d.t3_avg_ret)}</div>
            </div>
            <div class="rounded-lg bg-white dark:bg-slate-900 py-1.5 border border-slate-200/60 dark:border-slate-800">
              <div class="text-[10px] text-slate-400">T+5</div>
              <div class="text-xs font-bold ${twColorClass(d.t5_avg_ret)}">${fmtPct(d.t5_avg_ret)}</div>
            </div>
          </div>
          ${d.low_sample ? `<div class="text-[11px] text-amber-600 dark:text-amber-400">※ 樣本 < 30 筆，僅供觀察</div>` : ""}
        </div>
      `;
    }).join("");
  }

  function renderBrokerTable() {
    const tbody = document.getElementById("brokerTableBody");
    const list = state.trackB?.brokers || [];
    const q = state.brokerQuery.trim().toLowerCase();
    const filtered = q
      ? list.filter((x) => `${x.name} ${x.role} ${x.brokerCode}`.toLowerCase().includes(q))
      : list;

    if (filtered.length === 0) {
      tbody.innerHTML = `<tr><td colspan="9" class="py-6 text-center text-slate-400">尚無符合條件之 VIP 分點統計資料</td></tr>`;
      return;
    }

    tbody.innerHTML = filtered.map((br) => {
      const dumpBadge = br.reverse_dump_pct !== null && br.reverse_dump_pct >= 60
        ? "text-amber-600 dark:text-amber-400 font-bold"
        : "";
      return `
        <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
          <td class="py-2.5 px-2 font-semibold whitespace-nowrap">${escapeHtml(br.name)}</td>
          <td class="py-2.5 px-2"><span class="px-2 py-0.5 rounded-md text-xs bg-slate-100 dark:bg-slate-800">${escapeHtml(br.role)}</span></td>
          <td class="py-2.5 px-2 font-mono text-right">${br.buy_events} 筆</td>
          <td class="py-2.5 px-2 font-mono text-right ${dumpBadge}">${fmtRate(br.reverse_dump_pct)}</td>
          <td class="py-2.5 px-2 font-mono text-right">${fmtRate(br.open_high_close_low_pct)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twColorClass(br.t1_avg_ret)}">${fmtPct(br.t1_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twColorClass(br.t3_avg_ret)}">${fmtPct(br.t3_avg_ret)}</td>
          <td class="py-2.5 px-2 font-mono font-bold text-right ${twColorClass(br.t5_avg_ret)}">${fmtPct(br.t5_avg_ret)}</td>
          <td class="py-2.5 px-2 text-center">
            <span class="px-2 py-0.5 rounded-full text-[11px] ${br.low_sample ? "bg-amber-500/15 text-amber-600 dark:text-amber-300" : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"}">
              ${br.low_sample ? "累積中(<30)" : "達標"}
            </span>
          </td>
        </tr>
      `;
    }).join("");
  }

  /* ---------------- 啟動 ---------------- */
  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    document.getElementById("tabBtnA").addEventListener("click", () => setTab("A"));
    document.getElementById("tabBtnB").addEventListener("click", () => setTab("B"));
    const searchInput = document.getElementById("brokerSearch");
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        state.brokerQuery = e.target.value || "";
        renderBrokerTable();
      });
    }
    setTab("A");
    initData();
  });
})();
