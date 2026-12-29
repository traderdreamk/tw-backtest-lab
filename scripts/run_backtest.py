#!/usr/bin/env python3
"""
軌道 A（v5.7 無 +15% 封頂＋寬幅災難停損 -15%/-20%＋變更面額 par_value_split 還原＋長波段 T+40/60/90＋ex_top5＋精確 2× 滑價重跑）：寫實台股策略回測引擎
v5.7 關鍵升級：
  1. 新增兩種 8 年實證寬幅災難停損模式（嚴格解除 +15% 停利封頂、take_profit_pct=None）：
     catastrophe_sl20（-20% 災難停損＋到期出場）與 catastrophe_sl15（-15% 災難停損＋到期出場）。
  2. 新增頂層可切換出場模式 catastrophe_sl20（6 桶 × 8 持有期，全站擴充為 19 × 24 × 8 = 3,648 組合），
     並將出場變體風控敏感度對照表擴充為 9 組（含 catastrophe_sl15 與 catastrophe_sl20 並列對照）。
  3. 維持 fixed / trailing / r7105 舊結構、summary_index.json < 2.0 MB raw / < 300 KB gzip 與 strategy_scorecard_api.json < 50 KB 100% 向下相容。
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import multiprocessing as mp
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ENGINE_VERSION = "5.7"
DATA_VERSION = "2.0"

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
CORP_ACTIONS_FILE = ROOT_DIR / "data" / "corp_actions.json"
RESULTS_DIR = ROOT_DIR / "data" / "results"
API_DIR = ROOT_DIR / "data" / "api"
OUT_FILE = RESULTS_DIR / "summary.json"
INDEX_FILE = RESULTS_DIR / "summary_index.json"
PORTFOLIO_FILE = RESULTS_DIR / "portfolio.json"
SANDBOX_FILE = RESULTS_DIR / "sandbox_pool.json"

HORIZON_BUCKET_SPECS: tuple[tuple[str, str, str, bool], ...] = (
    ("horizons", "whole_lot", "fixed", False),
    ("horizons_filtered", "whole_lot", "fixed", True),
    ("horizons_10m", "whole_lot_10m", "fixed", False),
    ("horizons_10m_filtered", "whole_lot_10m", "fixed", True),
    ("horizons_research", "research_equal", "fixed", False),
    ("horizons_research_filtered", "research_equal", "fixed", True),
    ("horizons_trailing", "whole_lot", "trailing", False),
    ("horizons_trailing_filtered", "whole_lot", "trailing", True),
    ("horizons_trailing_10m", "whole_lot_10m", "trailing", False),
    ("horizons_trailing_10m_filtered", "whole_lot_10m", "trailing", True),
    ("horizons_trailing_research", "research_equal", "trailing", False),
    ("horizons_trailing_research_filtered", "research_equal", "trailing", True),
    ("horizons_catastrophe_sl20", "whole_lot", "catastrophe_sl20", False),
    ("horizons_catastrophe_sl20_filtered", "whole_lot", "catastrophe_sl20", True),
    ("horizons_catastrophe_sl20_10m", "whole_lot_10m", "catastrophe_sl20", False),
    ("horizons_catastrophe_sl20_10m_filtered", "whole_lot_10m", "catastrophe_sl20", True),
    ("horizons_catastrophe_sl20_research", "research_equal", "catastrophe_sl20", False),
    ("horizons_catastrophe_sl20_research_filtered", "research_equal", "catastrophe_sl20", True),
    ("horizons_r7105", "whole_lot", "r7105", False),
    ("horizons_r7105_filtered", "whole_lot", "r7105", True),
    ("horizons_r7105_10m", "whole_lot_10m", "r7105", False),
    ("horizons_r7105_10m_filtered", "whole_lot_10m", "r7105", True),
    ("horizons_r7105_research", "research_equal", "r7105", False),
    ("horizons_r7105_research_filtered", "research_equal", "r7105", True),
)

HORIZON_BUCKET_KEYS: tuple[str, ...] = tuple(spec[0] for spec in HORIZON_BUCKET_SPECS)

REGIME_ZH_TO_EN: dict[str, str] = {"多頭": "bull", "盤整": "sideways", "空頭": "bear"}

# v5.7 精簡首頁索引 KPI（支援 19 策略 × 24 桶 × 8 持有期 = 3,648 組合維持 < 2.0 MB raw / < 300 KB gzip）
INDEX_KPI_KEYS: tuple[str, ...] = (
    "total_ret_pct", "cagr_pct", "mdd_pct", "calmar_ratio", "sharpe_est",
    "win_rate_pct", "profit_factor", "trades", "missed_limit_up", "low_sample",
    "max_underwater_days", "fdr_q", "stat_grade", "oos_cagr",
    "suggested_max_pos_wan", "slip_2x_pos", "high_top5_reliance",
)

DEFAULT_CONFIG = {
    "initial_capital": 1_000_000,
    "max_positions": 5,
    "lot_mode": "whole_lot",
    "fee_rate": 0.001425,
    "fee_discount": 0.28,
    "min_fee": 20,
    "min_fee_odd": 1,
    "min_odd_order_twd": 5000,
    "max_participation_pct": 0.03,
    "capital_10m": 10_000_000,
    "tax_stock": 0.003,
    "tax_etf": 0.001,
    "slippage": 0.002,
    "stop_loss_pct": -7.0,
    "take_profit_pct": 15.0,
    "catastrophe_sl20_pct": -20.0,
    "catastrophe_sl15_pct": -15.0,
    "min_price": 10.0,
    "min_turnover_twd": 20_000_000,
    "corp_action_gap_pct": -10.5,
    "horizons": [1, 3, 5, 10, 20, 40, 60, 90],
    "trailing_dd_pct": 10.0,
    "trailing_init_sl_pct": -8.0,
    "r7105_tp_pct": 10.0,
    "r7105_trail_dd_pct": 5.0,
    "r7105_hard_sl_pct": -7.0,
    "risk_free_rate_pct": 1.5,
    "is_end_date": "2024-12-31",
    "oos_start_date": "2025-01-01",
    "capacity_participation_pct": 0.02,
}

STRATEGIES_META = [
    # ---- 主站動能短線組（6 組，參數直接對齊 tw-stock-screener 一鍵策略與交易之路口訣） ----
    {"id": "main_first_limit", "group": "主站動能", "name": "底部放量首根漲停", "tag": "主站動能", "limit_up_hindsight": True, "uses_post_close_data": False, "desc": "對齊主站 first_limit：當日漲幅 ≥ 9.5% 且前日未漲停（首根）、前日位處近 20 日相對低檔、量 ≥ 1,000 張且量比 ≥ 1.5 倍（依成交值排序）"},
    {"id": "main_all_limit", "group": "主站動能", "name": "高人氣鎖漲停", "tag": "主站動能", "limit_up_hindsight": True, "uses_post_close_data": False, "desc": "對齊主站 all_limit：當日漲幅 ≥ 9.5% 且收盤鎖死漲停、成交值 ≥ 1 億元（依成交值排序，實測 T+1 開盤追強與一字鎖錯過率）"},
    {"id": "main_vol_attack", "group": "主站動能", "name": "放量長紅轉強", "tag": "主站動能", "uses_post_close_data": False, "desc": "對齊主站 vol_attack：當日漲幅 ≥ 4% 收實體紅 K、成交量 ≥ 1,500 張、成交值 ≥ 2 億元、量比 ≥ 1.5 倍（依量比排序）"},
    {"id": "main_jin_bao_yin", "group": "主站動能", "name": "金包銀續攻", "tag": "主站動能", "uses_post_close_data": False, "desc": "對齊主站 jin_bao_yin：前日強勢長紅（≥ 5%），當日開高洗盤收小黑但死守前日紅 K 上半部與 5 日線、量 ≥ 1,000 張（依成交值排序）"},
    {"id": "road_vol_ma5", "group": "主站動能", "name": "放量長紅破5MA", "tag": "7-10-5口訣", "uses_post_close_data": False, "desc": "對齊交易之路口訣：股價站上 5/10/20 日線多頭排列、當日放量長紅（漲幅 ≥ 4%、量 ≥ 1,500 張、量比 ≥ 1.5 倍、成交值 ≥ 1.5 億），建議搭配 7-10-5 破 5MA 模式"},
    {"id": "road_healthy_turnover", "group": "主站動能", "name": "健康換手突破", "tag": "籌碼濾網", "uses_post_close_data": True, "desc": "對齊交易之路濾網：漲幅 3.5%～9.2% 實體紅 K 站上 20 日線、量比 ≥ 1.5 倍且量 ≥ 1,500 張、三大法人買超 > 300 張且當沖比 ≤ 45%（濾除極端過熱當沖踩踏）"},
    # ---- 籌碼波段組（8 組） ----
    {"id": "inst_sync_breakout", "group": "籌碼波段", "name": "土洋合買突破", "tag": "波段主流", "uses_post_close_data": True, "desc": "外資與投信同日淨買超且合計 > 500 張、收紅站上 20 日線、量 > 5 日均量 1.5 倍（日均量 ≥ 1,000 張）"},
    {"id": "trust_streak_start", "group": "籌碼波段", "name": "投信連買初起", "tag": "認養波段", "uses_post_close_data": True, "desc": "投信連買 ≥ 3 日、收在 20 日線上且乖離率 < 8%（防追高）、成交量 ≥ 800 張"},
    {"id": "volume_surge_momentum", "group": "籌碼波段", "name": "爆量長紅動能", "tag": "短線追強", "uses_post_close_data": True, "desc": "當日漲幅 4%～8.5%（避開已漲停）、量 ≥ 20 日均量 2.5 倍且 ≥ 2,000 張、創 20 日收盤新高、三大法人買超"},
    {"id": "foreign_pullback_buy", "group": "籌碼波段", "name": "外資回頭低接", "tag": "均線回測", "uses_post_close_data": True, "desc": "多頭排列（20 日線 > 60 日線）、前 3 日曾拉回但守住 20 日線、當日收紅且外資買超 > 300 張"},
    {"id": "chip_squeeze_turn", "group": "籌碼波段", "name": "籌碼集中轉強", "tag": "潛伏轉折", "uses_post_close_data": True, "desc": "近 5 日三大法人累計買超 > 1,000 張、近 5 日振幅 < 6%、當日量 > 5 日均量 1.3 倍收紅站上 5/10 日線"},
    {"id": "triple_inst_resonance", "group": "籌碼波段", "name": "三法人同步起漲", "tag": "強勢共振", "uses_post_close_data": True, "desc": "外資、投信、自營商同日皆為淨買超（合計 > 800 張）、收紅站上 20 日線、成交量 ≥ 1,200 張"},
    {"id": "quiet_new_high", "group": "籌碼波段", "name": "溫和量創高惜售", "tag": "低滑價波段", "uses_post_close_data": True, "desc": "收盤創近 20 日新高、量比溫和（5 日均量的 0.9～1.8 倍，避開爆量隔日沖）、三大法人淨買超 > 300 張"},
    {"id": "margin_drop_inst_buy", "group": "籌碼波段", "name": "融資減法人接手", "tag": "籌碼換手", "uses_post_close_data": True, "desc": "單日融資減少 > 100 張（散戶退場）且三大法人淨買超 > 300 張、收紅且成交量 ≥ 800 張（需融資資料）"},
    # ---- RS 強勢組（2 組，v5.0 新增） ----
    {"id": "rs_leader_breakout", "group": "RS強勢", "name": "RS 90+ 領漲創高", "tag": "RS領漲", "uses_post_close_data": True, "desc": "RS 評級 ≥ 90、收紅創 20 日收盤新高、成交量 ≥ 5 日均量 1.5 倍、三大法人合計買超、有當沖資料時當沖比 < 50%（排除 ETF 與 >10.5% 異常跳空，依法人買超金額排序）"},
    {"id": "rs_pullback_inst", "group": "RS強勢", "name": "RS 85+ 強勢回檔承接", "tag": "RS回檔承接", "uses_post_close_data": True, "desc": "RS 評級 ≥ 85、前 3 日曾拉回整理且守穩 20 日線（未破月線、乖離 ≤ 8%）、當日收紅站穩 20MA 且外資＋投信合計買超（排除 ETF 與 >10.5% 異常跳空，依法人買超金額排序）"},
    # ---- 多因子波段組（3 組，v5.1～v5.3 新增） ----
    {"id": "rs_trust_combo", "group": "多因子波段", "name": "RS 85+ 投信連買共振", "tag": "多因子共振", "limit_up_hindsight": False, "uses_post_close_data": True, "desc": "對標主站 v7.8 多因子交集：RS 評級 ≥ 85、投信連 ≥ 2 日買超且當日投信買超 > 0、收紅站穩 20MA 之上（排除 00* ETF 與 |pct| > 10.5%，按投信買超金額排序）"},
    {"id": "rs_chip_clean", "group": "多因子波段", "name": "RS 85+ 乾淨籌碼動能", "tag": "乾淨籌碼", "limit_up_hindsight": False, "uses_post_close_data": True, "desc": "對標主站 v7.8 多因子交集：RS 評級 ≥ 85、三大法人合計買超、有當沖資料時當沖比 < 40%、收紅且成交量 ≥ 5 日均量（排除 00* ETF 與 |pct| > 10.5%，按法人買超金額排序）"},
    {"id": "chip_squeeze_clean", "group": "多因子波段", "name": "籌碼集中純淨版", "tag": "潛伏純淨", "limit_up_hindsight": False, "uses_post_close_data": True, "desc": "條件同籌碼集中轉強（近 5 日三大法人累計買超 > 1,000 張、近 5 日振幅 < 6%、當日量 > 5 日均量 1.3 倍且量 ≥ 600 張、收紅站上 5/10 日線），額外加上當沖比 < 35%（當沖資料缺失時優雅放行，依近 5 日法人買超金額排序；2021–2026 研究候選變體，待 8 年補滿後複驗 FDR）"},
]


def normalize_history_row(r: list[Any]) -> dict[str, Any]:
    """解析單列歷史資料，並在舊檔上市自營商 d=0 時依會計恆等式即時還原 d = inst - f - t。"""
    f_val, t_val, d_val, inst_val = int(r[8]), int(r[9]), int(r[10]), int(r[11])
    if r[2] == "TWSE" and d_val == 0 and inst_val != (f_val + t_val):
        d_val = inst_val - f_val - t_val
    return {
        "name": r[1], "market": r[2],
        "o": float(r[3]), "h": float(r[4]), "l": float(r[5]), "c": float(r[6]),
        "vol": int(r[7]), "f": f_val, "t": t_val, "d": d_val, "inst": inst_val,
        "mb_chg": int(r[12]) if len(r) > 12 else 0,
        "sb_chg": int(r[13]) if len(r) > 13 else 0,
        "dt_lots": int(r[14]) if len(r) > 14 else 0,
        "dt_ratio": float(r[15]) if len(r) > 15 else 0.0,
    }


def _choose_preferred_row(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """同日重複代號（例如轉板期間並存）優先保留成交量較大者；量相同時優先保留 TWSE。"""
    ex_vol = int(existing.get("vol", 0))
    in_vol = int(incoming.get("vol", 0))
    if in_vol > ex_vol:
        return incoming
    if in_vol == ex_vol and incoming.get("market") == "TWSE" and existing.get("market") != "TWSE":
        return incoming
    return existing


def load_all_history(history_dir: Path | None = None) -> tuple[list[str], dict[str, dict[str, dict[str, Any]]], int]:
    hdir = history_dir if history_dir is not None else HISTORY_DIR
    market_data: dict[str, dict[str, dict[str, Any]]] = {}
    extra_days = 0
    if not hdir.exists():
        return [], market_data, 0

    for path in sorted(hdir.glob("*.json.gz")):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
            for dt, rows in (obj.get("days") or {}).items():
                day_dict: dict[str, dict[str, Any]] = {}
                has_extra = False
                for r in rows:
                    if len(r) < 12:
                        continue
                    code = str(r[0])
                    row_obj = normalize_history_row(r)
                    if row_obj["mb_chg"] != 0 or row_obj["dt_ratio"] > 0:
                        has_extra = True
                    if code in day_dict:
                        day_dict[code] = _choose_preferred_row(day_dict[code], row_obj)
                    else:
                        day_dict[code] = row_obj
                market_data[dt] = day_dict
                if has_extra:
                    extra_days += 1
        except Exception as exc:
            print(f"[警告] 讀取 {path.name} 失敗：{exc}")

    return sorted(market_data.keys()), market_data, extra_days


def load_corp_actions(
    path: Path | None = None,
) -> tuple[dict[tuple[str, str], list[dict[str, Any]]], dict[str, Any]]:
    """載入官方除權息、減資恢復買賣與變更面額換發新股事件；檔案不存在時優雅降級回原 ±10.5% 護欄。"""
    if path is None or not path.exists():
        return {}, {
            "loaded": False,
            "events_count": 0,
            "effective_events": 0,
            "par_value_split_count": 0,
            "date_range": [],
        }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        events = raw.get("events") if isinstance(raw, dict) else None
        if not isinstance(events, list):
            return {}, {
                "loaded": False,
                "events_count": 0,
                "effective_events": 0,
                "par_value_split_count": 0,
                "date_range": [],
            }
    except Exception as exc:
        print(f"[警告] 讀取公司行動檔 {path} 失敗，降級回 ±10.5% 護欄：{exc}")
        return {}, {
            "loaded": False,
            "events_count": 0,
            "effective_events": 0,
            "par_value_split_count": 0,
            "date_range": [],
        }

    by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    dates_seen: list[str] = []
    effective_count = 0
    par_split_count = 0
    for ev in events:
        if not isinstance(ev, dict):
            continue
        dt = str(ev.get("date") or "").strip()
        code = str(ev.get("code") or "").strip()
        if not dt or not code:
            continue
        dates_seen.append(dt)
        if str(ev.get("type") or "") == "par_value_split":
            par_split_count += 1
        c_div = float(ev.get("cash_div") or 0.0)
        s_div = float(ev.get("stock_div") or 0.0)
        ex_r = float(ev.get("exchange_ratio") or 1.0)
        if c_div > 0 or s_div > 0 or abs(ex_r - 1.0) > 1e-6:
            by_key[(dt, code)].append(ev)
            effective_count += 1

    meta = {
        "loaded": True,
        "events_count": len(events),
        "effective_events": effective_count,
        "par_value_split_count": par_split_count,
        "date_range": [min(dates_seen), max(dates_seen)] if dates_seen else [],
    }
    return dict(by_key), meta


def _adj_px(px: float, c_div: float, denom: float, pre_c: float, ref_p: float) -> float:
    safe_denom = denom if denom > 0 else 1.0
    if px > c_div + 1e-6:
        return max(0.01, (px - c_div) / safe_denom)
    if pre_c > 0 and ref_p > 0:
        return max(0.01, px * (ref_p / pre_c))
    return max(0.01, px / safe_denom)


def apply_corp_actions_to_position(
    pos: dict[str, Any], events: list[dict[str, Any]]
) -> tuple[float, float | None, bool]:
    """
    將當日官方除權息／減資／變更面額換發新股（par_value_split）事件套用至持倉部位：
      - 現金股利／減資退還現金：依持股數計入 cash_added 並累加 pos["div_cash"]
      - 無償配股／減資換股／變更面額拆股：按比例調整 pos["shares"]，並還原 adj_entry_px、entry_atr 與 peak_px
    回傳 (cash_added, eff_ref_px, applied)
    """
    cash_added = 0.0
    eff_ref_px: float | None = None
    applied = False

    for ev in events:
        ev_type = str(ev.get("type") or "")
        pre_c = float(ev.get("pre_close") or 0.0)
        ref_p = float(ev.get("ref_price") or 0.0)

        if ev_type == "ex_dividend":
            c_div = max(0.0, float(ev.get("cash_div") or 0.0))
            s_div = max(0.0, float(ev.get("stock_div") or 0.0))
            if c_div <= 0 and s_div <= 0:
                continue
            cash_rec = pos["shares"] * c_div
            cash_added += cash_rec
            pos["div_cash"] = pos.get("div_cash", 0.0) + cash_rec
            if s_div > 0:
                pos["shares"] = max(1, int(round(pos["shares"] * (1.0 + s_div))))
            denom = 1.0 + s_div
            old_adj = pos.get("adj_entry_px", pos["entry_px"])
            pos["adj_entry_px"] = _adj_px(old_adj, c_div, denom, pre_c, ref_p)
            if pos.get("entry_atr") and pos["entry_atr"] > 0 and old_adj > 0:
                pos["entry_atr"] = pos["entry_atr"] * (pos["adj_entry_px"] / old_adj)
            pos["peak_px"] = _adj_px(pos.get("peak_px", pos["entry_px"]), c_div, denom, pre_c, ref_p)
            if ref_p > 0:
                eff_ref_px = ref_p
            applied = True

        elif ev_type in ("capital_reduction", "par_value_split"):
            c_div = 0.0 if ev_type == "par_value_split" else max(0.0, float(ev.get("cash_div") or 0.0))
            ex_r = float(ev.get("exchange_ratio") or 1.0)
            if ex_r <= 0:
                ex_r = (pre_c / ref_p) if (pre_c > 0 and ref_p > 0) else 1.0
            if abs(ex_r - 1.0) <= 1e-6 and c_div <= 0:
                continue
            cash_rec = pos["shares"] * c_div
            cash_added += cash_rec
            pos["div_cash"] = pos.get("div_cash", 0.0) + cash_rec
            pos["shares"] = max(1, int(round(pos["shares"] * ex_r)))
            old_adj = pos.get("adj_entry_px", pos["entry_px"])
            pos["adj_entry_px"] = _adj_px(old_adj, c_div, ex_r, pre_c, ref_p)
            if pos.get("entry_atr") and pos["entry_atr"] > 0 and old_adj > 0:
                pos["entry_atr"] = pos["entry_atr"] * (pos["adj_entry_px"] / old_adj)
            pos["peak_px"] = _adj_px(pos.get("peak_px", pos["entry_px"]), c_div, ex_r, pre_c, ref_p)
            if ref_p > 0:
                eff_ref_px = ref_p
            elif ev_type == "par_value_split" and pre_c > 0 and ex_r > 0:
                eff_ref_px = round(pre_c / ex_r, 4)
            applied = True

    return cash_added, eff_ref_px, applied


def build_market_regime_and_benchmark(
    dates: list[str], market_data: dict[str, dict[str, dict[str, Any]]]
) -> tuple[dict[str, str], dict[str, float], list[float]]:
    regime: dict[str, str] = {}
    bench_ret: dict[str, float] = {}
    bench_daily: list[float] = []
    idx_series: list[float] = []
    vol_series: list[float] = []
    cur_val = 100.0

    for i, dt in enumerate(dates):
        cur_day = market_data[dt]
        day_tot_vol = sum(
            bar["vol"] for code, bar in cur_day.items()
            if not code.startswith("00") and bar.get("vol", 0) > 0
        )
        vol_series.append(float(day_tot_vol))
        if i == 0:
            idx_series.append(cur_val)
            regime[dt] = "盤整"
            bench_ret[dt] = 0.0
            bench_daily.append(0.0)
            continue
        prev_day = market_data[dates[i - 1]]
        # v4.3 零前視基準：排除 00* ETF 並改用「前一日成交量 >= 300 張」過濾成分股
        rets = [
            (bar["c"] - prev_day[code]["c"]) / prev_day[code]["c"]
            for code, bar in cur_day.items()
            if not code.startswith("00")
            and code in prev_day
            and prev_day[code]["c"] > 0
            and prev_day[code]["vol"] >= 300
            and abs((bar["c"] - prev_day[code]["c"]) / prev_day[code]["c"]) <= 0.105
        ]
        avg_ret = sum(rets) / len(rets) if rets else 0.0
        cur_val *= (1.0 + avg_ret)
        idx_series.append(cur_val)
        bench_ret[dt] = round(cur_val - 100.0, 2)
        bench_daily.append(round(avg_ret * 100.0, 3))

        # v4.1 系統性急殺或流動性抽離偵測（100% 空手避險）
        shock_5d = (cur_val / idx_series[-6] - 1.0) if len(idx_series) >= 6 and idx_series[-6] > 0 else 0.0
        vol20_avg = (sum(vol_series[-20:]) / 20.0) if len(vol_series) >= 20 else 0.0
        liq_dry = vol20_avg > 0 and day_tot_vol < vol20_avg * 0.75
        systemic_shock = (avg_ret <= -0.025) or (shock_5d <= -0.05 and liq_dry)

        if systemic_shock:
            regime[dt] = "空頭"
        elif len(idx_series) >= 60:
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
    return regime, bench_ret, bench_daily


def is_limit_up_locked(bar: dict[str, Any], prev_close: float) -> bool:
    if prev_close <= 0 or bar["o"] <= 0:
        return False
    return (bar["o"] == bar["h"] == bar["l"]) and ((bar["o"] - prev_close) / prev_close * 100.0 >= 9.5)


def is_limit_down_locked(bar: dict[str, Any], prev_close: float) -> bool:
    if prev_close <= 0 or bar["o"] <= 0:
        return False
    return (bar["o"] == bar["h"] == bar["l"]) and ((bar["o"] - prev_close) / prev_close * 100.0 <= -9.5)


def is_corp_action_gap(bar: dict[str, Any], prev_close: float, threshold_pct: float = -10.5) -> bool:
    """v4.2 雙向對稱除權息／減資跳空防護：台股 ±10% 漲跌幅外之隔夜跳空（<= -10.5% 或 >= +10.5%）一律視同公司事件。"""
    if prev_close <= 0 or bar["o"] <= 0:
        return False
    gap_pct = (bar["o"] - prev_close) / prev_close * 100.0
    limit = abs(threshold_pct)
    return gap_pct <= -limit or gap_pct >= limit


def _effective_min_fee(cfg: dict[str, Any], sizing_mode: str) -> float:
    if sizing_mode == "research_equal":
        return float(cfg.get("min_fee_odd", 1))
    return float(cfg.get("min_fee", 20))


def calc_entry_cost(
    entry_raw: float, shares: int, cfg: dict[str, Any], sizing_mode: str = "whole_lot"
) -> tuple[float, float, float]:
    """回傳 (買進含滑價成交價, 手續費, 買進總投入現金)"""
    buy_px = entry_raw * (1.0 + cfg["slippage"])
    buy_amt = buy_px * shares
    min_fee = _effective_min_fee(cfg, sizing_mode)
    buy_fee = max(min_fee, round(buy_amt * cfg["fee_rate"] * cfg["fee_discount"]))
    return buy_px, float(buy_fee), buy_amt + buy_fee


def calc_exit_proceeds(
    code: str, exit_raw: float, shares: int, cfg: dict[str, Any], sizing_mode: str = "whole_lot"
) -> tuple[float, float, float, float]:
    """回傳 (賣出含滑價成交價, 手續費, 證交稅, 賣出實收淨現金)"""
    sell_px = exit_raw * (1.0 - cfg["slippage"])
    sell_amt = sell_px * shares
    min_fee = _effective_min_fee(cfg, sizing_mode)
    sell_fee = max(min_fee, round(sell_amt * cfg["fee_rate"] * cfg["fee_discount"]))
    tax_rate = cfg["tax_etf"] if code.startswith("00") else cfg["tax_stock"]
    sell_tax = round(sell_amt * tax_rate)
    return sell_px, float(sell_fee), float(sell_tax), max(0.0, sell_amt - sell_fee - sell_tax)


def size_order(
    entry_raw: float,
    budget: float,
    available_cash: float,
    cfg: dict[str, Any],
    sizing_mode: str = "whole_lot",
    daily_turnover_twd: float | None = None,
) -> tuple[int, float, bool]:
    """
    計算可買股數、總成本與是否觸及流動性上限：
      - whole_lot / whole_lot_10m：嚴格整張模式（1,000 股單位），並受當日成交額 max_participation_pct (3%) 上限約束
      - research_equal：零股等額研究模式（1 股單位、1 元低消），最低下單門檻防殘值死亡螺旋
    回傳 (shares, total_cost, impact_capped)
    """
    cap = min(budget, available_cash)
    impact_capped = False
    is_whole = sizing_mode in ("whole_lot", "whole_lot_10m")
    if is_whole and daily_turnover_twd is not None and daily_turnover_twd > 0:
        max_part = float(cfg.get("max_participation_pct", 0.03))
        liq_cap = daily_turnover_twd * max_part
        if liq_cap < cap:
            cap = liq_cap
            impact_capped = True

    if entry_raw <= 0 or cap <= 0:
        return 0, 0.0, impact_capped
    if not is_whole and cap < float(cfg.get("min_odd_order_twd", 5000)):
        return 0, 0.0, impact_capped

    buy_px = entry_raw * (1.0 + cfg["slippage"])
    if buy_px <= 0:
        return 0, 0.0, impact_capped

    unit = 1000 if is_whole else 1
    units = int(cap // (buy_px * unit))
    while units >= 1:
        shares = units * unit
        _, _, total_cost = calc_entry_cost(entry_raw, shares, cfg, sizing_mode=sizing_mode)
        if total_cost <= cap + 1e-6 and total_cost <= available_cash + 1e-6:
            return shares, total_cost, impact_capped
        units -= 1
    return 0, 0.0, impact_capped


def _betacf(a: float, b: float, x: float) -> float:
    """Lentz 連分數計算不完全 Beta 函數（純 stdlib，免 scipy）。"""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        del_v = d * c
        h *= del_v
        if abs(del_v - 1.0) < eps:
            break
    return h


def _reg_inc_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t_stat: float, df: int) -> float:
    """純 stdlib 計算雙尾 Student-t 檢定 p-value。"""
    if df < 1 or not math.isfinite(t_stat) or t_stat == 0.0:
        return 1.0
    x = df / (df + t_stat * t_stat)
    p = _reg_inc_beta(df / 2.0, 0.5, x)
    return max(0.0, min(1.0, p))


def benjamini_hochberg_fdr(p_values: list[float]) -> list[float]:
    """Benjamini-Hochberg FDR 多重檢定校正（保持右向左單調性與原始順序）。"""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(
        [(max(0.0, min(1.0, float(p))), i) for i, p in enumerate(p_values)],
        key=lambda x: x[0],
    )
    q_sorted = [1.0] * m
    prev_q = 1.0
    for rank_idx in range(m - 1, -1, -1):
        p_val = indexed[rank_idx][0]
        rank = rank_idx + 1
        q_val = min(prev_q, p_val * m / rank)
        q_val = max(0.0, min(1.0, q_val))
        q_sorted[rank_idx] = q_val
        prev_q = q_val
    out = [1.0] * m
    for rank_idx, (_, orig_idx) in enumerate(indexed):
        out[orig_idx] = q_sorted[rank_idx]
    return out


def classify_stat_grade(
    raw_p: float,
    fdr_q: float,
    oos_cagr: float | None,
    oos_avg_ret: float | None,
    t_stat: float,
    trades: int,
    oos_trades: int = 0,
) -> str:
    """v5.0 誠實統計分級：robust / pass / borderline / noise（樣本不足或負 t 值一律 noise）。"""
    if trades < 30 or t_stat <= 0:
        return "noise"
    if fdr_q < 0.05:
        oos_pos = (
            (oos_cagr is not None and oos_cagr > 0 and oos_trades > 0)
            or (oos_cagr is None and oos_avg_ret is not None and oos_avg_ret > 0)
        )
        return "robust" if oos_pos else "pass"
    if raw_p < 0.05:
        return "borderline"
    return "noise"


def summarize_regime_advice(regime_stats: dict[str, Any]) -> str:
    bull = regime_stats.get("bull") or regime_stats.get("多頭") or {}
    side = regime_stats.get("sideways") or regime_stats.get("盤整") or {}
    bear = regime_stats.get("bear") or regime_stats.get("空頭") or {}
    b_r = bull.get("avg_ret") if (bull.get("trades") or 0) > 0 else None
    s_r = side.get("avg_ret") if (side.get("trades") or 0) > 0 else None
    d_r = bear.get("avg_ret") if (bear.get("trades") or 0) > 0 else None
    b_pos = b_r is not None and b_r > 0
    s_pos = s_r is not None and s_r > 0
    d_pos = d_r is not None and d_r > 0
    if b_pos and s_pos and d_pos:
        return "多空皆宜"
    if b_pos and s_pos:
        return "多盤適用／空頭停機"
    if b_pos and d_pos:
        return "趨勢雙向／盤整觀望"
    if b_pos:
        return "多頭主攻／空頭避險"
    if s_pos:
        return "盤整偏佳"
    if d_pos:
        return "逆勢抗跌"
    return "多空均偏弱"


def _resolve_corp_action_ref(day_events: list[dict[str, Any]] | dict[str, Any] | None, prev_c: float) -> float:
    eff_ref = 0.0
    if not day_events:
        return eff_ref
    events = [day_events] if isinstance(day_events, dict) else day_events
    for ev in events:
        if not isinstance(ev, dict):
            continue
        rp = float(ev.get("ref_price") or 0.0)
        if rp > 0:
            eff_ref = rp
        else:
            ev_type = str(ev.get("type") or "")
            c_div = max(0.0, float(ev.get("cash_div") or 0.0))
            if ev_type == "ex_dividend":
                denom = 1.0 + max(0.0, float(ev.get("stock_div") or 0.0))
                if prev_c > c_div and denom > 0:
                    eff_ref = (prev_c - c_div) / denom
            elif ev_type in ("capital_reduction", "par_value_split"):
                ex_r = float(ev.get("exchange_ratio") or 1.0)
                c_eff = 0.0 if ev_type == "par_value_split" else c_div
                if prev_c > c_eff and ex_r > 0:
                    eff_ref = (prev_c - c_eff) / ex_r
    return eff_ref


def detect_unrecorded_split_warnings(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
    drop_threshold_pct: float = -40.0,
) -> list[dict[str, Any]]:
    """v5.6 跨停牌最後有效收盤價掃描：偵測未收錄之大幅折價跳空（疑似未收錄分割／變更面額或颱風順延事件）。"""
    last_valid_close: dict[str, tuple[str, int, float]] = {}
    ca_dates_by_code: dict[str, list[str]] = defaultdict(list)
    if corp_actions:
        for dt_ca, code_ca in corp_actions.keys():
            ca_dates_by_code[code_ca].append(dt_ca)
        for code_ca in ca_dates_by_code:
            ca_dates_by_code[code_ca].sort()

    warnings: list[dict[str, Any]] = []
    for d_idx, dt in enumerate(dates):
        cur_day = market_data[dt]
        for code, bar in cur_day.items():
            cur_c = float(bar.get("c") or 0.0)
            if cur_c <= 0 or code.startswith("00"):
                continue
            prev_info = last_valid_close.get(code)
            if prev_info is not None:
                prev_dt, prev_idx, prev_c = prev_info
                if prev_c > 0:
                    cur_o = float(bar.get("o") or cur_c)
                    if cur_o <= 0:
                        cur_o = cur_c
                    gap_pct = (cur_o - prev_c) / prev_c * 100.0
                    close_gap_pct = (cur_c - prev_c) / prev_c * 100.0
                    if min(gap_pct, close_gap_pct) <= drop_threshold_pct:
                        has_ca = bool(corp_actions and corp_actions.get((dt, code)))
                        if not has_ca:
                            shifted = None
                            for ca_dt in ca_dates_by_code.get(code, ()):
                                if prev_dt < ca_dt < dt:
                                    shifted = ca_dt
                            warnings.append({
                                "date": dt,
                                "prev_date": prev_dt,
                                "gap_days": d_idx - prev_idx,
                                "code": code,
                                "name": str(bar.get("name") or ""),
                                "prev_close": round(prev_c, 2),
                                "open": round(cur_o, 2),
                                "close": round(cur_c, 2),
                                "gap_pct": round(gap_pct, 2),
                                "close_gap_pct": round(close_gap_pct, 2),
                                "implied_ratio": round(prev_c / cur_o, 2) if cur_o > 0 else None,
                                "shifted_ca_date": shifted,
                            })
            last_valid_close[code] = (dt, d_idx, cur_c)
    return warnings


def precompute_rs_rating_table(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, dict[str, int]]:
    """
    v5.0 零前視每日橫截面 RS Rating (1–99) 評級引擎：
      - 排除 00* ETF，僅納入截至 T 日具 >= 61 筆歷史資料之普通股
      - 向前累乘除權息／減資還原價（未收錄公司行動之 >10.5% 跳空改採當日日內振幅防失真）
      - 權重：0.6 * r20 + 0.4 * r60，依當日橫截面平均排名百分位線性映射為整數 1~99
    """
    stock_series: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for d_idx, dt in enumerate(dates):
        for code, bar in market_data[dt].items():
            if not code.startswith("00") and bar.get("c", 0) > 0:
                stock_series[code].append((d_idx, bar))

    daily_raw: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for code, seq in stock_series.items():
        n = len(seq)
        if n < 61:
            continue
        adj_closes: list[float] = [0.0] * n
        adj_closes[0] = float(seq[0][1]["c"])
        for i in range(1, n):
            d_idx, bar = seq[i]
            dt = dates[d_idx]
            prev_c = float(seq[i - 1][1]["c"])
            cur_c = float(bar["c"])
            cur_o = float(bar.get("o") or cur_c)
            prev_adj = adj_closes[i - 1]
            if prev_c <= 0 or cur_c <= 0 or prev_adj <= 0:
                adj_closes[i] = prev_adj
                continue

            day_events = corp_actions.get((dt, code)) if corp_actions else None
            eff_ref = _resolve_corp_action_ref(day_events, prev_c)

            if eff_ref > 0:
                ratio = cur_c / eff_ref
            elif abs((cur_o - prev_c) / prev_c) > 0.105 or abs((cur_c - prev_c) / prev_c) > 0.105:
                intraday = (cur_c / cur_o) if cur_o > 0 else 1.0
                ratio = max(0.895, min(1.105, intraday))
            else:
                ratio = cur_c / prev_c

            adj_closes[i] = prev_adj * ratio
            if i >= 60:
                a20 = adj_closes[i - 20]
                a60 = adj_closes[i - 60]
                if a20 > 0 and a60 > 0:
                    r20 = adj_closes[i] / a20 - 1.0
                    r60 = adj_closes[i] / a60 - 1.0
                    daily_raw[dt].append((0.6 * r20 + 0.4 * r60, code))

    rs_table: dict[str, dict[str, int]] = {}
    for dt, items in daily_raw.items():
        m = len(items)
        if m == 0:
            continue
        if m == 1:
            rs_table[dt] = {items[0][1]: 50}
            continue
        items.sort(key=lambda x: (x[0], x[1]))
        day_map: dict[str, int] = {}
        i = 0
        while i < m:
            j = i + 1
            while j < m and abs(items[j][0] - items[i][0]) <= 1e-12:
                j += 1
            avg_rank = 0.5 * (i + j - 1)
            rating = max(1, min(99, int(round(1.0 + (avg_rank / (m - 1)) * 98.0))))
            for k in range(i, j):
                day_map[items[k][1]] = rating
            i = j
        rs_table[dt] = day_map
    return rs_table


def precompute_turnover5_table(
    dates: list[str], market_data: dict[str, dict[str, dict[str, Any]]]
) -> dict[str, dict[str, float]]:
    """v5.0 零前視預計算每日 5 日均成交金額（元），供單筆資金胃納上限估算。"""
    t5_table: dict[str, dict[str, float]] = {}
    rolling: dict[str, list[float]] = {}
    for dt in dates:
        day_map: dict[str, float] = {}
        for code, bar in market_data[dt].items():
            t_val = float(bar.get("c", 0.0)) * int(bar.get("vol", 0)) * 1000.0
            arr = rolling.get(code)
            if arr is None:
                arr = []
                rolling[code] = arr
            arr.append(t_val)
            if len(arr) > 5:
                del arr[0]
            day_map[code] = sum(arr) / len(arr)
        t5_table[dt] = day_map
    return t5_table


def precompute_atr14_table(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, dict[str, float]]:
    """
    v5.1 零前視預計算每日 14 日真實波幅（Wilder ATR14）：
      - 遇到官方除權息／減資恢復買賣日時，以 eff_ref / prev_c 同步縮放歷史 TR／ATR，避免跳空污染
      - 遇到未收錄公司行動之隔夜跳空（|open/prev_close - 1| > 10.5%），改用當日高低幅並縮放歷史序列
      - 嚴格僅依 <= dt 之歷史行情與公司事件計算，零前視偏差
    """
    stock_series: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for d_idx, dt in enumerate(dates):
        for code, bar in market_data[dt].items():
            if bar.get("c", 0) > 0:
                stock_series[code].append((d_idx, bar))

    atr_table: dict[str, dict[str, float]] = {}
    for code, seq in stock_series.items():
        if len(seq) < 14:
            continue
        prev_c = 0.0
        seed_trs: list[float] = []
        atr = 0.0
        for i, (d_idx, bar) in enumerate(seq):
            dt = dates[d_idx]
            h = float(bar.get("h") or bar["c"])
            l = float(bar.get("l") or bar["c"])
            o = float(bar.get("o") or bar["c"])
            c = float(bar["c"])
            if i == 0:
                seed_trs.append(max(0.0, h - l))
                prev_c = c
                continue

            day_events = corp_actions.get((dt, code)) if corp_actions else None
            eff_ref = _resolve_corp_action_ref(day_events, prev_c)
            if eff_ref > 0 and prev_c > 0:
                adj_mult = eff_ref / prev_c
                tr_i = max(h - l, abs(h - eff_ref), abs(l - eff_ref))
            elif prev_c > 0 and (
                (o > 0 and abs((o - prev_c) / prev_c) > 0.105)
                or abs((c - prev_c) / prev_c) > 0.105
            ):
                adj_mult = (o / prev_c) if o > 0 else (c / prev_c)
                tr_i = max(0.0, h - l)
            else:
                adj_mult = 1.0
                tr_i = max(h - l, abs(h - prev_c), abs(l - prev_c)) if prev_c > 0 else max(0.0, h - l)

            if i < 14:
                if adj_mult != 1.0:
                    seed_trs = [x * adj_mult for x in seed_trs]
                seed_trs.append(max(0.0, tr_i))
                if i == 13:
                    atr = sum(seed_trs) / 14.0
                    atr_table.setdefault(dt, {})[code] = round(atr, 4)
            else:
                if adj_mult != 1.0:
                    atr *= adj_mult
                atr = (atr * 13.0 + max(0.0, tr_i)) / 14.0
                atr_table.setdefault(dt, {})[code] = round(atr, 4)

            if c > 0:
                prev_c = c
    return atr_table


def precompute_signals_and_sandbox(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    cfg: dict[str, Any] = DEFAULT_CONFIG,
    rs_table: dict[str, dict[str, int]] | None = None,
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, dict[str, list[tuple[str, float]]]], list[list[Any]]]:
    if rs_table is None:
        rs_table = precompute_rs_rating_table(dates, market_data, corp_actions=corp_actions)
    strat_bit_map = {m["id"]: (1 << idx) for idx, m in enumerate(STRATEGIES_META)}
    signals: dict[str, dict[str, list[tuple[str, float]]]] = {
        m["id"]: defaultdict(list) for m in STRATEGIES_META
    }
    stock_series: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for d_idx, dt in enumerate(dates):
        for code, bar in market_data[dt].items():
            stock_series[code].append((d_idx, bar))

    min_price = float(cfg.get("min_price", 10.0))
    min_turnover = float(cfg.get("min_turnover_twd", 20_000_000))
    # v4.4 真 90 天沙盒視窗：扣除最後一日無 T+1 資料後，往前推 90 個完整可驗證交易日
    sandbox_start_idx = max(20, len(dates) - 91 if len(dates) > 91 else len(dates) - 90)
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

        # v5.6 全面前向還原（涵蓋除權息／減資／par_value_split，以及未收錄跨停牌大幅跳空隔離）
        adj_closes: list[float] = [0.0] * n
        adj_highs: list[float] = [0.0] * n
        adj_lows: list[float] = [0.0] * n
        eff_refs: list[float] = [0.0] * n
        adj_closes[0] = float(closes[0])
        adj_highs[0] = float(highs[0])
        adj_lows[0] = float(lows[0])
        for k in range(1, n):
            prev_ck = float(closes[k - 1])
            cur_ck = float(closes[k])
            cur_ok = float(seq[k][1].get("o") or cur_ck)
            prev_ak = adj_closes[k - 1]
            if prev_ck <= 0 or cur_ck <= 0 or prev_ak <= 0:
                adj_closes[k] = prev_ak
                adj_highs[k] = adj_highs[k - 1]
                adj_lows[k] = adj_lows[k - 1]
                continue
            dt_k = dates[seq[k][0]]
            eff_ref = _resolve_corp_action_ref(corp_actions.get((dt_k, code)), prev_ck) if corp_actions else 0.0
            eff_refs[k] = eff_ref
            if eff_ref > 0:
                adj_closes[k] = prev_ak * (cur_ck / eff_ref)
            elif (seq[k][0] - seq[k - 1][0]) >= 2 and (
                (cur_ok > 0 and abs((cur_ok - prev_ck) / prev_ck) > 0.105)
                or abs((cur_ck - prev_ck) / prev_ck) > 0.105
            ):
                intraday = (cur_ck / cur_ok) if cur_ok > 0 else 1.0
                adj_closes[k] = prev_ak * max(0.895, min(1.105, intraday))
            else:
                adj_closes[k] = prev_ak * (cur_ck / prev_ck)
            scale_k = adj_closes[k] / cur_ck if cur_ck > 0 else 1.0
            adj_highs[k] = float(highs[k]) * scale_k
            adj_lows[k] = float(lows[k]) * scale_k

        for i in range(20, n):
            d_idx, bar = seq[i]
            dt = dates[d_idx]
            prev_c = closes[i - 1]
            prev_bar = seq[i - 1][1]
            prev2_c = closes[i - 2] if i >= 2 else 0.0
            if prev_c <= 0 or bar["c"] <= 0:
                continue

            turnover_twd = bar["c"] * bar["vol"] * 1000.0
            if bar["c"] < min_price or turnover_twd < min_turnover:
                continue

            pct_denom = eff_refs[i] if eff_refs[i] > 0 else prev_c
            pct = (bar["c"] - pct_denom) / pct_denom * 100.0 if pct_denom > 0 else 0.0
            if abs(pct) > 10.5:
                continue
            prev_pct_denom = eff_refs[i - 1] if (i >= 1 and eff_refs[i - 1] > 0) else prev2_c
            prev_pct = ((prev_c - prev_pct_denom) / prev_pct_denom * 100.0) if prev_pct_denom > 0 else 0.0
            adj_c = adj_closes[i]
            adj_prev_c = adj_closes[i - 1]
            ma5 = sum(adj_closes[i - 4 : i + 1]) / 5.0
            ma10 = sum(adj_closes[i - 9 : i + 1]) / 10.0
            ma20 = sum(adj_closes[i - 19 : i + 1]) / 20.0
            ma60 = sum(adj_closes[i - 59 : i + 1]) / 60.0 if i >= 59 else None
            vol5 = sum(vols[i - 4 : i + 1]) / 5.0
            vol20 = sum(vols[i - 19 : i + 1]) / 20.0
            high20_prev = max(adj_closes[i - 20 : i])
            low20_prev = min(adj_closes[i - 20 : i])
            vol_ratio5 = (bar["vol"] / vol5) if vol5 > 0 else 0.0
            triggered_any = False
            strat_mask = 0
            rs_val = 0

            # ==== 全 19 組策略統一排除 00* ETF（避免債券 ETF 霸佔籌碼、RS 與多因子策略前 5 名） ====
            if not code.startswith("00"):
                dt_ratio_val = float(bar.get("dt_ratio", 0.0) or 0.0)
                dt_lots_val = int(bar.get("dt_lots", 0) or 0)
                has_dt_data = (dt_lots_val > 0) or (dt_ratio_val > 0.0)
                rs_val = rs_table.get(dt, {}).get(code, 0)

                # ---- 主站動能短線組（6 組） ----
                if (
                    pct >= 9.5
                    and prev_pct < 9.5
                    and bar["vol"] >= 1000
                    and vol_ratio5 >= 1.5
                    and low20_prev > 0
                    and adj_prev_c <= low20_prev * 1.25
                ):
                    signals["main_first_limit"][dt].append((code, turnover_twd))
                    strat_mask |= strat_bit_map["main_first_limit"]
                    triggered_any = True

                if pct >= 9.5 and bar["c"] >= bar["h"] * 0.995 and turnover_twd >= 100_000_000:
                    signals["main_all_limit"][dt].append((code, turnover_twd))
                    strat_mask |= strat_bit_map["main_all_limit"]
                    triggered_any = True

                if (
                    pct >= 4.0
                    and bar["c"] > bar["o"]
                    and bar["vol"] >= 1500
                    and turnover_twd >= 200_000_000
                    and vol_ratio5 >= 1.5
                ):
                    signals["main_vol_attack"][dt].append((code, vol_ratio5))
                    strat_mask |= strat_bit_map["main_vol_attack"]
                    triggered_any = True

                prev_body_mid = prev_bar["o"] + (prev_bar["c"] - prev_bar["o"]) * 0.5
                if (
                    prev_pct >= 5.0
                    and prev_bar["c"] > prev_bar["o"]
                    and bar["o"] >= prev_bar["c"] * 0.995
                    and bar["c"] < bar["o"]
                    and bar["c"] >= prev_body_mid
                    and adj_c >= ma5
                    and bar["vol"] >= 1000
                ):
                    signals["main_jin_bao_yin"][dt].append((code, turnover_twd))
                    strat_mask |= strat_bit_map["main_jin_bao_yin"]
                    triggered_any = True

                # v4.1 放量長紅破5MA（交易之路口訣：5/10/20多頭排列＋放量長紅）
                if (
                    pct >= 4.0
                    and bar["c"] > bar["o"]
                    and adj_c > ma5 > ma10 > ma20
                    and bar["vol"] >= 1500
                    and turnover_twd >= 150_000_000
                    and vol_ratio5 >= 1.5
                ):
                    signals["road_vol_ma5"][dt].append((code, vol_ratio5))
                    strat_mask |= strat_bit_map["road_vol_ma5"]
                    triggered_any = True

                # v4.1 健康換手突破（濾除過熱當沖踩踏＋三大法人實質買超）
                if (
                    3.5 <= pct <= 9.2
                    and bar["c"] > bar["o"]
                    and adj_c > ma20
                    and bar["vol"] >= 1500
                    and vol_ratio5 >= 1.5
                    and bar["inst"] > 300
                    and dt_ratio_val <= 45.0
                ):
                    signals["road_healthy_turnover"][dt].append((code, float(bar["inst"]) * bar["c"] * vol_ratio5))
                    strat_mask |= strat_bit_map["road_healthy_turnover"]
                    triggered_any = True

                # ---- 籌碼波段組（8 組，排序權重採法人買超金額 = 張數 × 收盤價） ----
                if bar["f"] > 0 and bar["t"] > 0 and (bar["f"] + bar["t"]) > 500 and bar["c"] > bar["o"] and adj_c > ma20 and vol5 >= 1000 and bar["vol"] > vol5 * 1.5:
                    signals["inst_sync_breakout"][dt].append((code, float(bar["f"] + bar["t"]) * bar["c"]))
                    strat_mask |= strat_bit_map["inst_sync_breakout"]
                    triggered_any = True

                if trusts[i] > 0 and trusts[i - 1] > 0 and trusts[i - 2] > 0 and adj_c > ma20 and (adj_c - ma20) / ma20 < 0.08 and bar["vol"] >= 800:
                    signals["trust_streak_start"][dt].append((code, float(trusts[i] + trusts[i - 1] + trusts[i - 2]) * bar["c"]))
                    strat_mask |= strat_bit_map["trust_streak_start"]
                    triggered_any = True

                if 4.0 <= pct <= 8.5 and bar["c"] > bar["o"] and bar["vol"] >= 2000 and vol20 > 0 and bar["vol"] >= vol20 * 2.5 and adj_c > high20_prev and bar["inst"] > 0:
                    signals["volume_surge_momentum"][dt].append((code, pct * (bar["vol"] / vol20)))
                    strat_mask |= strat_bit_map["volume_surge_momentum"]
                    triggered_any = True

                if ma60 is not None and ma20 > ma60:
                    had_pullback = any(seq[j][1]["c"] < seq[j][1]["o"] for j in range(i - 3, i))
                    held_ma20 = min(adj_closes[i - 3 : i + 1]) >= ma20 * 0.99
                    if had_pullback and held_ma20 and bar["c"] > bar["o"] and bar["f"] > 300:
                        signals["foreign_pullback_buy"][dt].append((code, float(bar["f"]) * bar["c"]))
                        strat_mask |= strat_bit_map["foreign_pullback_buy"]
                        triggered_any = True

                inst5 = sum(insts[i - 4 : i + 1])
                hi5 = max(adj_highs[i - 5 : i])
                lo5 = min(adj_lows[i - 5 : i])
                amp5 = (hi5 - lo5) / lo5 * 100.0 if lo5 > 0 else 99.0
                if inst5 > 1000 and amp5 < 6.0 and bar["c"] > bar["o"] and adj_c > ma5 and adj_c > ma10 and vol5 > 0 and bar["vol"] > vol5 * 1.3 and bar["vol"] >= 600:
                    signals["chip_squeeze_turn"][dt].append((code, float(inst5) * bar["c"]))
                    strat_mask |= strat_bit_map["chip_squeeze_turn"]
                    if (not has_dt_data) or dt_ratio_val < 35.0:
                        signals["chip_squeeze_clean"][dt].append((code, float(inst5) * bar["c"]))
                        strat_mask |= strat_bit_map["chip_squeeze_clean"]
                    triggered_any = True

                if bar["f"] > 0 and bar["t"] > 0 and bar["d"] > 0 and bar["inst"] > 800 and bar["c"] > bar["o"] and adj_c > ma20 and bar["vol"] >= 1200:
                    signals["triple_inst_resonance"][dt].append((code, float(bar["inst"]) * bar["c"]))
                    strat_mask |= strat_bit_map["triple_inst_resonance"]
                    triggered_any = True

                if adj_c > high20_prev and bar["c"] > bar["o"] and 0.9 <= vol_ratio5 <= 1.8 and bar["vol"] >= 800 and bar["inst"] > 300:
                    signals["quiet_new_high"][dt].append((code, float(bar["inst"]) * bar["c"]))
                    strat_mask |= strat_bit_map["quiet_new_high"]
                    triggered_any = True

                if bar["mb_chg"] < -100 and bar["inst"] > 300 and bar["c"] > bar["o"] and bar["vol"] >= 800:
                    signals["margin_drop_inst_buy"][dt].append((code, float(bar["inst"] - bar["mb_chg"]) * bar["c"]))
                    strat_mask |= strat_bit_map["margin_drop_inst_buy"]
                    triggered_any = True

                # ---- v5.0 RS 強勢組（2 組） ----
                if (
                    rs_val >= 90
                    and bar["c"] > bar["o"]
                    and adj_c > high20_prev
                    and vol5 > 0
                    and bar["vol"] >= vol5 * 1.5
                    and bar["inst"] > 0
                    and (dt_lots_val <= 0 or dt_ratio_val < 50.0)
                ):
                    signals["rs_leader_breakout"][dt].append((code, float(bar["inst"]) * bar["c"]))
                    strat_mask |= strat_bit_map["rs_leader_breakout"]
                    triggered_any = True

                had_pullback_rs = any(
                    seq[j][1]["c"] < seq[j][1]["o"] or adj_closes[j] < adj_closes[j - 1]
                    for j in range(i - 3, i)
                )
                held_ma20_rs = (
                    min(adj_closes[i - 3 : i + 1]) >= ma20 * 0.99
                    and adj_c >= ma20
                    and ma20 > 0
                    and (adj_c - ma20) / ma20 <= 0.08
                )
                if (
                    rs_val >= 85
                    and had_pullback_rs
                    and held_ma20_rs
                    and bar["c"] > bar["o"]
                    and (bar["f"] + bar["t"]) > 0
                ):
                    signals["rs_pullback_inst"][dt].append((code, float(bar["f"] + bar["t"]) * bar["c"]))
                    strat_mask |= strat_bit_map["rs_pullback_inst"]
                    triggered_any = True

                # ---- v5.1 多因子波段組（3 組，對標主站 v7.8 複選與 v5.3 長波段純淨版） ----
                if (
                    rs_val >= 85
                    and trusts[i] > 0
                    and trusts[i - 1] > 0
                    and bar["c"] > bar["o"]
                    and adj_c > ma20
                ):
                    signals["rs_trust_combo"][dt].append((code, float(bar["t"]) * bar["c"]))
                    strat_mask |= strat_bit_map["rs_trust_combo"]
                    triggered_any = True

                if (
                    rs_val >= 85
                    and bar["inst"] > 0
                    and (not has_dt_data or dt_ratio_val < 40.0)
                    and bar["c"] > bar["o"]
                    and vol5 > 0
                    and bar["vol"] >= vol5
                ):
                    signals["rs_chip_clean"][dt].append((code, float(bar["inst"]) * bar["c"]))
                    strat_mask |= strat_bit_map["rs_chip_clean"]
                    triggered_any = True

            if d_idx >= sandbox_start_idx and (bar["vol"] >= 1500 or triggered_any) and i + 1 < n and seq[i + 1][0] == d_idx + 1:
                b1 = seq[i + 1][1]
                if is_corp_action_gap(b1, bar["c"], float(cfg.get("corp_action_gap_pct", -10.5))):
                    continue
                locked = 1 if is_limit_up_locked(b1, bar["c"]) else 0
                o1 = b1["o"]
                if o1 > 0:
                    def fwd_ret(offset: int) -> float | None:
                        if i + offset < n and seq[i + offset][0] == d_idx + offset:
                            return round((seq[i + offset][1]["c"] - o1) / o1 * 100.0, 2)
                        return None
                    sandbox_rows.append([
                        dt, code, bar["name"], round(pct, 2), bar["vol"], round(vol_ratio5, 2),
                        bar["f"], bar["t"], bar["inst"], 1 if adj_c > ma20 else 0,
                        bar["mb_chg"], bar["dt_ratio"], locked,
                        round((b1["c"] - o1) / o1 * 100.0, 2), fwd_ret(3), fwd_ret(5), fwd_ret(10),
                        strat_mask, int(rs_val),
                    ])

    for sid in signals:
        for dt in signals[sid]:
            signals[sid][dt].sort(key=lambda x: x[1], reverse=True)
    return signals, sandbox_rows


def precompute_ma5_table(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, dict[str, float]]:
    """v5.6 預計算全市場每日還原 5 日均線表，同步支援官方公司行動與未收錄跨停牌跳空縮放。"""
    ma5_table: dict[str, dict[str, float]] = {}
    rolling: dict[str, list[float]] = {}
    prev_close_by_code: dict[str, float] = {}
    prev_idx_by_code: dict[str, int] = {}
    for d_idx, dt in enumerate(dates):
        day_ma5: dict[str, float] = {}
        for code, bar in market_data[dt].items():
            cur_c = float(bar.get("c") or 0.0)
            if cur_c <= 0:
                continue
            cur_o = float(bar.get("o") or cur_c)
            arr = rolling.get(code)
            if arr is None:
                arr = []
                rolling[code] = arr
            prev_c = prev_close_by_code.get(code, 0.0)
            prev_idx = prev_idx_by_code.get(code, d_idx)
            if arr and prev_c > 0:
                eff_ref = _resolve_corp_action_ref(corp_actions.get((dt, code)), prev_c) if corp_actions else 0.0
                scale = 1.0
                if eff_ref > 0:
                    scale = eff_ref / prev_c
                elif (d_idx - prev_idx) >= 2 and (
                    (cur_o > 0 and abs((cur_o - prev_c) / prev_c) > 0.105)
                    or abs((cur_c - prev_c) / prev_c) > 0.105
                ):
                    scale = (cur_o / prev_c) if cur_o > 0 else (cur_c / prev_c)
                if scale != 1.0:
                    arr[:] = [x * scale for x in arr]
            arr.append(cur_c)
            if len(arr) > 5:
                del arr[0]
            prev_close_by_code[code] = cur_c
            prev_idx_by_code[code] = d_idx
            if len(arr) == 5:
                day_ma5[code] = (arr[0] + arr[1] + arr[2] + arr[3] + arr[4]) * 0.2
        ma5_table[dt] = day_ma5
    return ma5_table


def compute_ex_top5_stats(
    closed_trades: list[dict[str, Any]], initial_capital: float = 1_000_000.0
) -> dict[str, Any]:
    """v5.3 計算剔除前 5 大獲利個股後之剩餘已實現損益與集中度警示（total_realized_pnl <= 0 時占比回傳 null）。"""
    pnl_by_code: dict[str, float] = defaultdict(float)
    name_by_code: dict[str, str] = {}
    for t in closed_trades:
        code = str(t.get("code") or "")
        if not code:
            continue
        pnl_by_code[code] += float(t.get("pnl_amt", 0.0) or 0.0)
        if t.get("name"):
            name_by_code[code] = str(t["name"])

    total_realized_pnl = sum(pnl_by_code.values())
    top5 = sorted(
        [(c, p) for c, p in pnl_by_code.items() if p > 0],
        key=lambda x: (-x[1], x[0]),
    )[:5]
    top5_pnl = sum(p for _, p in top5)
    ex_top5_realized_pnl = round(total_realized_pnl - top5_pnl)
    ex_top5_realized_pnl_pct = (
        round((total_realized_pnl - top5_pnl) / initial_capital * 100.0, 2)
        if initial_capital > 0 else 0.0
    )
    top5_pnl_share_pct = (
        round(top5_pnl / total_realized_pnl * 100.0, 1)
        if total_realized_pnl > 0 else None
    )
    high_top5_reliance = bool(top5_pnl_share_pct is not None and top5_pnl_share_pct >= 90.0)
    return {
        "top5_pnl_share_pct": top5_pnl_share_pct,
        "ex_top5_realized_pnl": ex_top5_realized_pnl,
        "ex_top5_realized_pnl_pct": ex_top5_realized_pnl_pct,
        "high_top5_reliance": high_top5_reliance,
        "top5_stocks": [[c, name_by_code.get(c, ""), round(p)] for c, p in top5],
    }


def _evaluate_exit_on_bar(
    pos: dict[str, Any],
    bar: dict[str, Any],
    prev_bar: dict[str, Any] | None,
    horizon: int,
    stop_loss_pct: float,
    take_profit_pct: float | None,
    is_entry_day: bool,
    exit_mode: str = "fixed",
    trailing_dd_pct: float = 10.0,
    trailing_init_sl_pct: float = -8.0,
    r7105_tp_pct: float = 10.0,
    r7105_trail_dd_pct: float = 5.0,
    r7105_hard_sl_pct: float = -7.0,
    ma5_val: float | None = None,
    corp_action_today: bool = False,
    eff_prev_close: float | None = None,
    eff_prev_low: float | None = None,
    atr_mult: float = 2.0,
) -> tuple[float | None, str, bool]:
    """
    評估單一持倉於當日 bar 是否觸發出場：
    回傳 (exit_px, reason, delayed_by_limit_down)。
      - 優先使用 adj_entry_px（除權息／減資還原後成本基準）判定停損與停利，消除假停損。
      - take_profit_pct=None 代表無停利天花板（v5.3 支援無 +15% 封頂長波段對照）。
      - exit_mode == "fixed"：固定停損（-7%）／固定停利（+15% 或無上限）／到期收盤
      - exit_mode == "catastrophe_sl20"：無 +15% 停利封頂＋寬幅災難停損（-20%）／到期收盤
      - exit_mode == "catastrophe_sl15"：無 +15% 停利封頂＋寬幅災難停損（-15%）／到期收盤
      - exit_mode == "trailing"：初始保護停損（-8%/-10%）＋不設上限移動停利（自波段高點回落 -10%/-15%/-20% 出場）／到期收盤
      - exit_mode == "atr_fixed"：以進場前一日 ATR14 × atr_mult 計算固定動態停損＋固定停利（+15% 或無上限）／到期收盤
      - exit_mode == "atr_trailing"：以進場前一日 ATR14 × atr_mult 自波段高點動態移動停損／到期收盤
    """
    entry_px = pos.get("adj_entry_px", pos["entry_px"])
    low_pct = (bar["l"] - entry_px) / entry_px * 100.0
    high_pct = (bar["h"] - entry_px) / entry_px * 100.0

    exit_px = None
    reason = ""

    if exit_mode == "r7105":
        # v4.1 7-10-5 節奏：硬停損 -7%、目標停利 +10%、回落 -5% 移動停利、破 5 日線／前日低點次日開盤出
        if pos.get("exit_next_open"):
            exit_px = bar["o"]
            reason = pos.get("exit_next_reason", "破5MA開盤出")
        else:
            prev_peak = pos.get("peak_px", entry_px)
            sl_px = entry_px * (1.0 + r7105_hard_sl_pct / 100.0)
            tp_px = entry_px * (1.0 + r7105_tp_pct / 100.0)
            trail_active = prev_peak > entry_px * 1.02
            trail_px = prev_peak * (1.0 - r7105_trail_dd_pct / 100.0)
            if bar["o"] <= sl_px:
                exit_px, reason = bar["o"], f"硬停損({r7105_hard_sl_pct:.0f}%)"
            elif trail_active and bar["o"] <= trail_px:
                exit_px, reason = bar["o"], f"移動停利(-{r7105_trail_dd_pct:.0f}%)"
            elif bar["o"] >= tp_px:
                exit_px, reason = bar["o"], f"目標停利(+{r7105_tp_pct:.0f}%)"
            elif bar["l"] <= sl_px:
                exit_px, reason = sl_px, f"硬停損({r7105_hard_sl_pct:.0f}%)"
            elif trail_active and bar["l"] <= trail_px:
                exit_px, reason = trail_px, f"移動停利(-{r7105_trail_dd_pct:.0f}%)"
            elif bar["h"] >= tp_px:
                exit_px, reason = tp_px, f"目標停利(+{r7105_tp_pct:.0f}%)"
            else:
                pos["peak_px"] = max(prev_peak, bar["h"])
                if pos["held_days"] >= horizon:
                    exit_px, reason = bar["c"], f"T+{horizon}收盤"
                else:
                    broke_ma5 = (not corp_action_today) and (ma5_val is not None and bar["c"] < ma5_val)
                    prev_low_cmp = eff_prev_low if eff_prev_low is not None else (prev_bar["l"] if prev_bar else None)
                    broke_prev_low = prev_low_cmp is not None and bar["c"] < prev_low_cmp
                    if broke_ma5 or broke_prev_low:
                        pos["exit_next_open"] = True
                        pos["exit_next_reason"] = "破5MA/前低"
    elif exit_mode == "trailing":
        prev_peak = pos.get("peak_px", entry_px)
        init_sl_px = entry_px * (1.0 + trailing_init_sl_pct / 100.0)
        trail_px = prev_peak * (1.0 - trailing_dd_pct / 100.0)
        effective_stop = max(init_sl_px, trail_px)
        if bar["l"] <= effective_stop:
            exit_px = effective_stop if is_entry_day else min(bar["o"], effective_stop)
            reason = f"移動停利(-{trailing_dd_pct:.0f}%)" if trail_px > init_sl_px else f"初始停損({trailing_init_sl_pct:.0f}%)"
        else:
            pos["peak_px"] = max(prev_peak, bar["h"])
            if pos["held_days"] >= horizon:
                exit_px = bar["c"]
                reason = f"T+{horizon}收盤"
    elif exit_mode == "atr_fixed":
        atr_v = pos.get("entry_atr")
        sl_px = max(0.01, entry_px - atr_mult * atr_v) if (atr_v and atr_v > 0) else entry_px * (1.0 + stop_loss_pct / 100.0)
        if bar["l"] <= sl_px:
            exit_px = sl_px if is_entry_day else min(bar["o"], sl_px)
            reason = f"ATR停損({atr_mult:.1f}x)"
        elif take_profit_pct is not None and high_pct >= take_profit_pct:
            target_tp = entry_px * (1.0 + take_profit_pct / 100.0)
            exit_px = target_tp if is_entry_day else max(bar["o"], target_tp)
            reason = f"停利(+{take_profit_pct:.0f}%)"
        elif pos["held_days"] >= horizon:
            exit_px = bar["c"]
            reason = f"T+{horizon}收盤"
    elif exit_mode == "atr_trailing":
        prev_peak = pos.get("peak_px", entry_px)
        atr_v = pos.get("entry_atr")
        stop_dist = (atr_mult * atr_v) if (atr_v and atr_v > 0) else (entry_px * abs(trailing_init_sl_pct) / 100.0)
        effective_stop = max(0.01, prev_peak - stop_dist)
        if bar["l"] <= effective_stop:
            exit_px = effective_stop if is_entry_day else min(bar["o"], effective_stop)
            reason = f"ATR移動停損({atr_mult:.1f}x)" if prev_peak > entry_px + 1e-9 else f"ATR初始停損({atr_mult:.1f}x)"
        else:
            pos["peak_px"] = max(prev_peak, bar["h"])
            if pos["held_days"] >= horizon:
                exit_px = bar["c"]
                reason = f"T+{horizon}收盤"
    else:
        if exit_mode == "catastrophe_sl20":
            eff_sl, eff_tp = -20.0, None
        elif exit_mode == "catastrophe_sl15":
            eff_sl, eff_tp = -15.0, None
        else:
            eff_sl, eff_tp = stop_loss_pct, take_profit_pct
        if low_pct <= eff_sl:
            target_sl = entry_px * (1.0 + eff_sl / 100.0)
            exit_px = target_sl if is_entry_day else min(bar["o"], target_sl)
            reason = f"停損({eff_sl:.0f}%)"
        elif eff_tp is not None and high_pct >= eff_tp:
            target_tp = entry_px * (1.0 + eff_tp / 100.0)
            exit_px = target_tp if is_entry_day else max(bar["o"], target_tp)
            reason = f"停利(+{eff_tp:.0f}%)"
        elif pos["held_days"] >= horizon:
            exit_px = bar["c"]
            reason = f"T+{horizon}收盤"

    ref_c = eff_prev_close if (eff_prev_close is not None and eff_prev_close > 0) else (prev_bar["c"] if prev_bar else 0.0)
    if exit_px is not None and ref_c > 0 and is_limit_down_locked(bar, ref_c):
        return None, "", True
    return exit_px, reason, False


def simulate_strategy(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    regime: dict[str, str],
    bench_ret: dict[str, float],
    day_signals: dict[str, list[tuple[str, float]]],
    horizon: int,
    stop_loss_pct: float,
    take_profit_pct: float | None,
    cfg: dict[str, Any],
    avoid_bear: bool = False,
    return_daily_rets: bool = False,
    sizing_mode: str = "whole_lot",
    exit_mode: str = "fixed",
    bench_daily: list[float] | None = None,
    ma5_table: dict[str, dict[str, float]] | None = None,
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
    turnover5_table: dict[str, dict[str, float]] | None = None,
    uses_post_close_data: bool = False,
    atr14_table: dict[str, dict[str, float]] | None = None,
    atr_mult: float = 2.0,
) -> dict[str, Any]:
    initial_capital = float(cfg["initial_capital"])
    max_pos = int(cfg["max_positions"])
    gap_thresh = float(cfg.get("corp_action_gap_pct", -10.5))
    trailing_dd_pct = float(cfg.get("trailing_dd_pct", 10.0))
    trailing_init_sl_pct = float(cfg.get("trailing_init_sl_pct", -8.0))
    r7105_tp_pct = float(cfg.get("r7105_tp_pct", 10.0))
    r7105_trail_dd_pct = float(cfg.get("r7105_trail_dd_pct", 5.0))
    r7105_hard_sl_pct = float(cfg.get("r7105_hard_sl_pct", -7.0))
    if exit_mode == "catastrophe_sl20":
        eff_sl_pct = float(cfg.get("catastrophe_sl20_pct", -20.0))
        eff_tp_pct: float | None = None
    elif exit_mode == "catastrophe_sl15":
        eff_sl_pct = float(cfg.get("catastrophe_sl15_pct", -15.0))
        eff_tp_pct = None
    else:
        eff_sl_pct = stop_loss_pct
        eff_tp_pct = take_profit_pct
    rf_annual_pct = float(cfg.get("risk_free_rate_pct", 1.5))
    is_end_date = str(cfg.get("is_end_date", "2024-12-31"))
    oos_start_date = str(cfg.get("oos_start_date", "2025-01-01"))
    cap_part = float(cfg.get("capacity_participation_pct", 0.02))
    is_r7105 = (exit_mode == "r7105")
    need_local_ma5 = is_r7105 and ma5_table is None
    recent_closes: dict[str, list[float]] = defaultdict(list) if need_local_ma5 else {}
    local_last_close: dict[str, float] = {}
    local_last_idx: dict[str, int] = {}

    def _find_last_valid_close(code: str, before_idx: int) -> float:
        for k in range(before_idx - 1, -1, -1):
            pb = market_data[dates[k]].get(code)
            if pb:
                pc = float(pb.get("c") or 0.0)
                if pc > 0:
                    return pc
        return 0.0

    cash = initial_capital
    realized_pnl_amt = 0.0
    total_friction_amt = 0.0
    active_positions: list[dict[str, Any]] = []
    closed_trades: list[dict[str, Any]] = []

    missed_limit_up = 0
    limit_down_delayed = 0
    skipped_unaffordable = 0
    impact_capped_count = 0
    skipped_bear = 0
    corp_action_skipped = 0
    corp_action_settled = 0
    corp_action_adjusted = 0

    peak_equity = initial_capital
    max_dd = 0.0
    cur_uw_days = 0
    max_underwater_days = 0
    total_buy_notional = 0.0
    daily_exposures: list[float] = []
    day_traded_notionals: list[float] = [0.0] * len(dates)
    entered_t5_turnovers: list[float] = []
    equity_curve: list[dict[str, Any]] = []
    daily_eq_vals: list[float] = []
    month_end_equity: dict[str, float] = {}
    cur_d_idx = 0

    def close_position(
        pos: dict[str, Any], dt: str, exit_px: float, reason: str, defer_cash: bool = False,
        sell_shares: int | None = None,
    ) -> float:
        nonlocal cash, realized_pnl_amt, total_friction_amt
        code = pos["code"]
        is_partial = sell_shares is not None and sell_shares < pos["shares"]
        sh = sell_shares if is_partial else pos["shares"]
        frac = (sh / pos["shares"]) if is_partial else 1.0
        cost_part = (pos["entry_cost"] * frac) if is_partial else pos["entry_cost"]
        div_part = (pos.get("div_cash", 0.0) * frac) if is_partial else pos.get("div_cash", 0.0)
        base_orig = pos.get("orig_notional", pos["entry_px"] * pos["shares"])
        orig_notional_part = (base_orig * frac) if is_partial else base_orig

        _, sell_fee, sell_tax, net_proceeds = calc_exit_proceeds(
            code, exit_px, sh, cfg, sizing_mode=sizing_mode
        )
        if not defer_cash:
            cash += net_proceeds
        if 0 <= cur_d_idx < len(day_traded_notionals):
            day_traded_notionals[cur_d_idx] += exit_px * sh

        pnl_amt = net_proceeds + div_part - cost_part
        raw_pnl_amt = (exit_px * sh + div_part) - orig_notional_part
        total_friction_amt += max(0.0, raw_pnl_amt - pnl_amt)
        realized_pnl_amt += pnl_amt
        net_ret = (pnl_amt / cost_part) * 100.0 if cost_part > 0 else 0.0
        raw_ret = (raw_pnl_amt / orig_notional_part) * 100.0 if orig_notional_part > 0 else 0.0

        legs = pos.setdefault("legs", [])
        legs.append({
            "exit_date": dt,
            "exit_px": round(exit_px, 2),
            "shares": sh,
            "cost": cost_part,
            "pnl_amt": pnl_amt,
            "raw_pnl_amt": raw_pnl_amt,
            "orig_notional": orig_notional_part,
            "net_ret": round(net_ret, 2),
            "raw_ret": round(raw_ret, 2),
            "reason": reason,
        })

        if is_partial:
            pos["shares"] -= sh
            pos["entry_cost"] -= cost_part
            pos["div_cash"] = pos.get("div_cash", 0.0) - div_part
            pos["orig_notional"] = base_orig - orig_notional_part
            return net_proceeds

        # v4.4 同倉分批合併統計：整筆部位（含半倉與尾倉）僅記為 1 筆部位層級交易
        tot_sh = sum(lg["shares"] for lg in legs)
        tot_cost = sum(lg["cost"] for lg in legs)
        tot_pnl = sum(lg["pnl_amt"] for lg in legs)
        tot_raw_pnl = sum(lg["raw_pnl_amt"] for lg in legs)
        tot_orig_notional = sum(lg["orig_notional"] for lg in legs)
        merged_net_ret = (tot_pnl / tot_cost) * 100.0 if tot_cost > 0 else 0.0
        merged_raw_ret = (tot_raw_pnl / tot_orig_notional) * 100.0 if tot_orig_notional > 0 else 0.0
        avg_exit_px = sum(lg["exit_px"] * lg["shares"] for lg in legs) / tot_sh if tot_sh > 0 else exit_px
        merged_reason = legs[0]["reason"] if len(legs) == 1 else f"分批50%+{legs[-1]['reason']}"

        trade_rec: dict[str, Any] = {
            "position_id": pos.get("position_id", f"{pos['entry_date']}_{code}"),
            "code": code, "name": pos["name"],
            "signal_date": pos["signal_date"], "entry_date": pos["entry_date"],
            "entry_px": round(pos["entry_px"], 2), "exit_date": legs[-1]["exit_date"],
            "exit_px": round(avg_exit_px, 2), "shares": tot_sh,
            "pnl_amt": round(tot_pnl),
            "raw_ret": round(merged_raw_ret, 2), "net_ret": round(merged_net_ret, 2),
            "is_etf": code.startswith("00"), "reason": merged_reason, "regime": pos["regime"],
        }
        if len(legs) > 1:
            trade_rec["legs"] = [
                {
                    "exit_date": lg["exit_date"],
                    "exit_px": lg["exit_px"],
                    "shares": lg["shares"],
                    "reason": lg["reason"],
                    "net_ret": lg["net_ret"],
                }
                for lg in legs
            ]
        closed_trades.append(trade_rec)
        return net_proceeds

    for d_idx, dt in enumerate(dates):
        cur_d_idx = d_idx
        cur_day = market_data[dt]
        prev_day = market_data[dates[d_idx - 1]] if d_idx > 0 else {}
        if need_local_ma5:
            for c_code, c_bar in cur_day.items():
                cur_c = float(c_bar.get("c") or 0.0)
                if cur_c <= 0:
                    continue
                cur_o = float(c_bar.get("o") or cur_c)
                arr = recent_closes[c_code]
                prev_c_l = local_last_close.get(c_code, 0.0)
                prev_i_l = local_last_idx.get(c_code, d_idx)
                if arr and prev_c_l > 0:
                    eff_r = _resolve_corp_action_ref(corp_actions.get((dt, c_code)), prev_c_l) if corp_actions else 0.0
                    scale = 1.0
                    if eff_r > 0:
                        scale = eff_r / prev_c_l
                    elif (d_idx - prev_i_l) >= 2 and (
                        (cur_o > 0 and abs((cur_o - prev_c_l) / prev_c_l) > 0.105)
                        or abs((cur_c - prev_c_l) / prev_c_l) > 0.105
                    ):
                        scale = (cur_o / prev_c_l) if cur_o > 0 else (cur_c / prev_c_l)
                    if scale != 1.0:
                        arr[:] = [x * scale for x in arr]
                arr.append(cur_c)
                if len(arr) > 5:
                    del arr[0]
                local_last_close[c_code] = cur_c
                local_last_idx[c_code] = d_idx

        # ---- 1. 處理既有持倉出場與異常事件 ----
        still_open: list[dict[str, Any]] = []
        for pos in active_positions:
            code = pos["code"]
            bar = cur_day.get(code)
            if not bar:
                still_open.append(pos)
                continue

            prev_bar = prev_day.get(code)
            day_events = corp_actions.get((dt, code)) if corp_actions else None
            applied = False
            eff_ref_px: float | None = None
            if day_events:
                cash_added, eff_ref_px, applied = apply_corp_actions_to_position(pos, day_events)
                if applied:
                    cash += cash_added
                    pos["corp_adjusted"] = True
                    corp_action_adjusted += 1

            # v5.6 跨停牌安全網：未收錄官方公司行動時，改依「最後有效交易日收盤價」判定跳空結算
            lazy_lvc: float | None = None
            has_prev_c = bool(prev_bar and prev_bar["c"] > 0)
            if not applied:
                if has_prev_c:
                    ref_last_c = prev_bar["c"]
                else:
                    lazy_lvc = _find_last_valid_close(code, d_idx)
                    ref_last_c = lazy_lvc if lazy_lvc > 0 else pos["last_px"]
                if ref_last_c > 0 and is_corp_action_gap(bar, ref_last_c, gap_thresh):
                    corp_action_settled += 1
                    close_position(pos, dt, ref_last_c, "除權息前結算")
                    continue

            if applied and eff_ref_px and eff_ref_px > 0:
                eff_prev_close = eff_ref_px
            elif has_prev_c:
                eff_prev_close = prev_bar["c"]
            else:
                if lazy_lvc is None:
                    lazy_lvc = _find_last_valid_close(code, d_idx)
                eff_prev_close = lazy_lvc if lazy_lvc > 0 else None
            if applied and eff_ref_px and eff_ref_px > 0 and prev_bar and prev_bar["c"] > 0:
                eff_prev_low = prev_bar["l"] * (eff_ref_px / prev_bar["c"])
            else:
                eff_prev_low = prev_bar["l"] if prev_bar else None

            pos["held_days"] += 1
            pos["last_px"] = bar["c"]

            # v4.1 7-10-5 次日開盤先賣一半落袋（非一字跌停時執行）
            if (
                is_r7105
                and pos["held_days"] == 1
                and not pos.get("did_split")
                and not (eff_prev_close and is_limit_down_locked(bar, eff_prev_close))
            ):
                is_whole = sizing_mode in ("whole_lot", "whole_lot_10m")
                half_sh = (pos["shares"] // 2000) * 1000 if is_whole else (pos["shares"] // 2)
                if half_sh > 0 and pos["shares"] - half_sh > 0:
                    close_position(pos, dt, bar["o"], "次日開盤分批(50%)", sell_shares=half_sh)
                    pos["did_split"] = True

            ma5_val = None
            if is_r7105:
                if ma5_table is not None:
                    ma5_val = ma5_table.get(dt, {}).get(code)
                elif len(recent_closes.get(code, [])) >= 5:
                    ma5_val = sum(recent_closes[code]) / 5.0

            exit_px, reason, delayed = _evaluate_exit_on_bar(
                pos, bar, prev_bar, horizon, eff_sl_pct, eff_tp_pct,
                is_entry_day=False, exit_mode=exit_mode,
                trailing_dd_pct=trailing_dd_pct, trailing_init_sl_pct=trailing_init_sl_pct,
                r7105_tp_pct=r7105_tp_pct, r7105_trail_dd_pct=r7105_trail_dd_pct,
                r7105_hard_sl_pct=r7105_hard_sl_pct, ma5_val=ma5_val,
                corp_action_today=applied, eff_prev_close=eff_prev_close, eff_prev_low=eff_prev_low,
                atr_mult=atr_mult,
            )
            if delayed:
                limit_down_delayed += 1
                still_open.append(pos)
            elif exit_px is not None:
                close_position(pos, dt, exit_px, reason)
            else:
                still_open.append(pos)
        active_positions = still_open

        # ---- 2. 處理新訊號進場（一般模式 T+1 開盤；7-10-5 模式於發動日 T 收盤確認切入、排除一字鎖） ----
        if is_r7105:
            held_codes = {p["code"] for p in active_positions}
            used_slots = len(active_positions)
            close_pos_val = sum(
                p["shares"] * (cur_day[p["code"]]["c"] if p["code"] in cur_day else p["last_px"])
                for p in active_positions
            )
            cur_eq_now = cash + close_pos_val
            # v4.2 固定基準本金上限（單利不滾雪球）：獲利落袋不無限放大單筆部位，虧損仍隨淨值縮倉保護
            slot_budget = max(0.0, min(cur_eq_now, initial_capital) / max_pos)

            if avoid_bear and regime.get(dt) == "空頭":
                skipped_bear += len(day_signals.get(dt, []))
            else:
                for code, _score in day_signals.get(dt, []):
                    if used_slots >= max_pos:
                        break
                    if code in held_codes:
                        continue
                    bar = cur_day.get(code)
                    prev_bar = prev_day.get(code)
                    if not bar or bar["c"] <= 0:
                        continue
                    base_ref_c = (
                        prev_bar["c"]
                        if (prev_bar and prev_bar["c"] > 0)
                        else _find_last_valid_close(code, d_idx)
                    )
                    if base_ref_c <= 0:
                        continue
                    ent_events = corp_actions.get((dt, code)) if corp_actions else None
                    ent_eff = _resolve_corp_action_ref(ent_events, base_ref_c) if ent_events else 0.0
                    ent_ref_c = ent_eff if ent_eff > 0 else base_ref_c
                    if is_limit_up_locked(bar, ent_ref_c) or (
                        ent_ref_c > 0 and bar["o"] >= ent_ref_c * 1.095 and bar["o"] == bar["l"]
                    ):
                        missed_limit_up += 1
                        continue
                    if is_corp_action_gap(bar, ent_ref_c, gap_thresh):
                        corp_action_skipped += 1
                        continue
                    if not prev_bar:
                        continue

                    day_turnover = bar["vol"] * 1000.0 * bar["c"]
                    shares, entry_cost, capped = size_order(
                        bar["c"], slot_budget, cash, cfg,
                        sizing_mode=sizing_mode, daily_turnover_twd=day_turnover,
                    )
                    min_sh = 1000 if sizing_mode in ("whole_lot", "whole_lot_10m") else 1
                    if shares < min_sh or entry_cost <= 0 or entry_cost > cash + 1e-6:
                        skipped_unaffordable += 1
                        continue
                    if capped:
                        impact_capped_count += 1

                    cash -= entry_cost
                    total_buy_notional += entry_cost
                    day_traded_notionals[d_idx] += bar["c"] * shares
                    t5_val = turnover5_table.get(dt, {}).get(code) if turnover5_table else None
                    entered_t5_turnovers.append(t5_val if (t5_val and t5_val > 0) else day_turnover)
                    used_slots += 1
                    held_codes.add(code)
                    active_positions.append({
                        "position_id": f"{dt}_{code}",
                        "code": code, "name": bar["name"],
                        "signal_date": dt, "entry_date": dt,
                        "entry_px": bar["c"], "adj_entry_px": bar["c"],
                        "orig_notional": bar["c"] * shares, "div_cash": 0.0,
                        "last_px": bar["c"], "peak_px": bar["c"],
                        "shares": shares, "entry_cost": entry_cost,
                        "held_days": 0, "regime": regime.get(dt, "盤整"),
                        "did_split": False, "exit_next_open": False,
                        "legs": [], "corp_adjusted": False,
                    })
        elif d_idx > 0:
            prev_dt = dates[d_idx - 1]
            held_codes = {p["code"] for p in active_positions}
            used_slots = len(active_positions)
            same_day_closed_proceeds = 0.0

            # v3.9 動態淨值等權重：以開盤前可用現金＋既有持倉開盤市值計算每檔預算（零未來函數）
            open_pos_val = sum(
                p["shares"] * (cur_day[p["code"]]["o"] if p["code"] in cur_day and cur_day[p["code"]]["o"] > 0 else p["last_px"])
                for p in active_positions
            )
            cur_open_equity = cash + open_pos_val
            slot_budget = max(0.0, cur_open_equity / max_pos)

            if avoid_bear and regime.get(prev_dt) == "空頭":
                skipped_bear += len(day_signals.get(prev_dt, []))
            else:
                for code, _score in day_signals.get(prev_dt, []):
                    if used_slots >= max_pos:
                        break
                    if code in held_codes:
                        continue
                    bar = cur_day.get(code)
                    prev_bar = prev_day.get(code)
                    if not bar or not prev_bar or bar["o"] <= 0:
                        continue
                    base_ref_c = prev_bar["c"] if prev_bar["c"] > 0 else _find_last_valid_close(code, d_idx)
                    ent_events = corp_actions.get((dt, code)) if corp_actions else None
                    ent_eff = _resolve_corp_action_ref(ent_events, base_ref_c) if ent_events else 0.0
                    ent_ref_c = ent_eff if ent_eff > 0 else base_ref_c
                    if is_limit_up_locked(bar, ent_ref_c):
                        missed_limit_up += 1
                        continue
                    if is_corp_action_gap(bar, ent_ref_c, gap_thresh):
                        corp_action_skipped += 1
                        continue

                    # v4.3 消除 T+1 開盤參與率上限之當日成交量前視，改採前一日收盤成交額
                    prev_turnover = prev_bar["vol"] * 1000.0 * prev_bar["c"]
                    day_turnover = prev_turnover if prev_turnover > 0 else (bar["vol"] * 1000.0 * bar["o"])
                    shares, entry_cost, capped = size_order(
                        bar["o"], slot_budget, cash, cfg,
                        sizing_mode=sizing_mode, daily_turnover_twd=day_turnover,
                    )
                    min_sh = 1000 if sizing_mode in ("whole_lot", "whole_lot_10m") else 1
                    if shares < min_sh or entry_cost <= 0 or entry_cost > cash + 1e-6:
                        skipped_unaffordable += 1
                        continue
                    if capped:
                        impact_capped_count += 1

                    cash -= entry_cost
                    total_buy_notional += entry_cost
                    day_traded_notionals[d_idx] += bar["o"] * shares
                    t5_val = turnover5_table.get(prev_dt, {}).get(code) if turnover5_table else None
                    entered_t5_turnovers.append(t5_val if (t5_val and t5_val > 0) else day_turnover)
                    used_slots += 1
                    held_codes.add(code)
                    raw_atr = atr14_table.get(prev_dt, {}).get(code) if atr14_table else None
                    if raw_atr and raw_atr > 0 and ent_events and prev_bar["c"] > 0 and ent_ref_c > 0:
                        raw_atr = raw_atr * (ent_ref_c / prev_bar["c"])
                    new_pos = {
                        "position_id": f"{dt}_{code}",
                        "code": code, "name": bar["name"],
                        "signal_date": prev_dt, "entry_date": dt,
                        "entry_px": bar["o"], "adj_entry_px": bar["o"],
                        "entry_atr": raw_atr,
                        "orig_notional": bar["o"] * shares, "div_cash": 0.0,
                        "last_px": bar["c"], "peak_px": bar["o"],
                        "shares": shares, "entry_cost": entry_cost,
                        "held_days": 1, "regime": regime.get(prev_dt, "盤整"),
                        "legs": [], "corp_adjusted": False,
                    }
                    # 進場當日盤中即時檢查停損／停利／T+1 到期（賣出所得延後至當日收盤入帳，避免同日重複動用資金）
                    exit_px, reason, delayed = _evaluate_exit_on_bar(
                        new_pos, bar, prev_bar, horizon, eff_sl_pct, eff_tp_pct,
                        is_entry_day=True, exit_mode=exit_mode,
                        trailing_dd_pct=trailing_dd_pct, trailing_init_sl_pct=trailing_init_sl_pct,
                        eff_prev_close=ent_ref_c, atr_mult=atr_mult,
                    )
                    if delayed:
                        limit_down_delayed += 1
                        active_positions.append(new_pos)
                    elif exit_px is not None:
                        same_day_closed_proceeds += close_position(
                            new_pos, dt, exit_px, reason, defer_cash=True
                        )
                    else:
                        active_positions.append(new_pos)

            cash += same_day_closed_proceeds

        # ---- 3. 每日收盤以 MTM 總帳戶淨值結算 ----
        open_market_value = sum(pos["shares"] * pos["last_px"] for pos in active_positions)
        mtm_equity = cash + open_market_value
        daily_eq_vals.append(mtm_equity)
        month_end_equity[dt[:7]] = mtm_equity
        daily_exposures.append(
            min(100.0, max(0.0, (open_market_value / mtm_equity * 100.0) if mtm_equity > 0 else 0.0))
        )

        if mtm_equity >= peak_equity - 1e-9:
            peak_equity = max(peak_equity, mtm_equity)
            cur_uw_days = 0
        else:
            cur_uw_days += 1
            if cur_uw_days > max_underwater_days:
                max_underwater_days = cur_uw_days
        dd = (mtm_equity - peak_equity) / peak_equity * 100.0 if peak_equity > 0 else 0.0
        max_dd = min(max_dd, dd)

        equity_curve.append({
            "date": dt,
            "ret_pct": round((mtm_equity / initial_capital - 1.0) * 100.0, 2),
            "bench_pct": bench_ret.get(dt, 0.0),
            "dd_pct": round(dd, 2),
        })

    # ---- 4. 統一 MTM 淨值口徑計算全套指標 ----
    final_mtm_equity = daily_eq_vals[-1] if daily_eq_vals else initial_capital
    unrealized_amt = sum(pos["shares"] * pos["last_px"] + pos.get("div_cash", 0.0) - pos["entry_cost"] for pos in active_positions)
    total_ret = round((final_mtm_equity / initial_capital - 1.0) * 100.0, 2)
    realized_pnl_pct = round((realized_pnl_amt / initial_capital) * 100.0, 2)
    unrealized_pnl_pct = round((unrealized_amt / initial_capital) * 100.0, 2)
    est_friction_drag_pct = round((total_friction_amt / initial_capital) * 100.0, 2)

    open_positions_out = [
        {
            "code": pos["code"],
            "name": pos["name"],
            "entry_date": pos["entry_date"],
            "entry_px": round(pos["entry_px"], 2),
            "last_px": round(pos["last_px"], 2),
            "shares": pos["shares"],
            "held_days": pos["held_days"],
            "unrealized_pct": round(((pos["shares"] * pos["last_px"] + pos.get("div_cash", 0.0) - pos["entry_cost"]) / pos["entry_cost"]) * 100.0, 2),
            "regime": pos["regime"],
        }
        for pos in active_positions
    ]

    n_trades = len(closed_trades)
    wins = [t["net_ret"] for t in closed_trades if t["net_ret"] > 0]
    losses = [t["net_ret"] for t in closed_trades if t["net_ret"] <= 0]
    gross_profit, gross_loss = sum(wins), abs(sum(losses))
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else (9.99 if gross_profit > 0 else 0.0)
    win_rate = round(len(wins) / n_trades * 100.0, 1) if n_trades else 0.0
    avg_ret = round(sum(t["net_ret"] for t in closed_trades) / n_trades, 2) if n_trades else 0.0
    raw_avg_ret = round(sum(t["raw_ret"] for t in closed_trades) / n_trades, 2) if n_trades else 0.0
    avg_win = round(sum(wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(losses) / len(losses), 2) if losses else 0.0
    expectancy_pct = avg_ret

    n_days = max(len(dates), 1)
    eq_ratio = max(final_mtm_equity / initial_capital, 0.01)
    cagr_pct = round((eq_ratio ** (252.0 / n_days) - 1.0) * 100.0, 2)
    calmar_ratio = round(cagr_pct / abs(max_dd), 2) if max_dd < -0.1 else (9.99 if cagr_pct > 0 else 0.0)

    max_losing_streak = 0
    cur_streak = 0
    for t in closed_trades:
        if t["net_ret"] <= 0:
            cur_streak += 1
            max_losing_streak = max(max_losing_streak, cur_streak)
        else:
            cur_streak = 0

    if n_trades >= 10 and avg_win > 0 and avg_loss < 0:
        p = len(wins) / n_trades
        b = avg_win / abs(avg_loss)
        full_kelly = p - (1.0 - p) / b
        half_kelly_pct = round(max(0.0, min(50.0, full_kelly * 50.0)), 1)
    else:
        half_kelly_pct = 0.0

    daily_rets_pct = [0.0]
    for i in range(1, len(daily_eq_vals)):
        prev_e = daily_eq_vals[i - 1]
        daily_rets_pct.append(round((daily_eq_vals[i] - prev_e) / prev_e * 100.0, 3) if prev_e > 0 else 0.0)

    # v5.0 年化夏普值 (Rf=1.5%) 與索提諾比率
    rf_daily_pct = rf_annual_pct / 252.0
    if len(daily_rets_pct) >= 10:
        ex_rf = [r - rf_daily_pct for r in daily_rets_pct]
        mean_ex = sum(ex_rf) / len(ex_rf)
        var_ex = sum((x - mean_ex) ** 2 for x in ex_rf) / (len(ex_rf) - 1)
        std_ex = math.sqrt(var_ex) if var_ex > 0 else 0.0
        sharpe = round((mean_ex / std_ex) * math.sqrt(252.0), 2) if std_ex > 1e-9 else 0.0
        dd_var = sum(min(0.0, x) ** 2 for x in ex_rf) / len(ex_rf)
        dd_std = math.sqrt(dd_var) if dd_var > 0 else 0.0
        if dd_std > 1e-9:
            sortino = round((mean_ex / dd_std) * math.sqrt(252.0), 2)
        else:
            sortino = 9.99 if mean_ex > 0 else 0.0
    else:
        sharpe = 0.0
        sortino = 0.0

    exposure_pct = round(sum(daily_exposures) / len(daily_exposures), 1) if daily_exposures else 0.0
    avg_eq_val = (sum(daily_eq_vals) / len(daily_eq_vals)) if daily_eq_vals else initial_capital
    annual_turnover = round((total_buy_notional / avg_eq_val) * (252.0 / n_days), 1) if avg_eq_val > 0 else 0.0

    # v4.0/v5.0 機構量化診斷：t 檢定顯著性、雙尾 p-value、Alpha / Beta / 資訊比率、出場原因結構拆解
    if n_trades >= 2:
        t_rets = [t["net_ret"] for t in closed_trades]
        t_mean = sum(t_rets) / n_trades
        t_var = sum((x - t_mean) ** 2 for x in t_rets) / (n_trades - 1)
        t_se = math.sqrt(t_var / n_trades) if t_var > 0 else 0.0
        raw_t_stat = (t_mean / t_se) if t_se > 1e-9 else 0.0
        t_stat = round(raw_t_stat, 2)
        p_value = round(student_t_two_sided_p(raw_t_stat, n_trades - 1), 6) if raw_t_stat > 0 else 1.0
    else:
        t_stat = 0.0
        p_value = 1.0

    if n_trades < 30:
        stat_sig = "樣本不足"
    elif t_stat >= 2.0:
        stat_sig = "正向顯著"
    elif t_stat <= -2.0:
        stat_sig = "負向顯著"
    else:
        stat_sig = "未達顯著"

    beta_est = 0.0
    annual_alpha_pct = 0.0
    info_ratio = 0.0
    if bench_daily and len(bench_daily) == len(daily_rets_pct) and len(daily_rets_pct) >= 15:
        n_b = len(daily_rets_pct)
        m_s = sum(daily_rets_pct) / n_b
        m_b = sum(bench_daily) / n_b
        cov = sum((daily_rets_pct[i] - m_s) * (bench_daily[i] - m_b) for i in range(n_b)) / n_b
        var_b = sum((bench_daily[i] - m_b) ** 2 for i in range(n_b)) / n_b
        if var_b > 1e-9:
            beta_est = round(cov / var_b, 2)
            annual_alpha_pct = round(((m_s - beta_est * m_b) * 252.0), 2)
        ex_arr = [daily_rets_pct[i] - bench_daily[i] for i in range(n_b)]
        m_ex = sum(ex_arr) / n_b
        std_ex = math.sqrt(sum((x - m_ex) ** 2 for x in ex_arr) / n_b)
        if std_ex > 1e-9:
            info_ratio = round((m_ex / std_ex) * math.sqrt(252.0), 2)

    exit_breakdown = {"stop_loss": 0, "take_profit": 0, "trailing_stop": 0, "ma5_break": 0, "split_t1": 0, "horizon_close": 0, "corp_action": 0}
    for t in closed_trades:
        rs = t["legs"][-1]["reason"] if t.get("legs") else t["reason"]
        if "分批" in rs:
            exit_breakdown["split_t1"] += 1
        elif "破5MA" in rs:
            exit_breakdown["ma5_break"] += 1
        elif "移動停利" in rs or "ATR移動停損" in rs:
            exit_breakdown["trailing_stop"] += 1
        elif "停損" in rs:
            exit_breakdown["stop_loss"] += 1
        elif "停利" in rs:
            exit_breakdown["take_profit"] += 1
        elif "除權息" in rs:
            exit_breakdown["corp_action"] += 1
        else:
            exit_breakdown["horizon_close"] += 1

    # v5.0 多空狀態機歸因（同時保留中／英文鍵名與總淨損益貢獻）
    regime_stats: dict[str, dict[str, Any]] = {}
    for rg_zh, rg_en in (("多頭", "bull"), ("盤整", "sideways"), ("空頭", "bear")):
        sub_trades = [t for t in closed_trades if t["regime"] == rg_zh]
        sub_rets = [t["net_ret"] for t in sub_trades]
        sub_pnl_amt = sum(float(t.get("pnl_amt", 0.0)) for t in sub_trades)
        stat_obj = {
            "label": rg_zh,
            "trades": len(sub_trades),
            "win_rate": round(sum(1 for x in sub_rets if x > 0) / len(sub_rets) * 100.0, 1) if sub_rets else None,
            "avg_ret": round(sum(sub_rets) / len(sub_rets), 2) if sub_rets else None,
            "total_pnl_amt": round(sub_pnl_amt),
            "pnl_contrib_pct": round(sub_pnl_amt / initial_capital * 100.0, 2) if initial_capital > 0 else 0.0,
        }
        regime_stats[rg_zh] = stat_obj
        regime_stats[rg_en] = stat_obj

    mid_date = dates[len(dates) // 2] if dates else ""
    is_trades = [t["net_ret"] for t in closed_trades if t["entry_date"] < mid_date]
    oos_trades = [t["net_ret"] for t in closed_trades if t["entry_date"] >= mid_date]

    def wf_pack(arr: list[float]) -> dict[str, Any]:
        return {
            "trades": len(arr),
            "win_rate": round(sum(1 for x in arr if x > 0) / len(arr) * 100.0, 1) if arr else None,
            "avg_ret": round(sum(arr) / len(arr), 2) if arr else None,
        }

    is_p, oos_p = wf_pack(is_trades), wf_pack(oos_trades)
    if len(is_trades) < 10 or len(oos_trades) < 10:
        wf_verdict = "樣本累積中（前後段各需 ≥10 筆）"
    elif (is_p["avg_ret"] or 0) > 0 and (oos_p["avg_ret"] or 0) > 0:
        wf_verdict = "前後段皆正報酬（相對穩健）"
    elif (is_p["avg_ret"] or 0) > 0 and (oos_p["avg_ret"] or 0) <= 0:
        wf_verdict = "後半段轉弱（留意過度擬合或市況切換）"
    elif (is_p["avg_ret"] or 0) <= 0 and (oos_p["avg_ret"] or 0) > 0:
        wf_verdict = "近期轉強（仍需持續追蹤）"
    else:
        wf_verdict = "前後段皆偏弱（不建議直接採用）"

    # v5.0 固定日曆切分 OOS 檢定（IS: <= 2024-12-31 vs OOS: >= 2025-01-01）
    is_indices = [i for i, d in enumerate(dates) if d <= is_end_date]
    oos_indices = [i for i, d in enumerate(dates) if d >= oos_start_date]
    is_cagr: float | None = None
    if len(is_indices) >= 20 and daily_eq_vals:
        start_eq_is = initial_capital if is_indices[0] == 0 else daily_eq_vals[is_indices[0] - 1]
        end_eq_is = daily_eq_vals[is_indices[-1]]
        if start_eq_is > 0:
            ratio_is = max(end_eq_is / start_eq_is, 0.01)
            is_cagr = round((ratio_is ** (252.0 / len(is_indices)) - 1.0) * 100.0, 2)
    oos_cagr: float | None = None
    if len(oos_indices) >= 20 and daily_eq_vals:
        start_eq_oos = initial_capital if oos_indices[0] == 0 else daily_eq_vals[oos_indices[0] - 1]
        end_eq_oos = daily_eq_vals[oos_indices[-1]]
        if start_eq_oos > 0:
            ratio_oos = max(end_eq_oos / start_eq_oos, 0.01)
            oos_cagr = round((ratio_oos ** (252.0 / len(oos_indices)) - 1.0) * 100.0, 2)
    is_cal_trades = [t["net_ret"] for t in closed_trades if t["entry_date"] <= is_end_date]
    oos_cal_trades = [t["net_ret"] for t in closed_trades if t["entry_date"] >= oos_start_date]
    oos_win_rate = round(sum(1 for x in oos_cal_trades if x > 0) / len(oos_cal_trades) * 100.0, 1) if oos_cal_trades else None
    oos_avg_ret = round(sum(oos_cal_trades) / len(oos_cal_trades), 2) if oos_cal_trades else None
    is_cal_wr = round(sum(1 for x in is_cal_trades if x > 0) / len(is_cal_trades) * 100.0, 1) if is_cal_trades else None
    oos_decay_ratio = (
        round(oos_cagr / is_cagr, 2)
        if (is_cagr is not None and oos_cagr is not None and is_cagr > 0.5)
        else None
    )
    oos_check = {
        "is_end_date": is_end_date,
        "oos_start_date": oos_start_date,
        "is_days": len(is_indices),
        "oos_days": len(oos_indices),
        "is_trades": len(is_cal_trades),
        "is_win_rate": is_cal_wr,
        "is_cagr": is_cagr,
        "oos_trades": len(oos_cal_trades),
        "oos_win_rate": oos_win_rate,
        "oos_avg_ret": oos_avg_ret,
        "oos_cagr": oos_cagr,
        "oos_decay_ratio": oos_decay_ratio,
    }
    init_fdr_q = round(p_value, 4)
    init_stat_grade = classify_stat_grade(
        p_value, init_fdr_q, oos_cagr, oos_avg_ret, t_stat, n_trades, len(oos_cal_trades)
    )

    # v5.0 執行胃納量估算（5 日均成交金額中位數 × 2% 參與率，單位：萬元）
    if entered_t5_turnovers:
        st_turns = sorted(entered_t5_turnovers)
        mid_t = len(st_turns) // 2
        median_t5 = (
            st_turns[mid_t]
            if (len(st_turns) % 2 == 1)
            else 0.5 * (st_turns[mid_t - 1] + st_turns[mid_t])
        )
        suggested_max_pos_wan = round(median_t5 * cap_part / 10_000.0, 1)
    else:
        median_t5 = 0.0
        suggested_max_pos_wan = 0.0
    capacity_est = {
        "median_5d_turnover_wan": round(median_t5 / 10_000.0, 1),
        "participation_pct": round(cap_part * 100.0, 1),
        "suggested_max_pos_wan": suggested_max_pos_wan,
        "suggested_total_cap_wan": round(suggested_max_pos_wan * max_pos, 1),
        "samples": len(entered_t5_turnovers),
    }

    # v5.0.1 滑價壓力測試表（1.0x / 1.5x / 2.0x；複利模式同分母對齊 prev_e，r7105 依固定基準本金縮放金額）
    base_slip = float(cfg.get("slippage", 0.002))
    scenarios: list[dict[str, Any]] = []
    ret_2x = total_ret
    for mult in (1.0, 1.5, 2.0):
        slip_pct_one_way = round(base_slip * mult * 100.0, 2)
        if mult == 1.0:
            s_ret, s_cagr, s_avg = total_ret, cagr_pct, avg_ret
        else:
            eq_m = initial_capital
            for i in range(len(daily_eq_vals)):
                prev_e = initial_capital if i == 0 else daily_eq_vals[i - 1]
                if is_r7105:
                    delta_eq_i = daily_eq_vals[i] - prev_e
                    extra_slip_i = (mult - 1.0) * day_traded_notionals[i] * base_slip
                    base_deploy = min(prev_e, initial_capital)
                    cur_deploy = min(eq_m, initial_capital)
                    scale_i = (cur_deploy / base_deploy) if base_deploy > 1e-6 else 1.0
                    eq_m = max(initial_capital * 0.01, eq_m + (delta_eq_i - extra_slip_i) * scale_i)
                else:
                    raw_d = (daily_eq_vals[i] / prev_e - 1.0) if prev_e > 0 else 0.0
                    unit_drag = max(0.0, min(0.5, (day_traded_notionals[i] / prev_e) * base_slip)) if prev_e > 0 else 0.0
                    adj_d = raw_d - (mult - 1.0) * unit_drag
                    eq_m = max(initial_capital * 0.01, eq_m * (1.0 + adj_d))
            s_ret = round((eq_m / initial_capital - 1.0) * 100.0, 2)
            s_cagr = round(((eq_m / initial_capital) ** (252.0 / n_days) - 1.0) * 100.0, 2)
            s_avg = round(avg_ret - 2.0 * (mult - 1.0) * base_slip * 100.0, 2) if n_trades else 0.0
        if mult == 2.0:
            ret_2x = s_ret
        scenarios.append({
            "mult": mult,
            "label": f"{mult:.1f}x",
            "slippage_pct": slip_pct_one_way,
            "total_ret_pct": s_ret,
            "cagr_pct": s_cagr,
            "avg_ret_pct": s_avg,
        })
    positive_at_2x = bool(ret_2x > 0)
    slippage_stress = {
        "scenarios": scenarios,
        "positive_at_2x": positive_at_2x,
        "ret_2x_pct": ret_2x,
    }

    monthly_list: list[dict[str, Any]] = []
    prev_m_eq = initial_capital
    for ym in sorted(month_end_equity.keys()):
        cur_m_eq = month_end_equity[ym]
        m_ret = ((cur_m_eq / prev_m_eq) - 1.0) * 100.0 if prev_m_eq > 0 else 0.0
        monthly_list.append({"ym": ym, "ret_pct": round(m_ret, 2)})
        prev_m_eq = cur_m_eq

    # v4.3 2022～2026 逐年多空成績單（若有多個完整年度 >= 20 日，排除不足 20 日之零頭年如 2021-12）
    year_indices: dict[str, list[int]] = defaultdict(list)
    for idx_d, dt_str in enumerate(dates):
        year_indices[dt_str[:4]].append(idx_d)
    has_full_year = any(len(idxs) >= 20 for idxs in year_indices.values())
    yearly_stats: list[dict[str, Any]] = []
    prev_y_eq = initial_capital
    prev_y_bench = 100.0
    for yr in sorted(year_indices.keys()):
        idxs = year_indices[yr]
        end_idx = idxs[-1]
        end_eq = daily_eq_vals[end_idx] if daily_eq_vals else initial_capital
        end_b = 100.0 + bench_ret.get(dates[end_idx], 0.0)
        y_ret = round((end_eq / prev_y_eq - 1.0) * 100.0, 2) if prev_y_eq > 0 else 0.0
        y_bench_ret = round((end_b / prev_y_bench - 1.0) * 100.0, 2) if prev_y_bench > 0 else 0.0
        yr_peak = prev_y_eq
        yr_mdd = 0.0
        for ii in idxs:
            ev = daily_eq_vals[ii]
            if ev > yr_peak:
                yr_peak = ev
            if yr_peak > 0:
                ydd = (ev - yr_peak) / yr_peak * 100.0
                if ydd < yr_mdd:
                    yr_mdd = ydd
        yr_trades = [t["net_ret"] for t in closed_trades if str(t.get("exit_date", ""))[:4] == yr]
        yr_wr = round(sum(1 for x in yr_trades if x > 0) / len(yr_trades) * 100.0, 1) if yr_trades else None
        if (not has_full_year) or len(idxs) >= 20:
            yearly_stats.append({
                "year": yr,
                "ret_pct": y_ret,
                "bench_ret_pct": y_bench_ret,
                "mdd_pct": round(yr_mdd, 2),
                "trades": len(yr_trades),
                "win_rate_pct": yr_wr,
            })
        prev_y_eq = end_eq
        prev_y_bench = end_b

    if len(equity_curve) > 120:
        step = max(1, len(equity_curve) // 120)
        sampled = equity_curve[::step]
        if sampled[-1]["date"] != equity_curve[-1]["date"]:
            sampled.append(equity_curve[-1])
        equity_curve = sampled

    ex_top5_stats = compute_ex_top5_stats(closed_trades, initial_capital)

    res = {
        "sizing_mode": sizing_mode,
        "exit_mode": exit_mode,
        "entry_timing": "day_t_close_upper_bound" if is_r7105 else "t1_open",
        "post_close_lookahead": bool(is_r7105 and uses_post_close_data),
        "total_ret_pct": total_ret,
        "realized_pnl_pct": realized_pnl_pct,
        "unrealized_pnl_pct": unrealized_pnl_pct,
        "est_friction_drag_pct": est_friction_drag_pct,
        "final_cash": round(cash),
        "final_equity": round(final_mtm_equity),
        "cagr_pct": cagr_pct,
        "mdd_pct": round(max_dd, 2),
        "calmar_ratio": calmar_ratio,
        "calmar": calmar_ratio,
        "win_rate_pct": win_rate,
        "avg_ret_pct": avg_ret,
        "expectancy_pct": expectancy_pct,
        "raw_avg_ret_pct": raw_avg_ret,
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        "profit_factor": profit_factor,
        "sharpe_est": sharpe,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_underwater_days": max_underwater_days,
        "exposure_pct": exposure_pct,
        "annual_turnover": annual_turnover,
        "t_stat": t_stat,
        "p_value": p_value,
        "fdr_q": init_fdr_q,
        "stat_grade": init_stat_grade,
        "stat_sig": stat_sig,
        "beta_est": beta_est,
        "annual_alpha_pct": annual_alpha_pct,
        "info_ratio": info_ratio,
        "exit_breakdown": exit_breakdown,
        "max_losing_streak": max_losing_streak,
        "max_consecutive_losses": max_losing_streak,
        "half_kelly_pct": half_kelly_pct,
        "half_kelly_reliable": n_trades >= 100,
        "trades": n_trades,
        "open_positions_count": len(open_positions_out),
        "open_positions": open_positions_out,
        "missed_limit_up": missed_limit_up,
        "limit_down_delayed": limit_down_delayed,
        "skipped_unaffordable": skipped_unaffordable,
        "impact_capped": impact_capped_count,
        "corp_action_skipped": corp_action_skipped,
        "corp_action_settled": corp_action_settled,
        "corp_action_adjusted": corp_action_adjusted,
        "skipped_bear": skipped_bear,
        "low_sample": n_trades < 30,
        "regime_stats": regime_stats,
        "regime_advice": summarize_regime_advice(regime_stats),
        "oos_cagr": oos_cagr,
        "oos_check": oos_check,
        "suggested_max_pos_wan": suggested_max_pos_wan,
        "capacity_est": capacity_est,
        "slip_2x_pos": positive_at_2x,
        "slippage_stress": slippage_stress,
        "ex_top5_stats": ex_top5_stats,
        "high_top5_reliance": ex_top5_stats["high_top5_reliance"],
        "walk_forward": {
            "split_date": mid_date,
            "first_half": is_p,
            "second_half": oos_p,
            "verdict": wf_verdict,
        },
        "yearly_stats": yearly_stats,
        "monthly_returns": monthly_list,
        "equity_curve": equity_curve,
        "recent_trades": closed_trades[-20:][::-1],
    }
    if return_daily_rets:
        res["_daily_rets"] = daily_rets_pct
    return res


def apply_fdr_correction(strategies_out: list[dict[str, Any]]) -> None:
    """v5.0 對同模式／同口徑跨全策略與持有期之 p-value 執行 Benjamini-Hochberg FDR 校正。"""
    for b_key in HORIZON_BUCKET_KEYS:
        items: list[dict[str, Any]] = []
        for s in strategies_out:
            bucket = s.get(b_key)
            if not isinstance(bucket, dict):
                continue
            for h_obj in bucket.values():
                if isinstance(h_obj, dict) and "p_value" in h_obj:
                    items.append(h_obj)
        if not items:
            continue
        p_vals = [float(x.get("p_value", 1.0)) for x in items]
        q_vals = benjamini_hochberg_fdr(p_vals)
        for h_obj, q_v in zip(items, q_vals):
            q_round = round(q_v, 4)
            h_obj["fdr_q"] = q_round
            oos = h_obj.get("oos_check") or {}
            h_obj["stat_grade"] = classify_stat_grade(
                float(h_obj.get("p_value", 1.0)),
                q_v,
                oos.get("oos_cagr"),
                oos.get("oos_avg_ret"),
                float(h_obj.get("t_stat", 0.0)),
                int(h_obj.get("trades", 0)),
                int(oos.get("oos_trades", 0)),
            )


def compute_risk_sensitivity(
    dates: list[str],
    market_data: dict[str, dict[str, dict[str, Any]]],
    regime: dict[str, str],
    bench_ret: dict[str, float],
    day_signals: dict[str, list[tuple[str, float]]],
    cfg: dict[str, Any],
    bench_daily: list[float] | None = None,
    corp_actions: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
    turnover5_table: dict[str, dict[str, float]] | None = None,
    atr14_table: dict[str, dict[str, float]] | None = None,
    reused: dict[str, dict[str, Any]] | None = None,
    horizon: int = 60,
    avoid_bear: bool = True,
) -> list[dict[str, Any]]:
    """
    v5.7 出場變體與風控參數敏感度掃描（嚴格零前視 whole_lot / T+60 長波段 / avoid_bear=True / T+1 開盤進場基準）：
      比較 9 組風控設定（新增無 +15% 封頂之寬停損 -15%/-20% 並列對照），並對全部 9 組執行精確 2× 滑價重跑與前 5 股集中度計算。
    """
    reused_map = reused or {}
    presets: list[tuple[str, str, str, float, float | None, float, float, float]] = [
        ("fixed_sl7", "固定停損 -7%", "fixed", -7.0, float(cfg["take_profit_pct"]), 2.0, 10.0, -8.0),
        ("trailing_10", "移動停利 -10%", "trailing", float(cfg["stop_loss_pct"]), None, 2.0, 10.0, -8.0),
        ("atr_fixed_2x", "ATR 2.0× 動態停損", "atr_fixed", -7.0, float(cfg["take_profit_pct"]), 2.0, 10.0, -8.0),
        ("atr_trailing_2_5x", "ATR 2.5× 動態移動停損（台股波段偏緊）", "atr_trailing", -7.0, None, 2.5, 10.0, -8.0),
        ("trailing_15_uncapped", "寬幅移動停利 -15% / 初始 -8%（無 +15% 封頂）", "trailing", -7.0, None, 2.0, 15.0, -8.0),
        ("trailing_20_uncapped", "寬幅移動停利 -20% / 初始 -10%（無 +15% 封頂）", "trailing", -7.0, None, 2.0, 20.0, -10.0),
        ("fixed_sl7_uncapped", "固定停損 -7%（無 +15% 封頂）", "fixed", -7.0, None, 2.0, 10.0, -8.0),
        ("catastrophe_sl15", "🛡️ 時間出場＋寬停損 -15%（無 +15% 封頂）", "fixed", -15.0, None, 2.0, 10.0, -8.0),
        ("catastrophe_sl20", "🛡️ 時間出場＋寬停損 -20%（無 +15% 封頂・8年實證推薦）", "fixed", -20.0, None, 2.0, 10.0, -8.0),
    ]
    out: list[dict[str, Any]] = []
    for key, label, ex_mode, sl_pct, tp_pct, atr_m, tr_dd, tr_init in presets:
        preset_cfg = {**cfg, "trailing_dd_pct": tr_dd, "trailing_init_sl_pct": tr_init}
        preset_cfg_2x = {**preset_cfg, "slippage": float(cfg.get("slippage", 0.002)) * 2.0}
        use_atr = atr14_table if ex_mode.startswith("atr_") else None

        res = reused_map.get(key)
        if res is None:
            res = simulate_strategy(
                dates, market_data, regime, bench_ret, day_signals,
                horizon=horizon, stop_loss_pct=sl_pct, take_profit_pct=tp_pct, cfg=preset_cfg,
                avoid_bear=avoid_bear, sizing_mode="whole_lot", exit_mode=ex_mode,
                bench_daily=bench_daily, corp_actions=corp_actions,
                turnover5_table=turnover5_table,
                atr14_table=use_atr,
                atr_mult=atr_m,
            )

        res_2x = simulate_strategy(
            dates, market_data, regime, bench_ret, day_signals,
            horizon=horizon, stop_loss_pct=sl_pct, take_profit_pct=tp_pct, cfg=preset_cfg_2x,
            avoid_bear=avoid_bear, sizing_mode="whole_lot", exit_mode=ex_mode,
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
            atr14_table=use_atr,
            atr_mult=atr_m,
        )

        eb = res.get("exit_breakdown") or {}
        tr = int(res.get("trades") or 0)
        stop_cnt = int(eb.get("stop_loss") or 0) + int(eb.get("trailing_stop") or 0)
        stop_rate = round(stop_cnt / tr * 100.0, 1) if tr > 0 else 0.0
        ex5 = res.get("ex_top5_stats") or {}
        out.append({
            "key": key,
            "label": label,
            "cagr": res["cagr_pct"],
            "mdd": res["mdd_pct"],
            "sharpe": res["sharpe"],
            "win_rate": res["win_rate_pct"],
            "stop_rate": stop_rate,
            "trades": tr,
            "exact_2x_cagr": res_2x["cagr_pct"],
            "exact_2x_positive": bool(res_2x["total_ret_pct"] > 0),
            "top5_pnl_share_pct": ex5.get("top5_pnl_share_pct"),
            "high_top5_reliance": bool(ex5.get("high_top5_reliance", res.get("high_top5_reliance", False))),
        })
    return out


def compute_correlation_matrix_and_vol(
    strategy_ids: list[str], daily_rets_map: dict[str, list[float]]
) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    """v5.3 計算 19×19 策略日報酬皮爾森相關係數矩陣（對稱、對角線嚴格為 1.0）與年化波動率 (%)。"""
    annual_vol: dict[str, float] = {}
    stats_cache: dict[str, tuple[list[float], float, float]] = {}

    for sid in strategy_ids:
        arr = [float(x) for x in (daily_rets_map.get(sid) or [])]
        n = len(arr)
        if n >= 2:
            mean = sum(arr) / n
            var_s = sum((x - mean) ** 2 for x in arr) / (n - 1)
            std_s = math.sqrt(var_s) if var_s > 0 else 0.0
            annual_vol[sid] = round(std_s * math.sqrt(252.0), 2)
            stats_cache[sid] = (arr, mean, var_s * (n - 1))
        else:
            annual_vol[sid] = 0.0
            stats_cache[sid] = (arr, 0.0, 0.0)

    matrix: dict[str, dict[str, float]] = {sid: {} for sid in strategy_ids}
    m = len(strategy_ids)
    for i in range(m):
        id1 = strategy_ids[i]
        matrix[id1][id1] = 1.0
        a1, m1, _ = stats_cache[id1]
        for j in range(i + 1, m):
            id2 = strategy_ids[j]
            a2, m2, _ = stats_cache[id2]
            n = min(len(a1), len(a2))
            if n < 5:
                corr = 0.0
            else:
                ma = sum(a1[:n]) / n
                mb = sum(a2[:n]) / n
                num = 0.0
                da = 0.0
                db = 0.0
                for k in range(n):
                    xa = a1[k] - ma
                    xb = a2[k] - mb
                    num += xa * xb
                    da += xa * xa
                    db += xb * xb
                if da > 1e-9 and db > 1e-9:
                    raw_c = num / math.sqrt(da * db)
                    corr = round(max(-1.0, min(1.0, raw_c)), 4)
                else:
                    corr = 0.0
            matrix[id1][id2] = corr
            matrix[id2][id1] = corr
    return matrix, annual_vol


def evaluate_current_regime_fit(
    current_regime: str,
    best_verified: dict[str, Any] | None,
    best_bucket_obj: dict[str, Any] | None,
    baseline_obj: dict[str, Any] | None,
) -> str:
    """依最新市場環境（bull/sideways/bear）與策略歷史盤勢表現判定 favorable / neutral / avoid。"""
    rg_key = current_regime if current_regime in ("bull", "sideways", "bear") else "sideways"
    bv = best_verified or {}
    if rg_key == "bear" and bv.get("avoid_bear"):
        return "avoid"

    # 若 best_verified 含鎖漲停後見之明偏差，改以無偏差之 strict_baseline 評定當前盤勢適配度
    use_base_first = bool(bv.get("limit_up_hindsight"))
    primary = baseline_obj if use_base_first else best_bucket_obj
    fallback = best_bucket_obj if use_base_first else baseline_obj

    def _pick_rg(obj: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(obj, dict):
            return {}
        rstats = obj.get("regime_stats") or {}
        zh_map = {"bull": "多頭", "sideways": "盤整", "bear": "空頭"}
        return rstats.get(rg_key) or rstats.get(zh_map[rg_key]) or {}

    rg_stat = _pick_rg(primary)
    if int(rg_stat.get("trades") or 0) < 10:
        fb_stat = _pick_rg(fallback)
        if int(fb_stat.get("trades") or 0) >= 10:
            rg_stat = fb_stat

    trades = int(rg_stat.get("trades") or 0)
    avg_ret = rg_stat.get("avg_ret")
    win_rate = rg_stat.get("win_rate")
    if trades < 10 or avg_ret is None:
        return "neutral"
    avg_f = float(avg_ret)
    wr_f = float(win_rate) if win_rate is not None else None
    if avg_f >= 0.3 and (wr_f is None or wr_f >= 45.0):
        return "favorable"
    if avg_f <= -0.3 or (avg_f < 0.0 and wr_f is not None and wr_f < 42.0):
        return "avoid"
    return "neutral"


def compute_span_years(date_range: list[str] | tuple[str, ...] | None, days_count: int = 0) -> float:
    """依起迄日曆天數計算實測回測年數（四捨五入至小數點後 1 位）；無日期時以交易日數 ÷ 243 估算。"""
    if date_range and len(date_range) >= 2 and date_range[0] and date_range[-1]:
        try:
            d0 = datetime.strptime(str(date_range[0])[:10], "%Y-%m-%d").date()
            d1 = datetime.strptime(str(date_range[-1])[:10], "%Y-%m-%d").date()
            if d1 >= d0:
                return round(((d1 - d0).days + 1) / 365.25, 1)
        except ValueError:
            pass
    if days_count and days_count > 0:
        return round(float(days_count) / 243.0, 1)
    return 0.0


def build_strategy_scorecard_api(
    out_full: dict[str, Any],
    exact_2x_runner: Any = None,
) -> dict[str, Any]:
    """
    v5.3 產出輕量唯讀 API（data/api/strategy_scorecard_api.json，< 50 KB）供姊妹主站 v7.8 直接 fetch：
      - 自動涵蓋全部 19 組策略（Schema 100% 向下相容）
      - 頂層保留 benchmark_5y_pct（全區間基準報酬），同步新增 span_years 與 benchmark_total_pct
      - 頂層含 current_regime（bull/sideways/bear）
      - 每組策略除保留原有扁平指標與 strict_baseline（whole_lot/fixed/T+5）外，
        含 best_verified（排除樣本不足與盤後籌碼前視組合之最佳實戰組合、精確 2× 滑價重跑與前 5 股集中度）與 current_regime_fit
    """
    raw_regime = str(out_full.get("current_regime") or "sideways")
    current_regime = REGIME_ZH_TO_EN.get(raw_regime, raw_regime if raw_regime in ("bull", "sideways", "bear") else "sideways")
    regime_en_to_zh = {"bull": "多頭", "sideways": "盤整", "bear": "空頭"}
    current_regime_zh = str(out_full.get("current_regime_zh") or regime_en_to_zh.get(current_regime, "盤整"))
    grade_rank = {"robust": 3, "pass": 2, "borderline": 1, "noise": 0}
    sizing_pref = {"whole_lot": 2, "whole_lot_10m": 1, "research_equal": 0}

    strategies_api: dict[str, dict[str, Any]] = {}
    for s in out_full.get("strategies") or []:
        sid = s["id"]
        h_map = s.get("horizons") or {}
        d = h_map.get("T+5") or next(iter(h_map.values()), {})
        best_hk = "T+5"
        best_sh = -999.0
        for hk, hv in h_map.items():
            sh_v = float(hv.get("sharpe", hv.get("sharpe_est", -999.0)))
            if sh_v > best_sh:
                best_sh = sh_v
                best_hk = hk

        uses_pc = bool(s.get("uses_post_close_data", False))
        limit_up_flag = bool(s.get("limit_up_hindsight", False))

        # 篩選 best_verified：排除 r7105 × 盤後籌碼前視組合，優先取樣本數 >= 30 之組合
        cands_valid: list[tuple[tuple[Any, ...], str, str, bool, str, dict[str, Any]]] = []
        cands_fallback: list[tuple[tuple[Any, ...], str, str, bool, str, dict[str, Any]]] = []
        for b_key, sz_mode, ex_mode, av_bear in HORIZON_BUCKET_SPECS:
            bucket = s.get(b_key)
            if not isinstance(bucket, dict):
                continue
            if ex_mode == "r7105" and uses_pc:
                continue
            for hk, hv in bucket.items():
                if not isinstance(hv, dict):
                    continue
                if hv.get("post_close_lookahead"):
                    continue
                tr = int(hv.get("trades") or 0)
                sh_v = hv.get("sharpe", hv.get("sharpe_est"))
                cagr_v = hv.get("cagr_pct")
                sh_num = float(sh_v) if isinstance(sh_v, (int, float)) and math.isfinite(sh_v) else -999.0
                cagr_num = float(cagr_v) if isinstance(cagr_v, (int, float)) and math.isfinite(cagr_v) else -999.0
                g_score = grade_rank.get(str(hv.get("stat_grade") or "noise"), 0)
                rank_key = (g_score, sh_num, cagr_num, 1 if av_bear else 0, sizing_pref.get(sz_mode, 0))
                rec = (rank_key, sz_mode, ex_mode, av_bear, hk, hv)
                if tr >= 30:
                    cands_valid.append(rec)
                elif tr > 0:
                    cands_fallback.append(rec)

        chosen_pool = cands_valid if cands_valid else cands_fallback
        if chosen_pool:
            chosen_pool.sort(key=lambda x: x[0], reverse=True)
            _, bv_sz, bv_em, bv_ab, bv_hk, bv_obj = chosen_pool[0]
        else:
            bv_sz, bv_em, bv_ab, bv_hk, bv_obj = "whole_lot", "fixed", False, "T+5", d

        bv_oos = bv_obj.get("oos_check") or {}
        bv_cap = bv_obj.get("capacity_est") or {}
        bv_slip = bv_obj.get("slippage_stress") or {}
        bv_ex5 = bv_obj.get("ex_top5_stats") or {}

        exact_2x_cagr: float | None = bv_obj.get("exact_2x_cagr")
        exact_2x_pos: bool | None = bv_obj.get("exact_2x_positive")
        if callable(exact_2x_runner):
            try:
                h_int = int(str(bv_hk).replace("T+", ""))
            except ValueError:
                h_int = 5
            res_2x = exact_2x_runner(sid, bv_sz, bv_em, bv_ab, h_int)
            if isinstance(res_2x, dict):
                exact_2x_cagr = res_2x.get("cagr_pct")
                exact_2x_pos = bool(float(res_2x.get("total_ret_pct", 0.0) or 0.0) > 0)
        if exact_2x_cagr is None:
            for sc in (bv_slip.get("scenarios") or []):
                if isinstance(sc, dict) and float(sc.get("mult", sc.get("slippage_mult", 0.0)) or 0.0) == 2.0:
                    exact_2x_cagr = sc.get("cagr_pct")
                    break
        if exact_2x_pos is None:
            exact_2x_pos = bool(bv_slip.get("positive_at_2x", bv_obj.get("slip_2x_pos", False)))
        exact_2x_pos_bool = bool(exact_2x_pos)

        best_verified = {
            "sizing_mode": bv_sz,
            "mode": bv_em,
            "horizon": bv_hk,
            "avoid_bear": bv_ab,
            "limit_up_hindsight": bool(limit_up_flag and bv_em == "r7105"),
            "post_close_lookahead": False,
            "cagr": bv_obj.get("cagr_pct"),
            "mdd": bv_obj.get("mdd_pct"),
            "sharpe": bv_obj.get("sharpe", bv_obj.get("sharpe_est")),
            "oos_cagr": bv_oos.get("oos_cagr", bv_obj.get("oos_cagr")),
            "fdr_q": bv_obj.get("fdr_q"),
            "stat_grade": bv_obj.get("stat_grade", "noise"),
            "trades": bv_obj.get("trades"),
            "suggested_max_pos_wan": bv_cap.get("suggested_max_pos_wan", bv_obj.get("suggested_max_pos_wan")),
            "slippage_2x_positive": exact_2x_pos_bool,
            "exact_2x_positive": exact_2x_pos_bool,
            "exact_2x_cagr": exact_2x_cagr,
            "top5_pnl_share_pct": bv_ex5.get("top5_pnl_share_pct"),
            "ex_top5_realized_pnl": bv_ex5.get("ex_top5_realized_pnl"),
            "high_top5_reliance": bool(bv_ex5.get("high_top5_reliance", bv_obj.get("high_top5_reliance", False))),
        }

        rg = d.get("regime_stats") or {}
        oos = d.get("oos_check") or {}
        cap = d.get("capacity_est") or {}
        slip = d.get("slippage_stress") or {}
        strict_baseline = {
            "sizing_mode": "whole_lot",
            "mode": "fixed",
            "horizon": "T+5",
            "avoid_bear": False,
            "total_ret_pct": d.get("total_ret_pct"),
            "cagr": d.get("cagr_pct"),
            "mdd": d.get("mdd_pct"),
            "sharpe": d.get("sharpe", d.get("sharpe_est")),
            "oos_cagr": oos.get("oos_cagr", d.get("oos_cagr")),
            "fdr_q": d.get("fdr_q"),
            "stat_grade": d.get("stat_grade", "noise"),
            "trades": d.get("trades"),
            "suggested_max_pos_wan": cap.get("suggested_max_pos_wan", d.get("suggested_max_pos_wan")),
            "slippage_2x_positive": bool(slip.get("positive_at_2x", d.get("slip_2x_pos", False))),
        }
        regime_fit = evaluate_current_regime_fit(current_regime, best_verified, bv_obj, d)

        strategies_api[sid] = {
            "name": s.get("name", sid),
            "group": s.get("group", ""),
            "tag": s.get("tag", ""),
            "limit_up_hindsight": limit_up_flag,
            "uses_post_close_data": uses_pc,
            "default_horizon": "T+5",
            "current_regime_fit": regime_fit,
            "strict_baseline": strict_baseline,
            "best_verified": best_verified,
            "total_ret_pct": d.get("total_ret_pct"),
            "cagr_pct": d.get("cagr_pct"),
            "mdd_pct": d.get("mdd_pct"),
            "sharpe": d.get("sharpe", d.get("sharpe_est")),
            "sortino": d.get("sortino"),
            "calmar": d.get("calmar", d.get("calmar_ratio")),
            "annual_alpha_pct": d.get("annual_alpha_pct"),
            "win_rate_pct": d.get("win_rate_pct"),
            "profit_factor": d.get("profit_factor"),
            "expectancy_pct": d.get("expectancy_pct", d.get("avg_ret_pct")),
            "max_underwater_days": d.get("max_underwater_days"),
            "max_consecutive_losses": d.get("max_consecutive_losses", d.get("max_losing_streak")),
            "exposure_pct": d.get("exposure_pct"),
            "annual_turnover": d.get("annual_turnover"),
            "trades": d.get("trades"),
            "t_stat": d.get("t_stat"),
            "fdr_q": d.get("fdr_q"),
            "stat_grade": d.get("stat_grade", "noise"),
            "oos_check": {
                "is_cagr": oos.get("is_cagr"),
                "oos_cagr": oos.get("oos_cagr"),
                "oos_win_rate": oos.get("oos_win_rate"),
                "oos_trades": oos.get("oos_trades"),
                "oos_decay_ratio": oos.get("oos_decay_ratio"),
            },
            "suggested_max_pos_wan": cap.get("suggested_max_pos_wan", d.get("suggested_max_pos_wan")),
            "slippage_2x_positive": bool(slip.get("positive_at_2x", d.get("slip_2x_pos", False))),
            "regime_advice": d.get("regime_advice", summarize_regime_advice(rg)),
            "regime_stats": {
                k: {
                    "trades": (rg.get(k) or {}).get("trades", 0),
                    "win_rate": (rg.get(k) or {}).get("win_rate"),
                    "avg_ret": (rg.get(k) or {}).get("avg_ret"),
                    "pnl_contrib_pct": (rg.get(k) or {}).get("pnl_contrib_pct", 0.0),
                }
                for k in ("bull", "sideways", "bear")
            },
            "best_horizon": best_hk,
            "best_horizon_sharpe": round(best_sh, 2) if best_sh > -900 else None,
        }

    bench_total = out_full.get("benchmark_total_ret", 0.0)
    span_years = out_full.get("span_years")
    if span_years is None:
        span_years = compute_span_years(out_full.get("date_range"), int(out_full.get("days_count") or 0))
    return {
        "schema_version": ENGINE_VERSION,
        "engine_version": out_full.get("engine_version", ENGINE_VERSION),
        "data_version": out_full.get("data_version", DATA_VERSION),
        "generated_at": out_full.get("generated_at", ""),
        "days_count": out_full.get("days_count", 0),
        "span_years": span_years,
        "date_range": out_full.get("date_range", []),
        "current_regime": current_regime,
        "current_regime_zh": current_regime_zh,
        "benchmark_5y_pct": bench_total,
        "benchmark_total_pct": bench_total,
        "benchmark_total_ret": bench_total,
        "default_mode": "whole_lot/fixed/T+5/unfiltered",
        "risk_free_rate_pct": (out_full.get("config") or DEFAULT_CONFIG).get("risk_free_rate_pct", 1.5),
        "strategy_count": len(strategies_api),
        "strategies": strategies_api,
    }


def build_split_outputs(
    out_full: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, Any]]:
    """
    v5.3 報表拆分純函式：
      - summary_index.json：首頁極致輕量索引（19×18×8 仍維持 < 2.0 MB raw / < 300 KB gzip；僅含核心 KPI 與 high_top5_reliance）
      - details/<strategy_id>.json：各策略深度體檢完整資料（含 wf_verdict、緊湊 yearly_stats、ex_top5_stats、
        equity_curve、monthly_returns、recent_trades、oos_check、capacity_est、slippage_stress、heatmap、7 組 risk_sensitivity）
      - portfolio.json：多策略組合模擬器專用日報酬／月報酬、19×19 相關性矩陣與年化波動率
    """
    strategies = out_full.get("strategies") or []
    yearly_benchmark: dict[str, float] = {}
    if strategies:
        sample_ys = (strategies[0].get("horizons") or {}).get("T+5", {}).get("yearly_stats") or []
        for y in sample_ys:
            if isinstance(y, dict) and "year" in y:
                yearly_benchmark[str(y["year"])] = y.get("bench_ret_pct", 0.0)

    index_strategies: list[dict[str, Any]] = []
    details_map: dict[str, dict[str, Any]] = {}
    monthly_by_mode: dict[str, dict[str, list[dict[str, Any]]]] = {
        "whole_lot": {},
        "whole_lot_10m": {},
        "research_equal": {},
    }
    mode_bucket_map = {
        "whole_lot": "horizons",
        "whole_lot_10m": "horizons_10m",
        "research_equal": "horizons_research",
    }

    for s in strategies:
        sid = s["id"]
        s_idx: dict[str, Any] = {
            k: v for k, v in s.items() if not k.startswith("horizons") and k not in ("heatmap", "risk_sensitivity")
        }
        s_det: dict[str, Any] = {
            "id": sid,
            "engine_version": out_full.get("engine_version", ENGINE_VERSION),
            "data_version": out_full.get("data_version", DATA_VERSION),
            "generated_at": out_full.get("generated_at", ""),
            "heatmap": s.get("heatmap"),
            "risk_sensitivity": s.get("risk_sensitivity") or [],
        }
        for b_key in HORIZON_BUCKET_KEYS:
            bucket = s.get(b_key)
            if not isinstance(bucket, dict):
                continue
            b_idx: dict[str, Any] = {}
            b_det: dict[str, Any] = {}
            for hk, hv in bucket.items():
                if not isinstance(hv, dict):
                    continue
                idx_entry = {fk: hv[fk] for fk in INDEX_KPI_KEYS if fk in hv}
                b_idx[hk] = idx_entry
                det_entry = {fk: fv for fk, fv in hv.items() if fk not in INDEX_KPI_KEYS}
                wf = hv.get("walk_forward")
                det_entry["wf_verdict"] = wf.get("verdict", "—") if isinstance(wf, dict) else hv.get("wf_verdict", "—")
                ys_raw = hv.get("yearly_stats") or []
                det_entry["yearly_stats"] = [
                    [y["year"], y["ret_pct"], y["mdd_pct"], y["trades"], y["win_rate_pct"]]
                    if isinstance(y, dict) else y
                    for y in ys_raw
                ]
                b_det[hk] = det_entry
            s_idx[b_key] = b_idx
            s_det[b_key] = b_det

        for mode_k, b_name in mode_bucket_map.items():
            m_ret = (s.get(b_name) or {}).get("T+5", {}).get("monthly_returns")
            if isinstance(m_ret, list):
                monthly_by_mode[mode_k][sid] = m_ret

        index_strategies.append(s_idx)
        details_map[sid] = s_det

    summary_index: dict[str, Any] = {
        "engine_version": out_full.get("engine_version", ENGINE_VERSION),
        "data_version": out_full.get("data_version", DATA_VERSION),
        "schema": "split_v50",
        "generated_at": out_full.get("generated_at", ""),
        "is_demo": out_full.get("is_demo", False),
        "ready": out_full.get("ready", True),
        "days_count": out_full.get("days_count", 0),
        "span_years": out_full.get(
            "span_years",
            compute_span_years(out_full.get("date_range"), int(out_full.get("days_count") or 0)),
        ),
        "date_range": out_full.get("date_range", []),
        "current_regime": out_full.get("current_regime", "sideways"),
        "current_regime_zh": out_full.get("current_regime_zh", "盤整"),
        "data_health": out_full.get("data_health", {}),
        "corp_actions_meta": out_full.get("corp_actions_meta", {"loaded": False, "events_count": 0, "date_range": []}),
        "benchmark_total_ret": out_full.get("benchmark_total_ret", 0.0),
        "chart_dates": out_full.get("chart_dates", []),
        "benchmark_curve": out_full.get("benchmark_curve", []),
        "yearly_benchmark": yearly_benchmark,
        "config": out_full.get("config", DEFAULT_CONFIG),
        "strategies": index_strategies,
    }

    p_src = out_full.get("portfolio") or {}
    strategy_ids = p_src.get("strategy_ids") or [s["id"] for s in strategies]
    by_mode = p_src.get("strategy_daily_rets_by_mode") or {}
    corr_by_mode = p_src.get("correlation_matrix_by_mode")
    vol_by_mode = p_src.get("annual_vol_by_mode")
    if not corr_by_mode or not vol_by_mode:
        corr_by_mode = {}
        vol_by_mode = {}
        for mode_k in ("whole_lot", "whole_lot_10m", "research_equal"):
            cm, vm = compute_correlation_matrix_and_vol(strategy_ids, by_mode.get(mode_k) or {})
            corr_by_mode[mode_k] = cm
            vol_by_mode[mode_k] = vm

    portfolio_doc: dict[str, Any] = {
        "engine_version": out_full.get("engine_version", ENGINE_VERSION),
        "data_version": out_full.get("data_version", DATA_VERSION),
        "generated_at": out_full.get("generated_at", ""),
        "horizon": p_src.get("horizon", "T+5"),
        "strategy_ids": strategy_ids,
        "dates": p_src.get("dates", []),
        "benchmark_daily_rets": p_src.get("benchmark_daily_rets", []),
        "strategy_daily_rets_by_mode": by_mode,
        "strategy_monthly_rets_by_mode": monthly_by_mode,
        "correlation_matrix": corr_by_mode.get("whole_lot", {}),
        "annual_vol": vol_by_mode.get("whole_lot", {}),
        "correlation_matrix_by_mode": corr_by_mode,
        "annual_vol_by_mode": vol_by_mode,
    }
    return summary_index, details_map, portfolio_doc


def build_compact_sandbox_payload(
    sandbox_rows: list[list[Any]],
    engine_version: str = ENGINE_VERSION,
    data_version: str = DATA_VERSION,
    generated_at: str = "",
    date_regimes: dict[str, str] | None = None,
    strategy_ids: list[str] | None = None,
) -> dict[str, Any]:
    """
    v5.1 真 90 天緊湊沙盒編碼（向下相容 compact_v44，無 [-6000:] 截斷）：
      - dates：不重複交易日清單（升冪）
      - stocks：[[code, name], ...] 個股字典表
      - rows（compact_v44）：[d_idx, s_idx, pct, vol, vr5, f, t, mb, dt_r, flg, r1, r3, r5, r10]
      - rows（compact_v51）：再附 [sm, rs]（策略觸發位元遮罩、RS 評級 1–99），並附 strategy_ids 與 date_regimes
        其中 flg bit0 = above_ma20, bit1 = locked
    """
    rows_sorted = sorted(sandbox_rows, key=lambda r: (r[0], -r[4]))
    sb_dates = sorted({str(r[0]) for r in rows_sorted})
    d_map = {d: i for i, d in enumerate(sb_dates)}
    has_v51 = bool(strategy_ids or date_regimes or any(len(r) >= 19 for r in rows_sorted))
    stocks: list[list[str]] = []
    s_map: dict[str, int] = {}
    compact_rows: list[list[Any]] = []

    for r in rows_sorted:
        code = str(r[1])
        s_idx = s_map.get(code)
        if s_idx is None:
            s_idx = len(stocks)
            s_map[code] = s_idx
            stocks.append([code, str(r[2])])
        flg = (1 if r[9] else 0) | (2 if r[12] else 0)
        row_out = [
            d_map[str(r[0])],
            s_idx,
            round(float(r[3]), 1),
            int(r[4]),
            round(float(r[5]), 1),
            int(r[6]),
            int(r[7]),
            int(r[10]),
            round(float(r[11]), 1),
            flg,
            r[13],
            r[14],
            r[15],
            r[16],
        ]
        if has_v51:
            row_out.append(int(r[17]) if len(r) > 17 else 0)
            row_out.append(int(r[18]) if len(r) > 18 else 0)
        compact_rows.append(row_out)

    cols = ["d", "s", "pct", "vol", "vr5", "f", "t", "mb", "dt_r", "flg", "r1", "r3", "r5", "r10"]
    payload: dict[str, Any] = {
        "engine_version": engine_version,
        "data_version": data_version,
        "schema": "compact_v51" if has_v51 else "compact_v44",
        "generated_at": generated_at,
        "date_range": [sb_dates[0], sb_dates[-1]] if sb_dates else [],
        "trading_days": len(sb_dates),
        "total_signals": len(compact_rows),
        "cols": cols + (["sm", "rs"] if has_v51 else []),
        "dates": sb_dates,
        "stocks": stocks,
        "rows": compact_rows,
    }
    if has_v51:
        if strategy_ids is not None:
            payload["strategy_ids"] = list(strategy_ids)
        if date_regimes is not None:
            payload["date_regimes"] = [date_regimes.get(d, "盤整") for d in sb_dates]
    return payload


_RUN_CTX: dict[str, Any] = {}


def _compute_single_strategy_bundle(
    meta: dict[str, Any],
) -> tuple[dict[str, Any], list[float], list[float], list[float]]:
    """計算單一策略在全 24 桶 × 8 持有期、2D 熱力圖與 9 組 T+60 出場變體風控敏感度（供單進程或 fork 多進程共用）。"""
    ctx = _RUN_CTX
    dates = ctx["dates"]
    market_data = ctx["market_data"]
    regime = ctx["regime"]
    bench_ret = ctx["bench_ret"]
    bench_daily = ctx["bench_daily"]
    signals = ctx["signals"]
    corp_actions = ctx["corp_actions"]
    turnover5_table = ctx["turnover5_table"]
    atr14_table = ctx["atr14_table"]
    ma5_table = ctx["ma5_table"]
    sl_grid = ctx["sl_grid"]
    h_grid = ctx["h_grid"]
    base_cfg = ctx["base_cfg"]
    cfg_10m = ctx["cfg_10m"]

    sid = meta["id"]
    p_wl: list[float] = []
    p_10m: list[float] = []
    p_re: list[float] = []

    horizons_res = {}
    horizons_filtered = {}
    horizons_10m = {}
    horizons_10m_filtered = {}
    horizons_research = {}
    horizons_research_filtered = {}
    horizons_trailing = {}
    horizons_trailing_filtered = {}
    horizons_trailing_10m = {}
    horizons_trailing_10m_filtered = {}
    horizons_trailing_research = {}
    horizons_trailing_research_filtered = {}
    horizons_catastrophe_sl20 = {}
    horizons_catastrophe_sl20_filtered = {}
    horizons_catastrophe_sl20_10m = {}
    horizons_catastrophe_sl20_10m_filtered = {}
    horizons_catastrophe_sl20_research = {}
    horizons_catastrophe_sl20_research_filtered = {}
    horizons_r7105 = {}
    horizons_r7105_filtered = {}
    horizons_r7105_10m = {}
    horizons_r7105_10m_filtered = {}
    horizons_r7105_research = {}
    horizons_r7105_research_filtered = {}

    uses_pc_flag = bool(meta.get("uses_post_close_data", False))
    cat20_sl = float(base_cfg.get("catastrophe_sl20_pct", -20.0))
    for h in h_grid:
        res_raw = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=False, return_daily_rets=(h == 5), sizing_mode="whole_lot",
            exit_mode="fixed", bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        if h == 5 and "_daily_rets" in res_raw:
            p_wl = res_raw.pop("_daily_rets")
        horizons_res[f"T+{h}"] = res_raw

        horizons_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="fixed",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )

        res_10m = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=cfg_10m,
            avoid_bear=False, return_daily_rets=(h == 5), sizing_mode="whole_lot_10m",
            exit_mode="fixed", bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        if h == 5 and "_daily_rets" in res_10m:
            p_10m = res_10m.pop("_daily_rets")
        horizons_10m[f"T+{h}"] = res_10m

        horizons_10m_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=cfg_10m,
            avoid_bear=True, sizing_mode="whole_lot_10m", exit_mode="fixed",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )

        res_research = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=False, return_daily_rets=(h == 5), sizing_mode="research_equal",
            exit_mode="fixed", bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        if h == 5 and "_daily_rets" in res_research:
            p_re = res_research.pop("_daily_rets")
        horizons_research[f"T+{h}"] = res_research

        horizons_research_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=True, sizing_mode="research_equal", exit_mode="fixed",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )

        # v4.0 移動停利模式（初始保護 -8%、自波段高點回落 -10% 出場、無獲利天花板）
        horizons_trailing[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=False, sizing_mode="whole_lot", exit_mode="trailing",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_trailing_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="trailing",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_trailing_10m[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=cfg_10m,
            avoid_bear=False, sizing_mode="whole_lot_10m", exit_mode="trailing",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_trailing_10m_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=cfg_10m,
            avoid_bear=True, sizing_mode="whole_lot_10m", exit_mode="trailing",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_trailing_research[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=False, sizing_mode="research_equal", exit_mode="trailing",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_trailing_research_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["stop_loss_pct"],
            take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
            avoid_bear=True, sizing_mode="research_equal", exit_mode="trailing",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )

        # v5.7 寬幅災難停損無封頂模式（時間出場＋-20% 災難停損、無 +15% 停利封頂）
        horizons_catastrophe_sl20[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=cat20_sl,
            take_profit_pct=None, cfg=base_cfg,
            avoid_bear=False, sizing_mode="whole_lot", exit_mode="catastrophe_sl20",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_catastrophe_sl20_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=cat20_sl,
            take_profit_pct=None, cfg=base_cfg,
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="catastrophe_sl20",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_catastrophe_sl20_10m[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=cat20_sl,
            take_profit_pct=None, cfg=cfg_10m,
            avoid_bear=False, sizing_mode="whole_lot_10m", exit_mode="catastrophe_sl20",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_catastrophe_sl20_10m_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=cat20_sl,
            take_profit_pct=None, cfg=cfg_10m,
            avoid_bear=True, sizing_mode="whole_lot_10m", exit_mode="catastrophe_sl20",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_catastrophe_sl20_research[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=cat20_sl,
            take_profit_pct=None, cfg=base_cfg,
            avoid_bear=False, sizing_mode="research_equal", exit_mode="catastrophe_sl20",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )
        horizons_catastrophe_sl20_research_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=cat20_sl,
            take_profit_pct=None, cfg=base_cfg,
            avoid_bear=True, sizing_mode="research_equal", exit_mode="catastrophe_sl20",
            bench_daily=bench_daily, corp_actions=corp_actions,
            turnover5_table=turnover5_table,
        )

        # v5.0.1 7-10-5 發動日模式（含預計算 ma5_table 加速＋同倉分批合併統計＋含／不含空手避險濾網全聯動＋盤後籌碼前視標記）
        horizons_r7105[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["r7105_hard_sl_pct"],
            take_profit_pct=base_cfg["r7105_tp_pct"], cfg=base_cfg,
            avoid_bear=False, sizing_mode="whole_lot", exit_mode="r7105", bench_daily=bench_daily,
            ma5_table=ma5_table, corp_actions=corp_actions, turnover5_table=turnover5_table,
            uses_post_close_data=uses_pc_flag,
        )
        horizons_r7105_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["r7105_hard_sl_pct"],
            take_profit_pct=base_cfg["r7105_tp_pct"], cfg=base_cfg,
            avoid_bear=True, sizing_mode="whole_lot", exit_mode="r7105", bench_daily=bench_daily,
            ma5_table=ma5_table, corp_actions=corp_actions, turnover5_table=turnover5_table,
            uses_post_close_data=uses_pc_flag,
        )
        horizons_r7105_10m[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["r7105_hard_sl_pct"],
            take_profit_pct=base_cfg["r7105_tp_pct"], cfg=cfg_10m,
            avoid_bear=False, sizing_mode="whole_lot_10m", exit_mode="r7105", bench_daily=bench_daily,
            ma5_table=ma5_table, corp_actions=corp_actions, turnover5_table=turnover5_table,
            uses_post_close_data=uses_pc_flag,
        )
        horizons_r7105_10m_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["r7105_hard_sl_pct"],
            take_profit_pct=base_cfg["r7105_tp_pct"], cfg=cfg_10m,
            avoid_bear=True, sizing_mode="whole_lot_10m", exit_mode="r7105", bench_daily=bench_daily,
            ma5_table=ma5_table, corp_actions=corp_actions, turnover5_table=turnover5_table,
            uses_post_close_data=uses_pc_flag,
        )
        horizons_r7105_research[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["r7105_hard_sl_pct"],
            take_profit_pct=base_cfg["r7105_tp_pct"], cfg=base_cfg,
            avoid_bear=False, sizing_mode="research_equal", exit_mode="r7105", bench_daily=bench_daily,
            ma5_table=ma5_table, corp_actions=corp_actions, turnover5_table=turnover5_table,
            uses_post_close_data=uses_pc_flag,
        )
        horizons_r7105_research_filtered[f"T+{h}"] = simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=h, stop_loss_pct=base_cfg["r7105_hard_sl_pct"],
            take_profit_pct=base_cfg["r7105_tp_pct"], cfg=base_cfg,
            avoid_bear=True, sizing_mode="research_equal", exit_mode="r7105", bench_daily=bench_daily,
            ma5_table=ma5_table, corp_actions=corp_actions, turnover5_table=turnover5_table,
            uses_post_close_data=uses_pc_flag,
        )

    heatmap_rows = []
    for sl in sl_grid:
        row_vals = []
        for h in h_grid:
            if sl == base_cfg["stop_loss_pct"]:
                r = horizons_res[f"T+{h}"]
            else:
                r = simulate_strategy(
                    dates, market_data, regime, bench_ret, signals[sid],
                    horizon=h, stop_loss_pct=sl,
                    take_profit_pct=base_cfg["take_profit_pct"], cfg=base_cfg,
                    sizing_mode="whole_lot", exit_mode="fixed", bench_daily=bench_daily,
                    corp_actions=corp_actions, turnover5_table=turnover5_table,
                )
            row_vals.append({"ret": r["total_ret_pct"], "mdd": r["mdd_pct"], "trades": r["trades"]})
        heatmap_rows.append({"stop_loss": sl, "cells": row_vals})

    # v5.7 出場變體與風控參數敏感度矩陣（T+60・avoid_bear=True・9 組對照含無 +15% 封頂寬停損 -15%/-20% 與精確 2× 滑價重跑，僅寫入 details/<sid>.json）
    risk_sensitivity = compute_risk_sensitivity(
        dates, market_data, regime, bench_ret, signals[sid], base_cfg,
        bench_daily=bench_daily, corp_actions=corp_actions,
        turnover5_table=turnover5_table, atr14_table=atr14_table,
        reused={
            "fixed_sl7": horizons_filtered.get("T+60"),
            "trailing_10": horizons_trailing_filtered.get("T+60"),
            "catastrophe_sl20": horizons_catastrophe_sl20_filtered.get("T+60"),
        },
        horizon=60,
        avoid_bear=True,
    )

    strat_out = {
        **meta,
        "horizons": horizons_res,
        "horizons_filtered": horizons_filtered,
        "horizons_10m": horizons_10m,
        "horizons_10m_filtered": horizons_10m_filtered,
        "horizons_research": horizons_research,
        "horizons_research_filtered": horizons_research_filtered,
        "horizons_trailing": horizons_trailing,
        "horizons_trailing_filtered": horizons_trailing_filtered,
        "horizons_trailing_10m": horizons_trailing_10m,
        "horizons_trailing_10m_filtered": horizons_trailing_10m_filtered,
        "horizons_trailing_research": horizons_trailing_research,
        "horizons_trailing_research_filtered": horizons_trailing_research_filtered,
        "horizons_catastrophe_sl20": horizons_catastrophe_sl20,
        "horizons_catastrophe_sl20_filtered": horizons_catastrophe_sl20_filtered,
        "horizons_catastrophe_sl20_10m": horizons_catastrophe_sl20_10m,
        "horizons_catastrophe_sl20_10m_filtered": horizons_catastrophe_sl20_10m_filtered,
        "horizons_catastrophe_sl20_research": horizons_catastrophe_sl20_research,
        "horizons_catastrophe_sl20_research_filtered": horizons_catastrophe_sl20_research_filtered,
        "horizons_r7105": horizons_r7105,
        "horizons_r7105_filtered": horizons_r7105_filtered,
        "horizons_r7105_10m": horizons_r7105_10m,
        "horizons_r7105_10m_filtered": horizons_r7105_10m_filtered,
        "horizons_r7105_research": horizons_r7105_research,
        "horizons_r7105_research_filtered": horizons_r7105_research_filtered,
        "heatmap": {"x_labels": [f"T+{h}" for h in h_grid], "rows": heatmap_rows},
        "risk_sensitivity": risk_sensitivity,
    }
    return strat_out, p_wl, p_10m, p_re


def main() -> None:
    parser = argparse.ArgumentParser(description=f"台股籌碼與分點回測引擎 (v{ENGINE_VERSION})")
    parser.add_argument("--history-dir", type=Path, default=HISTORY_DIR, help="歷史行情目錄")
    parser.add_argument("--output-dir", type=Path, default=RESULTS_DIR, help="報表輸出目錄")
    parser.add_argument("--api-dir", type=Path, default=None, help="唯讀 API JSON 輸出目錄")
    parser.add_argument("--corp-actions", type=Path, default=CORP_ACTIONS_FILE, help="官方除權息減資 JSON 路徑")
    parser.add_argument("--no-corp-actions", action="store_true", help="停用除權息減資事件（僅供前後對照實測）")
    parser.add_argument("--workers", type=int, default=0, help="平行進程數（0=POSIX 長歷史自動最多 4 核心）")
    args = parser.parse_args()

    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.api_dir is not None:
        api_dir: Path = args.api_dir
    elif out_dir.resolve() == RESULTS_DIR.resolve():
        api_dir = API_DIR
    else:
        api_dir = out_dir.parent / "api"
    api_dir.mkdir(parents=True, exist_ok=True)

    index_file = out_dir / "summary_index.json"
    details_dir = out_dir / "details"
    portfolio_file = out_dir / "portfolio.json"
    sandbox_file = out_dir / "sandbox_pool.json"
    scorecard_api_file = api_dir / "strategy_scorecard_api.json"

    dates, market_data, extra_days = load_all_history(args.history_dir)
    if args.no_corp_actions:
        corp_actions, corp_meta = {}, {
            "loaded": False,
            "events_count": 0,
            "effective_events": 0,
            "par_value_split_count": 0,
            "date_range": [],
        }
    else:
        corp_actions, corp_meta = load_corp_actions(args.corp_actions)

    target_days = 1940
    date_range = [dates[0], dates[-1]] if dates else []
    span_years = compute_span_years(date_range, len(dates))
    data_health = {
        "days_count": len(dates),
        "target_days": target_days,
        "five_year_target": 1220,
        "two_year_target": 490,
        "one_year_target": 245,
        "target_start_date": "2019-01-01",
        "progress_pct": min(100, round(len(dates) / target_days * 100, 1)) if target_days else 0,
        "extra_days_count": extra_days,
        "date_range": date_range,
    }

    if len(dates) < 25:
        out = {
            "engine_version": ENGINE_VERSION,
            "data_version": DATA_VERSION,
            "schema": "split_v50",
            "generated_at": datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M"),
            "is_demo": False,
            "ready": False,
            "days_count": len(dates),
            "span_years": span_years,
            "date_range": data_health["date_range"],
            "data_health": data_health,
            "corp_actions_meta": corp_meta,
            "message": f"目前僅累積 {len(dates)} 個交易日，至少需 25 個交易日才能計算策略回測。",
            "config": DEFAULT_CONFIG,
            "strategies": [],
        }
        index_file.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(out["message"])
        return

    ca_label = (
        f"官方事件 {corp_meta['events_count']} 筆（含變更面額 {corp_meta.get('par_value_split_count', 0)} 筆）"
        if corp_meta.get("loaded")
        else "降級 ±10.5% 安全網"
    )
    print(f"載入 {len(dates)} 個交易日（進階欄位 {extra_days} 天｜{ca_label}），開始計算 v{ENGINE_VERSION} 三口徑 {len(STRATEGIES_META)} 策略回測...")
    unrecorded_warnings = detect_unrecorded_split_warnings(dates, market_data, corp_actions=corp_actions)
    corp_meta["unrecorded_split_warnings_count"] = len(unrecorded_warnings)
    if unrecorded_warnings:
        print(f"[告警] 偵測到 {len(unrecorded_warnings)} 筆疑似未收錄之大幅折價跳空（已啟用 last_valid_close 安全網保護）：")
        for w in unrecorded_warnings[:30]:
            shift_note = f"（疑颱風順延，前事件 {w['shifted_ca_date']}）" if w.get("shifted_ca_date") else ""
            print(
                f"  - {w['date']} {w['code']} {w['name']}：前有效收盤 {w['prev_date']}={w['prev_close']:.2f} "
                f"→ 開 {w['open']:.2f} / 收 {w['close']:.2f}（間隔 {w['gap_days']} 日｜開盤 {w['gap_pct']:.1f}%｜估算倍數 {w['implied_ratio']}x）{shift_note}"
            )
    regime, bench_ret, bench_daily = build_market_regime_and_benchmark(dates, market_data)
    rs_table = precompute_rs_rating_table(dates, market_data, corp_actions=corp_actions)
    turnover5_table = precompute_turnover5_table(dates, market_data)
    atr14_table = precompute_atr14_table(dates, market_data, corp_actions=corp_actions)
    signals, sandbox_rows = precompute_signals_and_sandbox(
        dates, market_data, DEFAULT_CONFIG, rs_table=rs_table, corp_actions=corp_actions
    )
    ma5_table = precompute_ma5_table(dates, market_data, corp_actions=corp_actions)

    sl_grid = [-4.0, -7.0, -10.0, -15.0]
    h_grid = DEFAULT_CONFIG["horizons"]
    cfg_10m = {**DEFAULT_CONFIG, "initial_capital": int(DEFAULT_CONFIG.get("capital_10m", 10_000_000))}
    meta_by_id = {m["id"]: m for m in STRATEGIES_META}

    if args.workers > 0:
        workers = args.workers
    elif os.name == "posix" and len(dates) >= 200:
        workers = min(4, os.cpu_count() or 1)
    else:
        workers = 1

    _RUN_CTX.clear()
    _RUN_CTX.update({
        "dates": dates,
        "market_data": market_data,
        "regime": regime,
        "bench_ret": bench_ret,
        "bench_daily": bench_daily,
        "signals": signals,
        "corp_actions": corp_actions,
        "turnover5_table": turnover5_table,
        "atr14_table": atr14_table,
        "ma5_table": ma5_table,
        "sl_grid": sl_grid,
        "h_grid": h_grid,
        "base_cfg": DEFAULT_CONFIG,
        "cfg_10m": cfg_10m,
    })

    strategies_out = []
    portfolio_series: dict[str, list[float]] = {}
    portfolio_series_10m: dict[str, list[float]] = {}
    portfolio_series_research: dict[str, list[float]] = {}

    try:
        if workers > 1 and os.name == "posix":
            print(f"啟用 fork 多進程平行模擬（workers={workers}）...")
            mp_ctx = mp.get_context("fork")
            with mp_ctx.Pool(processes=workers) as pool:
                bundles = pool.map(_compute_single_strategy_bundle, STRATEGIES_META)
        else:
            bundles = [_compute_single_strategy_bundle(meta) for meta in STRATEGIES_META]
    finally:
        _RUN_CTX.clear()

    for strat_out, p_wl, p_10m, p_re in bundles:
        sid = strat_out["id"]
        strategies_out.append(strat_out)
        if p_wl:
            portfolio_series[sid] = p_wl
        if p_10m:
            portfolio_series_10m[sid] = p_10m
        if p_re:
            portfolio_series_research[sid] = p_re

    # v5.3 跨全 19 策略 × 8 持有期執行 Benjamini-Hochberg FDR 多重檢定校正
    apply_fdr_correction(strategies_out)

    # v4.0 精準 1-to-1 走勢圖對齊與瘦身：從降採樣曲線抽出共享 chart_dates 與 benchmark_curve
    sample_ec = strategies_out[0]["horizons"]["T+5"]["equity_curve"] if strategies_out else []
    chart_dates = [pt["date"] for pt in sample_ec] if (sample_ec and isinstance(sample_ec[0], dict)) else dates
    benchmark_curve = [pt["bench_pct"] for pt in sample_ec] if (sample_ec and isinstance(sample_ec[0], dict)) else [bench_ret.get(d, 0.0) for d in dates]

    for s_obj in strategies_out:
        for m_key in HORIZON_BUCKET_KEYS:
            for _hk, h_obj in s_obj.get(m_key, {}).items():
                ec = h_obj.get("equity_curve")
                if ec and isinstance(ec[0], dict):
                    h_obj["equity_curve"] = [[pt["ret_pct"], pt["dd_pct"]] for pt in ec]

    strategy_ids = [m["id"] for m in STRATEGIES_META]
    corr_wl, vol_wl = compute_correlation_matrix_and_vol(strategy_ids, portfolio_series)
    corr_10m, vol_10m = compute_correlation_matrix_and_vol(strategy_ids, portfolio_series_10m)
    corr_re, vol_re = compute_correlation_matrix_and_vol(strategy_ids, portfolio_series_research)

    generated_at = datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M")
    latest_regime_zh = regime.get(dates[-1], "盤整") if dates else "盤整"
    latest_regime_en = REGIME_ZH_TO_EN.get(latest_regime_zh, "sideways")
    out_full = {
        "engine_version": ENGINE_VERSION,
        "data_version": DATA_VERSION,
        "generated_at": generated_at,
        "is_demo": False,
        "ready": True,
        "days_count": len(dates),
        "span_years": span_years,
        "date_range": date_range,
        "current_regime": latest_regime_en,
        "current_regime_zh": latest_regime_zh,
        "data_health": data_health,
        "corp_actions_meta": corp_meta,
        "benchmark_total_ret": bench_ret.get(dates[-1], 0.0),
        "chart_dates": chart_dates,
        "benchmark_curve": benchmark_curve,
        "config": DEFAULT_CONFIG,
        "portfolio": {
            "horizon": "T+5",
            "strategy_ids": strategy_ids,
            "dates": dates,
            "benchmark_daily_rets": bench_daily,
            "strategy_daily_rets": portfolio_series,
            "strategy_daily_rets_by_mode": {
                "whole_lot": portfolio_series,
                "whole_lot_10m": portfolio_series_10m,
                "research_equal": portfolio_series_research,
            },
            "correlation_matrix": corr_wl,
            "annual_vol": vol_wl,
            "correlation_matrix_by_mode": {
                "whole_lot": corr_wl,
                "whole_lot_10m": corr_10m,
                "research_equal": corr_re,
            },
            "annual_vol_by_mode": {
                "whole_lot": vol_wl,
                "whole_lot_10m": vol_10m,
                "research_equal": vol_re,
            },
        },
        "strategies": strategies_out,
    }

    # v5.3 拆分寫出（不再產出 14 MB 舊 summary.json）＋ 產出含精確 2× 滑價與前 5 股集中度之輕量 API
    summary_index, details_map, portfolio_doc = build_split_outputs(out_full)
    index_file.write_text(json.dumps(summary_index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    details_dir.mkdir(parents=True, exist_ok=True)
    for sid, detail_obj in details_map.items():
        (details_dir / f"{sid}.json").write_text(
            json.dumps(detail_obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
    portfolio_file.write_text(json.dumps(portfolio_doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def _exact_2x_runner(
        sid: str, sizing_mode: str, exit_mode: str, avoid_bear: bool, horizon_int: int
    ) -> dict[str, Any]:
        base_cfg = cfg_10m if sizing_mode == "whole_lot_10m" else DEFAULT_CONFIG
        cfg_2x = {**base_cfg, "slippage": float(base_cfg.get("slippage", 0.002)) * 2.0}
        if exit_mode == "r7105":
            sl_val = DEFAULT_CONFIG["r7105_hard_sl_pct"]
            tp_val: float | None = DEFAULT_CONFIG["r7105_tp_pct"]
        elif exit_mode == "catastrophe_sl20":
            sl_val = DEFAULT_CONFIG["catastrophe_sl20_pct"]
            tp_val = None
        elif exit_mode == "catastrophe_sl15":
            sl_val = DEFAULT_CONFIG["catastrophe_sl15_pct"]
            tp_val = None
        else:
            sl_val = DEFAULT_CONFIG["stop_loss_pct"]
            tp_val = DEFAULT_CONFIG["take_profit_pct"]
        uses_pc = bool(meta_by_id.get(sid, {}).get("uses_post_close_data", False))
        return simulate_strategy(
            dates, market_data, regime, bench_ret, signals[sid],
            horizon=horizon_int, stop_loss_pct=sl_val, take_profit_pct=tp_val, cfg=cfg_2x,
            avoid_bear=avoid_bear, sizing_mode=sizing_mode, exit_mode=exit_mode,
            bench_daily=bench_daily, ma5_table=ma5_table if exit_mode == "r7105" else None,
            corp_actions=corp_actions, turnover5_table=turnover5_table,
            atr14_table=atr14_table if exit_mode.startswith("atr_") else None,
            uses_post_close_data=uses_pc,
        )

    scorecard_api = build_strategy_scorecard_api(out_full, exact_2x_runner=_exact_2x_runner)
    scorecard_api_file.write_text(
        json.dumps(scorecard_api, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    # v5.1 真 90 天緊湊沙盒（無 6,000 筆截斷，含策略遮罩 sm、RS 評級 rs 與多空環境 date_regimes）
    sandbox_payload = build_compact_sandbox_payload(
        sandbox_rows,
        engine_version=ENGINE_VERSION,
        data_version=DATA_VERSION,
        generated_at=generated_at,
        date_regimes=regime,
        strategy_ids=strategy_ids,
    )
    sandbox_file.write_text(json.dumps(sandbox_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(
        f"v{ENGINE_VERSION} 三口徑 {len(STRATEGIES_META)} 策略回測完成！"
        f"索引：{index_file}｜明細：{details_dir} ({len(details_map)} 檔)｜組合：{portfolio_file}｜"
        f"API：{scorecard_api_file}｜沙盒池：{sandbox_payload['total_signals']} 筆（{sandbox_payload['trading_days']} 個交易日）"
    )


if __name__ == "__main__":
    main()
