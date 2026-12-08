#!/usr/bin/env python3
"""
軌道 B：唯讀同步主站 v6.6 壓縮冷備份並計算 21 大 VIP 分點 DNA 畫像與事件研究
主站來源（嚴格唯讀，絕不反向寫入）：
  - 主索引：https://traderdreamk.github.io/tw-stock-screener/data/archive/index.json
  - 備援 Raw：https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main/data/archive/index.json
輸出檔案：
  - data/archive_sync/daily_cache.json.gz（精簡快取，不重複儲存新聞全文）
  - data/results/track_b.json（前端軌道 B 儀表板資料）
"""

from __future__ import annotations

import gzip
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
SYNC_DIR = ROOT_DIR / "data" / "archive_sync"
CACHE_FILE = SYNC_DIR / "daily_cache.json.gz"
RESULTS_DIR = ROOT_DIR / "data" / "results"
OUT_FILE = RESULTS_DIR / "track_b.json"

PRIMARY_BASE = "https://traderdreamk.github.io/tw-stock-screener"
FALLBACK_BASE = "https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main"

HEADERS = {
    "User-Agent": "tw-backtest-lab/1.0 (read-only archive sync)",
    "Accept": "application/json, */*",
}


def fetch_with_fallback(session: requests.Session, rel_path: str, is_gzip: bool = False) -> Any | None:
    rel = rel_path.lstrip("/")
    for base in (PRIMARY_BASE, FALLBACK_BASE):
        url = f"{base}/{rel}"
        try:
            resp = session.get(url, headers=HEADERS, timeout=25)
            if resp.status_code == 200 and resp.content:
                if is_gzip:
                    return json.loads(gzip.decompress(resp.content).decode("utf-8"))
                return resp.json()
        except Exception:
            continue
    return None


def extract_archive_entries(index_data: Any) -> list[tuple[str, str]]:
    """相容不同 index.json 鍵名結構，回傳 [(trade_date, rel_path), ...]。"""
    entries: list[tuple[str, str]] = []
    if not isinstance(index_data, dict):
        return entries

    # 常見格式 1: {"dates": ["2026-12-08", ...]} 或 {"days": [...]}
    for key in ("dates", "days", "available_dates"):
        val = index_data.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and len(item) == 10:
                    ym = item[:7]
                    entries.append((item, f"data/archive/{ym}/{item}.json.gz"))
                elif isinstance(item, dict):
                    dt = item.get("trade_date") or item.get("date")
                    p = item.get("path") or item.get("file")
                    if dt:
                        if not p:
                            p = f"data/archive/{dt[:7]}/{dt}.json.gz"
                        elif not p.startswith("data/"):
                            p = f"data/archive/{p.lstrip('/')}"
                        entries.append((dt, p))

    # 常見格式 2: {"files": [{"date":..., "path":...}]} 或 {"entries": [...]}
    for key in ("files", "entries", "archives"):
        val = index_data.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.endswith(".json.gz"):
                    dt = Path(item).name.replace(".json.gz", "")
                    p = item if item.startswith("data/") else f"data/archive/{item.lstrip('/')}"
                    entries.append((dt, p))
                elif isinstance(item, dict):
                    dt = item.get("trade_date") or item.get("date")
                    p = item.get("path") or item.get("file")
                    if dt and p:
                        if not p.startswith("data/"):
                            p = f"data/archive/{p.lstrip('/')}"
                        entries.append((dt, p))

    # 去重並依日期排序
    dedup = dict(entries)
    return sorted(dedup.items())


def load_cache() -> dict[str, Any]:
    if CACHE_FILE.exists():
        try:
            with gzip.open(CACHE_FILE, "rt", encoding="utf-8") as fp:
                return json.load(fp)
        except Exception:
            pass
    return {"schema_version": "1.0", "days": {}}


def save_cache(cache: dict[str, Any]) -> None:
    SYNC_DIR.mkdir(parents=True, exist_ok=True)
    with gzip.open(CACHE_FILE, "wt", encoding="utf-8", compresslevel=9) as fp:
        json.dump(cache, fp, ensure_ascii=False, separators=(",", ":"))


def extract_compact_day(raw_day: dict[str, Any]) -> dict[str, Any]:
    """從主站完整每日冷備份提取軌道 B 所需的精簡資料（大幅節省空間）。"""
    cols = raw_day.get("stock_cols") or []
    stocks = raw_day.get("stocks") or []

    def col_idx(name: str, default: int) -> int:
        return cols.index(name) if name in cols else default

    i_code = col_idx("code", 0)
    i_name = col_idx("name", 1)
    i_o = col_idx("o", 4)
    i_h = col_idx("h", 5)
    i_l = col_idx("l", 6)
    i_c = col_idx("c", 7)

    prices: dict[str, list[Any]] = {}
    for row in stocks:
        if len(row) <= i_c:
            continue
        code = str(row[i_code]).strip()
        prices[code] = [row[i_name], row[i_o], row[i_h], row[i_l], row[i_c]]

    brokers_raw = raw_day.get("brokers") or {}
    branches_compact = []
    for br in brokers_raw.get("branches") or []:
        branches_compact.append({
            "name": br.get("name", ""),
            "brokerCode": br.get("brokerCode", ""),
            "branchCode": br.get("branchCode", ""),
            "role": br.get("role", "VIP"),
            "buy": br.get("buy") or [],
            "sell": br.get("sell") or [],
        })

    return {
        "trade_date": raw_day.get("trade_date", ""),
        "settled": raw_day.get("settled", True),
        "tdcc_week": raw_day.get("tdcc_week", ""),
        "notice_codes": sorted((raw_day.get("notice") or {}).keys()),
        "disposal_codes": sorted((raw_day.get("disposal") or {}).keys()),
        "branches": branches_compact,
        "prices": prices,
    }


def extract_item_code_lots(item: Any) -> tuple[str | None, float]:
    """相容買賣超清單為 dict 或 list 格式。"""
    if isinstance(item, dict):
        code = str(item.get("code") or item.get("stock_id") or "").strip()
        lots = float(item.get("net") or item.get("lots") or item.get("vol") or 0)
        return (code or None), lots
    if isinstance(item, list) and len(item) >= 2:
        code = str(item[0]).strip()
        try:
            lots = float(item[-1])
        except (TypeError, ValueError):
            lots = 0.0
        return (code or None), lots
    return None, 0.0


def build_track_b_report(cache: dict[str, Any], sync_ok: bool) -> dict[str, Any]:
    days_map: dict[str, Any] = cache.get("days") or {}
    dates = sorted(days_map.keys())
    n_days = len(dates)

    # 統計每個分點的 DNA 指標
    broker_stats: dict[str, dict[str, Any]] = {}
    cobuy_stats: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "t1_rets": [], "t3_rets": []}
    )
    event_stats = {
        "notice": {"count": 0, "t1": [], "t3": [], "t5": []},
        "disposal": {"count": 0, "t1": [], "t3": [], "t5": []},
    }

    for idx, dt in enumerate(dates):
        day_obj = days_map[dt]
        prices_t0 = day_obj.get("prices") or {}
        day_t1 = days_map[dates[idx + 1]] if idx + 1 < n_days else None
        day_t3 = days_map[dates[idx + 3]] if idx + 3 < n_days else None
        day_t5 = days_map[dates[idx + 5]] if idx + 5 < n_days else None

        # 建立 T+1 各分點賣超集合（判定是否隔日反手倒貨）
        t1_sell_by_branch: dict[str, set[str]] = defaultdict(set)
        if day_t1:
            for br1 in day_t1.get("branches") or []:
                bname1 = br1.get("name", "")
                for item in br1.get("sell") or []:
                    c1, _ = extract_item_code_lots(item)
                    if c1:
                        t1_sell_by_branch[bname1].add(c1)

        # 記錄當日每檔股票被哪些分點買超（算共同買超）
        stock_buyers: dict[str, list[str]] = defaultdict(list)

        for br in day_obj.get("branches") or []:
            bname = br.get("name", "未命名分點")
            if bname not in broker_stats:
                broker_stats[bname] = {
                    "name": bname,
                    "brokerCode": br.get("brokerCode", ""),
                    "branchCode": br.get("branchCode", ""),
                    "role": br.get("role", "VIP"),
                    "buy_events": 0,
                    "t1_evaluated": 0,
                    "reverse_dump_cnt": 0,
                    "open_high_close_low_cnt": 0,
                    "t1_rets": [],
                    "t3_rets": [],
                    "t5_rets": [],
                }
            st = broker_stats[bname]

            for item in (br.get("buy") or [])[:15]:
                code, _lots = extract_item_code_lots(item)
                if not code or code not in prices_t0:
                    continue
                st["buy_events"] += 1
                stock_buyers[code].append(bname)

                p0 = prices_t0[code]
                c0 = p0[4]
                if not c0 or c0 <= 0:
                    continue

                if day_t1 and code in (day_t1.get("prices") or {}):
                    p1 = day_t1["prices"][code]
                    o1, c1 = p1[1], p1[4]
                    if o1 and c1 and o1 > 0:
                        st["t1_evaluated"] += 1
                        if code in t1_sell_by_branch.get(bname, set()):
                            st["reverse_dump_cnt"] += 1
                        if o1 > c0 and c1 < o1:
                            st["open_high_close_low_cnt"] += 1
                        st["t1_rets"].append((c1 - o1) / o1 * 100.0)

                if day_t3 and code in (day_t3.get("prices") or {}):
                    c3 = day_t3["prices"][code][4]
                    o1 = day_t1["prices"][code][1] if (day_t1 and code in (day_t1.get("prices") or {})) else c0
                    if c3 and o1 and o1 > 0:
                        st["t3_rets"].append((c3 - o1) / o1 * 100.0)

                if day_t5 and code in (day_t5.get("prices") or {}):
                    c5 = day_t5["prices"][code][4]
                    o1 = day_t1["prices"][code][1] if (day_t1 and code in (day_t1.get("prices") or {})) else c0
                    if c5 and o1 and o1 > 0:
                        st["t5_rets"].append((c5 - o1) / o1 * 100.0)

        # 共同買超配對
        for code, buyers in stock_buyers.items():
            uniq = sorted(set(buyers))
            if len(uniq) < 2:
                continue
            o1 = day_t1["prices"][code][1] if (day_t1 and code in (day_t1.get("prices") or {})) else None
            c1 = day_t1["prices"][code][4] if (day_t1 and code in (day_t1.get("prices") or {})) else None
            c3 = day_t3["prices"][code][4] if (day_t3 and code in (day_t3.get("prices") or {})) else None
            for i in range(len(uniq)):
                for j in range(i + 1, len(uniq)):
                    pair = (uniq[i], uniq[j])
                    cobuy_stats[pair]["count"] += 1
                    if o1 and c1 and o1 > 0:
                        cobuy_stats[pair]["t1_rets"].append((c1 - o1) / o1 * 100.0)
                    if o1 and c3 and o1 > 0:
                        cobuy_stats[pair]["t3_rets"].append((c3 - o1) / o1 * 100.0)

        # 注意股／處置股事件研究
        for ev_key, field in (("notice", "notice_codes"), ("disposal", "disposal_codes")):
            for code in day_obj.get(field) or []:
                event_stats[ev_key]["count"] += 1
                if not day_t1 or code not in (day_t1.get("prices") or {}):
                    continue
                o1 = day_t1["prices"][code][1]
                c1 = day_t1["prices"][code][4]
                if not o1 or o1 <= 0:
                    continue
                if c1:
                    event_stats[ev_key]["t1"].append((c1 - o1) / o1 * 100.0)
                if day_t3 and code in (day_t3.get("prices") or {}):
                    c3 = day_t3["prices"][code][4]
                    if c3:
                        event_stats[ev_key]["t3"].append((c3 - o1) / o1 * 100.0)
                if day_t5 and code in (day_t5.get("prices") or {}):
                    c5 = day_t5["prices"][code][4]
                    if c5:
                        event_stats[ev_key]["t5"].append((c5 - o1) / o1 * 100.0)

    def avg(arr: list[float]) -> float | None:
        return round(sum(arr) / len(arr), 2) if arr else None

    def win_rate(arr: list[float]) -> float | None:
        return round(sum(1 for x in arr if x > 0) / len(arr) * 100.0, 1) if arr else None

    brokers_out = []
    for st in broker_stats.values():
        eval_n = st["t1_evaluated"]
        brokers_out.append({
            "name": st["name"],
            "brokerCode": st["brokerCode"],
            "branchCode": st["branchCode"],
            "role": st["role"],
            "buy_events": st["buy_events"],
            "t1_samples": eval_n,
            "reverse_dump_pct": round(st["reverse_dump_cnt"] / eval_n * 100.0, 1) if eval_n else None,
            "open_high_close_low_pct": round(st["open_high_close_low_cnt"] / eval_n * 100.0, 1) if eval_n else None,
            "t1_avg_ret": avg(st["t1_rets"]),
            "t3_avg_ret": avg(st["t3_rets"]),
            "t5_avg_ret": avg(st["t5_rets"]),
            "t3_win_rate": win_rate(st["t3_rets"]),
            "low_sample": eval_n < 30,
        })
    brokers_out.sort(key=lambda x: x["buy_events"], reverse=True)

    cobuy_out = []
    for (b1, b2), cst in cobuy_stats.items():
        cobuy_out.append({
            "pair": f"{b1} ＋ {b2}",
            "count": cst["count"],
            "t1_avg_ret": avg(cst["t1_rets"]),
            "t3_avg_ret": avg(cst["t3_rets"]),
            "t3_win_rate": win_rate(cst["t3_rets"]),
            "low_sample": cst["count"] < 30,
        })
    cobuy_out.sort(key=lambda x: x["count"], reverse=True)

    events_out = {}
    for ev_key, est in event_stats.items():
        events_out[ev_key] = {
            "count": est["count"],
            "t1_avg_ret": avg(est["t1"]),
            "t3_avg_ret": avg(est["t3"]),
            "t5_avg_ret": avg(est["t5"]),
            "low_sample": len(est["t1"]) < 30,
        }

    return {
        "generated_at": datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M"),
        "sync_ok": sync_ok,
        "days_count": n_days,
        "date_range": [dates[0], dates[-1]] if dates else [],
        "unlock_target_days": 30,
        "sample_warning": n_days < 30,
        "brokers": brokers_out,
        "cobuy_top": cobuy_out[:15],
        "events": events_out,
    }


def main() -> None:
    session = requests.Session()
    cache = load_cache()
    days_map: dict[str, Any] = cache.setdefault("days", {})

    index_data = fetch_with_fallback(session, "data/archive/index.json", is_gzip=False)
    sync_ok = index_data is not None
    added = 0

    if index_data:
        entries = extract_archive_entries(index_data)
        print(f"主站冷備份索引共發現 {len(entries)} 個交易日。")
        for trade_date, rel_path in entries:
            if trade_date in days_map:
                continue
            print(f"→ 同步主站冷備份：{trade_date} ({rel_path})")
            raw_day = fetch_with_fallback(session, rel_path, is_gzip=True)
            if raw_day:
                days_map[trade_date] = extract_compact_day(raw_day)
                added += 1
        if added > 0:
            save_cache(cache)
    else:
        print("[提示] 暫時無法連線至主站冷備份索引，將以現有快取重新計算報表。")

    report = build_track_b_report(cache, sync_ok)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"軌道 B 同步完成：新增 {added} 天，目前累計 {report['days_count']} 天。")


if __name__ == "__main__":
    main()
