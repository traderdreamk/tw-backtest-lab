#!/usr/bin/env python3
"""
v3.7 自動化核心可信度測試套件（tests/test_backtest_engine.py）
在每次 GitHub Actions 回測前自動執行，確保底層數學與會計口徑永不回歸：
  1. P0-2 嚴格整張現金帳本（Option A）：買不起 1 張直接跳過，絕不超買可用現金或超過最大持倉上限
  2. P0-1 除權息／減資跳空結算：持股遇 <= -10.5% 隔夜跳空改以除權息前一日收盤價結算，不默默消失
  3. P0-4 一字漲停錯過進場 ＋ 一字跌停延後出場
  4. P0-3 期末 MTM 總淨值與 KPI、權益曲線、已實現＋未實現損益完全一致
  5. P1-6 軌道 B 分點評級必須同時滿足獨立交易天數 >= 30 且樣本 >= 30
  6. P1-2 歷史回補嚴格區分 API 失敗（failed）與雙交易所確認休市（holiday）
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


class TestBacktestEngineV37(unittest.TestCase):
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
        )
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["open_positions_count"], 0)
        self.assertEqual(res["skipped_unaffordable"], 1)
        self.assertEqual(res["final_cash"], 1_000_000)
        self.assertEqual(res["final_equity"], 1_000_000)
        self.assertEqual(res["total_ret_pct"], 0.0)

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
            # 100 元含 0.2% 滑價 = 100.2 元，20 萬預算最多買 1 張（1,000 股），買 2 張會超過 20 萬
            self.assertEqual(pos["shares"], 1000)

    def test_p0_1_corp_action_gap_settles_at_prev_close_instead_of_vanishing(self) -> None:
        """P0-1: 持股遇除權息隔夜跳空 -15%，應以除權息前一日收盤價結算，不默默刪除。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {"2317": make_bar("2317", 100.0, 102.0, 99.0, 100.0)},
            dates[1]: {"2317": make_bar("2317", 100.0, 106.0, 100.0, 105.0)},  # 進場價 100，收 105
            dates[2]: {"2317": make_bar("2317", 88.0, 89.0, 87.0, 88.5)},      # 跳空 -16.2% (<= -10.5%)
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
        self.assertGreater(res["final_cash"], 1_000_000)

    def test_p0_4_limit_up_missed_and_limit_down_delayed_exit(self) -> None:
        """P0-4: 一字漲停鎖死應錯過進場；持股觸發停損但遇一字跌停鎖死應延後至次日出場。"""
        dates = make_dates(5)
        market_data = {
            dates[0]: {
                "3008": make_bar("3008", 100.0, 100.0, 100.0, 100.0),
                "2454": make_bar("2454", 100.0, 100.0, 100.0, 100.0),
            },
            dates[1]: {
                # 3008 一字漲停鎖死 (+10%)
                "3008": make_bar("3008", 110.0, 110.0, 110.0, 110.0),
                # 2454 正常開盤進場 100
                "2454": make_bar("2454", 100.0, 102.0, 99.0, 100.0),
            },
            dates[2]: {
                "3008": make_bar("3008", 111.0, 112.0, 110.0, 111.0),
                # 2454 一字跌停鎖死 (-10%, o==h==l)，觸發停損但賣不掉
                "2454": make_bar("2454", 90.0, 90.0, 90.0, 90.0),
            },
            dates[3]: {
                "3008": make_bar("3008", 112.0, 113.0, 111.0, 112.0),
                # 2454 打開跌停，次日開盤 88 元停損出場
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

    def test_p0_3_mtm_accounting_parity_with_open_positions(self) -> None:
        """P0-3: 回測結束時若有未平倉部位，KPI 總報酬必須與權益曲線終點及 (已實現+未實現) 完全一致。"""
        dates = make_dates(4)
        market_data = {
            dates[0]: {"2603": make_bar("2603", 100.0, 101.0, 99.0, 100.0)},
            dates[1]: {"2603": make_bar("2603", 100.0, 105.0, 100.0, 104.0)},
            dates[2]: {"2603": make_bar("2603", 104.0, 109.0, 103.0, 108.0)},
            dates[3]: {"2603": make_bar("2603", 108.0, 112.0, 107.0, 110.0)},  # 期末未平倉，漲 10%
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
        self.assertGreater(res["unrealized_pnl_pct"], 0.0)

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
            # 情境 1：TWSE API 發生連線錯誤 -> 必為 failed，不可當休市
            with patch.object(backfill_history, "fetch_twse_quotes_with_status", return_value=({}, "error")):
                rows, status = backfill_history.collect_one_day(None, dt, with_extra=False)
                self.assertIsNone(rows)
                self.assertEqual(status, "failed")

            # 情境 2：TWSE 與 TPEx 皆回傳 HTTP 200 無交易資料 -> 確認休市 holiday
            with patch.object(backfill_history, "fetch_twse_quotes_with_status", return_value=({}, "empty")), \
                 patch.object(backfill_history, "fetch_tpex_quotes_with_status", return_value=({}, "empty")):
                rows, status = backfill_history.collect_one_day(None, dt, with_extra=False)
                self.assertIsNone(rows)
                self.assertEqual(status, "holiday")

            # 情境 3：TWSE 無資料但 TPEx 連線錯誤 -> 無法確認休市，仍歸類 failed
            with patch.object(backfill_history, "fetch_twse_quotes_with_status", return_value=({}, "empty")), \
                 patch.object(backfill_history, "fetch_tpex_quotes_with_status", return_value=({}, "error")):
                rows, status = backfill_history.collect_one_day(None, dt, with_extra=False)
                self.assertIsNone(rows)
                self.assertEqual(status, "failed")


if __name__ == "__main__":
    unittest.main()
