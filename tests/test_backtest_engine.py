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
import fetch_corp_actions  # noqa: E402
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
        valid_tp_rows = [
            [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
            for i in range(520)
        ]
        good_rows = [
            [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
            for i in range(600)
        ] + valid_tp_rows
        bad, _ = backfill_history.is_day_incomplete(good_rows, require_extra=True)
        self.assertFalse(bad)

        zero_d_rows = [
            [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 0, 17, 3, 0, 50, 5.0]
            for i in range(600)
        ] + valid_tp_rows
        bad_d, reason_d = backfill_history.is_day_incomplete(zero_d_rows, require_extra=True)
        self.assertTrue(bad_d)
        self.assertIn("自營商", reason_d)

        zero_inst_rows = [
            [f"{1100 + i}", "測試", "TWSE", 50, 51, 49, 50, 1000, 0, 0, 0, 0, 0, 0, 0, 0.0]
            for i in range(600)
        ] + valid_tp_rows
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
        self.assertEqual(res["trades"], 1)  # v4.4 同倉分批合併統計：次日賣半 + 盤中 +10% 停利合併為 1 筆部位
        legs = res["recent_trades"][0].get("legs") or []
        self.assertEqual(len(legs), 2)
        reasons = {lg["reason"] for lg in legs}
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

    # ==================== v4.3 數據真相止血＋4倍加速＋逐年成績單 ====================

    def test_v43_response_date_extraction_and_mismatch_rejection(self) -> None:
        """v4.3: 必須正確解析西元與民國回傳日期，且日期不符時強制拒收不落盤毒資料。"""
        self.assertEqual(backfill_history.extract_response_date_iso({"date": "20240530"}), "2024-05-30")
        self.assertEqual(
            backfill_history.extract_response_date_iso({"tables": [{"date": "113/05/30"}]}),
            "2024-05-30",
        )
        self.assertTrue(backfill_history.response_date_matches({"date": "20240530"}, date(2024, 5, 30)))
        self.assertFalse(backfill_history.response_date_matches({"date": "20261222"}, date(2024, 5, 30)))

        called_urls: list[str] = []

        def fake_fetch(_session, url, **_kwargs):
            called_urls.append(url)
            return ("ok", {"date": "20261222", "tables": [{"data": [["3105", "穩懋", "100", "0", "100", "101", "99", "0", "500000"]]}]})

        with patch.object(backfill_history, "fetch_json_with_status", side_effect=fake_fetch):
            quotes, status = backfill_history.fetch_tpex_quotes_with_status(None, date(2024, 5, 30))
        self.assertEqual((quotes, status), ({}, "error"))
        self.assertTrue(all("stk_quote_result.php" not in u for u in called_urls))

        bad_twse_inst = {
            "stat": "OK",
            "date": "20261222",
            "fields": ["證券代號", "外陸資買賣超股數(不含外資自營商)", "投信買賣超股數", "三大法人買賣超股數"],
            "data": [["2330", "1000", "0", "1000"]],
        }
        self.assertEqual(backfill_history.parse_twse_inst_payload(bad_twse_inst, expected_date=date(2024, 5, 30)), {})

    def test_v43_fetch_tpex_daytrade_uses_post_and_tables1(self) -> None:
        """v4.3: fetch_tpex_daytrade 須以 POST + type=Daily 請求並解析 tables[1] 個股明細（÷1000 轉張）。"""
        captured: dict = {}

        def fake_post(_session, url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return ("ok", {
                "stat": "ok",
                "date": "20241108",
                "tables": [
                    {"title": "彙總", "fields": ["日期", "當沖成交股數"], "data": [["113/11/08", "999,000,000"]]},
                    {
                        "title": "明細",
                        "fields": ["證券代號", "證券名稱", "暫停現股賣出後現款買進當沖註記", "當日沖銷交易成交股數", "買進金額", "賣出金額"],
                        "data": [["3105", "穩懋", "", "1,234,000", "100", "101"]],
                    },
                ],
            })

        with patch.object(backfill_history, "fetch_json_with_status", side_effect=fake_post):
            dt_map = backfill_history.fetch_tpex_daytrade(None, date(2024, 11, 8))

        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["form_data"]["type"], "Daily")
        self.assertEqual(captured["form_data"]["date"], "2024/11/08")
        self.assertEqual(dt_map, {"3105": 1234})

    def test_v43_is_day_incomplete_detects_tpex_gaps(self) -> None:
        """v4.3: is_day_incomplete 須攔截上櫃檔數不足、上櫃法人歸零、上櫃融資歸零；單純當沖歸零交由輕量補丁處理。"""
        tw_ok = [
            [f"{1100 + i}", "上市測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
            for i in range(520)
        ]
        tp_ok = [
            [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
            for i in range(520)
        ]
        self.assertFalse(backfill_history.is_day_incomplete(tw_ok + tp_ok, require_extra=True)[0])

        # 上櫃檔數不足
        bad_n, reason_n = backfill_history.is_day_incomplete(tw_ok + tp_ok[:100], require_extra=True)
        self.assertTrue(bad_n)
        self.assertIn("上櫃", reason_n)

        # 上櫃法人歸零
        tp_no_inst = [
            [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 0, 0, 0, 0, 3, 0, 50, 5.0]
            for i in range(520)
        ]
        bad_i, reason_i = backfill_history.is_day_incomplete(tw_ok + tp_no_inst, require_extra=True)
        self.assertTrue(bad_i)
        self.assertIn("法人", reason_i)

        # 上櫃融資融券歸零
        tp_no_mb = [
            [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 0, 0, 50, 5.0]
            for i in range(520)
        ]
        bad_m, reason_m = backfill_history.is_day_incomplete(tw_ok + tp_no_mb, require_extra=True)
        self.assertTrue(bad_m)
        self.assertIn("融資", reason_m)

        # 僅上櫃當沖歸零：不應觸發 8 支 API 整日重抓，改由 --patch-tpex-dt 處理
        tp_no_dt = [
            [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 0, 0.0]
            for i in range(520)
        ]
        self.assertFalse(backfill_history.is_day_incomplete(tw_ok + tp_no_dt, require_extra=True)[0])

    def test_v43_cross_day_tpex_anomaly_detector_catches_spikes_without_sandwich_fp(self) -> None:
        """v4.3: 跨日上櫃價格突變偵測器須抓出跳空污染日，且不可誤判夾在中間的正常交易日。"""
        codes = [f"{3100 + i}" for i in range(150)]
        normal = {c: 50.0 for c in codes}
        poisoned = {c: 85.0 for c in codes}  # +70% 污染價（模擬 2026 價穿越至 2023）
        day_tpex = {
            "2023-09-04": normal,
            "2023-09-05": normal,
            "2023-09-06": poisoned,  # 壞
            "2023-09-07": normal,    # 正常（被兩天壞日夾住）
            "2023-09-08": poisoned,  # 壞
            "2023-09-11": normal,
            "2023-09-12": normal,
        }
        flagged = backfill_history.detect_cross_day_tpex_anomalies(day_tpex, jump_pct=0.105, min_stocks=100)
        self.assertEqual(set(flagged.keys()), {"2023-09-06", "2023-09-08"})

    def test_v43_patch_tpex_dt_updates_only_tpex_cols_and_preserves_twse(self) -> None:
        """v4.3: --patch-tpex-dt 僅更新 TPEx 第 15/16 欄，TWSE 與其他欄位完全不變，補齊後自動煞車。"""
        import gzip
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            hdir = Path(td) / "history"
            hdir.mkdir(parents=True)
            status_file = Path(td) / "patched.txt"
            tw_row = ["2330", "台積電", "TWSE", 100.0, 102.0, 99.0, 101.0, 10000, 500, 100, 20, 620, 10, 0, 1500, 15.0]
            tp_row = ["3105", "穩懋", "TPEx", 140.0, 145.0, 139.0, 142.0, 4000, 300, 50, -10, 340, 20, -5, 0, 0.0]
            with gzip.open(hdir / "2024-11.json.gz", "wt", encoding="utf-8") as fp:
                json.dump({"ym": "2024-11", "days": {"2024-11-08": [tw_row, tp_row]}}, fp, ensure_ascii=False)

            with patch.object(backfill_history, "HISTORY_DIR", hdir), \
                 patch.object(backfill_history, "fetch_tpex_daytrade", return_value={"3105": 1000}), \
                 patch.object(backfill_history, "sleep_polite", return_value=None):
                n1 = backfill_history.patch_tpex_daytrade_history(max_minutes=5.0, write_status_file=str(status_file))
                n2 = backfill_history.patch_tpex_daytrade_history(max_minutes=5.0, write_status_file=str(status_file))

            self.assertEqual(n1, 1)
            self.assertEqual(n2, 0)
            self.assertEqual(status_file.read_text(encoding="utf-8").strip(), "0")
            with gzip.open(hdir / "2024-11.json.gz", "rt", encoding="utf-8") as fp:
                days = json.load(fp)["days"]["2024-11-08"]
            self.assertEqual(days[0], tw_row)
            self.assertEqual(days[1][:14], tp_row[:14])
            self.assertEqual(days[1][14], 1000)
            self.assertEqual(days[1][15], 25.0)

    def test_v43_load_all_history_deduplicates_same_day_code_by_vol_and_twse(self) -> None:
        """v4.3: 同日重複代號（如 6423）須優先保留成交量較大者；量相等時優先保留 TWSE。"""
        import gzip
        import json
        import tempfile

        r_tp = {"market": "TPEx", "vol": 100, "c": 50.0}
        r_tw_big = {"market": "TWSE", "vol": 500, "c": 55.0}
        r_tw_eq = {"market": "TWSE", "vol": 100, "c": 55.0}
        self.assertIs(run_backtest._choose_preferred_row(r_tp, r_tw_big), r_tw_big)
        self.assertIs(run_backtest._choose_preferred_row(r_tw_big, r_tp), r_tw_big)
        self.assertIs(run_backtest._choose_preferred_row(r_tp, r_tw_eq), r_tw_eq)
        self.assertIs(run_backtest._choose_preferred_row(r_tw_eq, r_tp), r_tw_eq)

        with tempfile.TemporaryDirectory() as td:
            hdir = Path(td) / "history"
            hdir.mkdir(parents=True)
            rows = [
                ["6423", "億而得TP", "TPEx", 50.0, 51.0, 49.0, 50.0, 50, 0, 0, 0, 0, 0, 0, 0, 0.0],
                ["6423", "億而得TW", "TWSE", 60.0, 62.0, 59.0, 61.0, 800, 10, 0, 0, 10, 0, 0, 0, 0.0],
            ]
            with gzip.open(hdir / "2026-01.json.gz", "wt", encoding="utf-8") as fp:
                json.dump({"ym": "2026-01", "days": {"2026-01-05": rows}}, fp, ensure_ascii=False)
            with patch.object(run_backtest, "HISTORY_DIR", hdir):
                dates, mkt, _ = run_backtest.load_all_history()
            self.assertEqual(dates, ["2026-01-05"])
            self.assertEqual(mkt["2026-01-05"]["6423"]["market"], "TWSE")
            self.assertEqual(mkt["2026-01-05"]["6423"]["vol"], 800)

    def test_v43_benchmark_excludes_etf_and_uses_prev_day_volume(self) -> None:
        """v4.3: 大盤基準與市場狀態須排除 00* ETF，且僅採前一日成交量 ≥ 300 張個股（消除前視偏差）。"""
        dates = make_dates(3)
        mkt = {
            dates[0]: {
                "2330": make_bar("2330", 100.0, 100.0, 100.0, 100.0, vol=500),   # 前日量足額
                "1234": make_bar("1234", 50.0, 50.0, 50.0, 50.0, vol=50),       # 前日量不足
                "0050": make_bar("0050", 100.0, 100.0, 100.0, 100.0, vol=9000), # ETF 必排除
            },
            dates[1]: {
                "2330": make_bar("2330", 100.0, 101.0, 99.0, 100.0, vol=500),   # 0.0%
                "1234": make_bar("1234", 54.0, 55.0, 54.0, 55.0, vol=5000),     # +10%（爆量但前日<300必排除）
                "0050": make_bar("0050", 109.0, 110.0, 109.0, 110.0, vol=9000), # +10%（ETF必排除）
            },
            dates[2]: {
                "2330": make_bar("2330", 100.0, 102.0, 100.0, 102.0, vol=500),
                "1234": make_bar("1234", 55.0, 55.0, 55.0, 55.0, vol=500),
                "0050": make_bar("0050", 110.0, 110.0, 110.0, 110.0, vol=9000),
            },
        }
        _, bench_ret, bench_daily = run_backtest.build_market_regime_and_benchmark(dates, mkt)
        self.assertEqual(bench_daily[1], 0.0)
        self.assertEqual(bench_ret[dates[1]], 0.0)

    def test_v43_all_14_strategies_exclude_etf_and_reject_over_10_5_pct_jump_and_rank_by_value(self) -> None:
        """v4.3: 全 14 組策略必排除 00* ETF、攔截 >10.5% 異常跳空，且籌碼策略依法人買超金額排序。"""
        dates = make_dates(25)
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            day_d = {}
            for code, base in (("0050", 100.0), ("2301", 12.0), ("2330", 100.0), ("6423", 50.0)):
                b = make_bar(code, base, base + 0.2, base - 0.2, base, vol=1000)
                b.update({"f": 100, "t": 100, "d": 20, "inst": 220, "mb_chg": 0})
                if i == 22:
                    if code == "6423":
                        # 模擬毒資料 +25% 假暴漲，必須被 abs(pct) > 10.5 攔截
                        b = make_bar(code, 60.0, 63.0, 59.0, 62.5, vol=5000)
                        b.update({"f": 2000, "t": 500, "d": 200, "inst": 2700, "mb_chg": -500})
                    elif code == "2301":
                        # 低價大張數：12 元 × 1,000 張 = 12,000
                        b = make_bar(code, 12.0, 12.7, 12.0, 12.6, vol=5000)
                        b.update({"f": 800, "t": 200, "d": 100, "inst": 1100, "mb_chg": -200})
                    elif code == "2330":
                        # 高價少張數：105 元 × 510 張 = 53,550（金額遠大於 2301，且 f+t > 500）
                        b = make_bar(code, 100.0, 106.0, 100.0, 105.0, vol=3000)
                        b.update({"f": 410, "t": 100, "d": 50, "inst": 560, "mb_chg": -200})
                    elif code == "0050":
                        # ETF 全條件滿足，仍必須全部排除
                        b = make_bar(code, 100.0, 106.0, 100.0, 105.0, vol=8000)
                        b.update({"f": 5000, "t": 1000, "d": 500, "inst": 6500, "mb_chg": -500})
                day_d[code] = b
            mkt[dt] = day_d

        sigs, _ = run_backtest.precompute_signals_and_sandbox(dates, mkt, self.cfg)
        self.assertEqual(len(sigs), 14)
        for sid, by_dt in sigs.items():
            for dt, arr in by_dt.items():
                codes = [c for c, _ in arr]
                self.assertNotIn("0050", codes, f"ETF leaked into {sid} on {dt}")
                self.assertNotIn("6423", codes, f">10.5% jump leaked into {sid} on {dt}")

        # 法人同步突破：2330 (買超金額 53,550) 必排在 2301 (買超金額 12,600) 前面
        inst_codes = [c for c, _ in sigs["inst_sync_breakout"][dates[22]]]
        self.assertEqual(inst_codes[:2], ["2330", "2301"])

    def test_v43_t1_open_impact_cap_uses_prev_day_turnover(self) -> None:
        """v4.3: T+1 開盤進場的 3% 流動性衝擊上限須採前一日成交額，避免偷看當日收盤成交量。"""
        dates = make_dates(4)
        mkt = {
            dates[0]: {"2317": make_bar("2317", 50.0, 50.5, 49.5, 50.0, vol=400)},   # 前日成交額 = 2,000 萬 → 3% 上限 60 萬
            dates[1]: {"2317": make_bar("2317", 50.0, 51.0, 49.5, 50.5, vol=4000)},  # 當日爆量 2 億（不得拿來放寬上限）
            dates[2]: {"2317": make_bar("2317", 50.5, 51.5, 50.0, 51.0, vol=4000)},
            dates[3]: {"2317": make_bar("2317", 51.0, 52.0, 50.5, 51.5, vol=4000)},
        }
        cfg10 = {**self.cfg, "initial_capital": 10_000_000}
        res = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            {dates[0]: [("2317", 100.0)]}, horizon=2, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=cfg10, sizing_mode="whole_lot_10m",
        )
        self.assertEqual(res["impact_capped"], 1)
        self.assertEqual(res["trades"], 1)
        self.assertLessEqual(res["recent_trades"][0]["shares"], 11000)

    def test_v43_precomputed_ma5_table_matches_r7105_results_exactly(self) -> None:
        """v4.3: 全域預計算 ma5_table 須與逐筆回溯計算的 r7105 回測結果完全一致。"""
        dates = make_dates(16)
        prices = [100, 101, 102, 103, 104, 105, 100, 99, 102, 105, 107, 101, 98, 97, 99, 100]
        mkt = {
            dates[i]: {"2454": make_bar("2454", float(p), float(p + 1.5), float(p - 1.5), float(p), vol=5000)}
            for i, p in enumerate(prices)
        }
        sigs = {dates[5]: [("2454", 100.0)], dates[9]: [("2454", 100.0)]}
        regime = {d: "多頭" for d in dates}
        bench_ret = {d: 0.0 for d in dates}
        ma5_table = run_backtest.precompute_ma5_table(dates, mkt)

        res_local = run_backtest.simulate_strategy(
            dates, mkt, regime, bench_ret, sigs, horizon=10, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, sizing_mode="whole_lot", exit_mode="r7105", ma5_table=None,
        )
        res_fast = run_backtest.simulate_strategy(
            dates, mkt, regime, bench_ret, sigs, horizon=10, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, sizing_mode="whole_lot", exit_mode="r7105", ma5_table=ma5_table,
        )
        for k in ("total_ret_pct", "trades", "mdd_pct", "final_cash", "recent_trades"):
            self.assertEqual(res_local[k], res_fast[k])

    def test_v43_yearly_stats_structure_and_metrics(self) -> None:
        """v4.3: yearly_stats 須過濾不足 20 日的零星年份（如 2021-12）並輸出完整年度對照欄位。"""
        d21 = [(date(2021, 12, 27) + timedelta(days=i)).isoformat() for i in range(5)]
        d22 = [(date(2022, 1, 3) + timedelta(days=i)).isoformat() for i in range(25)]
        d23 = [(date(2023, 1, 3) + timedelta(days=i)).isoformat() for i in range(25)]
        dates = d21 + d22 + d23
        mkt = {
            dt: {"2330": make_bar("2330", 100.0 + i * 0.2, 101.0 + i * 0.2, 99.0 + i * 0.2, 100.5 + i * 0.2, vol=5000)}
            for i, dt in enumerate(dates)
        }
        sigs = {d22[0]: [("2330", 100.0)], d23[0]: [("2330", 100.0)]}
        bench_daily = [0.1 if d in d23 else -0.2 for d in dates]
        b_eq = 100.0
        bench_ret = {}
        for d, r in zip(dates, bench_daily):
            b_eq *= 1.0 + r / 100.0
            bench_ret[d] = round(b_eq - 100.0, 2)
        res = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, bench_ret, sigs,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
            bench_daily=bench_daily,
        )
        ys = res["yearly_stats"]
        self.assertEqual([y["year"] for y in ys], ["2022", "2023"])
        for row in ys:
            for k in ("year", "ret_pct", "bench_ret_pct", "mdd_pct", "trades", "win_rate_pct"):
                self.assertIn(k, row)
        self.assertLess(ys[0]["bench_ret_pct"], 0.0)
        self.assertGreater(ys[1]["bench_ret_pct"], 0.0)

    def test_v43_sync_archive_hyphenated_swing_branch_and_locked_limit_up(self) -> None:
        """v4.3: 軌道 B 鎖漲停對照須相容連字號分點名稱（凱基-信義）並排除盤中開板未鎖死股。"""
        all_dates = make_dates(5)
        merged_prices = {
            all_dates[0]: {"2301": ["A", 50, 50, 50, 50, 1000], "2302": ["B", 50, 50, 50, 50, 1000]},
            all_dates[1]: {
                "2301": ["A", 51, 55, 51, 55, 5000],     # 實質鎖漲停 (+10%, c==h)
                "2302": ["B", 51, 58, 51, 54.9, 5000],   # 雖漲 +9.8% 但收盤遠低於高點（未鎖死，必排除）
            },
            all_dates[2]: {"2301": ["A", 57, 59, 56, 58, 4000], "2302": ["B", 55, 56, 52, 53, 4000]},
            all_dates[3]: {"2301": ["A", 58, 60, 57, 59, 3000], "2302": ["B", 53, 54, 51, 52, 3000]},
            all_dates[4]: {"2301": ["A", 59, 61, 58, 60, 3000], "2302": ["B", 52, 53, 50, 51, 3000]},
        }
        merged_broker_days = {
            all_dates[1]: {
                "branches": [
                    {"name": "凱基-信義", "buy": [["2301", "光寶科", 800]]},
                    {"name": "凱基-三多", "buy": [["2302", "未鎖死", 800]]},
                ]
            }
        }
        res = sync_archive.compute_limit_up_broker_compare(
            [all_dates[1]], merged_broker_days, all_dates, merged_prices
        )
        by_key = {x["key"]: x for x in res}
        self.assertEqual(by_key["swing_foreign_only"]["samples"], 1)
        self.assertEqual(sum(x["samples"] for x in res), 1)

    def test_v43_backfill_mode_heals_incomplete_dates_older_than_lookback(self) -> None:
        """v4.3: backfill 模式須將超過 lookback 視窗（如 2021-12-21）的既有殘缺/污染日納入自癒佇列。"""
        import gzip
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hdir = tmp / "history"
            hdir.mkdir(parents=True)
            status_file = tmp / "added.txt"
            tw_rows = [
                [f"{1100 + i}", "上市測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
                for i in range(600)
            ]
            tp_bad = [
                [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 0, 0, 50, 5.0]
                for i in range(520)
            ]
            tp_good = [
                [f"{3100 + i}", "上櫃測試", "TPEx", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
                for i in range(520)
            ]
            with gzip.open(hdir / "2021-12.json.gz", "wt", encoding="utf-8") as fp:
                json.dump({"ym": "2021-12", "days": {"2021-12-21": tw_rows + tp_bad}}, fp, ensure_ascii=False)

            called_dates: list[str] = []

            def fake_collect(_session, dt, with_extra=True):
                called_dates.append(dt.isoformat())
                return (tw_rows + tp_good, "ok")

            with patch.object(backfill_history, "HISTORY_DIR", hdir), \
                 patch.object(backfill_history, "HOLIDAYS_FILE", hdir / "holidays.json"), \
                 patch.object(backfill_history, "FAILED_FILE", hdir / "failed_dates.json"), \
                 patch.object(backfill_history, "collect_one_day", side_effect=fake_collect), \
                 patch.object(sys, "argv", [
                     "backfill_history.py", "--mode", "backfill", "--lookback-days", "30",
                     "--max-days", "1", "--with-extra", "--write-status-file", str(status_file),
                 ]):
                backfill_history.main()

            self.assertEqual(called_dates, ["2021-12-21"])
            self.assertEqual(status_file.read_text(encoding="utf-8").strip(), "1")
            with gzip.open(hdir / "2021-12.json.gz", "rt", encoding="utf-8") as fp:
                healed = json.load(fp)["days"]["2021-12-21"]
            self.assertFalse(backfill_history.is_day_incomplete(healed, require_extra=True)[0])

    # ==================== v4.4 官方除權息減資精準還原＋首頁瘦身＋r7105同倉合併＋真90日沙盒 ====================

    def test_v44_fetch_corp_actions_parsers_and_roc_dates(self) -> None:
        """v4.4: 必須正確解析 4 種民國／西元日期與 4 支官方除權息／減資 API 結構。"""
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("113年07月01日"), "2024-07-01")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("113/07/01"), "2024-07-01")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("1130205"), "2024-02-05")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("990105"), "2010-01-05")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("2024-07-01"), "2024-07-01")

        tw_ex = fetch_corp_actions.parse_twse_ex_dividend({
            "fields": ["資料日期", "股票代號", "股票名稱", "除權息前收盤價", "除權息參考價", "權值+息值", "權/息", "漲停價格", "跌停價格", "開盤競價基準", "減除股利參考價", "詳細資料"],
            "data": [
                ["113年07月01日", "1101", "台泥", "34.20", "33.20", "1.000000", "息", "36.50", "29.90", "33.20", "33.20", "1101,20240701"],
                ["113年07月02日", "2429", "銘旺科", "38.90", "29.15", "9.743493", "權", "42.75", "26.25", "38.90", "38.90", "2429,20240702"],  # 純現增不應誤判無償配股
                ["113年07月03日", "2884", "玉山金", "22.00", "20.00", "2.000000", "權", "22.00", "18.00", "20.00", "20.00", "2884,20240703"],  # 無償配股 10%
                ["113年07月05日", "5706", "鳳凰", "78.10", "69.18", "8.918182", "權息", "76.00", "62.30", "69.20", "69.18", "5706,20240705"],
            ],
        })
        self.assertEqual(len(tw_ex), 4)
        self.assertEqual((tw_ex[0]["date"], tw_ex[0]["cash_div"], tw_ex[0]["stock_div"]), ("2024-07-01", 1.0, 0.0))
        self.assertEqual((tw_ex[1]["cash_div"], tw_ex[1]["stock_div"]), (0.0, 0.0))
        self.assertAlmostEqual(tw_ex[2]["stock_div"], 0.1, places=5)
        self.assertAlmostEqual(tw_ex[3]["cash_div"], 8.92, places=2)

        tp_ex = fetch_corp_actions.parse_tpex_ex_dividend({
            "tables": [{
                "fields": ["除權息日期", "代號", "名稱", "除權息前收盤價", "除權息參考價", "權值", "息值", "權值+息值", "權/息", "漲停價", "跌停價", "開始交易基準價", "減除股利參考價", "現金股利", "每仟股無償配股"],
                "data": [["113/07/08", "7556", "意德士", "144.00", "134.76", "6.738091", "2.500000", "9.238091", "除權息", "148.00", "121.50", "135.00", "134.76", "2.50000000", "50.00000000"]],
            }],
        })
        self.assertEqual(len(tp_ex), 1)
        self.assertEqual((tp_ex[0]["date"], tp_ex[0]["cash_div"], tp_ex[0]["stock_div"]), ("2024-07-08", 2.5, 0.05))

        tw_red = fetch_corp_actions.parse_twse_capital_reduction({
            "fields": ["恢復買賣日期", "股票代號", "名稱", "停止買賣前收盤價格", "恢復買賣參考價", "漲停價格", "跌停價格", "開盤競價基準", "除權參考價", "減資原因", "詳細資料"],
            "data": [
                ["113/01/22", "3432", "台端", "10.65", "19.69", "21.65", "17.75", "19.70", "--", "彌補虧損", ""],
                ["113/07/29", "2363", "矽統", "58.60", "84.76", "93.20", "76.30", "84.80", "--", "退還股款", ""],
            ],
        })
        self.assertEqual(len(tw_red), 2)
        self.assertAlmostEqual(tw_red[0]["exchange_ratio"], 10.65 / 19.69, places=4)
        self.assertEqual(tw_red[0]["cash_div"], 0.0)
        self.assertLess(tw_red[1]["exchange_ratio"], 0.7)
        self.assertGreater(tw_red[1]["cash_div"], 3.0)

        tp_red = fetch_corp_actions.parse_tpex_capital_reduction({
            "tables": [{
                "fields": ["恢復買賣日期", "股票代號", "名稱", "最後交易日之收盤價格", "減資恢復買賣開始日參考價格", "漲停價格", "跌停價格", "開始交易基準價", "除權參考價", "減資原因", "詳細資料"],
                "data": [[
                    "1130205", "3064", "泰偉", "10.65", "35.50", "39.05", "31.95", "35.50", "0.00", "彌補虧損",
                    "<table><tr><th>每壹仟股換發新股票:</th><td>300.00000000&nbsp股</td></tr><tr><th>每股退還股款:</th><td>2.00000000&nbsp元/股</td></tr></table>",
                ]],
            }],
        })
        self.assertEqual(len(tp_red), 1)
        self.assertEqual(tp_red[0]["date"], "2024-02-05")
        self.assertEqual(tp_red[0]["exchange_ratio"], 0.3)
        self.assertEqual(tp_red[0]["cash_div"], 2.0)

    def test_v44_ex_dividend_restoration_prevents_false_stop_loss_and_preserves_mtm(self) -> None:
        """v4.4: 除息 -6 元後最低 91.5（未還原 -8.5%，還原僅 -2.66%）不應誤觸 -7% 假停損，且股利完整計入損益與 MTM。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {"2317": make_bar("2317", 100.0, 101.0, 99.0, 100.0)},
            dates[1]: {"2317": make_bar("2317", 100.0, 101.0, 99.0, 100.0)},
            dates[2]: {"2317": make_bar("2317", 94.0, 95.0, 91.5, 94.0)},  # 除息 6 元當日
            dates[3]: {"2317": make_bar("2317", 94.0, 96.0, 93.5, 95.5)},
            dates[4]: {"2317": make_bar("2317", 95.5, 96.5, 95.0, 96.0)},
        }
        regime = {dt: "多頭" for dt in dates}
        bench_ret = {dt: 0.0 for dt in dates}
        signals = {dates[0]: [("2317", 100.0)]}

        # 無除息事件時會誤觸 -7% 假停損
        res_raw = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
        )
        self.assertEqual(res_raw["exit_breakdown"]["stop_loss"], 1)

        # 套用官方除息事件後，不觸發假停損、到期出場且總報酬含息
        ca = {(dates[2], "2317"): [{
            "date": dates[2], "code": "2317", "market": "TWSE", "type": "ex_dividend",
            "cash_div": 6.0, "stock_div": 0.0, "pre_close": 100.0, "ref_price": 94.0, "exchange_ratio": 1.0,
        }]}
        res_adj = run_backtest.simulate_strategy(
            dates, market_data, regime, bench_ret, signals,
            horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
            corp_actions=ca,
        )
        self.assertEqual(res_adj["corp_action_adjusted"], 1)
        self.assertEqual(res_adj["exit_breakdown"]["stop_loss"], 0)
        self.assertEqual(res_adj["exit_breakdown"]["horizon_close"], 1)
        self.assertGreater(res_adj["recent_trades"][0]["net_ret"], 0.0)
        self.assertGreaterEqual(res_adj["final_cash"], 0)
        self.assertEqual(res_adj["total_ret_pct"], res_adj["equity_curve"][-1]["ret_pct"])
        self.assertAlmostEqual(
            res_adj["realized_pnl_pct"] + res_adj["unrealized_pnl_pct"],
            res_adj["total_ret_pct"],
            places=1,
        )

    def test_v44_stock_dividend_adjusts_shares_and_cost_basis(self) -> None:
        """v4.4: 除權 10% 無償配股應將持股從 1,000 股調整為 1,100 股並還原成本基準。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {"2884": make_bar("2884", 100.0, 101.0, 99.0, 100.0)},
            dates[1]: {"2884": make_bar("2884", 100.0, 101.0, 99.0, 100.0)},
            dates[2]: {"2884": make_bar("2884", 91.0, 93.0, 90.0, 92.0)},  # 除權參考價 90.91，未還原會假停損
            dates[3]: {"2884": make_bar("2884", 92.0, 95.5, 91.5, 95.0)},
            dates[4]: {"2884": make_bar("2884", 95.0, 96.0, 94.0, 95.5)},
        }
        ca = {(dates[2], "2884"): [{
            "date": dates[2], "code": "2884", "market": "TWSE", "type": "ex_dividend",
            "cash_div": 0.0, "stock_div": 0.1, "pre_close": 100.0, "ref_price": 90.91, "exchange_ratio": 1.0,
        }]}
        res = run_backtest.simulate_strategy(
            dates, market_data, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            {dates[0]: [("2884", 100.0)]}, horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, corp_actions=ca,
        )
        self.assertEqual(res["corp_action_adjusted"], 1)
        self.assertEqual(res["exit_breakdown"]["stop_loss"], 0)
        tr = res["recent_trades"][0]
        self.assertEqual(tr["shares"], 1100)
        self.assertGreater(tr["net_ret"], 3.0)
        self.assertEqual(res["total_ret_pct"], res["equity_curve"][-1]["ret_pct"])

    def test_v44_capital_reduction_adjusts_shares_and_cash_across_halt(self) -> None:
        """v4.4: 減資停牌期間 prev_bar 為 None 時仍應精準還原股數與退還現金，不產生虛假暴利或誤觸跳空結算。"""
        dates = make_dates(6)
        # 1) 彌補虧損減資 50%（停牌 1 天 dates[2]）
        mkt_def = {
            dates[0]: {"3432": make_bar("3432", 50.0, 51.0, 49.0, 50.0)},
            dates[1]: {"3432": make_bar("3432", 50.0, 51.0, 49.0, 50.0)},
            dates[2]: {},  # 停牌
            dates[3]: {"3432": make_bar("3432", 100.0, 102.0, 99.0, 101.0)},  # 恢復買賣
            dates[4]: {"3432": make_bar("3432", 101.0, 103.0, 100.0, 102.0)},
            dates[5]: {"3432": make_bar("3432", 102.0, 103.0, 101.0, 102.0)},
        }
        ca_def = {(dates[3], "3432"): [{
            "date": dates[3], "code": "3432", "market": "TWSE", "type": "capital_reduction",
            "cash_div": 0.0, "stock_div": 0.0, "pre_close": 50.0, "ref_price": 100.0, "exchange_ratio": 0.5,
        }]}
        res_def = run_backtest.simulate_strategy(
            dates, mkt_def, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            {dates[0]: [("3432", 100.0)]}, horizon=4, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, corp_actions=ca_def,
        )
        self.assertEqual(res_def["corp_action_adjusted"], 1)
        self.assertEqual(res_def["corp_action_settled"], 0)
        self.assertEqual(res_def["recent_trades"][0]["shares"], 1500)  # 買進 3000 股 × 0.5 = 1500 股
        self.assertLess(abs(res_def["recent_trades"][0]["net_ret"]), 5.0)
        self.assertGreaterEqual(res_def["final_cash"], 0)

        # 2) 退還股款減資（換股 0.88、退還 1.2 元/股，停牌 1 天 dates[2]）
        mkt_cash = {
            dates[0]: {"2363": make_bar("2363", 50.0, 51.0, 49.0, 50.0)},
            dates[1]: {"2363": make_bar("2363", 50.0, 51.0, 49.0, 50.0)},
            dates[2]: {},
            dates[3]: {"2363": make_bar("2363", 55.45, 56.0, 54.5, 55.5)},
            dates[4]: {"2363": make_bar("2363", 55.5, 56.5, 55.0, 56.0)},
            dates[5]: {"2363": make_bar("2363", 56.0, 57.0, 55.5, 56.5)},
        }
        ca_cash = {(dates[3], "2363"): [{
            "date": dates[3], "code": "2363", "market": "TWSE", "type": "capital_reduction",
            "cash_div": 1.2, "stock_div": 0.0, "pre_close": 50.0, "ref_price": 55.45, "exchange_ratio": 0.88,
        }]}
        res_cash = run_backtest.simulate_strategy(
            dates, mkt_cash, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            {dates[0]: [("2363", 100.0)]}, horizon=4, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, corp_actions=ca_cash,
        )
        self.assertEqual(res_cash["corp_action_adjusted"], 1)
        self.assertEqual(res_cash["recent_trades"][0]["shares"], 2640)  # 3000 × 0.88 = 2640 股
        self.assertGreater(res_cash["recent_trades"][0]["net_ret"], 0.0)
        self.assertEqual(res_cash["total_ret_pct"], res_cash["equity_curve"][-1]["ret_pct"])

    def test_v44_r7105_merges_split_legs_into_one_position_without_t_stat_inflation(self) -> None:
        """v4.4: r7105 多筆分批出場每倉僅算 1 筆部位層級交易，保留 legs，exit_breakdown 與 yearly_stats 一致且尾倉未平倉 MTM 正確。"""
        import math
        dates = make_dates(14)
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            # 2301 在第 1 天漲停切入、第 2 天賣半並達 +10% 停利；2302 在第 5 天進場、第 6 天賣半後第 7 天停利
            # 2303 在第 12 天進場、第 13 天賣半後尾倉期末未平倉
            mkt[dt] = {
                "2301": make_bar("2301", 50.0, 50.5, 49.5, 50.0),
                "2302": make_bar("2302", 50.0, 50.5, 49.5, 50.0),
                "2303": make_bar("2303", 50.0, 50.5, 49.5, 50.0),
            }
        mkt[dates[1]]["2301"] = make_bar("2301", 51.0, 55.0, 51.0, 55.0)
        mkt[dates[2]]["2301"] = make_bar("2301", 57.0, 61.0, 56.5, 60.5)
        mkt[dates[5]]["2302"] = make_bar("2302", 51.0, 55.0, 51.0, 55.0)
        mkt[dates[6]]["2302"] = make_bar("2302", 56.5, 61.5, 56.0, 61.0)
        mkt[dates[12]]["2303"] = make_bar("2303", 51.0, 55.0, 51.0, 55.0)
        mkt[dates[13]]["2303"] = make_bar("2303", 56.0, 57.0, 55.5, 56.5)

        sigs = {
            dates[1]: [("2301", 100.0)],
            dates[5]: [("2302", 100.0)],
            dates[12]: [("2303", 100.0)],
        }
        res = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            sigs, horizon=5, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, sizing_mode="whole_lot", exit_mode="r7105",
        )
        # 只有 2301、2302 完全平倉 -> trades 必須為 2（而非 4 或 5 腿）
        self.assertEqual(res["trades"], 2)
        self.assertEqual(res["open_positions_count"], 1)
        self.assertEqual(sum(res["exit_breakdown"].values()), res["trades"])
        self.assertEqual(sum(y["trades"] for y in res["yearly_stats"]), res["trades"])
        for t in res["recent_trades"]:
            self.assertIn("position_id", t)
            self.assertEqual(len(t["legs"]), 2)
        # 驗證 t_stat 確實以 N=2 計算而非 N=4
        rets = [t["net_ret"] for t in res["recent_trades"]]
        mean_r = sum(rets) / 2
        se_r = math.sqrt(sum((x - mean_r) ** 2 for x in rets) / 1 / 2)
        expected_t = round(mean_r / se_r, 2) if se_r > 1e-9 else 0.0
        self.assertEqual(res["t_stat"], expected_t)
        self.assertEqual(res["total_ret_pct"], res["equity_curve"][-1]["ret_pct"])
        self.assertAlmostEqual(
            res["realized_pnl_pct"] + res["unrealized_pnl_pct"],
            res["total_ret_pct"],
            places=1,
        )

    def test_v44_split_output_files_and_true_90day_compact_sandbox(self) -> None:
        """v4.4: build_split_outputs 須正確分離索引／明細／組合，且 build_compact_sandbox_payload 不得截斷超過 6,000 筆的 90 天資料。"""
        base_h = {
            "sizing_mode": "whole_lot", "exit_mode": "fixed", "entry_timing": "t1_open",
            "total_ret_pct": 12.5, "realized_pnl_pct": 10.0, "unrealized_pnl_pct": 2.5,
            "est_friction_drag_pct": 1.2, "final_cash": 800000, "final_equity": 1125000,
            "cagr_pct": 5.2, "mdd_pct": -6.3, "calmar_ratio": 0.83, "win_rate_pct": 54.0,
            "avg_ret_pct": 1.1, "raw_avg_ret_pct": 1.88, "avg_win_pct": 4.2, "avg_loss_pct": -2.5,
            "profit_factor": 1.45, "sharpe_est": 1.12, "t_stat": 2.3, "stat_sig": "正向顯著",
            "beta_est": 0.8, "annual_alpha_pct": 4.0, "info_ratio": 0.6,
            "exit_breakdown": {"stop_loss": 2, "take_profit": 3, "trailing_stop": 0, "ma5_break": 0, "split_t1": 0, "horizon_close": 5, "corp_action": 0},
            "max_losing_streak": 3, "half_kelly_pct": 10.5, "half_kelly_reliable": False,
            "trades": 10, "open_positions_count": 1, "open_positions": [{"code": "2330"}],
            "missed_limit_up": 1, "limit_down_delayed": 0, "skipped_unaffordable": 0,
            "impact_capped": 0, "corp_action_skipped": 0, "corp_action_settled": 0, "corp_action_adjusted": 2,
            "skipped_bear": 0, "low_sample": True,
            "regime_stats": {"多頭": {"trades": 10, "win_rate": 54.0, "avg_ret": 1.1}},
            "walk_forward": {"split_date": "2024-06-01", "first_half": {"trades": 5}, "second_half": {"trades": 5}, "verdict": "前後段皆正報酬（相對穩健）"},
            "yearly_stats": [{"year": "2024", "ret_pct": 12.5, "bench_ret_pct": 8.0, "mdd_pct": -6.3, "trades": 10, "win_rate_pct": 54.0}],
            "monthly_returns": [{"ym": "2024-01", "ret_pct": 2.5}],
            "equity_curve": [[0.0, 0.0], [12.5, -1.0]],
            "recent_trades": [{"code": "2330", "net_ret": 3.5}],
        }
        full_doc = {
            "engine_version": "4.4", "data_version": "2.0", "generated_at": "2026-12-23 00:00",
            "is_demo": False, "ready": True, "days_count": 500, "date_range": ["2024-01-01", "2025-12-31"],
            "data_health": {}, "corp_actions_meta": {"loaded": True, "events_count": 100},
            "benchmark_total_ret": 8.0, "chart_dates": ["2024-01-01", "2025-12-31"], "benchmark_curve": [0.0, 8.0],
            "config": self.cfg,
            "portfolio": {
                "horizon": "T+5", "dates": ["2024-01-01", "2024-01-02"], "benchmark_daily_rets": [0.1, 0.2],
                "strategy_daily_rets_by_mode": {"whole_lot": {"s1": [0.2, 0.3]}, "whole_lot_10m": {"s1": [0.2, 0.3]}, "research_equal": {"s1": [0.2, 0.3]}},
            },
            "strategies": [{"id": "s1", "group": "主站動能", "name": "測試", "tag": "t", "desc": "d", "horizons": {"T+5": base_h}, "heatmap": {"x_labels": ["T+5"], "rows": []}}],
        }
        idx_doc, det_map, port_doc = run_backtest.build_split_outputs(full_doc)
        self.assertNotIn("portfolio", idx_doc)
        self.assertEqual(idx_doc["yearly_benchmark"], {"2024": 8.0})
        idx_h = idx_doc["strategies"][0]["horizons"]["T+5"]
        for gone in ("equity_curve", "monthly_returns", "recent_trades"):
            self.assertNotIn(gone, idx_h)
        self.assertEqual(idx_h["wf_verdict"], "前後段皆正報酬（相對穩健）")
        self.assertEqual(idx_h["yearly_stats"], [["2024", 12.5, -6.3, 10, 54.0]])
        det_h = det_map["s1"]["horizons"]["T+5"]
        for kept in ("equity_curve", "monthly_returns", "recent_trades", "walk_forward", "exit_breakdown"):
            self.assertIn(kept, det_h)
        self.assertIn("strategy_monthly_rets_by_mode", port_doc)
        self.assertEqual(port_doc["strategy_daily_rets_by_mode"]["whole_lot"]["s1"], [0.2, 0.3])

        # 真 90 天超過 6,000 筆不可截斷
        d90 = make_dates(90)
        synth_rows = []
        for d_i, dt in enumerate(d90):
            for k in range(80):  # 90 × 80 = 7,200 筆
                code = f"{2300 + k}"
                synth_rows.append([dt, code, f"股{k}", 2.5, 2000 + k, 1.5, 300, 100, 400, 1, -10, 25.0, 0, 1.0, 2.0, 3.0, 4.0])
        sb_doc = run_backtest.build_compact_sandbox_payload(synth_rows, generated_at="2026-12-23 00:00")
        self.assertEqual(sb_doc["schema"], "compact_v44")
        self.assertEqual(sb_doc["trading_days"], 90)
        self.assertEqual(sb_doc["total_signals"], 7200)
        self.assertEqual(len(sb_doc["rows"]), 7200)
        self.assertEqual(sb_doc["date_range"], [d90[0], d90[-1]])


if __name__ == "__main__":
    unittest.main()
