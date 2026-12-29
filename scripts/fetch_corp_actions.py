#!/usr/bin/env python3
"""
軌道 A（v5.6）：官方 8 年（2019–2026）上市櫃除權息、減資恢復買賣與變更面額換發新股（par_value_split）抓取腳本（100% 免費官方 API）

抓取 6 支官方端點：
  1. 證交所除權息結果：GET  https://www.twse.com.tw/rwd/zh/exRight/TWT49U
  2. 櫃買除權息結果：  POST https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ
  3. 證交所減資恢復買賣：GET  https://www.twse.com.tw/rwd/zh/reducation/TWTAUU
  4. 櫃買減資恢復買賣：  POST https://www.tpex.org.tw/www/zh-tw/bulletin/revivt
  5. 證交所變更股票面額：GET  https://www.twse.com.tw/rwd/zh/change/TWTB8U
  6. 櫃買變更股票面額：  POST https://www.tpex.org.tw/www/zh-tw/bulletin/pvChgRslt

另內建經官方公告與歷史報價交叉驗證之 PAR_VALUE_SPLITS 基準表（2019–2026 共 25 筆），確保離線或 API 暫時異常時仍完整覆蓋。
輸出格式：data/corp_actions.json（可用 --output 指定測試路徑；ex_dividend stock_div 維持「每股配股比率」向下相容 tw-fundamental-lab v2.0）。
支援 --incremental（既有檔含 >=3 個年度、最早事件年份 <= start_year 且已收錄 par_value_split 時僅抓當年與前一年並合併；否則自動全量補齊）。
網路異常時保留既有檔且不中斷主流程。
"""

from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ENGINE_VERSION = "5.6"
SCHEMA_VERSION = "1.0"
DEFAULT_START_YEAR = 2019

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT_DIR / "data" / "corp_actions.json"

TWSE_EX_URL = "https://www.twse.com.tw/rwd/zh/exRight/TWT49U"
TPEX_EX_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ"
TWSE_RED_URL = "https://www.twse.com.tw/rwd/zh/reducation/TWTAUU"
TPEX_RED_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/revivt"
TWSE_PAR_URL = "https://www.twse.com.tw/rwd/zh/change/TWTB8U"
TPEX_PAR_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/pvChgRslt"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}

VALID_CODE_RE = re.compile(r"^[0-9]{4,6}[A-Z]?$")
TPEX_RATIO_RE = re.compile(r"每[壹一]?仟股換發新股票[^0-9]*([0-9][0-9.,]*)")
TPEX_REFUND_RE = re.compile(r"每股退還股款[^0-9]*([0-9][0-9.,]*)")
TPEX_PAR_RATIO_RE = re.compile(r"變更股票面額換股率[^0-9]*([0-9][0-9.,]*)")

# 經證交所 TWTB8U、櫃買 pvChgRslt 與 data/history 歷史報價交叉驗證之變更面額換發新股基準表（2019–2026 共 25 筆）
# Tuple 格式：(恢復買賣日, 股票代號, 市場, 停止買賣前收盤價, 恢復買賣參考價, 換股率 exchange_ratio)
_PAR_VALUE_SPLIT_SPECS: tuple[tuple[str, str, str, float, float, float], ...] = (
    # TWSE (10)
    ("2020-08-17", "8070", "TWSE", 190.0, 19.0, 10.0),      # 長華*
    ("2021-10-18", "6531", "TWSE", 750.0, 375.0, 2.0),      # 愛普*
    ("2022-07-13", "6415", "TWSE", 2485.0, 621.25, 4.0),    # 矽力*-KY
    ("2024-11-11", "8476", "TWSE", 58.8, 29.4, 2.0),        # 台境*
    ("2025-06-30", "4763", "TWSE", 885.0, 88.5, 10.0),      # 材料*-KY
    ("2025-07-21", "6919", "TWSE", 1215.0, 121.5, 10.0),    # 康霈*
    ("2025-08-25", "2327", "TWSE", 546.0, 136.5, 4.0),      # 國巨*
    ("2025-11-17", "8422", "TWSE", 250.0, 25.0, 10.0),      # 可寧衛*
    ("2026-01-19", "7780", "TWSE", 185.0, 18.5, 10.0),      # 大研生醫*
    ("2026-09-07", "6949", "TWSE", 1490.0, 74.5, 20.0),     # 沛爾*-創
    # TPEx (15)
    ("2019-09-09", "6548", "TPEx", 312.0, 31.2, 10.0),      # 長科*
    ("2022-08-29", "6613", "TPEx", 169.0, 84.5, 2.0),       # 朋億*
    ("2022-09-05", "6548", "TPEx", 90.6, 36.24, 2.5),       # 長科*
    ("2022-09-19", "5536", "TPEx", 206.0, 103.0, 2.0),      # 聖暉*
    ("2022-12-12", "3093", "TPEx", 109.5, 27.38, 4.0),      # 港建*
    ("2024-09-09", "6763", "TPEx", 491.0, 49.1, 10.0),      # 綠界科技*
    ("2024-09-09", "8932", "TPEx", 169.5, 84.75, 2.0),      # 智通*
    ("2024-12-09", "5278", "TPEx", 319.5, 31.95, 10.0),     # 尚凡*
    ("2025-03-31", "5314", "TPEx", 1390.0, 69.5, 20.0),     # 世紀*
    ("2026-03-09", "8932", "TPEx", 199.5, 99.75, 2.0),      # 智通*
    ("2026-04-13", "8937", "TPEx", 145.5, 36.38, 4.0),      # 合騏*
    ("2026-04-20", "3086", "TPEx", 325.0, 32.5, 10.0),      # 華義*
    ("2026-08-10", "5904", "TPEx", 720.0, 72.0, 10.0),      # 寶雅*
    ("2026-08-31", "4747", "TPEx", 56.5, 28.25, 2.0),       # 強生*
    ("2026-12-28", "6870", "TPEx", 531.0, 132.75, 4.0),     # 騰雲*
)


def sleep_polite(min_sec: float = 0.5, max_sec: float = 1.0) -> None:
    time.sleep(random.uniform(min_sec, max_sec))


def parse_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("+", "").replace("%", "")
    if s in ("", "--", "---", "N/A", "NA", "NaN", "X0.00"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_roc_or_iso_date(raw: Any) -> str | None:
    """統一解析民國／西元各種日期格式為 YYYY-MM-DD。"""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None

    # 1. 西元 YYYY-MM-DD or YYYY/MM/DD
    m = re.match(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$", s)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        # 2. 西元 YYYYMMDD（8 碼，首碼 19/20/21）
        m = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
        if m and int(m.group(1)) >= 1990:
            y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            # 3. 民國 YYY年MM月DD日 or YYY/MM/DD or YYY-MM-DD
            m = re.match(r"^(\d{2,3})[年/-](\d{1,2})[月/-](\d{1,2})日?$", s)
            if m:
                y, mo, da = int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))
            else:
                # 4. 民國 7 碼 YYYMMDD（如 TPEx revivt '1130205'）或 6 碼 YYMMDD（如 '990105'）
                m = re.match(r"^(\d{3})(\d{2})(\d{2})$", s)
                if m:
                    y, mo, da = int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))
                else:
                    m = re.match(r"^(\d{2})(\d{2})(\d{2})$", s)
                    if not m:
                        return None
                    y, mo, da = int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))

    if not (1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= da <= 31):
        return None
    try:
        return date(y, mo, da).isoformat()
    except ValueError:
        return None


def _find_col(fields: list[Any], keywords: tuple[str, ...], fallback: int) -> int:
    norm = [str(f).strip() for f in (fields or [])]
    for kw in keywords:
        for i, name in enumerate(norm):
            if name == kw:
                return i
    for kw in keywords:
        for i, name in enumerate(norm):
            if kw in name:
                return i
    return fallback


def _is_valid_code(code: str) -> bool:
    return bool(VALID_CODE_RE.match(code))


def _infer_reduction_terms(pre_close: float, ref_price: float, reason: str) -> tuple[float, float]:
    """
    從減資前後參考價與原因推算 (exchange_ratio, cash_div)：
      - 退還股款：參考價 = (前收 - 每股退還) / r，且每股退還 = (1 - r) * 10（票面 10 元）
        → r = (pre_close - 10) / (ref_price - 10)
      - 彌補虧損（或無法推算）：參考價 = 前收 / r → r = pre_close / ref_price, cash_div = 0
    """
    exchange_ratio = 1.0
    cash_div = 0.0
    if "退還" in reason and pre_close > 10.05 and ref_price > 10.05 and ref_price > pre_close:
        r = (pre_close - 10.0) / (ref_price - 10.0)
        if 0.05 <= r < 0.9999:
            exchange_ratio = round(r, 6)
            cash_div = round((1.0 - r) * 10.0, 6)
        elif pre_close > 0 and ref_price > 0:
            exchange_ratio = round(pre_close / ref_price, 6)
            cash_div = 0.0
    elif pre_close > 0 and ref_price > 0:
        exchange_ratio = round(pre_close / ref_price, 6)
        cash_div = 0.0

    if not (0.02 <= exchange_ratio <= 5.0):
        exchange_ratio = 1.0
    return exchange_ratio, cash_div


def _make_event(
    dt: str,
    code: str,
    market: str,
    ev_type: str,
    cash_div: float,
    stock_div: float,
    pre_close: float,
    ref_price: float,
    exchange_ratio: float = 1.0,
) -> dict[str, Any]:
    return {
        "date": dt,
        "code": code,
        "market": market,
        "type": ev_type,
        "cash_div": round(max(0.0, float(cash_div)), 6),
        "stock_div": round(max(0.0, float(stock_div)), 6),
        "pre_close": round(max(0.0, float(pre_close)), 4),
        "ref_price": round(max(0.0, float(ref_price)), 4),
        "exchange_ratio": round(float(exchange_ratio), 6),
    }


def parse_twse_ex_dividend(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """解析證交所除權息結果表（TWT49U）。"""
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data") or []
    fields = payload.get("fields") or []
    if not rows:
        return []

    i_dt = _find_col(fields, ("資料日期", "除權息日期"), 0)
    i_code = _find_col(fields, ("股票代號", "代號"), 1)
    i_pre = _find_col(fields, ("除權息前收盤價",), 3)
    i_ref = _find_col(fields, ("除權息參考價",), 4)
    i_sum = _find_col(fields, ("權值+息值",), 5)
    i_kind = _find_col(fields, ("權/息",), 6)
    i_ex_ref = _find_col(fields, ("減除股利參考價",), 10)

    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(i_dt, i_code, i_pre, i_ref, i_kind):
            continue
        dt = parse_roc_or_iso_date(row[i_dt])
        code = str(row[i_code]).strip()
        if not dt or not _is_valid_code(code):
            continue

        pre_close = parse_float(row[i_pre]) or 0.0
        ref_price = parse_float(row[i_ref]) or 0.0
        val_sum = parse_float(row[i_sum]) if i_sum < len(row) else None
        ex_div_ref = parse_float(row[i_ex_ref]) if i_ex_ref < len(row) else None
        eff_ref = ex_div_ref if (ex_div_ref is not None and ex_div_ref > 0) else ref_price
        if pre_close <= 0 or eff_ref <= 0:
            continue

        kind = str(row[i_kind]).strip()
        cash_div = 0.0
        stock_div = 0.0
        if kind == "息":
            if val_sum is not None and val_sum > 0 and abs(eff_ref - ref_price) < 0.02:
                cash_div = val_sum
            else:
                cash_div = max(0.0, pre_close - eff_ref)
        elif kind == "權":
            if eff_ref > 0 and pre_close > eff_ref + 1e-6:
                stock_div = pre_close / eff_ref - 1.0
        else:
            # 權息：以「減除股利參考價」精準對應總除權息落差（避免將現金增資誤判為無償配股）
            if eff_ref > 0 and pre_close > eff_ref + 1e-6:
                cash_div = pre_close - eff_ref

        events.append(_make_event(
            dt=dt,
            code=code,
            market="TWSE",
            ev_type="ex_dividend",
            cash_div=cash_div,
            stock_div=stock_div,
            pre_close=pre_close,
            ref_price=eff_ref,
            exchange_ratio=1.0,
        ))
    return events


def parse_tpex_ex_dividend(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """解析櫃買除權息結果表（exDailyQ）。"""
    if not isinstance(payload, dict):
        return []
    tables = payload.get("tables") or []
    if not tables or not isinstance(tables[0], dict):
        return []
    tbl = tables[0]
    rows = tbl.get("data") or []
    fields = tbl.get("fields") or []
    if not rows:
        return []

    i_dt = _find_col(fields, ("除權息日期", "資料日期"), 0)
    i_code = _find_col(fields, ("代號", "股票代號"), 1)
    i_pre = _find_col(fields, ("除權息前收盤價",), 3)
    i_ref = _find_col(fields, ("除權息參考價",), 4)
    i_ex_ref = _find_col(fields, ("減除股利參考價",), 12)
    i_cash = _find_col(fields, ("現金股利",), 13)
    i_stock = _find_col(fields, ("每仟股無償配股", "無償配股"), 14)

    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(i_dt, i_code, i_pre, i_ref):
            continue
        dt = parse_roc_or_iso_date(row[i_dt])
        code = str(row[i_code]).strip()
        if not dt or not _is_valid_code(code):
            continue

        pre_close = parse_float(row[i_pre]) or 0.0
        ref_price = parse_float(row[i_ref]) or 0.0
        ex_div_ref = parse_float(row[i_ex_ref]) if i_ex_ref < len(row) else None
        eff_ref = ex_div_ref if (ex_div_ref is not None and ex_div_ref > 0) else ref_price
        if pre_close <= 0 or eff_ref <= 0:
            continue

        cash_div = max(0.0, (parse_float(row[i_cash]) if i_cash < len(row) else None) or 0.0)
        free_per_1000 = max(0.0, (parse_float(row[i_stock]) if i_stock < len(row) else None) or 0.0)
        stock_div = free_per_1000 / 1000.0

        events.append(_make_event(
            dt=dt,
            code=code,
            market="TPEx",
            ev_type="ex_dividend",
            cash_div=cash_div,
            stock_div=stock_div,
            pre_close=pre_close,
            ref_price=eff_ref,
            exchange_ratio=1.0,
        ))
    return events


def parse_twse_capital_reduction(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """解析證交所減資恢復買賣參考價格表（TWTAUU）。"""
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data") or []
    fields = payload.get("fields") or []
    if not rows:
        return []

    i_dt = _find_col(fields, ("恢復買賣日期",), 0)
    i_code = _find_col(fields, ("股票代號", "代號"), 1)
    i_pre = _find_col(fields, ("停止買賣前收盤價格", "最後交易日之收盤價格"), 3)
    i_ref = _find_col(fields, ("恢復買賣參考價", "減資恢復買賣開始日參考價格"), 4)
    i_reason = _find_col(fields, ("減資原因",), 9)

    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(i_dt, i_code, i_pre, i_ref):
            continue
        dt = parse_roc_or_iso_date(row[i_dt])
        code = str(row[i_code]).strip()
        if not dt or not _is_valid_code(code):
            continue

        pre_close = parse_float(row[i_pre]) or 0.0
        ref_price = parse_float(row[i_ref]) or 0.0
        reason = str(row[i_reason]).strip() if i_reason < len(row) else ""
        if pre_close <= 0 or ref_price <= 0:
            continue

        exchange_ratio, cash_div = _infer_reduction_terms(pre_close, ref_price, reason)
        events.append(_make_event(
            dt=dt,
            code=code,
            market="TWSE",
            ev_type="capital_reduction",
            cash_div=cash_div,
            stock_div=0.0,
            pre_close=pre_close,
            ref_price=ref_price,
            exchange_ratio=exchange_ratio,
        ))
    return events


def parse_tpex_capital_reduction(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """解析櫃買減資恢復買賣參考價格表（revivt），優先從詳細資料 HTML 提取精準換股率與退還現金。"""
    if not isinstance(payload, dict):
        return []
    tables = payload.get("tables") or []
    if not tables or not isinstance(tables[0], dict):
        return []
    tbl = tables[0]
    rows = tbl.get("data") or []
    fields = tbl.get("fields") or []
    if not rows:
        return []

    i_dt = _find_col(fields, ("恢復買賣日期",), 0)
    i_code = _find_col(fields, ("股票代號", "代號"), 1)
    i_pre = _find_col(fields, ("最後交易日之收盤價格", "停止買賣前收盤價格"), 3)
    i_ref = _find_col(fields, ("減資恢復買賣開始日參考價格", "恢復買賣參考價"), 4)
    i_reason = _find_col(fields, ("減資原因",), 9)
    i_detail = _find_col(fields, ("詳細資料",), 10)

    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(i_dt, i_code, i_pre, i_ref):
            continue
        dt = parse_roc_or_iso_date(row[i_dt])
        code = str(row[i_code]).strip()
        if not dt or not _is_valid_code(code):
            continue

        pre_close = parse_float(row[i_pre]) or 0.0
        ref_price = parse_float(row[i_ref]) or 0.0
        reason = str(row[i_reason]).strip() if i_reason < len(row) else ""
        detail_html = html.unescape(str(row[i_detail])) if i_detail < len(row) else ""
        if pre_close <= 0 or ref_price <= 0:
            continue

        exchange_ratio: float | None = None
        cash_div: float | None = None
        m_ratio = TPEX_RATIO_RE.search(detail_html)
        if m_ratio:
            val = parse_float(m_ratio.group(1))
            if val is not None and val > 0:
                cand = val / 1000.0
                if 0.02 <= cand <= 5.0:
                    exchange_ratio = round(cand, 6)
        m_refund = TPEX_REFUND_RE.search(detail_html)
        if m_refund:
            val = parse_float(m_refund.group(1))
            if val is not None and val >= 0:
                cash_div = round(val, 6)

        if exchange_ratio is None:
            fb_ratio, fb_cash = _infer_reduction_terms(pre_close, ref_price, reason)
            exchange_ratio = fb_ratio
            if cash_div is None:
                cash_div = fb_cash
        elif cash_div is None:
            cash_div = 0.0

        events.append(_make_event(
            dt=dt,
            code=code,
            market="TPEx",
            ev_type="capital_reduction",
            cash_div=cash_div,
            stock_div=0.0,
            pre_close=pre_close,
            ref_price=ref_price,
            exchange_ratio=exchange_ratio,
        ))
    return events


def _normalize_par_split_ratio(raw_ratio: float) -> float:
    """正規化變更面額換股率（處理參考價兩位小數四捨五入誤差，如 109.50 / 27.38 -> 4.0）。"""
    if raw_ratio >= 1.0:
        snapped = round(raw_ratio * 2.0) / 2.0
        if abs(raw_ratio - snapped) <= 0.002:
            return round(snapped, 6)
    return round(raw_ratio, 6)


PAR_VALUE_SPLITS: list[dict[str, Any]] = [
    _make_event(
        dt=dt,
        code=code,
        market=market,
        ev_type="par_value_split",
        cash_div=0.0,
        stock_div=0.0,
        pre_close=pre_close,
        ref_price=ref_price,
        exchange_ratio=exchange_ratio,
    )
    for dt, code, market, pre_close, ref_price, exchange_ratio in _PAR_VALUE_SPLIT_SPECS
]


def get_seed_par_value_splits(
    start_year: int = DEFAULT_START_YEAR,
    end_year: int = 9999,
) -> list[dict[str, Any]]:
    """回傳指定年度範圍內之已驗證變更面額基準事件（淺拷貝，避免外部異動）。"""
    out: list[dict[str, Any]] = []
    for ev in PAR_VALUE_SPLITS:
        yr_str = str(ev.get("date", ""))[:4]
        if yr_str.isdigit() and start_year <= int(yr_str) <= end_year:
            out.append(dict(ev))
    return out


def parse_twse_par_value_split(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """解析證交所變更股票面額恢復買賣參考價格表（TWTB8U）。"""
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data") or []
    fields = payload.get("fields") or []
    if not rows:
        return []

    i_dt = _find_col(fields, ("恢復買賣日期",), 0)
    i_code = _find_col(fields, ("股票代號", "代號"), 1)
    i_pre = _find_col(fields, ("停止買賣前收盤價格", "最後交易日之收盤價格"), 3)
    i_ref = _find_col(fields, ("恢復買賣參考價", "恢復買賣開始參考價"), 4)

    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(i_dt, i_code, i_pre, i_ref):
            continue
        dt = parse_roc_or_iso_date(row[i_dt])
        code = str(row[i_code]).strip()
        if not dt or not _is_valid_code(code):
            continue
        pre_close = parse_float(row[i_pre]) or 0.0
        ref_price = parse_float(row[i_ref]) or 0.0
        if pre_close <= 0 or ref_price <= 0:
            continue
        ratio = _normalize_par_split_ratio(pre_close / ref_price)
        if not (0.05 <= ratio <= 100.0) or abs(ratio - 1.0) <= 1e-4:
            continue
        events.append(_make_event(
            dt=dt,
            code=code,
            market="TWSE",
            ev_type="par_value_split",
            cash_div=0.0,
            stock_div=0.0,
            pre_close=pre_close,
            ref_price=ref_price,
            exchange_ratio=ratio,
        ))
    return events


def parse_tpex_par_value_split(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """解析櫃買變更股票面額恢復買賣參考價格表（pvChgRslt），優先從詳細資料提取精準換股率。"""
    if not isinstance(payload, dict):
        return []
    tables = payload.get("tables") or []
    if not tables or not isinstance(tables[0], dict):
        return []
    tbl = tables[0]
    rows = tbl.get("data") or []
    fields = tbl.get("fields") or []
    if not rows:
        return []

    i_dt = _find_col(fields, ("恢復買賣日期",), 0)
    i_code = _find_col(fields, ("證券代號", "股票代號", "代號"), 1)
    i_pre = _find_col(fields, ("最後交易日之收盤價格", "停止買賣前收盤價格"), 3)
    i_ref = _find_col(fields, ("恢復買賣開始參考價", "恢復買賣參考價"), 4)
    i_detail = _find_col(fields, ("詳細資料",), 8)

    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= max(i_dt, i_code, i_pre, i_ref):
            continue
        dt = parse_roc_or_iso_date(row[i_dt])
        code = str(row[i_code]).strip()
        if not dt or not _is_valid_code(code):
            continue
        pre_close = parse_float(row[i_pre]) or 0.0
        ref_price = parse_float(row[i_ref]) or 0.0
        if pre_close <= 0 or ref_price <= 0:
            continue

        detail_html = html.unescape(str(row[i_detail])) if i_detail < len(row) else ""
        ratio: float | None = None
        m_ratio = TPEX_PAR_RATIO_RE.search(detail_html)
        if m_ratio:
            val = parse_float(m_ratio.group(1))
            if val is not None and 0.05 <= val <= 100.0 and abs(val - 1.0) > 1e-4:
                ratio = round(val, 6)
        if ratio is None:
            cand = _normalize_par_split_ratio(pre_close / ref_price)
            if 0.05 <= cand <= 100.0 and abs(cand - 1.0) > 1e-4:
                ratio = cand
        if ratio is None:
            continue

        events.append(_make_event(
            dt=dt,
            code=code,
            market="TPEx",
            ev_type="par_value_split",
            cash_div=0.0,
            stock_div=0.0,
            pre_close=pre_close,
            ref_price=ref_price,
            exchange_ratio=ratio,
        ))
    return events


def fetch_json_with_retry(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    method: str = "GET",
    form_data: dict[str, Any] | None = None,
    timeout: int = 20,
) -> tuple[str, dict[str, Any] | None]:
    """回傳 ('ok', json_dict) 或 ('error', None)。"""
    backoff = [3, 8]
    is_post = method.upper() == "POST"
    hdrs = dict(HEADERS)
    if is_post:
        hdrs["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        hdrs["X-Requested-With"] = "XMLHttpRequest"

    for attempt in range(len(backoff) + 1):
        try:
            if is_post:
                resp = session.post(url, data=form_data, params=params, headers=hdrs, timeout=timeout)
            else:
                resp = session.get(url, params=params, headers=hdrs, timeout=timeout)
            if resp.status_code == 200:
                text = resp.text.strip()
                if not text:
                    return "error", None
                return "ok", resp.json()
            if resp.status_code in (403, 429, 500, 502, 503, 504, 522, 524) and attempt < len(backoff):
                wait = backoff[attempt] + random.uniform(0.5, 2.0)
                print(f"  [重試] HTTP {resp.status_code}，等待 {wait:.1f} 秒：{url}")
                time.sleep(wait)
                continue
            print(f"  [失敗] HTTP {resp.status_code}：{url}")
            return "error", None
        except (requests.RequestException, ValueError) as exc:
            if attempt < len(backoff):
                wait = backoff[attempt] + random.uniform(0.5, 2.0)
                print(f"  [重試] 連線例外 ({exc})，等待 {wait:.1f} 秒")
                time.sleep(wait)
            else:
                print(f"  [失敗] 無法取得：{url} ({exc})")
                return "error", None
    return "error", None


def merge_events(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """依 (date, code, type) 去重合併並排序。"""
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for ev in existing:
        if not isinstance(ev, dict):
            continue
        key = (str(ev.get("date", "")), str(ev.get("code", "")), str(ev.get("type", "")))
        if all(key):
            merged[key] = ev
    for ev in incoming:
        if not isinstance(ev, dict):
            continue
        key = (str(ev.get("date", "")), str(ev.get("code", "")), str(ev.get("type", "")))
        if all(key):
            merged[key] = ev
    return [merged[k] for k in sorted(merged.keys())]


def load_existing_file(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        events = obj.get("events") if isinstance(obj, dict) else None
        return events if isinstance(events, list) else []
    except Exception as exc:
        print(f"[警告] 讀取既有 {path} 失敗：{exc}")
        return []


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def fetch_corp_actions_range(
    years: list[int],
    session: requests.Session | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int], int, int]:
    """抓取 6 支官方 API（除權息／減資／變更面額），回傳 (events, counts_by_api, ok_calls, failed_calls)。"""
    own_session = session is None
    sess = session or requests.Session()
    collected: list[dict[str, Any]] = []
    counts = {
        "twse_ex_dividend": 0,
        "tpex_ex_dividend": 0,
        "twse_capital_reduction": 0,
        "tpex_capital_reduction": 0,
        "twse_par_value_split": 0,
        "tpex_par_value_split": 0,
    }
    ok_calls = 0
    failed_calls = 0

    try:
        for yr in years:
            # 1. TWSE 除權息 TWT49U
            st, data = fetch_json_with_retry(
                sess,
                TWSE_EX_URL,
                params={"startDate": f"{yr}0101", "endDate": f"{yr}1231", "response": "json"},
                method="GET",
            )
            if st == "ok":
                ok_calls += 1
                evs = parse_twse_ex_dividend(data)
                counts["twse_ex_dividend"] += len(evs)
                collected.extend(evs)
                print(f"  [{yr}] TWSE TWT49U 除權息：{len(evs)} 筆")
            else:
                failed_calls += 1
            sleep_polite()

            # 2. TPEx 除權息 exDailyQ
            st, data = fetch_json_with_retry(
                sess,
                TPEX_EX_URL,
                method="POST",
                form_data={"startDate": f"{yr}/01/01", "endDate": f"{yr}/12/31", "code": "", "response": "json"},
            )
            if st == "ok":
                ok_calls += 1
                evs = parse_tpex_ex_dividend(data)
                counts["tpex_ex_dividend"] += len(evs)
                collected.extend(evs)
                print(f"  [{yr}] TPEx exDailyQ 除權息：{len(evs)} 筆")
            else:
                failed_calls += 1
            sleep_polite()

            # 3. TWSE 減資恢復買賣 TWTAUU
            st, data = fetch_json_with_retry(
                sess,
                TWSE_RED_URL,
                params={"startDate": f"{yr}0101", "endDate": f"{yr}1231", "response": "json"},
                method="GET",
            )
            if st == "ok":
                ok_calls += 1
                evs = parse_twse_capital_reduction(data)
                counts["twse_capital_reduction"] += len(evs)
                collected.extend(evs)
                print(f"  [{yr}] TWSE TWTAUU 減資：{len(evs)} 筆")
            else:
                failed_calls += 1
            sleep_polite()

            # 4. TPEx 減資恢復買賣 revivt
            st, data = fetch_json_with_retry(
                sess,
                TPEX_RED_URL,
                method="POST",
                form_data={"startDate": f"{yr}/01/01", "endDate": f"{yr}/12/31", "code": "", "response": "json"},
            )
            if st == "ok":
                ok_calls += 1
                evs = parse_tpex_capital_reduction(data)
                counts["tpex_capital_reduction"] += len(evs)
                collected.extend(evs)
                print(f"  [{yr}] TPEx revivt 減資：{len(evs)} 筆")
            else:
                failed_calls += 1
            sleep_polite()

            # 5. TPEx 變更股票面額恢復買賣 pvChgRslt
            st, data = fetch_json_with_retry(
                sess,
                TPEX_PAR_URL,
                method="POST",
                form_data={"startDate": f"{yr}/01/01", "endDate": f"{yr}/12/31", "code": "", "response": "json"},
            )
            if st == "ok":
                ok_calls += 1
                evs = parse_tpex_par_value_split(data)
                counts["tpex_par_value_split"] += len(evs)
                collected.extend(evs)
                print(f"  [{yr}] TPEx pvChgRslt 變更面額：{len(evs)} 筆")
            else:
                failed_calls += 1
            sleep_polite()

        # 6. TWSE 變更股票面額恢復買賣 TWTB8U（資料極精簡，單次抓取完整區間）
        if years:
            st, data = fetch_json_with_retry(
                sess,
                TWSE_PAR_URL,
                params={"startDate": f"{min(years)}0101", "endDate": f"{max(years)}1231", "response": "json"},
                method="GET",
            )
            if st == "ok":
                ok_calls += 1
                evs = parse_twse_par_value_split(data)
                counts["twse_par_value_split"] += len(evs)
                collected.extend(evs)
                print(f"  [{min(years)}-{max(years)}] TWSE TWTB8U 變更面額：{len(evs)} 筆")
            else:
                failed_calls += 1
            sleep_polite()
    finally:
        if own_session:
            sess.close()

    return collected, counts, ok_calls, failed_calls


def determine_fetch_years(
    existing_events: list[dict[str, Any]],
    start_year: int,
    end_year: int,
    incremental: bool,
) -> tuple[list[int], str]:
    """判斷本次要抓取的西元年清單與模式標籤。若既有檔最早事件晚於 start_year 或尚未收錄 par_value_split，自動切回全量補齊。"""
    existing_years = sorted({
        int(str(ev.get("date", ""))[:4])
        for ev in existing_events
        if isinstance(ev, dict) and str(ev.get("date", ""))[:4].isdigit()
    })
    has_typed = any(isinstance(ev, dict) and ev.get("type") for ev in existing_events)
    has_par_split = any(isinstance(ev, dict) and ev.get("type") == "par_value_split" for ev in existing_events)

    if incremental and len(existing_years) >= 3 and existing_years[0] <= start_year and (not has_typed or has_par_split):
        years = sorted({max(start_year, end_year - 1), end_year})
        mode_label = f"增量更新 {years[0]}～{years[-1]}"
    else:
        years = list(range(start_year, end_year + 1))
        if incremental and has_typed and not has_par_split:
            mode_label = f"全量補齊 {years[0]}～{years[-1]}（尚未收錄 par_value_split）"
        elif incremental and existing_years and existing_years[0] > start_year:
            mode_label = f"全量補齊 {years[0]}～{years[-1]}（既有最早 {existing_years[0]} 晚於 {start_year}）"
        else:
            mode_label = f"全量抓取 {years[0]}～{years[-1]}"
    return years, mode_label


def main() -> None:
    now_tw = datetime.now(TZ_TW)
    default_end = now_tw.year
    default_start = DEFAULT_START_YEAR

    parser = argparse.ArgumentParser(description=f"抓取官方上市櫃除權息、減資與變更面額換發新股事件 (v{ENGINE_VERSION})")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="輸出 JSON 路徑")
    parser.add_argument("--start-year", type=int, default=default_start, help=f"起始西元年（預設 {DEFAULT_START_YEAR}）")
    parser.add_argument("--end-year", type=int, default=default_end, help="結束西元年（預設當年）")
    parser.add_argument(
        "--incremental",
        action="store_true",
        help="增量模式：若既有檔涵蓋 >=3 年度、最早年份 <= start-year 且已含 par_value_split 則僅抓前一年與當年；否則自動全量補齊",
    )
    args = parser.parse_args()

    out_path: Path = args.output
    existing = load_existing_file(out_path)
    years, mode_label = determine_fetch_years(existing, args.start_year, args.end_year, args.incremental)

    print(f"開始執行 v{ENGINE_VERSION} 官方除權息、減資與變更面額抓取（{mode_label}）→ {out_path}")
    t0 = time.monotonic()
    incoming, counts, ok_calls, failed_calls = fetch_corp_actions_range(years)
    elapsed = time.monotonic() - t0

    if ok_calls == 0 and existing:
        print(f"[警告] 本次所有 API 皆失敗（{failed_calls} 次），保留既有檔案 {out_path} 不覆蓋。")
        return

    seed_splits = get_seed_par_value_splits(args.start_year, args.end_year)
    merged = merge_events(merge_events(existing, seed_splits), incoming)
    if not merged and ok_calls == 0:
        print(f"[警告] 無可用資料且 API 全數失敗，跳過寫入 {out_path}。")
        return

    dates = [ev["date"] for ev in merged if ev.get("date")]
    source_counts = {
        "twse_ex_dividend": sum(1 for e in merged if e.get("market") == "TWSE" and e.get("type") == "ex_dividend"),
        "tpex_ex_dividend": sum(1 for e in merged if e.get("market") == "TPEx" and e.get("type") == "ex_dividend"),
        "twse_capital_reduction": sum(1 for e in merged if e.get("market") == "TWSE" and e.get("type") == "capital_reduction"),
        "tpex_capital_reduction": sum(1 for e in merged if e.get("market") == "TPEx" and e.get("type") == "capital_reduction"),
        "twse_par_value_split": sum(1 for e in merged if e.get("market") == "TWSE" and e.get("type") == "par_value_split"),
        "tpex_par_value_split": sum(1 for e in merged if e.get("market") == "TPEx" and e.get("type") == "par_value_split"),
    }
    payload = {
        "engine_version": ENGINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_tw.strftime("%Y-%m-%d %H:%M"),
        "date_range": [min(dates), max(dates)] if dates else [],
        "total_events": len(merged),
        "source_counts": source_counts,
        "last_run_counts": counts,
        "last_run_ok_calls": ok_calls,
        "last_run_failed_calls": failed_calls,
        "events": merged,
    }
    write_json_atomic(out_path, payload)
    print(
        f"完成！耗時 {elapsed:.1f}s｜成功 {ok_calls} / 失敗 {failed_calls}｜"
        f"本次 TWSE除權息={counts['twse_ex_dividend']}, TPEx除權息={counts['tpex_ex_dividend']}, "
        f"TWSE減資={counts['twse_capital_reduction']}, TPEx減資={counts['tpex_capital_reduction']}, "
        f"TWSE變更面額={counts['twse_par_value_split']}, TPEx變更面額={counts['tpex_par_value_split']}｜"
        f"合併後總計={len(merged)} 筆（基準變更面額補齊 {len(seed_splits)} 筆）→ {out_path}"
    )


if __name__ == "__main__":
    main()
