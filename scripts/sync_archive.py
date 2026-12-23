#!/usr/bin/env python3
"""
軌道 B（v4.3）：
  1. 唯讀同步主站壓縮冷備份與每週集保（TDCC）
  2. 智慧偵測主站改版重跑（若 index.json 的 broker_branches 數量變動，或為最新 2 個交易日，強制重新同步，
     確保主站新增外資分點與新角色分類即時生效，不卡舊快取）
  3. 以最新一日主站名單作為權威角色對照表（外資券商／波段型分點／隔日沖），自動統一歷史舊檔的角色標籤
  4. 自動合併「本機歷史回補分點（broker_history.json.gz）」＋「主站每日冷備份（daily_cache.json.gz）」
  5. 統計嚴謹性強化（P1-6）：分點 DNA 評級必須同時滿足「獨立交易天數 active_days >= 30」且「樣本筆數 t1_samples >= 30」，
     避免 2 天 × 15 檔 = 30 筆就過早下定論；同時揭露統計範圍為「每日公開前 15 名」並加入版本元資料
  6. v4.3 修正：SWING_KEY_BRANCHES 相容有無連字號（凱基-信義／凱基信義等），鎖漲停判定補上 c0 >= h0 * 0.995 與 < 0.105 防呆
  7. 輸出跨站共用輕量 API：data/results/broker_dna_api.json
"""

from __future__ import annotations

import gzip
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ENGINE_VERSION = "4.3"
DATA_VERSION = "2.0"

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
SYNC_DIR = ROOT_DIR / "data" / "archive_sync"
CACHE_FILE = SYNC_DIR / "daily_cache.json.gz"
BROKER_HIST_FILE = SYNC_DIR / "broker_history.json.gz"
TDCC_CACHE_FILE = SYNC_DIR / "tdcc_cache.json.gz"
RESULTS_DIR = ROOT_DIR / "data" / "results"
OUT_FILE = RESULTS_DIR / "track_b.json"
BROKER_API_FILE = RESULTS_DIR / "broker_dna_api.json"

PRIMARY_BASE = "https://traderdreamk.github.io/tw-stock-screener"
FALLBACK_BASE = "https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main"

HEADERS = {
    "User-Agent": "tw-backtest-lab/4.3 (read-only archive sync)",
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


def extract_archive_entries(index_data: Any) -> list[tuple[str, str, int]]:
    """回傳 [(trade_date, rel_path, expected_broker_branches), ...]"""
    entries_map: dict[str, tuple[str, int]] = {}
    if not isinstance(index_data, dict):
        return []

    for key in ("days", "dates", "files", "entries", "archives"):
        val = index_data.get(key)
        if not isinstance(val, list):
            continue
        for item in val:
            if isinstance(item, str):
                if item.endswith(".json.gz"):
                    dt = Path(item).name.replace(".json.gz", "")
                    p = item if item.startswith("data/") else f"data/archive/{item.lstrip('/')}"
                    entries_map[dt] = (p, 0)
                elif len(item) == 10:
                    entries_map[item] = (f"data/archive/{item[:7]}/{item}.json.gz", 0)
            elif isinstance(item, dict):
                dt = item.get("date") or item.get("trade_date")
                p = item.get("file") or item.get("path")
                br_cnt = int(item.get("broker_branches") or 0)
                if dt:
                    if not p:
                        p = f"data/archive/{dt[:7]}/{dt}.json.gz"
                    elif not p.startswith("data/"):
                        p = f"data/archive/{p.lstrip('/')}"
                    entries_map[dt] = (p, br_cnt)

    return [(dt, p, br_cnt) for dt, (p, br_cnt) in sorted(entries_map.items())]


def load_gz_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if path.exists():
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                return json.load(fp)
        except Exception:
            pass
    return default


def save_gz_json(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=9) as fp:
        json.dump(obj, fp, ensure_ascii=False, separators=(",", ":"))


def load_track_a_prices() -> dict[str, dict[str, list[Any]]]:
    prices_by_date: dict[str, dict[str, list[Any]]] = {}
    if not HISTORY_DIR.exists():
        return prices_by_date
    for path in sorted(HISTORY_DIR.glob("*.json.gz")):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fp:
                obj = json.load(fp)
            for dt, rows in (obj.get("days") or {}).items():
                p_map: dict[str, list[Any]] = {}
                for r in rows:
                    if len(r) >= 7:
                        p_map[str(r[0])] = [r[1], float(r[3]), float(r[4]), float(r[5]), float(r[6])]
                prices_by_date[dt] = p_map
        except Exception:
            continue
    return prices_by_date


def classify_mops_event(title: str, tag: str) -> str | None:
    t = f"{tag} {title}"
    if any(k in t for k in ("庫藏股", "買回本公司股份")):
        return "mops_buyback"
    if any(k in t for k in ("營收", "營業收入")):
        return "mops_revenue"
    if any(k in t for k in ("法說", "法人說明會")):
        return "mops_investor_conf"
    if any(k in t for k in ("現金增資", "減資", "股利", "盈餘分配")):
        return "mops_capital"
    return None


def extract_compact_day(raw_day: dict[str, Any]) -> dict[str, Any]:
    cols = raw_day.get("stock_cols") or []
    stocks = raw_day.get("stocks") or []

    def col_idx(name: str, default: int) -> int:
        return cols.index(name) if name in cols else default

    i_code, i_name = col_idx("code", 0), col_idx("name", 1)
    i_o, i_h, i_l, i_c = col_idx("o", 4), col_idx("h", 5), col_idx("l", 6), col_idx("c", 7)

    prices: dict[str, list[Any]] = {}
    names: dict[str, str] = {}
    for row in stocks:
        if len(row) <= i_c:
            continue
        code = str(row[i_code]).strip()
        names[code] = str(row[i_name]).strip()
        prices[code] = [row[i_name], row[i_o], row[i_h], row[i_l], row[i_c]]

    brokers_raw = raw_day.get("brokers") or {}
    branches_compact = []
    for br in brokers_raw.get("branches") or []:
        branches_compact.append({
            "name": br.get("name", ""),
            "hq": br.get("hq") or br.get("brokerCode") or "",
            "b": br.get("b") or br.get("branchCode") or "",
            "role": br.get("role", "VIP"),
            "buy": br.get("buy") or [],
            "sell": br.get("sell") or [],
        })

    mops_events: dict[str, list[str]] = defaultdict(list)
    for item in (raw_day.get("news") or {}).get("mops") or []:
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        ev_cat = classify_mops_event(str(item.get("title") or ""), str(item.get("tag") or ""))
        if ev_cat and code not in mops_events[ev_cat]:
            mops_events[ev_cat].append(code)

    etf_nav = raw_day.get("etf_nav") or {}
    etf_list = []
    for code, vals in etf_nav.items():
        if isinstance(vals, list) and len(vals) >= 2 and vals[1] is not None:
            try:
                etf_list.append({
                    "code": code,
                    "name": names.get(code, code),
                    "nav": round(float(vals[0]), 2),
                    "premium_pct": round(float(vals[1]), 2),
                })
            except (TypeError, ValueError):
                pass
    etf_list.sort(key=lambda x: abs(x["premium_pct"]), reverse=True)

    return {
        "trade_date": raw_day.get("trade_date", ""),
        "settled": raw_day.get("settled", True),
        "tdcc_week": raw_day.get("tdcc_week", ""),
        "notice_codes": sorted((raw_day.get("notice") or {}).keys()),
        "disposal_codes": sorted((raw_day.get("disposal") or {}).keys()),
        "mops_events": dict(mops_events),
        "etf_anomalies": etf_list[:12],
        "branches": branches_compact,
        "prices": prices,
    }


def extract_item(item: Any) -> tuple[str | None, str, float]:
    if isinstance(item, dict):
        code = str(item.get("code") or item.get("stock_id") or "").strip()
        name = str(item.get("name") or code).strip()
        lots = float(item.get("net") or item.get("lots") or item.get("vol") or 0)
        return (code or None), name, lots
    if isinstance(item, list) and len(item) >= 2:
        code = str(item[0]).strip()
        try:
            lots = float(item[-1])
        except (TypeError, ValueError):
            lots = 0.0
        return (code or None), code, lots
    return None, "", 0.0


def grade_broker_dna(
    samples: int,
    active_days: int,
    dump_pct: float | None,
    ohcl_pct: float | None,
    t3_ret: float | None,
) -> tuple[str, str]:
    """
    自動評定分點 DNA 等級：(等級標籤, 類型代碼)
    v3.7 嚴謹門檻：必須同時滿足「獨立交易天數 active_days >= 30」且「樣本筆數 samples >= 30」，
    避免 2 天 × 15 檔 = 30 筆就過早評級。
    """
    if samples < 30 or active_days < 30:
        return "觀察累積中", "accumulating"
    if (dump_pct is not None and dump_pct >= 45.0) or (ohcl_pct is not None and ohcl_pct >= 55.0):
        return "隔日沖警戒", "daytrade_warn"
    if (dump_pct is None or dump_pct < 35.0) and (t3_ret is not None and t3_ret >= 0.5):
        return "波段護盤主力", "swing_star"
    if t3_ret is not None and t3_ret <= -2.0:
        return "追高風險分點", "daytrade_warn"
    if (dump_pct is None or dump_pct < 30.0) and (t3_ret is not None and t3_ret >= -1.2):
        return "抗跌穩健分點", "swing_star"
    return "短線活躍分點", "neutral"


def build_authoritative_roles(dates: list[str], days_map: dict[str, Any]) -> dict[str, str]:
    """以最新一日的主站分點角色為權威標準，避免舊日期的舊分類名（如波段主力／總公司/法人）殘留污染篩選按鈕。"""
    auth: dict[str, str] = {}
    for dt in dates:
        for br in days_map[dt].get("branches") or []:
            bname = br.get("name", "")
            role = br.get("role", "")
            if bname and role:
                auth[bname] = role
    return auth


def compute_broker_dna(
    dates: list[str],
    days_map: dict[str, Any],
    all_dates: list[str],
    merged_prices: dict[str, dict[str, list[Any]]],
    exclude_etf: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    auth_roles = build_authoritative_roles(dates, days_map)
    broker_stats: dict[str, dict[str, Any]] = {}
    cobuy_stats: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "t1_rets": [], "t3_rets": []}
    )
    latest_dt = dates[-1] if dates else ""

    for dt in dates:
        day_obj = days_map[dt]
        p_t0 = merged_prices.get(dt) or {}
        d_idx = date_to_idx.get(dt, -1)
        dt_t1 = all_dates[d_idx + 1] if (d_idx >= 0 and d_idx + 1 < len(all_dates)) else None
        dt_t3 = all_dates[d_idx + 3] if (d_idx >= 0 and d_idx + 3 < len(all_dates)) else None
        dt_t5 = all_dates[d_idx + 5] if (d_idx >= 0 and d_idx + 5 < len(all_dates)) else None

        p_t1 = merged_prices.get(dt_t1) if dt_t1 else None
        p_t3 = merged_prices.get(dt_t3) if dt_t3 else None
        p_t5 = merged_prices.get(dt_t5) if dt_t5 else None

        t1_sell_by_branch: dict[str, set[str]] = defaultdict(set)
        if dt_t1 and dt_t1 in days_map:
            for br1 in days_map[dt_t1].get("branches") or []:
                bname1 = br1.get("name", "")
                for item in br1.get("sell") or []:
                    c1, _, _ = extract_item(item)
                    if c1:
                        t1_sell_by_branch[bname1].add(c1)

        stock_buyers: dict[str, list[str]] = defaultdict(list)

        for br in day_obj.get("branches") or []:
            bname = br.get("name", "未命名分點")
            norm_role = auth_roles.get(bname, br.get("role", "VIP"))
            if bname not in broker_stats:
                broker_stats[bname] = {
                    "name": bname,
                    "hq": br.get("hq") or br.get("brokerCode") or "",
                    "b": br.get("b") or br.get("branchCode") or "",
                    "role": norm_role,
                    "active_dates": set(),
                    "buy_events": 0,
                    "t1_price_samples": 0,
                    "t1_dump_samples": 0,
                    "reverse_dump_cnt": 0,
                    "open_high_close_low_cnt": 0,
                    "t1_rets": [],
                    "t3_rets": [],
                    "t5_rets": [],
                    "latest_buys": [],
                }
            st = broker_stats[bname]
            st["role"] = norm_role

            picked = 0
            for item in br.get("buy") or []:
                code, name, lots = extract_item(item)
                if not code:
                    continue
                if exclude_etf and code.startswith("00"):
                    continue
                if picked >= 15:
                    break
                picked += 1
                st["active_dates"].add(dt)
                st["buy_events"] += 1
                stock_buyers[code].append(bname)

                if dt == latest_dt and len(st["latest_buys"]) < 8:
                    st["latest_buys"].append({"code": code, "name": name, "net": round(lots)})

                if code not in p_t0:
                    continue
                c0 = p_t0[code][4]
                if not c0 or c0 <= 0:
                    continue

                if dt_t1 and dt_t1 in days_map:
                    st["t1_dump_samples"] += 1
                    if code in t1_sell_by_branch.get(bname, set()):
                        st["reverse_dump_cnt"] += 1

                if p_t1 and code in p_t1:
                    o1, c1 = p_t1[code][1], p_t1[code][4]
                    if o1 and c1 and o1 > 0:
                        st["t1_price_samples"] += 1
                        if o1 > c0 and c1 < o1:
                            st["open_high_close_low_cnt"] += 1
                        st["t1_rets"].append((c1 - o1) / o1 * 100.0)
                        if p_t3 and code in p_t3 and p_t3[code][4]:
                            st["t3_rets"].append((p_t3[code][4] - o1) / o1 * 100.0)
                        if p_t5 and code in p_t5 and p_t5[code][4]:
                            st["t5_rets"].append((p_t5[code][4] - o1) / o1 * 100.0)

        for code, buyers in stock_buyers.items():
            uniq = sorted(set(buyers))
            if len(uniq) < 2:
                continue
            o1 = p_t1[code][1] if (p_t1 and code in p_t1) else None
            c1 = p_t1[code][4] if (p_t1 and code in p_t1) else None
            c3 = p_t3[code][4] if (p_t3 and code in p_t3) else None
            for i in range(len(uniq)):
                for j in range(i + 1, len(uniq)):
                    pair = (uniq[i], uniq[j])
                    cobuy_stats[pair]["count"] += 1
                    if o1 and c1 and o1 > 0:
                        cobuy_stats[pair]["t1_rets"].append((c1 - o1) / o1 * 100.0)
                    if o1 and c3 and o1 > 0:
                        cobuy_stats[pair]["t3_rets"].append((c3 - o1) / o1 * 100.0)

    def avg(arr: list[float]) -> float | None:
        return round(sum(arr) / len(arr), 2) if arr else None

    def wr(arr: list[float]) -> float | None:
        return round(sum(1 for x in arr if x > 0) / len(arr) * 100.0, 1) if arr else None

    brokers_out = []
    for st in broker_stats.values():
        p_n = st["t1_price_samples"]
        d_n = st["t1_dump_samples"]
        active_days = len(st["active_dates"])
        dump_pct = round(st["reverse_dump_cnt"] / d_n * 100.0, 1) if d_n else None
        ohcl_pct = round(st["open_high_close_low_cnt"] / p_n * 100.0, 1) if p_n else None
        t3_r = avg(st["t3_rets"])
        grade_lbl, grade_code = grade_broker_dna(p_n, active_days, dump_pct, ohcl_pct, t3_r)

        brokers_out.append({
            "name": st["name"],
            "hq": st["hq"],
            "b": st["b"],
            "role": st["role"],
            "grade_label": grade_lbl,
            "grade_code": grade_code,
            "active_days": active_days,
            "buy_events": st["buy_events"],
            "t1_samples": p_n,
            "reverse_dump_pct": dump_pct,
            "open_high_close_low_pct": ohcl_pct,
            "t1_avg_ret": avg(st["t1_rets"]),
            "t3_avg_ret": t3_r,
            "t5_avg_ret": avg(st["t5_rets"]),
            "t3_win_rate": wr(st["t3_rets"]),
            "low_sample": (p_n < 30 or active_days < 30),
            "latest_buys": st["latest_buys"],
        })
    brokers_out.sort(key=lambda x: x["buy_events"], reverse=True)

    cobuy_out = []
    for (b1, b2), cst in cobuy_stats.items():
        cobuy_out.append({
            "pair": f"{b1} ＋ {b2}",
            "count": cst["count"],
            "t1_avg_ret": avg(cst["t1_rets"]),
            "t3_avg_ret": avg(cst["t3_rets"]),
            "t3_win_rate": wr(cst["t3_rets"]),
            "low_sample": cst["count"] < 30,
        })
    cobuy_out.sort(key=lambda x: x["count"], reverse=True)
    return brokers_out, cobuy_out[:15]


SWING_KEY_BRANCHES = {"凱基信義", "凱基-信義", "凱基三多", "凱基-三多", "富邦新店", "富邦-新店"}


def compute_limit_up_broker_compare(
    broker_dates: list[str],
    merged_broker_days: dict[str, Any],
    all_dates: list[str],
    merged_prices: dict[str, dict[str, list[Any]]],
) -> list[dict[str, Any]]:
    """v4.1 交易之路專題：統計鎖漲停個股中「波段主力／外資鎖碼」vs「純隔日沖鎖板」隔日跳空與倒貨差異。"""
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    buckets: dict[str, dict[str, Any]] = {
        "swing_foreign_only": {
            "key": "swing_foreign_only",
            "label": "波段主力／外資鎖碼",
            "desc": "凱基信義、凱基三多、富邦新店或外資券商進場鎖漲停，且無隔日沖分點介入",
            "gaps": [], "t1_vs_c0": [], "t3_vs_c0": [], "ohcl": 0, "samples": 0,
        },
        "mixed_battle": {
            "key": "mixed_battle",
            "label": "波段主力＋隔日沖同場",
            "desc": "波段主力／外資與隔日沖分點同日進場鎖漲停（隔日多空換手激烈）",
            "gaps": [], "t1_vs_c0": [], "t3_vs_c0": [], "ohcl": 0, "samples": 0,
        },
        "pure_daytrade_only": {
            "key": "pure_daytrade_only",
            "label": "純隔日沖鎖板",
            "desc": "僅見隔日沖分點進場鎖漲停，無波段型分點或外資券商認養（留意隔日開高倒貨）",
            "gaps": [], "t1_vs_c0": [], "t3_vs_c0": [], "ohcl": 0, "samples": 0,
        },
    }

    auth_roles = build_authoritative_roles(broker_dates, merged_broker_days)
    for dt in broker_dates:
        d_idx = date_to_idx.get(dt, -1)
        if d_idx <= 0 or d_idx + 1 >= len(all_dates):
            continue
        p_prev = merged_prices.get(all_dates[d_idx - 1]) or {}
        p_t0 = merged_prices.get(dt) or {}
        p_t1 = merged_prices.get(all_dates[d_idx + 1]) or {}
        p_t3 = merged_prices.get(all_dates[d_idx + 3]) if d_idx + 3 < len(all_dates) else None

        stock_roles: dict[str, set[str]] = defaultdict(set)
        for br in (merged_broker_days[dt].get("branches") or []):
            bname = br.get("name") or ""
            bname_norm = bname.replace("-", "").strip()
            role = auth_roles.get(bname, br.get("role") or "")
            if bname in SWING_KEY_BRANCHES or bname_norm in SWING_KEY_BRANCHES or role in ("波段型分點", "外資券商"):
                r_cat = "swing"
            else:
                r_cat = "daytrade"
            buy_items = br.get("buy") if br.get("buy") is not None else (br.get("buys") or [])
            picked = 0
            for item in buy_items:
                code, _, _ = extract_item(item)
                if not code or code.startswith("00"):
                    continue
                picked += 1
                if picked > 15:
                    break
                stock_roles[code].add(r_cat)

        for code, rset in stock_roles.items():
            if code not in p_prev or code not in p_t0 or code not in p_t1:
                continue
            prev_c = p_prev[code][4]
            h0 = p_t0[code][2]
            c0 = p_t0[code][4]
            o1, c1 = p_t1[code][1], p_t1[code][4]
            if not prev_c or prev_c <= 0 or not c0 or c0 <= 0 or not o1 or o1 <= 0 or not c1:
                continue
            pct0 = (c0 - prev_c) / prev_c
            if not (0.095 <= pct0 < 0.105):
                continue
            if not h0 or h0 <= 0 or c0 < h0 * 0.995:
                continue

            if "swing" in rset and "daytrade" not in rset:
                b_key = "swing_foreign_only"
            elif "swing" in rset and "daytrade" in rset:
                b_key = "mixed_battle"
            else:
                b_key = "pure_daytrade_only"

            st = buckets[b_key]
            st["samples"] += 1
            st["gaps"].append((o1 - c0) / c0 * 100.0)
            st["t1_vs_c0"].append((c1 - c0) / c0 * 100.0)
            if o1 > c0 and c1 < o1:
                st["ohcl"] += 1
            if p_t3 and code in p_t3 and p_t3[code][4]:
                st["t3_vs_c0"].append((p_t3[code][4] - c0) / c0 * 100.0)

    def _avg(arr: list[float]) -> float | None:
        return round(sum(arr) / len(arr), 2) if arr else None

    out = []
    for k in ("swing_foreign_only", "mixed_battle", "pure_daytrade_only"):
        st = buckets[k]
        n = st["samples"]
        out.append({
            "key": st["key"],
            "label": st["label"],
            "desc": st["desc"],
            "samples": n,
            "avg_t1_gap_pct": _avg(st["gaps"]),
            "ohcl_pct": round(st["ohcl"] / n * 100.0, 1) if n else None,
            "t1_close_vs_c0_pct": _avg(st["t1_vs_c0"]),
            "t3_vs_c0_pct": _avg(st["t3_vs_c0"]),
            "low_sample": n < 15,
        })
    return out


def build_tdcc_summary(tdcc_cache: dict[str, Any]) -> dict[str, Any]:
    weeks_map = tdcc_cache.get("weeks") or {}
    weeks = sorted(weeks_map.keys())
    if len(weeks) < 2:
        return {
            "weeks_count": len(weeks),
            "latest_week": weeks[-1] if weeks else None,
            "ready": False,
            "top_accumulating": [],
            "top_distributing": [],
        }
    w_prev, w_cur = weeks[-2], weeks[-1]
    s_prev = weeks_map[w_prev].get("series") or {}
    s_cur = weeks_map[w_cur].get("series") or {}

    acc_list = []
    dist_list = []
    for code, cur_v in s_cur.items():
        prev_v = s_prev.get(code)
        if not prev_v or len(cur_v) < 3 or len(prev_v) < 3:
            continue
        try:
            d1000 = round(float(cur_v[1]) - float(prev_v[1]), 2)
            d_holders = int(cur_v[2]) - int(prev_v[2])
        except (TypeError, ValueError):
            continue
        if d1000 >= 0.5 and d_holders < 0:
            acc_list.append({"code": code, "big1000_chg": d1000, "holders_chg": d_holders, "big1000_pct": round(float(cur_v[1]), 2)})
        elif d1000 <= -0.5 and d_holders > 0:
            dist_list.append({"code": code, "big1000_chg": d1000, "holders_chg": d_holders, "big1000_pct": round(float(cur_v[1]), 2)})

    acc_list.sort(key=lambda x: x["big1000_chg"], reverse=True)
    dist_list.sort(key=lambda x: x["big1000_chg"])
    return {
        "weeks_count": len(weeks),
        "latest_week": w_cur,
        "prev_week": w_prev,
        "ready": True,
        "top_accumulating": acc_list[:10],
        "top_distributing": dist_list[:10],
    }


def build_track_b_report(
    cache: dict[str, Any],
    tdcc_cache: dict[str, Any],
    sync_ok: bool,
    broker_hist: dict[str, Any] | None = None,
) -> dict[str, Any]:
    archive_days_map: dict[str, Any] = cache.get("days") or {}
    archive_dates = sorted(archive_days_map.keys())

    merged_broker_days: dict[str, Any] = {}
    backfill_only_count = 0
    for dt, h_obj in ((broker_hist or {}).get("days") or {}).items():
        if h_obj.get("branches"):
            merged_broker_days[dt] = {"branches": h_obj["branches"]}
    for dt, d_obj in archive_days_map.items():
        if d_obj.get("branches"):
            merged_broker_days[dt] = d_obj

    for dt in merged_broker_days:
        if dt not in archive_days_map:
            backfill_only_count += 1

    broker_dates = sorted(merged_broker_days.keys())
    n_broker_days = len(broker_dates)
    n_archive_days = len(archive_dates)

    merged_prices = load_track_a_prices()
    for dt, d_obj in archive_days_map.items():
        if dt not in merged_prices:
            merged_prices[dt] = d_obj.get("prices") or {}
        else:
            for c, pv in (d_obj.get("prices") or {}).items():
                if c not in merged_prices[dt]:
                    merged_prices[dt][c] = pv
    all_dates = sorted(merged_prices.keys())
    date_to_idx = {d: i for i, d in enumerate(all_dates)}

    brokers_all, cobuy_all = compute_broker_dna(
        broker_dates, merged_broker_days, all_dates, merged_prices, exclude_etf=False
    )
    brokers_no_etf, cobuy_no_etf = compute_broker_dna(
        broker_dates, merged_broker_days, all_dates, merged_prices, exclude_etf=True
    )
    limit_up_broker_compare = compute_limit_up_broker_compare(
        broker_dates, merged_broker_days, all_dates, merged_prices
    )

    # 依主站習慣排序角色膠囊（外資券商 → 波段型分點 → 隔日沖 → 其他）
    role_priority = {"外資券商": 0, "波段型分點": 1, "隔日沖": 2}
    roles_set = sorted(
        {b["role"] for b in brokers_all if b.get("role")},
        key=lambda r: (role_priority.get(r, 99), r),
    )

    ev_keys = [
        ("notice", "注意股"),
        ("disposal", "處置股"),
        ("mops_revenue", "MOPS 營收重訊"),
        ("mops_buyback", "MOPS 庫藏股"),
        ("mops_investor_conf", "MOPS 法說會"),
        ("mops_capital", "MOPS 增減資/股利"),
    ]
    ev_acc = {k: {"label": lbl, "count": 0, "t1": [], "t3": [], "t5": []} for k, lbl in ev_keys}

    for dt in archive_dates:
        day_obj = archive_days_map[dt]
        d_idx = date_to_idx.get(dt, -1)
        p_t1 = merged_prices.get(all_dates[d_idx + 1]) if (d_idx >= 0 and d_idx + 1 < len(all_dates)) else None
        p_t3 = merged_prices.get(all_dates[d_idx + 3]) if (d_idx >= 0 and d_idx + 3 < len(all_dates)) else None
        p_t5 = merged_prices.get(all_dates[d_idx + 5]) if (d_idx >= 0 and d_idx + 5 < len(all_dates)) else None

        ev_sources = {
            "notice": day_obj.get("notice_codes") or [],
            "disposal": day_obj.get("disposal_codes") or [],
        }
        for mk, mcodes in (day_obj.get("mops_events") or {}).items():
            ev_sources[mk] = mcodes

        for ek, codes in ev_sources.items():
            if ek not in ev_acc:
                continue
            for code in codes:
                ev_acc[ek]["count"] += 1
                if not p_t1 or code not in p_t1:
                    continue
                o1, c1 = p_t1[code][1], p_t1[code][4]
                if not o1 or o1 <= 0:
                    continue
                if c1:
                    ev_acc[ek]["t1"].append((c1 - o1) / o1 * 100.0)
                if p_t3 and code in p_t3 and p_t3[code][4]:
                    ev_acc[ek]["t3"].append((p_t3[code][4] - o1) / o1 * 100.0)
                if p_t5 and code in p_t5 and p_t5[code][4]:
                    ev_acc[ek]["t5"].append((p_t5[code][4] - o1) / o1 * 100.0)

    def avg(arr: list[float]) -> float | None:
        return round(sum(arr) / len(arr), 2) if arr else None

    events_out = {
        k: {
            "label": est["label"],
            "count": est["count"],
            "t1_samples": len(est["t1"]),
            "t1_avg_ret": avg(est["t1"]),
            "t3_avg_ret": avg(est["t3"]),
            "t5_avg_ret": avg(est["t5"]),
            "low_sample": len(est["t1"]) < 30,
        }
        for k, est in ev_acc.items()
    }

    latest_etf = archive_days_map[archive_dates[-1]].get("etf_anomalies", []) if archive_dates else []
    display_dates = broker_dates if broker_dates else archive_dates

    return {
        "engine_version": ENGINE_VERSION,
        "data_version": DATA_VERSION,
        "broker_scope_note": "每日公開買賣超前 15 名",
        "generated_at": datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M"),
        "sync_ok": sync_ok,
        "days_count": n_broker_days,
        "archive_days_count": n_archive_days,
        "broker_backfill_days": backfill_only_count,
        "broker_count": len(brokers_all),
        "roles": roles_set,
        "date_range": [display_dates[0], display_dates[-1]] if display_dates else [],
        "unlock_target_days": 30,
        "sample_warning": n_broker_days < 30,
        "brokers": brokers_all,
        "brokers_no_etf": brokers_no_etf,
        "cobuy_top": cobuy_all,
        "cobuy_no_etf": cobuy_no_etf,
        "limit_up_broker_compare": limit_up_broker_compare,
        "events": events_out,
        "etf_anomalies": latest_etf,
        "tdcc": build_tdcc_summary(tdcc_cache),
    }


def main() -> None:
    session = requests.Session()
    cache = load_gz_json(CACHE_FILE, {"schema_version": "3.7", "days": {}})
    broker_hist = load_gz_json(BROKER_HIST_FILE, {"schema_version": "3.7", "days": {}})
    tdcc_cache = load_gz_json(TDCC_CACHE_FILE, {"schema_version": "1.0", "weeks": {}})
    days_map: dict[str, Any] = cache.setdefault("days", {})
    weeks_map: dict[str, Any] = tdcc_cache.setdefault("weeks", {})

    index_data = fetch_with_fallback(session, "data/archive/index.json", is_gzip=False)
    sync_ok = index_data is not None
    updated = 0
    tdcc_updated = 0

    if index_data:
        entries = extract_archive_entries(index_data)
        recent_dates = {dt for dt, _, _ in entries[-2:]}
        print(f"主站冷備份索引共發現 {len(entries)} 個交易日。")
        for trade_date, rel_path, expected_br in entries:
            cached = days_map.get(trade_date)
            cached_br = len(cached.get("branches") or []) if cached else 0
            need_upgrade = (
                cached is None
                or "mops_events" not in cached
                or (expected_br > 0 and cached_br != expected_br)
                or trade_date in recent_dates
            )
            if not need_upgrade:
                continue
            print(f"→ 同步／更新主站冷備份：{trade_date}（本機 {cached_br} 家 → 主站 {expected_br or '?'} 家）")
            raw_day = fetch_with_fallback(session, rel_path, is_gzip=True)
            if raw_day:
                days_map[trade_date] = extract_compact_day(raw_day)
                updated += 1
        if updated > 0:
            cache["schema_version"] = "3.7"
            save_gz_json(CACHE_FILE, cache)

        for w in index_data.get("tdcc_weeks") or []:
            w_str = w.get("week") if isinstance(w, dict) else str(w)
            if not w_str or w_str in weeks_map:
                continue
            tdcc_path = f"data/archive/tdcc/{w_str}.json.gz"
            raw_tdcc = fetch_with_fallback(session, tdcc_path, is_gzip=True)
            if raw_tdcc:
                weeks_map[w_str] = raw_tdcc
                tdcc_updated += 1
        if tdcc_updated > 0:
            save_gz_json(TDCC_CACHE_FILE, tdcc_cache)

    report = build_track_b_report(cache, tdcc_cache, sync_ok, broker_hist=broker_hist)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    api_payload = {
        "engine_version": ENGINE_VERSION,
        "data_version": DATA_VERSION,
        "broker_scope_note": "每日公開買賣超前 15 名",
        "generated_at": report["generated_at"],
        "days_count": report["days_count"],
        "broker_count": report["broker_count"],
        "sample_warning": report["sample_warning"],
        "brokers": {
            b["name"]: {
                "hq": b["hq"],
                "b": b["b"],
                "role": b["role"],
                "grade": b["grade_label"],
                "grade_code": b["grade_code"],
                "active_days": b["active_days"],
                "reverse_dump_pct": b["reverse_dump_pct"],
                "t1_avg_ret": b["t1_avg_ret"],
                "t3_avg_ret": b["t3_avg_ret"],
                "samples": b["t1_samples"],
            }
            for b in report["brokers_no_etf"]
        },
    }
    BROKER_API_FILE.write_text(json.dumps(api_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"軌道 B (v{ENGINE_VERSION}) 完成：冷備份+{updated}、集保+{tdcc_updated}｜"
        f"分點累計 {report['days_count']} 天（含歷史追溯 {report['broker_backfill_days']} 天），共 {report['broker_count']} 家分點（分類：{report['roles']}）。"
    )


if __name__ == "__main__":
    main()
