# PROJECT_MEMORY.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）

> 本檔案為專案記憶與交接文件，記錄系統架構、資料格式、排程、踩坑紀錄與版本歷程。
> **安全規範**：嚴禁在此檔案或任何程式碼中存放帳號密碼、API 金鑰或個人隱私資料。

## 1. 專案定位與架構
- **名稱**：台股籌碼與分點回測實驗室（TW Chip & Broker Backtest Lab）
- **姊妹主站**：`traderdreamk/tw-stock-screener`（負責每日盤後看盤與選股）
- **本專案職責**（100% 免費架構：Python + GitHub Actions + GitHub Pages 純靜態網頁）：
  - **軌道 A（2 年期歷史回測、嚴格現金帳本風控與沙盒）**：自動衝刺回補近 2 年（涵蓋 2025 全年～2026，730 日曆天約 490 交易日）上市櫃日 K、三大法人、融資融券與當沖比；執行 **12 組寫實策略**（4 組主站動能 ＋ 8 組籌碼波段），內建嚴格整張現金帳本（100 萬分 5 檔，單張買不起即跳過）、流動性過濾（日成交額 ≥ 2,000 萬、股價 ≥ 10 元）、除權息前結算、一字跌停延後出場、MTM 全口徑統一指標（CAGR、Calmar、MDD、月度報酬、期末未平倉清單）、Walk-Forward 樣本外驗證、多策略混搭與相關性矩陣、以及近 90 日自訂沙盒。
  - **軌道 B（動態 27+ VIP 分點歷史回補、DNA 評級、集保與事件研究）**：**唯讀**同步主站冷備份與每週集保（TDCC），並搭配獨立可續傳的 `backfill_brokers.py` 往回追溯近 45 個交易日的 27 家分點買賣超，須同時滿足獨立交易天數 ≥ 30 天與樣本 ≥ 30 筆才解鎖自動評級，並產出跨站共用 `broker_dna_api.json`。

## 2. 協作與更新防呆規範（GitHub Desktop）
- 使用者透過 Windows 版 GitHub Desktop 更新：Fetch/Pull → Show in Explorer → 貼上覆蓋 → Commit → Push。
- **重要原則**：所有改版 ZIP 壓縮檔**絕不包含 `data/` 資料夾**，避免覆蓋已累積的歷史行情與同步檔案。

## 3. 資料目錄與相容格式（v3.7 完全向下相容舊版）
- `data/history/YYYY-MM.json.gz`（gzip-9 JSON，相容 12 欄與 16 欄）
- `data/history/holidays.json`：雙交易所（TWSE＋TPEx）皆回傳 HTTP 200 無交易資料之確認休市日。
- `data/history/failed_dates.json`：v3.7 強化，凡 API 錯誤、逾時或檔數異常一律記錄於此，後續排程自動重試補抓，絕不誤判休市。
- `data/archive_sync/daily_cache.json.gz`：主站每日冷備份精簡快取。
- `data/archive_sync/broker_history.json.gz`：由 `backfill_brokers.py` 往回追溯的歷史分點買賣超（與 `daily_cache` 合併計算，互不覆蓋）。
- `data/archive_sync/tdcc_cache.json.gz`：主站每週集保（TDCC）精簡快取。
- `data/results/summary.json`：軌道 A 12 組策略報表（含 `engine_version`、`data_version`、嚴格整張帳本數據、MTM 淨值、期末未平倉清單、Walk-Forward、大盤濾網與多策略混搭序列）。
- `data/results/sandbox_pool.json`：最近 90 個交易日高流動性股池特徵。
- `data/results/track_b.json` & `data/results/broker_dna_api.json`：軌道 B 動態分點 DNA 評級（含 `active_days` 與每日公開前 15 名範圍揭露）、集保、事件研究與 ETF 折溢價。

## 4. 三大自動化排程、單元測試與共用防衝突鎖（`tw-lab-data-lock`）
- 三支工作流程皆在跑回測／同步前自動執行 `python -m unittest discover -s tests -v`，確保核心會計與資料規則永不回歸；推送皆採安全 `git pull --rebase --autostash origin main` 重試（不強制 `-X ours`）。
- `backfill.yml`（軌道 A 兩年衝刺回補）：每 3 小時自動補 18 個交易日，目標 **730 天（完整涵蓋 2025 全年＋2026）**；補滿自動煞車。
- `backfill_brokers.yml`（軌道 B 分點歷史回補）：每 4 小時自動往回補 3 個交易日的全名單 VIP 分點（27 家），目標近 **45 個交易日**；補滿自動煞車。
- `daily_lab.yml`（每日盤後同步）：週一至五台灣時間 22:00 自動收今日完整 16 欄行情 → 同步主站冷備份與集保 → 重跑全套回測。

## 5. 金融專業防踩坑與寫實回測規範（v3.7 可信度大修）
- **進場與資金帳本（Option A 嚴格整張）**：訊號日隔天開盤價（T+1 Open）進場，基準資金 100 萬、最多同時持有 5 檔（單檔預算上限 20 萬且受真實可用現金約束）；單張（1,000 股）含滑價與手續費若超出預算或可用現金，直接跳過並統計 `skipped_unaffordable`，絕不超買；隔日一字漲停鎖死則跳過並計入 `missed_limit_up`。
- **出場與一字跌停防護**：觸發停損、停利或到期出場時，若當日一字跌停鎖死（`o == h == l` 且跳空 `<= -9.5%`）則無法賣出，延後至次一可成交交易日出場並統計 `limit_down_delayed`。
- **除權息／減資前結算**：持股期間遇未還原隔夜跳空 `<= -10.5%` 時，不再默默刪除部位，改以除權息前一日收盤價結算出場（`除權息前結算`），完整計入現金帳本、損益與 `corp_action_settled`。
- **全口徑 MTM 淨值一致**：`total_ret_pct`、`cagr_pct`、`calmar_ratio`、`mdd_pct`、月度報酬與權益曲線一律採「可用現金 ＋ 持倉市值（MTM）」，並獨立揭露 `realized_pnl_pct`、`unrealized_pnl_pct` 與 `open_positions`。
- **交易成本**：手續費 `0.1425% × 2.8 折`（低消 20 元）、證交稅（現股 `0.3%`、ETF `0.1%`）、單邊滑價 `0.2%`。

## 6. 版本歷程
- **v1.0（2026-12-08）**：MVP 骨架、日 K + 三大法人回補、主站唯讀同步、5 組策略。
- **v2.0（2026-12-08）**：擴充融資融券/當沖比、8 組策略、基準曲線、排行榜、即時成本滑桿、自訂沙盒與軌道 B 強化。
- **v3.0（2026-12-08）**：自動衝刺回補、防衝突鎖、大盤濾網、Walk-Forward、多策略混搭與相關性矩陣、分點評級與集保同步。
- **v3.5（2026-12-09）**：軌道 A 擴充至 2 年（涵蓋 2025 全年）、新增 27 家分點近 45 日歷史回補排程、動態分點家數＋角色篩選、流動性與低價濾網、專業風險指標（CAGR、Calmar、最大連虧、半凱利）。
- **v3.5.1（防撞推送修補）**：三支排程加上 `git pull --rebase --autostash` 防撞推送迴圈。
- **v3.5.2（分點名單與分類同步修補）**：智慧偵測 `broker_branches` 家數變動與強制刷新最新 2 日冷備份，統一歷史分點角色分類（`外資券商`／`波段型分點`／`隔日沖`）。
- **v3.6（主站動能策略 1-to-1 對齊）**：從主站移植 4 組短線動能策略，與原有 8 組籌碼波段策略並列為 **12 組策略**。
- **v3.7（引擎可信度大修版）**：落實嚴格整張真實現金帳本（Option A）、除權息前一日收盤結算（修復持倉消失）、MTM 全口徑統一＋期末未平倉清單、一字跌停鎖死延後出場、歷史回補嚴格區分確認休市與 API 失敗重試、軌道 B 分點評級改為須同時滿足 30 獨立交易天與 30 樣本並正名「隔日賣超榜出現率（每日公開前 15 名）」、全市場等權重基準正名、半凱利 `< 100` 筆觀察標示，並建立 `tests/test_backtest_engine.py` 自動化單元測試納入 GitHub Actions。
