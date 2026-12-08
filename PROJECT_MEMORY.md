# PROJECT_MEMORY.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）

> 本檔案為專案記憶與交接文件，記錄系統架構、資料格式、排程與維護重點。
> **安全規範**：嚴禁在此檔案或任何程式碼中存放帳號密碼、API 金鑰或個人隱私資料。

## 1. 專案定位與架構
- **名稱**：台股籌碼與分點回測實驗室（TW Chip & Broker Backtest Lab）
- **姊妹主站**：`traderdreamk/tw-stock-screener`（負責每日盤後看盤與選股）
- **本專案職責**（100% 免費架構：Python + GitHub Actions + GitHub Pages 純靜態網頁）：
  - **軌道 A（歷史回測）**：抓取官方免金鑰上市櫃日 K 與三大法人歷史資料，執行寫實回測（T+1 Open 進場、濾除一字漲停鎖死、手續費/證交稅/滑價、等權重持倉上限、多空分段與 2D 參數敏感度熱力圖）。
  - **軌道 B（分點 DNA 與事件研究）**：**唯讀**同步主站 `v6.6` 每日 21:30 產出的壓縮冷備份，隨天數累積自動統計 21 大 VIP 分點隔日沖傾向、T+1 開高走低機率、T+3/T+5 續航與注意/處置事件研究。

## 2. 協作與更新防呆規範（GitHub Desktop）
- 使用者透過 Windows 版 GitHub Desktop 更新：Fetch/Pull → Show in Explorer → 貼上覆蓋 → Commit → Push。
- **重要原則**：未來所有改版 ZIP 壓縮檔**絕不包含 `data/` 資料夾**，避免覆蓋已累積的歷史行情與同步檔案。

## 3. 資料目錄與壓縮格式
- `data/history/YYYY-MM.json.gz`（gzip-9 JSON）
  - 欄位 `cols`：`["code","name","market","o","h","l","c","vol","f","t","d","inst"]`
  - 單位：`o/h/l/c` 為元；`vol`（成交量）與 `f/t/d/inst`（外資/投信/自營/三大合計）皆統一為 **張**。
- `data/history/holidays.json`：記錄確認無交易的國定假日或休市日，避免重複查詢。
- `data/archive_sync/daily_cache.json.gz`：從主站冷備份唯讀提取的精簡分點買賣超與事件紀錄。
- `data/results/summary.json`：軌道 A 回測引擎產出，供前端直接繪圖與呈現。
- `data/results/track_b.json`：軌道 B 分點 DNA 與事件統計，供前端呈現（樣本 `< 30` 筆時自動標註「樣本累積中／僅供參考」）。

## 4. 主站唯讀同步來源
- 主索引：`https://traderdreamk.github.io/tw-stock-screener/data/archive/index.json`
- 備援 Raw：`https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main/data/archive/index.json`
- 每日壓縮檔：`data/archive/YYYY-MM/YYYY-MM-DD.json.gz`（`schema_version: "1.0"`）
- 每週集保檔：`data/archive/tdcc/YYYYMMDD.json.gz`

## 5. 寫實回測硬性參數（v1.0 預設）
- **進場價格**：訊號日隔天開盤價（T+1 Open），避免前視偏差。
- **一字漲停濾除**：若隔日 `open == high == low` 且開盤較前收漲幅 `>= 9.5%`，判定買不到並單獨計入「錯過筆數」。
- **交易成本**：
  - 手續費：`0.1425% × 2.8 折`（預設折數 `0.28`，單筆最低 20 元）
  - 證交稅：現股 `0.3%`、ETF（`00` 開頭）`0.1%`
  - 單邊滑價：`0.2%`
- **資金控管**：基準資金 100 萬元，最多同時持有 5 檔等權重（單筆約 20 萬元）。
- **出場規則**：同時計算 T+1 / T+3 / T+5 / T+10 固定持有期，搭配停損 `-7%`、停利 `+15%`。

## 6. 排程與官方 API 防踩坑紀錄
- `backfill.yml`：手動觸發分批回補（預設每次補 22 個交易日，約 5～7 分鐘），可續傳不重複抓。
- `daily_lab.yml`：每週一至五 22:00（台灣時間，UTC 14:00）自動執行：補今日行情 → 同步主站冷備份 → 重跑回測。
- **防鎖 IP 機制**：
  - 改抓每日全市場總表（TWSE `MI_INDEX` + `T86`、TPEx 每日收盤 + 三大法人），每日僅 4 次請求。
  - 避開偶爾卡前日快取的 `STOCK_DAY_ALL`。
  - 每次請求隨機延遲 2.5～4.5 秒，失敗採漸進重試（10s → 30s → 60s）。

## 7. 前端隱私與顯示規範
- 嚴格遵守台灣習慣：**紅漲綠跌**，單位清楚標示 `張`、`股`、`億`、`%`。
- 禁止使用 `alert()` / `confirm()` / `prompt()`；`localStorage` 皆包 `try/catch`；Chart.js 採固定高度容器。
- 已設定 `noindex, nofollow, noarchive, nosnippet`、`referrer: no-referrer` 與 `robots.txt`（`Disallow: /`），介面不放 GitHub 後台或 Actions 連結。

## 8. 版本歷程
- **v1.0（2026-12-08）**：建立完整 repo 骨架、可續傳歷史回補腳本（上市櫃日 K + 三大法人）、主站冷備份唯讀同步腳本、5 組經典策略寫實回測引擎（含 MDD、多空分段、2D 敏感度熱力圖）、單頁深淺色儀表板與內建離線示範資料。
