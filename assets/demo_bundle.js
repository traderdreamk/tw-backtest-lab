/* v4.4 離線示範資料包（當真實資料尚未產出時自動啟用預覽；14 策略含 T+20、逐年成績單與分批明細） */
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
    initial_capital: 1000000, max_positions: 5, lot_mode: "whole_lot",
    fee_rate: 0.001425, fee_discount: 0.28, min_fee: 20, min_fee_odd: 1, min_odd_order_twd: 5000,
    max_participation_pct: 0.03, capital_10m: 10000000, tax_stock: 0.003, tax_etf: 0.001, slippage: 0.002,
    stop_loss_pct: -7.0, take_profit_pct: 15.0, min_price: 10.0, min_turnover_twd: 20000000,
    corp_action_gap_pct: -10.5, horizons: [1, 3, 5, 10, 20],
    trailing_dd_pct: 10.0, trailing_init_sl_pct: -8.0,
    r7105_tp_pct: 10.0, r7105_trail_dd_pct: 5.0, r7105_hard_sl_pct: -7.0,
  };

  const horizonsList = [1, 3, 5, 10, 20];

  function makeHorizon(base, h, idx, filtered, sizingMode, exitMode) {
    const mult = [0.42, 0.82, 1.0, 1.22, 1.45][idx] * (filtered ? 0.92 : 1.0);
    const total = +(base.ret * mult).toFixed(2);
    const mdd = +(base.mdd * (0.65 + idx * 0.12) * (filtered ? 0.72 : 1.0)).toFixed(2);
    const trades = Math.max(15, Math.round(base.trades * (1.25 - idx * 0.1) * (filtered ? 0.82 : 1.0)));
    const cagr = +(total * 0.25).toFixed(2);
    const calmar = mdd < -0.1 ? +(cagr / Math.abs(mdd)).toFixed(2) : 0;
    const avgRet = +(total / trades * 4.5).toFixed(2);
    return {
      sizing_mode: sizingMode,
      exit_mode: exitMode,
      entry_timing: exitMode === "r7105" ? "day_t_close_upper_bound" : "t1_open",
      total_ret_pct: total,
      realized_pnl_pct: +(total - 1.2).toFixed(2),
      unrealized_pnl_pct: 1.2,
      est_friction_drag_pct: +(trades * 0.18).toFixed(2),
      final_cash: 600000,
      final_equity: Math.round(1000000 * (1 + total / 100)),
      cagr_pct: cagr,
      mdd_pct: mdd,
      calmar_ratio: calmar,
      win_rate_pct: +(base.wr + (idx - 2) * 1.4 + (filtered ? 2.1 : 0)).toFixed(1),
      avg_ret_pct: avgRet,
      raw_avg_ret_pct: +(avgRet + 0.78).toFixed(2),
      avg_win_pct: 4.8,
      avg_loss_pct: -3.1,
      profit_factor: +(base.pf + (idx - 2) * 0.06 + (filtered ? 0.14 : 0)).toFixed(2),
      sharpe_est: +(1.05 + idx * 0.12 + (filtered ? 0.22 : 0)).toFixed(2),
      t_stat: +(1.4 + idx * 0.25).toFixed(2),
      stat_sig: idx >= 3 ? "正向顯著" : "未達顯著",
      beta_est: 0.78,
      annual_alpha_pct: +(cagr - 3.5).toFixed(2),
      info_ratio: 0.65,
      exit_breakdown: { stop_loss: Math.round(trades * 0.28), take_profit: Math.round(trades * 0.2), trailing_stop: exitMode === "trailing" ? Math.round(trades * 0.3) : 0, ma5_break: exitMode === "r7105" ? Math.round(trades * 0.22) : 0, split_t1: exitMode === "r7105" ? Math.round(trades * 0.35) : 0, horizon_close: Math.round(trades * 0.3), corp_action: 1 },
      max_losing_streak: Math.max(2, 5 - (filtered ? 1 : 0)),
      half_kelly_pct: +(Math.max(4, Math.min(22, (base.wr - 42) * 0.9))).toFixed(1),
      half_kelly_reliable: trades >= 100,
      trades,
      open_positions_count: 1,
      open_positions: [
        { code: "2330", name: "台積電（示範）", entry_date: "2026-12-18", entry_px: 1020.0, last_px: 1050.0, shares: sizingMode === "research_equal" ? 190 : 1000, held_days: 2, unrealized_pct: 2.94, regime: "多頭" },
      ],
      missed_limit_up: Math.max(1, Math.round(trades * 0.06)),
      limit_down_delayed: 1,
      skipped_unaffordable: sizingMode === "research_equal" ? 0 : 8,
      impact_capped: sizingMode === "whole_lot_10m" ? 4 : 0,
      corp_action_skipped: 2,
      corp_action_settled: 1,
      corp_action_adjusted: 3,
      skipped_bear: filtered ? 18 : 0,
      low_sample: trades < 30,
      regime_stats: {
        "多頭": { trades: Math.round(trades * 0.52), win_rate: +(base.wr + 6.5).toFixed(1), avg_ret: +(1.9 + idx * 0.35).toFixed(2) },
        "盤整": { trades: Math.round(trades * 0.30), win_rate: +(base.wr - 2.0).toFixed(1), avg_ret: +(0.4 + idx * 0.12).toFixed(2) },
        "空頭": { trades: filtered ? 0 : Math.round(trades * 0.18), win_rate: filtered ? null : +(base.wr - 11.0).toFixed(1), avg_ret: filtered ? null : +(-1.3 - idx * 0.2).toFixed(2) },
      },
      walk_forward: {
        split_date: "2024-06-20",
        first_half: { trades: Math.round(trades / 2), win_rate: +(base.wr + 1.0).toFixed(1), avg_ret: 1.25 },
        second_half: { trades: Math.round(trades / 2), win_rate: +(base.wr - 0.5).toFixed(1), avg_ret: 0.95 },
        verdict: "前後段皆正報酬（相對穩健）",
      },
      yearly_stats: [
        { year: "2022", ret_pct: filtered ? -3.2 : -11.4, bench_ret_pct: -17.8, mdd_pct: filtered ? -7.8 : -16.2, trades: Math.max(5, Math.round(trades * 0.18)), win_rate_pct: 44.5 },
        { year: "2023", ret_pct: +(total * 0.35).toFixed(2), bench_ret_pct: 36.0, mdd_pct: -6.4, trades: Math.max(5, Math.round(trades * 0.22)), win_rate_pct: 56.2 },
        { year: "2024", ret_pct: +(total * 0.28).toFixed(2), bench_ret_pct: 13.1, mdd_pct: -8.1, trades: Math.max(5, Math.round(trades * 0.21)), win_rate_pct: 52.8 },
        { year: "2025", ret_pct: +(total * 0.18).toFixed(2), bench_ret_pct: 7.1, mdd_pct: -7.5, trades: Math.max(5, Math.round(trades * 0.20)), win_rate_pct: 50.4 },
        { year: "2026", ret_pct: +(total * 0.22).toFixed(2), bench_ret_pct: 8.9, mdd_pct: -5.9, trades: Math.max(5, Math.round(trades * 0.19)), win_rate_pct: 54.0 },
      ],
      monthly_returns: [
        { ym: "2026-08", ret_pct: 2.4 }, { ym: "2026-09", ret_pct: filtered ? -0.5 : -1.8 },
        { ym: "2026-10", ret_pct: 4.1 }, { ym: "2026-11", ret_pct: 3.2 }, { ym: "2026-12", ret_pct: 1.6 },
      ],
      equity_curve: makeCurve(48, total, mdd),
      recent_trades: exitMode === "r7105" ? [
        {
          position_id: "2026-11-24_2330", code: "2330", name: "台積電（示範）",
          signal_date: "2026-11-24", entry_date: "2026-11-24", entry_px: 1000,
          exit_date: "2026-11-27", exit_px: 1065, shares: 2000, raw_ret: 6.5, net_ret: 5.71,
          is_etf: false, reason: "分批50%+目標停利(+10%)", regime: "多頭",
          legs: [
            { exit_date: "2026-11-25", exit_px: 1030, shares: 1000, reason: "次日開盤分批(50%)", net_ret: 2.22 },
            { exit_date: "2026-11-27", exit_px: 1100, shares: 1000, reason: "目標停利(+10%)", net_ret: 9.20 },
          ],
        },
        {
          position_id: "2026-11-10_3231", code: "3231", name: "緯創（示範）",
          signal_date: "2026-11-10", entry_date: "2026-11-10", entry_px: 118,
          exit_date: "2026-11-12", exit_px: 121.5, shares: 2000, raw_ret: 2.97, net_ret: 2.18,
          is_etf: false, reason: "分批50%+破5MA/前低", regime: "多頭",
          legs: [
            { exit_date: "2026-11-11", exit_px: 123, shares: 1000, reason: "次日開盤分批(50%)", net_ret: 3.45 },
            { exit_date: "2026-11-12", exit_px: 120, shares: 1000, reason: "破5MA/前低", net_ret: 0.91 },
          ],
        },
      ] : [
        { code: "2330", name: "台積電（示範）", signal_date: "2026-11-24", entry_date: "2026-11-25", entry_px: 1025, exit_date: "2026-12-02", exit_px: 1065, raw_ret: 3.9, net_ret: 3.12, is_etf: false, reason: `T+${h}收盤`, regime: "多頭" },
        { code: "3231", name: "緯創（示範）", signal_date: "2026-11-10", entry_date: "2026-11-11", entry_px: 118, exit_date: "2026-11-18", exit_px: 127.5, raw_ret: 8.05, net_ret: 7.26, is_etf: false, reason: `T+${h}收盤`, regime: "多頭" },
      ],
    };
  }

  function makeHorizonSet(base, filtered, sizingMode, exitMode) {
    const out = {};
    horizonsList.forEach((h, idx) => {
      out[`T+${h}`] = makeHorizon(base, h, idx, filtered, sizingMode, exitMode);
    });
    return out;
  }

  function makeStrat(id, group, name, tag, desc, base, limitUpHindsight = false) {
    return {
      id, group, name, tag, desc,
      limit_up_hindsight: limitUpHindsight,
      horizons: makeHorizonSet(base, false, "whole_lot", "fixed"),
      horizons_filtered: makeHorizonSet(base, true, "whole_lot", "fixed"),
      horizons_10m: makeHorizonSet(base, false, "whole_lot_10m", "fixed"),
      horizons_10m_filtered: makeHorizonSet(base, true, "whole_lot_10m", "fixed"),
      horizons_research: makeHorizonSet(base, false, "research_equal", "fixed"),
      horizons_research_filtered: makeHorizonSet(base, true, "research_equal", "fixed"),
      horizons_trailing: makeHorizonSet(base, false, "whole_lot", "trailing"),
      horizons_trailing_filtered: makeHorizonSet(base, true, "whole_lot", "trailing"),
      horizons_r7105: makeHorizonSet(base, false, "whole_lot", "r7105"),
      horizons_r7105_filtered: makeHorizonSet(base, true, "whole_lot", "r7105"),
      heatmap: {
        x_labels: ["T+1", "T+3", "T+5", "T+10", "T+20"],
        rows: [-4, -7, -10, -15].map((sl, rIdx) => ({
          stop_loss: sl,
          cells: horizonsList.map((h, cIdx) => ({
            ret: +(base.ret * (0.42 + cIdx * 0.24) * (0.85 + rIdx * 0.08)).toFixed(2),
            mdd: +(base.mdd * (0.7 + rIdx * 0.12)).toFixed(2),
            trades: Math.max(15, Math.round(base.trades * (1.25 - cIdx * 0.1))),
          })),
        })),
      },
    };
  }

  const demoDates = Array.from({ length: 40 }, (_, i) => new Date(new Date("2026-10-15").getTime() + i * 86400000).toISOString().slice(0, 10));
  const stratDefs = [
    ["main_first_limit", "主站動能", "底部放量首根漲停", "主站動能", "對齊主站 first_limit：底部首根漲停＋量比放大", { ret: 21.5, mdd: -12.4, wr: 52.0, pf: 1.54, trades: 58 }, true],
    ["main_all_limit", "主站動能", "高人氣鎖漲停", "主站動能", "對齊主站 all_limit：成交值 ≥ 1 億收盤鎖漲停", { ret: 15.6, mdd: -14.2, wr: 49.5, pf: 1.32, trades: 72 }, true],
    ["main_vol_attack", "主站動能", "放量長紅轉強", "主站動能", "對齊主站 vol_attack：漲 ≥ 4%、量 ≥ 1500 張、值 ≥ 2 億", { ret: 16.8, mdd: -10.5, wr: 53.5, pf: 1.46, trades: 66 }, false],
    ["main_jin_bao_yin", "主站動能", "金包銀續攻", "主站動能", "對齊主站 jin_bao_yin：長紅隔日開高量縮洗盤守實體", { ret: 19.2, mdd: -8.3, wr: 57.8, pf: 1.65, trades: 42 }, false],
    ["road_vol_ma5", "主站動能", "放量長紅破5MA", "7-10-5口訣", "對齊交易之路口訣：5/10/20 多頭排列＋放量長紅", { ret: 17.4, mdd: -9.8, wr: 54.0, pf: 1.49, trades: 60 }, false],
    ["road_healthy_turnover", "主站動能", "健康換手突破", "籌碼濾網", "對齊交易之路濾網：法人買超 > 300 張且當沖比 ≤ 45%", { ret: 18.0, mdd: -8.9, wr: 55.2, pf: 1.53, trades: 54 }, false],
    ["inst_sync_breakout", "籌碼波段", "土洋合買突破", "波段主流", "外資與投信同日淨買超合計 > 500 張、收紅站上 20 日線", { ret: 18.4, mdd: -9.6, wr: 54.2, pf: 1.48, trades: 64 }, false],
    ["trust_streak_start", "籌碼波段", "投信連買初起", "認養波段", "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%", { ret: 14.2, mdd: -8.1, wr: 56.0, pf: 1.52, trades: 52 }, false],
    ["volume_surge_momentum", "籌碼波段", "爆量長紅動能", "短線追強", "漲幅 4%～8.5%、爆量 2.5 倍、創 20 日新高、法人買超", { ret: 9.8, mdd: -13.5, wr: 48.5, pf: 1.18, trades: 78 }, false],
    ["foreign_pullback_buy", "籌碼波段", "外資回頭低接", "均線回測", "20 日線 > 60 日線、拉回守月線、外資買超 > 300 張", { ret: 12.6, mdd: -6.8, wr: 55.4, pf: 1.44, trades: 46 }, false],
    ["chip_squeeze_turn", "籌碼波段", "籌碼集中轉強", "潛伏轉折", "近 5 日三大法人買超 > 1,000 張、量縮整理轉強", { ret: 15.9, mdd: -7.4, wr: 57.1, pf: 1.61, trades: 38 }, false],
    ["triple_inst_resonance", "籌碼波段", "三法人同步起漲", "強勢共振", "外資、投信、自營同日淨買超合計 > 800 張", { ret: 16.5, mdd: -8.9, wr: 55.0, pf: 1.50, trades: 44 }, false],
    ["quiet_new_high", "籌碼波段", "溫和量創高惜售", "低滑價波段", "創 20 日新高、量比溫和 0.9～1.8 倍、法人買超", { ret: 17.2, mdd: -6.4, wr: 58.3, pf: 1.68, trades: 41 }, false],
    ["margin_drop_inst_buy", "籌碼波段", "融資減法人接手", "籌碼換手", "單日融資減 > 100 張且三大法人買超 > 300 張", { ret: 13.8, mdd: -7.2, wr: 56.5, pf: 1.55, trades: 35 }, false],
  ];

  const stratDaily = {};
  stratDefs.forEach((d, idx) => {
    stratDaily[d[0]] = demoDates.map((_, t) => +(Math.sin(t * 0.6 + idx) * 0.85 + 0.12).toFixed(3));
  });

  window.DEMO_TRACK_A = {
    engine_version: "4.4",
    data_version: "2.0",
    generated_at: "離線示範資料", is_demo: true, ready: true, days_count: 1213,
    date_range: ["2021-12-21", "2026-12-22"],
    data_health: { days_count: 1213, target_days: 1220, two_year_target: 490, one_year_target: 245, progress_pct: 99.4, extra_days_count: 1213, date_range: ["2021-12-21", "2026-12-22"] },
    corp_actions_meta: { loaded: true, events_count: 8200, date_range: ["2022-01-03", "2026-12-22"] },
    benchmark_total_ret: 51.4, config: cfg,
    portfolio: {
      horizon: "T+5",
      dates: demoDates,
      benchmark_daily_rets: demoDates.map((_, t) => +(Math.cos(t * 0.4) * 0.5 + 0.05).toFixed(3)),
      strategy_daily_rets: stratDaily,
      strategy_daily_rets_by_mode: { whole_lot: stratDaily, whole_lot_10m: stratDaily, research_equal: stratDaily },
    },
    strategies: stratDefs.map((d) => makeStrat(...d)),
  };

  window.DEMO_SANDBOX = {
    engine_version: "4.4",
    generated_at: "離線示範", date_range: ["2026-08-11", "2026-12-21"],
    trading_days: 90, total_signals: 2,
    cols: ["dt", "code", "name", "pct", "vol", "vr5", "f", "t", "inst", "above_ma20", "mb_chg", "dt_ratio", "locked", "r1", "r3", "r5", "r10"],
    rows: [
      ["2026-11-25", "2330", "台積電（示範）", 2.8, 35000, 1.5, 12000, 850, 13100, 1, -400, 22.5, 0, 1.2, 2.8, 4.1, 5.5],
      ["2026-11-27", "3231", "緯創（示範）", 4.5, 42000, 2.1, 8500, 1200, 9900, 1, -650, 38.0, 0, -0.8, 1.5, 3.6, 4.9],
    ],
  };

  window.DEMO_TRACK_B = {
    engine_version: "4.4",
    data_version: "2.0",
    generated_at: "離線示範資料", is_demo: true, sync_ok: false, days_count: 52,
    archive_days_count: 12, broker_backfill_days: 40, broker_count: 27,
    roles: ["外資券商", "波段型分點", "隔日沖"],
    date_range: ["2026-10-07", "2026-12-22"], unlock_target_days: 30, sample_warning: false,
    brokers: [
      { name: "美林（示範）", hq: "1440", b: "1440", role: "外資券商", grade_label: "短線活躍分點", grade_code: "neutral", active_days: 51, buy_events: 45, t1_samples: 36, reverse_dump_pct: 48.0, open_high_close_low_pct: 51.0, t1_avg_ret: 0.25, t3_avg_ret: 0.9, t5_avg_ret: 1.4, t3_win_rate: 54.0, low_sample: false, latest_buys: [{ code: "2330", name: "台積電", net: 1850 }] },
      { name: "凱基-信義（示範）", hq: "9200", b: "9216", role: "波段型分點", grade_label: "波段護盤主力", grade_code: "swing_star", active_days: 52, buy_events: 40, t1_samples: 34, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t3_win_rate: 62.5, low_sample: false, latest_buys: [{ code: "2454", name: "聯發科", net: 420 }] },
      { name: "凱基-台北（示範）", hq: "9200", b: "9268", role: "隔日沖", grade_label: "隔日沖警戒", grade_code: "daytrade_warn", active_days: 52, buy_events: 55, t1_samples: 45, reverse_dump_pct: 78.0, open_high_close_low_pct: 68.0, t1_avg_ret: -1.1, t3_avg_ret: -0.5, t5_avg_ret: 0.2, t3_win_rate: 40.0, low_sample: false, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    brokers_no_etf: [
      { name: "美林（示範）", hq: "1440", b: "1440", role: "外資券商", grade_label: "短線活躍分點", grade_code: "neutral", active_days: 51, buy_events: 40, t1_samples: 32, reverse_dump_pct: 46.0, open_high_close_low_pct: 50.0, t1_avg_ret: 0.30, t3_avg_ret: 1.0, t5_avg_ret: 1.6, t3_win_rate: 55.0, low_sample: false, latest_buys: [{ code: "2330", name: "台積電", net: 1850 }] },
      { name: "凱基-信義（示範）", hq: "9200", b: "9216", role: "波段型分點", grade_label: "波段護盤主力", grade_code: "swing_star", active_days: 52, buy_events: 36, t1_samples: 32, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t3_win_rate: 62.5, low_sample: false, latest_buys: [{ code: "2454", name: "聯發科", net: 420 }] },
      { name: "凱基-台北（示範）", hq: "9200", b: "9268", role: "隔日沖", grade_label: "隔日沖警戒", grade_code: "daytrade_warn", active_days: 52, buy_events: 50, t1_samples: 42, reverse_dump_pct: 80.0, open_high_close_low_pct: 70.0, t1_avg_ret: -1.25, t3_avg_ret: -0.6, t5_avg_ret: 0.1, t3_win_rate: 38.0, low_sample: false, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    cobuy_top: [{ pair: "美林 ＋ 凱基-信義", count: 6, t1_avg_ret: 0.9, t3_avg_ret: 2.1, t3_win_rate: 66.7, low_sample: true }],
    cobuy_no_etf: [{ pair: "美林 ＋ 凱基-信義", count: 5, t1_avg_ret: 1.1, t3_avg_ret: 2.4, t3_win_rate: 66.7, low_sample: true }],
    limit_up_broker_compare: [
      { key: "swing_foreign_only", label: "波段主力／外資鎖碼", desc: "示範資料", samples: 85, avg_t1_gap_pct: 2.6, ohcl_pct: 27.1, t1_close_vs_c0_pct: 0.97, t3_vs_c0_pct: 2.88, low_sample: false },
      { key: "mixed_battle", label: "波段主力＋隔日沖同場", desc: "示範資料", samples: 160, avg_t1_gap_pct: 1.65, ohcl_pct: 35.0, t1_close_vs_c0_pct: 0.01, t3_vs_c0_pct: -1.26, low_sample: false },
      { key: "pure_daytrade_only", label: "純隔日沖鎖板", desc: "示範資料", samples: 559, avg_t1_gap_pct: 2.26, ohcl_pct: 37.2, t1_close_vs_c0_pct: 0.52, t3_vs_c0_pct: -0.24, low_sample: false },
    ],
    events: {
      notice: { label: "注意股", count: 35, t1_samples: 12, t1_avg_ret: -0.45, t3_avg_ret: 0.5, t5_avg_ret: 1.1, low_sample: true },
      disposal: { label: "處置股", count: 11, t1_samples: 5, t1_avg_ret: -1.1, t3_avg_ret: -0.7, t5_avg_ret: 0.2, low_sample: true },
      mops_revenue: { label: "MOPS 營收重訊", count: 12, t1_samples: 6, t1_avg_ret: 0.7, t3_avg_ret: 1.4, t5_avg_ret: 1.8, low_sample: true },
    },
    etf_anomalies: [{ code: "00400A", name: "示範ETF", nav: 11.14, premium_pct: -1.26 }],
    tdcc: { weeks_count: 0, latest_week: null, ready: false, top_accumulating: [], top_distributing: [] },
  };
})();
