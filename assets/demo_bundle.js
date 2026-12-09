/* v3.5 離線示範資料包（當真實資料尚未產出時自動啟用預覽） */
(function () {
  function makeCurve(points, baseRet, ddFloor) {
    const out = [];
    const start = new Date("2025-12-10");
    let cur = 0, bench = 0, peak = 0;
    for (let i = 0; i < points; i++) {
      const d = new Date(start.getTime() + i * 7 * 86400000);
      cur = +(cur + Math.sin(i * 0.45) * 2.0 + baseRet / points).toFixed(2);
      bench = +(bench + Math.cos(i * 0.35) * 1.1 + 8.5 / points).toFixed(2);
      if (cur > peak) peak = cur;
      out.push({ date: d.toISOString().slice(0, 10), ret_pct: cur, bench_pct: bench, dd_pct: +Math.max(ddFloor, cur - peak).toFixed(2) });
    }
    return out;
  }

  const cfg = {
    initial_capital: 1000000, max_positions: 5, fee_rate: 0.001425, fee_discount: 0.28,
    min_fee: 20, tax_stock: 0.003, tax_etf: 0.001, slippage: 0.002,
    stop_loss_pct: -7.0, take_profit_pct: 15.0, min_price: 10.0, min_turnover_twd: 20000000,
    corp_action_gap_pct: -10.5, horizons: [1, 3, 5, 10],
  };

  function makeHorizon(base, h, idx, filtered) {
    const mult = [0.45, 0.85, 1.0, 1.25][idx] * (filtered ? 0.92 : 1.0);
    const total = +(base.ret * mult).toFixed(2);
    const mdd = +(base.mdd * (0.65 + idx * 0.15) * (filtered ? 0.68 : 1.0)).toFixed(2);
    const trades = Math.max(15, Math.round(base.trades * (1.25 - idx * 0.12) * (filtered ? 0.82 : 1.0)));
    const cagr = +(total * 1.03).toFixed(2);
    const calmar = mdd < -0.1 ? +(cagr / Math.abs(mdd)).toFixed(2) : 0;
    return {
      total_ret_pct: total, cagr_pct: cagr, mdd_pct: mdd, calmar_ratio: calmar,
      win_rate_pct: +(base.wr + (idx - 1) * 1.6 + (filtered ? 2.1 : 0)).toFixed(1),
      avg_ret_pct: +(total / trades * 4.5).toFixed(2), avg_win_pct: 4.8, avg_loss_pct: -3.1,
      profit_factor: +(base.pf + (idx - 1) * 0.08 + (filtered ? 0.14 : 0)).toFixed(2),
      sharpe_est: +(1.1 + idx * 0.15 + (filtered ? 0.25 : 0)).toFixed(2),
      max_losing_streak: Math.max(2, 5 - (filtered ? 1 : 0)),
      half_kelly_pct: +(Math.max(4, Math.min(22, (base.wr - 42) * 0.9))).toFixed(1),
      trades, missed_limit_up: Math.max(1, Math.round(trades * 0.06)),
      corp_action_skipped: 2, skipped_bear: filtered ? 12 : 0, low_sample: trades < 30,
      regime_stats: {
        "多頭": { trades: Math.round(trades * 0.52), win_rate: +(base.wr + 6.5).toFixed(1), avg_ret: +(1.9 + idx * 0.4).toFixed(2) },
        "盤整": { trades: Math.round(trades * 0.30), win_rate: +(base.wr - 2.0).toFixed(1), avg_ret: +(0.4 + idx * 0.15).toFixed(2) },
        "空頭": { trades: filtered ? 0 : Math.round(trades * 0.18), win_rate: filtered ? null : +(base.wr - 11.0).toFixed(1), avg_ret: filtered ? null : +(-1.3 - idx * 0.2).toFixed(2) },
      },
      walk_forward: {
        split_date: "2026-06-08",
        first_half: { trades: Math.round(trades / 2), win_rate: +(base.wr + 1.0).toFixed(1), avg_ret: 1.25 },
        second_half: { trades: Math.round(trades / 2), win_rate: +(base.wr - 0.5).toFixed(1), avg_ret: 0.95 },
        verdict: "前後段皆正報酬（相對穩健）",
      },
      monthly_returns: [
        { ym: "2026-08", ret_pct: 2.4 }, { ym: "2026-09", ret_pct: filtered ? -0.5 : -1.8 },
        { ym: "2026-10", ret_pct: 4.1 }, { ym: "2026-11", ret_pct: 3.2 }, { ym: "2026-12", ret_pct: 1.6 },
      ],
      equity_curve: makeCurve(48, total, mdd),
      recent_trades: [
        { code: "2330", name: "台積電（示範）", signal_date: "2026-11-24", entry_date: "2026-11-25", entry_px: 1025, exit_date: "2026-12-02", exit_px: 1065, raw_ret: 3.9, net_ret: 3.12, is_etf: false, reason: `T+${h}收盤`, regime: "多頭" },
        { code: "3231", name: "緯創（示範）", signal_date: "2026-11-10", entry_date: "2026-11-11", entry_px: 118, exit_date: "2026-11-18", exit_px: 127.5, raw_ret: 8.05, net_ret: 7.26, is_etf: false, reason: `T+${h}收盤`, regime: "多頭" },
      ],
    };
  }

  function makeStrat(id, group, name, tag, desc, base) {
    const hMap = {}, hFilt = {};
    [1, 3, 5, 10].forEach((h, idx) => {
      hMap[`T+${h}`] = makeHorizon(base, h, idx, false);
      hFilt[`T+${h}`] = makeHorizon(base, h, idx, true);
    });
    return {
      id, group, name, tag, desc, horizons: hMap, horizons_filtered: hFilt,
      heatmap: {
        x_labels: ["T+1", "T+3", "T+5", "T+10"],
        rows: [-4, -7, -10, -15].map((sl, rIdx) => ({
          stop_loss: sl,
          cells: [1, 3, 5, 10].map((h, cIdx) => ({
            ret: +(base.ret * (0.45 + cIdx * 0.25) * (0.85 + rIdx * 0.08)).toFixed(2),
            mdd: +(base.mdd * (0.7 + rIdx * 0.12)).toFixed(2),
            trades: hMap[`T+${h}`].trades,
          })),
        })),
      },
    };
  }

  const demoDates = Array.from({ length: 40 }, (_, i) => new Date(new Date("2026-10-15").getTime() + i * 86400000).toISOString().slice(0, 10));
  const stratDefs = [
    ["main_first_limit", "主站動能", "底部放量首根漲停", "主站動能", "對齊主站 first_limit：底部首根漲停＋量比放大", { ret: 21.5, mdd: -12.4, wr: 52.0, pf: 1.54, trades: 58 }],
    ["main_all_limit", "主站動能", "高人氣鎖漲停", "主站動能", "對齊主站 all_limit：成交值 ≥ 1 億收盤鎖漲停", { ret: 15.6, mdd: -14.2, wr: 49.5, pf: 1.32, trades: 72 }],
    ["main_vol_attack", "主站動能", "放量長紅轉強", "主站動能", "對齊主站 vol_attack：漲 ≥ 4%、量 ≥ 1500 張、值 ≥ 2 億", { ret: 16.8, mdd: -10.5, wr: 53.5, pf: 1.46, trades: 66 }],
    ["main_jin_bao_yin", "主站動能", "金包銀續攻", "主站動能", "對齊主站 jin_bao_yin：長紅隔日開高量縮洗盤守實體", { ret: 19.2, mdd: -8.3, wr: 57.8, pf: 1.65, trades: 42 }],
    ["inst_sync_breakout", "籌碼波段", "土洋合買突破", "波段主流", "外資與投信同日淨買超合計 > 500 張、收紅站上 20 日線", { ret: 18.4, mdd: -9.6, wr: 54.2, pf: 1.48, trades: 64 }],
    ["trust_streak_start", "籌碼波段", "投信連買初起", "認養波段", "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%", { ret: 14.2, mdd: -8.1, wr: 56.0, pf: 1.52, trades: 52 }],
    ["volume_surge_momentum", "籌碼波段", "爆量長紅動能", "短線追強", "漲幅 4%～8.5%、爆量 2.5 倍、創 20 日新高、法人買超", { ret: 9.8, mdd: -13.5, wr: 48.5, pf: 1.18, trades: 78 }],
    ["foreign_pullback_buy", "籌碼波段", "外資回頭低接", "均線回測", "20 日線 > 60 日線、拉回守月線、外資買超 > 300 張", { ret: 12.6, mdd: -6.8, wr: 55.4, pf: 1.44, trades: 46 }],
    ["chip_squeeze_turn", "籌碼波段", "籌碼集中轉強", "潛伏轉折", "近 5 日三大法人買超 > 1,000 張、量縮整理轉強", { ret: 15.9, mdd: -7.4, wr: 57.1, pf: 1.61, trades: 38 }],
    ["triple_inst_resonance", "籌碼波段", "三法人同步起漲", "強勢共振", "外資、投信、自營同日淨買超合計 > 800 張", { ret: 16.5, mdd: -8.9, wr: 55.0, pf: 1.50, trades: 44 }],
    ["quiet_new_high", "籌碼波段", "溫和量創高惜售", "低滑價波段", "創 20 日新高、量比溫和 0.9～1.8 倍、法人買超", { ret: 17.2, mdd: -6.4, wr: 58.3, pf: 1.68, trades: 41 }],
    ["margin_drop_inst_buy", "籌碼波段", "融資減法人接手", "籌碼換手", "單日融資減 > 100 張且三大法人買超 > 300 張", { ret: 13.8, mdd: -7.2, wr: 56.5, pf: 1.55, trades: 35 }],
  ];

  const stratDaily = {};
  stratDefs.forEach((d, idx) => {
    stratDaily[d[0]] = demoDates.map((_, t) => +(Math.sin(t * 0.6 + idx) * 0.85 + 0.12).toFixed(3));
  });

  window.DEMO_TRACK_A = {
    generated_at: "離線示範資料", is_demo: true, ready: true, days_count: 245,
    date_range: ["2025-12-08", "2026-12-08"],
    data_health: { days_count: 245, target_days: 490, one_year_target: 245, progress_pct: 50.0, extra_days_count: 245, date_range: ["2025-12-08", "2026-12-08"] },
    benchmark_total_ret: 8.5, config: cfg,
    portfolio: { horizon: "T+5", dates: demoDates, benchmark_daily_rets: demoDates.map((_, t) => +(Math.cos(t * 0.4) * 0.5 + 0.05).toFixed(3)), strategy_daily_rets: stratDaily },
    strategies: stratDefs.map((d) => makeStrat(...d)),
  };

  window.DEMO_SANDBOX = {
    generated_at: "離線示範", date_range: ["2026-11-01", "2026-12-08"],
    cols: ["dt", "code", "name", "pct", "vol", "vr5", "f", "t", "inst", "above_ma20", "mb_chg", "dt_ratio", "locked", "r1", "r3", "r5", "r10"],
    rows: [
      ["2026-11-25", "2330", "台積電（示範）", 2.8, 35000, 1.5, 12000, 850, 13100, 1, -400, 22.5, 0, 1.2, 2.8, 4.1, 5.5],
      ["2026-11-27", "3231", "緯創（示範）", 4.5, 42000, 2.1, 8500, 1200, 9900, 1, -650, 38.0, 0, -0.8, 1.5, 3.6, 4.9],
    ],
  };

  window.DEMO_TRACK_B = {
    generated_at: "離線示範資料", is_demo: true, sync_ok: false, days_count: 5,
    archive_days_count: 2, broker_backfill_days: 3, broker_count: 27,
    roles: ["外資券商", "波段型分點", "隔日沖"],
    date_range: ["2026-12-02", "2026-12-08"], unlock_target_days: 30, sample_warning: true,
    brokers: [
      { name: "美林（示範）", hq: "1440", b: "1440", role: "外資券商", grade_label: "短線活躍分點", grade_code: "neutral", buy_events: 45, t1_samples: 36, reverse_dump_pct: 48.0, open_high_close_low_pct: 51.0, t1_avg_ret: 0.25, t3_avg_ret: 0.9, t5_avg_ret: 1.4, t3_win_rate: 54.0, low_sample: false, latest_buys: [{ code: "2330", name: "台積電", net: 1850 }] },
      { name: "凱基-信義（示範）", hq: "9200", b: "9216", role: "波段型分點", grade_label: "波段護盤主力", grade_code: "swing_star", buy_events: 40, t1_samples: 34, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t3_win_rate: 62.5, low_sample: false, latest_buys: [{ code: "2454", name: "聯發科", net: 420 }] },
      { name: "凱基-台北（示範）", hq: "9200", b: "9268", role: "隔日沖", grade_label: "隔日沖警戒", grade_code: "daytrade_warn", buy_events: 55, t1_samples: 45, reverse_dump_pct: 78.0, open_high_close_low_pct: 68.0, t1_avg_ret: -1.1, t3_avg_ret: -0.5, t5_avg_ret: 0.2, t3_win_rate: 40.0, low_sample: false, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    brokers_no_etf: [
      { name: "美林（示範）", hq: "1440", b: "1440", role: "外資券商", grade_label: "短線活躍分點", grade_code: "neutral", buy_events: 40, t1_samples: 32, reverse_dump_pct: 46.0, open_high_close_low_pct: 50.0, t1_avg_ret: 0.30, t3_avg_ret: 1.0, t5_avg_ret: 1.6, t3_win_rate: 55.0, low_sample: false, latest_buys: [{ code: "2330", name: "台積電", net: 1850 }] },
      { name: "凱基-信義（示範）", hq: "9200", b: "9216", role: "波段型分點", grade_label: "波段護盤主力", grade_code: "swing_star", buy_events: 36, t1_samples: 32, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t3_win_rate: 62.5, low_sample: false, latest_buys: [{ code: "2454", name: "聯發科", net: 420 }] },
      { name: "凱基-台北（示範）", hq: "9200", b: "9268", role: "隔日沖", grade_label: "隔日沖警戒", grade_code: "daytrade_warn", buy_events: 50, t1_samples: 42, reverse_dump_pct: 80.0, open_high_close_low_pct: 70.0, t1_avg_ret: -1.25, t3_avg_ret: -0.6, t5_avg_ret: 0.1, t3_win_rate: 38.0, low_sample: false, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    cobuy_top: [{ pair: "美林 ＋ 凱基-信義", count: 6, t1_avg_ret: 0.9, t3_avg_ret: 2.1, t3_win_rate: 66.7, low_sample: true }],
    cobuy_no_etf: [{ pair: "美林 ＋ 凱基-信義", count: 5, t1_avg_ret: 1.1, t3_avg_ret: 2.4, t3_win_rate: 66.7, low_sample: true }],
    events: {
      notice: { label: "注意股", count: 35, t1_samples: 12, t1_avg_ret: -0.45, t3_avg_ret: 0.5, t5_avg_ret: 1.1, low_sample: true },
      disposal: { label: "處置股", count: 11, t1_samples: 5, t1_avg_ret: -1.1, t3_avg_ret: -0.7, t5_avg_ret: 0.2, low_sample: true },
      mops_revenue: { label: "MOPS 營收重訊", count: 12, t1_samples: 6, t1_avg_ret: 0.7, t3_avg_ret: 1.4, t5_avg_ret: 1.8, low_sample: true },
    },
    etf_anomalies: [{ code: "00400A", name: "示範ETF", nav: 11.14, premium_pct: -1.26 }],
    tdcc: { weeks_count: 0, latest_week: null, ready: false, top_accumulating: [], top_distributing: [] },
  };
})();
