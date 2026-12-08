# PROJECT_MEMORY.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）

> 本檔案為專案記憶與交接文件，記錄系統架構、資料格式、排程、踩坑紀錄與版本歷程。
> **安全規範**：嚴禁在此檔案或任何程式碼中存放帳號密碼、API 金鑰或個人隱私資料。

## 1. 專案定位與架構
- **名稱**：台股籌碼與分點回測實驗室（TW Chip & Broker Backtest Lab）
- **姊妹主站**：`traderdreamk/tw-stock-screener`（負責每日盤後看盤與選股）
- **本專案職責**（100% 免費架構：Python + GitHub Actions + GitHub Pages 純靜態網頁）：
  - **軌道 A（歷史回測、防過擬合驗證、多策略混搭與沙盒）**：自動衝刺回補近 1～3 年台股上市櫃日 K、三大法人、融資融券增減與當沖比，執行 8 組寫實策略回測（支援「大盤空頭濾網開關」、前後半段樣本外驗證、多策略混搭與相關性矩陣、2D 敏感度熱力圖、月度報酬表、即時券商成本滑桿、CSV 匯出與瀏覽器端自訂濾網沙盒）。
  - **軌道 B（分點 DNA 評級、集保大戶與事件研究）**：**唯讀**同步主站 `v6.6` 冷備份與每週集保（TDCC），跨軌道串接軌道 A 價格序列，自動評級 21 大 VIP 分點（隔日沖警戒 vs 波段護盤）、輸出跨站共用 `broker_dna_api.json`，並追蹤注意/處置/MOPS 重訊事件與 ETF 折溢價。

## 2. 協作與更新防呆規範（GitHub Desktop）
- 使用者透過 Windows 版 GitHub Desktop 更新：Fetch/Pull → Show in Explorer → 貼上覆蓋 → Commit → Push。
- **重要原則**：所有改版 ZIP 壓縮檔**絕不包含 `data/` 資料夾**，避免覆蓋已累積的歷史行情與同步檔案。

## 3. 資料目錄與相容格式（v3.0 完全向下相容 v1.0/v2.0）
- `data/history/YYYY-MM.json.gz`（gzip-9 JSON，自動相容 12 欄與 16 欄）
  - 16 欄：`["code","name","market","o","h","l","c","vol","f","t","d","inst","mb_chg","sb_chg","dt_lots","dt_ratio"]`
- `data/history/holidays.json`：確認休市日期表，避免重複查詢。
- `data/archive_sync/daily_cache.json.gz`：主站每日冷備份精簡快取。
- `data/archive_sync/tdcc_cache.json.gz`：主站每週集保（TDCC）精簡快取。
- `data/results/summary.json`：軌道 A 8 組策略完整報表（含無濾網 vs 大盤濾網、Walk-Forward 前後半段驗證、每日報酬序列供多策略混搭、資料健康度進度）。
- `data/results/sandbox_pool.json`：最近 90 個交易日高流動性股池特徵（含融資增減與當沖比），供前端沙盒秒算。
- `data/results/track_b.json`：軌道 B 分點 DNA 評級（含全部／排除 ETF）、每週集保動向、事件研究與 ETF 折溢價。
- `data/results/broker_dna_api.json`：精簡跨站分點評級 JSON，可供主站選股平台唯讀掛載顯示分點勝率徽章。

## 4. 排程設計與防鎖 IP／防衝突機制（v3.0）
- **共用防衝突鎖**：`backfill.yml` 與 `daily_lab.yml` 共用 `concurrency.group: tw-lab-data-lock`（`cancel-in-progress: false`），杜絕兩個排程同時 git push 互撞。
- `backfill.yml`（全自動衝刺回補）：
  - 每 3 小時自動執行一次（`cron: '15 */3 * * *'`），每次安全補 18 個交易日（含 2.4～4.2 秒隨機延遲與漸進重試）。
  - 約 2～3 天內自動補滿近 1 年（245 交易日）；補滿後腳本 5 秒自動偵測 0 缺漏並直接略過後續計算，不浪費資源。
  - 手動執行可將 `lookback_days` 設為 `730`（2 年）或 `1095`（3 年）隨時擴充。
- `daily_lab.yml`：週一至五台灣時間 22:00（UTC 14:00）自動收今日完整行情 → 同步主站冷備份與每週集保 → 重跑全套回測報表。

## 5. 寫實回測硬性規範
- 進場：訊號日隔天開盤價（T+1 Open），杜絕前視偏差；隔日一字漲停鎖死自動剔除並單獨計數。
- 成本：手續費 `0.1425% × 2.8 折`（低消 20 元）、證交稅（現股 `0.3%`、ETF `0.1%`）、單邊滑價 `0.2%`。
- 風控：基準資金 100 萬元、最多同時持有 5 檔等權重、停損 `-7%`／停利 `+15%`，並誠實標註倖存者偏差與 `< 30` 筆樣本警告。

## 6. 前端隱私與顯示規範
- 嚴格台灣習慣：**紅漲綠跌**，單位清楚標示 `張`、`股`、`億`、`%`。
- 禁止 `alert()`/`confirm()`/`prompt()`；`localStorage` 皆包 `try/catch`；Chart.js 採固定高度容器。
- 已設定 `noindex, nofollow, noarchive, nosnippet`、`referrer: no-referrer` 與 `robots.txt`（`Disallow: /`），介面不放 GitHub 後台或 Actions 連結。

## 7. 版本歷程
- **v1.0（2026-12-08）**：MVP 骨架、日 K + 三大法人回補、主站唯讀同步、5 組策略與單頁儀表板。
- **v2.0（2026-12-08）**：擴充融資融券/當沖比、8 組策略、大盤基準、排行榜、即時成本滑桿、自訂沙盒與軌道 B 強化（排除 ETF、MOPS 事件、ETF 折溢價）。
- **v3.0（2026-12-08）**：一步到位旗艦版 — 新增 3 天全自動衝刺回補與防衝突鎖、網頁 1 年回補進度條、大盤多空濾網一鍵對照、前後半段樣本外驗證（Walk-Forward）、多策略混搭投資組合與相關性矩陣、自訂沙盒支援融資/當沖條件、軌道 B 21 大分點自動評級與跨站 `broker_dna_api.json`、以及每週集保（TDCC）千張大戶同步。
