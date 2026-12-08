#!/usr/bin/env python3
"""
軌道 A（v2.0）：寫實台股策略回測引擎 ＋ 瀏覽器自訂濾網沙盒特徵池產出
升級重點：
  - 內建 8 組經典策略（向下相容 12 欄與 16 欄歷史檔）
  - 加入大盤等權重基準曲線（Benchmark）對照，檢驗是否真有超額報酬
  - 產出月度報酬表、夏普值估算、獲利因子、平均賺賠比、MDD 與 2D 敏感度熱力圖
  - 產出最近 90 個交易日的精簡流動性股池（data/results/sandbox_pool.json），供網頁端即時自訂條件秒算回測
"""

from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
RESULTS_DIR = ROOT_DIR / "data" / "results"
OUT_FILE = RESULTS_DIR / "summary.json"
SANDBOX_FILE = RESULTS_DIR / "sandbox_pool.json"

DEFAULT_CONFIG = {
    "initial_capital": 1_000_000,
    "max_positions": 5,
    "fee_rate": 0.001425,
    "fee_discount": 0.28,
    "min_fee": 20,
    "tax_stock": 0.003,
    "tax_etf": 0.001,
    "slippage": 0.002,
    "stop_loss_pct": -7.0,
    "take_profit_pct": 15.0,
    "horizons": [1, 3, 5, 10],
}

STRATEGIES_META = [
    {
        "id": "inst_sync_breakout",
        "name": "土洋合買突破",
        "tag": "波段主流",
        "desc": "外資與投信同日淨買超且合計 > 500 張、收紅站上 20 日線、量 > 5 日均量 1.5 倍（日均量 ≥ 1,000 張）",
    },
    {
        "id": "trust_streak_start",
        "name": "投信連買初起",
        "tag": "認養波段",
        "desc": "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%（防追高）、成交量 ≥ 800 張",
    },
    {
        "id": "volume_surge_momentum",
        "name": "爆量長紅動能",
        "tag": "短線追強",
        "desc": "當日漲幅 4%～8.5%（避開已漲停）、量 ≥ 20 日均量 2.5 倍且 ≥ 2,000 張、創 20 日收盤新高、三大法人買超",
    },
    {
        "id": "foreign_pullback_buy",
        "name": "外資回頭低接",
        "tag": "均線回測",
        "desc": "多頭排列（20 日線 > 60 日線）、前 3 日曾拉回但守住 20 日線、當日收紅且外資買超 > 300 張",
    },
    {
        "id": "chip_squeeze_turn",
        "name": "籌碼集中轉強",
        "tag": "潛伏轉折",
        "desc": "近 5 日三大法人累計買超 > 1,000 張、近 5 日振幅 < 6%、當日量 > 5 日均量 1.3 倍收紅站上 5/10 日線",
    },
    {
        "id": "triple_inst_resonance",
        "name": "三法人同步起漲",
        "tag": "強勢共振",
        "desc": "外資、投信、自營商同日皆為淨買超（合計 > 800 張）、收紅站上 20 日線、成交量 ≥ 1,200 張",
    },
    {
        "id": "quiet_new_high",
        "name": "溫和量創高惜售",
        "tag": "低滑價波段",
        "desc": "收盤創近 20 日新高、量比溫和（5 日均量的 0.9～1.8 倍，避開爆量隔日沖）、三大法人淨買超 > 300 張",
    },
    {
        "id": "margin_drop_inst_buy",
        "name": "融資減法人接手",
        "tag": "籌碼換手",
        "desc": "單日融資減少 > 100 張（散戶退場）且三大法人淨買超 > 300 張、收紅且成交量 ≥ 800 張（需融資資料）",
    },
]


def load_all_history() -> tuple[list[str], dict[str, dict[str, dict[str, Any]]]]:
    market_data: dict[str, dict[str, dict[str, Any]]] = {}
    if not HISTORY_DIR.exists():
        return [], market_data

    for path in sorted(HISTORY_DIR.glob("*.json.gz")):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
            for dt, rows in (obj.get("days") or {}).items():
                day_dict: dict[str, dict[str, Any]] = {}
                for r in rows:
                    if len(r) < 12:
                        continue
                    day_dict[str(r[0])] = {
                        "name": r[1],
                        "market": r[2],
                        "o": float(r[3]),
                        "h": float(r[4]),
                        "l": float(r[5]),
                        "c": float(r[6]),
                        "vol": int(r[7]),
                        "f": int(r[8]),
                        "t": int(r[9]),
                        "d": int(r[10]),
                        "inst": int(r[11]),
                        "mb_chg": int(r[12]) if len(r) > 12 else 0,
                        "sb_chg": int(r[13]) if len(r) > 13 else 0,
                        "dt_lots": int(r[14]) if len(r) > 14 else 0,
                        "dt_ratio": float(r[15]) if len(r) > 15 else 0.0,
                    }
                market_data[dt] = day_dict
        except Exception as exc:
            print(f"[警告] 讀取 {path.name} 失敗：{exc}")

    return sorted(market_data.keys()), market_data


def build_market_regime_and_benchmark(
    dates: list[str], market_data: dict[str, dict[str, dict[str, Any]]]
) -> tuple[dict[str, str], dict[str, float]]:
    """合成全市場等權重大盤基準指數，輸出每日多空環境與累計基準報酬 (%)。"""
    regime: dict[str, str] = {}
    bench_ret: dict[str, float] = {}
    idx_series: list[float] = []
    cur_val = 100.0

    for i, dt in enumerate(dates):
        if i == 0:
            idx_series.append(cur_val)
            regime[dt] = "盤整"
            bench_ret[dt] = 0.0
            continue
        prev_day = market_data[dates[i - 1]]
        cur_day = market_data[dt]
        rets = []
        for code, bar in cur_day.items():
            pb = prev_day.get(code)
            if pb and pb["c"] > 0 and bar["vol"] >= 300:
                rets.append((bar["c"] - pb["c"]) / pb["c"])
        avg_ret = sum(rets) / len(rets) if rets else 0.0
        cur_val *= (1.0 + avg_ret)
        idx_series.append(cur_val)
        bench_ret[dt] = round(cur_val - 100.0, 2)

        if len(idx_series) >= 60:
            ma20 = sum(idx_series[-20:]) / 20.0
            ma60 = sum(idx_series[-60:]) / 60.0
            if cur_val > ma60 * 1.015 and ma20 >= ma60:
                regime[dt] = "多頭"
            elif cur_val < ma60 * 0.985 and ma20 <= ma60:
                regime[dt] = "空頭"
            else:
                regime[dt] = "盤整"
        elif len(idx_series) >= 20:
            ma20 = sum(idx_series[-20:]) / 20.0
            regime[dt] = "多頭" if cur_val > ma20 * 1.01 else ("空頭" if cur_val < ma20 * 0.99 else "盤整")
        else:
            regime[dt] = "盤整"
    return regime, bench_ret


def is_limit_up_locked(bar: dict[str, Any], prev_close: float) -> bool:
    if prev_close <= 0:
        return False
    open_pct = (bar["o"] - prev_close) / prev_close * 100.0
    return (bar["o"] == bar["h"] == bar["l"]) and (open_pct >= 9.5)


def precompute_signals_and_sandbox(
    dates: list[str], market_data: dict[str, dict[str, dict[str, Any]]]
) -> tuple[dict[str, dict[str, list[tuple[str, float]]]], list[list[Any]]]:
    signals: dict[str, dict[str, list[tuple[str, float]]]] = {
        m["id"]: defaultdict(list) for m in STRATEGIES_META
    }

    stock_series: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for d_idx, dt in enumerate(dates):
        for code, bar in market_data[dt].items():
            stock_series[code].append((d_idx, bar))

    # 沙盒池只收錄最近 90 個交易日且流動性達標（vol >= 1000 張、排除 ETF 或保留）之精簡紀錄
    sandbox_start_idx = max(20, len(dates) - 90)
    sandbox_rows: list[list[Any]] = []

    for code, seq in stock_series.items():
        n = len(seq)
        if n < 22:
            continue
        closes = [b["c"] for _, b in seq]
        highs = [b["h"] for _, b in seq]
        lows = [b["l"] for _, b in seq]
        vols = [b["vol"] for _, b in seq]
        trusts = [b["t"] for _, b in seq]
        insts = [b["inst"] for _, b in seq]

        for i in range(20, n):
            d_idx, bar = seq[i]
            dt = dates[d_idx]
            prev_c = closes[i - 1]
            if prev_c <= 0 or bar["c"] <= 0:
                continue

            pct = (bar["c"] - prev_c) / prev_c * 100.0
            ma5 = sum(closes[i - 4 : i + 1]) / 5.0
            ma10 = sum(closes[i - 9 : i + 1]) / 10.0
            ma20 = sum(closes[i - 19 : i + 1]) / 20.0
            ma60 = sum(closes[i - 59 : i + 1]) / 60.0 if i >= 59 else None
            vol5 = sum(vols[i - 4 : i + 1]) / 5.0
            vol20 = sum(vols[i - 19 : i + 1]) / 20.0
            high20_prev = max(closes[i - 20 : i])

            # 1. 土洋合買突破
            if (
                bar["f"] > 0 and bar["t"] > 0 and (bar["f"] + bar["t"]) > 500
                and bar["c"] > bar["o"] and bar["c"] > ma20
                and vol5 >= 1000 and bar["vol"] > vol5 * 1.5
            ):
                signals["inst_sync_breakout"][dt].append((code, float(bar["f"] + bar["t"])))

            # 2. 投信連買初起
            if (
                trusts[i] > 0 and trusts[i - 1] > 0 and trusts[i - 2] > 0
                and bar["c"] > ma20 and (bar["c"] - ma20) / ma20 < 0.08
                and bar["vol"] >= 800
            ):
                signals["trust_streak_start"][dt].append((code, float(trusts[i] + trusts[i - 1] + trusts[i - 2])))

            # 3. 爆量長紅動能
            if (
                4.0 <= pct <= 8.5 and bar["c"] > bar["o"]
                and bar["vol"] >= 2000 and vol20 > 0 and bar["vol"] >= vol20 * 2.5
                and bar["c"] > high20_prev and bar["inst"] > 0
            ):
                signals["volume_surge_momentum"][dt].append((code, pct * (bar["vol"] / vol20)))

            # 4. 外資回頭低接
            if ma60 is not None and ma20 > ma60:
                had_pullback = any(seq[j][1]["c"] < seq[j][1]["o"] for j in range(i - 3, i))
                held_ma20 = min(closes[i - 3 : i + 1]) >= ma20 * 0.99
                if had_pullback and held_ma20 and bar["c"] > bar["o"] and bar["f"] > 300:
                    signals["foreign_pullback_buy"][dt].append((code, float(bar["f"])))

            # 5. 籌碼集中轉強
            inst5 = sum(insts[i - 4 : i + 1])
            hi5 = max(highs[i - 5 : i])
            lo5 = min(lows[i - 5 : i])
            amp5 = (hi5 - lo5) / lo5 * 100.0 if lo5 > 0 else 99.0
            if (
                inst5 > 1000 and amp5 < 6.0 and bar["c"] > bar["o"]
                and bar["c"] > ma5 and bar["c"] > ma10
                and vol5 > 0 and bar["vol"] > vol5 * 1.3 and bar["vol"] >= 600
            ):
                signals["chip_squeeze_turn"][dt].append((code, float(inst5)))

            # 6. 三法人同步起漲
            if (
                bar["f"] > 0 and bar["t"] > 0 and bar["d"] > 0
                and bar["inst"] > 800 and bar["c"] > bar["o"]
                and bar["c"] > ma20 and bar["vol"] >= 1200
            ):
                signals["triple_inst_resonance"][dt].append((code, float(bar["inst"])))

            # 7. 溫和量創高惜售
            vol_ratio5 = (bar["vol"] / vol5) if vol5 > 0 else 0.0
            if (
                bar["c"] > high20_prev and bar["c"] > bar["o"]
                and 0.9 <= vol_ratio5 <= 1.8 and bar["vol"] >= 800
                and bar["inst"] > 300
            ):
                signals["quiet_new_high"][dt].append((code, float(bar["inst"])))

            # 8. 融資減法人接手
            if (
                bar["mb_chg"] < -100 and bar["inst"] > 300
                and bar["c"] > bar["o"] and bar["vol"] >= 800
            ):
                signals["margin_drop_inst_buy"][dt].append((code, float(bar["inst"] - bar["mb_chg"])))

            # 建置瀏覽器端自訂沙盒特徵列（僅存高流動性且具未來 T+1 價格者）
            if d_idx >= sandbox_start_idx and bar["vol"] >= 1500 and i + 1 < n and seq[i + 1][0] == d_idx + 1:
                b1 = seq[i + 1][1]
                locked = 1 if is_limit_up_locked(b1, bar["c"]) else 0
                o1 = b1["o"]
                if o1 > 0:
                    def fwd_ret(offset: int) -> float | None:
                        if i + offset < n and seq[i + offset][0] == d_idx + offset:
                            return round((seq[i + offset][1]["c"] - o1) / o1 * 100.0, 2)
                        return None

                    r1 = round((b1["c"] - o1) / o1 * 100.0, 2)
                    r3 = fwd_ret(3)
                    r5 = fwd_ret(5)
                    r10 = fwd_ret(10)
                    # [dt, code, name, pct, vol, vr5, f, t, inst, above_ma20, mb_chg, dt_ratio, locked, r1, r3, r5, r10]
                    sandbox_rows.append([
                        dt, code, bar["name"], round(pct, 2), bar["vol"], round(vol_ratio5, 2),
                        bar["f"], bar["t"], bar["inst"], 1 if bar["c"] > ma20 else 0,
                        bar["mb_chg"], bar["dt_ratio"], locked, r1, r3, r5, r10,
                    ])

    for sid in signals:
        for dt in signals[sid]:
            signals[sid][dt].sort(key=lambda x: x[1], reverse=True)
    return signals, sandbox_rows


def calc_trade_net_return(
    code: str, entry_raw: float, exit_raw: float, notional_budget: float, cfg: dict[str, Any]
) -> float:
    buy_px = entry_raw * (1.0 + cfg["slippage"])
    sell_px = exit_raw * (1.0 - cfg["slippage"])
    shares = max(1000, int(notional_budget // (buy_px * 1000)) * 1000)
    buy_amt = buy_px * shares
    sell_amt = sell_px * shares

    buy_fee = max(cfg["min_fee"], round(buy_amt * cfg["fee_rate"] * cfg["fee_discount"]))
    sell_fee = max(cfg["min_fee"], round(sell_amt * cfg["fee_rate"] * cfg["fee_discount"]))
    tax_rate = cfg["tax_etf"] if code.startswith("00") else cfg["tax_stock"]
    sell_tax = round(sell_amt * tax_rate)

    net_pnl = (sell_amt - sell_fee - sell_tax) - (buy_amt + buy_fee)
    return (net_pnl / (buy_amt + buy_fee)) * 100.0


def simulate_strategy(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    regime: dict[str, str],
    bench_ret: dict[str, float],
    day_signals: dict[str, list[tuple[str, float]]],
    horizon: int,
    stop_loss_pct: float,
    take_profit_pct: float,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    max_pos = cfg["max_positions"]
    slot_budget = cfg["initial_capital"] / max_pos

    active_positions: list[dict[str, Any]] = []
    closed_trades: list[dict[str, Any]] = []
    missed_limit_up = 0
    equity = float(cfg["initial_capital"])
    peak_equity = equity
    max_dd = 0.0
    equity_curve: list[dict[str, Any]] = []
    daily_eq_vals: list[float] = []
    monthly_pnl: dict[str, float] = defaultdict(float)

    for d_idx, dt in enumerate(dates):
        cur_day = market_data[dt]

        still_open = []
        for pos in active_positions:
            code = pos["code"]
            bar = cur_day.get(code)
            if not bar:
                still_open.append(pos)
                continue

            pos["held_days"] += 1
            entry_px = pos["entry_px"]
            low_pct = (bar["l"] - entry_px) / entry_px * 100.0
            high_pct = (bar["h"] - entry_px) / entry_px * 100.0

            exit_px = None
            reason = ""
            if low_pct <= stop_loss_pct:
                stop_target = entry_px * (1.0 + stop_loss_pct / 100.0)
                exit_px = min(bar["o"], stop_target)
                reason = f"停損({stop_loss_pct:.0f}%)"
            elif high_pct >= take_profit_pct:
                tp_target = entry_px * (1.0 + take_profit_pct / 100.0)
                exit_px = max(bar["o"], tp_target)
                reason = f"停利(+{take_profit_pct:.0f}%)"
            elif pos["held_days"] >= horizon:
                exit_px = bar["c"]
                reason = f"T+{horizon}收盤"

            if exit_px is not None:
                net_ret = calc_trade_net_return(code, entry_px, exit_px, slot_budget, cfg)
                raw_ret = (exit_px - entry_px) / entry_px * 100.0
                pnl_amt = slot_budget * (net_ret / 100.0)
                equity += pnl_amt
                monthly_pnl[dt[:7]] += (pnl_amt / cfg["initial_capital"]) * 100.0
                closed_trades.append({
                    "code": code,
                    "name": pos["name"],
                    "signal_date": pos["signal_date"],
                    "entry_date": pos["entry_date"],
                    "entry_px": round(entry_px, 2),
                    "exit_date": dt,
                    "exit_px": round(exit_px, 2),
                    "raw_ret": round(raw_ret, 2),
                    "net_ret": round(net_ret, 2),
                    "is_etf": code.startswith("00"),
                    "reason": reason,
                    "regime": pos["regime"],
                })
            else:
                still_open.append(pos)
        active_positions = still_open

        if d_idx > 0:
            prev_dt = dates[d_idx - 1]
            prev_day = market_data[prev_dt]
            held_codes = {p["code"] for p in active_positions}

            for code, _score in day_signals.get(prev_dt, []):
                if len(active_positions) >= max_pos:
                    break
                if code in held_codes:
                    continue
                bar = cur_day.get(code)
                prev_bar = prev_day.get(code)
                if not bar or not prev_bar or bar["o"] <= 0:
                    continue
                if is_limit_up_locked(bar, prev_bar["c"]):
                    missed_limit_up += 1
                    continue
                active_positions.append({
                    "code": code,
                    "name": bar["name"],
                    "signal_date": prev_dt,
                    "entry_date": dt,
                    "entry_px": bar["o"],
                    "held_days": 0,
                    "regime": regime.get(prev_dt, "盤整"),
                })
                held_codes.add(code)

        unrealized = 0.0
        for pos in active_positions:
            bar = cur_day.get(pos["code"])
            if bar and pos["entry_px"] > 0:
                unrealized += slot_budget * ((bar["c"] - pos["entry_px"]) / pos["entry_px"])
        mtm_equity = equity + unrealized
        daily_eq_vals.append(mtm_equity)
        peak_equity = max(peak_equity, mtm_equity)
        dd = (mtm_equity - peak_equity) / peak_equity * 100.0 if peak_equity > 0 else 0.0
        max_dd = min(max_dd, dd)

        equity_curve.append({
            "date": dt,
            "ret_pct": round((mtm_equity / cfg["initial_capital"] - 1.0) * 100.0, 2),
            "bench_pct": bench_ret.get(dt, 0.0),
            "dd_pct": round(dd, 2),
        })

    n_trades = len(closed_trades)
    wins = [t["net_ret"] for t in closed_trades if t["net_ret"] > 0]
    losses = [t["net_ret"] for t in closed_trades if t["net_ret"] <= 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else (9.99 if gross_profit > 0 else 0.0)
    total_ret = round((equity / cfg["initial_capital"] - 1.0) * 100.0, 2)
    win_rate = round(len(wins) / n_trades * 100.0, 1) if n_trades else 0.0
    avg_ret = round(sum(t["net_ret"] for t in closed_trades) / n_trades, 2) if n_trades else 0.0
    avg_win = round(sum(wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(losses) / len(losses), 2) if losses else 0.0

    # 估算年化夏普值（以每日權益變動計算）
    daily_rets = [
        (daily_eq_vals[i] - daily_eq_vals[i - 1]) / daily_eq_vals[i - 1]
        for i in range(1, len(daily_eq_vals))
        if daily_eq_vals[i - 1] > 0
    ]
    if len(daily_rets) >= 10:
        mean_r = sum(daily_rets) / len(daily_rets)
        var_r = sum((x - mean_r) ** 2 for x in daily_rets) / len(daily_rets)
        std_r = math.sqrt(var_r)
        sharpe = round((mean_r / std_r) * math.sqrt(252), 2) if std_r > 1e-9 else 0.0
    else:
        sharpe = 0.0

    regime_stats = {}
    for rg in ("多頭", "盤整", "空頭"):
        sub = [t["net_ret"] for t in closed_trades if t["regime"] == rg]
        regime_stats[rg] = {
            "trades": len(sub),
            "win_rate": round(sum(1 for x in sub if x > 0) / len(sub) * 100.0, 1) if sub else None,
            "avg_ret": round(sum(sub) / len(sub), 2) if sub else None,
        }

    monthly_list = [{"ym": ym, "ret_pct": round(val, 2)} for ym, val in sorted(monthly_pnl.items())]

    if len(equity_curve) > 120:
        step = max(1, len(equity_curve) // 120)
        sampled = equity_curve[::step]
        if sampled[-1]["date"] != equity_curve[-1]["date"]:
            sampled.append(equity_curve[-1])
        equity_curve = sampled

    return {
        "total_ret_pct": total_ret,
        "mdd_pct": round(max_dd, 2),
        "win_rate_pct": win_rate,
        "avg_ret_pct": avg_ret,
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        "profit_factor": profit_factor,
        "sharpe_est": sharpe,
        "trades": n_trades,
        "missed_limit_up": missed_limit_up,
        "low_sample": n_trades < 30,
        "regime_stats": regime_stats,
        "monthly_returns": monthly_list,
        "equity_curve": equity_curve,
        "recent_trades": closed_trades[-40:][::-1],
    }


def main() -> None:
    dates, market_data = load_all_history()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    if len(dates) < 25:
        out = {
            "generated_at": datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M"),
            "is_demo": False,
            "ready": False,
            "days_count": len(dates),
            "date_range": [dates[0], dates[-1]] if dates else [],
            "message": f"目前僅累積 {len(dates)} 個交易日，至少需 25 個交易日才能計算策略回測。",
            "config": DEFAULT_CONFIG,
            "strategies": [],
        }
        OUT_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(out["message"])
        return

    print(f"載入 {len(dates)} 個交易日（{dates[0]} ~ {dates[-1]}），開始計算 8 組策略寫實回測...")
    regime, bench_ret = build_market_regime_and_benchmark(dates, market_data)
    signals, sandbox_rows = precompute_signals_and_sandbox(dates, market_data)

    sl_grid = [-4.0, -7.0, -10.0, -15.0]
    h_grid = DEFAULT_CONFIG["horizons"]

    strategies_out = []
    for meta in STRATEGIES_META:
        sid = meta["id"]
        horizons_res = {}
        for h in h_grid:
            horizons_res[f"T+{h}"] = simulate_strategy(
                dates, market_data, regime, bench_ret, signals[sid],
                horizon=h,
                stop_loss_pct=DEFAULT_CONFIG["stop_loss_pct"],
                take_profit_pct=DEFAULT_CONFIG["take_profit_pct"],
                cfg=DEFAULT_CONFIG,
            )

        heatmap_rows = []
        for sl in sl_grid:
            row_vals = []
            for h in h_grid:
                if sl == DEFAULT_CONFIG["stop_loss_pct"]:
                    r = horizons_res[f"T+{h}"]
                else:
                    r = simulate_strategy(
                        dates, market_data, regime, bench_ret, signals[sid],
                        horizon=h,
                        stop_loss_pct=sl,
                        take_profit_pct=DEFAULT_CONFIG["take_profit_pct"],
                        cfg=DEFAULT_CONFIG,
                    )
                row_vals.append({"ret": r["total_ret_pct"], "mdd": r["mdd_pct"], "trades": r["trades"]})
            heatmap_rows.append({"stop_loss": sl, "cells": row_vals})

        strategies_out.append({
            **meta,
            "horizons": horizons_res,
            "heatmap": {"x_labels": [f"T+{h}" for h in h_grid], "rows": heatmap_rows},
        })

    out = {
        "generated_at": datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M"),
        "is_demo": False,
        "ready": True,
        "days_count": len(dates),
        "date_range": [dates[0], dates[-1]],
        "benchmark_total_ret": bench_ret.get(dates[-1], 0.0),
        "config": DEFAULT_CONFIG,
        "strategies": strategies_out,
    }
    OUT_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 輸出精簡沙盒股池（上限保留最新 6000 筆以維持網頁載入秒開）
    if len(sandbox_rows) > 6000:
        sandbox_rows = sandbox_rows[-6000:]
    sandbox_payload = {
        "generated_at": out["generated_at"],
        "date_range": [sandbox_rows[0][0], sandbox_rows[-1][0]] if sandbox_rows else [],
        "cols": ["dt", "code", "name", "pct", "vol", "vr5", "f", "t", "inst", "above_ma20", "mb_chg", "dt_ratio", "locked", "r1", "r3", "r5", "r10"],
        "rows": sandbox_rows,
    }
    SANDBOX_FILE.write_text(json.dumps(sandbox_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"回測完成！報表：{OUT_FILE}｜沙盒池：{len(sandbox_rows)} 筆紀錄")


if __name__ == "__main__":
    main()
