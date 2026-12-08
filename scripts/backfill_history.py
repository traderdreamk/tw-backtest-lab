#!/usr/bin/env python3
"""
軌道 A：可續傳的台股上市櫃日 K 與三大法人歷史回補腳本（免金鑰）
資料來源：
  - 上市（TWSE）：RWD MI_INDEX（每日收盤行情）＋ T86（三大法人買賣超）
  - 上櫃（TPEx）：每日收盤行情 ＋ 三大法人買賣超（支援新版與舊版 JSON 介面自動備援）
儲存格式：data/history/YYYY-MM.json.gz（gzip-9 壓縮）
單位統一：開高低收（元）、成交量與法人買賣超（張）
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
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

COLS = ["code", "name", "market", "o", "h", "l", "c", "vol", "f", "t", "d", "inst"]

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


def sleep_polite(min_sec: float = 2.5, max_sec: float = 4.5) -> None:
    time.sleep(random.uniform(min_sec, max_sec))


def fetch_json_with_retry(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    timeout: int = 25,
) -> dict[str, Any] | None:
    """帶漸進退避重試的 JSON 抓取，避免被官方伺服器擋流。"""
    backoff = [10, 30, 60]
    for attempt in range(len(backoff) + 1):
        try:
            resp = session.get(url, params=params, headers=HEADERS, timeout=timeout)
            if resp.status_code == 200:
                text = resp.text.strip()
                if not text:
                    return None
                return resp.json()
            if resp.status_code in (403, 429, 500, 502, 503, 504):
                if attempt < len(backoff):
                    wait = backoff[attempt] + random.uniform(1, 5)
                    print(f"  [重試] HTTP {resp.status_code}，等待 {wait:.1f} 秒後重試：{url}")
                    time.sleep(wait)
                    continue
            return None
        except (requests.RequestException, ValueError) as exc:
            if attempt < len(backoff):
                wait = backoff[attempt] + random.uniform(1, 5)
                print(f"  [重試] 連線例外 ({exc})，等待 {wait:.1f} 秒後重試")
                time.sleep(wait)
            else:
                print(f"  [失敗] 無法取得資料：{url} ({exc})")
                return None
    return None


def parse_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("+", "")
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
    """僅保留一般個股與 ETF（4～6 碼），過濾權證與牛熊證。"""
    c = code.strip()
    if not VALID_CODE_RE.match(c):
        return False
    # 常見 6 碼多為權證（03~08開頭），但 00xxxx（ETF，如 00878, 00919, 006208）須保留
    if len(c) == 6 and not c.startswith("00"):
        return False
    if len(c) == 5 and not c.startswith("00"):
        return False
    return True


def fetch_twse_quotes(session: requests.Session, dt: date) -> dict[str, dict[str, Any]]:
    """抓取上市每日收盤行情（RWD MI_INDEX）。"""
    ymd = dt.strftime("%Y%m%d")
    url = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
    data = fetch_json_with_retry(
        session, url, params={"date": ymd, "type": "ALLBUT0999", "response": "json"}
    )
    if not data or data.get("stat") != "OK":
        return {}

    rows = []
    # 新版 RWD 格式放在 tables 裡，找出「每日收盤行情」表格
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
        o = parse_float(r[5])
        h = parse_float(r[6])
        l = parse_float(r[7])
        c = parse_float(r[8])
        vol_shares = parse_int(r[2])
        if c is None or c <= 0:
            continue
        if o is None or o <= 0:
            o = c
        if h is None or h <= 0:
            h = max(o, c)
        if l is None or l <= 0:
            l = min(o, c)
        result[code] = {
            "name": str(r[1]).strip(),
            "market": "TWSE",
            "o": round(o, 2),
            "h": round(h, 2),
            "l": round(l, 2),
            "c": round(c, 2),
            "vol": int(round(vol_shares / 1000.0)),  # 股 -> 張
        }
    return result


def fetch_twse_inst(session: requests.Session, dt: date) -> dict[str, tuple[int, int, int, int]]:
    """抓取上市三大法人買賣超（RWD T86，單位由股轉為張）。"""
    ymd = dt.strftime("%Y%m%d")
    url = "https://www.twse.com.tw/rwd/zh/fund/T86"
    data = fetch_json_with_retry(
        session, url, params={"date": ymd, "selectType": "ALLBUT0999", "response": "json"}
    )
    if not data or data.get("stat") != "OK":
        return {}

    fields = data.get("fields") or []
    rows = data.get("data") or []
    if not rows:
        return {}

    # 動態找欄位索引（避免證交所微調欄位順序）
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
        f_lots = int(round(parse_int(r[idx_f]) / 1000.0))
        t_lots = int(round(parse_int(r[idx_t]) / 1000.0))
        d_lots = int(round(parse_int(r[idx_d]) / 1000.0))
        tot_lots = int(round(parse_int(r[idx_tot]) / 1000.0))
        res[code] = (f_lots, t_lots, d_lots, tot_lots)
    return res


def to_roc_slash(dt: date) -> str:
    return f"{dt.year - 1911}/{dt.month:02d}/{dt.day:02d}"


def fetch_tpex_quotes(session: requests.Session, dt: date) -> dict[str, dict[str, Any]]:
    """抓取上櫃每日收盤行情（支援新版與舊版 TPEx 端點備援）。"""
    roc = to_roc_slash(dt)
    ymd_slash = dt.strftime("%Y/%m/%d")

    endpoints = [
        (
            "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes",
            {"date": ymd_slash, "id": "", "response": "json"},
        ),
        (
            "https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php",
            {"l": "zh-tw", "d": roc, "o": "json"},
        ),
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

    result: dict[str, dict[str, Any]] = {}
    for r in rows:
        if len(r) < 8:
            continue
        code = str(r[0]).strip()
        if not is_target_security(code):
            continue
        # TPEx 欄位：[0]代號 [1]名稱 [2]收盤 [3]漲跌 [4]開盤 [5]最高 [6]最低 [7]均價 [8]成交股數
        c = parse_float(r[2])
        o = parse_float(r[4])
        h = parse_float(r[5])
        l = parse_float(r[6])
        vol_idx = 8 if len(r) > 8 else 7
        vol_shares = parse_int(r[vol_idx])
        if c is None or c <= 0:
            continue
        if o is None or o <= 0:
            o = c
        if h is None or h <= 0:
            h = max(o, c)
        if l is None or l <= 0:
            l = min(o, c)
        result[code] = {
            "name": str(r[1]).strip(),
            "market": "TPEx",
            "o": round(o, 2),
            "h": round(h, 2),
            "l": round(l, 2),
            "c": round(c, 2),
            "vol": int(round(vol_shares / 1000.0)),
        }
    return result


def fetch_tpex_inst(session: requests.Session, dt: date) -> dict[str, tuple[int, int, int, int]]:
    """抓取上櫃三大法人買賣超（單位轉為張）。"""
    roc = to_roc_slash(dt)
    ymd_slash = dt.strftime("%Y/%m/%d")

    endpoints = [
        (
            "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade",
            {"type": "Daily", "sect": "AL", "date": ymd_slash, "id": "", "response": "json"},
        ),
        (
            "https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php",
            {"l": "zh-tw", "se": "AL", "t": "D", "d": roc, "o": "json"},
        ),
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
        # TPEx 三大法人標準欄位：外資淨買超(10)、投信淨買超(13)、自營商合計淨買超(22 或 len-2)、三大合計(len-1)
        f_shares = parse_int(r[10]) if len(r) > 10 else 0
        t_shares = parse_int(r[13]) if len(r) > 13 else 0
        tot_shares = parse_int(r[-1])
        d_shares = tot_shares - f_shares - t_shares
        res[code] = (
            int(round(f_shares / 1000.0)),
            int(round(t_shares / 1000.0)),
            int(round(d_shares / 1000.0)),
            int(round(tot_shares / 1000.0)),
        )
    return res


def load_month_file(ym: str) -> dict[str, Any]:
    path = HISTORY_DIR / f"{ym}.json.gz"
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as fp:
            return json.load(fp)
    return {"schema_version": "1.0", "month": ym, "cols": COLS, "days": {}}


def save_month_file(ym: str, payload: dict[str, Any]) -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    # 依日期排序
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
    path.write_text(
        json.dumps(sorted(items), ensure_ascii=False, indent=2), encoding="utf-8"
    )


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


def collect_one_day(session: requests.Session, dt: date) -> list[list[Any]] | None:
    """抓取單一交易日的全市場上市櫃日 K 與三大法人（共 4 次請求）。"""
    twse_q = fetch_twse_quotes(session, dt)
    sleep_polite()
    if not twse_q:
        # 上市沒資料幾乎代表休市日
        return None

    twse_i = fetch_twse_inst(session, dt)
    sleep_polite()

    tpex_q = fetch_tpex_quotes(session, dt)
    sleep_polite()

    tpex_i = fetch_tpex_inst(session, dt)
    sleep_polite()

    rows: list[list[Any]] = []
    for code, q in twse_q.items():
        f_l, t_l, d_l, tot_l = twse_i.get(code, (0, 0, 0, 0))
        rows.append([
            code, q["name"], q["market"],
            q["o"], q["h"], q["l"], q["c"], q["vol"],
            f_l, t_l, d_l, tot_l,
        ])
    for code, q in tpex_q.items():
        f_l, t_l, d_l, tot_l = tpex_i.get(code, (0, 0, 0, 0))
        rows.append([
            code, q["name"], q["market"],
            q["o"], q["h"], q["l"], q["c"], q["vol"],
            f_l, t_l, d_l, tot_l,
        ])

    rows.sort(key=lambda x: x[0])
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="台股上市櫃日K與三大法人歷史回補")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="backfill")
    parser.add_argument("--max-days", type=int, default=22, help="本次最多處理幾個交易日")
    parser.add_argument("--lookback-days", type=int, default=365, help="往回追溯日曆天數")
    args = parser.parse_args()

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    now_tw = datetime.now(TZ_TW)
    # 台灣時間 16:30 前不抓當日（三大法人尚未完整公布）
    end_date = now_tw.date() if now_tw.hour >= 16 else (now_tw.date() - timedelta(days=1))

    lookback = 10 if args.mode == "daily" else max(30, args.lookback_days)
    start_date = end_date - timedelta(days=lookback)

    existing_dates = get_existing_dates()
    holidays = load_json_set(HOLIDAYS_FILE)
    failed_dates = load_json_set(FAILED_FILE)

    # 產生待補日期清單（由近往遠補，讓最新資料最先到位）
    candidates: list[date] = []
    cur = end_date
    while cur >= start_date:
        if cur.weekday() < 5:  # 週一～週五
            iso = cur.isoformat()
            if iso not in existing_dates and iso not in holidays:
                candidates.append(cur)
        cur -= timedelta(days=1)

    print(
        f"模式：{args.mode}｜範圍：{start_date} ~ {end_date}｜"
        f"已存在：{len(existing_dates)} 天｜待補候選：{len(candidates)} 天｜本次上限：{args.max_days} 天"
    )

    session = requests.Session()
    processed_trading_days = 0
    month_cache: dict[str, dict[str, Any]] = {}
    dirty_months: set[str] = set()

    for dt in candidates:
        if processed_trading_days >= args.max_days:
            break
        iso = dt.isoformat()
        ym = dt.strftime("%Y-%m")
        print(f"→ 抓取 {iso} ...")
        rows = collect_one_day(session, dt)

        if rows is None:
            # 過去 3 天內無資料可能是還沒公布，不寫入休市表；3 天以前無資料則標為休市日
            if (end_date - dt).days >= 3:
                holidays.add(iso)
                print(f"  [休市/無資料] 已記錄至 holidays.json：{iso}")
            else:
                print(f"  [略過] 近期尚無完整資料：{iso}")
            continue

        if len(rows) < 500:
            failed_dates.add(iso)
            print(f"  [異常] 檔數過少 ({len(rows)})，略過並記錄至 failed_dates.json")
            continue

        if ym not in month_cache:
            month_cache[ym] = load_month_file(ym)
        month_cache[ym]["days"][iso] = rows
        dirty_months.add(ym)
        failed_dates.discard(iso)
        processed_trading_days += 1
        print(f"  [完成] {iso} 共收錄 {len(rows)} 檔上市櫃個股")

        # 每 5 個交易日即時存一次盤，確保中途斷線也能續傳
        if processed_trading_days % 5 == 0:
            for dym in list(dirty_months):
                save_month_file(dym, month_cache[dym])
                dirty_months.discard(dym)
            save_json_set(HOLIDAYS_FILE, holidays)
            save_json_set(FAILED_FILE, failed_dates)

    for dym in dirty_months:
        save_month_file(dym, month_cache[dym])
    save_json_set(HOLIDAYS_FILE, holidays)
    save_json_set(FAILED_FILE, failed_dates)
    print(f"本次回補結束：共新增 {processed_trading_days} 個交易日。")


if __name__ == "__main__":
    main()
