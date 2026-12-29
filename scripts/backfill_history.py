#!/usr/bin/env python3
"""
軌道 A（v5.6 8 年長週期 2019–2026 回補、自癒、2026–2027 休市勘誤同步與上櫃當沖輕量補丁版）：可續傳的台股上市櫃日 K、三大法人、融資融券與當沖比自動回補腳本（免金鑰）
v5.6 關鍵升級：
  1. 同步 tw-macro-pulse v2.0 校對之 2026–2027 年全部 36 處台灣官方休市日勘誤（2026 18 日＋2027 18 日），透過 sync_known_holidays() 與 holidays.json 合併去重，不誤判缺漏或觸發熔斷。
  2. 支援自 2019-01-01 疫情前起算回補 8 年無倖存偏差長週期（保留 --lookback-days / --days 向下相容）與 TPEx dailyQuotes 17/19 欄動態對齊。
  3. 維持自營商恆等式 d = tot - f - t、21:00 切點、嚴格區分休市與失敗、時間預算、連續失敗熔斷與 --patch-tpex-dt 輕量單欄補丁。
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

ENGINE_VERSION = "5.6"
TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
HOLIDAYS_FILE = HISTORY_DIR / "holidays.json"
FAILED_FILE = HISTORY_DIR / "failed_dates.json"

# 2026–2027 台灣官方平日休市日勘誤基準（同步自 tw-macro-pulse v2.0 TW_HOLIDAY_NAMES，2026 18 日 + 2027 18 日）
# 註：已確認 2027-02-11（開紅盤）、2027-02-12、2027-02-26 皆為正常交易日；2026-02-28、2026-10-10 為週六非平日休市
OFFICIAL_TW_HOLIDAYS_2026_2027: dict[str, str] = {
    # 2026 年（18 日）
    "2026-01-01": "元旦開國紀念日",
    "2026-02-12": "春節休市（農曆年前）",
    "2026-02-13": "春節休市（農曆年前）",
    "2026-02-16": "春節連假（除夕）",
    "2026-02-17": "春節連假（初一）",
    "2026-02-18": "春節連假（初二）",
    "2026-02-19": "春節連假（初三）",
    "2026-02-20": "春節連假（初四）",
    "2026-02-27": "和平紀念日補假",
    "2026-04-03": "兒童節補假",
    "2026-04-06": "清明節補假",
    "2026-05-01": "勞動節休市",
    "2026-06-19": "端午節休市",
    "2026-09-25": "中秋節休市",
    "2026-09-28": "孔子誕辰紀念日（教師節）",
    "2026-10-09": "國慶日補假",
    "2026-10-26": "臺灣光復節補假",
    "2026-12-25": "行憲紀念日休市",
    # 2027 年（18 日）
    "2027-01-01": "元旦開國紀念日",
    "2027-02-02": "春節休市（僅結算交割，2/1已封關）",
    "2027-02-03": "春節休市（僅結算交割）",
    "2027-02-04": "春節連假（小年夜）",
    "2027-02-05": "春節連假（除夕）",
    "2027-02-08": "春節連假（初三補假）",
    "2027-02-09": "春節連假（初四）",
    "2027-02-10": "春節連假（初五，2/11開紅盤）",
    "2027-03-01": "和平紀念日補假",
    "2027-04-02": "兒童節補假",
    "2027-04-05": "清明節休市",
    "2027-04-30": "勞動節補假",
    "2027-06-09": "端午節休市",
    "2027-09-15": "中秋節休市",
    "2027-09-28": "孔子誕辰紀念日（教師節）",
    "2027-10-11": "國慶日補假",
    "2027-10-25": "臺灣光復節休市",
    "2027-12-24": "行憲紀念日補假",
}

# 台灣證交所 2022～2027 官方休市日（2019～2021 國定假日與颱風臨時休市由雙交易所空資料自動寫入 holidays.json）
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
} | set(OFFICIAL_TW_HOLIDAYS_2026_2027.keys())


def sync_known_holidays(
    holidays: set[str],
    failed_dates: set[str],
    complete_dates: set[str],
) -> tuple[set[str], set[str], set[str]]:
    """將官方已知休市日與既定 holidays 合併去重，並自動移轉誤卡在 failed_dates 之休市日。"""
    migrated = failed_dates & KNOWN_TW_HOLIDAYS
    cleaned_failed = failed_dates - migrated
    merged_holidays = holidays | migrated | (KNOWN_TW_HOLIDAYS - complete_dates)
    return merged_holidays, cleaned_failed, migrated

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


def _parse_single_date_iso(raw: Any) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # 西元 YYYYMMDD
    m = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        # 西元 YYYY/MM/DD or YYYY-MM-DD
        m = re.match(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$", s)
        if m:
            y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            # 民國 YYY/MM/DD or YYY年MM月DD日
            m = re.match(r"^(\d{2,3})[年/-](\d{1,2})[月/-](\d{1,2})日?$", s)
            if not m:
                return None
            y, mo, da = int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))
    if not (1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= da <= 31):
        return None
    try:
        return date(y, mo, da).isoformat()
    except ValueError:
        return None


def extract_response_date_iso(data: dict[str, Any] | None) -> str | None:
    """從 TWSE/TPEx JSON 回應提取標準 YYYY-MM-DD 日期（檢查 date、reportDate、tables[i].date）。"""
    if not isinstance(data, dict):
        return None
    candidates: list[Any] = [data.get("date"), data.get("reportDate")]
    for tbl in data.get("tables") or []:
        if isinstance(tbl, dict) and tbl.get("date"):
            candidates.append(tbl.get("date"))
    for c in candidates:
        iso = _parse_single_date_iso(c)
        if iso:
            return iso
    return None


def response_date_matches(data: dict[str, Any] | None, expected_dt: date) -> bool:
    """嚴格驗證 API 回傳日期是否等於請求日，杜絕舊端點靜默回傳當日最新資料。"""
    return extract_response_date_iso(data) == expected_dt.isoformat()


def fetch_json_with_status(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    timeout: int = 18,
    method: str = "GET",
    form_data: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """回傳 (status, data)，其中 status 為 'ok'（HTTP 200 合法 JSON）或 'error'（HTTP/網路/解析失敗）。"""
    backoff = [4, 12]
    is_post = method.upper() == "POST"
    hdrs = dict(HEADERS)
    if is_post:
        hdrs["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        hdrs["X-Requested-With"] = "XMLHttpRequest"
    if extra_headers:
        hdrs.update(extra_headers)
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
    method: str = "GET",
    form_data: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    status, data = fetch_json_with_status(
        session, url, params=params, timeout=timeout,
        method=method, form_data=form_data, extra_headers=extra_headers,
    )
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
      2. 上市 (TWSE) / 上櫃 (TPEx) 檔數過少（< 500）
      3. 上市／上櫃三大法人全為 0，或上市自營商 (d) 全為 0
      4. 若 require_extra=True：仍為舊版 12 欄，或上市／上櫃融資增減全為 0
         （註：上櫃當沖全 0 不在此觸發整日 8 支 API 重抓，改由輕量 --patch-tpex-dt 單欄補齊）
    """
    if not rows or len(rows) < 500:
        return True, "檔數過少"
    tw = [r for r in rows if len(r) >= 12 and r[2] == "TWSE"]
    if not tw:
        return True, "缺少上市資料"
    if len(tw) < 500:
        return True, "上市檔數過少"
    tw_inst_nz = sum(1 for r in tw if int(r[11]) != 0)
    if tw_inst_nz == 0:
        return True, "上市三大法人全為0"
    tw_d_nz = sum(1 for r in tw if int(r[10]) != 0)
    if tw_d_nz == 0:
        return True, "上市自營商欄位歸零"
    tp = [r for r in rows if len(r) >= 12 and r[2] == "TPEx"]
    if not tp:
        return True, "缺少上櫃資料"
    if len(tp) < 500:
        return True, "上櫃檔數過少"
    tp_inst_nz = sum(1 for r in tp if int(r[11]) != 0)
    if tp_inst_nz == 0:
        return True, "上櫃三大法人全為0"
    if require_extra:
        if len(tw[0]) < 16 or len(tp[0]) < 16:
            return True, "舊版12欄缺融資當沖"
        tw_mb_nz = sum(1 for r in tw if len(r) > 12 and int(r[12]) != 0)
        if tw_mb_nz == 0:
            return True, "上市融資增減全為0"
        tp_mb_nz = sum(1 for r in tp if len(r) > 12 and int(r[12]) != 0)
        if tp_mb_nz == 0:
            return True, "上櫃融資增減全為0"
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
    resp_iso = extract_response_date_iso(data)
    if stat_str != "OK":
        if resp_iso not in (None, dt.isoformat()):
            print(f"  [日期不符] TWSE MI_INDEX 請求 {dt.isoformat()}，回傳 {resp_iso}")
            return {}, "error"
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

    if rows and not response_date_matches(data, dt):
        print(f"  [日期不符] TWSE MI_INDEX 請求 {dt.isoformat()}，回傳 {resp_iso}")
        return {}, "error"
    if not rows and resp_iso not in (None, dt.isoformat()):
        print(f"  [日期不符] TWSE MI_INDEX 空資料請求 {dt.isoformat()}，回傳 {resp_iso}")
        return {}, "error"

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


def parse_twse_inst_payload(
    data: dict[str, Any], expected_date: date | None = None
) -> dict[str, tuple[int, int, int, int]]:
    """解析 TWSE T86 JSON；自營商統一採會計恆等式 d = tot - f - t，杜絕欄位索引錯位歸零。"""
    if not data or data.get("stat") != "OK":
        return {}
    if expected_date is not None and not response_date_matches(data, expected_date):
        print(f"  [日期不符] TWSE T86 請求 {expected_date.isoformat()}，回傳 {extract_response_date_iso(data)}")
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
    return parse_twse_inst_payload(data or {}, expected_date=dt)


def fetch_twse_margin(session: requests.Session, dt: date) -> dict[str, tuple[int, int]]:
    ymd = dt.strftime("%Y%m%d")
    data = fetch_json_with_retry(
        session,
        "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN",
        params={"date": ymd, "selectType": "ALL", "response": "json"},
    )
    if not data or data.get("stat") != "OK":
        return {}
    if not response_date_matches(data, dt):
        print(f"  [日期不符] TWSE MI_MARGN 請求 {dt.isoformat()}，回傳 {extract_response_date_iso(data)}")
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
    if not response_date_matches(data, dt):
        print(f"  [日期不符] TWSE TWTB4U 請求 {dt.isoformat()}，回傳 {extract_response_date_iso(data)}")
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


def _find_col_idx(fields: list[Any], names: tuple[str, ...], fallback: int) -> int:
    norm = [str(f).strip() for f in (fields or [])]
    for kw in names:
        for i, f_name in enumerate(norm):
            if f_name == kw:
                return i
    for kw in names:
        for i, f_name in enumerate(norm):
            if kw in f_name:
                return i
    return fallback


# ---------------- TPEx 上櫃抓取 ----------------
def fetch_tpex_quotes_with_status(session: requests.Session, dt: date) -> tuple[dict[str, dict[str, Any]], str]:
    """回傳 (quotes_dict, status)，status 為 'ok' | 'empty' | 'error'。v5.2 動態對齊欄位以同時相容 2019–2020 (17欄) 與 2021+ (19欄)，並強制核對日期。"""
    ymd_slash = dt.strftime("%Y/%m/%d")
    status, data = fetch_json_with_status(
        session,
        "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes",
        params={"date": ymd_slash, "id": "", "response": "json"},
    )
    if status != "ok" or not isinstance(data, dict):
        return {}, "error"

    resp_iso = extract_response_date_iso(data)
    fields: list[Any] = []
    rows = []
    if "tables" in data and data["tables"]:
        fields = data["tables"][0].get("fields") or []
        rows = data["tables"][0].get("data") or []
    elif "aaData" in data:
        rows = data.get("aaData") or []

    if rows and not response_date_matches(data, dt):
        print(f"  [日期不符] TPEx dailyQuotes 請求 {dt.isoformat()}，回傳 {resp_iso}")
        return {}, "error"
    if not rows:
        if resp_iso not in (None, dt.isoformat()):
            print(f"  [日期不符] TPEx dailyQuotes 空資料請求 {dt.isoformat()}，回傳 {resp_iso}")
            return {}, "error"
        return {}, "empty"

    i_code = _find_col_idx(fields, ("代號", "股票代號"), 0)
    i_name = _find_col_idx(fields, ("名稱", "股票名稱"), 1)
    i_close = _find_col_idx(fields, ("收盤", "收盤價"), 2)
    i_open = _find_col_idx(fields, ("開盤", "開盤價"), 4)
    i_high = _find_col_idx(fields, ("最高", "最高價"), 5)
    i_low = _find_col_idx(fields, ("最低", "最低價"), 6)
    i_vol = _find_col_idx(fields, ("成交股數",), 8)
    min_req = max(i_code, i_name, i_close, i_open, i_high, i_low) + 1

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        if len(r) < max(8, min_req):
            continue
        code = str(r[i_code]).strip()
        if not is_target_security(code):
            continue
        c, o, h, l = parse_float(r[i_close]), parse_float(r[i_open]), parse_float(r[i_high]), parse_float(r[i_low])
        vol_idx = i_vol if len(r) > i_vol else (7 if (not fields and len(r) == 8) else -1)
        vol_shares = parse_int(r[vol_idx]) if vol_idx >= 0 else 0
        if c is None or c <= 0:
            continue
        o = c if (o is None or o <= 0) else o
        h = max(o, c) if (h is None or h <= 0) else h
        l = min(o, c) if (l is None or l <= 0) else l
        result[code] = {
            "name": str(r[i_name]).strip(),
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
        if not response_date_matches(data, dt):
            print(f"  [日期不符] TPEx 法人端點請求 {dt.isoformat()}，回傳 {extract_response_date_iso(data)}：{url}")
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
        if not response_date_matches(data, dt):
            print(f"  [日期不符] TPEx 融資端點請求 {dt.isoformat()}，回傳 {extract_response_date_iso(data)}：{url}")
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
    """v4.3 修復：改採 POST + type=Daily，驗證回傳日期並讀取 tables[1] 個股當沖明細。"""
    ymd_slash = dt.strftime("%Y/%m/%d")
    status, data = fetch_json_with_status(
        session,
        "https://www.tpex.org.tw/www/zh-tw/intraday/stat",
        method="POST",
        form_data={"type": "Daily", "date": ymd_slash, "id": "", "response": "json"},
        extra_headers={"Referer": "https://www.tpex.org.tw/zh-tw/mainboard/trading/day-trading/statistics/day.html"},
    )
    if status != "ok" or not isinstance(data, dict):
        return {}
    if str(data.get("stat") or "").lower() != "ok":
        return {}
    if not response_date_matches(data, dt):
        print(f"  [日期不符] TPEx intraday/stat 請求 {dt.isoformat()}，回傳 {extract_response_date_iso(data)}")
        return {}

    fields: list[str] = []
    rows: list[list[Any]] = []
    tables = data.get("tables") or []
    for tbl in tables:
        if not isinstance(tbl, dict):
            continue
        f_list = tbl.get("fields") or []
        if "證券代號" in f_list:
            fields = f_list
            rows = tbl.get("data") or []
            break
    if not rows and len(tables) >= 2 and isinstance(tables[1], dict):
        fields = tables[1].get("fields") or []
        rows = tables[1].get("data") or []

    idx_vol = next((i for i, f in enumerate(fields) if "成交股數" in f), 3)
    res: dict[str, int] = {}
    for r in rows:
        if len(r) <= idx_vol:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        res[code] = int(round(parse_int(r[idx_vol]) / 1000.0))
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


def detect_cross_day_tpex_anomalies(
    day_tpex_closes: dict[str, dict[str, float]],
    jump_pct: float = 0.105,
    min_stocks: int = 100,
) -> dict[str, str]:
    """
    偵測「時空穿越」等跨日上櫃集體價格突變日：
    與前後最近鄰交易日（最多 4 個：-2, -1, +1, +2）比對，
    若過半數鄰居皆出現 >= min_stocks 檔上櫃股價差超過門檻（相鄰日 >10.5%、間隔2日 >18%），
    即標記為異常日並交由自癒佇列重抓。
    """
    sorted_dates = sorted(day_tpex_closes.keys())
    n = len(sorted_dates)
    if n < 2:
        return {}
    anomalies: dict[str, str] = {}
    for i, dt in enumerate(sorted_dates):
        cur = day_tpex_closes[dt]
        if len(cur) < min_stocks:
            continue
        nbr_offsets = [off for off in (-2, -1, 1, 2) if 0 <= i + off < n]
        bad_votes = 0
        max_bad_cnt = 0
        for off in nbr_offsets:
            nb = day_tpex_closes[sorted_dates[i + off]]
            thresh = jump_pct if abs(off) == 1 else max(jump_pct * 1.8, 0.18)
            bad_cnt = 0
            for code, c_val in cur.items():
                nc = nb.get(code)
                if nc and nc > 0 and abs(c_val - nc) / nc > thresh:
                    bad_cnt += 1
            if bad_cnt >= min_stocks:
                bad_votes += 1
                if bad_cnt > max_bad_cnt:
                    max_bad_cnt = bad_cnt
        if nbr_offsets and bad_votes * 2 > len(nbr_offsets):
            anomalies[dt] = f"跨日上櫃異常跳空({max_bad_cnt}檔)"
    return anomalies


def scan_existing_and_incomplete_dates(require_extra: bool) -> tuple[set[str], dict[str, str]]:
    """掃描既有歷史檔，回傳 (完整日期集合, {半殘/異常需自癒日期: 原因})。"""
    complete: set[str] = set()
    incomplete: dict[str, str] = {}
    day_tpex_closes: dict[str, dict[str, float]] = {}
    if not HISTORY_DIR.exists():
        return complete, incomplete
    for p in sorted(HISTORY_DIR.glob("*.json.gz")):
        try:
            with gzip.open(p, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
            for dt, rows in (obj.get("days") or {}).items():
                day_tpex_closes[dt] = {
                    str(r[0]): float(r[6])
                    for r in rows
                    if len(r) >= 7 and r[2] == "TPEx" and float(r[6]) > 0
                }
                bad, reason = is_day_incomplete(rows, require_extra=require_extra)
                if bad:
                    incomplete[dt] = reason
                else:
                    complete.add(dt)
        except Exception as exc:
            print(f"[警告] 讀取 {p.name} 失敗：{exc}")
    for dt, reason in detect_cross_day_tpex_anomalies(day_tpex_closes).items():
        if dt not in incomplete:
            complete.discard(dt)
            incomplete[dt] = reason
    return complete, incomplete


def collect_one_day(
    session: requests.Session, dt: date, with_extra: bool
) -> tuple[list[list[Any]] | None, str]:
    """
    回傳 (rows, day_status)：
      - 'ok'：成功取得完整上市櫃行情與三大法人
      - 'holiday'：TWSE 與 TPEx 皆回傳 HTTP 200 且確認無交易資料（真正休市日）
      - 'failed'：HTTP 錯誤、連線逾時、日期不符、或籌碼尚未公布（不可寫入 holidays.json，需進 failed_dates.json 重試）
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
    if len(tpex_q) >= 500 and len(tpex_i) == 0:
        print(f"  [防呆攔截] {dt.isoformat()} 上櫃行情已出但三大法人為空，暫不入庫。")
        return None, "failed"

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
        if (len(twse_q) >= 500 and len(twse_m) == 0) or (len(tpex_q) >= 500 and len(tpex_m) == 0):
            print(f"  [防呆攔截] {dt.isoformat()} 上市或上櫃融資融券為空，暫不入庫。")
            return None, "failed"
        if len(tpex_q) >= 500 and len(tpex_dt) == 0:
            print(f"  [防呆攔截] {dt.isoformat()} 上櫃當沖明細為空，暫不入庫。")
            return None, "failed"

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


def patch_tpex_daytrade_history(
    max_minutes: float = 15.0,
    max_days: int = 0,
    write_status_file: str = "",
) -> int:
    """
    v4.3 輕量單欄補丁：掃描既有月檔中 TPEx 當沖全為 0 的日期，
    每天僅打 1 支 TPEx POST /www/zh-tw/intraday/stat 補寫第 15/16 欄（dt_lots / dt_ratio），
    絕不動到 TWSE 列或其他欄位；補滿即自動煞車。
    """
    if not HISTORY_DIR.exists():
        if write_status_file:
            Path(write_status_file).write_text("0", encoding="utf-8")
        return 0

    target_dates: list[str] = []
    for p in sorted(HISTORY_DIR.glob("*.json.gz")):
        try:
            with gzip.open(p, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
            for iso, rows in (obj.get("days") or {}).items():
                tp_rows = [r for r in rows if len(r) >= 8 and r[2] == "TPEx"]
                if not tp_rows:
                    continue
                tp_dt_nz = sum(1 for r in tp_rows if len(r) > 14 and int(r[14]) != 0)
                if tp_dt_nz == 0:
                    target_dates.append(iso)
        except Exception as exc:
            print(f"[警告] 掃描上櫃當沖缺漏失敗 {p.name}：{exc}")

    target_dates.sort(reverse=True)
    print(f"上櫃當沖輕量補丁檢查：待補日期 {len(target_dates)} 天（時間預算 {max_minutes:.1f} 分鐘）")
    if not target_dates:
        print("全庫上櫃當沖皆已補齊，自動煞車結束。")
        if write_status_file:
            Path(write_status_file).write_text("0", encoding="utf-8")
        return 0

    session = requests.Session()
    patched = 0
    consecutive_failures = 0
    run_start = time.monotonic()
    budget_sec = max(1.0, float(max_minutes)) * 60.0
    month_cache: dict[str, dict[str, Any]] = {}
    dirty_months: set[str] = set()

    for iso in target_dates:
        if max_days > 0 and patched >= max_days:
            break
        elapsed = time.monotonic() - run_start
        if elapsed >= budget_sec:
            print(f"  [當沖補丁時間預算達標] 已執行 {elapsed / 60.0:.1f} 分鐘，提前安全存檔。")
            break
        if consecutive_failures >= 5:
            print("  [當沖補丁連續異常熔斷] 連續 5 日抓取失敗，提前安全存檔。")
            break

        dt = date.fromisoformat(iso)
        tp_dt = fetch_tpex_daytrade(session, dt)
        sleep_polite(0.9, 1.6)
        if not tp_dt:
            consecutive_failures += 1
            print(f"  [略過] {iso} 未取得有效上櫃當沖明細")
            continue

        ym = iso[:7]
        if ym not in month_cache:
            month_cache[ym] = load_month_file(ym)
        day_rows = (month_cache[ym].get("days") or {}).get(iso)
        if not day_rows:
            continue

        updated_cnt = 0
        for r in day_rows:
            if len(r) < 8 or r[2] != "TPEx":
                continue
            while len(r) < 16:
                r.append(0.0 if len(r) == 15 else 0)
            dt_l = int(tp_dt.get(str(r[0]), 0))
            vol = int(r[7])
            dt_r = round(dt_l / vol * 100.0, 1) if vol > 0 and dt_l > 0 else 0.0
            r[14] = dt_l
            r[15] = dt_r
            if dt_l > 0:
                updated_cnt += 1

        if updated_cnt == 0:
            consecutive_failures += 1
            print(f"  [略過] {iso} 與既有上櫃股號無匹配當沖資料")
            continue

        consecutive_failures = 0
        dirty_months.add(ym)
        patched += 1
        if patched % 20 == 0:
            for dym in list(dirty_months):
                save_month_file(dym, month_cache[dym])
                dirty_months.discard(dym)
            print(f"  [進度] 已補齊上櫃當沖 {patched} 天（最新處理：{iso}，{updated_cnt} 檔有當沖）")

    for dym in dirty_months:
        save_month_file(dym, month_cache[dym])
    if write_status_file:
        Path(write_status_file).write_text(str(patched), encoding="utf-8")
    print(f"上櫃當沖輕量補丁結束：本次共補齊 {patched} 天（剩餘約 {max(0, len(target_dates) - patched)} 天）。")
    return patched


def resolve_backfill_start_date(
    mode: str,
    end_date: date,
    start_date_arg: str = "",
    lookback_days: int = 1825,
) -> date:
    """決定回補起始日：daily 模式固定近 35 日；backfill 模式優先採用 --start-date，否則退回 --lookback-days/--days。"""
    if mode == "daily":
        return end_date - timedelta(days=35)
    raw = str(start_date_arg or "").strip()
    if raw and raw.lower() != "none":
        parsed = date.fromisoformat(raw)
        return min(parsed, end_date)
    return end_date - timedelta(days=max(30, int(lookback_days)))


def build_backfill_candidates(
    start_date: date,
    end_date: date,
    complete_dates: set[str],
    holidays: set[str],
    failed_dates: set[str],
    incomplete_map: dict[str, str],
    mode: str = "backfill",
) -> tuple[list[date], list[date], list[date]]:
    """建立待處理日期佇列，回傳 (retry_candidates, heal_candidates, regular_candidates)。"""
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

    if mode == "backfill":
        seen_dates = set(retry_candidates) | set(heal_candidates)
        for iso in sorted(incomplete_map.keys(), reverse=True):
            if iso in holidays:
                continue
            dt_inc = date.fromisoformat(iso)
            if dt_inc not in seen_dates and dt_inc <= end_date:
                heal_candidates.append(dt_inc)
                seen_dates.add(dt_inc)

    return retry_candidates, heal_candidates, regular_candidates


def main() -> None:
    parser = argparse.ArgumentParser(description=f"台股上市櫃日K、三大法人、融資融券與當沖比自動回補、自癒與當沖補丁 (v{ENGINE_VERSION})")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="backfill")
    parser.add_argument("--max-days", type=int, default=18, help="本次最多處理幾個交易日")
    parser.add_argument("--start-date", type=str, default="", help="最早回補起始日 YYYY-MM-DD（優先於 --lookback-days/--days，例如 2019-01-01）")
    parser.add_argument("--lookback-days", "--days", dest="lookback_days", type=int, default=1825, help="往回追溯日曆天數（向下相容 --days）")
    parser.add_argument("--with-extra", action="store_true", help="同步抓取融資融券與當沖比")
    parser.add_argument("--patch-tpex-dt", action="store_true", help="輕量單欄補齊歷史月檔缺漏之上櫃當沖（每日僅 1 支 API）")
    parser.add_argument("--max-minutes", type=float, default=18.0, help="單次執行時間預算（分鐘），超時前主動存檔結束避免被排程中斷")
    parser.add_argument("--write-status-file", type=str, default="", help="將本次新增/修復天數寫入指定暫存檔")
    args = parser.parse_args()

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    if args.patch_tpex_dt:
        patch_tpex_daytrade_history(
            max_minutes=args.max_minutes,
            max_days=0,
            write_status_file=args.write_status_file,
        )
        return

    now_tw = datetime.now(TZ_TW)
    # 台灣時間 21:00 後三大法人＋融資融券＋當沖比才全數公告，避免 17:00 抓到 0 籌碼半殘日
    end_date = now_tw.date() if now_tw.hour >= 21 else (now_tw.date() - timedelta(days=1))

    start_date = resolve_backfill_start_date(
        mode=args.mode,
        end_date=end_date,
        start_date_arg=args.start_date,
        lookback_days=args.lookback_days,
    )

    complete_dates, incomplete_map = scan_existing_and_incomplete_dates(require_extra=args.with_extra)
    holidays = load_json_set(HOLIDAYS_FILE)
    failed_dates = load_json_set(FAILED_FILE)
    holidays, failed_dates, migrated = sync_known_holidays(holidays, failed_dates, complete_dates)
    if migrated:
        save_json_set(HOLIDAYS_FILE, holidays)
        save_json_set(FAILED_FILE, failed_dates)
        print(f"已自動將 {len(migrated)} 個已知台灣官方休市日從重試清單移入 holidays.json。")

    retry_candidates, heal_candidates, regular_candidates = build_backfill_candidates(
        start_date=start_date,
        end_date=end_date,
        complete_dates=complete_dates,
        holidays=holidays,
        failed_dates=failed_dates,
        incomplete_map=incomplete_map,
        mode=args.mode,
    )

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
