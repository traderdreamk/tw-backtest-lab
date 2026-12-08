/* v2.0 離線示範資料包（當真實資料尚未產出時自動啟用預覽） */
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
    stop_loss_pct: -7.0, take_profit_pct: 15.0, horizons: [1, 3, 5, 10],
  };

  function makeStrat(id, name, tag, desc, base) {
    const hMap = {};
    [1, 3, 5, 10].forEach((h, idx) => {
      const mult = [0.45, 0.85, 1.0, 1.25][idx];
      const total = +(base.ret * mult).toFixed(2);
      const mdd = +(base.mdd * (0.65 + idx * 0.15)).toFixed(2);
      const trades = Math.max(18, Math.round(base.trades * (1.25 - idx * 0.12)));
      hMap[`T+${h}`] = {
        total_ret_pct: total, mdd_pct: mdd, win_rate_pct: +(base.wr + (idx - 1) * 1.6).toFixed(1),
        avg_ret_pct: +(total / trades * 4.5).toFixed(2), avg_win_pct: 4.8, avg_loss_pct: -3.2,
        profit_factor: +(base.pf + (idx - 1) * 0.08).toFixed(2), sharpe_est: +(1.1 + idx * 0.15).toFixed(2),
        trades, missed_limit_up: Math.max(1, Math.round(trades * 0.06)), low_sample: trades < 30,
        regime_stats: {
          "多頭": { trades: Math.round(trades * 0.52), win_rate: +(base.wr + 6.5).toFixed(1), avg_ret: +(1.9 + idx * 0.4).toFixed(2) },
          "盤整": { trades: Math.round(trades * 0.30), win_rate: +(base.wr - 2.0).toFixed(1), avg_ret: +(0.4 + idx * 0.15).toFixed(2) },
          "空頭": { trades: Math.round(trades * 0.18), win_rate: +(base.wr - 11.0).toFixed(1), avg_ret: +(-1.3 - idx * 0.2).toFixed(2) },
        },
        monthly_returns: [
          { ym: "2026-08", ret_pct: 2.4 }, { ym: "2026-09", ret_pct: -1.8 },
          { ym: "2026-10", ret_pct: 4.1 }, { ym: "2026-11", ret_pct: 3.2 }, { ym: "2026-12", ret_pct: 1.6 },
        ],
        equity_curve: makeCurve(48, total, mdd),
        recent_trades: [
          { code: "2330", name: "台積電（示範）", signal_date: "2026-11-24", entry_date: "2026-11-25", entry_px: 1025, exit_date: "2026-12-02", exit_px: 1065, raw_ret: 3.9, net_ret: 3.12, is_etf: false, reason: `T+${h}收盤`, regime: "多頭" },
          { code: "2317", name: "鴻海（示範）", signal_date: "2026-11-18", entry_date: "2026-11-19", entry_px: 212.5, exit_date: "2026-11-26", exit_px: 204, raw_ret: -4.0, net_ret: -4.78, is_etf: false, reason: `T+${h}收盤`, regime: "盤整" },
          { code: "3231", name: "緯創（示範）", signal_date: "2026-11-10", entry_date: "2026-11-11", entry_px: 118, exit_date: "2026-11-18", exit_px: 127.5, raw_ret: 8.05, net_ret: 7.26, is_etf: false, reason: `T+${h}收盤`, regime: "多頭" },
        ],
      };
    });
    return {
      id, name, tag, desc, horizons: hMap,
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

  window.DEMO_TRACK_A = {
    generated_at: "離線示範資料", is_demo: true, ready: true, days_count: 245,
    date_range: ["2025-12-08", "2026-12-08"], benchmark_total_ret: 8.5, config: cfg,
    strategies: [
      makeStrat("inst_sync_breakout", "土洋合買突破", "波段主流", "外資與投信同日淨買超合計 > 500 張、收紅站上 20 日線、量 > 5 日均量 1.5 倍", { ret: 18.4, mdd: -9.6, wr: 54.2, pf: 1.48, trades: 64 }),
      makeStrat("trust_streak_start", "投信連買初起", "認養波段", "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%、成交量 ≥ 800 張", { ret: 14.2, mdd: -8.1, wr: 56.0, pf: 1.52, trades: 52 }),
      makeStrat("volume_surge_momentum", "爆量長紅動能", "短線追強", "漲幅 4%～8.5%、量 ≥ 20 日均量 2.5 倍且 ≥ 2,000 張、創 20 日新高、法人買超", { ret: 9.8, mdd: -13.5, wr: 48.5, pf: 1.18, trades: 78 }),
      makeStrat("foreign_pullback_buy", "外資回頭低接", "均線回測", "20 日線 > 60 日線、前 3 日曾拉回守住 20 日線、當日收紅且外資買超 > 300 張", { ret: 12.6, mdd: -6.8, wr: 55.4, pf: 1.44, trades: 46 }),
      makeStrat("chip_squeeze_turn", "籌碼集中轉強", "潛伏轉折", "近 5 日三大法人買超 > 1,000 張、近 5 日振幅 < 6%、帶量站上 5/10 日線", { ret: 15.9, mdd: -7.4, wr: 57.1, pf: 1.61, trades: 38 }),
      makeStrat("triple_inst_resonance", "三法人同步起漲", "強勢共振", "外資、投信、自營同日淨買超合計 > 800 張、收紅站上 20 日線", { ret: 16.5, mdd: -8.9, wr: 55.0, pf: 1.50, trades: 44 }),
      makeStrat("quiet_new_high", "溫和量創高惜售", "低滑價波段", "創 20 日新高、量比 0.9～1.8 倍避開爆量隔日沖、三大法人買超 > 300 張", { ret: 17.2, mdd: -6.4, wr: 58.3, pf: 1.68, trades: 41 }),
      makeStrat("margin_drop_inst_buy", "融資減法人接手", "籌碼換手", "單日融資減 > 100 張且三大法人買超 > 300 張、收紅且量 ≥ 800 張", { ret: 13.8, mdd: -7.2, wr: 56.5, pf: 1.55, trades: 35 }),
    ],
  };

  window.DEMO_SANDBOX = {
    generated_at: "離線示範", date_range: ["2026-11-01", "2026-12-08"],
    cols: ["dt", "code", "name", "pct", "vol", "vr5", "f", "t", "inst", "above_ma20", "mb_chg", "dt_ratio", "locked", "r1", "r3", "r5", "r10"],
    rows: [
      ["2026-11-25", "2330", "台積電（示範）", 2.8, 35000, 1.5, 12000, 850, 13100, 1, -400, 22.5, 0, 1.2, 2.8, 4.1, 5.5],
      ["2026-11-27", "3231", "緯創（示範）", 4.5, 42000, 2.1, 8500, 1200, 9900, 1, -650, 38.0, 0, -0.8, 1.5, 3.6, 4.9],
      ["2026-12-01", "2317", "鴻海（示範）", 3.1, 51000, 1.7, 9400, 620, 10200, 1, -300, 28.4, 0, 0.5, -1.2, 2.1, 3.2],
    ],
  };

  window.DEMO_TRACK_B = {
    generated_at: "離線示範資料", is_demo: true, sync_ok: false, days_count: 1,
    date_range: ["2026-12-07", "2026-12-07"], unlock_target_days: 30, sample_warning: true,
    brokers: [
      { name: "凱基-永和（示範）", hq: "9200", b: "9207", role: "波段主力", buy_events: 15, t1_samples: 10, reverse_dump_pct: 20.0, open_high_close_low_pct: 40.0, t1_avg_ret: 0.65, t3_avg_ret: 1.9, t5_avg_ret: 2.8, t3_win_rate: 60.0, low_sample: true, latest_buys: [{ code: "2330", name: "台積電", net: 420 }] },
      { name: "元大-土城永寧（示範）", hq: "9800", b: "9812", role: "隔日沖", buy_events: 15, t1_samples: 10, reverse_dump_pct: 78.0, open_high_close_low_pct: 68.0, t1_avg_ret: -1.1, t3_avg_ret: -0.5, t5_avg_ret: 0.2, t3_win_rate: 40.0, low_sample: true, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    brokers_no_etf: [
      { name: "凱基-永和（示範）", hq: "9200", b: "9207", role: "波段主力", buy_events: 11, t1_samples: 8, reverse_dump_pct: 18.0, open_high_close_low_pct: 37.5, t1_avg_ret: 0.82, t3_avg_ret: 2.2, t5_avg_ret: 3.1, t3_win_rate: 62.5, low_sample: true, latest_buys: [{ code: "2330", name: "台積電", net: 420 }] },
      { name: "元大-土城永寧（示範）", hq: "9800", b: "9812", role: "隔日沖", buy_events: 14, t1_samples: 9, reverse_dump_pct: 80.0, open_high_close_low_pct: 70.0, t1_avg_ret: -1.25, t3_avg_ret: -0.6, t5_avg_ret: 0.1, t3_win_rate: 38.0, low_sample: true, latest_buys: [{ code: "3231", name: "緯創", net: 680 }] },
    ],
    cobuy_top: [{ pair: "凱基-永和 ＋ 永豐金-敦北", count: 3, t1_avg_ret: 0.9, t3_avg_ret: 2.1, t3_win_rate: 66.7, low_sample: true }],
    cobuy_no_etf: [{ pair: "凱基-永和 ＋ 永豐金-敦北", count: 2, t1_avg_ret: 1.1, t3_avg_ret: 2.4, t3_win_rate: 66.7, low_sample: true }],
    events: {
      notice: { label: "注意股", count: 35, t1_samples: 12, t1_avg_ret: -0.45, t3_avg_ret: 0.5, t5_avg_ret: 1.1, low_sample: true },
      disposal: { label: "處置股", count: 11, t1_samples: 5, t1_avg_ret: -1.1, t3_avg_ret: -0.7, t5_avg_ret: 0.2, low_sample: true },
      mops_revenue: { label: "MOPS 營收重訊", count: 12, t1_samples: 6, t1_avg_ret: 0.7, t3_avg_ret: 1.4, t5_avg_ret: 1.8, low_sample: true },
      mops_buyback: { label: "MOPS 庫藏股", count: 2, t1_samples: 2, t1_avg_ret: 1.5, t3_avg_ret: 2.8, t5_avg_ret: 3.4, low_sample: true },
    },
    etf_anomalies: [
      { code: "00400A", name: "示範ETF", nav: 11.14, premium_pct: -1.26 },
      { code: "00402A", name: "示範ETF2", nav: 8.55, premium_pct: -1.05 },
    ],
  };
})();
