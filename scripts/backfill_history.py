#!/usr/bin/env python3
"""
軌道 A（v4.0 機構級資料自癒版）：可續傳的台股上市櫃日 K、三大法人、融資融券與當沖比自動回補腳本（免金鑰）
v4.0 關鍵升級：
  1. 修復 TWSE 上市自營商（d）欄位全年歸零問題：改採會計恆等式 d = tot - f - t（與 TPEx 一致），確保 f + t + d == inst 100% 吻合
  2. 強化 TPEx 上櫃三大法人（P1-3）：優先依 tables[0].fields 動態對齊欄位名稱，不再單靠硬編碼索引
  3. 修正當日資料切點：由台灣時間 16:00 延後至 21:00（等融資融券與三大法人全數公告），避免 17:20 抓到半殘 0 籌碼日
  4. 新增「半殘日自動自癒（Self-Healing）」：自動掃描既有壓縮檔，凡發現舊版 12 欄、上市法人全 0、上市自營商全 0、或融資全 0 之日期，自動排入優先重抓佇列覆寫修復
  5. 嚴格保存門檻：若上市有 > 500 檔報價但三大法人回傳空值（0 檔），絕不寫入歷史檔，改進 failed_dates.json 下次重試
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
HOLIDAYS_FILE = HISTORY_DIR / "holidays.json"
FAILED_FILE = HISTORY_DIR / "failed_dates.json"

# 台灣證交所 2022～2026 官方休市日（支援 5 年跨多空回補，避免舊國定假日卡在 failed_dates 重複白跑）
KNOWN_TW_HOLIDAYS: set[str] = {
    # 2022 年
    "2022-01-27", "2022-01-28", "2022-01-31", "2022-02-01", "2022-02-02",
    "2022-02-03", "2022-02-04", "2022-02-28", "2022-04-04", "2022-04-05",
    "2022-05-02", "2022-06-03", "2022-09-09", "2022-10-10",
    # 2023 年
    "2023-01-02", "2023-01-18", "2023-01-19", "2023-01-20", "2023-01-23",
    "2023-01-24", "2023-01-25", "2023-01-26", "2023-01-27", "2023-02-27",
    "2023-02-28", "2023-04-03", "2023-04-04", "2023-04-05", "2023-05-01",
    "2023-06-22", "2023-06-23", "2023-08-03", "2023-09-29", "2023-10-09",
    "2023-10-10",
    # 2024 年
    "2024-01-01", "2024-02-06", "2024-02-07", "2024-02-08", "2024-02-09",
    "2024-02-12", "2024-02-13", "2024-02-14", "2024-02-28", "2024-04-04",
    "2024-04-05", "2024-05-01", "2024-06-10", "2024-07-24", "2024-07-25",
    "2024-09-17", "2024-10-02", "2024-10-03", "2024-10-10", "2024-10-31",
    # 2025 年
    "2025-01-01", "2025-01-23", "2025-01-24", "2025-01-27", "2025-01-28",
    "2025-01-29", "2025-01-30", "2025-01-31", "2025-02-28", "2025-04-03",
    "2025-04-04", "2025-05-01", "2025-05-30", "2025-09-29", "2025-10-06",
    "2025-10-10", "2025-10-24", "2025-12-25",
    # 2026 年
    "2026-01-01", "2026-02-12", "2026-02-13", "2026-02-16", "2026-02-17",
    "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-27", "2026-04-03",
    "2026-04-06", "2026-05-01", "2026-06-19", "2026-09-25", "2026-09-28",
    "2026-10-09", "2026-10-26", "2026-12-25",
}

COLS_V2 = [
    "code", "name", "market", "o", "h", "l", "c", "vol",
    "f", "t", "d", "inst", "mb_chg", "sb_chg", "dt_lots", "dt_ratio",
]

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


def sleep_polite(min_sec: float = 1.4, max_sec: float = 2.4) -> None:
    time.sleep(random.uniform(min_sec, max_sec))


def fetch_json_with_status(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    timeout: int = 18,
) -> tuple[str, dict[str, Any] | None]:
    """回傳 (status, data)，其中 status 為 'ok'（HTTP 200 合法 JSON）或 'error'（HTTP/網路/解析失敗）。"""
    backoff = [4, 12]
    for attempt in range(len(backoff) + 1):
        try:
            resp = session.get(url, params=params, headers=HEADERS, timeout=timeout)
            if resp.status_code == 200:
                text = resp.text.strip()
                if not text:
                    return "error", None
                return "ok", resp.json()
            if resp.status_code in (403, 429, 500, 502, 503, 504):
                if attempt < len(backoff):
                    wait = backoff[attempt] + random.uniform(1, 5)
                    print(f"  [重試] HTTP {resp.status_code}，等待 {wait:.1f} 秒：{url}")
                    time.sleep(wait)
                    continue
            return "error", None
        except (requests.RequestException, ValueError) as exc:
            if attempt < len(backoff):
                wait = backoff[attempt] + random.uniform(1, 5)
                print(f"  [重試] 連線例外 ({exc})，等待 {wait:.1f} 秒")
                time.sleep(wait)
            else:
                print(f"  [失敗] 無法取得：{url} ({exc})")
                return "error", None
    return "error", None


def fetch_json_with_retry(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    timeout: int = 18,
) -> dict[str, Any] | None:
    status, data = fetch_json_with_status(session, url, params=params, timeout=timeout)
    return data if status == "ok" else None


def parse_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("+", "").replace("%", "")
    if s in ("", "--", "---", "N/A", "NaN", "X0.00"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_int(val: Any) -> int:
    f = parse_float(val)
    return int(round(f)) if f is not None else 0


def is_target_security(code: str) -> bool:
    c = code.strip()
    if not VALID_CODE_RE.match(c):
        return False
    if len(c) in (5, 6) and not c.startswith("00"):
        return False
    return True


def to_roc_slash(dt: date) -> str:
    return f"{dt.year - 1911}/{dt.month:02d}/{dt.day:02d}"


def is_day_incomplete(rows: list[list[Any]], require_extra: bool = True) -> tuple[bool, str]:
    """
    檢查單日資料是否為半殘日（供自動自癒機制重抓覆寫）：
      1. 總檔數 < 500
      2. 上市 (TWSE) 三大法人全為 0
      3. 上市 (TWSE) 自營商 (d) 全為 0 但三大法人合計非 0（歷史欄位錯位 bug）
      4. 若 require_extra=True：仍為舊版 12 欄，或上市融資增減全為 0
    """
    if not rows or len(rows) < 500:
        return True, "檔數過少"
    tw = [r for r in rows if len(r) >= 12 and r[2] == "TWSE"]
    if not tw:
        return True, "缺少上市資料"
    tw_inst_nz = sum(1 for r in tw if int(r[11]) != 0)
    if tw_inst_nz == 0:
        return True, "上市三大法人全為0"
    tw_d_nz = sum(1 for r in tw if int(r[10]) != 0)
    if tw_d_nz == 0:
        return True, "上市自營商欄位歸零"
    if require_extra:
        if len(tw[0]) < 16:
            return True, "舊版12欄缺融資當沖"
        tw_mb_nz = sum(1 for r in tw if len(r) > 12 and int(r[12]) != 0)
        if tw_mb_nz == 0:
            return True, "上市融資增減全為0"
    return False, "OK"


# ---------------- TWSE 上市抓取 ----------------
def fetch_twse_quotes_with_status(session: requests.Session, dt: date) -> tuple[dict[str, dict[str, Any]], str]:
    """回傳 (quotes_dict, status)，status 為 'ok' | 'empty' | 'error'。"""
    ymd = dt.strftime("%Y%m%d")
    status, data = fetch_json_with_status(
        session,
        "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
        params={"date": ymd, "type": "ALLBUT0999", "response": "json"},
    )
    if status != "ok" or not isinstance(data, dict):
        return {}, "error"

    stat_str = str(data.get("stat") or "")
    if stat_str != "OK":
        if "沒有符合" in stat_str or "查無資料" in stat_str or "no data" in stat_str.lower():
            return {}, "empty"
        return {}, "error"

    rows = []
    for tbl in data.get("tables", []):
        fields = tbl.get("fields") or []
        if "證券代號" in fields and "收盤價" in fields:
            rows = tbl.get("data") or []
            break
    if not rows and "data9" in data:
        rows = data.get("data9") or []

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        if len(r) < 9:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        o, h, l, c = parse_float(r[5]), parse_float(r[6]), parse_float(r[7]), parse_float(r[8])
        vol_shares = parse_int(r[2])
        if c is None or c <= 0:
            continue
        o = c if (o is None or o <= 0) else o
        h = max(o, c) if (h is None or h <= 0) else h
        l = min(o, c) if (l is None or l <= 0) else l
        result[code] = {
            "name": str(r[1]).strip(),
            "market": "TWSE",
            "o": round(o, 2),
            "h": round(h, 2),
            "l": round(l, 2),
            "c": round(c, 2),
            "vol": int(round(vol_shares / 1000.0)),
        }
    return (result, "ok") if result else ({}, "empty")


def fetch_twse_quotes(session: requests.Session, dt: date) -> dict[str, dict[str, Any]]:
    res, _ = fetch_twse_quotes_with_status(session, dt)
    return res


def parse_twse_inst_payload(data: dict[str, Any]) -> dict[str, tuple[int, int, int, int]]:
    """解析 TWSE T86 JSON；自營商統一採會計恆等式 d = tot - f - t，杜絕欄位索引錯位歸零。"""
    if not data or data.get("stat") != "OK":
        return {}
    fields = data.get("fields") or []
    rows = data.get("data") or []
    if not rows:
        return {}

    idx_f = next((i for i, f in enumerate(fields) if "外陸資買賣超股數" in f and "不含" in f), None)
    if idx_f is None:
        idx_f = next((i for i, f in enumerate(fields) if "外陸資買賣超股數" in f), 4)
    idx_f_self = next((i for i, f in enumerate(fields) if "外資自營商買賣超股數" in f), None)
    idx_t = next((i for i, f in enumerate(fields) if "投信買賣超股數" in f), 10)
    idx_tot = next((i for i, f in enumerate(fields) if "三大法人買賣超股數" in f), len(fields) - 1)

    res: dict[str, tuple[int, int, int, int]] = {}
    for r in rows:
        if len(r) <= max(idx_f, idx_t, idx_tot):
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        f_sh = parse_int(r[idx_f]) + (parse_int(r[idx_f_self]) if (idx_f_self is not None and len(r) > idx_f_self) else 0)
        t_sh = parse_int(r[idx_t])
        tot_sh = parse_int(r[idx_tot])
        d_sh = tot_sh - f_sh - t_sh
        res[code] = (
            int(round(f_sh / 1000.0)),
            int(round(t_sh / 1000.0)),
            int(round(d_sh / 1000.0)),
            int(round(tot_sh / 1000.0)),
        )
    return res


def fetch_twse_inst(session: requests.Session, dt: date) -> dict[str, tuple[int, int, int, int]]:
    ymd = dt.strftime("%Y%m%d")
    data = fetch_json_with_retry(
        session,
        "https://www.twse.com.tw/rwd/zh/fund/T86",
        params={"date": ymd, "selectType": "ALLBUT0999", "response": "json"},
    )
    return parse_twse_inst_payload(data or {})


def fetch_twse_margin(session: requests.Session, dt: date) -> dict[str, tuple[int, int]]:
    ymd = dt.strftime("%Y%m%d")
    data = fetch_json_with_retry(
        session,
        "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN",
        params={"date": ymd, "selectType": "ALL", "response": "json"},
    )
    if not data or data.get("stat") != "OK":
        return {}
    rows = []
    for tbl in data.get("tables", []):
        fields = tbl.get("fields") or []
        if "代號" in fields or "股票代號" in fields:
            rows = tbl.get("data") or []
            break
    res: dict[str, tuple[int, int]] = {}
    for r in rows:
        if len(r) < 13:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        res[code] = (parse_int(r[6]) - parse_int(r[5]), parse_int(r[12]) - parse_int(r[11]))
    return res


def fetch_twse_daytrade(session: requests.Session, dt: date) -> dict[str, int]:
    ymd = dt.strftime("%Y%m%d")
    data = fetch_json_with_retry(
        session,
        "https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U",
        params={"date": ymd, "response": "json"},
    )
    if not data or data.get("stat") != "OK":
        return {}
    rows = []
    for tbl in data.get("tables", []):
        fields = tbl.get("fields") or []
        if "證券代號" in fields and len(tbl.get("data") or []) > 10:
            rows = tbl.get("data") or []
            break
    if not rows:
        rows = data.get("data") or []
    res: dict[str, int] = {}
    for r in rows:
        if len(r) < 4:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        res[code] = int(round(parse_int(r[3]) / 1000.0))
    return res


# ---------------- TPEx 上櫃抓取 ----------------
def fetch_tpex_quotes_with_status(session: requests.Session, dt: date) -> tuple[dict[str, dict[str, Any]], str]:
    """回傳 (quotes_dict, status)，status 為 'ok' | 'empty' | 'error'。"""
    roc = to_roc_slash(dt)
    ymd_slash = dt.strftime("%Y/%m/%d")
    endpoints = [
        ("https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes", {"date": ymd_slash, "id": "", "response": "json"}),
        ("https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php", {"l": "zh-tw", "d": roc, "o": "json"}),
    ]
    rows = []
    saw_valid_http200 = False
    for url, params in endpoints:
        status, data = fetch_json_with_status(session, url, params=params)
        if status != "ok" or not isinstance(data, dict):
            continue
        saw_valid_http200 = True
        if "tables" in data and data["tables"]:
            rows = data["tables"][0].get("data") or []
        elif "aaData" in data:
            rows = data.get("aaData") or []
        if rows:
            break

    if not rows:
        return {}, ("empty" if saw_valid_http200 else "error")

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        if len(r) < 8:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        c, o, h, l = parse_float(r[2]), parse_float(r[4]), parse_float(r[5]), parse_float(r[6])
        vol_shares = parse_int(r[8] if len(r) > 8 else r[7])
        if c is None or c <= 0:
            continue
        o = c if (o is None or o <= 0) else o
        h = max(o, c) if (h is None or h <= 0) else h
        l = min(o, c) if (l is None or l <= 0) else l
        result[code] = {
            "name": str(r[1]).strip(),
            "market": "TPEx",
            "o": round(o, 2),
            "h": round(h, 2),
            "l": round(l, 2),
            "c": round(c, 2),
            "vol": int(round(vol_shares / 1000.0)),
        }
    return (result, "ok") if result else ({}, "empty")


def fetch_tpex_quotes(session: requests.Session, dt: date) -> dict[str, dict[str, Any]]:
    res, _ = fetch_tpex_quotes_with_status(session, dt)
    return res


def fetch_tpex_inst(session: requests.Session, dt: date) -> dict[str, tuple[int, int, int, int]]:
    roc = to_roc_slash(dt)
    ymd_slash = dt.strftime("%Y/%m/%d")
    endpoints = [
        ("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade", {"type": "Daily", "sect": "AL", "date": ymd_slash, "id": "", "response": "json"}),
        ("https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php", {"l": "zh-tw", "se": "AL", "t": "D", "d": roc, "o": "json"}),
    ]
    rows = []
    fields: list[str] = []
    for url, params in endpoints:
        data = fetch_json_with_retry(session, url, params=params)
        if not data:
            continue
        if "tables" in data and data["tables"]:
            fields = data["tables"][0].get("fields") or []
            rows = data["tables"][0].get("data") or []
        elif "aaData" in data:
            rows = data.get("aaData") or []
        if rows:
            break

    # P1-3: 優先依動態欄位名稱對齊，無 fields 時才退回經驗位置
    idx_f = next((i for i, f in enumerate(fields) if "外資及陸資" in f and "買賣超" in f and "合計" in f), None)
    if idx_f is None:
        idx_f = next((i for i, f in enumerate(fields) if "外資及陸資" in f and "買賣超" in f and "自營" not in f), 10)
    idx_t = next((i for i, f in enumerate(fields) if "投信" in f and "買賣超" in f), 13)
    idx_tot = next((i for i, f in enumerate(fields) if "三大法人" in f and "買賣超" in f), -1)

    res: dict[str, tuple[int, int, int, int]] = {}
    for r in rows:
        if len(r) < 16:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        f_sh = parse_int(r[idx_f]) if len(r) > idx_f else 0
        t_sh = parse_int(r[idx_t]) if len(r) > idx_t else 0
        tot_sh = parse_int(r[idx_tot]) if (idx_tot < 0 or len(r) > idx_tot) else parse_int(r[-1])
        d_sh = tot_sh - f_sh - t_sh
        res[code] = (
            int(round(f_sh / 1000.0)),
            int(round(t_sh / 1000.0)),
            int(round(d_sh / 1000.0)),
            int(round(tot_sh / 1000.0)),
        )
    return res


def fetch_tpex_margin(session: requests.Session, dt: date) -> dict[str, tuple[int, int]]:
    roc = to_roc_slash(dt)
    ymd_slash = dt.strftime("%Y/%m/%d")
    endpoints = [
        ("https://www.tpex.org.tw/www/zh-tw/margin/balance", {"date": ymd_slash, "id": "", "response": "json"}),
        ("https://www.tpex.org.tw/web/stock/margin_trading/margin_balance/margin_bal_result.php", {"l": "zh-tw", "d": roc, "o": "json"}),
    ]
    rows = []
    for url, params in endpoints:
        data = fetch_json_with_retry(session, url, params=params)
        if not data:
            continue
        if "tables" in data and data["tables"]:
            rows = data["tables"][0].get("data") or []
        elif "aaData" in data:
            rows = data.get("aaData") or []
        if rows:
            break

    res: dict[str, tuple[int, int]] = {}
    for r in rows:
        if len(r) < 15:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        res[code] = (parse_int(r[6]) - parse_int(r[2]), parse_int(r[14]) - parse_int(r[10]))
    return res


def fetch_tpex_daytrade(session: requests.Session, dt: date) -> dict[str, int]:
    roc = to_roc_slash(dt)
    ymd_slash = dt.strftime("%Y/%m/%d")
    endpoints = [
        ("https://www.tpex.org.tw/www/zh-tw/intraday/stat", {"date": ymd_slash, "id": "", "response": "json"}),
        ("https://www.tpex.org.tw/web/stock/trading/intraday_stat/intraday_trading_stat_result.php", {"l": "zh-tw", "d": roc, "o": "json"}),
    ]
    rows = []
    for url, params in endpoints:
        data = fetch_json_with_retry(session, url, params=params)
        if not data:
            continue
        if "tables" in data and data["tables"]:
            rows = data["tables"][0].get("data") or []
        elif "aaData" in data:
            rows = data.get("aaData") or []
        if rows:
            break

    res: dict[str, int] = {}
    for r in rows:
        if len(r) < 4:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        res[code] = int(round(parse_int(r[3]) / 1000.0))
    return res


# ---------------- 檔案讀寫與續傳 ----------------
def load_month_file(ym: str) -> dict[str, Any]:
    path = HISTORY_DIR / f"{ym}.json.gz"
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as fp:
            return json.load(fp)
    return {"schema_version": "2.0", "month": ym, "cols": COLS_V2, "days": {}}


def save_month_file(ym: str, payload: dict[str, Any]) -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    payload["schema_version"] = "2.0"
    payload["cols"] = COLS_V2
    payload["days"] = dict(sorted(payload["days"].items()))
    path = HISTORY_DIR / f"{ym}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=9) as fp:
        json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))


def load_json_set(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return set()


def save_json_set(path: Path, items: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(items), ensure_ascii=False, indent=2), encoding="utf-8")


def scan_existing_and_incomplete_dates(require_extra: bool) -> tuple[set[str], dict[str, str]]:
    """掃描既有歷史檔，回傳 (完整日期集合, {半殘需自癒日期: 原因})。"""
    complete: set[str] = set()
    incomplete: dict[str, str] = {}
    if not HISTORY_DIR.exists():
        return complete, incomplete
    for p in sorted(HISTORY_DIR.glob("*.json.gz")):
        try:
            with gzip.open(p, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
            for dt, rows in (obj.get("days") or {}).items():
                bad, reason = is_day_incomplete(rows, require_extra=require_extra)
                if bad:
                    incomplete[dt] = reason
                else:
                    complete.add(dt)
        except Exception as exc:
            print(f"[警告] 讀取 {p.name} 失敗：{exc}")
    return complete, incomplete


def collect_one_day(
    session: requests.Session, dt: date, with_extra: bool
) -> tuple[list[list[Any]] | None, str]:
    """
    回傳 (rows, day_status)：
      - 'ok'：成功取得完整上市櫃行情與三大法人
      - 'holiday'：TWSE 與 TPEx 皆回傳 HTTP 200 且確認無交易資料（真正休市日）
      - 'failed'：HTTP 錯誤、連線逾時、或三大法人尚未公布（不可寫入 holidays.json，需進 failed_dates.json 重試）
    """
    twse_q, twse_status = fetch_twse_quotes_with_status(session, dt)
    sleep_polite()

    if twse_status == "error":
        return None, "failed"

    if twse_status == "empty":
        tpex_q_chk, tpex_status_chk = fetch_tpex_quotes_with_status(session, dt)
        sleep_polite()
        if tpex_status_chk == "empty" and not tpex_q_chk:
            return None, "holiday"
        return None, "failed"

    twse_i = fetch_twse_inst(session, dt)
    sleep_polite()
    # 嚴格防呆：上市有行情但 T86 三大法人空回傳（例如盤後尚未發布），絕不寫入 0 籌碼毒資料
    if len(twse_q) >= 500 and len(twse_i) == 0:
        print(f"  [防呆攔截] {dt.isoformat()} 上市行情已出但 T86 三大法人為空，暫不入庫。")
        return None, "failed"

    tpex_q, tpex_status = fetch_tpex_quotes_with_status(session, dt)
    sleep_polite()
    if tpex_status == "error":
        return None, "failed"
    tpex_i = fetch_tpex_inst(session, dt)
    sleep_polite()

    twse_m: dict[str, tuple[int, int]] = {}
    twse_dt: dict[str, int] = {}
    tpex_m: dict[str, tuple[int, int]] = {}
    tpex_dt: dict[str, int] = {}

    if with_extra:
        twse_m = fetch_twse_margin(session, dt)
        sleep_polite()
        twse_dt = fetch_twse_daytrade(session, dt)
        sleep_polite()
        tpex_m = fetch_tpex_margin(session, dt)
        sleep_polite()
        tpex_dt = fetch_tpex_daytrade(session, dt)
        sleep_polite()

    rows: list[list[Any]] = []
    for code, q in twse_q.items():
        f_l, t_l, d_l, tot_l = twse_i.get(code, (0, 0, 0, 0))
        mb_c, sb_c = twse_m.get(code, (0, 0))
        dt_l = twse_dt.get(code, 0)
        dt_r = round(dt_l / q["vol"] * 100.0, 1) if q["vol"] > 0 and dt_l > 0 else 0.0
        rows.append([
            code, q["name"], q["market"],
            q["o"], q["h"], q["l"], q["c"], q["vol"],
            f_l, t_l, d_l, tot_l, mb_c, sb_c, dt_l, dt_r,
        ])
    for code, q in tpex_q.items():
        f_l, t_l, d_l, tot_l = tpex_i.get(code, (0, 0, 0, 0))
        mb_c, sb_c = tpex_m.get(code, (0, 0))
        dt_l = tpex_dt.get(code, 0)
        dt_r = round(dt_l / q["vol"] * 100.0, 1) if q["vol"] > 0 and dt_l > 0 else 0.0
        rows.append([
            code, q["name"], q["market"],
            q["o"], q["h"], q["l"], q["c"], q["vol"],
            f_l, t_l, d_l, tot_l, mb_c, sb_c, dt_l, dt_r,
        ])

    rows.sort(key=lambda x: x[0])
    return rows, "ok"


def main() -> None:
    parser = argparse.ArgumentParser(description="台股上市櫃日K、三大法人、融資融券與當沖比自動回補與自癒 (v4.0)")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="backfill")
    parser.add_argument("--max-days", type=int, default=18, help="本次最多處理幾個交易日")
    parser.add_argument("--lookback-days", type=int, default=1825, help="往回追溯日曆天數")
    parser.add_argument("--with-extra", action="store_true", help="同步抓取融資融券與當沖比")
    parser.add_argument("--max-minutes", type=float, default=18.0, help="單次執行時間預算（分鐘），超時前主動存檔結束避免被排程中斷")
    parser.add_argument("--write-status-file", type=str, default="", help="將本次新增/修復天數寫入指定暫存檔")
    args = parser.parse_args()

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    now_tw = datetime.now(TZ_TW)
    # 台灣時間 21:00 後三大法人＋融資融券＋當沖比才全數公告，避免 17:00 抓到 0 籌碼半殘日
    end_date = now_tw.date() if now_tw.hour >= 21 else (now_tw.date() - timedelta(days=1))

    lookback = 35 if args.mode == "daily" else max(30, args.lookback_days)
    start_date = end_date - timedelta(days=lookback)

    complete_dates, incomplete_map = scan_existing_and_incomplete_dates(require_extra=args.with_extra)
    holidays = load_json_set(HOLIDAYS_FILE)
    failed_dates = load_json_set(FAILED_FILE)
    # 自動將誤卡在 failed_dates 的已知台灣官方休市日移轉至 holidays
    migrated = failed_dates & KNOWN_TW_HOLIDAYS
    if migrated:
        holidays |= migrated
        failed_dates -= migrated
        save_json_set(HOLIDAYS_FILE, holidays)
        save_json_set(FAILED_FILE, failed_dates)
        print(f"已自動將 {len(migrated)} 個已知台灣官方休市日從重試清單移入 holidays.json。")
    holidays |= (KNOWN_TW_HOLIDAYS - complete_dates)

    retry_candidates: list[date] = []
    heal_candidates: list[date] = []
    regular_candidates: list[date] = []

    cur = end_date
    while cur >= start_date:
        if cur.weekday() < 5:
            iso = cur.isoformat()
            if iso not in complete_dates and iso not in holidays:
                if iso in failed_dates:
                    retry_candidates.append(cur)
                elif iso in incomplete_map:
                    heal_candidates.append(cur)
                else:
                    regular_candidates.append(cur)
        cur -= timedelta(days=1)

    candidates = retry_candidates + heal_candidates + regular_candidates

    print(
        f"模式：{args.mode}｜16欄完整：{args.with_extra}｜範圍：{start_date} ~ {end_date}｜"
        f"完整日：{len(complete_dates)}｜待自癒半殘日：{len(heal_candidates)}｜待重試失敗：{len(retry_candidates)}｜"
        f"新缺漏：{len(regular_candidates)}｜上限：{args.max_days} 天"
    )

    if not candidates:
        print("目標區間已全數補齊且 0 半殘日，自動煞車結束。")
        if args.write_status_file:
            Path(args.write_status_file).write_text("0", encoding="utf-8")
        return

    session = requests.Session()
    processed = 0
    consecutive_failures = 0
    run_start = time.monotonic()
    budget_sec = max(1.0, float(args.max_minutes)) * 60.0
    month_cache: dict[str, dict[str, Any]] = {}
    dirty_months: set[str] = set()

    for dt in candidates:
        if processed >= args.max_days:
            break
        elapsed = time.monotonic() - run_start
        if elapsed >= budget_sec:
            print(f"  [時間預算達標] 已執行 {elapsed / 60.0:.1f} 分鐘（上限 {args.max_minutes:.1f} 分鐘），提前安全存檔以確保正常提交。")
            break
        if consecutive_failures >= 5:
            print("  [連續異常熔斷] 連續 5 個交易日抓取失敗，提前安全存檔結束本輪。")
            break
        iso = dt.isoformat()
        ym = dt.strftime("%Y-%m")
        heal_note = f"（自癒：{incomplete_map[iso]}）" if iso in incomplete_map else ""
        print(f"→ 抓取 {iso}{heal_note} ...")
        rows, day_status = collect_one_day(session, dt, with_extra=args.with_extra)

        if day_status == "holiday":
            consecutive_failures = 0
            if (end_date - dt).days >= 3:
                holidays.add(iso)
                failed_dates.discard(iso)
                print(f"  [確認休市] 雙交易所皆無資料，已寫入 holidays.json：{iso}")
            else:
                print(f"  [略過] 近期尚無完整資料，暫不標記休市：{iso}")
            continue

        if day_status == "failed" or rows is None:
            failed_dates.add(iso)
            consecutive_failures += 1
            print(f"  [抓取失敗] API／連線異常或籌碼尚未發布，已寫入 failed_dates.json：{iso}")
            continue

        if len(rows) < 500:
            failed_dates.add(iso)
            consecutive_failures += 1
            print(f"  [異常] 檔數過少 ({len(rows)})，略過並寫入 failed_dates.json：{iso}")
            continue

        consecutive_failures = 0
        if ym not in month_cache:
            month_cache[ym] = load_month_file(ym)
        month_cache[ym]["days"][iso] = rows
        dirty_months.add(ym)
        failed_dates.discard(iso)
        processed += 1
        print(f"  [完成] {iso} 共收錄 {len(rows)} 檔")

        if processed % 4 == 0:
            for dym in list(dirty_months):
                save_month_file(dym, month_cache[dym])
                dirty_months.discard(dym)
            save_json_set(HOLIDAYS_FILE, holidays)
            save_json_set(FAILED_FILE, failed_dates)

    for dym in dirty_months:
        save_month_file(dym, month_cache[dym])
    save_json_set(HOLIDAYS_FILE, holidays)
    save_json_set(FAILED_FILE, failed_dates)
    if args.write_status_file:
        Path(args.write_status_file).write_text(str(processed), encoding="utf-8")
    print(f"本次回補／自癒結束：共處理 {processed} 個交易日（待重試失敗：{len(failed_dates)} 天）。")


if __name__ == "__main__":
    main()
