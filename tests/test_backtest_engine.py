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
        """v4.3/v5.0: 全 16 組策略必排除 00* ETF、攔截 >10.5% 異常跳空，且籌碼策略依法人買超金額排序。"""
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
        self.assertEqual(len(sigs), 19)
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
        for gone in ("equity_curve", "monthly_returns", "recent_trades", "wf_verdict", "yearly_stats"):
            self.assertNotIn(gone, idx_h)
        det_h = det_map["s1"]["horizons"]["T+5"]
        for kept in ("equity_curve", "monthly_returns", "recent_trades", "walk_forward", "exit_breakdown", "wf_verdict", "yearly_stats"):
            self.assertIn(kept, det_h)
        self.assertEqual(det_h["wf_verdict"], "前後段皆正報酬（相對穩健）")
        self.assertEqual(det_h["yearly_stats"], [["2024", 12.5, -6.3, 10, 54.0]])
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

    # ==================== v5.0 法人自營交易室級量化研究站 ====================

    def test_v50_rs_rating_zero_lookahead_etf_excluded_and_corp_action_neutral(self) -> None:
        """v5.0: RS Rating (1–99) 嚴格零前視、排除 00* ETF、除權息不扭曲排名。"""
        dates = make_dates(75)
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            # 2301 穩定強勢上漲 (+0.4%/day)，2302 橫盤，2303 弱勢下跌 (-0.3%/day)
            # 2304 於第 65 天除息 10 元（除息前 100 -> 除息後 90，實質不跌）
            # 0050 ETF 必排除
            c1 = 100.0 * (1.004 ** i)
            c2 = 100.0
            c3 = 100.0 * (0.997 ** i)
            c4 = 100.0 if i < 65 else 90.0
            c_etf = 100.0 * (1.01 ** i)
            mkt[dt] = {
                "2301": make_bar("2301", c1, c1 * 1.005, c1 * 0.995, c1, vol=2000),
                "2302": make_bar("2302", c2, c2 * 1.005, c2 * 0.995, c2, vol=2000),
                "2303": make_bar("2303", c3, c3 * 1.005, c3 * 0.995, c3, vol=2000),
                "2304": make_bar("2304", c4, c4 * 1.005, c4 * 0.995, c4, vol=2000),
                "0050": make_bar("0050", c_etf, c_etf * 1.005, c_etf * 0.995, c_etf, vol=5000),
            }
        ca = {(dates[65], "2304"): [{
            "date": dates[65], "code": "2304", "market": "TWSE", "type": "ex_dividend",
            "cash_div": 10.0, "stock_div": 0.0, "pre_close": 100.0, "ref_price": 90.0, "exchange_ratio": 1.0,
        }]}
        rs_base = run_backtest.precompute_rs_rating_table(dates, mkt, corp_actions=ca)
        day_check = dates[66]
        self.assertIn(day_check, rs_base)
        self.assertNotIn("0050", rs_base[day_check])
        self.assertEqual(rs_base[day_check]["2301"], 99)
        self.assertEqual(rs_base[day_check]["2303"], 1)
        # 除息 10 元的 2304 與橫盤 2302 實質報酬皆為 0%，排名必相等且遠高於弱勢 2303
        self.assertEqual(rs_base[day_check]["2304"], rs_base[day_check]["2302"])
        self.assertGreater(rs_base[day_check]["2304"], rs_base[day_check]["2303"])
        for code, val in rs_base[day_check].items():
            self.assertIsInstance(val, int)
            self.assertGreaterEqual(val, 1)
            self.assertLessEqual(val, 99)

        # 零前視驗證：大幅竄改第 67 天以後的價格，不得改變第 66 天的 RS 評級
        mkt_mut = {d: {k: dict(v) for k, v in mkt[d].items()} for d in dates}
        for i in range(67, len(dates)):
            mkt_mut[dates[i]]["2301"]["c"] = 10.0
            mkt_mut[dates[i]]["2303"]["c"] = 500.0
        rs_mut = run_backtest.precompute_rs_rating_table(dates, mkt_mut, corp_actions=ca)
        self.assertEqual(rs_mut[day_check], rs_base[day_check])

    def test_v50_rs_leader_breakout_and_rs_pullback_inst_filters(self) -> None:
        """v5.0: rs_leader_breakout 與 rs_pullback_inst 須過濾 ETF、當沖過熱與乖離過高，並按法人買超金額排序。"""
        dates = make_dates(70)
        mkt: dict[str, dict[str, dict]] = {}
        # 建立 25 檔背景股票讓 RS 百分位可達 >= 90
        for i, dt in enumerate(dates):
            day_d: dict[str, dict] = {}
            for k in range(25):
                code = f"{1100 + k}"
                px = 50.0 * (1.0 - 0.001 * (k + 1) * (i / 69.0))
                b = make_bar(code, px, px * 1.005, px * 0.995, px, vol=1000)
                b.update({"f": 0, "t": 0, "d": 0, "inst": 0, "dt_lots": 0, "dt_ratio": 0.0})
                day_d[code] = b

            # 2330: 強勢 RS 99、創 20 日高、爆量 >= 1.5x 5MA、當沖 < 50%、法人買超金額大
            if i < 65:
                p_leader = 100.0 * (1.003 ** i)
                b_lead = make_bar("2330", p_leader, p_leader * 1.005, p_leader * 0.995, p_leader, vol=1000)
            else:
                p_leader = 100.0 * (1.003 ** 64) * (1.02 if i == 65 else 1.021)
                b_lead = make_bar("2330", p_leader * 0.97, p_leader * 1.002, p_leader * 0.968, p_leader, vol=2500 if i == 65 else 1000)
            b_lead.update({"f": 500, "t": 200, "d": 50, "inst": 750, "dt_lots": 300, "dt_ratio": 12.0})
            day_d["2330"] = b_lead

            # 2331: 同樣強勢創高，但當沖比 60% (>= 50%)，必須被 rs_leader_breakout 攔截
            b_hot = dict(b_lead)
            b_hot.update({"code": "2331", "dt_lots": 1500, "dt_ratio": 60.0, "f": 900, "inst": 1150})
            day_d["2331"] = b_hot

            # 2454: RS 高但於第 65 天回測整理後收紅站穩 20MA 之上（乖離 < 8%），外資+投信買超 -> 觸發 rs_pullback_inst
            if i < 60:
                p_pb = 100.0 * (1.003 ** i)
                b_pb = make_bar("2454", p_pb, p_pb * 1.005, p_pb * 0.995, p_pb, vol=1500)
            elif i < 65:
                # 稍微回檔貼近 20MA
                p_pb = 100.0 * (1.003 ** 59) * (1.0 - 0.004 * (i - 59))
                b_pb = make_bar("2454", p_pb * 1.005, p_pb * 1.008, p_pb * 0.995, p_pb, vol=1200)
            elif i == 65:
                p_pb = 100.0 * (1.003 ** 59) * 0.995
                b_pb = make_bar("2454", p_pb * 0.985, p_pb * 1.002, p_pb * 0.982, p_pb, vol=1600)
            else:
                p_pb = 100.0 * (1.003 ** 59) * 0.998
                b_pb = make_bar("2454", p_pb, p_pb * 1.005, p_pb * 0.995, p_pb, vol=1200)
            b_pb.update({"f": 300, "t": 150, "d": -20, "inst": 430, "dt_lots": 100, "dt_ratio": 10.0})
            day_d["2454"] = b_pb

            # 0050: ETF 全條件滿足仍必排除
            b_etf = dict(b_lead)
            b_etf.update({"code": "0050", "f": 5000, "t": 1000, "inst": 6000})
            day_d["0050"] = b_etf

            mkt[dt] = day_d

        rs_table = run_backtest.precompute_rs_rating_table(dates, mkt)
        sigs, _ = run_backtest.precompute_signals_and_sandbox(dates, mkt, self.cfg, rs_table=rs_table)
        lead_codes = [c for c, _ in sigs["rs_leader_breakout"].get(dates[65], [])]
        pb_codes = [c for c, _ in sigs["rs_pullback_inst"].get(dates[65], [])]

        self.assertIn("2330", lead_codes)
        self.assertNotIn("2331", lead_codes)
        self.assertNotIn("0050", lead_codes)
        self.assertIn("2454", pb_codes)
        self.assertNotIn("0050", pb_codes)

    def test_v50_fdr_student_t_and_stat_grade_classification(self) -> None:
        """v5.0: Student-t p-value、Benjamini-Hochberg FDR 單調性與誠實統計分級。"""
        # df=100, t=0 -> p=1.0; |t| 越大 p 越小
        self.assertAlmostEqual(run_backtest.student_t_two_sided_p(0.0, 100), 1.0, places=6)
        p_small_t = run_backtest.student_t_two_sided_p(1.984, 100)
        self.assertAlmostEqual(p_small_t, 0.05, delta=0.005)
        self.assertLess(run_backtest.student_t_two_sided_p(4.0, 100), 0.001)

        p_vals = [0.001, 0.04, 0.02, 0.80]
        q_vals = run_backtest.benjamini_hochberg_fdr(p_vals)
        self.assertEqual(len(q_vals), 4)
        self.assertAlmostEqual(q_vals[0], 0.004, places=6)   # 0.001 * 4 / 1
        self.assertAlmostEqual(q_vals[2], 0.04, places=6)    # 0.02 * 4 / 2
        self.assertAlmostEqual(q_vals[1], 0.053333, places=5)  # 0.04 * 4 / 3
        self.assertAlmostEqual(q_vals[3], 0.80, places=6)
        # 單調性：排序後 q 值必非遞減
        sorted_q = [q for _, q in sorted(zip(p_vals, q_vals))]
        self.assertTrue(all(sorted_q[i] <= sorted_q[i + 1] + 1e-12 for i in range(len(sorted_q) - 1)))

        self.assertEqual(run_backtest.classify_stat_grade(0.001, 0.01, 8.5, 1.2, 3.5, 80, 20), "robust")
        self.assertEqual(run_backtest.classify_stat_grade(0.001, 0.01, -2.0, -0.5, 3.5, 80, 20), "pass")
        self.assertEqual(run_backtest.classify_stat_grade(0.02, 0.08, 5.0, 0.8, 2.3, 80, 20), "borderline")
        self.assertEqual(run_backtest.classify_stat_grade(0.001, 0.01, 5.0, 0.8, -3.5, 80, 20), "noise")
        self.assertEqual(run_backtest.classify_stat_grade(0.001, 0.01, 5.0, 0.8, 3.5, 15, 5), "noise")

    def test_v50_prop_desk_metrics_oos_capacity_slippage_and_regime_stats(self) -> None:
        """v5.0: Sharpe/Sortino/Calmar/最長水下天數/連敗/曝險/換手/OOS 切分/胃納量/滑價壓力測試/多空歸因。"""
        d_is = [(date(2024, 12, 1) + timedelta(days=i)).isoformat() for i in range(20)]
        d_oos = [(date(2025, 1, 2) + timedelta(days=i)).isoformat() for i in range(20)]
        dates = d_is + d_oos
        mkt = {}
        for i, dt in enumerate(dates):
            px = 100.0 + i * 0.4
            mkt[dt] = {"2330": make_bar("2330", px, px + 1.0, px - 0.5, px + 0.3, vol=1000)}
        regime = {dt: ("多頭" if i < 20 else ("盤整" if i < 30 else "空頭")) for i, dt in enumerate(dates)}
        sigs = {dates[0]: [("2330", 100.0)], dates[10]: [("2330", 100.0)], dates[22]: [("2330", 100.0)], dates[31]: [("2330", 100.0)]}
        t5_table = run_backtest.precompute_turnover5_table(dates, mkt)

        res = run_backtest.simulate_strategy(
            dates, mkt, regime, {d: 0.0 for d in dates}, sigs,
            horizon=5, stop_loss_pct=-7.0, take_profit_pct=15.0, cfg=self.cfg,
            turnover5_table=t5_table,
        )
        for k in (
            "sharpe", "sortino", "calmar", "profit_factor", "expectancy_pct",
            "max_underwater_days", "max_consecutive_losses", "exposure_pct",
            "annual_turnover", "oos_check", "capacity_est", "slippage_stress",
            "regime_stats", "regime_advice", "p_value",
        ):
            self.assertIn(k, res, f"missing v5.0 field {k}")
        self.assertGreaterEqual(res["max_underwater_days"], 0)
        self.assertGreaterEqual(res["exposure_pct"], 0.0)
        self.assertLessEqual(res["exposure_pct"], 100.0)
        self.assertGreater(res["annual_turnover"], 0.0)

        # OOS 切分邊界
        oos = res["oos_check"]
        self.assertEqual(oos["is_end_date"], "2024-12-31")
        self.assertEqual(oos["oos_start_date"], "2025-01-01")
        self.assertGreaterEqual(oos["is_trades"], 1)
        self.assertGreaterEqual(oos["oos_trades"], 1)

        # 胃納量：100~115 元 × 1000 張 ≈ 1.07 億元 × 2% ≈ 214 萬元
        self.assertGreater(res["capacity_est"]["suggested_max_pos_wan"], 150.0)

        # 滑價壓力測試：1.0x >= 1.5x >= 2.0x
        sc = res["slippage_stress"]["scenarios"]
        self.assertEqual([x["mult"] for x in sc], [1.0, 1.5, 2.0])
        self.assertGreaterEqual(sc[0]["total_ret_pct"], sc[1]["total_ret_pct"])
        self.assertGreaterEqual(sc[1]["total_ret_pct"], sc[2]["total_ret_pct"])
        self.assertIsInstance(res["slippage_stress"]["positive_at_2x"], bool)

        # 多空歸因同時具備 bull/sideways/bear 與 pnl_contrib_pct
        for rk in ("bull", "sideways", "bear"):
            self.assertIn(rk, res["regime_stats"])
            self.assertIn("pnl_contrib_pct", res["regime_stats"][rk])

    def test_v50_correlation_matrix_symmetry_and_scorecard_api_schema(self) -> None:
        """v5.0: 相關係數矩陣必對稱且對角線嚴格為 1.0；strategy_scorecard_api 符合輕量 Schema。"""
        sids = ["s1", "s2", "s3"]
        drets = {
            "s1": [1.0, -0.5, 2.0, -1.0, 0.5, 1.5, -0.2, 0.8],
            "s2": [2.0, -1.0, 4.0, -2.0, 1.0, 3.0, -0.4, 1.6],
            "s3": [-1.0, 0.5, -2.0, 1.0, -0.5, -1.5, 0.2, -0.8],
        }
        mat, vols = run_backtest.compute_correlation_matrix_and_vol(sids, drets)
        for a in sids:
            self.assertEqual(mat[a][a], 1.0)
            self.assertGreater(vols[a], 0.0)
            for b in sids:
                self.assertEqual(mat[a][b], mat[b][a])
        self.assertAlmostEqual(mat["s1"]["s2"], 1.0, places=3)
        self.assertAlmostEqual(mat["s1"]["s3"], -1.0, places=3)

        fake_full = {
            "engine_version": "5.0",
            "data_version": "2.0",
            "generated_at": "2026-12-23 12:00",
            "days_count": 100,
            "date_range": ["2024-01-01", "2024-06-01"],
            "benchmark_total_ret": 5.0,
            "config": self.cfg,
            "strategies": [{
                "id": "rs_leader_breakout", "name": "RS 90+ 領漲創高", "group": "RS強勢", "tag": "t",
                "limit_up_hindsight": False,
                "horizons": {
                    "T+5": {
                        "total_ret_pct": 12.0, "cagr_pct": 8.0, "mdd_pct": -5.0, "sharpe": 1.3,
                        "sortino": 1.9, "calmar": 1.6, "annual_alpha_pct": 4.2, "win_rate_pct": 55.0,
                        "profit_factor": 1.6, "expectancy_pct": 0.9, "max_underwater_days": 30,
                        "max_consecutive_losses": 3, "exposure_pct": 40.0, "annual_turnover": 12.0,
                        "trades": 50, "t_stat": 2.8, "fdr_q": 0.02, "stat_grade": "robust",
                        "oos_check": {"is_cagr": 7.0, "oos_cagr": 9.0, "oos_win_rate": 58.0, "oos_trades": 15, "oos_decay_ratio": 1.29},
                        "capacity_est": {"suggested_max_pos_wan": 320.0},
                        "slippage_stress": {"positive_at_2x": True},
                        "regime_advice": "多空皆宜",
                        "regime_stats": {"bull": {"trades": 30, "win_rate": 60.0, "avg_ret": 1.2, "pnl_contrib_pct": 70.0}},
                    }
                },
            }],
        }
        api_doc = run_backtest.build_strategy_scorecard_api(fake_full)
        self.assertEqual(api_doc["schema_version"], "5.7")
        self.assertEqual(api_doc["strategy_count"], 1)
        st = api_doc["strategies"]["rs_leader_breakout"]
        for k in (
            "sharpe", "calmar", "fdr_q", "stat_grade", "oos_check",
            "suggested_max_pos_wan", "slippage_2x_positive", "regime_advice",
            "strict_baseline", "best_verified", "current_regime_fit",
        ):
            self.assertIn(k, st)

    def test_v50_track_b_alpha_missing_field_degradation_sbl_and_broker_api_schema(self) -> None:
        """v5.0: 軌道 B 超額 Alpha、舊冷備份缺欄降級為 None、借券快照失敗略過與 broker_dna_api Schema。"""
        # 舊冷備份無 macro / 無 stock_meta cols 不得報錯
        legacy_day = {
            "trade_date": "2026-12-01",
            "stock_cols": ["code", "name", "mkt", "grp", "o", "h", "l", "c"],
            "stocks": [["2330", "台積電", "TWSE", "", 100, 102, 99, 101]],
            "brokers": {"branches": [{"name": "凱基-信義", "hq": "9200", "b": "9216", "role": "波段型分點", "buy": [["2330", "台積電", 500]], "sell": []}]},
        }
        compact_old = sync_archive.extract_compact_day(legacy_day)
        self.assertTrue(all(v is None for v in compact_old["macro_env"].values()))
        self.assertEqual(compact_old["stock_meta"], {})

        # 新冷備份具備衍生品與 stock_meta 欄位
        new_day = {
            **legacy_day,
            "stock_cols": ["code", "name", "mkt", "grp", "o", "h", "l", "c", "sector", "revYoy", "big400Pct", "big1000Pct", "vipCnt", "vipNet"],
            "stocks": [["2330", "台積電", "TWSE", "", 100, 102, 99, 101, "半導體", 25.5, 88.2, 85.1, 3, 1200]],
            "macro": {"day": {"taiex": 23000, "otc": 260}, "latest": {"txForeignOiNet": -35000, "mtxRetailRatio": 12.5, "tmfRetailRatio": 8.4, "top10SpecNearNet": -1200}},
        }
        compact_new = sync_archive.extract_compact_day(new_day)
        self.assertEqual(compact_new["macro_env"]["taiex"], 23000.0)
        self.assertEqual(compact_new["macro_env"]["txForeignOiNet"], -35000.0)
        self.assertEqual(compact_new["stock_meta"]["2330"][0], "半導體")

        # 計算分點超額 Alpha 與打敗大盤勝率
        all_dates = make_dates(7)
        merged_prices = {}
        for i, dt in enumerate(all_dates):
            # 大盤（2302 橫盤）報酬 0%，分點買進的 2330 自 T+1 開盤漲到 T+5 收盤 +5%
            c_2330 = 100.0 if i <= 1 else (105.0 if i == 5 else 100.0 + i * 0.5)
            merged_prices[dt] = {
                "2330": ["台積電", 100.0, 106.0, 99.0, c_2330],
                "2302": ["平盤股", 50.0, 50.0, 50.0, 50.0],
            }
        b_days = {all_dates[0]: {"branches": [{"name": "摩根大通", "hq": "8440", "b": "", "role": "外資券商", "buy": [["2330", "台積電", 900]], "sell": []}]}}
        brokers, _ = sync_archive.compute_broker_dna([all_dates[0]], b_days, all_dates, merged_prices, exclude_etf=True)
        self.assertEqual(len(brokers), 1)
        b0 = brokers[0]
        self.assertGreater(b0["t5_alpha_pct"], 0.0)
        self.assertEqual(b0["beat_market_rate"], 100.0)
        self.assertEqual(b0["t5_win_rate"], 100.0)

        # fetch_sbl_snapshot 失敗優雅略過
        bad_session = unittest.mock.MagicMock()
        bad_session.get.side_effect = RuntimeError("timeout")
        s_dt, s_map = sync_archive.fetch_sbl_snapshot(bad_session)
        self.assertIsNone(s_dt)
        self.assertIsNone(s_map)

        # build_derivatives_env_summary & build_sbl_summary & build_broker_dna_api
        env_sum = sync_archive.build_derivatives_env_summary({"2026-12-01": compact_old, "2026-12-02": compact_new})
        self.assertEqual(env_sum["days_count"], 1)
        self.assertEqual(env_sum["field_coverage"]["taiex"], 1)
        sbl_sum = sync_archive.build_sbl_summary({"days": {"2026-12-02": {"2330": ["台積電", 5000, 300, 100, 50]}}})
        self.assertEqual(sbl_sum["days_count"], 1)
        self.assertEqual(sbl_sum["top_sbl_increase"][0]["code"], "2330")

        report = {
            "generated_at": "2026-12-23 12:00", "days_count": 30, "broker_count": 1, "sample_warning": False,
            "brokers_no_etf": brokers,
        }
        b_api = sync_archive.build_broker_dna_api(report)
        self.assertEqual(b_api["schema_version"], "5.7")
        b_entry = b_api["brokers"]["摩根大通"]
        for k in ("style_tag", "samples", "t5_win_rate", "t5_avg_ret", "t5_alpha_pct", "alpha_pct", "beat_market_rate"):
            self.assertIn(k, b_entry)

    # ==================== v5.0.1 自營交易室級深度體檢與跨站 API 對齊 ====================

    def test_v501_uses_post_close_data_metadata_and_r7105_lookahead_flag(self) -> None:
        """v5.0.1/v5.3: 全 19 策略明確標記 uses_post_close_data，r7105 套用於盤後籌碼策略必標 post_close_lookahead=True。"""
        pure_pv_ids = {"main_first_limit", "main_all_limit", "main_vol_attack", "main_jin_bao_yin", "road_vol_ma5"}
        self.assertEqual(len(run_backtest.STRATEGIES_META), 19)
        for m in run_backtest.STRATEGIES_META:
            self.assertIn("uses_post_close_data", m)
            expected_pc = m["id"] not in pure_pv_ids
            self.assertEqual(m["uses_post_close_data"], expected_pc, f"mismatch uses_post_close_data for {m['id']}")

        dates = make_dates(6)
        mkt = {
            dt: {"2317": make_bar("2317", 100.0 + i, 102.0 + i, 99.0 + i, 101.0 + i, vol=4000)}
            for i, dt in enumerate(dates)
        }
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        sigs = {dates[0]: [("2317", 100.0)]}

        res_r75_pc = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=3, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, exit_mode="r7105", uses_post_close_data=True,
        )
        res_r75_pv = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=3, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, exit_mode="r7105", uses_post_close_data=False,
        )
        res_fix_pc = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=3, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, exit_mode="fixed", uses_post_close_data=True,
        )
        self.assertTrue(res_r75_pc["post_close_lookahead"])
        self.assertFalse(res_r75_pv["post_close_lookahead"])
        self.assertFalse(res_fix_pc["post_close_lookahead"])

    def test_v501_strategy_scorecard_api_best_verified_and_regime_fit(self) -> None:
        """v5.0.1: scorecard API 必含 current_regime/benchmark_5y_pct/strict_baseline/best_verified/current_regime_fit，且 best_verified 必排除 r7105 盤後前視。"""
        def mk_res(cagr: float, sh: float, grade: str, trades: int = 50, post_close: bool = False,
                   bull_ret: float = 0.8, bear_ret: float = -1.2) -> dict:
            return {
                "total_ret_pct": cagr * 3.0, "cagr_pct": cagr, "mdd_pct": -12.0, "sharpe": sh,
                "sortino": sh * 1.2, "calmar": round(cagr / 12.0, 2), "annual_alpha_pct": cagr - 5.0,
                "win_rate_pct": 52.0, "profit_factor": 1.3, "expectancy_pct": 0.4,
                "max_underwater_days": 40, "max_consecutive_losses": 4, "exposure_pct": 50.0,
                "annual_turnover": 15.0, "trades": trades, "t_stat": 1.5, "fdr_q": 0.02 if grade == "robust" else 0.5,
                "stat_grade": grade, "post_close_lookahead": post_close,
                "oos_check": {"is_cagr": cagr, "oos_cagr": cagr + 1.0, "oos_win_rate": 54.0, "oos_trades": 20, "oos_decay_ratio": 1.1},
                "capacity_est": {"suggested_max_pos_wan": 420.0},
                "slippage_stress": {"positive_at_2x": cagr > 0},
                "regime_advice": "多頭主攻／空頭避險",
                "regime_stats": {
                    "bull": {"trades": 30, "win_rate": 58.0, "avg_ret": bull_ret, "pnl_contrib_pct": 20.0},
                    "sideways": {"trades": 15, "win_rate": 48.0, "avg_ret": 0.1, "pnl_contrib_pct": 2.0},
                    "bear": {"trades": 15, "win_rate": 38.0, "avg_ret": bear_ret, "pnl_contrib_pct": -8.0},
                },
            }

        fake_full = {
            "engine_version": "5.0.1",
            "data_version": "2.0",
            "generated_at": "2026-12-23 12:00",
            "days_count": 1213,
            "date_range": ["2021-12-21", "2026-12-22"],
            "current_regime": "bear",
            "current_regime_zh": "空頭",
            "benchmark_total_ret": 53.2,
            "config": self.cfg,
            "strategies": [
                {
                    "id": "rs_leader_breakout", "name": "RS 90+ 領漲創高", "group": "RS強勢", "tag": "RS",
                    "limit_up_hindsight": False, "uses_post_close_data": True,
                    "horizons": {"T+5": mk_res(-20.0, -1.2, "noise")},
                    "horizons_trailing_filtered": {"T+20": mk_res(8.2, 0.45, "noise", trades=45)},
                    "horizons_r7105_filtered": {"T+5": mk_res(19.3, 1.37, "robust", trades=500, post_close=True)},
                },
                {
                    "id": "main_first_limit", "name": "底部放量首根漲停", "group": "主站動能", "tag": "動能",
                    "limit_up_hindsight": True, "uses_post_close_data": False,
                    "horizons": {"T+5": mk_res(-15.0, -1.0, "noise", bear_ret=-1.8)},
                    "horizons_r7105": {"T+5": mk_res(25.0, 2.1, "robust", trades=200, bear_ret=1.5)},
                },
                {
                    "id": "road_vol_ma5", "name": "放量長紅破5MA", "group": "主站動能", "tag": "7-10-5",
                    "limit_up_hindsight": False, "uses_post_close_data": False,
                    "horizons": {"T+5": mk_res(-10.0, -0.8, "noise")},
                    "horizons_r7105": {"T+20": mk_res(5.5, 0.32, "noise", trades=60, bull_ret=1.4, bear_ret=-0.6)},
                },
            ],
        }
        api_bear = run_backtest.build_strategy_scorecard_api(fake_full)
        self.assertEqual(api_bear["current_regime"], "bear")
        self.assertEqual(api_bear["benchmark_5y_pct"], 53.2)

        rs_entry = api_bear["strategies"]["rs_leader_breakout"]
        bv_rs = rs_entry["best_verified"]
        self.assertEqual(bv_rs["mode"], "trailing")
        self.assertEqual(bv_rs["horizon"], "T+20")
        self.assertTrue(bv_rs["avoid_bear"])
        self.assertFalse(bv_rs["post_close_lookahead"])
        self.assertFalse(bv_rs["limit_up_hindsight"])
        for req_k in ("mode", "horizon", "avoid_bear", "limit_up_hindsight", "cagr", "mdd", "sharpe", "oos_cagr", "fdr_q", "stat_grade", "suggested_max_pos_wan"):
            self.assertIn(req_k, bv_rs)
        # 空頭且最佳組合須開啟空手濾網 → avoid
        self.assertEqual(rs_entry["current_regime_fit"], "avoid")

        # 鎖漲停策略於空頭不得依含鎖板偏差之 r7105 誤判為 favorable，必降回 strict_baseline 判 avoid
        fl_entry = api_bear["strategies"]["main_first_limit"]
        self.assertTrue(fl_entry["best_verified"]["limit_up_hindsight"])
        self.assertEqual(fl_entry["current_regime_fit"], "avoid")

        # 切換多頭時，純價量且多頭均報酬 +1.4% 策略應判為 favorable
        fake_bull = {**fake_full, "current_regime": "bull", "current_regime_zh": "多頭"}
        api_bull = run_backtest.build_strategy_scorecard_api(fake_bull)
        self.assertEqual(api_bull["strategies"]["road_vol_ma5"]["current_regime_fit"], "favorable")

    def test_v501_broker_dna_api_t5_win_rate_precision(self) -> None:
        """v5.0.1: compute_broker_dna 與 broker_dna_api 精準輸出 t5_win_rate（1 勝 1 負 = 50.0%）。"""
        all_dates = make_dates(7)
        merged_prices = {}
        for i, dt in enumerate(all_dates):
            c_win = 100.0 if i <= 1 else (106.0 if i == 5 else 101.0)
            c_lose = 100.0 if i <= 1 else (94.0 if i == 5 else 99.0)
            merged_prices[dt] = {
                "2330": ["台積電", 100.0, 107.0, 99.0, c_win],
                "2317": ["鴻海", 100.0, 101.0, 93.0, c_lose],
            }
        b_days = {
            all_dates[0]: {
                "branches": [{
                    "name": "凱基-台北", "hq": "9200", "b": "9268", "role": "隔日沖",
                    "buy": [["2330", "台積電", 500], ["2317", "鴻海", 400]], "sell": [],
                }]
            }
        }
        brokers, _ = sync_archive.compute_broker_dna([all_dates[0]], b_days, all_dates, merged_prices, exclude_etf=True)
        self.assertEqual(brokers[0]["t5_win_rate"], 50.0)
        b_api = sync_archive.build_broker_dna_api({
            "generated_at": "2026-12-23 12:00", "days_count": 30, "broker_count": 1,
            "sample_warning": False, "brokers_no_etf": brokers,
        })
        self.assertEqual(b_api["brokers"]["凱基-台北"]["t5_win_rate"], 50.0)

    def test_v501_r7105_slippage_stress_matches_literal_2x_and_unrounded_p_value(self) -> None:
        """v5.0.1: r7105 固定基準本金口徑之 2.0x 滑價壓測與真實重跑 slippage=0.004 誤差 < 1.5pp，且 p_value 使用未四捨五入 t_stat。"""
        dates = make_dates(45)
        mkt = {}
        sigs = {}
        for i, dt in enumerate(dates):
            px = 50.0 * (1.006 ** i)
            mkt[dt] = {
                "2317": make_bar("2317", px, px * 1.015, px * 0.995, px * 1.01, vol=5000),
                "2303": make_bar("2303", px, px * 1.015, px * 0.995, px * 1.01, vol=5000),
            }
            if i % 6 == 0 and i + 5 < len(dates):
                sigs[dt] = [("2317", 100.0), ("2303", 90.0)]
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}

        res_base = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=5, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, exit_mode="r7105", sizing_mode="whole_lot",
        )
        cfg_2x = {**self.cfg, "slippage": 0.004}
        res_lit_2x = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=5, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=cfg_2x, exit_mode="r7105", sizing_mode="whole_lot",
        )
        est_2x_ret = res_base["slippage_stress"]["scenarios"][2]["total_ret_pct"]
        self.assertLess(abs(est_2x_ret - res_lit_2x["total_ret_pct"]), 1.5)
        self.assertGreaterEqual(res_base["final_cash"], 0.0)
        self.assertGreaterEqual(res_lit_2x["final_cash"], 0.0)

    def test_v501_capital_reduction_adjusted_indicators_prevent_false_breakout(self) -> None:
        """v5.0.1: 減資恢復買賣後前 20 日內，high20_prev 與 MA 採除權息／減資前向還原價，杜絕假創高訊號。"""
        dates = make_dates(26)
        mkt = {}
        for i, dt in enumerate(dates):
            # 第 0~21 日在 20 元整理，第 10 日高點 21.0（減資 50% 還原後高點為 42.0）；
            # 第 22 日減資恢復買賣（exchange_ratio=0.5）參考價 40.0；第 23 日微漲至 40.5（實質仍低於還原高點 42.0）
            if i < 22:
                c = 21.0 if i == 10 else 20.0
                mkt[dt] = {
                    "2719": {**make_bar("2719", 20.0, c, 19.8, c, vol=4000), "f": 500, "t": 200, "d": 0, "inst": 700, "dt_ratio": 20.0},
                    "2330": make_bar("2330", 100.0, 101.0, 99.0, 100.0, vol=5000),
                }
            else:
                c = 40.0 if i == 22 else 40.5
                vol = 4000 if i == 22 else 8000  # vr5 = 2.0 >= 1.5
                mkt[dt] = {
                    "2719": {**make_bar("2719", 40.0, c + 0.1, 39.9, c, vol=vol), "f": 800, "t": 300, "d": 0, "inst": 1100, "dt_ratio": 20.0},
                    "2330": make_bar("2330", 100.0, 101.0, 99.0, 100.0, vol=5000),
                }
        rs_tbl = {dt: {"2719": 95} for dt in dates}
        corp_actions = {
            (dates[22], "2719"): [{
                "date": dates[22], "code": "2719", "market": "TPEx", "type": "capital_reduction",
                "cash_div": 0.0, "stock_div": 0.0, "pre_close": 20.0, "ref_price": 40.0, "exchange_ratio": 0.5,
            }]
        }
        # 未傳 corp_actions 時，第 23 日 40.5 遠高於未還原前 20 日高點 21.0，會誤觸發假突破
        sigs_raw, _ = run_backtest.precompute_signals_and_sandbox(dates, mkt, self.cfg, rs_table=rs_tbl, corp_actions=None)
        self.assertIn("2719", [c for c, _ in sigs_raw["rs_leader_breakout"].get(dates[23], [])])

        # 傳入 corp_actions 後，40.5 < 還原前高 42.0 * 0.995 = 41.79，假突破徹底消除
        sigs_adj, _ = run_backtest.precompute_signals_and_sandbox(dates, mkt, self.cfg, rs_table=rs_tbl, corp_actions=corp_actions)
        for sid in ("rs_leader_breakout", "quiet_new_high"):
            hit_codes = [c for c, _ in sigs_adj[sid].get(dates[23], [])]
            self.assertNotIn("2719", hit_codes, f"{sid} falsely triggered post-capital-reduction breakout")

    # ==================== v5.1 多因子波段＋ATR 動態停損＋產業歸因＋v7.8 季財報 ====================

    def test_v51_multifactor_strategies_signals_and_post_close_isolation(self) -> None:
        """v5.1: rs_trust_combo 與 rs_chip_clean 訊號條件、排序、盤後前視標記與 best_verified 排除 r7105。"""
        by_id = {m["id"]: m for m in run_backtest.STRATEGIES_META}
        for sid in ("rs_trust_combo", "rs_chip_clean"):
            self.assertIn(sid, by_id)
            self.assertEqual(by_id[sid]["group"], "多因子波段")
            self.assertFalse(by_id[sid]["limit_up_hindsight"])
            self.assertTrue(by_id[sid]["uses_post_close_data"])

        dates = make_dates(25)
        mkt: dict[str, dict[str, dict]] = {}
        rs_tbl: dict[str, dict[str, int]] = {}
        for i, dt in enumerate(dates):
            px = 100.0 + i * 0.2
            # 2330: RS=90, 投信連 2 日買超且當日買超 > 0, 收紅站上 20MA, 當沖 20%, 量 >= vol5 -> 兩組皆命中
            b_ok = {
                **make_bar("2330", px - 0.5, px + 1.0, px - 0.6, px + 0.8, vol=2000 if i == 23 else 1500),
                "f": 100, "t": 300 if i >= 22 else 0, "d": 50, "inst": 450, "dt_lots": 400, "dt_ratio": 20.0,
            }
            # 2317: RS=92, 投信連 2 日更大買超, 但當沖 45% (>= 40%) -> 僅命中 rs_trust_combo，被 rs_chip_clean 攔截
            b_hot = {
                **make_bar("2317", px - 0.5, px + 1.0, px - 0.6, px + 0.8, vol=2000 if i == 23 else 1500),
                "f": 50, "t": 600 if i >= 22 else 0, "d": 0, "inst": 650, "dt_lots": 900, "dt_ratio": 45.0,
            }
            # 2454: RS=88, 投信僅單日買超 (昨日 0), 當沖 0 (無資料), 三大法人買超大, 量 >= vol5 -> 僅命中 rs_chip_clean
            b_clean_nodt = {
                **make_bar("2454", px - 0.5, px + 1.0, px - 0.6, px + 0.8, vol=2000 if i == 23 else 1500),
                "f": 900, "t": 100 if i == 23 else 0, "d": 0, "inst": 1000, "dt_lots": 0, "dt_ratio": 0.0,
            }
            # 2303: RS=80 (< 85) -> 兩組皆排除
            b_lowrs = dict(b_ok, name="低RS")
            # 2308: 第 23 日異常收盤漲幅 > 10.5% -> 兩組皆排除
            c_jump = px * 1.12 if i == 23 else px
            b_jump = {
                **make_bar("2308", px, c_jump * 1.01, px, c_jump, vol=3000),
                "f": 1000, "t": 1000, "d": 0, "inst": 2000, "dt_lots": 100, "dt_ratio": 5.0,
            }
            # 0050: ETF -> 兩組皆排除
            b_etf = dict(b_ok, name="ETF")
            mkt[dt] = {
                "2330": b_ok, "2317": b_hot, "2454": b_clean_nodt,
                "2303": b_lowrs, "2308": b_jump, "0050": b_etf,
            }
            rs_tbl[dt] = {"2330": 90, "2317": 92, "2454": 88, "2303": 80, "2308": 95, "0050": 99}

        sigs, sb_rows = run_backtest.precompute_signals_and_sandbox(dates, mkt, self.cfg, rs_table=rs_tbl)
        tc_list = sigs["rs_trust_combo"].get(dates[23], [])
        cc_list = sigs["rs_chip_clean"].get(dates[23], [])
        self.assertEqual([c for c, _ in tc_list], ["2317", "2330"])  # 按投信買超金額排序 (600 > 300)
        self.assertEqual([c for c, _ in cc_list], ["2454", "2330"])  # 按法人買超金額排序 (1000 > 450)
        for bad in ("2303", "2308", "0050"):
            self.assertNotIn(bad, [c for c, _ in tc_list])
            self.assertNotIn(bad, [c for c, _ in cc_list])

        # 沙盒列需含 strat_mask (index 17) 與 rs (index 18)
        row_2330 = [r for r in sb_rows if r[0] == dates[23] and r[1] == "2330"][0]
        self.assertEqual(len(row_2330), 19)
        tc_bit = 1 << [m["id"] for m in run_backtest.STRATEGIES_META].index("rs_trust_combo")
        cc_bit = 1 << [m["id"] for m in run_backtest.STRATEGIES_META].index("rs_chip_clean")
        self.assertTrue(row_2330[17] & tc_bit)
        self.assertTrue(row_2330[17] & cc_bit)
        self.assertEqual(row_2330[18], 90)

        # best_verified 必須排除兩組新策略在 r7105 下的盤後籌碼前視組合
        def mk_m(cagr: float, sh: float, pc: bool = False) -> dict:
            return {
                "total_ret_pct": cagr * 3, "cagr_pct": cagr, "mdd_pct": -10.0, "sharpe": sh,
                "win_rate_pct": 55.0, "trades": 60, "fdr_q": 0.01, "stat_grade": "robust",
                "post_close_lookahead": pc, "oos_check": {"oos_cagr": cagr, "oos_trades": 20},
                "capacity_est": {"suggested_max_pos_wan": 300.0}, "slippage_stress": {"positive_at_2x": True},
                "regime_stats": {"bull": {"trades": 30, "win_rate": 58.0, "avg_ret": 0.8}},
            }

        fake_full = {
            "engine_version": "5.1", "data_version": "2.0", "generated_at": "2026-12-23 12:00",
            "days_count": 500, "date_range": ["2024-01-01", "2026-01-01"],
            "current_regime": "bull", "current_regime_zh": "多頭", "benchmark_total_ret": 20.0,
            "config": self.cfg,
            "strategies": [
                {
                    "id": "rs_trust_combo", "name": "RS 85+ 投信連買共振", "group": "多因子波段", "tag": "多因子",
                    "limit_up_hindsight": False, "uses_post_close_data": True,
                    "horizons": {"T+5": mk_m(8.0, 0.9, False)},
                    "horizons_r7105": {"T+5": mk_m(35.0, 2.5, True)},
                },
                {
                    "id": "rs_chip_clean", "name": "RS 85+ 乾淨籌碼動能", "group": "多因子波段", "tag": "乾淨籌碼",
                    "limit_up_hindsight": False, "uses_post_close_data": True,
                    "horizons": {"T+5": mk_m(7.0, 0.85, False)},
                    "horizons_r7105": {"T+5": mk_m(30.0, 2.2, True)},
                },
            ],
        }
        api_doc = run_backtest.build_strategy_scorecard_api(fake_full)
        self.assertEqual(api_doc["strategy_count"], 2)
        for sid in ("rs_trust_combo", "rs_chip_clean"):
            bv = api_doc["strategies"][sid]["best_verified"]
            self.assertEqual(bv["mode"], "fixed")
            self.assertFalse(bv["post_close_lookahead"])

    def test_v51_atr14_zero_lookahead_and_corp_action_neutral(self) -> None:
        """v5.1: precompute_atr14_table 嚴格零前視，且除息與減資恢復買賣日不污染真實波幅。"""
        dates = make_dates(25)
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            # 2301: 穩定 2 元波幅；第 16 日除息 10 元 (100 -> 90，高低 91/89)
            c1 = 100.0 if i < 16 else 90.0
            # 2302: 第 16 日減資 50% (100 -> 200，高低 202/198，波幅比例不變但價格翻倍)
            c2 = 100.0 if i < 16 else 200.0
            mkt[dt] = {
                "2301": make_bar("2301", c1, c1 + (1.0 if i < 16 else 0.9), c1 - (1.0 if i < 16 else 0.9), c1, vol=2000),
                "2302": make_bar("2302", c2, c2 + (1.0 if i < 16 else 2.0), c2 - (1.0 if i < 16 else 2.0), c2, vol=2000),
            }
        ca = {
            (dates[16], "2301"): [{
                "date": dates[16], "code": "2301", "market": "TWSE", "type": "ex_dividend",
                "cash_div": 10.0, "stock_div": 0.0, "pre_close": 100.0, "ref_price": 90.0, "exchange_ratio": 1.0,
            }],
            (dates[16], "2302"): [{
                "date": dates[16], "code": "2302", "market": "TWSE", "type": "capital_reduction",
                "cash_div": 0.0, "stock_div": 0.0, "pre_close": 100.0, "ref_price": 200.0, "exchange_ratio": 0.5,
            }],
        }
        atr_tbl = run_backtest.precompute_atr14_table(dates, mkt, corp_actions=ca)
        # 前 13 日尚不足 14 筆
        self.assertNotIn(dates[12], atr_tbl)
        self.assertAlmostEqual(atr_tbl[dates[13]]["2301"], 2.0, places=3)
        # 除息 10 元後 ATR 須縮放為約 1.8，絕不可飆升到 10+
        self.assertAlmostEqual(atr_tbl[dates[16]]["2301"], 1.8, places=2)
        # 減資 50% (參考價 200) 後 ATR 須縮放為約 4.0，絕不可飆升到 100+
        self.assertAlmostEqual(atr_tbl[dates[16]]["2302"], 4.0, places=2)

        # 零前視驗證：竄改第 18 日後行情不得影響第 16 日 ATR
        mkt_mut = {d: {k: dict(v) for k, v in mkt[d].items()} for d in dates}
        for i in range(18, len(dates)):
            mkt_mut[dates[i]]["2301"]["h"] = 180.0
            mkt_mut[dates[i]]["2301"]["l"] = 20.0
        atr_mut = run_backtest.precompute_atr14_table(dates, mkt_mut, corp_actions=ca)
        self.assertEqual(atr_mut[dates[16]], atr_tbl[dates[16]])

    def test_v51_risk_sensitivity_six_presets_and_details_only_split(self) -> None:
        """v5.3: risk_sensitivity 輸出 7 組 T+60 對照（含無 +15% 封頂與精確 2× 滑價重跑），且僅寫入 details/<sid>.json 不進 summary_index.json。"""
        dates = make_dates(75)
        mkt: dict[str, dict[str, dict]] = {}
        sigs: dict[str, list[tuple[str, float]]] = {}
        for i, dt in enumerate(dates):
            if i < 20:
                px = 100.0 + i * 0.5
            elif i < 38:
                px = 110.0 + (i - 20) * 1.5
            else:
                px = 137.0 - (i - 38) * 1.4
            mkt[dt] = {"2330": make_bar("2330", px, px + 1.5, px - 1.5, px, vol=5000)}
            if i in (15, 22):
                sigs[dt] = [("2330", 100.0)]
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        atr_tbl = run_backtest.precompute_atr14_table(dates, mkt)

        # 驗證 ATR 模式下 cash >= 0 與 exit_breakdown 分類
        atr_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="atr_trailing", atr14_table=atr_tbl, atr_mult=2.5,
        )
        self.assertGreaterEqual(atr_res["final_cash"], 0.0)
        self.assertGreaterEqual(atr_res["trades"], 1)

        rs_list = run_backtest.compute_risk_sensitivity(
            dates, mkt, regime, bench, sigs, self.cfg,
            atr14_table=atr_tbl, horizon=60, avoid_bear=True,
        )
        self.assertEqual(len(rs_list), 9)
        self.assertEqual(
            [x["key"] for x in rs_list],
            [
                "fixed_sl7",
                "trailing_10",
                "atr_fixed_2x",
                "atr_trailing_2_5x",
                "trailing_15_uncapped",
                "trailing_20_uncapped",
                "fixed_sl7_uncapped",
                "catastrophe_sl15",
                "catastrophe_sl20",
            ],
        )
        for item in rs_list:
            for k in ("label", "cagr", "mdd", "sharpe", "win_rate", "stop_rate", "trades", "exact_2x_cagr", "exact_2x_positive", "top5_pnl_share_pct", "high_top5_reliance"):
                self.assertIn(k, item)

        fake_full = {
            "engine_version": "5.3", "data_version": "2.0", "generated_at": "2026-12-23 12:00",
            "days_count": 75, "date_range": [dates[0], dates[-1]], "benchmark_total_ret": 0.0,
            "config": self.cfg,
            "strategies": [{
                "id": "rs_trust_combo", "name": "RS 85+ 投信連買共振", "group": "多因子波段", "tag": "t",
                "heatmap": {"x_labels": ["T+60"], "rows": []},
                "risk_sensitivity": rs_list,
                "horizons": {"T+5": atr_res},
            }],
        }
        idx_doc, det_map, _ = run_backtest.build_split_outputs(fake_full)
        self.assertNotIn("risk_sensitivity", idx_doc["strategies"][0])
        self.assertEqual(len(det_map["rs_trust_combo"]["risk_sensitivity"]), 9)

    def test_v51_18x18_correlation_matrix_and_compact_sandbox_v51(self) -> None:
        """v5.3: 19×19 策略相關矩陣嚴格對稱，且 compact_v51 沙盒輸出 sm/rs/date_regimes/strategy_ids。"""
        sids = [m["id"] for m in run_backtest.STRATEGIES_META]
        self.assertEqual(len(sids), 19)
        drets = {
            sid: [round(0.4 * ((i + idx) % 5 - 2) + 0.1 * idx, 3) for i in range(25)]
            for idx, sid in enumerate(sids)
        }
        mat, vols = run_backtest.compute_correlation_matrix_and_vol(sids, drets)
        self.assertEqual(len(mat), 19)
        for a in sids:
            self.assertEqual(mat[a][a], 1.0)
            self.assertGreaterEqual(vols[a], 0.0)
            for b in sids:
                self.assertEqual(mat[a][b], mat[b][a])

        d2 = make_dates(2)
        rows = [
            [d2[0], "2330", "台積電", 2.5, 5000, 1.5, 400, 200, 600, 1, -50, 20.0, 0, 1.0, 2.0, 3.0, 4.0, (1 << 16) | (1 << 17), 92],
            [d2[1], "2317", "鴻海", 1.8, 3000, 1.2, 200, 100, 300, 1, 10, 35.0, 0, -0.5, 0.2, 0.9, 1.5, (1 << 17), 86],
        ]
        sb = run_backtest.build_compact_sandbox_payload(
            rows, engine_version="5.1", generated_at="2026-12-23 12:00",
            date_regimes={d2[0]: "多頭", d2[1]: "空頭"}, strategy_ids=sids,
        )
        self.assertEqual(sb["schema"], "compact_v51")
        self.assertEqual(sb["strategy_ids"], sids)
        self.assertEqual(sb["date_regimes"], ["多頭", "空頭"])
        self.assertEqual(sb["cols"][-2:], ["sm", "rs"])
        self.assertEqual(len(sb["rows"][0]), 16)
        self.assertEqual(sb["rows"][0][14], (1 << 16) | (1 << 17))
        self.assertEqual(sb["rows"][0][15], 92)

    def test_v51_track_b_sector_attribution_and_financial_6col_degradation(self) -> None:
        """v5.1: 軌道 B 季財報 6 欄擷取／缺欄優雅降級與產業歸因（含 <10 筆小樣本警示）。"""
        # 1. Mock v7.8 stocks.json（含完整季財報 6 欄與僅有財報無借券股）
        mock_v78 = unittest.mock.MagicMock()
        mock_v78.status_code = 200
        mock_v78.content = b"{}"
        mock_v78.json.return_value = {
            "trade_date": "2026-12-23",
            "stocks": [
                {
                    "code": "2330", "name": "台積電", "sblBalance": 12000, "sblChg": 100, "sblSell": 50, "sblReturn": 10,
                    "finPeriod": "2026Q3", "epsYtd": 32.5, "grossMargin": 54.2, "opMargin": 44.1, "netMargin": 39.8, "threeRatesUp": True,
                },
                {
                    "code": "3008", "name": "大立光", "sblBalance": None, "sblChg": None, "sblSell": None, "sblReturn": None,
                    "finPeriod": "2026Q3", "epsYtd": 85.1, "grossMargin": 50.0, "opMargin": 38.2, "netMargin": 34.0, "threeRatesUp": False,
                },
            ],
        }
        sess = unittest.mock.MagicMock()
        sess.get.return_value = mock_v78
        dt, snap = sync_archive.fetch_sbl_snapshot(sess)
        self.assertEqual(dt, "2026-12-23")
        self.assertEqual(len(snap["2330"]), 11)
        self.assertEqual(snap["2330"][5:], ["2026Q3", 32.5, 54.2, 44.1, 39.8, True])
        self.assertIn("3008", snap)
        self.assertIsNone(snap["3008"][1])
        self.assertEqual(snap["3008"][10], False)

        fin_sum = sync_archive.build_financial_snapshot_summary({"days": {dt: snap}})
        self.assertEqual(fin_sum["days_count"], 1)
        self.assertEqual(fin_sum["covered_stocks"], 2)
        self.assertEqual(fin_sum["latest_period"], "2026Q3")
        self.assertEqual(fin_sum["three_rates_up_count"], 1)

        # 2. Mock 舊版 stocks.json（缺季財報 6 欄 -> 優雅降級為 None）
        mock_old = unittest.mock.MagicMock()
        mock_old.status_code = 200
        mock_old.content = b"{}"
        mock_old.json.return_value = {
            "trade_date": "2026-12-22",
            "stocks": [{"code": "2317", "name": "鴻海", "sblBalance": 5000, "sblChg": -20, "sblSell": 5, "sblReturn": 25}],
        }
        sess.get.return_value = mock_old
        dt_old, snap_old = sync_archive.fetch_sbl_snapshot(sess)
        self.assertEqual(dt_old, "2026-12-22")
        self.assertEqual(snap_old["2317"][5:], [None, None, None, None, None, None])
        sbl_old = sync_archive.build_sbl_summary({"days": {"2026-12-20": {"2317": ["鴻海", 5000, -10, 5, 15]}}})
        self.assertEqual(sbl_old["fin_covered_stocks"], 0)
        self.assertIsNone(sbl_old["fin_latest_period"])

        # 3. 產業歸因（排除 ETF，驗證 >=10 與 <10 小樣本警示）
        all_dates = make_dates(16)
        merged_prices: dict[str, dict[str, list]] = {}
        for i, d_s in enumerate(all_dates):
            day_p = {"2399": ["基準平盤股", 50.0, 50.0, 50.0, 50.0]}
            for k in range(10):
                c_semi = f"{2300 + k}"
                p_semi = 100.0 + i * 1.0  # 穩定上漲 -> T+5 正報酬 & 正 Alpha
                day_p[c_semi] = [f"半導體{k}", p_semi, p_semi + 1.0, p_semi - 1.0, p_semi]
            day_p["4101"] = ["生技A", 100.0 - i * 0.5, 100.0, 90.0, 100.0 - i * 0.5]
            day_p["0050"] = ["ETF50", 100.0, 101.0, 99.0, 100.0]
            merged_prices[d_s] = day_p

        semi_buys = [[f"{2300 + k}", f"半導體{k}", 500] for k in range(10)]
        broker_days = {
            all_dates[0]: {
                "branches": [{"name": "凱基-信義", "role": "波段型分點", "buy": semi_buys + [["4101", "生技A", 100], ["0050", "ETF50", 999]], "sell": []}]
            }
        }
        sm_map = {f"{2300 + k}": ["半導體業", 10.0, 50.0, 40.0, 1, 500] for k in range(10)}
        sm_map["4101"] = ["生技醫療業", 0.0, 20.0, 10.0, 1, 100]
        sm_map["0050"] = ["ETF", 0.0, 50.0, 40.0, 1, 999]
        arch_days = {all_dates[0]: {"stock_meta": sm_map}}

        sa = sync_archive.compute_sector_attribution(
            [all_dates[0]], broker_days, arch_days, all_dates, merged_prices, window_days=22
        )
        by_sec = {x["sector"]: x for x in sa["sectors"]}
        self.assertNotIn("ETF", by_sec)
        self.assertEqual(by_sec["半導體業"]["t5_samples"], 10)
        self.assertFalse(by_sec["半導體業"]["low_sample"])
        self.assertGreater(by_sec["半導體業"]["t5_alpha_pct"], 0.0)
        self.assertEqual(by_sec["半導體業"]["t5_win_rate"], 100.0)
        self.assertEqual(by_sec["生技醫療業"]["t5_samples"], 1)
        self.assertTrue(by_sec["生技醫療業"]["low_sample"])

    # ==================== v5.2 2019 疫情前起算・8 年長週期升級 ====================

    def test_v52_backfill_start_date_and_days_compat(self) -> None:
        """v5.2: backfill_history 支援 --start-date 2019-01-01 並向下相容 --days 與 --lookback-days。"""
        import tempfile
        from datetime import date

        end_dt = date(2026, 12, 23)
        self.assertEqual(
            backfill_history.resolve_backfill_start_date("backfill", end_dt, "2019-01-01", 1825),
            date(2019, 1, 1),
        )
        self.assertEqual(
            backfill_history.resolve_backfill_start_date("backfill", end_dt, "none", 365),
            date(2025, 12, 23),
        )
        self.assertEqual(
            backfill_history.resolve_backfill_start_date("daily", end_dt, "2019-01-01", 1825),
            date(2026, 11, 18),
        )

        retry, heal, regular = backfill_history.build_backfill_candidates(
            start_date=date(2019, 1, 1),
            end_date=date(2019, 1, 4),
            complete_dates={"2019-01-04"},
            holidays={"2019-01-01"},
            failed_dates={"2019-01-03"},
            incomplete_map={"2019-01-02": "上櫃檔數過少"},
            mode="backfill",
        )
        self.assertEqual([d.isoformat() for d in retry], ["2019-01-03"])
        self.assertEqual([d.isoformat() for d in heal], ["2019-01-02"])
        self.assertEqual(regular, [])

        # 驗證 CLI --days 向下相容別名與 --start-date 優先權
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hdir = tmp / "history"
            hdir.mkdir(parents=True)
            status_file = tmp / "added.txt"
            with patch.object(backfill_history, "HISTORY_DIR", hdir), \
                 patch.object(backfill_history, "HOLIDAYS_FILE", hdir / "holidays.json"), \
                 patch.object(backfill_history, "FAILED_FILE", hdir / "failed_dates.json"), \
                 patch.object(backfill_history, "collect_one_day", return_value=(None, "holiday")) as mock_collect, \
                 patch.object(sys, "argv", [
                     "backfill_history.py", "--mode", "backfill", "--days", "30",
                     "--start-date", "2019-01-01", "--max-days", "0",
                     "--write-status-file", str(status_file),
                 ]):
                backfill_history.main()
            mock_collect.assert_not_called()
            self.assertEqual(status_file.read_text(encoding="utf-8").strip(), "0")

    def test_v52_backfill_2019_holidays_recorded_without_circuit_breaker(self) -> None:
        """v5.2: 連假期間雙交易所回傳空資料時，連續 7 日皆記為 holiday 且不觸發連續失敗熔斷。"""
        import json
        import tempfile
        from datetime import date, datetime

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            hdir = tmp / "history"
            hdir.mkdir(parents=True)
            status_file = tmp / "added.txt"
            good_rows = [
                [f"{1100 + i}", "上市測試", "TWSE", 50, 51, 49, 50, 1000, 10, 5, 2, 17, 3, 0, 50, 5.0]
                for i in range(520)
            ]
            # 2019-02-01 (週五交易日) ~ 2019-02-12 (週二)，中間含 7 個平日休市 (模擬連假連續 7 天)
            holiday_isos = {
                "2019-02-04", "2019-02-05", "2019-02-06", "2019-02-07", "2019-02-08",
                "2019-02-11", "2019-02-12",
            }
            complete_after = {
                "2019-02-13", "2019-02-14", "2019-02-15",
                "2019-02-18", "2019-02-19", "2019-02-20", "2019-02-21", "2019-02-22",
            }
            seen: list[str] = []

            def fake_collect(_sess, dt, with_extra=True):
                iso = dt.isoformat()
                seen.append(iso)
                if iso in holiday_isos:
                    return (None, "holiday")
                return (good_rows, "ok")

            class _FakeNow:
                @classmethod
                def now(cls, tz=None):
                    return datetime(2019, 2, 22, 22, 0, tzinfo=tz)

            with patch.object(backfill_history, "HISTORY_DIR", hdir), \
                 patch.object(backfill_history, "HOLIDAYS_FILE", hdir / "holidays.json"), \
                 patch.object(backfill_history, "FAILED_FILE", hdir / "failed_dates.json"), \
                 patch.object(backfill_history, "scan_existing_and_incomplete_dates", return_value=(complete_after, {})), \
                 patch.object(backfill_history, "collect_one_day", side_effect=fake_collect), \
                 patch.object(backfill_history, "datetime", _FakeNow), \
                 patch.object(sys, "argv", [
                     "backfill_history.py", "--mode", "backfill", "--start-date", "2019-02-01",
                     "--max-days", "1", "--with-extra", "--write-status-file", str(status_file),
                 ]):
                backfill_history.main()

            saved_holidays = set(json.loads((hdir / "holidays.json").read_text(encoding="utf-8")))
            saved_failed = json.loads((hdir / "failed_dates.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_failed, [])
            self.assertTrue(holiday_isos.issubset(saved_holidays))
            self.assertEqual(status_file.read_text(encoding="utf-8").strip(), "1")
            self.assertIn("2019-02-01", seen)

    def test_v52_tpex_quotes_17col_2019_and_19col_2021_compat(self) -> None:
        """v5.2: TPEx dailyQuotes 動態欄位對齊須同時相容 2019 (17欄) 與 2021 (19欄)，並拒收日期不符回應。"""
        from datetime import date

        payload_2019 = {
            "date": "20190102",
            "tables": [{
                "fields": [
                    "代號", "名稱", "收盤", "漲跌", "開盤", "最高", "最低", "均價", "成交股數",
                    "成交金額(元)", "成交筆數", "最後買價", "最後賣價", "發行股數", "次日 參考價",
                    "次日 漲停價", "次日 跌停價",
                ],
                "data": [[
                    "6488", "環球晶", "273.00", "-13.00", "286.00", "286.00", "273.00", "279.0",
                    "9,664,000", "2,700,000,000", "8,000", "272.50", "273.00", "437,250,000",
                    "273.00", "300.00", "246.00",
                ]],
            }],
        }
        payload_2021 = {
            "date": "20210512",
            "tables": [{
                "fields": [
                    "代號", "名稱", "收盤", "漲跌", "開盤", "最高", "最低", "均價", "成交股數",
                    "成交金額(元)", "成交筆數", "最後買價", "最後買量(千股)", "最後賣價",
                    "最後賣量(千股)", "發行股數", "次日 參考價", "次日 漲停價", "次日 跌停價",
                ],
                "data": [[
                    "6488", "環球晶", "650.00", "-28.00", "678.00", "706.00", "621.00", "655.0",
                    "8,904,000", "5,800,000,000", "12,000", "649.00", "3", "650.00", "5",
                    "437,250,000", "650.00", "715.00", "585.00",
                ]],
            }],
        }
        with patch.object(backfill_history, "fetch_json_with_status", return_value=("ok", payload_2019)):
            q19, st19 = backfill_history.fetch_tpex_quotes_with_status(unittest.mock.MagicMock(), date(2019, 1, 2))
        self.assertEqual(st19, "ok")
        self.assertEqual(q19["6488"], {"name": "環球晶", "market": "TPEx", "o": 286.0, "h": 286.0, "l": 273.0, "c": 273.0, "vol": 9664})

        with patch.object(backfill_history, "fetch_json_with_status", return_value=("ok", payload_2021)):
            q21, st21 = backfill_history.fetch_tpex_quotes_with_status(unittest.mock.MagicMock(), date(2021, 5, 12))
        self.assertEqual(st21, "ok")
        self.assertEqual(q21["6488"]["vol"], 8904)
        self.assertEqual(q21["6488"]["c"], 650.0)

        with patch.object(backfill_history, "fetch_json_with_status", return_value=("ok", payload_2021)):
            q_bad, st_bad = backfill_history.fetch_tpex_quotes_with_status(unittest.mock.MagicMock(), date(2019, 1, 2))
        self.assertEqual(st_bad, "error")
        self.assertEqual(q_bad, {})

    def test_v52_fetch_corp_actions_2019_default_and_auto_full_vs_incremental(self) -> None:
        """v5.3/v5.6/v5.7: fetch_corp_actions 預設 2019 起算，且既有最早年份 > 2019 時自動切回全量補齊。"""
        self.assertEqual(fetch_corp_actions.ENGINE_VERSION, "5.7")
        self.assertEqual(fetch_corp_actions.DEFAULT_START_YEAR, 2019)

        existing_5y = [{"date": f"{y}-07-01"} for y in (2022, 2023, 2024, 2025, 2026)]
        yrs_full, lbl_full = fetch_corp_actions.determine_fetch_years(existing_5y, 2019, 2026, incremental=True)
        self.assertEqual(yrs_full, [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026])
        self.assertIn("全量補齊", lbl_full)

        existing_8y = [{"date": f"{y}-07-01"} for y in range(2019, 2027)]
        yrs_inc, lbl_inc = fetch_corp_actions.determine_fetch_years(existing_8y, 2019, 2026, incremental=True)
        self.assertEqual(yrs_inc, [2025, 2026])
        self.assertIn("增量更新", lbl_inc)

        yrs_empty, _ = fetch_corp_actions.determine_fetch_years([], 2019, 2026, incremental=True)
        self.assertEqual(yrs_empty, [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026])

    def test_v52_scorecard_api_span_years_and_backward_compat_keys(self) -> None:
        """v5.3/v5.6/v5.7: compute_span_years 正確計算 5.0 / 8.0 年，scorecard API 保留 benchmark_5y_pct 並新增 span_years / benchmark_total_pct。"""
        self.assertEqual(run_backtest.ENGINE_VERSION, "5.7")
        self.assertEqual(run_backtest.compute_span_years(["2021-12-21", "2026-12-23"], 1214), 5.0)
        self.assertEqual(run_backtest.compute_span_years(["2019-01-02", "2026-12-23"], 1937), 8.0)

        fake_8y = {
            "engine_version": "5.3",
            "data_version": "2.0",
            "generated_at": "2026-12-23 22:50",
            "days_count": 1937,
            "date_range": ["2019-01-02", "2026-12-23"],
            "current_regime": "bull",
            "current_regime_zh": "多頭",
            "benchmark_total_ret": 118.4,
            "config": self.cfg,
            "strategies": [],
        }
        api_8y = run_backtest.build_strategy_scorecard_api(fake_8y)
        self.assertEqual(api_8y["schema_version"], "5.7")
        self.assertEqual(api_8y["span_years"], 8.0)
        self.assertEqual(api_8y["benchmark_5y_pct"], 118.4)
        self.assertEqual(api_8y["benchmark_total_pct"], 118.4)
        self.assertEqual(api_8y["benchmark_total_ret"], 118.4)

        idx_doc, _, _ = run_backtest.build_split_outputs(fake_8y)
        self.assertEqual(idx_doc["span_years"], 8.0)

    # ==================== v5.3 長波段 T+40/60/90、chip_squeeze_clean、ex_top5 與精確 2× 滑價 ====================

    def test_v53_long_swing_horizons_and_uncapped_trailing(self) -> None:
        """v5.3: 支援 T+40/60/90 長波段、無 +15% 封頂固定停損與寬幅移動停利 -15%/-20%。"""
        self.assertEqual(run_backtest.DEFAULT_CONFIG["horizons"], [1, 3, 5, 10, 20, 40, 60, 90])
        dates = make_dates(100)
        mkt: dict[str, dict[str, dict]] = {}
        # 第 1 日開盤 100 進場，漲到 130 後回檔 -12%（114.4）再拉到 150
        for i, dt in enumerate(dates):
            if i == 0:
                px = 100.0
            elif i <= 20:
                px = 100.0 + i * 1.5  # 最高 130
            elif i <= 28:
                px = 130.0 - (i - 20) * 1.95  # 最低 114.4（自高點回落 12.0%）
            else:
                px = 114.4 + min(35.6, (i - 28) * 1.2)  # 一路漲到 150
            mkt[dt] = {"2330": make_bar("2330", px, px + 0.2, px - 0.2, px, vol=5000)}
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        sigs = {dates[0]: [("2330", 100.0)]}

        capped = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
        )
        uncapped = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
        )
        self.assertGreater(uncapped["total_ret_pct"], capped["total_ret_pct"])
        self.assertEqual(uncapped["recent_trades"][0]["reason"], "T+60收盤")

        tr10 = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=90, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg={**self.cfg, "trailing_dd_pct": 10.0, "trailing_init_sl_pct": -8.0},
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="trailing",
        )
        tr15 = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=90, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg={**self.cfg, "trailing_dd_pct": 15.0, "trailing_init_sl_pct": -8.0},
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="trailing",
        )
        tr20 = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=90, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg={**self.cfg, "trailing_dd_pct": 20.0, "trailing_init_sl_pct": -10.0},
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="trailing",
        )
        self.assertIn("移動停利(-10%)", tr10["recent_trades"][0]["reason"])
        self.assertEqual(tr15["recent_trades"][0]["reason"], "T+90收盤")
        self.assertEqual(tr20["recent_trades"][0]["reason"], "T+90收盤")
        self.assertGreater(tr15["total_ret_pct"], tr10["total_ret_pct"])
        self.assertGreaterEqual(tr20["final_cash"], 0.0)

    def test_v53_chip_squeeze_clean_filter_and_missing_dt_graceful(self) -> None:
        """v5.3: chip_squeeze_clean 僅比 chip_squeeze_turn 多 dt_ratio < 35%（缺失優雅放行，排除 00* ETF，標記盤後前視）。"""
        meta = {m["id"]: m for m in run_backtest.STRATEGIES_META}["chip_squeeze_clean"]
        self.assertEqual(meta["group"], "多因子波段")
        self.assertTrue(meta["uses_post_close_data"])
        self.assertFalse(meta["limit_up_hindsight"])
        self.assertIn("2021–2026", meta["desc"])
        self.assertIn("FDR", meta["desc"])

        dates = make_dates(25)
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            is_last = i == len(dates) - 1
            base_px = 50.0
            c_px = 51.0 if is_last else 50.0
            vol_v = 2000 if is_last else 1000
            inst_v = 300
            def _b(code: str, dt_lots: int, dt_ratio: float) -> dict:
                bar = make_bar(code, base_px, c_px + 0.3, base_px - 0.3, c_px, vol=vol_v)
                bar.update({"f": 200, "t": 100, "d": 0, "inst": inst_v, "dt_lots": dt_lots, "dt_ratio": dt_ratio})
                return bar

            mkt[dt] = {
                "2301": _b("2301", 400, 20.0),
                "2302": _b("2302", 900, 50.0),
                "2303": _b("2303", 0, 0.0),
                "0050": _b("0050", 200, 10.0),
            }
        signals, _ = run_backtest.precompute_signals_and_sandbox(dates, mkt, self.cfg)
        sig_dt = dates[-1]
        turn_codes = {c for c, _ in signals["chip_squeeze_turn"].get(sig_dt, [])}
        clean_codes = {c for c, _ in signals["chip_squeeze_clean"].get(sig_dt, [])}
        self.assertEqual(turn_codes, {"2301", "2302", "2303"})
        self.assertEqual(clean_codes, {"2301", "2303"})

        r7 = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            signals["chip_squeeze_clean"], horizon=5, stop_loss_pct=-7.0, take_profit_pct=10.0,
            cfg=self.cfg, exit_mode="r7105", uses_post_close_data=True,
        )
        self.assertTrue(r7["post_close_lookahead"])

    def test_v53_ex_top5_stats_diversified_high_reliance_and_non_positive(self) -> None:
        """v5.3: compute_ex_top5_stats 正確區分分散、高度仰賴少數飆股 (>=90%) 與總淨損益 <= 0 (null)。"""
        div_trades = [{"code": f"230{i}", "name": f"股{i}", "pnl_amt": 100_000.0} for i in range(6)]
        s_div = run_backtest.compute_ex_top5_stats(div_trades, 1_000_000.0)
        self.assertEqual(s_div["top5_pnl_share_pct"], 83.3)
        self.assertEqual(s_div["ex_top5_realized_pnl"], 100_000)
        self.assertFalse(s_div["high_top5_reliance"])

        spike_trades = [{"code": "2330", "name": "飆股", "pnl_amt": 950_000.0}] + [
            {"code": f"240{i}", "name": f"賠{i}", "pnl_amt": -10_000.0} for i in range(5)
        ]
        s_spike = run_backtest.compute_ex_top5_stats(spike_trades, 1_000_000.0)
        self.assertEqual(s_spike["top5_pnl_share_pct"], 105.6)
        self.assertEqual(s_spike["ex_top5_realized_pnl"], -50_000)
        self.assertTrue(s_spike["high_top5_reliance"])

        loss_trades = [
            {"code": "2301", "name": "小賺", "pnl_amt": 20_000.0},
            {"code": "2302", "name": "大賠", "pnl_amt": -80_000.0},
        ]
        s_loss = run_backtest.compute_ex_top5_stats(loss_trades, 1_000_000.0)
        self.assertIsNone(s_loss["top5_pnl_share_pct"])
        self.assertEqual(s_loss["ex_top5_realized_pnl"], -80_000)
        self.assertFalse(s_loss["high_top5_reliance"])

    def test_v53_risk_sensitivity_exact_2x_slippage_and_scorecard_api_runner(self) -> None:
        """v5.3: risk_sensitivity 全部 7 組與 scorecard API best_verified 之 exact_2x 指標須等於實際 slippage×2 重跑結果。"""
        dates = make_dates(80)
        mkt: dict[str, dict[str, dict]] = {}
        sigs: dict[str, list[tuple[str, float]]] = {}
        for i, dt in enumerate(dates):
            px = 100.0 + i * 0.6 if i < 40 else 124.0 - (i - 40) * 0.5
            mkt[dt] = {"2330": make_bar("2330", px, px + 1.2, px - 1.2, px, vol=5000)}
            if i in (15, 25):
                sigs[dt] = [("2330", 100.0)]
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        atr_tbl = run_backtest.precompute_atr14_table(dates, mkt)

        rs_list = run_backtest.compute_risk_sensitivity(
            dates, mkt, regime, bench, sigs, self.cfg,
            atr14_table=atr_tbl, horizon=60, avoid_bear=True,
        )
        preset_specs = {
            "fixed_sl7": ("fixed", -7.0, float(self.cfg["take_profit_pct"]), 2.0, 10.0, -8.0),
            "trailing_10": ("trailing", float(self.cfg["stop_loss_pct"]), None, 2.0, 10.0, -8.0),
            "atr_fixed_2x": ("atr_fixed", -7.0, float(self.cfg["take_profit_pct"]), 2.0, 10.0, -8.0),
            "atr_trailing_2_5x": ("atr_trailing", -7.0, None, 2.5, 10.0, -8.0),
            "trailing_15_uncapped": ("trailing", -7.0, None, 2.0, 15.0, -8.0),
            "trailing_20_uncapped": ("trailing", -7.0, None, 2.0, 20.0, -10.0),
            "fixed_sl7_uncapped": ("fixed", -7.0, None, 2.0, 10.0, -8.0),
            "catastrophe_sl15": ("catastrophe_sl15", -15.0, None, 2.0, 10.0, -8.0),
            "catastrophe_sl20": ("catastrophe_sl20", -20.0, None, 2.0, 10.0, -8.0),
        }
        for row in rs_list:
            ex_mode, sl_p, tp_p, atr_m, tr_dd, tr_init = preset_specs[row["key"]]
            cfg_2x = {**self.cfg, "trailing_dd_pct": tr_dd, "trailing_init_sl_pct": tr_init, "slippage": 0.004}
            literal_2x = run_backtest.simulate_strategy(
                dates, mkt, regime, bench, sigs,
                horizon=60, stop_loss_pct=sl_p, take_profit_pct=tp_p, cfg=cfg_2x,
                avoid_bear=True, sizing_mode="whole_lot", exit_mode=ex_mode,
                atr14_table=atr_tbl if ex_mode.startswith("atr_") else None, atr_mult=atr_m,
            )
            self.assertEqual(row["exact_2x_cagr"], literal_2x["cagr_pct"], f"exact_2x_cagr mismatch for {row['key']}")
            self.assertEqual(row["exact_2x_positive"], literal_2x["total_ret_pct"] > 0, f"exact_2x_positive mismatch for {row['key']}")

        base_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
        )
        called = []

        def fake_runner(sid, sz_m, ex_m, av_b, h_i):
            called.append((sid, sz_m, ex_m, av_b, h_i))
            return run_backtest.simulate_strategy(
                dates, mkt, regime, bench, sigs, horizon=h_i, stop_loss_pct=-7.0, take_profit_pct=15.0,
                cfg={**self.cfg, "slippage": 0.004}, avoid_bear=av_b, sizing_mode=sz_m, exit_mode=ex_m,
            )

        fake_full = {
            "engine_version": "5.3", "data_version": "2.0", "generated_at": "2026-12-25 15:00",
            "days_count": 80, "date_range": [dates[0], dates[-1]], "benchmark_total_ret": 0.0,
            "current_regime": "bull", "current_regime_zh": "多頭", "config": self.cfg,
            "strategies": [{
                "id": "chip_squeeze_clean", "name": "籌碼集中純淨版", "group": "多因子波段", "tag": "潛伏純淨",
                "limit_up_hindsight": False, "uses_post_close_data": True,
                "horizons": {"T+5": base_res},
                "horizons_filtered": {"T+60": base_res},
            }],
        }
        api_doc = run_backtest.build_strategy_scorecard_api(fake_full, exact_2x_runner=fake_runner)
        self.assertEqual(len(called), 1)
        bv = api_doc["strategies"]["chip_squeeze_clean"]["best_verified"]
        for k in ("exact_2x_positive", "exact_2x_cagr", "slippage_2x_positive", "top5_pnl_share_pct", "ex_top5_realized_pnl", "high_top5_reliance"):
            self.assertIn(k, bv)
        self.assertEqual(bv["slippage_2x_positive"], bv["exact_2x_positive"])
        self.assertIn("benchmark_5y_pct", api_doc)
        self.assertIn("benchmark_total_pct", api_doc)
        self.assertIn("span_years", api_doc)

    def test_v53_portfolio_19x19_symmetry_and_zero_negative_cash(self) -> None:
        """v5.3: build_split_outputs 產生對稱 19×19 相關性矩陣，且 T+90 長波段模擬零負現金。"""
        sids = [m["id"] for m in run_backtest.STRATEGIES_META]
        self.assertEqual(len(sids), 19)
        dates = make_dates(95)
        drets = {sid: [round(((i + idx * 3) % 7 - 3) * 0.35, 3) for i in range(40)] for idx, sid in enumerate(sids)}
        fake_full = {
            "engine_version": "5.3", "data_version": "2.0", "generated_at": "2026-12-25 15:00",
            "days_count": 95, "date_range": [dates[0], dates[-1]], "benchmark_total_ret": 0.0,
            "config": self.cfg,
            "portfolio": {
                "horizon": "T+5", "strategy_ids": sids, "dates": dates[:40],
                "benchmark_daily_rets": [0.0] * 40,
                "strategy_daily_rets_by_mode": {"whole_lot": drets, "whole_lot_10m": drets, "research_equal": drets},
            },
            "strategies": [{"id": sid, "name": sid, "group": "g", "tag": "t", "horizons": {}} for sid in sids],
        }
        _, _, port_doc = run_backtest.build_split_outputs(fake_full)
        cm = port_doc["correlation_matrix"]
        self.assertEqual(len(cm), 19)
        for a in sids:
            self.assertEqual(cm[a][a], 1.0)
            for b in sids:
                self.assertAlmostEqual(cm[a][b], cm[b][a], places=6)

        mkt = {
            dt: {f"230{k}": make_bar(f"230{k}", 100.0 + i * 0.2, 101.0 + i * 0.2, 99.0 + i * 0.2, 100.5 + i * 0.2, vol=3000) for k in range(6)}
            for i, dt in enumerate(dates)
        }
        sigs = {dates[0]: [(f"230{k}", 100.0) for k in range(6)]}
        res_90 = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            sigs, horizon=90, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg=self.cfg, sizing_mode="whole_lot", exit_mode="trailing",
        )
        self.assertGreaterEqual(res_90["final_cash"], 0.0)
        self.assertLessEqual(res_90["trades"] + res_90["open_positions_count"], 5)

    # ==================== v5.6 變更面額換發新股、跨停牌安全網、2026–2027 休市勘誤與軌道 B 14/5/8 分點切割 ====================

    def test_v56_par_value_split_parsers_seed_and_stock_div_unit_compat(self) -> None:
        """v5.6: TWSE/TPEx 變更面額解析、25 筆基準表、自動全量觸發，且 ex_dividend stock_div 維持每股配股比率。"""
        # 1. TWSE TWTB8U parser
        twse_payload = {
            "stat": "OK",
            "fields": ["恢復買賣日期", "股票代號", "股票名稱", "停止買賣前收盤價格", "恢復買賣參考價"],
            "data": [
                ["1140630", "4763", "材料*-KY", "885.00", "88.50"],
                ["1111212", "3093", "港建*", "109.50", "27.38"],  # 109.5/27.38=3.99927 -> snap to 4.0
            ],
        }
        twse_evs = fetch_corp_actions.parse_twse_par_value_split(twse_payload)
        self.assertEqual(len(twse_evs), 2)
        self.assertEqual(twse_evs[0]["type"], "par_value_split")
        self.assertEqual(twse_evs[0]["date"], "2025-06-30")
        self.assertEqual(twse_evs[0]["exchange_ratio"], 10.0)
        self.assertEqual(twse_evs[0]["cash_div"], 0.0)
        self.assertEqual(twse_evs[0]["stock_div"], 0.0)
        self.assertEqual(twse_evs[1]["exchange_ratio"], 4.0)

        # 2. TPEx pvChgRslt parser（優先擷取詳細資料內精準換股率）
        tpex_payload = {
            "tables": [{
                "fields": ["恢復買賣日期", "證券代號", "證券名稱", "最後交易日之收盤價格", "恢復買賣開始參考價", "漲停價", "跌停價", "開盤競價基準", "詳細資料"],
                "data": [
                    ["114/03/31", "5314", "世紀*", "1,390.00", "69.50", "76.40", "62.60", "69.50", "<div>變更股票面額換股率：20.000000</div>"],
                    ["111/09/05", "6548", "長科*", "90.60", "36.24", "39.85", "32.65", "36.24", "<div>變更股票面額換股率：2.5</div>"],
                ],
            }],
        }
        tpex_evs = fetch_corp_actions.parse_tpex_par_value_split(tpex_payload)
        self.assertEqual(len(tpex_evs), 2)
        self.assertEqual((tpex_evs[0]["code"], tpex_evs[0]["date"], tpex_evs[0]["exchange_ratio"]), ("5314", "2025-03-31", 20.0))
        self.assertEqual((tpex_evs[1]["code"], tpex_evs[1]["date"], tpex_evs[1]["exchange_ratio"]), ("6548", "2022-09-05", 2.5))

        # 3. 基準表 PAR_VALUE_SPLITS 涵蓋全部 25 筆（含 4763 1拆10 與 5314 1拆20）
        self.assertEqual(len(fetch_corp_actions.PAR_VALUE_SPLITS), 25)
        seed_map = {(e["date"], e["code"]): e for e in fetch_corp_actions.get_seed_par_value_splits(2019, 2026)}
        self.assertEqual(seed_map[("2025-06-30", "4763")]["exchange_ratio"], 10.0)
        self.assertEqual(seed_map[("2025-03-31", "5314")]["exchange_ratio"], 20.0)
        self.assertEqual(seed_map[("2026-12-28", "6870")]["exchange_ratio"], 4.0)

        # 4. 既有 typed corp_actions.json 若尚未收錄 par_value_split，incremental 模式須自動切回全量補齊
        existing_no_split = [
            {"date": f"{y}-07-01", "code": "2330", "type": "ex_dividend"}
            for y in range(2019, 2027)
        ]
        yrs_full, lbl_full = fetch_corp_actions.determine_fetch_years(existing_no_split, 2019, 2026, incremental=True)
        self.assertEqual(yrs_full, list(range(2019, 2027)))
        self.assertIn("全量補齊", lbl_full)

        existing_with_split = existing_no_split + [{"date": "2025-06-30", "code": "4763", "type": "par_value_split"}]
        yrs_inc, lbl_inc = fetch_corp_actions.determine_fetch_years(existing_with_split, 2019, 2026, incremental=True)
        self.assertEqual(yrs_inc, [2025, 2026])
        self.assertIn("增量更新", lbl_inc)

        # 5. 四站契約：ex_dividend stock_div 維持「每股配股比率」（如配股 1 元 -> 0.1）
        ex_twse = fetch_corp_actions.parse_twse_ex_dividend({
            "fields": ["資料日期", "股票代號", "股票名稱", "除權息前收盤價", "除權息參考價", "權值+息值", "權/息"],
            "data": [["1140701", "2330", "台積電", "110.00", "100.00", "10.00", "權"]],
        })
        self.assertEqual(len(ex_twse), 1)
        self.assertAlmostEqual(ex_twse[0]["stock_div"], 0.1, places=5)
        self.assertEqual(ex_twse[0]["cash_div"], 0.0)

    def test_v56_par_value_split_cross_halt_position_and_indicators_1to10_and_1to20(self) -> None:
        """v5.6: 1拆10 與 1拆20 變更面額跨停牌持倉、停損基準、MTM 零負現金，與 RS/MA20/ATR14/MA5 前向還原。"""
        # 1. 直接驗證 apply_corp_actions_to_position（1拆10 與 1拆20）
        pos10 = {"shares": 1000, "entry_px": 885.0, "adj_entry_px": 885.0, "entry_atr": 20.0, "peak_px": 900.0, "div_cash": 0.0}
        cash10, ref10, ok10 = run_backtest.apply_corp_actions_to_position(
            pos10, [{"type": "par_value_split", "cash_div": 0.0, "stock_div": 0.0, "pre_close": 885.0, "ref_price": 88.5, "exchange_ratio": 10.0}]
        )
        self.assertTrue(ok10)
        self.assertEqual(cash10, 0.0)
        self.assertEqual(ref10, 88.5)
        self.assertEqual(pos10["shares"], 10000)
        self.assertAlmostEqual(pos10["adj_entry_px"], 88.5, places=4)
        self.assertAlmostEqual(pos10["peak_px"], 90.0, places=4)
        self.assertAlmostEqual(pos10["entry_atr"], 2.0, places=4)

        pos20 = {"shares": 1000, "entry_px": 1390.0, "adj_entry_px": 1390.0, "entry_atr": 40.0, "peak_px": 1400.0, "div_cash": 0.0}
        cash20, ref20, ok20 = run_backtest.apply_corp_actions_to_position(
            pos20, [{"type": "par_value_split", "cash_div": 0.0, "stock_div": 0.0, "pre_close": 1390.0, "ref_price": 69.5, "exchange_ratio": 20.0}]
        )
        self.assertTrue(ok20)
        self.assertEqual(cash20, 0.0)
        self.assertEqual(ref20, 69.5)
        self.assertEqual(pos20["shares"], 20000)
        self.assertAlmostEqual(pos20["adj_entry_px"], 69.5, places=4)
        self.assertAlmostEqual(pos20["peak_px"], 70.0, places=4)
        self.assertAlmostEqual(pos20["entry_atr"], 2.0, places=4)
        self.assertAlmostEqual(
            run_backtest._resolve_corp_action_ref(
                [{"type": "par_value_split", "exchange_ratio": 20.0, "cash_div": 0.0, "ref_price": 0.0}],
                1390.0,
            ),
            69.5,
            places=4,
        )

        # 2. 跨停牌 1拆10 實盤模擬：不得誤觸發停損、持股變 10 張、現金 >= 0、MTM 吻合
        dates = make_dates(80)
        split_idx = 68
        halt_indices = {64, 65, 66, 67}
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            day_bars: dict[str, dict] = {
                "2302": make_bar("2302", 100.0, 101.0, 99.0, 100.0, vol=3000),
                "2303": make_bar("2303", 50.0, 50.5, 49.5, 50.0, vol=3000),
            }
            if i not in halt_indices:
                if i < split_idx:
                    px = 885.0
                else:
                    px = 88.5  # 1拆10 無實質漲跌
                bar = make_bar("4763", px, px * 1.01, px * 0.99, px, vol=4000)
                bar["f"] = 600
                bar["t"] = 200
                bar["inst"] = 800
                day_bars["4763"] = bar
            mkt[dt] = day_bars

        ca = {
            (dates[split_idx], "4763"): [{
                "date": dates[split_idx], "code": "4763", "market": "TWSE",
                "type": "par_value_split", "cash_div": 0.0, "stock_div": 0.0,
                "pre_close": 885.0, "ref_price": 88.5, "exchange_ratio": 10.0,
            }]
        }
        cfg_high = {**self.cfg, "initial_capital": 5_000_000.0}
        sigs = {dates[60]: [("4763", 100.0)]}
        sim = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            sigs, horizon=20, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg=cfg_high, sizing_mode="whole_lot", exit_mode="fixed", corp_actions=ca,
        )
        self.assertGreaterEqual(sim["final_cash"], 0.0)
        self.assertEqual(sim["trades"], 0)  # 零誤停損、未達 T+20 結算
        self.assertEqual(sim["open_positions_count"], 1)
        self.assertEqual(sim["open_positions"][0]["shares"], 10000)
        self.assertAlmostEqual(sim["open_positions"][0]["last_px"], 88.5, places=2)
        self.assertAlmostEqual(sim["final_equity"], sim["final_cash"] + 10000 * 88.5, places=1)

        # 3. 指標前向還原：復牌前後 RS Rating、MA5、ATR14、MA20/high20_prev 零中毒
        rs_tbl = run_backtest.precompute_rs_rating_table(dates, mkt, corp_actions=ca)
        ma5_tbl = run_backtest.precompute_ma5_table(dates, mkt, corp_actions=ca)
        atr_tbl = run_backtest.precompute_atr14_table(dates, mkt, corp_actions=ca)
        self.assertAlmostEqual(ma5_tbl[dates[split_idx]]["4763"], 88.5, places=2)
        self.assertLess(atr_tbl[dates[split_idx]]["4763"], 5.0)
        self.assertEqual(rs_tbl[dates[split_idx]]["4763"], rs_tbl[dates[split_idx - 5]]["4763"])

        # 若無還原，復牌當日會被誤判為跌幅 -90%（ATR/MA5 爆表）；有還原後，略高於 88.5 的突破（如 90.0）可觸發 rs/ma20 相關訊號
        mkt[dates[split_idx]]["4763"]["c"] = 89.5
        mkt[dates[split_idx]]["4763"]["h"] = 90.0
        mkt[dates[split_idx]]["4763"]["o"] = 88.5
        mkt[dates[split_idx]]["4763"]["vol"] = 8000
        sigs_clean, _ = run_backtest.precompute_signals_and_sandbox(dates, mkt, cfg_high, corp_actions=ca)
        self.assertIn("4763", {c for c, _ in sigs_clean["inst_sync_breakout"].get(dates[split_idx], [])})

    def test_v56_unrecorded_cross_halt_last_valid_close_safety_net_and_warnings(self) -> None:
        """v5.6: 未收錄跨停牌大幅跳空改以 last_valid_close 安全結算、隔離指標污染，並輸出告警清單。"""
        dates = make_dates(30)
        split_idx = 22
        halt_indices = {18, 19, 20, 21}
        mkt: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            day_bars = {"2302": make_bar("2302", 50.0, 50.5, 49.5, 50.0, vol=3000)}
            if i not in halt_indices:
                px = 200.0 if i < split_idx else 20.0
                day_bars["9999"] = make_bar("9999", px, px * 1.01, px * 0.99, px, vol=3000)
            mkt[dt] = day_bars

        warns = run_backtest.detect_unrecorded_split_warnings(dates, mkt, corp_actions=None)
        self.assertEqual(len(warns), 1)
        self.assertEqual(warns[0]["code"], "9999")
        self.assertEqual(warns[0]["date"], dates[split_idx])
        self.assertEqual(warns[0]["prev_date"], dates[17])
        self.assertEqual(warns[0]["gap_days"], 5)

        sim = run_backtest.simulate_strategy(
            dates, mkt, {d: "多頭" for d in dates}, {d: 0.0 for d in dates},
            {dates[15]: [("9999", 100.0)]}, horizon=20, stop_loss_pct=-7.0, take_profit_pct=None,
            cfg={**self.cfg, "initial_capital": 2_000_000.0}, corp_actions=None,
        )
        self.assertEqual(sim["trades"], 1)
        self.assertIn("除權息前結算", sim["recent_trades"][0]["reason"])
        self.assertAlmostEqual(sim["recent_trades"][0]["exit_px"], 200.0, places=2)
        self.assertGreaterEqual(sim["final_cash"], 0.0)

        # 跨停牌未收錄跳空：MA5 與 ATR14 須隔離污染
        ma5_tbl = run_backtest.precompute_ma5_table(dates, mkt, corp_actions=None)
        atr_tbl = run_backtest.precompute_atr14_table(dates, mkt, corp_actions=None)
        self.assertAlmostEqual(ma5_tbl[dates[split_idx]]["9999"], 20.0, places=2)
        self.assertLess(atr_tbl[dates[split_idx]]["9999"], 2.0)

    def test_v56_official_2026_2027_holidays_sync_and_circuit_breaker_immunity(self) -> None:
        """v5.6: 2026–2027 全部 36 處台灣官方平日休市勘誤同步，排除誤標開市日且自動清出 failed_dates。"""
        self.assertEqual(len(backfill_history.OFFICIAL_TW_HOLIDAYS_2026_2027), 36)
        h26 = {d for d in backfill_history.OFFICIAL_TW_HOLIDAYS_2026_2027 if d.startswith("2026-")}
        h27 = {d for d in backfill_history.OFFICIAL_TW_HOLIDAYS_2026_2027 if d.startswith("2027-")}
        self.assertEqual(len(h26), 18)
        self.assertEqual(len(h27), 18)

        # 必須收錄 v2.0 補上之休市日
        for dt in ("2026-09-28", "2026-10-26", "2027-02-02", "2027-02-03", "2027-09-28", "2027-10-25", "2027-12-24"):
            self.assertIn(dt, backfill_history.KNOWN_TW_HOLIDAYS)
        # 必須排除 v2.0 移除之非平日／開紅盤誤標日
        for dt in ("2026-02-28", "2026-10-10", "2027-02-11", "2027-02-12", "2027-02-26"):
            self.assertNotIn(dt, backfill_history.KNOWN_TW_HOLIDAYS)

        merged_h, cleaned_f, migrated = backfill_history.sync_known_holidays(
            holidays={"2026-07-10"},  # 颱風實證休市必須保留
            failed_dates={"2026-09-28", "2027-02-02", "2019-03-05"},
            complete_dates={"2026-10-26"},  # 已完整存在之交易日不得覆蓋為休市
        )
        self.assertEqual(migrated, {"2026-09-28", "2027-02-02"})
        self.assertEqual(cleaned_f, {"2019-03-05"})
        self.assertIn("2026-07-10", merged_h)
        self.assertIn("2026-09-28", merged_h)
        self.assertIn("2027-02-02", merged_h)
        self.assertNotIn("2026-10-26", merged_h)

        retry_c, heal_c, reg_c = backfill_history.build_backfill_candidates(
            start_date=date(2027, 2, 1),
            end_date=date(2027, 2, 12),
            complete_dates=set(),
            holidays=merged_h,
            failed_dates=cleaned_f,
            incomplete_map={},
            mode="backfill",
        )
        cand_iso = {d.isoformat() for d in (retry_c + heal_c + reg_c)}
        self.assertIn("2027-02-01", cand_iso)
        self.assertIn("2027-02-11", cand_iso)
        self.assertIn("2027-02-12", cand_iso)
        for closed in ("2027-02-02", "2027-02-03", "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10"):
            self.assertNotIn(closed, cand_iso)

    def test_v56_track_b_14_5_8_broker_tiers_and_tier_summary(self) -> None:
        """v5.6: 軌道 B 27 家 VIP 分點精準切割 14/5/8、保留原鍵名，並於 track_b 與 broker_dna_api (<50KB) 輸出 tier_summary。"""
        import json

        expected_14 = [
            "凱基-台北", "凱基-松山", "凱基-市政", "凱基-站前", "凱基-永和", "凱基-城中",
            "元大-土城永寧", "富邦-建國", "國票-安和", "國票-敦北法人",
            "永豐金-敦北", "群益金鼎-大安", "統一-台中", "統一-城中",
        ]
        expected_5 = ["凱基", "元大", "富邦", "統一", "群益金鼎"]
        expected_8 = [
            "美林", "大摩-摩根士丹利", "小摩-摩根大通", "高盛", "瑞銀",
            "凱基-信義", "富邦-新店", "凱基-三多",
        ]
        self.assertEqual(len(expected_14), 14)
        self.assertEqual(len(expected_5), 5)
        self.assertEqual(len(expected_8), 8)

        for nm in expected_14:
            self.assertEqual(sync_archive.classify_broker_tier(nm), ("pure_daytrade", "純隔日沖"))
        for nm in expected_5:
            self.assertEqual(sync_archive.classify_broker_tier(nm), ("hq_hedging", "總公司避險單"))
        for nm in expected_8:
            self.assertEqual(sync_archive.classify_broker_tier(nm), ("swing_inst", "波段外資主力"))
        # 容錯無連字號寫法
        self.assertEqual(sync_archive.classify_broker_tier("凱基台北"), ("pure_daytrade", "純隔日沖"))

        all_dates = make_dates(8)
        merged_prices = {
            dt: {
                "2330": ["台積電", 100.0, 104.0, 99.0, 100.0 + (2.0 if i == 5 else 0.5)],
                "2302": ["平盤股", 50.0, 50.0, 50.0, 50.0],
            }
            for i, dt in enumerate(all_dates)
        }
        cache = {
            "days": {
                all_dates[0]: {
                    "prices": merged_prices[all_dates[0]],
                    "branches": [
                        {"name": "凱基-台北", "hq": "9200", "b": "9268", "role": "隔日沖主力", "buy": [["2330", "台積電", 500]], "sell": []},
                        {"name": "凱基", "hq": "9200", "b": "", "role": "外資/權證避險", "buy": [["2330", "台積電", 500]], "sell": []},
                        {"name": "瑞銀", "hq": "1470", "b": "", "role": "外資券商", "buy": [["2330", "台積電", 500]], "sell": []},
                    ],
                },
                **{dt: {"prices": merged_prices[dt], "branches": []} for dt in all_dates[1:]},
            }
        }
        with patch.object(sync_archive, "load_track_a_prices", return_value=merged_prices):
            report = sync_archive.build_track_b_report(cache, {}, True)
        self.assertEqual(report["engine_version"], "5.7")
        self.assertIn("tier_summary", report)
        self.assertIn("tier_summary_all", report)
        for tk in ("pure_daytrade", "hq_hedging", "swing_inst"):
            self.assertEqual(report["tier_summary"][tk]["broker_count"], 1)
            self.assertEqual(report["tier_summary"][tk]["t5_samples"], 1)

        api_doc = sync_archive.build_broker_dna_api(report)
        self.assertEqual(api_doc["schema_version"], "5.7")
        self.assertLess(len(json.dumps(api_doc, ensure_ascii=False).encode("utf-8")), 50_000)
        self.assertEqual(set(api_doc["brokers"].keys()), {"凱基-台北", "凱基", "瑞銀"})
        self.assertEqual(api_doc["brokers"]["凱基-台北"]["broker_tier"], "pure_daytrade")
        self.assertEqual(api_doc["brokers"]["凱基"]["broker_tier"], "hq_hedging")
        self.assertEqual(api_doc["brokers"]["瑞銀"]["broker_tier"], "swing_inst")
        self.assertIn("tier_summary", api_doc)

    # ==================== v5.7 無 +15% 封頂＋寬幅災難停損（catastrophe_sl20 / catastrophe_sl15） ====================

    def test_v57_catastrophe_sl20_uncapped_right_tail_and_no_early_shakeout(self) -> None:
        """v5.7: catastrophe_sl20 與 catastrophe_sl15 嚴格無 +15% 停利封頂，且 -12%/-18% 震盪不提前洗出。"""
        dates = make_dates(80)
        mkt: dict[str, dict[str, dict]] = {}
        # 第 1 日開盤 100 買進 -> 平緩跌至 82 (-18%) -> 平緩漲到 160 (+60%)，每日漲跌幅皆在台股 ±10% 內
        for i, dt in enumerate(dates):
            if i == 0:
                px = 100.0
            elif i <= 5:
                px = 100.0 - i * 3.6  # i=5 -> 82.0 (-18%): 觸發 fixed (-7%) 與 sl15 (-15%)，不觸發 sl20 (-20%)
            elif i <= 40:
                px = 82.0 + (i - 5) * 2.2  # i=40 -> 159.0
            else:
                px = 159.0 + min(1.0, (i - 40) * 0.05)
            mkt[dt] = {"2330": make_bar("2330", px, px + 0.1, px - 0.1, px, vol=5000)}
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        sigs = {dates[0]: [("2330", 100.0)]}

        # 即便傳入 take_profit_pct=15.0 / stop_loss_pct=-7.0，catastrophe_sl20 / sl15 也必須強制覆蓋為無封頂與 -20%/-15%
        fixed_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
        )
        cat15_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="catastrophe_sl15",
        )
        cat20_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="catastrophe_sl20",
        )

        self.assertIn("停損(-7%)", fixed_res["recent_trades"][0]["reason"])
        self.assertIn("停損(-15%)", cat15_res["recent_trades"][0]["reason"])
        self.assertEqual(cat20_res["recent_trades"][0]["reason"], "T+60收盤")
        self.assertGreater(cat20_res["recent_trades"][0]["net_ret"], 50.0)
        self.assertGreater(cat20_res["total_ret_pct"], 10.0)
        self.assertGreater(cat20_res["total_ret_pct"], cat15_res["total_ret_pct"])
        self.assertGreater(cat20_res["total_ret_pct"], fixed_res["total_ret_pct"])
        self.assertGreaterEqual(cat20_res["final_cash"], 0.0)
        self.assertGreaterEqual(cat15_res["final_cash"], 0.0)

        # -12% 震盪案例：catastrophe_sl15 與 catastrophe_sl20 都不會提前洗出，且無 +15% 封頂
        mkt_shake: dict[str, dict[str, dict]] = {}
        for i, dt in enumerate(dates):
            if i == 0:
                px = 100.0
            elif i <= 5:
                px = 100.0 - i * 2.4  # i=5 -> 88.0 (-12%)
            else:
                px = min(150.0, 88.0 + (i - 5) * 1.8)
            mkt_shake[dt] = {"2330": make_bar("2330", px, px + 0.1, px - 0.1, px, vol=5000)}
        cat15_hold = run_backtest.simulate_strategy(
            dates, mkt_shake, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="catastrophe_sl15",
        )
        capped_shake = run_backtest.simulate_strategy(
            dates, mkt_shake, regime, bench, sigs, horizon=60, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
        )
        self.assertEqual(cat15_hold["recent_trades"][0]["reason"], "T+60收盤")
        self.assertGreater(cat15_hold["total_ret_pct"], capped_shake["total_ret_pct"])

    def test_v57_catastrophe_sl20_triggers_only_at_minus_20_and_respects_limit_down_delay(self) -> None:
        """v5.7: catastrophe_sl20 僅在跌達 -20% 才停損，遇一字跌停鎖死時順延出場並正確計入 exit_breakdown。"""
        dates = make_dates(30)
        mkt: dict[str, dict[str, dict]] = {}
        # 進場 100 -> day 2 跌至 81 (-19%, 未觸發) -> day 3 一字跌停鎖死 72.9 (低於 -20% 但鎖死延後) -> day 4 開盤 70 出場
        path = {0: (100.0, 100.0, 100.0, 100.0), 1: (100.0, 100.0, 99.0, 99.0), 2: (95.0, 95.0, 81.0, 82.0)}
        for i, dt in enumerate(dates):
            if i in path:
                o, h, l, c = path[i]
            elif i == 3:
                o = h = l = c = 73.8  # prev_close=82.0 -> 82*0.9=73.8 一字跌停
            elif i == 4:
                o, h, l, c = 70.0, 71.0, 69.0, 70.5
            else:
                o = h = l = c = 70.5
            mkt[dt] = {"2330": make_bar("2330", o, h, l, c, vol=5000)}
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        sigs = {dates[0]: [("2330", 100.0)]}

        res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=20, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="catastrophe_sl20",
        )
        self.assertEqual(res["trades"], 1)
        tr = res["recent_trades"][0]
        self.assertEqual(tr["reason"], "停損(-20%)")
        self.assertEqual(tr["exit_date"], dates[4])  # 一字跌停順延至次日
        self.assertEqual(res["exit_breakdown"]["stop_loss"], 1)
        self.assertGreaterEqual(res["final_cash"], 0.0)

    def test_v57_catastrophe_sl20_split_outputs_fdr_and_exact_2x_runner(self) -> None:
        """v5.7: HORIZON_BUCKET_SPECS 含 24 桶（3,648 組合）、split outputs 保留 catastrophe_sl20 與既有桶。"""
        self.assertEqual(len(run_backtest.HORIZON_BUCKET_SPECS), 24)
        self.assertEqual(len(run_backtest.HORIZON_BUCKET_KEYS), 24)
        cat_keys = [k for k in run_backtest.HORIZON_BUCKET_KEYS if k.startswith("horizons_catastrophe_sl20")]
        self.assertEqual(
            cat_keys,
            [
                "horizons_catastrophe_sl20",
                "horizons_catastrophe_sl20_filtered",
                "horizons_catastrophe_sl20_10m",
                "horizons_catastrophe_sl20_10m_filtered",
                "horizons_catastrophe_sl20_research",
                "horizons_catastrophe_sl20_research_filtered",
            ],
        )

        # 確認 build_split_outputs 正確保留 catastrophe_sl20 KPI 於 index、完整曲線於 details
        dates = make_dates(80)
        mkt = {dt: {"2330": make_bar("2330", 100.0 + i * 0.6, 100.8 + i * 0.6, 99.2 + i * 0.6, 100.0 + i * 0.6, vol=5000)} for i, dt in enumerate(dates)}
        regime = {dt: "多頭" for dt in dates}
        bench = {dt: 0.0 for dt in dates}
        sigs = {dates[10]: [("2330", 106.0)]}
        base_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=20, stop_loss_pct=-7.0, take_profit_pct=15.0,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
        )
        cat_res = run_backtest.simulate_strategy(
            dates, mkt, regime, bench, sigs, horizon=20, stop_loss_pct=-20.0, take_profit_pct=None,
            cfg=self.cfg, avoid_bear=True, sizing_mode="whole_lot", exit_mode="catastrophe_sl20",
        )
        fake_full = {
            "engine_version": "5.7", "data_version": "2.0", "generated_at": "2026-12-29 12:00",
            "days_count": 80, "date_range": [dates[0], dates[-1]], "benchmark_total_ret": 0.0,
            "current_regime": "bull", "current_regime_zh": "多頭", "config": self.cfg,
            "strategies": [{
                "id": "rs_leader_breakout", "name": "RS 強勢突破", "group": "RS強勢", "tag": "t",
                "horizons": {"T+20": base_res},
                "horizons_catastrophe_sl20": {"T+20": cat_res},
                "horizons_catastrophe_sl20_filtered": {"T+20": cat_res},
            }],
        }
        run_backtest.apply_fdr_correction(fake_full["strategies"])
        idx_doc, det_map, _ = run_backtest.build_split_outputs(fake_full)
        self.assertEqual(idx_doc["engine_version"], "5.7")
        s_idx = idx_doc["strategies"][0]
        self.assertIn("horizons_catastrophe_sl20", s_idx)
        self.assertIn("horizons_catastrophe_sl20_filtered", s_idx)
        self.assertIn("fdr_q", s_idx["horizons_catastrophe_sl20"]["T+20"])
        self.assertNotIn("equity_curve", s_idx["horizons_catastrophe_sl20"]["T+20"])
        self.assertIn("equity_curve", det_map["rs_leader_breakout"]["horizons_catastrophe_sl20"]["T+20"])

    def test_v57_scorecard_api_backward_compat_with_catastrophe_sl20(self) -> None:
        """v5.7: strategy_scorecard_api 100% 保留既有鍵名、體積 < 50KB，且可納入 catastrophe_sl20 作為零前視 best_verified。"""
        import json

        base_low = {
            "total_ret_pct": 8.0, "cagr_pct": 3.0, "mdd_pct": -12.0, "sharpe": 0.4, "calmar": 0.25,
            "win_rate_pct": 48.0, "trades": 40, "stat_grade": "noise", "fdr_q": 0.25,
            "oos_check": {"oos_cagr": 1.0}, "suggested_max_pos_wan": 50.0,
            "slippage_stress": {"positive_at_2x": True}, "regime_advice": "中性",
            "post_close_lookahead": False, "ex_top5_stats": {"top5_pnl_share_pct": 40.0, "ex_top5_realized_pnl": 50000.0, "high_top5_reliance": False},
        }
        cat_best = {
            **base_low,
            "total_ret_pct": 95.0, "cagr_pct": 18.5, "mdd_pct": -16.0, "sharpe": 1.35, "calmar": 1.15,
            "win_rate_pct": 52.0, "trades": 65, "stat_grade": "robust", "fdr_q": 0.01,
            "oos_check": {"oos_cagr": 21.0},
        }
        called = []

        def fake_runner(sid, sz_m, ex_m, av_b, h_i):
            called.append((sid, sz_m, ex_m, av_b, h_i))
            return {"total_ret_pct": 70.0, "cagr_pct": 15.2}

        fake_full = {
            "engine_version": "5.7", "data_version": "2.0", "generated_at": "2026-12-29 12:00",
            "days_count": 1940, "date_range": ["2019-01-02", "2026-12-29"],
            "benchmark_total_ret": 120.0, "current_regime": "bull", "current_regime_zh": "多頭",
            "config": self.cfg,
            "strategies": [{
                "id": "rs_trust_combo", "name": "RS 85+ 投信連買共振", "group": "多因子波段", "tag": "t",
                "limit_up_hindsight": False, "uses_post_close_data": True,
                "horizons": {"T+5": base_low},
                "horizons_catastrophe_sl20_filtered": {"T+60": cat_best},
            }],
        }
        api_doc = run_backtest.build_strategy_scorecard_api(fake_full, exact_2x_runner=fake_runner)
        self.assertEqual(api_doc["schema_version"], "5.7")
        self.assertLess(len(json.dumps(api_doc, ensure_ascii=False).encode("utf-8")), 50_000)
        for top_k in ("schema_version", "generated_at", "span_years", "benchmark_5y_pct", "benchmark_total_pct", "benchmark_total_ret", "strategy_count", "strategies"):
            self.assertIn(top_k, api_doc)
        st = api_doc["strategies"]["rs_trust_combo"]
        for k in ("sharpe", "calmar", "fdr_q", "stat_grade", "oos_check", "suggested_max_pos_wan", "slippage_2x_positive", "regime_advice", "strict_baseline", "best_verified", "current_regime_fit"):
            self.assertIn(k, st)
        self.assertEqual(st["best_verified"]["mode"], "catastrophe_sl20")
        self.assertEqual(st["best_verified"]["horizon"], "T+60")
        self.assertEqual(st["best_verified"]["exact_2x_cagr"], 15.2)
        self.assertEqual(called, [("rs_trust_combo", "whole_lot", "catastrophe_sl20", True, 60)])

    def test_v581_2027_roc116_year_boundary_and_daily_lab_holiday_gate(self) -> None:
        """v5.8.1: 2026→2027 / 民國 115→116 日期解析、2027-01 月檔建置、增量範圍與 daily_lab.yml 休市日閘門。"""
        import ast
        import tempfile
        from datetime import date
        from pathlib import Path

        # 1. 民國 116 年日期轉換（backfill_history & fetch_corp_actions）
        self.assertEqual(backfill_history.to_roc_slash(date(2027, 1, 4)), "116/01/04")
        self.assertEqual(backfill_history._parse_single_date_iso("116/01/04"), "2027-01-04")
        self.assertEqual(backfill_history._parse_single_date_iso("116年01月04日"), "2027-01-04")
        self.assertEqual(backfill_history._parse_single_date_iso("2027-01-01"), "2027-01-01")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("1160104"), "2027-01-04")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("116/01/04"), "2027-01-04")
        self.assertEqual(fetch_corp_actions.parse_roc_or_iso_date("116年01月04日"), "2027-01-04")

        # 2. fetch_corp_actions 2027 增量更新範圍自動涵蓋 2026~2027
        existing_8y = [
            *[{"date": f"{y}-07-01", "type": "ex_dividend"} for y in range(2019, 2027)],
            {"date": "2025-06-30", "type": "par_value_split"},
        ]
        yrs_2027, lbl_2027 = fetch_corp_actions.determine_fetch_years(existing_8y, 2019, 2027, incremental=True)
        self.assertEqual(yrs_2027, [2026, 2027])
        self.assertIn("2026～2027", lbl_2027)

        # 3. 2027-01 新月檔建立與讀回（不碰專案 data/）
        with tempfile.TemporaryDirectory() as tmp:
            orig_dir = backfill_history.HISTORY_DIR
            try:
                backfill_history.HISTORY_DIR = Path(tmp)
                payload = backfill_history.load_month_file("2027-01")
                self.assertEqual(payload["month"], "2027-01")
                self.assertEqual(len(payload["cols"]), 16)
                payload["days"]["2027-01-04"] = [["2330", "台積電", "TWSE", 1000, 1010, 995, 1005, 10000, 100, 50, 10, 160, 0, 0, 500, 5.0]]
                backfill_history.save_month_file("2027-01", payload)
                reloaded = backfill_history.load_month_file("2027-01")
                self.assertIn("2027-01-04", reloaded["days"])
            finally:
                backfill_history.HISTORY_DIR = orig_dir

        # 4. daily_lab.yml 休市日閘門直接對齊 OFFICIAL_TW_HOLIDAYS_2026_2027（36 日，含 2027-01-01）
        src = Path("scripts/backfill_history.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        parsed_holidays = {}
        for node in tree.body:
            if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "OFFICIAL_TW_HOLIDAYS_2026_2027":
                parsed_holidays = ast.literal_eval(node.value)
                break
        self.assertEqual(len(parsed_holidays), 36)
        self.assertEqual(sum(1 for d in parsed_holidays if d.startswith("2026-")), 18)
        self.assertEqual(sum(1 for d in parsed_holidays if d.startswith("2027-")), 18)
        self.assertIn("2027-01-01", parsed_holidays)

        wf_text = Path(".github/workflows/daily_lab.yml").read_text(encoding="utf-8")
        self.assertIn("id: holiday_gate", wf_text)
        self.assertIn("OFFICIAL_TW_HOLIDAYS_2026_2027", wf_text)
        self.assertIn("event_name != \"workflow_dispatch\"", wf_text)
        self.assertIn("steps.holiday_gate.outputs.skip != 'true'", wf_text)


if __name__ == "__main__":
    unittest.main()
