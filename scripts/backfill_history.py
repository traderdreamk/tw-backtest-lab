#!/usr/bin/env python3
"""
軌道 A（v3.7）：可續傳的台股上市櫃日 K、三大法人、融資融券與當沖比自動衝刺回補腳本（免金鑰）
v3.7 升級（P1-2 資料可靠性強化）：
  - 嚴格區分「確認休市（TWSE 與 TPEx 皆回傳 HTTP 200 無交易資料）」與「API／網路失敗（HTTP 錯誤、逾時或格式異常）」
  - 只有雙交易所皆確認無資料且距今 >= 3 天才寫入 holidays.json
  - 任何連線失敗或檔數異常一律寫入 failed_dates.json，並在後續排程自動重試補抓，絕不永久誤判休市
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


def sleep_polite(min_sec: float = 2.4, max_sec: float = 4.2) -> None:
    time.sleep(random.uniform(min_sec, max_sec))


def fetch_json_with_status(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    timeout: int = 25,
) -> tuple[str, dict[str, Any] | None]:
    """回傳 (status, data)，其中 status 為 'ok'（HTTP 200 合法 JSON）或 'error'（HTTP/網路/解析失敗）。"""
    backoff = [10, 30, 60]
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
    timeout: int = 25,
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
        # TWSE 休市日會回傳 HTTP 200 且 stat="很抱歉，沒有符合條件的資料!"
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


def fetch_twse_inst(session: requests.Session, dt: date) -> dict[str, tuple[int, int, int, int]]:
    ymd = dt.strftime("%Y%m%d")
    data = fetch_json_with_retry(
        session,
        "https://www.twse.com.tw/rwd/zh/fund/T86",
        params={"date": ymd, "selectType": "ALLBUT0999", "response": "json"},
    )
    if not data or data.get("stat") != "OK":
        return {}
    fields = data.get("fields") or []
    rows = data.get("data") or []
    if not rows:
        return {}

    idx_f = next((i for i, f in enumerate(fields) if "外陸資買賣超股數" in f), 4)
    idx_t = next((i for i, f in enumerate(fields) if "投信買賣超股數" in f), 10)
    idx_d = next((i for i, f in enumerate(fields) if "自營商買賣超股數" in f and "自行" not in f and "避險" not in f), 11)
    idx_tot = next((i for i, f in enumerate(fields) if "三大法人買賣超股數" in f), len(fields) - 1)

    res: dict[str, tuple[int, int, int, int]] = {}
    for r in rows:
        if len(r) <= max(idx_f, idx_t, idx_d, idx_tot):
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        res[code] = (
            int(round(parse_int(r[idx_f]) / 1000.0)),
            int(round(parse_int(r[idx_t]) / 1000.0)),
            int(round(parse_int(r[idx_d]) / 1000.0)),
            int(round(parse_int(r[idx_tot]) / 1000.0)),
        )
    return res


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

    res: dict[str, tuple[int, int, int, int]] = {}
    for r in rows:
        if len(r) < 16:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        f_sh = parse_int(r[10]) if len(r) > 10 else 0
        t_sh = parse_int(r[13]) if len(r) > 13 else 0
        tot_sh = parse_int(r[-1])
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


def get_existing_dates() -> set[str]:
    existing: set[str] = set()
    if not HISTORY_DIR.exists():
        return existing
    for p in HISTORY_DIR.glob("*.json.gz"):
        try:
            with gzip.open(p, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
                existing.update(obj.get("days", {}).keys())
        except Exception as exc:
            print(f"[警告] 讀取 {p.name} 失敗：{exc}")
    return existing


def collect_one_day(
    session: requests.Session, dt: date, with_extra: bool
) -> tuple[list[list[Any]] | None, str]:
    """
    回傳 (rows, day_status)：
      - 'ok'：成功取得上市櫃行情
      - 'holiday'：TWSE 與 TPEx 皆回傳 HTTP 200 且確認無交易資料（真正休市日）
      - 'failed'：HTTP 錯誤、連線逾時、或單邊異常（不可寫入 holidays.json，需進 failed_dates.json 重試）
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
    parser = argparse.ArgumentParser(description="台股上市櫃日K、三大法人、融資融券與當沖比自動回補 (v3.7)")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="backfill")
    parser.add_argument("--max-days", type=int, default=18, help="本次最多處理幾個交易日")
    parser.add_argument("--lookback-days", type=int, default=365, help="往回追溯日曆天數")
    parser.add_argument("--with-extra", action="store_true", help="同步抓取融資融券與當沖比")
    parser.add_argument("--write-status-file", type=str, default="", help="將本次新增天數寫入指定暫存檔供 Actions 判斷自動煞車")
    args = parser.parse_args()

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    now_tw = datetime.now(TZ_TW)
    end_date = now_tw.date() if now_tw.hour >= 16 else (now_tw.date() - timedelta(days=1))

    lookback = 10 if args.mode == "daily" else max(30, args.lookback_days)
    start_date = end_date - timedelta(days=lookback)

    existing_dates = get_existing_dates()
    holidays = load_json_set(HOLIDAYS_FILE)
    failed_dates = load_json_set(FAILED_FILE)

    # 先將歷史失敗日期中尚未補齊的日期納入優先重試，再接續一般候選日期
    retry_candidates: list[date] = []
    regular_candidates: list[date] = []
    cur = end_date
    while cur >= start_date:
        if cur.weekday() < 5:
            iso = cur.isoformat()
            if iso not in existing_dates and iso not in holidays:
                if iso in failed_dates:
                    retry_candidates.append(cur)
                else:
                    regular_candidates.append(cur)
        cur -= timedelta(days=1)

    candidates = retry_candidates + regular_candidates

    print(
        f"模式：{args.mode}｜16欄完整：{args.with_extra}｜範圍：{start_date} ~ {end_date}｜"
        f"已存在：{len(existing_dates)} 天｜待重試失敗：{len(retry_candidates)} 天｜待補：{len(candidates)} 天｜上限：{args.max_days} 天"
    )

    if not candidates:
        print("目標區間已全數補齊（0 缺漏），自動煞車結束。")
        if args.write_status_file:
            Path(args.write_status_file).write_text("0", encoding="utf-8")
        return

    session = requests.Session()
    processed = 0
    month_cache: dict[str, dict[str, Any]] = {}
    dirty_months: set[str] = set()

    for dt in candidates:
        if processed >= args.max_days:
            break
        iso = dt.isoformat()
        ym = dt.strftime("%Y-%m")
        print(f"→ 抓取 {iso} ...")
        rows, day_status = collect_one_day(session, dt, with_extra=args.with_extra)

        if day_status == "holiday":
            if (end_date - dt).days >= 3:
                holidays.add(iso)
                failed_dates.discard(iso)
                print(f"  [確認休市] 雙交易所皆無資料，已寫入 holidays.json：{iso}")
            else:
                print(f"  [略過] 近期尚無完整資料，暫不標記休市：{iso}")
            continue

        if day_status == "failed" or rows is None:
            failed_dates.add(iso)
            print(f"  [抓取失敗] API／連線異常，已寫入 failed_dates.json 供下次自動重試：{iso}")
            continue

        if len(rows) < 500:
            failed_dates.add(iso)
            print(f"  [異常] 檔數過少 ({len(rows)})，略過並寫入 failed_dates.json：{iso}")
            continue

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
    print(f"本次回補結束：共新增 {processed} 個交易日（待重試失敗日期：{len(failed_dates)} 天）。")


if __name__ == "__main__":
    main()
