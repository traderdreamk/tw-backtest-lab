# PROJECT_MEMORY.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）

> 本檔案為專案記憶與交接文件，記錄系統架構、資料格式、排程、踩坑紀錄與版本歷程。
> **安全規範**：嚴禁在此檔案或任何程式碼中存放帳號密碼、API 金鑰或個人隱私資料。

## 1. 專案定位與架構
- **名稱**：台股籌碼與分點回測實驗室（TW Chip & Broker Backtest Lab）
- **姊妹主站**：`traderdreamk/tw-stock-screener`（負責每日盤後看盤與選股）
- **本專案職責**（100% 免費架構：Python + GitHub Actions + GitHub Pages 純靜態網頁）：
  - **軌道 A（歷史回測與沙盒）**：抓取官方免金鑰上市櫃日 K、三大法人、融資融券增減與當沖比，執行 8 組寫實策略回測（T+1 Open 進場、濾除一字漲停、手續費/證交稅/滑價、等權重持倉上限、大盤基準對照、多空分段、月度報酬表與 2D 敏感度熱力圖），並提供瀏覽器端自訂濾網即時沙盒。
  - **軌道 B（分點 DNA 與事件研究）**：**唯讀**同步主站 `v6.6` 冷備份，並跨軌道串接軌道 A 價格序列，統計 21 大 VIP 分點隔日反手倒貨率、T+1 開高走低機率、T+3/T+5 續航（支援「排除 ETF 只看個股」）、共同買超組合、注意/處置/MOPS 重訊事件研究與 ETF 折溢價觀察。

## 2. 協作與更新防呆規範（GitHub Desktop）
- 使用者透過 Windows 版 GitHub Desktop 更新：Fetch/Pull → Show in Explorer → 貼上覆蓋 → Commit → Push。
- **重要原則**：所有改版 ZIP 壓縮檔**絕不包含 `data/` 資料夾**，避免覆蓋已累積的歷史行情與同步檔案。

## 3. 資料目錄與相容格式（v2.0 向下相容 v1.0）
- `data/history/YYYY-MM.json.gz`（gzip-9 JSON）
  - v1.0 舊檔為 12 欄：`["code","name","market","o","h","l","c","vol","f","t","d","inst"]`
  - v2.0 擴充為 16 欄：`[..., "mb_chg", "sb_chg", "dt_lots", "dt_ratio"]`（融資增減張、融券增減張、當沖張數、當沖比 %）
  - 所有腳本均相容 12 欄與 16 欄混合讀取，無須重抓舊檔。
- `data/history/holidays.json`：記錄確認休市的日期，避免重複查詢。
- `data/archive_sync/daily_cache.json.gz`：主站冷備份精簡快取（含 21 家分點 `hq`/`b`、買賣超前 50 檔、注意/處置、MOPS 重訊標題與 ETF 折溢價）。
- `data/results/summary.json`：軌道 A 8 組策略完整回測報表、大盤基準曲線與月度績效。
- `data/results/sandbox_pool.json`：最近 90 個交易日精簡流動性股池特徵，供前端「自訂濾網即時沙盒」免伺服器秒算回測。
- `data/results/track_b.json`：軌道 B 分點 DNA（含全部／排除 ETF 兩組統計）、共同買超、事件研究與 ETF 折溢價。

## 4. 主站唯讀同步來源與實測踩坑紀錄
- 主索引：`https://traderdreamk.github.io/tw-stock-screener/data/archive/index.json`
- 備援 Raw：`https://raw.githubusercontent.com/traderdreamk/tw-stock-screener/main/data/archive/index.json`
- **實測欄位修正（2026-12-08）**：
  - 主站冷備份 `brokers.branches` 的券商與分點代碼鍵名為 `hq` 與 `b`（非 `brokerCode`/`branchCode`），v2.0 已精準對接。
  - 許多 VIP 分點前幾名買超為 ETF（`00` 開頭），v2.0 新增「排除 ETF（只看個股）」切換，避免造市量稀釋個股分點訊號。
  - 軌道 B 現已跨軌道讀取 `data/history/` 的最新行情，讓主站昨日冷備份在隔日收盤後即可立刻計算 T+1 績效。

## 5. 寫實回測硬性參數（v2.0 預設）
- **進場價格**：訊號日隔天開盤價（T+1 Open），杜絕前視偏差。
- **一字漲停濾除**：隔日 `open == high == low` 且開盤漲幅 `>= 9.5%` 判定買不到，單獨統計錯過筆數。
- **交易成本**：手續費 `0.1425% × 2.8 折`（低消 20 元）、證交稅（現股 `0.3%`、ETF `0.1%`）、單邊滑價 `0.2%`；前端提供「即時券商折數／滑價試算器」。
- **資金控管**：基準資金 100 萬元，最多同時持有 5 檔等權重（單筆約 20 萬元）。

## 6. 排程與官方 API 防鎖 IP 機制
- `backfill.yml`：手動觸發分批回補（預設每次 22 天，可選是否補抓融資融券與當沖比）。
- `daily_lab.yml`：週一至五台灣時間 22:00（UTC 14:00）自動執行：
  1. 補齊近 5 日上市櫃完整資料（日 K + 三大法人 + 融資融券 + 當沖比）
  2. **自動漸進回補**：若近 1 年尚有缺漏日期，每天順便往前多補 5 個交易日，放著不管也會全自動補完 1 年。
  3. 唯讀同步主站 v6.6 冷備份並跨軌道計算分點 DNA 與事件研究。
  4. 重跑 8 組策略回測與沙盒特徵池。

## 7. 前端隱私與顯示規範
- 嚴格遵守台灣習慣：**紅漲綠跌**，單位清楚標示 `張`、`股`、`億`、`%`。
- 禁止使用 `alert()` / `confirm()` / `prompt()`；`localStorage` 皆包 `try/catch`；Chart.js 採固定高度容器。
- 已設定 `noindex, nofollow, noarchive, nosnippet`、`referrer: no-referrer` 與 `robots.txt`（`Disallow: /`），介面不放 GitHub 後台或 Actions 連結。

## 8. 版本歷程
- **v1.0（2026-12-08）**：建立完整 repo 骨架、可續傳歷史回補（日 K + 三大法人）、主站唯讀同步、5 組寫實回測策略與單頁深淺色儀表板。
- **v2.0（2026-12-08）**：超大更新包 — 軌道 A 擴充融資融券與當沖比、新增每日自動漸進回補、策略擴充至 8 組並加入大盤基準線／排行榜／風險報酬散佈圖／月度報酬表／即時成本試算器／CSV 匯出／瀏覽器端自訂濾網即時沙盒；軌道 B 精準對接 `hq`/`b` 欄位、跨軌道串接價格、新增排除 ETF 切換、分點焦點持股展開、MOPS 重訊事件研究與 ETF 折溢價觀察。
