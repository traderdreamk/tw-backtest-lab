#!/usr/bin/env python3
"""
軌道 B（v5.7 VIP 分點 14/5/8 精細切割＋tier_summary＋產業歸因＋主站 v7.8 季財報 6 欄）：
  1. 唯讀同步主站壓縮冷備份與每週集保（TDCC），保留主站進階個股欄位與大盤衍生品環境，舊檔缺欄優雅降級為 None。
  2. 對齊 tw-macro-pulse v2.0 實證，為全部 27 家 VIP 分點（維持原有鍵名 100% 不變）新增向下相容欄位：
     - broker_tier：pure_daytrade（14 家純隔日沖）／hq_hedging（5 家總公司避險單）／swing_inst（8 家波段外資主力）
     - broker_tier_zh：純隔日沖／總公司避險單／波段外資主力
     並於 track_b.json 與 broker_dna_api.json 輸出三群組頂層 tier_summary 對照摘要。
  3. 每日單次唯讀 GET 讀取主站 stocks.json（+0 額外請求）同步累積借券 4 欄與 v7.8 季財報 6 欄至 sbl_history.json.gz。
  4. 計算近月產業族群籌碼歸因（sector_attribution），並維持 broker_dna_api.json（< 50 KB）100% 向下相容。
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ENGINE_VERSION = "5.7"
DATA_VERSION = "2.0"

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
SYNC_DIR = ROOT_DIR / "data" / "archive_sync"
CACHE_FILE = SYNC_DIR / "daily_cache.json.gz"
BROKER_HIST_FILE = SYNC_DIR / "broker_history.json.gz"
TDCC_CACHE_FILE = SYNC_DIR / "tdcc_cache.json.gz"
SBL_HIST_FILE = SYNC_DIR / "sbl_history.json.gz"
RESULTS_DIR = ROOT_DIR / "data" / "results"
API_DIR = ROOT_DIR / "data" / "api"
OUT_FILE = RESULTS_DIR / "track_b.json"
BROKER_API_FILE = RESULTS_DIR / "broker_dna_api.json"

PRIMARY_BASE = "https://traderdreamk.github.io/tw-stock-screener"
FALLBACK_BASE = "https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main"
SBL_STOCKS_URL = "https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main/data/stocks.json"

MACRO_ENV_FIELDS: tuple[str, ...] = (
    "taiex", "taiexPct", "otc", "otcPct",
    "txForeignOiNet", "mtxRetailRatio", "tmfRetailRatio", "top10SpecNearNet",
)
STOCK_META_COLS: list[str] = ["sector", "revYoy", "big400Pct", "big1000Pct", "vipCnt", "vipNet"]
FIN_FIELDS: tuple[str, ...] = (
    "finPeriod", "epsYtd", "grossMargin", "opMargin", "netMargin", "threeRatesUp",
)
SBL_SNAPSHOT_COLS: list[str] = [
    "name", "sblBalance", "sblChg", "sblSell", "sblReturn",
    "finPeriod", "epsYtd", "grossMargin", "opMargin", "netMargin", "threeRatesUp",
]

# 對齊 tw-macro-pulse v2.0 實證之 27 家 VIP 分點 14 / 5 / 8 精細切割（正規化無連字號鍵）
PURE_DAYTRADE_BROKERS: frozenset[str] = frozenset({
    "凱基台北", "凱基松山", "凱基市政", "凱基站前", "凱基永和", "凱基城中",
    "元大土城永寧", "富邦建國", "國票安和", "國票敦北法人",
    "永豐金敦北", "群益金鼎大安", "統一台中", "統一城中",
})
HQ_HEDGING_BROKERS: frozenset[str] = frozenset({
    "凱基", "元大", "富邦", "統一", "群益金鼎",
})
SWING_INST_BROKERS: frozenset[str] = frozenset({
    "美林", "大摩摩根士丹利", "小摩摩根大通", "高盛", "瑞銀",
    "凱基信義", "富邦新店", "凱基三多",
})
BROKER_TIER_LABELS_ZH: dict[str, str] = {
    "pure_daytrade": "純隔日沖",
    "hq_hedging": "總公司避險單",
    "swing_inst": "波段外資主力",
}
BROKER_TIER_ORDER: tuple[str, ...] = ("pure_daytrade", "hq_hedging", "swing_inst")


def normalize_broker_name(name: str) -> str:
    """移除空白與各式連字號，容錯『凱基-台北』與『凱基台北』等寫法。"""
    return re.sub(r"[\s\-－—–_]+", "", str(name or "").strip())


def classify_broker_tier(name: str, role: str = "") -> tuple[str, str]:
    """將 VIP 分點分類為 pure_daytrade (14) / hq_hedging (5) / swing_inst (8)。"""
    norm = normalize_broker_name(name)
    if norm in HQ_HEDGING_BROKERS:
        tier = "hq_hedging"
    elif norm in PURE_DAYTRADE_BROKERS:
        tier = "pure_daytrade"
    elif norm in SWING_INST_BROKERS:
        tier = "swing_inst"
    elif role in ("外資券商", "波段型分點"):
        tier = "swing_inst"
    else:
        tier = "pure_daytrade"
    return tier, BROKER_TIER_LABELS_ZH[tier]


HEADERS = {
    "User-Agent": "tw-backtest-lab/5.7 (read-only archive sync)",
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


def load_track_a_prices(history_dir: Path | None = None) -> dict[str, dict[str, list[Any]]]:
    hdir = history_dir if history_dir is not None else HISTORY_DIR
    prices_by_date: dict[str, dict[str, list[Any]]] = {}
    if not hdir.exists():
        return prices_by_date
    for path in sorted(hdir.glob("*.json.gz")):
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


def _opt_val(row: list[Any], cols: list[str], col_name: str, cast_fn: Any = None) -> Any:
    if col_name not in cols:
        return None
    idx = cols.index(col_name)
    if idx >= len(row):
        return None
    val = row[idx]
    if val is None or val == "":
        return None
    if cast_fn is None:
        return val
    try:
        return cast_fn(val)
    except (TypeError, ValueError):
        return None


def _opt_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def extract_macro_env(raw_day: dict[str, Any]) -> dict[str, Any]:
    """安全擷取主站冷備份之大盤衍生品環境欄位；舊檔缺欄一律降級為 None。"""
    macro = raw_day.get("macro")
    env: dict[str, Any] = {k: None for k in MACRO_ENV_FIELDS}
    if not isinstance(macro, dict):
        return env
    day_d = macro.get("day") if isinstance(macro.get("day"), dict) else {}
    latest_d = macro.get("latest") if isinstance(macro.get("latest"), dict) else {}
    for k in MACRO_ENV_FIELDS:
        if k in day_d and day_d[k] is not None:
            env[k] = _opt_float(day_d[k])
        elif k in latest_d and latest_d[k] is not None:
            env[k] = _opt_float(latest_d[k])
        elif k in macro and macro[k] is not None:
            env[k] = _opt_float(macro[k])
    return env


def extract_compact_day(raw_day: dict[str, Any]) -> dict[str, Any]:
    cols = raw_day.get("stock_cols") or []
    stocks = raw_day.get("stocks") or []

    def col_idx(name: str, default: int) -> int:
        return cols.index(name) if name in cols else default

    i_code, i_name = col_idx("code", 0), col_idx("name", 1)
    i_o, i_h, i_l, i_c = col_idx("o", 4), col_idx("h", 5), col_idx("l", 6), col_idx("c", 7)

    has_meta_cols = any(c in cols for c in STOCK_META_COLS)
    prices: dict[str, list[Any]] = {}
    stock_meta: dict[str, list[Any]] = {}
    names: dict[str, str] = {}
    for row in stocks:
        if len(row) <= i_c:
            continue
        code = str(row[i_code]).strip()
        names[code] = str(row[i_name]).strip()
        prices[code] = [row[i_name], row[i_o], row[i_h], row[i_l], row[i_c]]
        if has_meta_cols:
            stock_meta[code] = [
                _opt_val(row, cols, "sector", lambda x: str(x).strip() or None),
                _opt_val(row, cols, "revYoy", float),
                _opt_val(row, cols, "big400Pct", float),
                _opt_val(row, cols, "big1000Pct", float),
                _opt_val(row, cols, "vipCnt", lambda x: int(float(x))),
                _opt_val(row, cols, "vipNet", lambda x: int(float(x))),
            ]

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
        "macro_env": extract_macro_env(raw_day),
        "stock_meta_cols": STOCK_META_COLS,
        "stock_meta": stock_meta,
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


def build_market_bench_series(
    all_dates: list[str], merged_prices: dict[str, dict[str, list[Any]]]
) -> tuple[dict[str, float], dict[str, float]]:
    """
    計算排除 00* ETF 之等權重大盤基準：
      - close_idx[dt]: 連乘收盤價指數（base 100.0）
      - intraday_oc[dt]: 當日開盤→收盤等權平均報酬 (%)
    """
    close_idx: dict[str, float] = {}
    intraday_oc: dict[str, float] = {}
    cur = 100.0
    prev_p: dict[str, list[Any]] | None = None
    for dt in all_dates:
        cur_p = merged_prices.get(dt) or {}
        oc_rets: list[float] = []
        cc_rets: list[float] = []
        for code, pv in cur_p.items():
            if code.startswith("00") or len(pv) < 5:
                continue
            o_val, c_val = pv[1], pv[4]
            if o_val and c_val and o_val > 0 and c_val > 0:
                r_oc = (c_val - o_val) / o_val
                if abs(r_oc) <= 0.105:
                    oc_rets.append(r_oc * 100.0)
            if prev_p is not None and code in prev_p and len(prev_p[code]) >= 5:
                pc = prev_p[code][4]
                if pc and c_val and pc > 0 and c_val > 0:
                    r_cc = (c_val - pc) / pc
                    if abs(r_cc) <= 0.105:
                        cc_rets.append(r_cc)
        if prev_p is not None and cc_rets:
            cur *= 1.0 + (sum(cc_rets) / len(cc_rets))
        close_idx[dt] = cur
        if oc_rets:
            intraday_oc[dt] = sum(oc_rets) / len(oc_rets)
        prev_p = cur_p
    return close_idx, intraday_oc


def _bench_window_ret(
    dt_open: str | None,
    dt_end: str | None,
    close_idx: dict[str, float],
    intraday_oc: dict[str, float],
) -> float | None:
    """估算 [dt_open 開盤 → dt_end 收盤] 之同期等權大盤基準報酬 (%)。"""
    if not dt_open or not dt_end:
        return None
    oc_r = intraday_oc.get(dt_open)
    if oc_r is None:
        return None
    if dt_open == dt_end:
        return oc_r
    c_start = close_idx.get(dt_open)
    c_end = close_idx.get(dt_end)
    if not c_start or not c_end or c_start <= 0:
        return None
    return ((1.0 + oc_r / 100.0) * (c_end / c_start) - 1.0) * 100.0


def _compute_broker_dna_core(
    dates: list[str],
    days_map: dict[str, Any],
    all_dates: list[str],
    merged_prices: dict[str, dict[str, list[Any]]],
    exclude_etf: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    auth_roles = build_authoritative_roles(dates, days_map)
    close_idx, intraday_oc = build_market_bench_series(all_dates, merged_prices)
    broker_stats: dict[str, dict[str, Any]] = {}
    tier_pools: dict[str, dict[str, Any]] = {
        tk: {
            "broker_names": set(),
            "buy_events": 0,
            "t1_price_samples": 0,
            "t1_dump_samples": 0,
            "reverse_dump_cnt": 0,
            "open_high_close_low_cnt": 0,
            "t1_rets": [],
            "t5_rets": [],
            "t5_alphas": [],
        }
        for tk in BROKER_TIER_ORDER
    }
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
        b_t3 = _bench_window_ret(dt_t1, dt_t3, close_idx, intraday_oc)
        b_t5 = _bench_window_ret(dt_t1, dt_t5, close_idx, intraday_oc)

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
            tier_key, tier_zh = classify_broker_tier(bname, norm_role)
            if bname not in broker_stats:
                broker_stats[bname] = {
                    "name": bname,
                    "hq": br.get("hq") or br.get("brokerCode") or "",
                    "b": br.get("b") or br.get("branchCode") or "",
                    "role": norm_role,
                    "broker_tier": tier_key,
                    "broker_tier_zh": tier_zh,
                    "active_dates": set(),
                    "buy_events": 0,
                    "t1_price_samples": 0,
                    "t1_dump_samples": 0,
                    "reverse_dump_cnt": 0,
                    "open_high_close_low_cnt": 0,
                    "t1_rets": [],
                    "t3_rets": [],
                    "t5_rets": [],
                    "t3_alphas": [],
                    "t5_alphas": [],
                    "latest_buys": [],
                }
            st = broker_stats[bname]
            st["role"] = norm_role
            st["broker_tier"] = tier_key
            st["broker_tier_zh"] = tier_zh
            tp = tier_pools[tier_key]
            tp["broker_names"].add(bname)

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
                tp["buy_events"] += 1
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
                    tp["t1_dump_samples"] += 1
                    if code in t1_sell_by_branch.get(bname, set()):
                        st["reverse_dump_cnt"] += 1
                        tp["reverse_dump_cnt"] += 1

                if p_t1 and code in p_t1:
                    o1, c1 = p_t1[code][1], p_t1[code][4]
                    if o1 and c1 and o1 > 0:
                        st["t1_price_samples"] += 1
                        tp["t1_price_samples"] += 1
                        if o1 > c0 and c1 < o1:
                            st["open_high_close_low_cnt"] += 1
                            tp["open_high_close_low_cnt"] += 1
                        r1 = (c1 - o1) / o1 * 100.0
                        st["t1_rets"].append(r1)
                        tp["t1_rets"].append(r1)
                        if p_t3 and code in p_t3 and p_t3[code][4]:
                            r3 = (p_t3[code][4] - o1) / o1 * 100.0
                            st["t3_rets"].append(r3)
                            if b_t3 is not None:
                                st["t3_alphas"].append(r3 - b_t3)
                        if p_t5 and code in p_t5 and p_t5[code][4]:
                            r5 = (p_t5[code][4] - o1) / o1 * 100.0
                            st["t5_rets"].append(r5)
                            tp["t5_rets"].append(r5)
                            if b_t5 is not None:
                                a5 = r5 - b_t5
                                st["t5_alphas"].append(a5)
                                tp["t5_alphas"].append(a5)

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
        t5_alpha = avg(st["t5_alphas"])
        t3_alpha = avg(st["t3_alphas"])
        beat_mkt = wr(st["t5_alphas"])
        grade_lbl, grade_code = grade_broker_dna(p_n, active_days, dump_pct, ohcl_pct, t3_r)

        brokers_out.append({
            "name": st["name"],
            "hq": st["hq"],
            "b": st["b"],
            "role": st["role"],
            "broker_tier": st["broker_tier"],
            "broker_tier_zh": st["broker_tier_zh"],
            "grade_label": grade_lbl,
            "grade_code": grade_code,
            "active_days": active_days,
            "buy_events": st["buy_events"],
            "t1_samples": p_n,
            "t5_samples": len(st["t5_rets"]),
            "reverse_dump_pct": dump_pct,
            "open_high_close_low_pct": ohcl_pct,
            "t1_avg_ret": avg(st["t1_rets"]),
            "t3_avg_ret": t3_r,
            "t5_avg_ret": avg(st["t5_rets"]),
            "t3_alpha_pct": t3_alpha,
            "t5_alpha_pct": t5_alpha,
            "alpha_pct": t5_alpha,
            "beat_market_rate": beat_mkt,
            "t3_win_rate": wr(st["t3_rets"]),
            "t5_win_rate": wr(st["t5_rets"]),
            "low_sample": (p_n < 30 or active_days < 30),
            "latest_buys": st["latest_buys"],
        })
    brokers_out.sort(key=lambda x: x["buy_events"], reverse=True)

    tier_summary: dict[str, dict[str, Any]] = {}
    for tk in BROKER_TIER_ORDER:
        tp = tier_pools[tk]
        p_n = tp["t1_price_samples"]
        d_n = tp["t1_dump_samples"]
        tier_summary[tk] = {
            "broker_tier": tk,
            "broker_tier_zh": BROKER_TIER_LABELS_ZH[tk],
            "broker_count": len(tp["broker_names"]),
            "buy_events": tp["buy_events"],
            "t1_samples": p_n,
            "t5_samples": len(tp["t5_rets"]),
            "t1_avg_ret": avg(tp["t1_rets"]),
            "t5_avg_ret": avg(tp["t5_rets"]),
            "t5_alpha_pct": avg(tp["t5_alphas"]),
            "t5_win_rate": wr(tp["t5_rets"]),
            "beat_market_rate": wr(tp["t5_alphas"]),
            "reverse_dump_pct": round(tp["reverse_dump_cnt"] / d_n * 100.0, 1) if d_n else None,
            "open_high_close_low_pct": round(tp["open_high_close_low_cnt"] / p_n * 100.0, 1) if p_n else None,
        }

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
    return brokers_out, cobuy_out[:15], tier_summary


def compute_broker_dna(
    dates: list[str],
    days_map: dict[str, Any],
    all_dates: list[str],
    merged_prices: dict[str, dict[str, list[Any]]],
    exclude_etf: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """向下相容介面：回傳 (brokers_out, cobuy_out)。"""
    brokers_out, cobuy_out, _tier_summary = _compute_broker_dna_core(
        dates, days_map, all_dates, merged_prices, exclude_etf=exclude_etf
    )
    return brokers_out, cobuy_out


def summarize_broker_tiers(brokers_list: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """從分點摘要清單進行樣本加權彙總（供舊報表或單元測試降級使用）。"""
    out: dict[str, dict[str, Any]] = {}

    def _wavg(rows: list[dict[str, Any]], val_key: str, w_key: str, dec: int = 2) -> float | None:
        num = 0.0
        den = 0.0
        for r in rows:
            v = r.get(val_key)
            w = r.get(w_key) or 0
            if isinstance(v, (int, float)) and w > 0:
                num += float(v) * float(w)
                den += float(w)
        return round(num / den, dec) if den > 0 else None

    for tk in BROKER_TIER_ORDER:
        grp = []
        for b in brokers_list:
            bt = b.get("broker_tier")
            if bt not in BROKER_TIER_LABELS_ZH:
                bt, _ = classify_broker_tier(b.get("name", ""), b.get("role", ""))
            if bt == tk:
                grp.append(b)
        t1_s = sum(int(b.get("t1_samples") or 0) for b in grp)
        t5_s = sum(int(b.get("t5_samples") or 0) for b in grp)
        out[tk] = {
            "broker_tier": tk,
            "broker_tier_zh": BROKER_TIER_LABELS_ZH[tk],
            "broker_count": len(grp),
            "buy_events": sum(int(b.get("buy_events") or 0) for b in grp),
            "t1_samples": t1_s,
            "t5_samples": t5_s,
            "t1_avg_ret": _wavg(grp, "t1_avg_ret", "t1_samples", 2),
            "t5_avg_ret": _wavg(grp, "t5_avg_ret", "t5_samples", 2),
            "t5_alpha_pct": _wavg(grp, "t5_alpha_pct", "t5_samples", 2),
            "t5_win_rate": _wavg(grp, "t5_win_rate", "t5_samples", 1),
            "beat_market_rate": _wavg(grp, "beat_market_rate", "t5_samples", 1),
            "reverse_dump_pct": _wavg(grp, "reverse_dump_pct", "t1_samples", 1),
            "open_high_close_low_pct": _wavg(grp, "open_high_close_low_pct", "t1_samples", 1),
        }
    return out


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


def compute_sector_attribution(
    broker_dates: list[str],
    merged_broker_days: dict[str, Any],
    archive_days_map: dict[str, Any],
    all_dates: list[str],
    merged_prices: dict[str, dict[str, list[Any]]],
    window_days: int = 22,
    bench_series: tuple[dict[str, float], dict[str, float]] | None = None,
) -> dict[str, Any]:
    """
    v5.1 軌道 B 產業族群籌碼歸因（利用既有 stock_meta.sector，零額外外部請求）：
      - 鎖定近 window_days 個交易日（約近 1 個月）之 VIP 分點公開買超與 vipNet > 0 事件（排除 00* ETF 與 ETF 族群）
      - 統計各產業事件數、T+5 平均報酬、T+5 勝率、T+5 超額 Alpha（扣除同期等權大盤基準）與打敗大盤勝率
      - 誠實標註累積天數、可驗證 T+5 天數與樣本數（t5_samples < 10 標記 low_sample=True）
    """
    day_sector: dict[str, dict[str, str]] = {}
    latest_sector: dict[str, str] = {}
    sector_coverage_days = 0
    archive_dates = sorted(archive_days_map.keys())
    for dt in archive_dates:
        sm = (archive_days_map.get(dt) or {}).get("stock_meta")
        if not isinstance(sm, dict) or not sm:
            continue
        dt_map: dict[str, str] = {}
        for code, vals in sm.items():
            if isinstance(vals, list) and vals and vals[0]:
                sec = str(vals[0]).strip()
                if sec:
                    dt_map[str(code).strip()] = sec
                    latest_sector[str(code).strip()] = sec
        if dt_map:
            day_sector[dt] = dt_map
            sector_coverage_days += 1

    if not latest_sector:
        return {
            "window_days": window_days,
            "days_evaluated": 0,
            "verifiable_t5_days": 0,
            "sector_coverage_days": 0,
            "date_range": [],
            "total_events": 0,
            "total_t5_samples": 0,
            "sectors": [],
        }

    meta_dates = set(day_sector.keys())
    candidate_dates = sorted(set(broker_dates) | meta_dates)
    recent_dates = candidate_dates[-window_days:] if window_days > 0 else candidate_dates
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    if bench_series is not None:
        close_idx, intraday_oc = bench_series
    else:
        close_idx, intraday_oc = build_market_bench_series(all_dates, merged_prices)

    sec_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"events": 0, "active_dates": set(), "t5_rets": [], "t5_alphas": []}
    )
    verifiable_days: set[str] = set()
    total_events = 0
    total_t5_samples = 0

    for dt in recent_dates:
        bought_codes: set[str] = set()
        b_obj = merged_broker_days.get(dt)
        if isinstance(b_obj, dict):
            for br in b_obj.get("branches") or []:
                buy_items = br.get("buy") if br.get("buy") is not None else (br.get("buys") or [])
                picked = 0
                for item in buy_items:
                    code, _, _ = extract_item(item)
                    if not code or code.startswith("00"):
                        continue
                    picked += 1
                    if picked > 15:
                        break
                    bought_codes.add(code)

        sm = (archive_days_map.get(dt) or {}).get("stock_meta")
        if isinstance(sm, dict):
            for code, vals in sm.items():
                c_str = str(code).strip()
                if not c_str or c_str.startswith("00"):
                    continue
                if isinstance(vals, list) and len(vals) >= 6 and vals[5] is not None:
                    try:
                        if float(vals[5]) > 0:
                            bought_codes.add(c_str)
                    except (TypeError, ValueError):
                        pass

        d_idx = date_to_idx.get(dt, -1)
        dt_t1 = all_dates[d_idx + 1] if (d_idx >= 0 and d_idx + 1 < len(all_dates)) else None
        dt_t5 = all_dates[d_idx + 5] if (d_idx >= 0 and d_idx + 5 < len(all_dates)) else None
        p_t1 = merged_prices.get(dt_t1) if dt_t1 else None
        p_t5 = merged_prices.get(dt_t5) if dt_t5 else None
        b_t5 = _bench_window_ret(dt_t1, dt_t5, close_idx, intraday_oc) if (dt_t1 and dt_t5) else None

        dt_sec_map = day_sector.get(dt) or {}
        dt_has_t5 = False
        for code in bought_codes:
            sec = dt_sec_map.get(code) or latest_sector.get(code)
            if not sec or sec in ("ETF", "指數股票型基金"):
                continue
            st = sec_stats[sec]
            st["events"] += 1
            st["active_dates"].add(dt)
            total_events += 1
            if p_t1 and p_t5 and code in p_t1 and code in p_t5:
                o1 = p_t1[code][1]
                c5 = p_t5[code][4]
                if o1 and c5 and o1 > 0 and c5 > 0:
                    r5 = (c5 - o1) / o1 * 100.0
                    st["t5_rets"].append(r5)
                    total_t5_samples += 1
                    dt_has_t5 = True
                    if b_t5 is not None:
                        st["t5_alphas"].append(r5 - b_t5)
        if dt_has_t5:
            verifiable_days.add(dt)

    def _avg(arr: list[float]) -> float | None:
        return round(sum(arr) / len(arr), 2) if arr else None

    def _wr(arr: list[float]) -> float | None:
        return round(sum(1 for x in arr if x > 0) / len(arr) * 100.0, 1) if arr else None

    sectors_out: list[dict[str, Any]] = []
    for sec, st in sec_stats.items():
        n_t5 = len(st["t5_rets"])
        sectors_out.append({
            "sector": sec,
            "events": st["events"],
            "t5_samples": n_t5,
            "active_days": len(st["active_dates"]),
            "t5_avg_ret": _avg(st["t5_rets"]),
            "t5_win_rate": _wr(st["t5_rets"]),
            "t5_alpha_pct": _avg(st["t5_alphas"]),
            "beat_market_rate": _wr(st["t5_alphas"]),
            "low_sample": n_t5 < 10,
        })

    sectors_out.sort(
        key=lambda x: (
            0 if not x["low_sample"] else 1,
            -(x["t5_alpha_pct"] if x["t5_alpha_pct"] is not None else -999.0),
            -x["events"],
            x["sector"],
        )
    )
    return {
        "window_days": window_days,
        "days_evaluated": len(recent_dates),
        "verifiable_t5_days": len(verifiable_days),
        "sector_coverage_days": sector_coverage_days,
        "date_range": [recent_dates[0], recent_dates[-1]] if recent_dates else [],
        "total_events": total_events,
        "total_t5_samples": total_t5_samples,
        "sectors": sectors_out,
    }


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


def extract_financial_fields(
    item: dict[str, Any],
) -> tuple[str | None, float | None, float | None, float | None, float | None, bool | None]:
    """安全擷取姊妹主站 v7.8 季財報 6 欄；舊檔缺欄或型別異常一律優雅降級為 None。"""
    raw_fp = item.get("finPeriod")
    fin_period = str(raw_fp).strip() if raw_fp is not None and str(raw_fp).strip() else None

    def _round_opt(key: str) -> float | None:
        v = _opt_float(item.get(key))
        return round(v, 2) if v is not None else None

    eps_ytd = _round_opt("epsYtd")
    gross_margin = _round_opt("grossMargin")
    op_margin = _round_opt("opMargin")
    net_margin = _round_opt("netMargin")
    raw_3up = item.get("threeRatesUp")
    three_rates_up = raw_3up if isinstance(raw_3up, bool) else None
    return fin_period, eps_ytd, gross_margin, op_margin, net_margin, three_rates_up


def fetch_sbl_snapshot(
    session: requests.Session, url: str = SBL_STOCKS_URL
) -> tuple[str | None, dict[str, list[Any]] | None]:
    """
    每日單次唯讀 GET 讀取主站 stocks.json（+0 額外請求）：
      一併擷取借券 4 欄與 v7.8 季財報 6 欄；任何失敗優雅略過，絕不中斷主流程。
    """
    try:
        resp = session.get(url, headers=HEADERS, timeout=25)
        if resp.status_code != 200 or not resp.content:
            return None, None
        payload = resp.json()
        if not isinstance(payload, dict):
            return None, None
        trade_date = str(payload.get("trade_date") or "").strip()
        items = payload.get("stocks")
        if not trade_date or not isinstance(items, list):
            return None, None
        snap: dict[str, list[Any]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            code = str(it.get("code") or "").strip()
            if not code:
                continue
            bal = _opt_float(it.get("sblBalance"))
            chg = _opt_float(it.get("sblChg"))
            sell = _opt_float(it.get("sblSell"))
            ret = _opt_float(it.get("sblReturn"))
            fin_period, eps_ytd, gross_m, op_m, net_m, three_up = extract_financial_fields(it)
            has_sbl = (bal is not None or chg is not None or sell is not None or ret is not None)
            has_fin = (
                fin_period is not None
                or eps_ytd is not None
                or gross_m is not None
                or op_m is not None
                or net_m is not None
                or three_up is not None
            )
            if not has_sbl and not has_fin:
                continue
            snap[code] = [
                str(it.get("name") or code).strip(),
                int(round(bal)) if bal is not None else None,
                int(round(chg)) if chg is not None else None,
                int(round(sell)) if sell is not None else None,
                int(round(ret)) if ret is not None else None,
                fin_period,
                eps_ytd,
                gross_m,
                op_m,
                net_m,
                three_up,
            ]
        return (trade_date, snap) if snap else (None, None)
    except Exception as exc:
        print(f"[警告] 借券／季財報快照擷取略過（不影響主流程）：{exc}")
        return None, None


def build_derivatives_env_summary(archive_days_map: dict[str, Any]) -> dict[str, Any]:
    """彙整主站冷備份大盤衍生品環境（近 20 日趨勢與欄位覆蓋率）；舊檔缺欄安全填 None。"""
    dates = sorted(archive_days_map.keys())
    trend_20d: list[dict[str, Any]] = []
    field_coverage: dict[str, int] = {k: 0 for k in MACRO_ENV_FIELDS}
    meta_coverage: dict[str, int] = {"days_with_stock_meta": 0, "latest_stock_meta_count": 0}

    for dt in dates:
        d_obj = archive_days_map[dt] or {}
        m_env = d_obj.get("macro_env") if isinstance(d_obj.get("macro_env"), dict) else {}
        for k in MACRO_ENV_FIELDS:
            if m_env.get(k) is not None:
                field_coverage[k] += 1
        sm = d_obj.get("stock_meta")
        if isinstance(sm, dict) and sm:
            meta_coverage["days_with_stock_meta"] += 1
            meta_coverage["latest_stock_meta_count"] = len(sm)

    for dt in dates[-20:]:
        d_obj = archive_days_map[dt] or {}
        m_env = d_obj.get("macro_env") if isinstance(d_obj.get("macro_env"), dict) else {}
        row = {"date": dt}
        for k in MACRO_ENV_FIELDS:
            row[k] = m_env.get(k)
        trend_20d.append(row)

    latest = trend_20d[-1] if trend_20d else None
    days_with_any = sum(
        1 for dt in dates
        if isinstance((archive_days_map[dt] or {}).get("macro_env"), dict)
        and any(v is not None for v in archive_days_map[dt]["macro_env"].values())
    )
    return {
        "days_count": days_with_any,
        "archive_days_count": len(dates),
        "latest": latest,
        "trend_20d": trend_20d,
        "field_coverage": field_coverage,
        "stock_meta_coverage": meta_coverage,
    }


def build_financial_snapshot_summary(sbl_hist: dict[str, Any] | None) -> dict[str, Any]:
    """彙整與借券快照同步累積之主站 v7.8 季財報 6 欄覆蓋檔數、期別與三率三升家數（相容舊版 5 欄）。"""
    days_map = (sbl_hist or {}).get("days") if isinstance(sbl_hist, dict) else {}
    if not isinstance(days_map, dict):
        days_map = {}
    dates = sorted(days_map.keys())
    fin_days_count = 0
    for dt in dates:
        snap = days_map.get(dt)
        if not isinstance(snap, dict):
            continue
        if any(
            isinstance(vals, list) and len(vals) >= 11 and any(v is not None for v in vals[5:11])
            for vals in snap.values()
        ):
            fin_days_count += 1

    latest_dt = dates[-1] if dates else None
    latest_snap = (days_map.get(latest_dt) if latest_dt else None) or {}
    covered_stocks = 0
    three_rates_up_count = 0
    period_counter: Counter[str] = Counter()
    if isinstance(latest_snap, dict):
        for vals in latest_snap.values():
            if not isinstance(vals, list) or len(vals) < 11:
                continue
            fin_slice = vals[5:11]
            if any(v is not None for v in fin_slice):
                covered_stocks += 1
            fp = vals[5]
            if isinstance(fp, str) and fp.strip():
                period_counter[fp.strip()] += 1
            if vals[10] is True:
                three_rates_up_count += 1

    periods = sorted(period_counter.keys())
    latest_period = (
        max(period_counter.items(), key=lambda kv: (kv[1], kv[0]))[0]
        if period_counter
        else None
    )
    return {
        "fields": list(FIN_FIELDS),
        "days_count": fin_days_count,
        "latest_date": latest_dt,
        "covered_stocks": covered_stocks,
        "latest_period": latest_period,
        "periods": periods,
        "three_rates_up_count": three_rates_up_count,
    }


def build_sbl_summary(sbl_hist: dict[str, Any] | None) -> dict[str, Any]:
    """彙整每日借券累積快照進度、當日增減排行與同步累積之季財報覆蓋度（誠實揭露累積天數與樣本數）。"""
    fin_sum = build_financial_snapshot_summary(sbl_hist)
    days_map = (sbl_hist or {}).get("days") if isinstance(sbl_hist, dict) else {}
    if not isinstance(days_map, dict):
        days_map = {}
    dates = sorted(days_map.keys())
    target = 20
    if not dates:
        return {
            "days_count": 0,
            "date_range": [],
            "latest_date": None,
            "latest_stocks_count": 0,
            "total_samples": 0,
            "unlock_target_days": target,
            "ready": False,
            "fin_days_count": 0,
            "fin_covered_stocks": 0,
            "fin_latest_period": None,
            "fin_periods": [],
            "three_rates_up_count": 0,
            "top_sbl_increase": [],
            "top_sbl_cover": [],
        }

    total_samples = sum(len(days_map[d]) for d in dates if isinstance(days_map[d], dict))
    latest_dt = dates[-1]
    latest_snap = days_map[latest_dt] if isinstance(days_map[latest_dt], dict) else {}
    inc_list: list[dict[str, Any]] = []
    cov_list: list[dict[str, Any]] = []
    for code, vals in latest_snap.items():
        if not isinstance(vals, list) or len(vals) < 5:
            continue
        name, bal, chg, sell, ret = vals[0], vals[1], vals[2], vals[3], vals[4]
        if chg is None:
            continue
        entry = {
            "code": code,
            "name": name,
            "sbl_balance": bal,
            "sbl_chg": chg,
            "sbl_sell": sell,
            "sbl_return": ret,
        }
        if chg > 0:
            inc_list.append(entry)
        elif chg < 0:
            cov_list.append(entry)
    inc_list.sort(key=lambda x: x["sbl_chg"], reverse=True)
    cov_list.sort(key=lambda x: x["sbl_chg"])
    return {
        "days_count": len(dates),
        "date_range": [dates[0], dates[-1]],
        "latest_date": latest_dt,
        "latest_stocks_count": len(latest_snap),
        "total_samples": total_samples,
        "unlock_target_days": target,
        "ready": len(dates) >= target,
        "fin_days_count": fin_sum["days_count"],
        "fin_covered_stocks": fin_sum["covered_stocks"],
        "fin_latest_period": fin_sum["latest_period"],
        "fin_periods": fin_sum["periods"],
        "three_rates_up_count": fin_sum["three_rates_up_count"],
        "top_sbl_increase": inc_list[:10],
        "top_sbl_cover": cov_list[:10],
    }


def _derive_broker_style_tag(role: str, grade_code: str, grade_label: str) -> str:
    if grade_code == "accumulating":
        return f"{role}（觀察中）"
    return f"{role}｜{grade_label}"


def build_broker_dna_api(report: dict[str, Any]) -> dict[str, Any]:
    """v5.7 產出輕量唯讀 API（data/api/broker_dna_api.json，< 50 KB）供姊妹主站直接讀取（100% 向下相容）。"""
    brokers_list = report.get("brokers_no_etf") or []
    tier_summary = report.get("tier_summary") or summarize_broker_tiers(brokers_list)
    brokers_map: dict[str, dict[str, Any]] = {}
    for b in brokers_list:
        bt = b.get("broker_tier")
        bt_zh = b.get("broker_tier_zh")
        if bt not in BROKER_TIER_LABELS_ZH or not bt_zh:
            bt, bt_zh = classify_broker_tier(b["name"], b.get("role", ""))
        brokers_map[b["name"]] = {
            "hq": b["hq"],
            "b": b["b"],
            "role": b["role"],
            "broker_tier": bt,
            "broker_tier_zh": bt_zh,
            "style_tag": _derive_broker_style_tag(b["role"], b["grade_code"], b["grade_label"]),
            "grade": b["grade_label"],
            "grade_code": b["grade_code"],
            "active_days": b["active_days"],
            "samples": b["t1_samples"],
            "t5_samples": b.get("t5_samples", 0),
            "reverse_dump_pct": b["reverse_dump_pct"],
            "t1_avg_ret": b["t1_avg_ret"],
            "t3_avg_ret": b["t3_avg_ret"],
            "t5_avg_ret": b.get("t5_avg_ret"),
            "t5_win_rate": b.get("t5_win_rate"),
            "t5_alpha_pct": b.get("t5_alpha_pct"),
            "alpha_pct": b.get("alpha_pct"),
            "beat_market_rate": b.get("beat_market_rate"),
        }
    return {
        "schema_version": ENGINE_VERSION,
        "engine_version": ENGINE_VERSION,
        "data_version": DATA_VERSION,
        "broker_scope_note": "每日公開買賣超前 15 名",
        "generated_at": report["generated_at"],
        "days_count": report["days_count"],
        "broker_count": report["broker_count"],
        "sample_warning": report["sample_warning"],
        "tier_summary": tier_summary,
        "brokers": brokers_map,
    }


def build_track_b_report(
    cache: dict[str, Any],
    tdcc_cache: dict[str, Any],
    sync_ok: bool,
    broker_hist: dict[str, Any] | None = None,
    history_dir: Path | None = None,
    sbl_hist: dict[str, Any] | None = None,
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

    merged_prices = load_track_a_prices(history_dir=history_dir)
    for dt, d_obj in archive_days_map.items():
        if dt not in merged_prices:
            merged_prices[dt] = d_obj.get("prices") or {}
        else:
            for c, pv in (d_obj.get("prices") or {}).items():
                if c not in merged_prices[dt]:
                    merged_prices[dt][c] = pv
    all_dates = sorted(merged_prices.keys())
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    bench_series = build_market_bench_series(all_dates, merged_prices)

    brokers_all, cobuy_all, tier_summary_all = _compute_broker_dna_core(
        broker_dates, merged_broker_days, all_dates, merged_prices, exclude_etf=False
    )
    brokers_no_etf, cobuy_no_etf, tier_summary_no_etf = _compute_broker_dna_core(
        broker_dates, merged_broker_days, all_dates, merged_prices, exclude_etf=True
    )
    limit_up_broker_compare = compute_limit_up_broker_compare(
        broker_dates, merged_broker_days, all_dates, merged_prices
    )
    sector_attribution = compute_sector_attribution(
        broker_dates, merged_broker_days, archive_days_map, all_dates, merged_prices,
        window_days=22, bench_series=bench_series,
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
    financial_snapshot = build_financial_snapshot_summary(sbl_hist)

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
        "tier_summary": tier_summary_no_etf,
        "tier_summary_all": tier_summary_all,
        "brokers": brokers_all,
        "brokers_no_etf": brokers_no_etf,
        "cobuy_top": cobuy_all,
        "cobuy_no_etf": cobuy_no_etf,
        "limit_up_broker_compare": limit_up_broker_compare,
        "sector_attribution": sector_attribution,
        "derivatives_env": build_derivatives_env_summary(archive_days_map),
        "sbl_tracker": build_sbl_summary(sbl_hist),
        "financial_snapshot": financial_snapshot,
        "events": events_out,
        "etf_anomalies": latest_etf,
        "tdcc": build_tdcc_summary(tdcc_cache),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=f"軌道 B 同步與分點 DNA 分析 (v{ENGINE_VERSION})")
    parser.add_argument("--history-dir", type=Path, default=HISTORY_DIR, help="軌道 A 歷史行情目錄")
    parser.add_argument("--sync-dir", type=Path, default=SYNC_DIR, help="軌道 B 快取目錄")
    parser.add_argument("--output-dir", type=Path, default=RESULTS_DIR, help="報表輸出目錄")
    parser.add_argument("--api-dir", type=Path, default=None, help="唯讀 API JSON 輸出目錄")
    parser.add_argument("--no-fetch", action="store_true", help="略過遠端抓取（離線測試用）")
    args = parser.parse_args()

    sync_dir: Path = args.sync_dir
    out_dir: Path = args.output_dir
    if args.api_dir is not None:
        api_dir: Path = args.api_dir
    elif out_dir.resolve() == RESULTS_DIR.resolve():
        api_dir = API_DIR
    else:
        api_dir = out_dir.parent / "api"

    cache_file = sync_dir / "daily_cache.json.gz"
    broker_hist_file = sync_dir / "broker_history.json.gz"
    tdcc_cache_file = sync_dir / "tdcc_cache.json.gz"
    sbl_hist_file = sync_dir / "sbl_history.json.gz"
    out_file = out_dir / "track_b.json"
    broker_api_compat_file = out_dir / "broker_dna_api.json"
    broker_api_file = api_dir / "broker_dna_api.json"

    cache = load_gz_json(cache_file, {"schema_version": "5.0", "days": {}})
    broker_hist = load_gz_json(broker_hist_file, {"schema_version": "3.7", "days": {}})
    tdcc_cache = load_gz_json(tdcc_cache_file, {"schema_version": "1.0", "weeks": {}})
    sbl_hist = load_gz_json(sbl_hist_file, {"schema_version": "5.1", "cols": SBL_SNAPSHOT_COLS, "days": {}})
    days_map: dict[str, Any] = cache.setdefault("days", {})
    weeks_map: dict[str, Any] = tdcc_cache.setdefault("weeks", {})
    sbl_days: dict[str, Any] = sbl_hist.setdefault("days", {})

    sync_ok = False
    updated = 0
    tdcc_updated = 0
    sbl_updated = 0

    if not args.no_fetch:
        session = requests.Session()
        index_data = fetch_with_fallback(session, "data/archive/index.json", is_gzip=False)
        sync_ok = index_data is not None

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
                    or "macro_env" not in cached
                    or "stock_meta" not in cached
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
                cache["schema_version"] = "5.0"
                save_gz_json(cache_file, cache)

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
                save_gz_json(tdcc_cache_file, tdcc_cache)

        # v5.1 每日單次唯讀 GET 擷取借券 4 欄與 v7.8 季財報 6 欄（+0 額外請求；失敗優雅略過）
        sbl_dt, sbl_snap = fetch_sbl_snapshot(session)
        if sbl_dt and sbl_snap:
            sbl_days[sbl_dt] = sbl_snap
            sbl_hist["schema_version"] = "5.1"
            sbl_hist["cols"] = SBL_SNAPSHOT_COLS
            save_gz_json(sbl_hist_file, sbl_hist)
            sbl_updated = 1

    report = build_track_b_report(
        cache, tdcc_cache, sync_ok,
        broker_hist=broker_hist, history_dir=args.history_dir, sbl_hist=sbl_hist,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    api_dir.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    api_payload = build_broker_dna_api(report)
    api_text = json.dumps(api_payload, ensure_ascii=False, indent=2)
    broker_api_compat_file.write_text(api_text, encoding="utf-8")
    broker_api_file.write_text(api_text, encoding="utf-8")
    print(
        f"軌道 B (v{ENGINE_VERSION}) 完成：冷備份+{updated}、集保+{tdcc_updated}、借券+{sbl_updated}｜"
        f"分點累計 {report['days_count']} 天（含歷史追溯 {report['broker_backfill_days']} 天），"
        f"共 {report['broker_count']} 家分點（分類：{report['roles']}）｜API：{broker_api_file}"
    )


if __name__ == "__main__":
    main()
