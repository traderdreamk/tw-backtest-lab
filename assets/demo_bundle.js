/* 離線示範資料包（當 data/results/ 尚未產出真實回測時自動啟用，讓您一打開即可預覽完整介面） */
(function () {
  function makeCurve(points, baseRet, ddFloor) {
    const out = [];
    const start = new Date("2025-12-10");
    let cur = 0;
    let peak = 0;
    for (let i = 0; i < points; i++) {
      const d = new Date(start.getTime() + i * 7 * 86400000);
      const iso = d.toISOString().slice(0, 10);
      const wave = Math.sin(i * 0.45) * 2.1 + (baseRet / points);
      cur = +(cur + wave).toFixed(2);
      if (cur > peak) peak = cur;
      const dd = +Math.max(ddFloor, cur - peak).toFixed(2);
      out.push({ date: iso, ret_pct: cur, dd_pct: dd });
    }
    return out;
  }

  const demoConfig = {
    initial_capital: 1000000,
    max_positions: 5,
    fee_rate: 0.001425,
    fee_discount: 0.28,
    min_fee: 20,
    tax_stock: 0.003,
    tax_etf: 0.001,
    slippage: 0.002,
    stop_loss_pct: -7.0,
    take_profit_pct: 15.0,
    horizons: [1, 3, 5, 10],
  };

  function makeStrat(id, name, tag, desc, base) {
    const hMap = {};
    [1, 3, 5, 10].forEach((h, idx) => {
      const mult = [0.45, 0.85, 1.0, 1.25][idx];
      const total = +(base.ret * mult).toFixed(2);
      const mdd = +(base.mdd * (0.65 + idx * 0.15)).toFixed(2);
      const trades = Math.max(18, Math.round(base.trades * (1.25 - idx * 0.12)));
      hMap[`T+${h}`] = {
        total_ret_pct: total,
        mdd_pct: mdd,
        win_rate_pct: +(base.wr + (idx - 1) * 1.8).toFixed(1),
        avg_ret_pct: +(total / trades * 4.5).toFixed(2),
        profit_factor: +(base.pf + (idx - 1) * 0.08).toFixed(2),
        trades,
        missed_limit_up: Math.max(1, Math.round(trades * 0.06)),
        low_sample: trades < 30,
        regime_stats: {
          "多頭": { trades: Math.round(trades * 0.52), win_rate: +(base.wr + 6.5).toFixed(1), avg_ret: +(1.9 + idx * 0.4).toFixed(2) },
          "盤整": { trades: Math.round(trades * 0.30), win_rate: +(base.wr - 2.0).toFixed(1), avg_ret: +(0.4 + idx * 0.15).toFixed(2) },
          "空頭": { trades: Math.round(trades * 0.18), win_rate: +(base.wr - 11.0).toFixed(1), avg_ret: +(-1.3 - idx * 0.2).toFixed(2) },
        },
        equity_curve: makeCurve(48, total, mdd),
        recent_trades: [
          { code: "2330", name: "台積電（示範）", signal_date: "2026-11-24", entry_date: "2026-11-25", entry_px: 1025.0, exit_date: "2026-12-02", exit_px: 1065.0, net_ret: 3.12, reason: `T+${h}收盤`, regime: "多頭" },
          { code: "2317", name: "鴻海（示範）", signal_date: "2026-11-18", entry_date: "2026-11-19", entry_px: 212.5, exit_date: "2026-11-26", exit_px: 204.0, net_ret: -4.78, reason: `T+${h}收盤`, regime: "盤整" },
          { code: "3231", name: "緯創（示範）", signal_date: "2026-11-10", entry_date: "2026-11-11", entry_px: 118.0, exit_date: "2026-11-18", exit_px: 127.5, net_ret: 7.26, reason: `T+${h}收盤`, regime: "多頭" },
          { code: "2603", name: "長榮（示範）", signal_date: "2026-11-03", entry_date: "2026-11-04", entry_px: 219.0, exit_date: "2026-11-07", exit_px: 203.5, net_ret: -7.82, reason: "停損(-7%)", regime: "空頭" },
          { code: "2454", name: "聯發科（示範）", signal_date: "2026-10-27", entry_date: "2026-10-28", entry_px: 1290.0, exit_date: "2026-11-04", exit_px: 1355.0, net_ret: 4.25, reason: `T+${h}收盤`, regime: "多頭" },
        ],
      };
    });

    const slGrid = [-4, -7, -10, -15];
    const rows = slGrid.map((sl, rIdx) => ({
      stop_loss: sl,
      cells: [1, 3, 5, 10].map((h, cIdx) => {
        const ret = +(base.ret * (0.45 + cIdx * 0.25) * (0.85 + rIdx * 0.08)).toFixed(2);
        return { ret, mdd: +(base.mdd * (0.7 + rIdx * 0.12)).toFixed(2), trades: hMap[`T+${h}`].trades };
      }),
    }));

    return {
      id,
      name,
      tag,
      desc,
      horizons: hMap,
      heatmap: { x_labels: ["T+1", "T+3", "T+5", "T+10"], rows },
    };
  }

  window.DEMO_TRACK_A = {
    generated_at: "離線示範資料",
    is_demo: true,
    ready: true,
    days_count: 245,
    date_range: ["2025-12-08", "2026-12-08"],
    config: demoConfig,
    strategies: [
      makeStrat("inst_sync_breakout", "土洋合買突破", "波段主流", "外資與投信同日淨買超且合計 > 500 張、收紅站上 20 日線、量 > 5 日均量 1.5 倍（日均量 ≥ 1,000 張）", { ret: 18.4, mdd: -9.6, wr: 54.2, pf: 1.48, trades: 64 }),
      makeStrat("trust_streak_start", "投信連買初起", "認養波段", "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%（防追高）、成交量 ≥ 800 張", { ret: 14.2, mdd: -8.1, wr: 56.0, pf: 1.52, trades: 52 }),
      makeStrat("volume_surge_momentum", "爆量長紅動能", "短線追強", "當日漲幅 4%～8.5%（避開已漲停）、量 ≥ 20 日均量 2.5 倍且 ≥ 2,000 張、創 20 日收盤新高、三大法人買超", { ret: 9.8, mdd: -13.5, wr: 48.5, pf: 1.18, trades: 78 }),
      makeStrat("foreign_pullback_buy", "外資回頭低接", "均線回測", "多頭排列（20 日線 > 60 日線）、前 3 日曾拉回但守住 20 日線、當日收紅且外資買超 > 300 張", { ret: 12.6, mdd: -6.8, wr: 55.4, pf: 1.44, trades: 46 }),
      makeStrat("chip_squeeze_turn", "籌碼集中轉強", "潛伏轉折", "近 5 日三大法人累計買超 > 1,000 張、近 5 日振幅 < 6%、當日量 > 5 日均量 1.3 倍收紅站上 5/10 日線", { ret: 15.9, mdd: -7.4, wr: 57.1, pf: 1.61, trades: 38 }),
    ],
  };

  window.DEMO_TRACK_B = {
    generated_at: "離線示範資料",
    is_demo: true,
    sync_ok: false,
    days_count: 3,
    date_range: ["2026-12-04", "2026-12-08"],
    unlock_target_days: 30,
    sample_warning: true,
    brokers: [
      { name: "凱基-台北（示範）", brokerCode: "9200", branchCode: "9268", role: "隔日沖主力", buy_events: 18, t1_samples: 12, reverse_dump_pct: 75.0, open_high_close_low_pct: 66.7, t1_avg_ret: -1.15, t3_avg_ret: -0.42, t5_avg_ret: 0.35, t3_win_rate: 41.7, low_sample: true },
      { name: "富邦-建國（示範）", brokerCode: "9600", branchCode: "9658", role: "隔日沖主力", buy_events: 15, t1_samples: 10, reverse_dump_pct: 70.0, open_high_close_low_pct: 60.0, t1_avg_ret: -0.84, t3_avg_ret: 0.25, t5_avg_ret: 0.90, t3_win_rate: 50.0, low_sample: true },
      { name: "元大-台北（示範）", brokerCode: "9800", branchCode: "9800", role: "波段大戶", buy_events: 14, t1_samples: 9, reverse_dump_pct: 22.2, open_high_close_low_pct: 33.3, t1_avg_ret: 0.92, t3_avg_ret: 2.35, t5_avg_ret: 3.10, t3_win_rate: 66.7, low_sample: true },
      { name: "摩根大通（示範）", brokerCode: "8440", branchCode: "8440", role: "外資波段", buy_events: 16, t1_samples: 11, reverse_dump_pct: 18.2, open_high_close_low_pct: 36.4, t1_avg_ret: 0.65, t3_avg_ret: 1.88, t5_avg_ret: 2.74, t3_win_rate: 63.6, low_sample: true },
      { name: "群益金鼎-大安（示範）", brokerCode: "9100", branchCode: "9131", role: "短線活躍", buy_events: 11, t1_samples: 7, reverse_dump_pct: 57.1, open_high_close_low_pct: 57.1, t1_avg_ret: -0.32, t3_avg_ret: 0.60, t5_avg_ret: 1.12, t3_win_rate: 57.1, low_sample: true },
    ],
    cobuy_top: [
      { pair: "元大-台北（示範） ＋ 摩根大通（示範）", count: 4, t1_avg_ret: 1.25, t3_avg_ret: 3.10, t3_win_rate: 75.0, low_sample: true },
      { pair: "凱基-台北（示範） ＋ 富邦-建國（示範）", count: 5, t1_avg_ret: -1.40, t3_avg_ret: -0.95, t3_win_rate: 40.0, low_sample: true },
    ],
    events: {
      notice: { count: 14, t1_avg_ret: -0.45, t3_avg_ret: 0.62, t5_avg_ret: 1.15, low_sample: true },
      disposal: { count: 5, t1_avg_ret: -1.20, t3_avg_ret: -0.85, t5_avg_ret: 0.40, low_sample: true },
    },
  };
})();
