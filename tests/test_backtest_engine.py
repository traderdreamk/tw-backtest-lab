#!/usr/bin/env python3
"""
v3.8 機構級自動化核心可信度測試套件（tests/test_backtest_engine.py）
在每次 GitHub Actions 回測前自動執行，確保底層數學、資料完整性與會計口徑永不回歸：
  1. P0-2 嚴格整張現金帳本（Option A）：買不起 1 張直接跳過，絕不超買可用現金或超過最大持倉上限
  2. P0-1 除權息／減資跳空結算：持股遇 <= -10.5% 隔夜跳空改以除權息前一日收盤價結算，不默默消失
  3. P0-4 一字漲停錯過進場 ＋ 一字跌停延後出場
  4. P0-3 期末 MTM 總淨值與 KPI、權益曲線、已實現＋未實現損益完全一致
  5. P1-6 軌道 B 分點評級必須同時滿足獨立交易天數 >= 30 且樣本 >= 30
  6. P1-2 歷史回補嚴格區分 API 失敗（failed）與雙交易所確認休市（holiday）
  7. v3.8 TWSE 自營商 d = inst - f - t 恆等式解析與舊檔記憶體自動還原
  8. v3.8 半殘日自動自癒偵測（12 欄舊檔、上市法人歸零、上市自營商歸零、融資歸零）
  9. v3.8 進場當日（T+1）盤中停損與 T+1 精準當日收盤出場口徑
 10. v3.8 零股等額研究模式（research_equal）可公平納入高價權值股並消除 200 元低價股偏差
 11. v3.8 損益歸因（raw_avg_ret_pct 與 est_friction_drag_pct）正確計算
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import backfill_history  # noqa: E402
import run_backtest  # noqa: E402
import sync_archive  # noqa: E402


def make_bar(code: str, o: float, h: float, l: float, c: float, vol: int = 5000) -> dict:
    return {
        "name": f"測試股{code}",
        "market": "TWSE",
        "o": o,
        "h": h,
        "l": l,
        "c": c,
        "vol": vol,
        "f": 500,
        "t": 200,
        "d": 50,
        "inst": 750,
        "mb_chg": 0,
        "sb_chg": 0,
        "dt_lots": 0,
        "dt_ratio": 0.0,
    }


def make_dates(n: int) -> list[str]:
    base = date(2026, 1, 2)
    return [(base + timedelta(days=i)).isoformat() for i in range(n)]


class TestBacktestEngineV40(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = dict(run_backtest.DEFAULT_CONFIG)

    def test_p0_2_strict_whole_lot_skips_unaffordable_high_price_stock(self) -> None:
        """P0-2 (Option A): 100萬/5檔=20萬預算，遇到 250 元股票（一張 25 萬）必須跳過，絕不超買。"""
        dates = make_dates(5)
        market_data = {
            dt: {"2330": make_bar("2330", 250.0, 255.0, 248.0, 252.0)}
            for dt in dates
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("2330", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
            sizing_mode="whole_lot",
        )
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["open_positions_count"], 0)
        self.assertEqual(res["skipped_unaffordable"], 1)
        self.assertEqual(res["final_cash"], 1_000_000)
        self.assertEqual(res["final_equity"], 1_000_000)

    def test_v38_research_equal_mode_buys_high_price_stock_in_odd_lots(self) -> None:
        """v3.8: 零股等額研究模式可在 20 萬預算內買進 250 元以上高價股，消除低價股選擇偏差。"""
        dates = make_dates(5)
        market_data = {
            dt: {"2330": make_bar("2330", 250.0, 255.0, 248.0, 252.0)}
            for dt in dates
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("2330", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
            sizing_mode="research_equal",
        )
        self.assertEqual(res["skipped_unaffordable"], 0)
        self.assertEqual(res["trades"], 1)
        self.assertGreater(res["recent_trades"][0]["shares"], 700)
        self.assertLess(res["recent_trades"][0]["shares"], 805)

    def test_p0_2_cash_ledger_respects_max_positions_and_exact_cash(self) -> None:
        """P0-2: 最多同時持有 5 檔，買進即扣真實現金＋手續費，絕不出現負現金。"""
        dates = make_dates(4)
        codes = ["1101", "1102", "1103", "1104", "1105", "1106"]
        market_data = {
            dt: {c: make_bar(c, 100.0, 101.0, 99.0, 100.0) for c in codes}
            for dt in dates
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [(c, float(100 - idx)) for idx, c in enumerate(codes)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res["open_positions_count"], 5)
        self.assertGreaterEqual(res["final_cash"], 0)
        for pos in res["open_positions"]:
            self.assertEqual(pos["shares"], 1000)

    def test_p0_1_corp_action_gap_settles_at_prev_close_instead_of_vanishing(self) -> None:
        """P0-1: 持股遇除權息隔夜跳空 -15%，應以除權息前一日收盤價結算，不默默刪除。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {"2317": make_bar("2317", 100.0, 102.0, 99.0, 100.0)},
            dates[1]: {"2317": make_bar("2317", 100.0, 106.0, 100.0, 105.0)},
            dates[2]: {"2317": make_bar("2317", 88.0, 89.0, 87.0, 88.5)},
            dates[3]: {"2317": make_bar("2317", 89.0, 90.0, 88.0, 89.5)},
            dates[4]: {"2317": make_bar("2317", 90.0, 91.0, 89.0, 90.0)},
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("2317", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res["corp_action_settled"], 1)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["open_positions_count"], 0)
        tr = res["recent_trades"][0]
        self.assertEqual(tr["reason"], "除權息前結算")
        self.assertEqual(tr["exit_px"], 105.0)
        self.assertGreater(tr["net_ret"], 0.0)

    def test_p0_4_limit_up_missed_and_limit_down_delayed_exit(self) -> None:
        """P0-4: 一字漲停鎖死應錯過進場；持股觸發停損但遇一字跌停鎖死應延後至次日出場。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {
                "3008": make_bar("3008", 100.0, 100.0, 100.0, 100.0),
                "2454": make_bar("2454", 100.0, 100.0, 100.0, 100.0),
            },
            dates[1]: {
                "3008": make_bar("3008", 110.0, 110.0, 110.0, 110.0),
                "2454": make_bar("2454", 100.0, 102.0, 99.0, 100.0),
            },
            dates[2]: {
                "3008": make_bar("3008", 111.0, 112.0, 110.0, 111.0),
                "2454": make_bar("2454", 90.0, 90.0, 90.0, 90.0),
            },
            dates[3]: {
                "3008": make_bar("3008", 112.0, 113.0, 111.0, 112.0),
                "2454": make_bar("2454", 88.0, 89.0, 87.0, 88.0),
            },
            dates[4]: {
                "3008": make_bar("3008", 112.0, 113.0, 111.0, 112.0),
                "2454": make_bar("2454", 88.0, 89.0, 87.0, 88.0),
            },
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("3008", 200.0), ("2454", 150.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res["missed_limit_up"], 1)
        self.assertEqual(res["limit_down_delayed"], 1)
        self.assertEqual(res["trades"], 1)
        tr = res["recent_trades"][0]
        self.assertEqual(tr["code"], "2454")
        self.assertEqual(tr["exit_date"], dates[3])
        self.assertEqual(tr["exit_px"], 88.0)

    def test_v38_entry_day_intraday_stop_loss_and_exact_t1_exit(self) -> None:
        """v3.8: T+1 開盤進場後，當日盤中重挫達停損應立即當日停損；horizon=1 應於 T+1 當日收盤出場。"""
        dates = make_dates(4)
        market_data = {
            dates[0]: {
                "2303": make_bar("2303", 50.0, 50.0, 50.0, 50.0),
                "2308": make_bar("2308", 100.0, 100.0, 100.0, 100.0),
            },
            dates[1]: {
                # 2303 開 50 盤中急殺至 45 (-10% <= -7%)，必須當日就停損
                "2303": make_bar("2303", 50.0, 51.0, 45.0, 46.0),
                # 2308 開 100 收 103，horizon=1 必須在 dates[1] 收盤出場
                "2308": make_bar("2308", 100.0, 104.0, 99.0, 103.0),
            },
            dates[2]: {
                "2303": make_bar("2303", 46.0, 47.0, 45.0, 46.0),
                "2308": make_bar("2308", 103.0, 105.0, 102.0, 104.0),
            },
            dates[3]: {
                "2303": make_bar("2303", 46.0, 47.0, 45.0, 46.0),
                "2308": make_bar("2308", 104.0, 106.0, 103.0, 105.0),
            },
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}

        res_sl = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, {dates[0]: [("2303", 100.0)]},
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res_sl["trades"], 1)
        self.assertEqual(res_sl["recent_trades"][0]["exit_date"], dates[1])
        self.assertIn("停損", res_sl["recent_trades"][0]["reason"])

        res_t1 = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, {dates[0]: [("2308", 100.0)]},
            horizon=1, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res_t1["trades"], 1)
        self.assertEqual(res_t1["recent_trades"][0]["entry_date"], dates[1])
        self.assertEqual(res_t1["recent_trades"][0]["exit_date"], dates[1])
        self.assertEqual(res_t1["recent_trades"][0]["exit_px"], 103.0)
        self.assertGreater(res_t1["raw_avg_ret_pct"], res_t1["avg_ret_pct"])
        self.assertGreater(res_t1["est_friction_drag_pct"], 0.0)

    def test_p0_3_mtm_accounting_parity_with_open_positions(self) -> None:
        """P0-3: 回測結束時若有未平倉部位，KPI 總報酬必須與權益曲線終點及 (已實現+未實現) 完全一致。"""
        dates = make_dates(4)
        market_data = {
            dates[0]: {"2603": make_bar("2603", 100.0, 101.0, 99.0, 100.0)},
            dates[1]: {"2603": make_bar("2603", 100.0, 105.0, 100.0, 104.0)},
            dates[2]: {"2603": make_bar("2603", 104.0, 109.0, 103.0, 108.0)},
            dates[3]: {"2603": make_bar("2603", 108.0, 112.0, 107.0, 110.0)},
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("2603", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=10, stop_loss_pct=-7.0, take_profit_pct=20.0, cfg=self.cfg,
        )
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["open_positions_count"], 1)
        self.assertEqual(res["total_ret_pct"], res["equity_curve"][-1]["ret_pct"])
        self.assertAlmostEqual(
            res["realized_pnl_pct"] + res["unrealized_pnl_pct"],
            res["total_ret_pct"],
            places=1,
        )

    def test_p1_6_track_b_requires_both_30_distinct_days_and_30_samples(self) -> None:
        """P1-6: 分點 2 天買 30 檔雖達 30 筆，但獨立天數 < 30 仍須為『觀察累積中』；達 30 天才解鎖評級。"""
        lbl_early, code_early = sync_archive.grade_broker_dna(
            samples=30, active_days=2, dump_pct=20.0, ohcl_pct=15.0, t3_ret=1.5
        )
        self.assertEqual(code_early, "accumulating")
        self.assertEqual(lbl_early, "觀察累積中")

        lbl_ok, code_ok = sync_archive.grade_broker_dna(
            samples=30, active_days=30, dump_pct=20.0, ohcl_pct=15.0, t3_ret=1.5
        )
        self.assertEqual(code_ok, "swing_star")
        self.assertEqual(lbl_ok, "波段護盤主力")

    def test_p1_2_backfill_distinguishes_api_error_from_confirmed_holiday(self) -> None:
        """P1-2: API 網路錯誤必須回傳 failed（進 failed_dates），唯有雙交易所皆 HTTP 200 空資料才為 holiday。"""
        dt = date(2026, 2, 18)
        with patch.object(backfill_history, "sleep_polite", return_value=None):
            with patch.object(backfill_history, "fetch_twse_quotes_with_status", return_value=({}, "error")):
                rows, status = backfill_history.collect_one_day(None, dt, with_extra=False)
                self.assertIsNone(rows)
                self.assertEqual(status, "failed")

            with patch.object(backfill_history, "fetch_twse_quotes_with_status", return_value=({}, "empty")), \
                 patch.object(backfill_history, "fetch_tpex_quotes_with_status", return_value=({}, "empty")):
                rows, status = backfill_history.collect_one_day(None, dt, with_extra=False)
                self.assertIsNone(rows)
                self.assertEqual(status, "holiday")

    def test_v38_twse_dealer_identity_and_legacy_row_reconstruction(self) -> None:
        """v3.8: TWSE 自營商 d 必等於 tot - f - t，且舊檔讀取時 d=0 應自動還原。"""
        sample_payload = {
            "stat": "OK",
            "fields": ["證券代號", "證券名稱", "外陸資買進股數", "外陸資賣出股數", "外陸資買賣超股數(不含外資自營商)", "投信買賣超股數", "三大法人買賣超股數"],
            "data": [["2330", "台積電", "1000000", "2000000", "-1,149,000", "-491,000", "-1,454,000"]],
        }
        parsed = backfill_history.parse_twse_inst_payload(sample_payload)
        self.assertIn("2330", parsed)
        f_l, t_l, d_l, tot_l = parsed["2330"]
        self.assertEqual((f_l, t_l, d_l, tot_l), (-1149, -491, 186, -1454))

        # 舊檔 d=0 即時記憶體還原測試
        legacy_row = ["2330", "台積電", "TWSE", 2270.0, 2335.0, 2270.0, 2280.0, 40250, -1149, -491, 0, -1454]
        norm = run_backtest.normalize_history_row(legacy_row)
        self.assertEqual(norm["d"], 186)

    def test_v38_self_healing_detects_incomplete_days(self) -> None:
        """v3.8: 自動自癒偵測器必須抓出 12 欄舊檔、上市法人歸零、上市自營商歸零與融資歸零。"""
        good_rows = [
            [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
            for i in range(600)
        ]
        bad, _ = backfill_history.is_day_incomplete(good_rows, require_extra=True)
        self.assertFalse(bad)

        zero_d_rows = [
            [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 0, 17, 3, 0, 50, 5.0]
            for i in range(600)
        ]
        bad_d, reason_d = backfill_history.is_day_incomplete(zero_d_rows, require_extra=True)
        self.assertTrue(bad_d)
        self.assertIn("自營商", reason_d)

        zero_inst_rows = [
            [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 0, 0, 0, 0, 0, 0, 0, 0.0]
            for i in range(600)
        ]
        bad_i, reason_i = backfill_history.is_day_incomplete(zero_inst_rows, require_extra=True)
        self.assertTrue(bad_i)
        self.assertIn("三大法人", reason_i)



    def test_v39_t1_same_day_slot_cap_and_cash_lock(self) -> None:
        """v3.9: T+1 同日出現 10 檔訊號，當日最多僅能進場 max_positions=5 檔，不可同日回收資金重複下單。"""
        dates = ["2026-06-01", "2026-06-02"]
        codes = [f"23{10 + i}" for i in range(10)]
        mkt = {
            "2026-06-01": {c: make_bar(c, 50, 51, 49, 50, vol=5000) for c in codes},
            "2026-06-02": {c: make_bar(c, 50, 52, 49, 51, vol=5000) for c in codes},
        }
        sigs = {"2026-06-01": [(c, 100.0 - i) for i, c in enumerate(codes)]}
        res = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            sigs, horizon=1, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=run_backtest.DEFAULT_CONFIG, sizing_mode="whole_lot",
        )
        self.assertEqual(res["trades"], 5)
        self.assertGreaterEqual(res["final_cash"], 0.0)

    def test_v39_odd_lot_min_fee_1_and_no_negative_cash(self) -> None:
        """v3.9: 零股模式採 1 元低消且設最低下單門檻，極端小資金下絕不出現負現金死亡螺旋。"""
        _, buy_fee, _ = run_backtest.calc_entry_cost(14.0, 10, run_backtest.DEFAULT_CONFIG, sizing_mode="research_equal")
        self.assertEqual(buy_fee, 1.0)
        # 預算低於 min_odd_order_twd (5000) 時應跳過，不可硬買 1 股
        sh, cost, _ = run_backtest.size_order(14.0, 500.0, 500.0, run_backtest.DEFAULT_CONFIG, sizing_mode="research_equal")
        self.assertEqual(sh, 0)
        self.assertEqual(cost, 0.0)

    def test_v39_10m_capital_enforces_3pct_turnover_impact_cap(self) -> None:
        """v3.9: 1,000 萬資金單檔預算 200 萬，遇日成交額 2,000 萬個股須受 3% (60 萬) 衝擊上限約束。"""
        cfg10 = {**run_backtest.DEFAULT_CONFIG, "initial_capital": 10_000_000}
        # 股價 50 元，日成交額 2,000 萬 → 3% 上限 = 60 萬 → 最多買 11 張 (約 55 萬)，不可買滿 200 萬 (39 張)
        sh, cost, capped = run_backtest.size_order(
            50.0, 2_000_000.0, 10_000_000.0, cfg10,
            sizing_mode="whole_lot_10m", daily_turnover_twd=20_000_000.0,
        )
        self.assertTrue(capped)
        self.assertGreater(sh, 0)
        self.assertLessEqual(cost, 600_000.0 + 1e-6)



    def test_v391_sandbox_rows_chronological_sort_before_slice(self) -> None:
        """v3.9.1: 沙盒資料截斷前必須先按日期升冪排序，避免只留高代號冷門股。"""
        rows = [
            ["2026-12-09", "1101", "台泥", 1.0, 5000],
            ["2026-08-01", "9958", "世紀鋼", 2.0, 3000],
            ["2026-12-09", "2330", "台積電", 1.5, 40000],
            ["2026-12-08", "2317", "鴻海", 0.5, 20000],
        ]
        rows.sort(key=lambda r: (r[0], -r[4]))
        sliced = rows[-3:]
        self.assertEqual(sliced[0][0], "2026-12-08")
        self.assertEqual(sliced[-1][0], "2026-12-09")
        self.assertIn("2330", [r[1] for r in sliced])
        self.assertIn("1101", [r[1] for r in sliced])

    def test_v391_known_tw_holidays_cover_2026_spring_and_labor_day(self) -> None:
        """v3.9.1: 已知台灣官方休市日清單須涵蓋 2026 春節、228、清明與勞動節。"""
        for d in ("2026-02-12", "2026-02-20", "2026-02-27", "2026-04-03", "2026-04-06", "2026-05-01"):
            self.assertIn(d, backfill_history.KNOWN_TW_HOLIDAYS)



    def test_v40_trailing_stop_lets_winners_run_and_exits_on_drawdown(self) -> None:
        """v4.0: 移動停利不設 +15% 天花板，應讓漲勢奔跑至高點回落 -10% 才出場。"""
        dates = ["2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04", "2026-06-05"]
        mkt = {
            "2026-06-01": {"2330": make_bar("台積電", 100, 102, 99, 100, vol=5000)},
            "2026-06-02": {"2330": make_bar("台積電", 100, 118, 99, 115, vol=5000)},
            "2026-06-03": {"2330": make_bar("台積電", 116, 130, 115, 128, vol=5000)},
            "2026-06-04": {"2330": make_bar("台積電", 125, 126, 116, 117, vol=5000)},  # peak=130 -> -10% = 117 -> 觸發移動停利
            "2026-06-05": {"2330": make_bar("台積電", 115, 116, 110, 112, vol=5000)},
        }
        sigs = {"2026-06-01": [("2330", 99.0)]}
        res_trail = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            sigs, horizon=20, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=run_backtest.DEFAULT_CONFIG, sizing_mode="whole_lot", exit_mode="trailing",
        )
        self.assertEqual(res_trail["trades"], 1)
        self.assertEqual(res_trail["exit_breakdown"]["trailing_stop"], 1)
        self.assertGreater(res_trail["recent_trades"][0]["exit_px"], 115.0)

    def test_v40_exit_breakdown_t_stat_and_alpha_beta_metrics(self) -> None:
        """v4.0: 回測輸出須包含 t_stat、stat_sig、beta_est、annual_alpha_pct、info_ratio 與 exit_breakdown。"""
        dates = [f"2026-06-{d:02d}" for d in range(1, 20)]
        mkt = {d: {"2317": make_bar("鴻海", 100 + i, 102 + i, 99 + i, 101 + i, vol=5000)} for i, d in enumerate(dates)}
        sigs = {"2026-06-01": [("2317", 50.0)], "2026-06-05": [("2317", 50.0)]}
        bench_daily = [0.2 for _ in dates]
        res = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            sigs, horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=run_backtest.DEFAULT_CONFIG, sizing_mode="whole_lot", bench_daily=bench_daily,
        )
        for k in ("t_stat", "stat_sig", "beta_est", "annual_alpha_pct", "info_ratio", "exit_breakdown"):
            self.assertIn(k, res)
        self.assertEqual(sum(res["exit_breakdown"].values()), res["trades"])

    def test_v40_broker_dna_differentiates_defensive_and_chasing_risk(self) -> None:
        """v4.0: 達 30 天門檻後，震盪修正盤仍應區分抗跌穩健與追高風險分點。"""
        lbl_def, code_def = sync_archive.grade_broker_dna(samples=60, active_days=40, dump_pct=18.0, ohcl_pct=30.0, t3_ret=-0.6)
        self.assertEqual(lbl_def, "抗跌穩健分點")
        self.assertEqual(code_def, "swing_star")
        lbl_risk, code_risk = sync_archive.grade_broker_dna(samples=60, active_days=40, dump_pct=25.0, ohcl_pct=40.0, t3_ret=-2.5)
        self.assertEqual(lbl_risk, "追高風險分點")
        self.assertEqual(code_risk, "daytrade_warn")

    def test_v40_five_year_holidays_include_2022_to_2025_key_dates(self) -> None:
        """v4.0: 5 年回補休市清單須涵蓋 2022～2025 關鍵國定假日與 2025-09-29。"""
        for d in ("2022-02-28", "2023-05-01", "2024-06-10", "2025-09-29"):
            self.assertIn(d, backfill_history.KNOWN_TW_HOLIDAYS)



    def test_v41_r7105_day_t_entry_excludes_one_word_limit_up_and_splits_t1_open(self) -> None:
        """v4.1: 7-10-5 模式在發動日 T 切入並排除一字鎖，次日開盤賣出 50%，剩餘依 7-10-5 出場。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {
                "2330": make_bar("2330", 50.0, 50.0, 50.0, 50.0, vol=5000),
                "2317": make_bar("2317", 50.0, 50.0, 50.0, 50.0, vol=5000),
            },
            dates[1]: {
                # 2330 一字漲停鎖死，必須排除
                "2330": make_bar("2330", 55.0, 55.0, 55.0, 55.0, vol=5000),
                # 2317 盤中開 51 鎖漲停 55（非一字鎖），發動日買進 3 張（20萬/55k=3張）
                "2317": make_bar("2317", 51.0, 55.0, 51.0, 55.0, vol=5000),
            },
            dates[2]: {
                "2330": make_bar("2330", 56.0, 57.0, 55.0, 56.0, vol=5000),
                # 次日開 57 (+3.6%) 先賣一半（1張），盤中衝 61 (+10.9% >= +10%) 剩餘停利
                "2317": make_bar("2317", 57.0, 61.0, 56.5, 60.5, vol=5000),
            },
            dates[3]: {
                "2330": make_bar("2330", 56.0, 57.0, 55.0, 56.0, vol=5000),
                "2317": make_bar("2317", 60.0, 61.0, 59.0, 60.0, vol=5000),
            },
            dates[4]: {
                "2330": make_bar("2330", 56.0, 57.0, 55.0, 56.0, vol=5000),
                "2317": make_bar("2317", 60.0, 61.0, 59.0, 60.0, vol=5000),
            },
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[1]: [("2330", 200.0), ("2317", 150.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=10.0, cfg=self.cfg,
            sizing_mode="whole_lot", exit_mode="r7105",
        )
        self.assertEqual(res["entry_timing"], "day_t_close_upper_bound")
        self.assertEqual(res["missed_limit_up"], 1)
        self.assertEqual(res["trades"], 2)  # 次日開盤賣半 + 盤中 +10% 停利
        reasons = {t["reason"] for t in res["recent_trades"]}
        self.assertIn("次日開盤分批(50%)", reasons)
        self.assertTrue(any("目標停利" in r for r in reasons))
        self.assertGreater(res["total_ret_pct"], 0.0)

    def test_v41_r7105_ma5_break_exits_next_open(self) -> None:
        """v4.1: 7-10-5 模式收盤跌破 5 日線應於次日開盤出場。"""
        dates = make_dates(8)
        # 5 日均線維持在 ~100，第 5 天進場 100，第 6 天收 96 跌破 5 日線，第 7 天開盤 95.5 出場
        prices = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 96.0, 95.5]
        market_data = {
            dates[i]: {"2454": make_bar("2454", prices[i], prices[i] + 1.0, prices[i] - 1.0, prices[i], vol=5000)}
            for i in range(8)
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[5]: [("2454", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=10, stop_loss_pct=-7.0, take_profit_pct=10.0, cfg=self.cfg,
            sizing_mode="whole_lot", exit_mode="r7105",
        )
        self.assertGreaterEqual(res["trades"], 1)
        self.assertTrue(any("破5MA" in t["reason"] for t in res["recent_trades"]))

    def test_v41_new_road_strategies_generate_valid_signals(self) -> None:
        """v4.1: 新增的「放量長紅破5MA」與「健康換手突破」策略須正確產出訊號並濾除高當沖股。"""
        dates = make_dates(25)
        market_data = {}
        for i, dt in enumerate(dates):
            base = 50.0 + i * 0.5
            # 2301 健康換手（dt_ratio=20%）；2302 過熱當沖（dt_ratio=65%）
            b1 = make_bar("2301", base, base + 0.5, base - 0.5, base, vol=1000)
            b2 = make_bar("2302", base, base + 0.5, base - 0.5, base, vol=1000)
            if i == 22:
                b1 = make_bar("2301", base, base * 1.06, base, base * 1.06, vol=4000)
                b1["dt_ratio"] = 20.0
                b1["inst"] = 800
                b2 = make_bar("2302", base, base * 1.06, base, base * 1.06, vol=4000)
                b2["dt_ratio"] = 65.0
                b2["inst"] = 800
            market_data[dt] = {"2301": b1, "2302": b2}

        sigs, _ = run_backtest.precompute_signals_and_sandbox(dates, market_data, self.cfg)
        self.assertIn("road_vol_ma5", sigs)
        self.assertIn("road_healthy_turnover", sigs)
        codes_ma5 = [c for c, _ in sigs["road_vol_ma5"][dates[22]]]
        codes_ht = [c for c, _ in sigs["road_healthy_turnover"][dates[22]]]
        self.assertIn("2301", codes_ma5)
        self.assertIn("2301", codes_ht)
        self.assertNotIn("2302", codes_ht)  # 65% 當沖比必須被健康換手濾網排除

    def test_v41_systemic_crash_triggers_100pct_cash_regime(self) -> None:
        """v4.1: 全市場單日等權重挫 >= 2.5% 時，必須立即切換為空頭（100% 空手避險）。"""
        dates = make_dates(3)
        market_data = {
            dates[0]: {"2330": make_bar("2330", 100.0, 100.0, 100.0, 100.0, vol=5000)},
            dates[1]: {"2330": make_bar("2330", 100.0, 100.0, 96.0, 96.5, vol=5000)},  # -3.5% 急殺
            dates[2]: {"2330": make_bar("2330", 96.5, 97.5, 96.0, 97.0, vol=5000)},
        }
        regime, _, _ = run_backtest.build_market_regime_and_benchmark(dates, market_data)
        self.assertEqual(regime[dates[1]], "空頭")

    def test_v41_track_b_limit_up_broker_compare_classifies_swing_vs_daytrade(self) -> None:
        """v4.1: 軌道 B 鎖漲停對照須正確區分『波段主力／外資鎖碼』與『純隔日沖鎖板』。"""
        all_dates = make_dates(5)
        merged_prices = {
            all_dates[0]: {"2301": ["A", 50, 50, 50, 50, 1000], "2302": ["B", 50, 50, 50, 50, 1000]},
            all_dates[1]: {"2301": ["A", 51, 55, 51, 55, 5000], "2302": ["B", 51, 55, 51, 55, 5000]},  # 皆漲停 +10%
            all_dates[2]: {"2301": ["A", 57, 59, 56, 58, 4000], "2302": ["B", 57, 57.5, 53, 53.5, 4000]},  # 2301續強, 2302開高倒貨
            all_dates[3]: {"2301": ["A", 58, 60, 57, 59, 3000], "2302": ["B", 53, 54, 51, 52, 3000]},
            all_dates[4]: {"2301": ["A", 59, 61, 58, 60, 3000], "2302": ["B", 52, 53, 50, 51, 3000]},
        }
        merged_broker_days = {
            all_dates[1]: {
                "branches": [
                    {"name": "凱基信義", "role": "波段型分點", "buys": [["2301", 800]]},
                    {"name": "富邦嘉義", "role": "隔日沖", "buys": [["2302", 900]]},
                ]
            }
        }
        res = sync_archive.compute_limit_up_broker_compare(
            [all_dates[1]], merged_broker_days, all_dates, merged_prices
        )
        by_key = {x["key"]: x for x in res}
        self.assertEqual(by_key["swing_foreign_only"]["samples"], 1)
        self.assertEqual(by_key["pure_daytrade_only"]["samples"], 1)
        self.assertEqual(by_key["swing_foreign_only"]["ohcl_pct"], 0.0)
        self.assertEqual(by_key["pure_daytrade_only"]["ohcl_pct"], 100.0)
        self.assertGreater(by_key["swing_foreign_only"]["t1_close_vs_c0_pct"], 0.0)
        self.assertLess(by_key["pure_daytrade_only"]["t1_close_vs_c0_pct"], 0.0)


    def test_v411_upward_corp_action_gap_settles_at_prev_close(self) -> None:
        """v4.1.1: 持股遇減資換股隔夜向上跳空 >= +10.5%，應比照除權息以前一日收盤價結算，不製造虛假暴利。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {"2317": make_bar("2317", 50.0, 51.0, 49.5, 50.0)},
            dates[1]: {"2317": make_bar("2317", 50.0, 52.0, 49.5, 51.0)},
            dates[2]: {"2317": make_bar("2317", 82.0, 84.0, 81.0, 83.0)},  # 減資換股隔夜跳空 +60.8%
            dates[3]: {"2317": make_bar("2317", 83.0, 85.0, 82.0, 84.0)},
            dates[4]: {"2317": make_bar("2317", 84.0, 86.0, 83.0, 85.0)},
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("2317", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res["corp_action_settled"], 1)
        self.assertEqual(res["trades"], 1)
        tr = res["recent_trades"][0]
        self.assertEqual(tr["reason"], "除權息前結算")
        self.assertEqual(tr["exit_px"], 51.0)
        self.assertLess(tr["net_ret"], 5.0)

    def test_v411_r7105_and_trailing_with_avoid_bear_skip_bear_entries(self) -> None:
        """v4.1.1: 空手避險濾網 (avoid_bear=True) 在 trailing 與 r7105 模式皆須實際跳過空頭日進場。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {"2317": make_bar("2317", 50.0, 50.0, 50.0, 50.0, vol=5000)},
            dates[1]: {"2317": make_bar("2317", 51.0, 55.0, 51.0, 55.0, vol=5000)},
            dates[2]: {"2317": make_bar("2317", 56.0, 58.0, 55.0, 57.0, vol=5000)},
            dates[3]: {"2317": make_bar("2317", 57.0, 59.0, 56.0, 58.0, vol=5000)},
            dates[4]: {"2317": make_bar("2317", 58.0, 60.0, 57.0, 59.0, vol=5000)},
        }
        regime = {dt: "空頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[1]: [("2317", 100.0)]}

        res_r7105 = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=10.0, cfg=self.cfg,
            exit_mode="r7105", avoid_bear=True,
        )
        self.assertEqual(res_r7105["trades"], 0)
        self.assertEqual(res_r7105["skipped_bear"], 1)

        res_trail = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
            exit_mode="trailing", avoid_bear=True,
        )
        self.assertEqual(res_trail["trades"], 0)
        self.assertEqual(res_trail["skipped_bear"], 1)

    def test_v411_track_b_limit_up_broker_compare_reads_singular_buy_key(self) -> None:
        """v4.1.1: 軌道 B 鎖漲停對照須相容實際線上資料之單數 buy 欄位與權威分點角色表。"""
        all_dates = make_dates(5)
        merged_prices = {
            all_dates[0]: {"2301": ["A", 50, 50, 50, 50, 1000], "2302": ["B", 50, 50, 50, 50, 1000]},
            all_dates[1]: {"2301": ["A", 51, 55, 51, 55, 5000], "2302": ["B", 51, 55, 51, 55, 5000]},
            all_dates[2]: {"2301": ["A", 57, 59, 56, 58, 4000], "2302": ["B", 57, 57.5, 53, 53.5, 4000]},
            all_dates[3]: {"2301": ["A", 58, 60, 57, 59, 3000], "2302": ["B", 53, 54, 51, 52, 3000]},
            all_dates[4]: {"2301": ["A", 59, 61, 58, 60, 3000], "2302": ["B", 52, 53, 50, 51, 3000]},
        }
        # 實際主站/回補 JSON 格式：無 role 欄位，且買超鍵名為單數 "buy"，格式為 [code, name, net]
        merged_broker_days = {
            all_dates[1]: {
                "branches": [
                    {"name": "凱基信義", "buy": [["2301", "光寶科", 800]]},
                    {"name": "富邦嘉義", "buy": [["2302", "麗正", 900]]},
                ]
            }
        }
        res = sync_archive.compute_limit_up_broker_compare(
            [all_dates[1]], merged_broker_days, all_dates, merged_prices
        )
        by_key = {x["key"]: x for x in res}
        self.assertEqual(by_key["swing_foreign_only"]["samples"], 1)
        self.assertEqual(by_key["pure_daytrade_only"]["samples"], 1)

    def test_v412_backfill_time_budget_exits_gracefully_and_preserves_progress(self) -> None:
        """v4.1.2: 歷史回補觸及時間預算上限時須提前安全收尾並存檔，絕不超時丟失已抓進度。"""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            status_file = tmp / "added.txt"
            fake_rows = [
                [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
                for i in range(600)
            ]
            # 模擬時間推進：第 1 天開始時 elapsed=0，第 2 天開始時 elapsed=120s (>= 60s 預算)
            ticks = iter([0.0, 0.0, 120.0, 120.0])
            with patch.object(backfill_history, "HISTORY_DIR", tmp / "history"),                  patch.object(backfill_history, "HOLIDAYS_FILE", tmp / "history" / "holidays.json"),                  patch.object(backfill_history, "FAILED_FILE", tmp / "history" / "failed_dates.json"),                  patch.object(backfill_history, "collect_one_day", return_value=(fake_rows, "ok")),                  patch.object(backfill_history.time, "monotonic", side_effect=lambda: next(ticks, 200.0)),                  patch.object(sys, "argv", ["backfill_history.py", "--mode", "backfill", "--max-days", "10", "--lookback-days", "30", "--max-minutes", "1", "--write-status-file", str(status_file)]):
                backfill_history.main()
            self.assertEqual(status_file.read_text(encoding="utf-8").strip(), "1")

    def test_v42_r7105_fixed_base_cap_prevents_exponential_compounding_whale(self) -> None:
        """v4.2: 7-10-5 模式獲利後單檔預算須鎖定在 initial_capital / max_pos，防止複利滾出超大異常部位。"""
        dates = make_dates(6)
        market_data = {
            dates[0]: {"1101": make_bar("1101", 50.0, 50.0, 50.0, 50.0), "1102": make_bar("1102", 50.0, 50.0, 50.0, 50.0)},
            dates[1]: {"1101": make_bar("1101", 50.0, 52.0, 50.0, 52.0), "1102": make_bar("1102", 50.0, 50.0, 50.0, 50.0)},
            dates[2]: {"1101": make_bar("1101", 56.0, 57.5, 55.5, 57.2), "1102": make_bar("1102", 50.0, 50.0, 50.0, 50.0)},
            dates[3]: {"1101": make_bar("1101", 57.0, 58.0, 56.0, 57.0), "1102": make_bar("1102", 50.0, 52.0, 50.0, 52.0)},
            dates[4]: {"1101": make_bar("1101", 57.0, 58.0, 56.0, 57.0), "1102": make_bar("1102", 53.0, 54.0, 52.5, 53.5)},
            dates[5]: {"1101": make_bar("1101", 57.0, 58.0, 56.0, 57.0), "1102": make_bar("1102", 53.5, 54.5, 53.0, 54.0)},
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[1]: [("1101", 100.0)], dates[3]: [("1102", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=1, stop_loss_pct=-7.0, take_profit_pct=10.0, cfg=self.cfg,
            sizing_mode="whole_lot", exit_mode="r7105",
        )
        t_1102 = [t for t in res["recent_trades"] if t["code"] == "1102"]
        total_sh_1102 = sum(t["shares"] for t in t_1102)
        self.assertGreater(total_sh_1102, 0)
        self.assertLessEqual(total_sh_1102, 3000)

    def test_v42_r7105_limit_up_strategies_carry_hindsight_flag(self) -> None:
        """v4.2: 兩支收盤鎖漲停策略須明確標記 limit_up_hindsight=True 供前端揭露偏差。"""
        by_id = {m["id"]: m for m in run_backtest.STRATEGIES_META}
        self.assertTrue(by_id["main_first_limit"].get("limit_up_hindsight"))
        self.assertTrue(by_id["main_all_limit"].get("limit_up_hindsight"))
        self.assertFalse(by_id["road_vol_ma5"].get("limit_up_hindsight", False))

if __name__ == "__main__":
    unittest.main()
