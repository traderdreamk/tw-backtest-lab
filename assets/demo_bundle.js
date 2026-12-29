/* v5.7 離線示範資料包（當真實資料尚未產出時自動啟用預覽；8 年 2019–2026、無封頂寬停損 catastrophe_sl20/sl15、變更面額 par_value_split 還原、19 策略、8 持有期、9 組 T+60 風控、75 日 RP_rolling60 序列與軌道 B 14/5/8 分點切割） */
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
    stop_loss_pct: -7.0, take_profit_pct: 15.0, catastrophe_sl20_pct: -20.0, catastrophe_sl15_pct: -15.0,
    min_price: 10.0, min_turnover_twd: 20000000,
    corp_action_gap_pct: -10.5, horizons: [1, 3, 5, 10, 20, 40, 60, 90],
    trailing_dd_pct: 10.0, trailing_init_sl_pct: -8.0,
    r7105_tp_pct: 10.0, r7105_trail_dd_pct: 5.0, r7105_hard_sl_pct: -7.0,
    risk_free_rate_pct: 1.5, is_end_date: "2024-12-31", oos_start_date: "2025-01-01", capacity_participation_pct: 0.02,
  };

  const horizonsList = [1, 3, 5, 10, 20, 40, 60, 90];

  function makeHorizon(base, h, idx, filtered, sizingMode, exitMode, usesPostCloseData = false) {
    const isCat20 = exitMode === "catastrophe_sl20";
    const mult = [0.42, 0.82, 1.0, 1.22, 1.45, 1.62, 1.85, 2.05][idx] * (filtered ? 0.92 : 1.0) * (isCat20 ? 1.32 : 1.0);
    const total = +(base.ret * mult).toFixed(2);
    const mdd = +(base.mdd * (0.65 + Math.min(idx, 5) * 0.12) * (filtered ? 0.72 : 1.0) * (isCat20 ? 1.08 : 1.0)).toFixed(2);
    const trades = Math.max(15, Math.round(base.trades * (1.25 - idx * 0.08) * (filtered ? 0.82 : 1.0) * (isCat20 ? 0.86 : 1.0)));
    const cagr = +(total * 0.25).toFixed(2);
    const calmar = mdd < -0.1 ? +(cagr / Math.abs(mdd)).toFixed(2) : 0;
    const avgRet = +(total / trades * 4.5).toFixed(2);
    const sharpe = +(1.05 + idx * 0.09 + (filtered ? 0.22 : 0) + (isCat20 ? 0.24 : 0)).toFixed(2);
    const sortino = +(sharpe * 1.38).toFixed(2);
    const oosCagr = +(cagr * 0.82).toFixed(2);
    const fdrQ = idx >= 2 ? 0.018 : 0.085;
    const statGrade = fdrQ < 0.05 ? (oosCagr > 0 ? "robust" : "pass") : (idx === 1 ? "borderline" : "noise");
    const maxPosWan = 280.0;
    const bullObj = { label: "多頭", trades: Math.round(trades * 0.52), win_rate: +(base.wr + 6.5).toFixed(1), avg_ret: +(1.9 + idx * 0.35).toFixed(2), total_pnl_amt: Math.round(total * 8500), pnl_contrib_pct: +(total * 0.85).toFixed(2) };
    const sideObj = { label: "盤整", trades: Math.round(trades * 0.30), win_rate: +(base.wr - 2.0).toFixed(1), avg_ret: +(0.4 + idx * 0.12).toFixed(2), total_pnl_amt: Math.round(total * 2800), pnl_contrib_pct: +(total * 0.28).toFixed(2) };
    const bearObj = { label: "空頭", trades: filtered ? 0 : Math.round(trades * 0.18), win_rate: filtered ? null : +(base.wr - 11.0).toFixed(1), avg_ret: filtered ? null : +(-1.3 - idx * 0.2).toFixed(2), total_pnl_amt: filtered ? 0 : -Math.round(total * 1300), pnl_contrib_pct: filtered ? 0 : -(+(total * 0.13).toFixed(2)) };
    const ret15 = +(total - trades * 0.08).toFixed(2);
    const ret20 = +(total - trades * 0.16).toFixed(2);
    const top5Share = total > 0 ? (idx >= 6 ? 62.4 : 48.5) : null;
    const highTop5 = Boolean(top5Share !== null && top5Share >= 90);
    const realizedAmt = Math.round(total * 10000);
    const exTop5Amt = top5Share !== null ? Math.round(realizedAmt * (1 - top5Share / 100)) : realizedAmt;
    return {
      sizing_mode: sizingMode,
      exit_mode: exitMode,
      entry_timing: exitMode === "r7105" ? "day_t_close_upper_bound" : "t1_open",
      post_close_lookahead: Boolean(exitMode === "r7105" && usesPostCloseData),
      total_ret_pct: total,
      realized_pnl_pct: +(total - 1.2).toFixed(2),
      unrealized_pnl_pct: 1.2,
      est_friction_drag_pct: +(trades * 0.18).toFixed(2),
      final_cash: 600000,
      final_equity: Math.round(1000000 * (1 + total / 100)),
      cagr_pct: cagr,
      mdd_pct: mdd,
      calmar_ratio: calmar,
      calmar: calmar,
      win_rate_pct: +(base.wr + (idx - 2) * 1.1 + (filtered ? 2.1 : 0)).toFixed(1),
      avg_ret_pct: avgRet,
      expectancy_pct: avgRet,
      raw_avg_ret_pct: +(avgRet + 0.78).toFixed(2),
      avg_win_pct: isCat20 ? 11.4 : 4.8,
      avg_loss_pct: isCat20 ? -6.8 : -3.1,
      profit_factor: +(base.pf + (idx - 2) * 0.05 + (filtered ? 0.14 : 0) + (isCat20 ? 0.18 : 0)).toFixed(2),
      sharpe_est: sharpe,
      sharpe: sharpe,
      sortino: sortino,
      max_underwater_days: Math.max(12, Math.round(Math.abs(mdd) * 6.5)),
      exposure_pct: +(42.5 + idx * 3.2).toFixed(1),
      annual_turnover: +(28.0 - idx * 2.5).toFixed(1),
      t_stat: +(1.4 + idx * 0.2).toFixed(2),
      p_value: fdrQ,
      fdr_q: fdrQ,
      stat_grade: statGrade,
      stat_sig: idx >= 3 ? "正向顯著" : "未達顯著",
      beta_est: 0.78,
      annual_alpha_pct: +(cagr - 3.5).toFixed(2),
      info_ratio: 0.65,
      exit_breakdown: { stop_loss: Math.round(trades * (isCat20 ? 0.09 : 0.28)), take_profit: isCat20 ? 0 : Math.round(trades * 0.2), trailing_stop: exitMode === "trailing" ? Math.round(trades * 0.3) : 0, ma5_break: exitMode === "r7105" ? Math.round(trades * 0.22) : 0, split_t1: exitMode === "r7105" ? Math.round(trades * 0.35) : 0, horizon_close: Math.round(trades * (isCat20 ? 0.88 : 0.3)), corp_action: 1 },
      max_losing_streak: Math.max(2, 5 - (filtered ? 1 : 0)),
      max_consecutive_losses: Math.max(2, 5 - (filtered ? 1 : 0)),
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
        "多頭": bullObj, "盤整": sideObj, "空頭": bearObj,
        bull: bullObj, sideways: sideObj, bear: bearObj,
      },
      regime_advice: filtered ? "多盤適用／空頭停機" : "多頭主攻／空頭避險",
      oos_cagr: oosCagr,
      oos_check: {
        is_end_date: "2024-12-31", oos_start_date: "2025-01-01",
        is_days: 735, oos_days: 478,
        is_trades: Math.round(trades * 0.6), is_win_rate: +(base.wr + 1.0).toFixed(1), is_cagr: +(cagr * 1.1).toFixed(2),
        oos_trades: Math.round(trades * 0.4), oos_win_rate: +(base.wr - 0.5).toFixed(1), oos_avg_ret: +(avgRet * 0.85).toFixed(2), oos_cagr: oosCagr,
        oos_decay_ratio: 0.75,
      },
      suggested_max_pos_wan: maxPosWan,
      capacity_est: {
        median_5d_turnover_wan: 14000.0, participation_pct: 2.0,
        suggested_max_pos_wan: maxPosWan, suggested_total_cap_wan: maxPosWan * 5, samples: trades,
      },
      slip_2x_pos: ret20 > 0,
      slippage_stress: {
        positive_at_2x: ret20 > 0, ret_2x_pct: ret20,
        scenarios: [
          { mult: 1.0, label: "1.0x", slippage_pct: 0.2, total_ret_pct: total, cagr_pct: cagr, avg_ret_pct: avgRet },
          { mult: 1.5, label: "1.5x", slippage_pct: 0.3, total_ret_pct: ret15, cagr_pct: +(ret15 * 0.25).toFixed(2), avg_ret_pct: +(avgRet - 0.2).toFixed(2) },
          { mult: 2.0, label: "2.0x", slippage_pct: 0.4, total_ret_pct: ret20, cagr_pct: +(ret20 * 0.25).toFixed(2), avg_ret_pct: +(avgRet - 0.4).toFixed(2) },
        ],
      },
      ex_top5_stats: {
        top5_pnl_share_pct: top5Share,
        ex_top5_realized_pnl: exTop5Amt,
        ex_top5_realized_pnl_pct: +(exTop5Amt / 10000).toFixed(2),
        high_top5_reliance: highTop5,
        top5_stocks: [
          ["2330", "台積電（示範）", Math.round(realizedAmt * 0.16)],
          ["2454", "聯發科（示範）", Math.round(realizedAmt * 0.13)],
          ["3231", "緯創（示範）", Math.round(realizedAmt * 0.10)],
          ["2382", "廣達（示範）", Math.round(realizedAmt * 0.06)],
          ["2317", "鴻海（示範）", Math.round(realizedAmt * 0.04)],
        ],
      },
      high_top5_reliance: highTop5,
      walk_forward: {
        split_date: "2024-06-20",
        first_half: { trades: Math.round(trades / 2), win_rate: +(base.wr + 1.0).toFixed(1), avg_ret: 1.25 },
        second_half: { trades: Math.round(trades / 2), win_rate: +(base.wr - 0.5).toFixed(1), avg_ret: 0.95 },
        verdict: "前後段皆正報酬（相對穩健）",
      },
      yearly_stats: [
        { year: "2019", ret_pct: +(total * 0.14).toFixed(2), bench_ret_pct: 23.3, mdd_pct: -6.1, trades: Math.max(5, Math.round(trades * 0.11)), win_rate_pct: 55.2 },
        { year: "2020", ret_pct: filtered ? 12.8 : +(total * 0.18).toFixed(2), bench_ret_pct: 22.8, mdd_pct: filtered ? -10.5 : -19.4, trades: Math.max(5, Math.round(trades * 0.13)), win_rate_pct: 53.6 },
        { year: "2021", ret_pct: +(total * 0.16).toFixed(2), bench_ret_pct: 23.7, mdd_pct: -8.3, trades: Math.max(5, Math.round(trades * 0.12)), win_rate_pct: 54.8 },
        { year: "2022", ret_pct: filtered ? -3.2 : -11.4, bench_ret_pct: -17.8, mdd_pct: filtered ? -7.8 : -16.2, trades: Math.max(5, Math.round(trades * 0.12)), win_rate_pct: 44.5 },
        { year: "2023", ret_pct: +(total * 0.18).toFixed(2), bench_ret_pct: 36.0, mdd_pct: -6.4, trades: Math.max(5, Math.round(trades * 0.13)), win_rate_pct: 56.2 },
        { year: "2024", ret_pct: +(total * 0.14).toFixed(2), bench_ret_pct: 13.1, mdd_pct: -8.1, trades: Math.max(5, Math.round(trades * 0.13)), win_rate_pct: 52.8 },
        { year: "2025", ret_pct: +(total * 0.10).toFixed(2), bench_ret_pct: 7.1, mdd_pct: -7.5, trades: Math.max(5, Math.round(trades * 0.13)), win_rate_pct: 50.4 },
        { year: "2026", ret_pct: +(total * 0.12).toFixed(2), bench_ret_pct: 8.9, mdd_pct: -5.9, trades: Math.max(5, Math.round(trades * 0.13)), win_rate_pct: 54.0 },
      ],
      monthly_returns: [
        { ym: "2019-01", ret_pct: 2.3 }, { ym: "2019-04", ret_pct: 3.1 }, { ym: "2019-08", ret_pct: filtered ? -0.4 : -1.9 }, { ym: "2019-12", ret_pct: 2.8 },
        { ym: "2020-02", ret_pct: filtered ? -1.2 : -4.5 }, { ym: "2020-03", ret_pct: filtered ? -2.1 : -8.6 }, { ym: "2020-07", ret_pct: 6.4 }, { ym: "2020-11", ret_pct: 4.9 },
        { ym: "2021-01", ret_pct: 2.7 }, { ym: "2021-05", ret_pct: filtered ? -0.9 : -3.4 }, { ym: "2021-06", ret_pct: 3.8 }, { ym: "2021-12", ret_pct: 2.2 },
        { ym: "2022-03", ret_pct: filtered ? -0.6 : -3.2 }, { ym: "2022-06", ret_pct: filtered ? -1.1 : -6.4 }, { ym: "2022-11", ret_pct: 5.1 },
        { ym: "2023-01", ret_pct: 3.4 }, { ym: "2023-06", ret_pct: 4.2 }, { ym: "2023-11", ret_pct: 3.9 },
        { ym: "2024-02", ret_pct: 3.6 }, { ym: "2024-05", ret_pct: 2.9 }, { ym: "2024-08", ret_pct: filtered ? -0.8 : -2.7 },
        { ym: "2025-01", ret_pct: 1.8 }, { ym: "2025-02", ret_pct: filtered ? -0.4 : -2.1 },
        { ym: "2025-04", ret_pct: 3.4 }, { ym: "2025-06", ret_pct: 2.2 },
        { ym: "2025-08", ret_pct: filtered ? 0.5 : -1.5 }, { ym: "2025-10", ret_pct: 4.5 },
        { ym: "2025-11", ret_pct: 1.9 }, { ym: "2025-12", ret_pct: 2.6 },
        { ym: "2026-01", ret_pct: 3.1 }, { ym: "2026-03", ret_pct: -1.4 },
        { ym: "2026-05", ret_pct: 5.2 }, { ym: "2026-07", ret_pct: -0.9 },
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

  function makeHorizonSet(base, filtered, sizingMode, exitMode, usesPostCloseData = false) {
    const out = {};
    horizonsList.forEach((h, idx) => {
      out[`T+${h}`] = makeHorizon(base, h, idx, filtered, sizingMode, exitMode, usesPostCloseData);
    });
    return out;
  }

  function makeStrat(id, group, name, tag, desc, base, limitUpHindsight = false, usesPostCloseData = false) {
    return {
      id, group, name, tag, desc,
      limit_up_hindsight: limitUpHindsight,
      uses_post_close_data: usesPostCloseData,
      horizons: makeHorizonSet(base, false, "whole_lot", "fixed", usesPostCloseData),
      horizons_filtered: makeHorizonSet(base, true, "whole_lot", "fixed", usesPostCloseData),
      horizons_10m: makeHorizonSet(base, false, "whole_lot_10m", "fixed", usesPostCloseData),
      horizons_10m_filtered: makeHorizonSet(base, true, "whole_lot_10m", "fixed", usesPostCloseData),
      horizons_research: makeHorizonSet(base, false, "research_equal", "fixed", usesPostCloseData),
      horizons_research_filtered: makeHorizonSet(base, true, "research_equal", "fixed", usesPostCloseData),
      horizons_trailing: makeHorizonSet(base, false, "whole_lot", "trailing", usesPostCloseData),
      horizons_trailing_filtered: makeHorizonSet(base, true, "whole_lot", "trailing", usesPostCloseData),
      horizons_catastrophe_sl20: makeHorizonSet(base, false, "whole_lot", "catastrophe_sl20", usesPostCloseData),
      horizons_catastrophe_sl20_filtered: makeHorizonSet(base, true, "whole_lot", "catastrophe_sl20", usesPostCloseData),
      horizons_catastrophe_sl20_10m: makeHorizonSet(base, false, "whole_lot_10m", "catastrophe_sl20", usesPostCloseData),
      horizons_catastrophe_sl20_10m_filtered: makeHorizonSet(base, true, "whole_lot_10m", "catastrophe_sl20", usesPostCloseData),
      horizons_catastrophe_sl20_research: makeHorizonSet(base, false, "research_equal", "catastrophe_sl20", usesPostCloseData),
      horizons_catastrophe_sl20_research_filtered: makeHorizonSet(base, true, "research_equal", "catastrophe_sl20", usesPostCloseData),
      horizons_r7105: makeHorizonSet(base, false, "whole_lot", "r7105", usesPostCloseData),
      horizons_r7105_filtered: makeHorizonSet(base, true, "whole_lot", "r7105", usesPostCloseData),
      heatmap: {
        x_labels: ["T+1", "T+3", "T+5", "T+10", "T+20", "T+40", "T+60", "T+90"],
        rows: [-4, -7, -10, -15].map((sl, rIdx) => ({
          stop_loss: sl,
          cells: horizonsList.map((h, cIdx) => ({
            ret: +(base.ret * (0.42 + cIdx * 0.2) * (0.85 + rIdx * 0.08)).toFixed(2),
            mdd: +(base.mdd * (0.7 + rIdx * 0.12)).toFixed(2),
            trades: Math.max(15, Math.round(base.trades * (1.25 - cIdx * 0.08))),
          })),
        })),
      },
      risk_sensitivity: [
        { key: "fixed_sl7", label: "固定停損 -7%", cagr: +(base.ret * 0.32).toFixed(2), mdd: +(base.mdd * 0.95).toFixed(2), sharpe: 0.88, win_rate: +(base.wr).toFixed(1), stop_rate: 36.2, trades: base.trades, exact_2x_cagr: +(base.ret * 0.28).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 54.0, high_top5_reliance: false },
        { key: "trailing_10", label: "移動停利 -10%", cagr: +(base.ret * 0.41).toFixed(2), mdd: +(base.mdd * 0.92).toFixed(2), sharpe: 1.05, win_rate: +(base.wr - 1.5).toFixed(1), stop_rate: 52.0, trades: Math.max(15, base.trades - 4), exact_2x_cagr: +(base.ret * 0.36).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 61.5, high_top5_reliance: false },
        { key: "atr_fixed_2x", label: "ATR 2.0× 動態停損", cagr: +(base.ret * 0.35).toFixed(2), mdd: +(base.mdd * 0.84).toFixed(2), sharpe: 0.97, win_rate: +(base.wr + 1.2).toFixed(1), stop_rate: 33.4, trades: base.trades, exact_2x_cagr: +(base.ret * 0.31).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 49.2, high_top5_reliance: false },
        { key: "atr_trailing_2_5x", label: "ATR 2.5× 動態移動停損（台股波段偏緊）", cagr: +(base.ret * 0.38).toFixed(2), mdd: +(base.mdd * 0.80).toFixed(2), sharpe: 1.02, win_rate: +(base.wr + 0.5).toFixed(1), stop_rate: 47.8, trades: Math.max(15, base.trades - 3), exact_2x_cagr: +(base.ret * 0.33).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 58.1, high_top5_reliance: false },
        { key: "trailing_15_uncapped", label: "寬幅移動停利 -15% / 初始 -8%（無 +15% 封頂）", cagr: +(base.ret * 0.58).toFixed(2), mdd: +(base.mdd * 0.88).toFixed(2), sharpe: 1.24, win_rate: +(base.wr - 0.8).toFixed(1), stop_rate: 34.5, trades: Math.max(15, base.trades - 8), exact_2x_cagr: +(base.ret * 0.52).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 66.8, high_top5_reliance: false },
        { key: "trailing_20_uncapped", label: "寬幅移動停利 -20% / 初始 -10%（無 +15% 封頂）", cagr: +(base.ret * 0.55).toFixed(2), mdd: +(base.mdd * 1.02).toFixed(2), sharpe: 1.18, win_rate: +(base.wr + 0.4).toFixed(1), stop_rate: 26.2, trades: Math.max(15, base.trades - 10), exact_2x_cagr: +(base.ret * 0.49).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 71.2, high_top5_reliance: false },
        { key: "fixed_sl7_uncapped", label: "固定停損 -7%（無 +15% 封頂）", cagr: +(base.ret * 0.51).toFixed(2), mdd: +(base.mdd * 0.96).toFixed(2), sharpe: 1.12, win_rate: +(base.wr - 2.2).toFixed(1), stop_rate: 42.1, trades: Math.max(15, base.trades - 6), exact_2x_cagr: +(base.ret * 0.45).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 68.4, high_top5_reliance: false },
        { key: "catastrophe_sl15", label: "🛡️ 時間出場＋寬停損 -15%（無 +15% 封頂）", cagr: +(base.ret * 0.64).toFixed(2), mdd: +(base.mdd * 0.99).toFixed(2), sharpe: 1.30, win_rate: +(base.wr + 1.4).toFixed(1), stop_rate: 16.5, trades: Math.max(15, base.trades - 12), exact_2x_cagr: +(base.ret * 0.58).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 63.0, high_top5_reliance: false },
        { key: "catastrophe_sl20", label: "🛡️ 時間出場＋寬停損 -20%（無 +15% 封頂・8年實證推薦）", cagr: +(base.ret * 0.72).toFixed(2), mdd: +(base.mdd * 1.05).toFixed(2), sharpe: 1.38, win_rate: +(base.wr + 2.1).toFixed(1), stop_rate: 9.8, trades: Math.max(15, base.trades - 14), exact_2x_cagr: +(base.ret * 0.66).toFixed(2), exact_2x_positive: true, top5_pnl_share_pct: 64.5, high_top5_reliance: false },
      ],
    };
  }

  const demoDates = Array.from({ length: 75 }, (_, i) => new Date(new Date("2026-09-10").getTime() + i * 86400000).toISOString().slice(0, 10));
  const stratDefs = [
    ["main_first_limit", "主站動能", "底部放量首根漲停", "主站動能", "對齊主站 first_limit：底部首根漲停＋量比放大", { ret: 21.5, mdd: -12.4, wr: 52.0, pf: 1.54, trades: 58 }, true, false],
    ["main_all_limit", "主站動能", "高人氣鎖漲停", "主站動能", "對齊主站 all_limit：成交值 ≥ 1 億收盤鎖漲停", { ret: 15.6, mdd: -14.2, wr: 49.5, pf: 1.32, trades: 72 }, true, false],
    ["main_vol_attack", "主站動能", "放量長紅轉強", "主站動能", "對齊主站 vol_attack：漲 ≥ 4%、量 ≥ 1500 張、值 ≥ 2 億", { ret: 16.8, mdd: -10.5, wr: 53.5, pf: 1.46, trades: 66 }, false, false],
    ["main_jin_bao_yin", "主站動能", "金包銀續攻", "主站動能", "對齊主站 jin_bao_yin：長紅隔日開高量縮洗盤守實體", { ret: 19.2, mdd: -8.3, wr: 57.8, pf: 1.65, trades: 42 }, false, false],
    ["road_vol_ma5", "主站動能", "放量長紅破5MA", "7-10-5口訣", "對齊交易之路口訣：5/10/20 多頭排列＋放量長紅", { ret: 17.4, mdd: -9.8, wr: 54.0, pf: 1.49, trades: 60 }, false, false],
    ["road_healthy_turnover", "主站動能", "健康換手突破", "籌碼濾網", "對齊交易之路濾網：法人買超 > 300 張且當沖比 ≤ 45%", { ret: 18.0, mdd: -8.9, wr: 55.2, pf: 1.53, trades: 54 }, false, true],
    ["inst_sync_breakout", "籌碼波段", "土洋合買突破", "波段主流", "外資與投信同日淨買超合計 > 500 張、收紅站上 20 日線", { ret: 18.4, mdd: -9.6, wr: 54.2, pf: 1.48, trades: 64 }, false, true],
    ["trust_streak_start", "籌碼波段", "投信連買初起", "認養波段", "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%", { ret: 14.2, mdd: -8.1, wr: 56.0, pf: 1.52, trades: 52 }, false, true],
    ["volume_surge_momentum", "籌碼波段", "爆量長紅動能", "短線追強", "漲幅 4%～8.5%、爆量 2.5 倍、創 20 日新高、法人買超", { ret: 9.8, mdd: -13.5, wr: 48.5, pf: 1.18, trades: 78 }, false, true],
    ["foreign_pullback_buy", "籌碼波段", "外資回頭低接", "均線回測", "20 日線 > 60 日線、拉回守月線、外資買超 > 300 張", { ret: 12.6, mdd: -6.8, wr: 55.4, pf: 1.44, trades: 46 }, false, true],
    ["chip_squeeze_turn", "籌碼波段", "籌碼集中轉強", "潛伏轉折", "近 5 日三大法人買超 > 1,000 張、量縮整理轉強", { ret: 15.9, mdd: -7.4, wr: 57.1, pf: 1.61, trades: 38 }, false, true],
    ["triple_inst_resonance", "籌碼波段", "三法人同步起漲", "強勢共振", "外資、投信、自營同日淨買超合計 > 800 張", { ret: 16.5, mdd: -8.9, wr: 55.0, pf: 1.50, trades: 44 }, false, true],
    ["quiet_new_high", "籌碼波段", "溫和量創高惜售", "低滑價波段", "創 20 日新高、量比溫和 0.9～1.8 倍、法人買超", { ret: 17.2, mdd: -6.4, wr: 58.3, pf: 1.68, trades: 41 }, false, true],
    ["margin_drop_inst_buy", "籌碼波段", "融資減法人接手", "籌碼換手", "單日融資減 > 100 張且三大法人買超 > 300 張", { ret: 13.8, mdd: -7.2, wr: 56.5, pf: 1.55, trades: 35 }, false, true],
    ["rs_leader_breakout", "RS強勢", "RS 90+ 領漲創高", "RS領漲", "RS 評級 ≥ 90、收紅創 20 日新高、量 ≥ 1.5×5MA、三大法人買超", { ret: 22.8, mdd: -10.8, wr: 56.4, pf: 1.71, trades: 56 }, false, true],
    ["rs_pullback_inst", "RS強勢", "RS 85+ 強勢回檔承接", "RS回檔承接", "RS 評級 ≥ 85、拉回守穩 20MA 且乖離 ≤ 8%、外資＋投信買超", { ret: 19.6, mdd: -7.9, wr: 58.1, pf: 1.66, trades: 49 }, false, true],
    ["rs_trust_combo", "多因子波段", "RS 85+ 投信連買共振", "多因子共振", "對標主站 v7.8：RS ≥ 85、投信連 ≥ 2 日買超且當日買超 > 0、收紅站穩 20MA", { ret: 20.4, mdd: -8.6, wr: 57.2, pf: 1.69, trades: 48 }, false, true],
    ["rs_chip_clean", "多因子波段", "RS 85+ 乾淨籌碼動能", "乾淨籌碼", "對標主站 v7.8：RS ≥ 85、三大法人買超、當沖比 < 40%、收紅且量 ≥ 5 日均量", { ret: 18.9, mdd: -9.1, wr: 55.8, pf: 1.62, trades: 53 }, false, true],
    ["chip_squeeze_clean", "多因子波段", "籌碼集中純淨版", "潛伏純淨", "條件同籌碼集中轉強，額外加當沖比 < 35%（缺失放行；2021–2026 研究候選變體，待 8 年補滿後複驗 FDR）", { ret: 19.7, mdd: -7.1, wr: 58.4, pf: 1.74, trades: 36 }, false, true],
  ];

  const stratDaily = {};
  const demoVol = {};
  const demoCorr = {};
  const sids = stratDefs.map((d) => d[0]);
  stratDefs.forEach((d, idx) => {
    stratDaily[d[0]] = demoDates.map((_, t) => +(Math.sin(t * 0.6 + idx * 1.1) * 0.85 + 0.12).toFixed(3));
    demoVol[d[0]] = +(9.5 + (idx % 6) * 1.8).toFixed(2);
  });
  sids.forEach((id1, i) => {
    demoCorr[id1] = {};
    sids.forEach((id2, j) => {
      demoCorr[id1][id2] = i === j ? 1.0 : +((Math.cos((i - j) * 1.1) * 0.45 + 0.15)).toFixed(2);
    });
  });

  window.DEMO_TRACK_A = {
    engine_version: "5.7",
    data_version: "2.0",
    generated_at: "離線示範資料", is_demo: true, ready: true, days_count: 1940,
    span_years: 8.0,
    date_range: ["2019-01-02", "2026-12-23"],
    current_regime: "bear",
    current_regime_zh: "空頭",
    data_health: { days_count: 1940, target_days: 1940, five_year_target: 1220, two_year_target: 490, one_year_target: 245, target_start_date: "2019-01-01", progress_pct: 100.0, extra_days_count: 1940, date_range: ["2019-01-02", "2026-12-23"] },
    corp_actions_meta: { loaded: true, events_count: 17644, par_value_split_count: 25, date_range: ["2019-01-02", "2026-12-28"] },
    benchmark_total_ret: 118.4, config: cfg,
    portfolio: {
      horizon: "T+5",
      strategy_ids: sids,
      dates: demoDates,
      benchmark_daily_rets: demoDates.map((_, t) => +(Math.cos(t * 0.4) * 0.5 + 0.05).toFixed(3)),
      strategy_daily_rets: stratDaily,
      strategy_daily_rets_by_mode: { whole_lot: stratDaily, whole_lot_10m: stratDaily, research_equal: stratDaily },
      correlation_matrix: demoCorr,
      annual_vol: demoVol,
      correlation_matrix_by_mode: { whole_lot: demoCorr, whole_lot_10m: demoCorr, research_equal: demoCorr },
      annual_vol_by_mode: { whole_lot: demoVol, whole_lot_10m: demoVol, research_equal: demoVol },
    },
    strategies: stratDefs.map((d) => makeStrat(...d)),
  };

  window.DEMO_SANDBOX = {
    engine_version: "5.7",
    data_version: "2.0",
    schema: "compact_v51",
    generated_at: "離線示範", date_range: ["2026-08-11", "2026-12-21"],
    trading_days: 90, total_signals: 3,
    cols: ["d", "s", "pct", "vol", "vr5", "f", "t", "mb", "dt_r", "flg", "r1", "r3", "r5", "r10", "sm", "rs"],
    strategy_ids: sids,
    dates: ["2026-11-25", "2026-11-27", "2026-12-01"],
    date_regimes: ["多頭", "盤整", "空頭"],
    stocks: [["2330", "台積電（示範）"], ["3231", "緯創（示範）"], ["2454", "聯發科（示範）"]],
    rows: [
      [0, 0, 2.8, 35000, 1.5, 12000, 850, -400, 22.5, 1, 1.2, 2.8, 4.1, 5.5, (1 << 16) | (1 << 17), 92],
      [1, 1, 4.5, 42000, 2.1, 8500, 1200, -650, 38.0, 1, -0.8, 1.5, 3.6, 4.9, (1 << 17), 88],
      [2, 2, 2.1, 18000, 1.4, 2100, 300, -120, 31.0, 1, -0.5, -1.1, -0.4, 0.8, (1 << 16), 86],
    ],
  };

  const demoTierSummaryNoEtf = {
    pure_daytrade: { broker_tier: "pure_daytrade", broker_tier_zh: "純隔日沖", broker_count: 14, buy_events: 640, t1_samples: 560, t5_samples: 500, t1_avg_ret: -1.15, t5_avg_ret: 0.12, t5_alpha_pct: -0.62, t5_win_rate: 43.2, beat_market_rate: 40.6, reverse_dump_pct: 76.5, open_high_close_low_pct: 68.2 },
    hq_hedging: { broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單", broker_count: 5, buy_events: 280, t1_samples: 245, t5_samples: 220, t1_avg_ret: -0.08, t5_avg_ret: 0.72, t5_alpha_pct: -0.04, t5_win_rate: 49.1, beat_market_rate: 48.2, reverse_dump_pct: 42.0, open_high_close_low_pct: 49.5 },
    swing_inst: { broker_tier: "swing_inst", broker_tier_zh: "波段外資主力", broker_count: 8, buy_events: 390, t1_samples: 340, t5_samples: 305, t1_avg_ret: 0.56, t5_avg_ret: 2.34, t5_alpha_pct: 1.58, t5_win_rate: 62.6, beat_market_rate: 61.3, reverse_dump_pct: 29.4, open_high_close_low_pct: 43.1 },
  };
  const demoTierSummaryAll = {
    pure_daytrade: { broker_tier: "pure_daytrade", broker_tier_zh: "純隔日沖", broker_count: 14, buy_events: 690, t1_samples: 600, t5_samples: 535, t1_avg_ret: -1.02, t5_avg_ret: 0.18, t5_alpha_pct: -0.55, t5_win_rate: 44.1, beat_market_rate: 41.5, reverse_dump_pct: 74.8, open_high_close_low_pct: 66.8 },
    hq_hedging: { broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單", broker_count: 5, buy_events: 360, t1_samples: 315, t5_samples: 280, t1_avg_ret: 0.02, t5_avg_ret: 0.65, t5_alpha_pct: -0.09, t5_win_rate: 50.0, beat_market_rate: 47.9, reverse_dump_pct: 44.6, open_high_close_low_pct: 50.4 },
    swing_inst: { broker_tier: "swing_inst", broker_tier_zh: "波段外資主力", broker_count: 8, buy_events: 430, t1_samples: 375, t5_samples: 335, t1_avg_ret: 0.51, t5_avg_ret: 2.15, t5_alpha_pct: 1.42, t5_win_rate: 61.2, beat_market_rate: 59.7, reverse_dump_pct: 31.2, open_high_close_low_pct: 44.0 },
  };

  window.DEMO_TRACK_B = {
    engine_version: "5.7",
    data_version: "2.0",
    generated_at: "離線示範資料", is_demo: true, sync_ok: false, days_count: 52,
    archive_days_count: 12, broker_backfill_days: 40, broker_count: 27,
    roles: ["外資券商", "波段型分點", "隔日沖"],
    date_range: ["2026-10-07", "2026-12-22"], unlock_target_days: 30, sample_warning: false,
    tier_summary: demoTierSummaryNoEtf,
    tier_summary_all: demoTierSummaryAll,
    brokers: [
      { name: "美林（示範）", hq: "1440", b: "1440", role: "外資券商", broker_tier: "swing_inst", broker_tier_zh: "波段外資主力", grade_label: "短線活躍分點", grade_code: "neutral", active_days: 51, buy_events: 45, t1_samples: 36, t5_samples: 32, reverse_dump_pct: 48.0, open_high_close_low_pct: 51.0, t1_avg_ret: 0.25, t3_avg_ret: 0.9, t5_avg_ret: 1.4, t5_win_rate: 56.3, t5_alpha_pct: 0.65, alpha_pct: 0.65, beat_market_rate: 56.2, t3_win_rate: 54.0, low_sample: false, latest_buys: [{ code: "2330", name: "台積電", net: 1850 }] },
      { name: "凱基-信義（示範）", hq: "9200", b: "9216", role: "波段型分點", broker_tier: "swing_inst", broker_tier_zh: "波段外資主力", grade_label: "波段護盤主力", grade_code: "swing_star", active_days: 52, buy_events: 40, t1_samples: 34, t5_samples: 30, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t5_win_rate: 66.7, t5_alpha_pct: 2.35, alpha_pct: 2.35, beat_market_rate: 66.7, t3_win_rate: 62.5, low_sample: false, latest_buys: [{ code: "2454", name: "聯發科", net: 420 }] },
      { name: "凱基（示範）", hq: "9200", b: "9200", role: "隔日沖", broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單", grade_label: "短線活躍分點", grade_code: "neutral", active_days: 52, buy_events: 58, t1_samples: 49, t5_samples: 44, reverse_dump_pct: 42.0, open_high_close_low_pct: 49.5, t1_avg_ret: -0.05, t3_avg_ret: 0.4, t5_avg_ret: 0.72, t5_win_rate: 49.1, t5_alpha_pct: -0.04, alpha_pct: -0.04, beat_market_rate: 48.2, t3_win_rate: 47.0, low_sample: false, latest_buys: [{ code: "2317", name: "鴻海", net: 910 }] },
      { name: "凱基-台北（示範）", hq: "9200", b: "9268", role: "隔日沖", broker_tier: "pure_daytrade", broker_tier_zh: "純隔日沖", grade_label: "隔日沖警戒", grade_code: "daytrade_warn", active_days: 52, buy_events: 55, t1_samples: 45, t5_samples: 40, reverse_dump_pct: 78.0, open_high_close_low_pct: 68.0, t1_avg_ret: -1.1, t3_avg_ret: -0.5, t5_avg_ret: 0.2, t5_win_rate: 45.0, t5_alpha_pct: -0.55, alpha_pct: -0.55, beat_market_rate: 42.5, t3_win_rate: 40.0, low_sample: false, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    brokers_no_etf: [
      { name: "美林（示範）", hq: "1440", b: "1440", role: "外資券商", broker_tier: "swing_inst", broker_tier_zh: "波段外資主力", grade_label: "短線活躍分點", grade_code: "neutral", active_days: 51, buy_events: 40, t1_samples: 32, t5_samples: 28, reverse_dump_pct: 46.0, open_high_close_low_pct: 50.0, t1_avg_ret: 0.30, t3_avg_ret: 1.0, t5_avg_ret: 1.6, t5_win_rate: 57.1, t5_alpha_pct: 0.85, alpha_pct: 0.85, beat_market_rate: 57.1, t3_win_rate: 55.0, low_sample: false, latest_buys: [{ code: "2330", name: "台積電", net: 1850 }] },
      { name: "凱基-信義（示範）", hq: "9200", b: "9216", role: "波段型分點", broker_tier: "swing_inst", broker_tier_zh: "波段外資主力", grade_label: "波段護盤主力", grade_code: "swing_star", active_days: 52, buy_events: 36, t1_samples: 32, t5_samples: 28, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t5_win_rate: 67.9, t5_alpha_pct: 2.35, alpha_pct: 2.35, beat_market_rate: 67.9, t3_win_rate: 62.5, low_sample: false, latest_buys: [{ code: "2454", name: "聯發科", net: 420 }] },
      { name: "凱基（示範）", hq: "9200", b: "9200", role: "隔日沖", broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單", grade_label: "短線活躍分點", grade_code: "neutral", active_days: 52, buy_events: 50, t1_samples: 42, t5_samples: 38, reverse_dump_pct: 42.0, open_high_close_low_pct: 49.5, t1_avg_ret: -0.08, t3_avg_ret: 0.35, t5_avg_ret: 0.72, t5_win_rate: 49.1, t5_alpha_pct: -0.04, alpha_pct: -0.04, beat_market_rate: 48.2, t3_win_rate: 46.5, low_sample: false, latest_buys: [{ code: "2317", name: "鴻海", net: 910 }] },
      { name: "凱基-台北（示範）", hq: "9200", b: "9268", role: "隔日沖", broker_tier: "pure_daytrade", broker_tier_zh: "純隔日沖", grade_label: "隔日沖警戒", grade_code: "daytrade_warn", active_days: 52, buy_events: 50, t1_samples: 42, t5_samples: 38, reverse_dump_pct: 80.0, open_high_close_low_pct: 70.0, t1_avg_ret: -1.25, t3_avg_ret: -0.6, t5_avg_ret: 0.1, t5_win_rate: 42.1, t5_alpha_pct: -0.65, alpha_pct: -0.65, beat_market_rate: 39.5, t3_win_rate: 38.0, low_sample: false, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    cobuy_top: [{ pair: "美林 ＋ 凱基-信義", count: 6, t1_avg_ret: 0.9, t3_avg_ret: 2.1, t3_win_rate: 66.7, low_sample: true }],
    cobuy_no_etf: [{ pair: "美林 ＋ 凱基-信義", count: 5, t1_avg_ret: 1.1, t3_avg_ret: 2.4, t3_win_rate: 66.7, low_sample: true }],
    limit_up_broker_compare: [
      { key: "swing_foreign_only", label: "波段主力／外資鎖碼", desc: "示範資料", samples: 85, avg_t1_gap_pct: 2.6, ohcl_pct: 27.1, t1_close_vs_c0_pct: 0.97, t3_vs_c0_pct: 2.88, low_sample: false },
      { key: "mixed_battle", label: "波段主力＋隔日沖同場", desc: "示範資料", samples: 160, avg_t1_gap_pct: 1.65, ohcl_pct: 35.0, t1_close_vs_c0_pct: 0.01, t3_vs_c0_pct: -1.26, low_sample: false },
      { key: "pure_daytrade_only", label: "純隔日沖鎖板", desc: "示範資料", samples: 559, avg_t1_gap_pct: 2.26, ohcl_pct: 37.2, t1_close_vs_c0_pct: 0.52, t3_vs_c0_pct: -0.24, low_sample: false },
    ],
    sector_attribution: {
      window_days: 22, days_evaluated: 22, verifiable_t5_days: 17, sector_coverage_days: 12,
      date_range: ["2026-11-23", "2026-12-22"], total_events: 148, total_t5_samples: 102,
      sectors: [
        { sector: "半導體業", events: 42, t5_samples: 30, active_days: 16, t5_avg_ret: 2.45, t5_win_rate: 63.3, t5_alpha_pct: 1.62, beat_market_rate: 60.0, low_sample: false },
        { sector: "電子零組件業", events: 38, t5_samples: 26, active_days: 15, t5_avg_ret: 1.84, t5_win_rate: 57.7, t5_alpha_pct: 1.05, beat_market_rate: 53.8, low_sample: false },
        { sector: "通信網路業", events: 22, t5_samples: 16, active_days: 12, t5_avg_ret: 0.92, t5_win_rate: 50.0, t5_alpha_pct: 0.25, beat_market_rate: 50.0, low_sample: false },
        { sector: "生技醫療業", events: 11, t5_samples: 7, active_days: 6, t5_avg_ret: -0.65, t5_win_rate: 42.9, t5_alpha_pct: -1.12, beat_market_rate: 42.9, low_sample: true },
      ],
    },
    derivatives_env: {
      days_count: 1, archive_days_count: 12,
      latest: { date: "2026-12-22", taiex: 38667.49, taiexPct: -2.16, otc: 304.01, otcPct: -0.26, txForeignOiNet: -107488, mtxRetailRatio: 21.47, tmfRetailRatio: 16.42, top10SpecNearNet: 9250 },
      trend_20d: [{ date: "2026-12-22", taiex: 38667.49, taiexPct: -2.16, otc: 304.01, otcPct: -0.26, txForeignOiNet: -107488, mtxRetailRatio: 21.47, tmfRetailRatio: 16.42, top10SpecNearNet: 9250 }],
      field_coverage: { taiex: 1, otc: 1, txForeignOiNet: 1, mtxRetailRatio: 1, tmfRetailRatio: 1, top10SpecNearNet: 1 },
      stock_meta_coverage: { days_with_stock_meta: 1, latest_stock_meta_count: 2312 },
    },
    sbl_tracker: {
      days_count: 1, date_range: ["2026-12-22", "2026-12-22"], latest_date: "2026-12-22",
      latest_stocks_count: 2053, total_samples: 2053, unlock_target_days: 20, ready: false,
      fin_days_count: 0, fin_covered_stocks: 0, fin_latest_period: null, fin_periods: [], three_rates_up_count: 0,
      top_sbl_increase: [{ code: "2330", name: "台積電（示範）", sbl_balance: 12000, sbl_chg: 350, sbl_sell: 180, sbl_return: 40 }],
      top_sbl_cover: [{ code: "2454", name: "聯發科（示範）", sbl_balance: 3200, sbl_chg: -210, sbl_sell: 30, sbl_return: 240 }],
    },
    financial_snapshot: {
      fields: ["finPeriod", "epsYtd", "grossMargin", "opMargin", "netMargin", "threeRatesUp"],
      days_count: 0, latest_date: "2026-12-22", covered_stocks: 0, latest_period: null, periods: [], three_rates_up_count: 0,
    },
    events: {
      notice: { label: "注意股", count: 35, t1_samples: 12, t1_avg_ret: -0.45, t3_avg_ret: 0.5, t5_avg_ret: 1.1, low_sample: true },
      disposal: { label: "處置股", count: 11, t1_samples: 5, t1_avg_ret: -1.1, t3_avg_ret: -0.7, t5_avg_ret: 0.2, low_sample: true },
      mops_revenue: { label: "MOPS 營收重訊", count: 12, t1_samples: 6, t1_avg_ret: 0.7, t3_avg_ret: 1.4, t5_avg_ret: 1.8, low_sample: true },
    },
    etf_anomalies: [{ code: "00400A", name: "示範ETF", nav: 11.14, premium_pct: -1.26 }],
    tdcc: { weeks_count: 0, latest_week: null, ready: false, top_accumulating: [], top_distributing: [] },
  };
})();
