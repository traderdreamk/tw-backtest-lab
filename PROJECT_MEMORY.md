# PROJECT_MEMORY.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）

> 本檔案為專案記憶與交接文件，記錄系統架構、資料格式、排程、踩坑紀錄與版本歷程。
> **安全規範**：嚴禁在此檔案或任何程式碼中存放帳號密碼、API 金鑰或個人隱私資料。

## 1. 專案定位與架構
- **名稱**：台股籌碼與分點回測實驗室（TW Chip & Broker Backtest Lab）
- **姊妹主站**：`traderdreamk/tw-stock-screener`（負責每日盤後看盤與選股）
- **本專案職責**（100% 免費架構：Python + GitHub Actions + GitHub Pages 純靜態網頁）：
  - **軌道 A（2 年期歷史回測、風控診斷與沙盒）**：自動衝刺回補近 2 年（涵蓋 2025 全年～2026，730 日曆天約 490 交易日）上市櫃日 K、三大法人、融資融券與當沖比；執行 8 組寫實策略回測，內建流動性過濾（日成交額 ≥ 2,000 萬、股價 ≥ 10 元）、除權息/減資異常跳空濾除、CAGR、Calmar 比率、最大連虧筆數、半凱利建議倉位、大盤空頭濾網對照、Walk-Forward 樣本外驗證、多策略混搭與相關性矩陣、以及近 90 日自訂沙盒。
  - **軌道 B（動態 27+ VIP 分點歷史回補、DNA 評級、集保與事件研究）**：**唯讀**同步主站冷備份與每週集保（TDCC），並搭配獨立可續傳的 `backfill_brokers.py` 往回追溯近 45 個交易日的 27 家分點買賣超，自動評級並產出跨站共用 `broker_dna_api.json`。

## 2. 協作與更新防呆規範（GitHub Desktop）
- 使用者透過 Windows 版 GitHub Desktop 更新：Fetch/Pull → Show in Explorer → 貼上覆蓋 → Commit → Push。
- **重要原則**：所有改版 ZIP 壓縮檔**絕不包含 `data/` 資料夾**，避免覆蓋已累積的歷史行情與同步檔案。

## 3. 資料目錄與相容格式（v3.5 完全向下相容舊版）
- `data/history/YYYY-MM.json.gz`（gzip-9 JSON，相容 12 欄與 16 欄）
- `data/history/holidays.json`：確認休市日期表。
- `data/archive_sync/daily_cache.json.gz`：主站每日冷備份精簡快取。
- `data/archive_sync/broker_history.json.gz`：v3.5 新增，由 `backfill_brokers.py` 往回追溯的歷史分點買賣超（與 `daily_cache` 合併計算，互不覆蓋）。
- `data/archive_sync/tdcc_cache.json.gz`：主站每週集保（TDCC）精簡快取。
- `data/results/summary.json`：軌道 A 8 組策略報表（含專業風控指標、Walk-Forward、大盤濾網、多策略混搭序列與 2 年進度健康度）。
- `data/results/sandbox_pool.json`：最近 90 個交易日高流動性股池特徵。
- `data/results/track_b.json` & `data/results/broker_dna_api.json`：軌道 B 動態分點 DNA 評級、集保、事件研究與 ETF 折溢價。

## 4. 三大自動化排程與共用防衝突鎖（`tw-lab-data-lock`）
- `backfill.yml`（軌道 A 兩年衝刺回補）：每 3 小時自動補 18 個交易日，目標 **730 天（完整涵蓋 2025 全年＋2026）**；補滿自動煞車。
- `backfill_brokers.yml`（軌道 B 分點歷史回補）：每 4 小時自動往回補 3 個交易日的全名單 VIP 分點（27 家），目標近 **45 個交易日**；補滿自動煞車。
- `daily_lab.yml`（每日盤後同步）：週一至五台灣時間 22:00 自動收今日完整 16 欄行情 → 同步主站冷備份與集保 → 重跑全套回測。

## 5. 金融專業防踩坑與寫實回測規範（v3.5 強化）
- **進場**：訊號日隔天開盤價（T+1 Open），剔除隔日一字漲停鎖死並單獨統計錯過筆數。
- **流動性與低價濾網**：強制要求股價 `>= 10 元` 且日成交金額 `>= 2,000 萬元`，避免冷門水餃股在實盤滑價失真。
- **除權息／減資異常跳空防護**：因官方原始日 K 為未還原價格，當隔夜跳空跌幅超過 `-10.5%`（超過台股 10% 跌停板限制）時自動判定為除權息／減資事件並跳過該異常日，單獨列出「異常跳空過濾筆數」，防止假停損污染績效。
- **交易成本**：手續費 `0.1425% × 2.8 折`（低消 20 元）、證交稅（現股 `0.3%`、ETF `0.1%`）、單邊滑價 `0.2%`；基準資金 100 萬、最多同時 5 檔等權重。

## 6. 版本歷程
- **v1.0（2026-12-08）**：MVP 骨架、日 K + 三大法人回補、主站唯讀同步、5 組策略。
- **v2.0（2026-12-08）**：擴充融資融券/當沖比、8 組策略、大盤基準、排行榜、即時成本滑桿、自訂沙盒與軌道 B 強化。
- **v3.0（2026-12-08）**：3 天自動衝刺回補、防衝突鎖、大盤濾網、Walk-Forward、多策略混搭與相關性矩陣、分點評級與集保同步。
- **v3.5（2026-12-09）**：金融專業完全體 — 軌道 A 自動接力擴充至 2 年（涵蓋 2025 全年）、新增 27 家分點近 45 日歷史回補排程、軌道 B 動態分點家數＋角色篩選（外資/波段/隔日沖）、加入流動性與低價濾網、除權息異常跳空防護、以及專業風險指標（CAGR、Calmar、最大連虧筆數、半凱利建議倉位）。

- **v3.5.1（防撞推送修補）**：三支 GitHub Actions 排程（`backfill.yml` / `backfill_brokers.yml` / `daily_lab.yml`）於 `git push` 前加上 `git pull --rebase --autostash origin main` 與重試迴圈，避免排程跑 10+ 分鐘期間若使用者剛好透過 GitHub Desktop 推送程式碼，導致 `failed to push some refs (fetch first)` 被拒。
- **v3.5.2（分點名單與分類同步修補）**：`sync_archive.py` 比對主站 `index.json` 的 `broker_branches` 家數並強制重抓最新 2 日冷備份，同時以最新一日主站分類為權威標準統一歷史舊分類（`外資券商`／`波段型分點`／`隔日沖`）；`backfill_brokers.py` 改為優先讀取主站遠端最新名單並自動重補家數不足之日期。
