#!/usr/bin/env python3
"""
軌道 B（v3.5 新增）：27+ 家 VIP 分點歷史買賣超分批追溯器（100% 免費免金鑰）
功能：
  1. 動態讀取主站最新追蹤的 VIP 分點名單（目前 27 家，含外資券商／波段型分點／隔日沖）
  2. 對照軌道 A 已抓好的台股交易日，往回追溯近 45 個交易日（可調）的歷史分點買賣超
  3. 採用與主站相同的免費公開富邦 eBrokerDJ 接口（e=起日&f=迄日），單日單分點查詢＋禮貌隨機延遲
  4. 支援斷點續傳（idempotent）：已存在於主站冷備份或本機歷史檔的日期會自動跳過，補滿即煞車
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

TZ_TW = timezone(timedelta(hours=8))
ROOT_DIR = Path(__file__).resolve().parent.parent
HISTORY_DIR = ROOT_DIR / "data" / "history"
SYNC_DIR = ROOT_DIR / "data" / "archive_sync"
DAILY_CACHE_FILE = SYNC_DIR / "daily_cache.json.gz"
BROKER_HIST_FILE = SYNC_DIR / "broker_history.json.gz"

PRIMARY_BASE = "https://traderdreamk.github.io/tw-stock-screener"
FALLBACK_BASE = "https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main"

FUBON_URL = "https://fubon-ebrokerdj.fbs.com.tw/z/zg/zgb/zgb0.djhtm"

HEADERS_WEB = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.5",
    "Referer": "https://fubon-ebrokerdj.fbs.com.tw/z/zg/zgb/zgb0.djhtm",
}

HEADERS_ARCHIVE = {
    "User-Agent": "tw-backtest-lab/3.5 (read-only archive sync)",
    "Accept": "application/json, */*",
}

# 備援預設名單（與主站 2026-12-08 冷備份同步的 27 家 VIP 分點；執行時會優先自動抓主站最新名單）
FALLBACK_BROKERS: list[dict[str, str]] = [
    {"name": "美林", "role": "外資券商", "hq": "1440", "b": "1440"},
    {"name": "大摩-摩根士丹利", "role": "外資券商", "hq": "1470", "b": "1470"},
    {"name": "小摩-摩根大通", "role": "外資券商", "hq": "8440", "b": "8440"},
    {"name": "高盛", "role": "外資券商", "hq": "1480", "b": "1480"},
    {"name": "瑞銀", "role": "外資券商", "hq": "1650", "b": "1650"},
    {"name": "凱基-信義", "role": "波段型分點", "hq": "9200", "b": "9216"},
    {"name": "富邦-新店", "role": "波段型分點", "hq": "9600", "b": "9661"},
    {"name": "凱基-三多", "role": "波段型分點", "hq": "9200", "b": "9275"},
    {"name": "凱基-台北", "role": "隔日沖", "hq": "9200", "b": "9268"},
    {"name": "凱基-松山", "role": "隔日沖", "hq": "9200", "b": "9217"},
    {"name": "凱基-市政", "role": "隔日沖", "hq": "9200", "b": "9239"},
    {"name": "凱基-站前", "role": "隔日沖", "hq": "9200", "b": "0039003200300046"},
    {"name": "凱基-永和", "role": "隔日沖", "hq": "9200", "b": "9207"},
    {"name": "凱基-城中", "role": "隔日沖", "hq": "9200", "b": "9227"},
    {"name": "凱基", "role": "隔日沖", "hq": "9200", "b": "9200"},
    {"name": "元大-土城永寧", "role": "隔日沖", "hq": "9800", "b": "9875"},
    {"name": "元大", "role": "隔日沖", "hq": "9800", "b": "9800"},
    {"name": "富邦-建國", "role": "隔日沖", "hq": "9600", "b": "9658"},
    {"name": "富邦", "role": "隔日沖", "hq": "9600", "b": "9600"},
    {"name": "國票-安和", "role": "隔日沖", "hq": "7790", "b": "003700370039005a"},
    {"name": "國票-敦北法人", "role": "隔日沖", "hq": "7790", "b": "0037003700390063"},
    {"name": "永豐金-敦北", "role": "隔日沖", "hq": "9A00", "b": "0039004100380039"},
    {"name": "群益金鼎-大安", "role": "隔日沖", "hq": "9100", "b": "0039003100380065"},
    {"name": "群益金鼎", "role": "隔日沖", "hq": "9100", "b": "9100"},
    {"name": "統一-台中", "role": "隔日沖", "hq": "5850", "b": "5852"},
    {"name": "統一-城中", "role": "隔日沖", "hq": "5850", "b": "5854"},
    {"name": "統一", "role": "隔日沖", "hq": "5850", "b": "5850"},
]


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


def load_trading_dates_from_history(target_days: int) -> list[str]:
    dates: set[str] = set()
    if HISTORY_DIR.exists():
        for path in sorted(HISTORY_DIR.glob("*.json.gz")):
            try:
                with gzip.open(path, "rt", encoding="utf-8") as fp:
                    obj = json.load(fp)
                for dt in (obj.get("days") or {}).keys():
                    if len(dt) == 10:
                        dates.add(dt)
            except Exception:
                continue
    sorted_dates = sorted(dates)
    if target_days > 0 and len(sorted_dates) > target_days:
        return sorted_dates[-target_days:]
    return sorted_dates


def discover_vip_brokers(session: requests.Session) -> list[dict[str, str]]:
    """優先從主站冷備份取得最新 VIP 分點名單（自動跟隨主站新增分點），失敗才退回本機快取或預設名單。"""
    # 1. 嘗試從本機已同步的 daily_cache.json.gz 讀最新一天的分點清單
    daily_cache = load_gz_json(DAILY_CACHE_FILE, {})
    days_map = daily_cache.get("days") or {}
    if days_map:
        latest_dt = sorted(days_map.keys())[-1]
        branches = days_map[latest_dt].get("branches") or []
        parsed = [
            {
                "name": str(b.get("name") or "").strip(),
                "role": str(b.get("role") or "VIP").strip(),
                "hq": str(b.get("hq") or b.get("brokerCode") or "").strip(),
                "b": str(b.get("b") or b.get("branchCode") or "").strip(),
            }
            for b in branches
            if (b.get("hq") or b.get("brokerCode")) and (b.get("b") or b.get("branchCode"))
        ]
        if parsed:
            print(f"從本機冷備份（{latest_dt}）動態載入 {len(parsed)} 家 VIP 分點名單。")
            return parsed

    # 2. 嘗試直接讀取主站遠端最新冷備份
    for base in (PRIMARY_BASE, FALLBACK_BASE):
        try:
            idx_resp = session.get(f"{base}/data/archive/index.json", headers=HEADERS_ARCHIVE, timeout=20)
            if idx_resp.status_code != 200:
                continue
            idx = idx_resp.json()
            entries = idx.get("days") or idx.get("entries") or []
            if not entries:
                continue
            last = entries[-1]
            rel = last.get("file") or last.get("path") if isinstance(last, dict) else str(last)
            if not rel:
                continue
            if not rel.startswith("data/"):
                rel = f"data/archive/{rel.lstrip('/')}"
            day_resp = session.get(f"{base}/{rel}", headers=HEADERS_ARCHIVE, timeout=25)
            if day_resp.status_code != 200:
                continue
            raw_day = json.loads(gzip.decompress(day_resp.content).decode("utf-8"))
            branches = (raw_day.get("brokers") or {}).get("branches") or []
            parsed = [
                {
                    "name": str(b.get("name") or "").strip(),
                    "role": str(b.get("role") or "VIP").strip(),
                    "hq": str(b.get("hq") or b.get("brokerCode") or "").strip(),
                    "b": str(b.get("b") or b.get("branchCode") or "").strip(),
                }
                for b in branches
                if (b.get("hq") or b.get("brokerCode")) and (b.get("b") or b.get("branchCode"))
            ]
            if parsed:
                print(f"從主站遠端冷備份動態載入 {len(parsed)} 家 VIP 分點名單。")
                return parsed
        except Exception:
            continue

    print(f"使用內建備援名單（{len(FALLBACK_BROKERS)} 家 VIP 分點）。")
    return list(FALLBACK_BROKERS)


def _clean_int(text: str) -> int:
    s = re.sub(r"[^0-9\-]", "", text or "")
    if not s or s == "-":
        return 0
    try:
        return int(s)
    except ValueError:
        return 0


def parse_fubon_broker_html(html_text: str, top_n: int = 15) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    解析富邦 eBrokerDJ 分點進出頁（zgb0.djhtm）的買超排行與賣超排行。
    支援常見兩種個股連結寫法：
      1. GenLink2stk('AS2330','台積電')
      2. <a href="javascript:Link2Stk('2330')">2330台積電</a> 或 <a>台積電</a>
    並依照淨買賣超正負號精準分流買超榜與賣超榜。
    """
    if not html_text:
        return [], []

    buys: list[dict[str, Any]] = []
    sells: list[dict[str, Any]] = []
    seen_buy: set[str] = set()
    seen_sell: set[str] = set()

    tr_pattern = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
    td_pattern = re.compile(r"<td\b[^>]*>(.*?)</td>", re.IGNORECASE | re.DOTALL)
    genlink_pattern = re.compile(r"GenLink2stk\(\s*['\"]([A-Z]{0,2}[0-9A-Z]{4,6})['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)", re.IGNORECASE)
    link2stk_pattern = re.compile(r"Link2Stk\(\s*['\"]([0-9A-Z]{4,6})['\"]\s*\)", re.IGNORECASE)
    tag_strip = re.compile(r"<[^>]+>")

    for tr_match in tr_pattern.finditer(html_text):
        row_html = tr_match.group(1)
        tds = td_pattern.findall(row_html)
        if len(tds) < 4:
            continue

        # 富邦頁面有時將買超表與賣超表並排在同一 <tr> 或分成獨立 <table>，以每 4 欄為一組檢查
        # 標準單表一列為 4 欄：[券商/個股, 買進, 賣出, 差額]
        # 並排時可能是 8 欄，故用步進掃描
        idx = 0
        while idx + 3 < len(tds):
            cell0 = tds[idx]
            code = ""
            name = ""

            m_gen = genlink_pattern.search(cell0)
            if m_gen:
                raw_code = m_gen.group(1).strip().upper()
                code = raw_code[2:] if raw_code.startswith("AS") else raw_code
                name = m_gen.group(2).strip()
            else:
                m_l2 = link2stk_pattern.search(cell0)
                if m_l2:
                    code = m_l2.group(1).strip().upper()
                    plain = tag_strip.sub("", cell0).strip()
                    name = re.sub(r"^[0-9A-Z]{4,6}\s*", "", plain).strip() or code

            if code and re.match(r"^[0-9]{4,6}[A-Z]?$", code):
                buy_lots = _clean_int(tag_strip.sub("", tds[idx + 1]))
                sell_lots = _clean_int(tag_strip.sub("", tds[idx + 2]))
                net_lots = _clean_int(tag_strip.sub("", tds[idx + 3]))
                if net_lots == 0 and (buy_lots > 0 or sell_lots > 0):
                    net_lots = buy_lots - sell_lots

                rec = {
                    "code": code,
                    "name": name or code,
                    "buy": buy_lots,
                    "sell": sell_lots,
                    "net": net_lots,
                }
                if net_lots > 0 and code not in seen_buy:
                    buys.append(rec)
                    seen_buy.add(code)
                elif net_lots < 0 and code not in seen_sell:
                    sells.append(rec)
                    seen_sell.add(code)
                idx += 4
            else:
                idx += 1

    buys.sort(key=lambda x: x["net"], reverse=True)
    sells.sort(key=lambda x: x["net"])
    return buys[:top_n], sells[:top_n]


def fetch_broker_day(
    session: requests.Session, broker: dict[str, str], trade_date: str
) -> dict[str, Any] | None:
    params = {
        "a": broker["hq"],
        "b": broker["b"],
        "c": "E",
        "e": trade_date,
        "f": trade_date,
    }
    for attempt in range(2):
        try:
            resp = session.get(FUBON_URL, params=params, headers=HEADERS_WEB, timeout=20)
            if resp.status_code == 200 and resp.content:
                # 富邦 eBrokerDJ 預設為 Big5/CP950 編碼
                try:
                    text = resp.content.decode("cp950", errors="replace")
                except Exception:
                    text = resp.text
                buys, sells = parse_fubon_broker_html(text, top_n=15)
                if buys or sells:
                    return {
                        "name": broker["name"],
                        "hq": broker["hq"],
                        "b": broker["b"],
                        "role": broker["role"],
                        "buy": buys,
                        "sell": sells,
                    }
                # 頁面正常回傳但該日無交易資料（如超過免費保留期）
                return None
        except Exception:
            pass
        if attempt == 0:
            time.sleep(2.0)
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="軌道 B VIP 分點歷史買賣超分批追溯器")
    parser.add_argument("--max-days", type=int, default=3, help="本次最多往回補幾個交易日（預設 3）")
    parser.add_argument("--target-days", type=int, default=45, help="目標追溯交易日數（預設 45）")
    parser.add_argument("--write-status-file", type=str, default="", help="將本次新增天數寫入指定文字檔")
    args = parser.parse_args()

    session = requests.Session()
    brokers = discover_vip_brokers(session)
    trading_dates = load_trading_dates_from_history(args.target_days)
    if not trading_dates:
        print("尚未找到軌道 A 歷史交易日，請先執行軌道 A 回補。")
        if args.write_status_file:
            Path(args.write_status_file).write_text("0", encoding="utf-8")
        return

    daily_cache = load_gz_json(DAILY_CACHE_FILE, {"schema_version": "3.5", "days": {}})
    broker_hist = load_gz_json(BROKER_HIST_FILE, {"schema_version": "3.5", "days": {}})

    existing_dates: set[str] = set()
    for dt, d_obj in (daily_cache.get("days") or {}).items():
        if d_obj.get("branches"):
            existing_dates.add(dt)
    for dt, d_obj in (broker_hist.get("days") or {}).items():
        if d_obj.get("branches"):
            existing_dates.add(dt)

    # 排除今天（尚未確定所有分點都已結算，交給每日盤後同步處理）
    today_tw = datetime.now(TZ_TW).strftime("%Y-%m-%d")
    missing_dates = [d for d in reversed(trading_dates) if d not in existing_dates and d < today_tw]

    print(
        f"軌道 B 分點追溯檢查：目標近 {len(trading_dates)} 個交易日｜已有 {len(existing_dates)} 天｜"
        f"待補 {len(missing_dates)} 天｜本次上限 {args.max_days} 天（{len(brokers)} 家分點）"
    )

    if not missing_dates:
        print("目標範圍內的分點歷史已全數補齊（自動煞車）！")
        if args.write_status_file:
            Path(args.write_status_file).write_text("0", encoding="utf-8")
        return

    added_days = 0
    empty_streak = 0
    hist_days = broker_hist.setdefault("days", {})

    for dt in missing_dates[: args.max_days]:
        print(f"→ 開始追溯 {dt}（共 {len(brokers)} 家 VIP 分點）...")
        day_branches: list[dict[str, Any]] = []
        for idx, br in enumerate(brokers, start=1):
            rec = fetch_broker_day(session, br, dt)
            if rec:
                day_branches.append(rec)
            # 禮貌隨機延遲，避免對免費公開來源造成壓力
            if idx < len(brokers):
                time.sleep(random.uniform(1.6, 2.8))

        if len(day_branches) >= max(3, len(brokers) // 4):
            hist_days[dt] = {
                "trade_date": dt,
                "source": "fubon_backfill",
                "branches": day_branches,
            }
            broker_hist["updated_at"] = datetime.now(TZ_TW).strftime("%Y-%m-%d %H:%M")
            save_gz_json(BROKER_HIST_FILE, broker_hist)
            added_days += 1
            empty_streak = 0
            print(f"  ✓ {dt} 完成：成功取得 {len(day_branches)}/{len(brokers)} 家分點買賣超。")
        else:
            empty_streak += 1
            print(f"  ✗ {dt} 僅取得 {len(day_branches)} 家分點（可能超出免費站保留期或休市），略過。")
            if empty_streak >= 2:
                print("連續 2 個交易日查無歷史分點資料，提前停止本次追溯。")
                break

    if args.write_status_file:
        Path(args.write_status_file).write_text(str(added_days), encoding="utf-8")
    print(f"本次分點歷史追溯結束：共新增 {added_days} 個交易日。")


if __name__ == "__main__":
    main()
