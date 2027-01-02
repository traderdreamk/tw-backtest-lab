# PROJECT_MEMORY.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）

> 本檔案為專案記憶與交接文件，記錄系統架構、資料格式、排程、踩坑紀錄與版本歷程。
> **安全規範**：嚴禁在此檔案或任何程式碼中存放帳號密碼、API 金鑰或個人隱私資料。

## 1. 專案定位與架構
- **名稱**：台股籌碼與分點回測實驗室（TW Chip & Broker Backtest Lab）
- **姊妹主站**：`traderdreamk/tw-stock-screener`（站 #1，負責每日盤後看盤與選股）
- **姊妹戰情室**：`traderdreamk/tw-macro-pulse`（站 #3，負責短線鎖漲動能水溫、資金輪動 RRG 與 VIP 倒貨追蹤）
- **本專案職責**（100% 免費架構：Python + GitHub Actions + GitHub Pages 純靜態網頁）：
  - **軌道 A（8 年期歷史回測 2019–2026、三口徑動態淨值帳本與自營級量化研究）**：自動衝刺回補自 `2019-01-01` 疫情前起算之 8 年（涵蓋 2019、2020 疫情崩盤、2021 爆量、2022 升息空頭～2026，目標約 1,940 交易日；前端與 API 皆動態顯示實際年數 `span_years`）上市櫃日 K、三大法人、融資融券與當沖比，並內建**缺漏／殘缺日自動自癒重抓**與**官方 8 年除權息／減資／變更面額精準還原**；執行 **19 組寫實策略 × 24 桶（含 `catastrophe_sl20` 6 桶）× 8 持有期（`T+1/3/5/10/20/40/60/90`）＝ 3,648 組合**（6 組主站動能 ＋ 8 組籌碼波段 ＋ 2 組零前視 RS 強勢策略：`rs_leader_breakout`、`rs_pullback_inst` ＋ 3 組多因子波段策略：`rs_trust_combo`、`rs_chip_clean`、`chip_squeeze_clean`），同步計算「**100 萬整張**」、「**1,000 萬整張（含單筆 ≤ 3% 日成交額衝擊上限）**」與「**零股等額研究（1 元低消、無高價股偏誤）**」三口徑，全數採**動態淨值等權重（`open_mtm_equity / max_pos`）**，內建流動性過濾（日成交額 ≥ 2,000 萬、股價 ≥ 10 元）、同日名額與 T+0 交割資金凍結、一字跌停延後出場、MTM 全口徑統一指標（CAGR、Sharpe、Sortino、Calmar、MDD、最長水下天數、連敗、曝險、換手率、月度報酬、損益歸因與期末未平倉清單）、IS/OOS 樣本外檢定（`<= 2024-12-31` vs `>= 2025-01-01`）、Benjamini-Hochberg FDR 多重檢定校正分級、多空狀態機歸因、資金胃納量估算、**前 5 大獲利個股集中度（`ex_top5_stats`）與精確 `2×` 滑價完整重跑**、19×19 相關係數矩陣與**靜態／滾動 60 日風險平價（`RP_rolling60`，零前視）**投組配置器、基金級「年 × 月」損益日曆熱力圖、**T+60 長波段 9 組出場變體與風控參數敏感度矩陣**（含無 `+15%` 封頂寬停損 `-15%/-20%`、寬幅移動停利 `-15%/-8%`、`-20%/-10%` 與無封頂固定 `-7%`、Wilder ATR14 動態停損），以及真 90 日 `compact_v51` 多條件 AND 疊加沙盒。
  - **軌道 B（動態 27+ VIP 分點歷史回補、超額 Alpha、產業歸因、衍生品、借券與主站 v7.8 季財報 6 欄日累積）**：**唯讀**同步主站冷備份（含大盤期權衍生品環境與 `stock_meta` 進階欄位）與每週集保（TDCC），並搭配每日單次唯讀 `GET` 讀取主站 `data/stocks.json`（+0 額外請求）同步累積借券與主站 `v7.8` 季財報 6 欄（`finPeriod`/`epsYtd`/`grossMargin`/`opMargin`/`netMargin`/`threeRatesUp`）；新增近月**產業族群籌碼歸因（`sector_attribution`）**，分點 DNA 維持**扣除同期大盤基準之超額 Alpha（`t5_alpha_pct`）與打敗大盤勝率（`beat_market_rate`）**，須同時滿足獨立交易天數 ≥ 30 天與樣本 ≥ 30 筆才解鎖自動評級，並產出雙向生態系唯讀 API `data/api/broker_dna_api.json` 與 `data/api/strategy_scorecard_api.json`。

## 2. 協作與更新防呆規範（GitHub Desktop）
- 使用者透過 Windows 版 GitHub Desktop 更新：Fetch/Pull → Show in Explorer → 貼上覆蓋 → Commit → Push。
- **重要原則**：所有改版 ZIP 壓縮檔**絕不包含 `data/` 資料夾**，避免覆蓋已累積的歷史行情與同步檔案。

## 3. 資料目錄與相容格式（v5.7 向下相容舊版）
- `data/history/YYYY-MM.json.gz`（gzip-9 JSON，相容 12 欄與 16 欄；舊 12 欄與異常日由 `backfill_history.py` 自動排入自癒隊列補齊）
- `data/history/holidays.json`：雙交易所（TWSE＋TPEx）皆回傳 HTTP 200 無交易資料之確認休市日（2019–2021 國定假日於回補時自動寫入）。
- `data/history/failed_dates.json`：凡 API 錯誤、逾時、檔數異常或尚未發布 T86 法人資料一律記錄於此，後續排程自動重試補抓，絕不誤判休市。
- `data/corp_actions.json`：官方 8 年（2019–2026）上市櫃除權息與減資恢復買賣事件（既有最早年份晚於 2019 時自動執行一次全量補齊）。
- `data/archive_sync/daily_cache.json.gz`：主站每日冷備份精簡快取（含 `macro_env` 衍生品環境與 `stock_meta` 進階欄位，舊檔缺欄優雅降級 `null`）。
- `data/archive_sync/broker_history.json.gz`：由 `backfill_brokers.py` 往回追溯的歷史分點買賣超（與 `daily_cache` 合併計算，互不覆蓋）。
- `data/archive_sync/tdcc_cache.json.gz`：主站每週集保（TDCC）精簡快取。
- `data/archive_sync/sbl_history.json.gz`：每日單次唯讀 `GET` 主站 `stocks.json` 累積之借券 4 欄 ＋ 主站 `v7.8` 季財報 6 欄（`finPeriod`/`epsYtd`/`grossMargin`/`opMargin`/`netMargin`/`threeRatesUp`）日快照（舊 5 欄向下相容，缺欄降級 `null`）。
- `data/results/summary_index.json`（輕量首頁索引，含 `catastrophe_sl20` 6 桶、`span_years`、`high_top5_reliance` 與 `data_health.target_days=1940`；`< 2.0 MB` raw / `< 300 KB` gzip，`wf_verdict` 與緊湊 `yearly_stats` 移入明細檔）、`data/results/details/<strategy_id>.json`（19 支深度體檢按需懶載入，含 `ex_top5_stats`、`wf_verdict`、`yearly_stats` 與 9 組 T+60 `risk_sensitivity` 含 `catastrophe_sl15`／`catastrophe_sl20` 與精確 `2×` 滑價重跑）、`data/results/portfolio.json`（19×19 相關係數矩陣、年化波動率與三口徑日報酬序列）。舊巨型 `summary.json` 由 CI 於 `summary_index.json` 成功生成且非空後透過 `git rm --ignore-unmatch data/results/summary.json data/summary.json` 清除（前端保留 fallback 防護）。
- `data/results/sandbox_pool.json`：真 90 個交易日緊湊字典編碼股池（`compact_v51` 含策略位元遮罩 `sm`、RS 評級 `rs` 與 `date_regimes`，向下相容 `compact_v44`）。
- `data/results/track_b.json`：軌道 B 動態分點 DNA（含 `t5_win_rate`、超額 Alpha 與打敗大盤勝率）、近月產業族群籌碼歸因（`sector_attribution`）、`financial_snapshot` 季財報覆蓋度、衍生品近 20 日趨勢、借券累積進度、集保、事件研究與 ETF 折溢價。
- `data/api/strategy_scorecard_api.json` & `data/api/broker_dna_api.json`（另同步寫一份相容 `data/results/broker_dna_api.json`）：兩支 `< 50 KB` 唯讀生態系 API（`strategy_scorecard_api` 涵蓋全部 19 組策略，保留 `benchmark_5y_pct` 向下相容並新增 `span_years`／`benchmark_total_pct` 以及 `best_verified` 之 `exact_2x_positive`／`exact_2x_cagr`／`top5_pnl_share_pct`／`high_top5_reliance`；`broker_dna_api` 含 `t5_win_rate`、`t5_avg_ret`、`t5_alpha_pct`、`beat_market_rate`、`style_tag`），供姊妹主站直接 `fetch`。

## 4. 三大自動化排程、單元測試與共用防衝突鎖（`tw-lab-data-lock`）
- 三支工作流程皆在跑回測／同步前自動執行 `py_compile`、`python -m unittest discover -s tests -v`、`node --check assets/app.js` 與 `node tests/test_frontend.mjs`，確保永不回歸；推送皆採安全 `git pull --rebase --autostash origin main` 重試（不強制 `-X ours`）。
- `backfill.yml`（軌道 A 8 年 2019–2026 衝刺回補、自癒與上櫃當沖補丁）：每 3 小時自動補 20 個交易日（`--start-date 2019-01-01 --max-minutes 18`，優先修補歷史殘缺日與跨日上櫃價格突變日，再往前補滿 **2019–2026 共 8 年長週期**），並於主回補完成後自動執行 `--patch-tpex-dt --max-minutes 12` 輕量補齊上櫃當沖明細，以及自動檢查 `data/corp_actions.json` 最早年份（晚於 2019 自動全量補齊一次，之後切回 `--incremental`）；補滿且無殘缺日自動煞車；推送納入 `data/api/` 並於 `summary_index.json` 非空後清理舊 `summary.json`。
- `backfill_brokers.yml`（軌道 B 分點歷史回補）：每 4 小時自動往回補 3 個交易日的全名單 VIP 分點（27 家），內建三組 MoneyDJ 券商鏡像（富邦 → 國泰 → JustData）自動切換，目標近 **45 個交易日**；補滿自動煞車。
- `daily_lab.yml`（每日盤後同步）：週一至五台灣時間 22:00（UTC 14:00，於姊妹主站 21:30 借券與冷備份推送後執行）自動收今日完整 16 欄行情（當日抓取截止門檻 21:00，避免盤後尚未公布 T86 時寫入殘缺資料）→ 增量更新除權息／減資（`--start-year 2019 --incremental`，缺 2019–2021 自動全量補齊）→ 同步主站冷備份、集保、借券與 `v7.8` 季財報日快照 → 重跑全套 v5.7 三口徑 19 策略回測與 `data/api/*.json`。

## 5. 金融專業防踩坑與寫實回測規範（v3.9 機構級三口徑動態淨值）
- **三口徑動態淨值資金帳本（`cur_open_equity / max_pos`，零未來函數）**：
  - **100 萬整張（`whole_lot`）**：訊號日隔天開盤價（T+1 Open）進場，最多同時持有 5 檔，嚴格整張（1,000 股）且受可用現金與「單筆 ≤ 當日全市場成交額 3%」約束；買不起即跳過並計入 `skipped_unaffordable`，絕不超買。
  - **1,000 萬整張（`whole_lot_10m`）**：高資金實戰口徑，解鎖 >200 元高價股，並強制執行「單筆下單金額 ≤ 當日市場成交額 3%」市場衝擊上限（記錄 `impact_capped`），防止大資金無限制打入中小型股造成虛假流動性。
  - **零股等額研究（`research_equal`）**：允許零股（最低 1 股）、套用台股盤中零股低消 `1 元` 與最低單筆金額門檻 `5,000 元`，消除高價股選擇偏誤與 20 元低消死亡螺旋。
- **同日名額鎖定與 T+0 交割資金凍結（v3.9 修復）**：進場當日若觸發盤中停損／停利或 `T+1` 收盤出場，該筆交易仍佔用當日 1 個名額（`used_slots`），且賣出所得延後至當日進場迴圈結束後才回帳 `cash`，徹底杜絕 `T+1` 同日重複循環資金與幽靈槓桿，並保證 `final_cash >= 0`。
- **出場與一字跌停防護**：觸發停損、停利或到期出場時，若當日一字跌停鎖死（`o == h == l` 且跳空 `<= -9.5%`）則延後至次一可成交交易日出場並統計 `limit_down_delayed`；隔日一字漲停鎖死則跳過進場並計入 `missed_limit_up`。
- **除權息／減資前結算**：持股期間遇未還原隔夜跳空 `<= -10.5%` 時，改以除權息前一日收盤價結算出場（`除權息前結算`），完整計入現金帳本、損益與 `corp_action_settled`。
- **全口徑 MTM 淨值一致與損益歸因**：`total_ret_pct`、`cagr_pct`、`calmar_ratio`、`mdd_pct`、月度報酬與權益曲線一律採「可用現金 ＋ 持倉市值（MTM）」，獨立揭露 `realized_pnl_pct`、`unrealized_pnl_pct`、`open_positions`、`raw_avg_ret_pct` 與 `est_friction_drag_pct`。
- **交易成本**：手續費 `0.1425% × 2.8 折`（整張低消 20 元／零股低消 1 元）、證交稅（現股 `0.3%`、ETF `0.1%`）、單邊滑價 `0.2%`。

## 6. 版本歷程
- **v1.0～v3.6（2026-12-08～09）**：完成 2 年歷史回補、防衝突鎖、4 組主站動能＋8 組籌碼波段共 12 策略、軌道 B 27 家 VIP 分點與集保同步。
- **v3.7（引擎可信度大修版）**：嚴格整張現金帳本、除權息前收盤結算、MTM 全口徑一致、一字跌停延後出場、確認休市與 API 失敗分離、軌道 B 30 天＋30 樣本門檻與單元測試。
- **v3.8（雙口徑校準與資料自癒版）**：修復 TWSE 自營商恆為 0、TPEx 動態欄位、21:00 截止與殘缺日自癒隊列、進場日（T+1）盤中風控、雙口徑與損益歸因、軌道 B 三鏡像備援。
- **v3.9（機構級三口徑動態淨值與零漏水風控版）**：
  1. 修復 `T+1` 進場迴圈同日重複回收資金／突破 5 檔名額上限的幽靈槓桿 Bug（實作 `used_slots` 名額鎖與 `defer_cash` 同日交割凍結）。
  2. 修復零股研究模式套用 20 元整張低消導致的死亡螺旋與負現金 Bug（改用台股盤中零股 1 元低消＋5,000 元最低下單門檻）。
  3. 資金管理升級為**動態淨值等權重（`cur_open_equity / max_pos`，零未來函數）**，並新增「**1,000 萬整張（含單筆 ≤ 3% 日成交額衝擊上限）**」形成三口徑全站同步對照（含多策略混搭與相關性矩陣）。
  4. 前端成本滑桿加註線性估算揭露，單元測試擴充至 14 項全數通過，並通過 144 組線上真實歷史資料零負現金、零 MTM 誤差壓力測試。
- **v3.9.1（效能瘦身與例行維護修補版）**：`summary.json` 走勢圖精簡為共享日期／基準＋二元陣列並移除縮排空白（體積瘦身超過 80%）、修復自訂沙盒截斷前未按日期排序導致只留高代號股之問題、內建 2025～2026 台灣官方休市日清單自動將誤卡在 `failed_dates.json` 的國定假日移入 `holidays.json`，單元測試擴充至 16 項全數通過。
- **v4.0（機構級 5 年跨多空週期、移動停利與量化診斷旗艦版）**：(1) 歷史回補目標由 2 年擴充至 **5 年（1,825 日曆天、約 1,220 交易日，涵蓋 2022 升息空頭與 2023～2026 多頭震盪）**並內建 2022～2026 完整台灣休市日清單；(2) 新增 **`T+20` 完整月波段週期**與「**移動停利（初始保護 -8%、自波段高點回落 -10% 出場、無 +15% 獲利上限）**」三口徑一鍵對照；(3) 新增機構量化診斷列（**t 檢定顯著性、年化 Alpha / Beta / 資訊比率 IR、出場原因結構拆解**）；(4) 修復降採樣走勢圖共享 `chart_dates` 1-to-1 對齊；(5) 軌道 B 分點 DNA 分級於修正盤細分「抗跌穩健分點」與「追高風險分點」；單元測試擴充至 20 項全數通過。
- **v4.1（2026-12-14）**：**交易之路 7-10-5 實戰整合版**
  - **新增「7-10-5 發動日」第三種出場／進場模式**（`exit_mode="r7105"`，三資金口徑全站同步）：發動當日（T 日）非一字鎖確認切入 → 次日開盤先賣 50% 落袋 → 剩餘部位採「+10% 停利／高點回落 -5% 移動停利／收盤破 5 日線或前日低點次日開盤出／硬停損 -7%」，前端強制顯示「盤中鎖板成功理論上限（不含盤中假突破 -2% 試錯耗損）」揭露橫幅。
  - **新增 2 支「交易之路」策略（全站升級為 14 組：6 動能 ＋ 8 波段）**：`放量長紅破5MA`（5/10/20 多頭排列＋放量長紅）與 `健康換手突破`（三大法人買超＋當沖比 ≤ 45% 濾除過熱踩踏）。
  - **升級大盤「100% 空手避險濾網」**：除傳統均線空頭外，新增全市場等權單日重挫 ≥ 2.5% 或 5 日急跌 ≥ 5% 伴隨量縮抽離（< 20 日均量 75%）即時觸發空手保護。
  - **軌道 B 新增「鎖漲停隔日：波段主力 vs 純隔日沖」三派系對照卡**：自動區分凱基信義／凱基三多／富邦新店＋外資券商鎖漲停 vs 純隔日沖鎖板之隔日跳空、開高倒貨率與 T+3 續航力。
  - 單元測試擴充至 **25 項全數通過**，並通過 507 天真實歷史 **840 組**實盤壓力測試（0 負現金）。
- **v4.1.1（2026-12-16）**：**重度檢修與全站邏輯校準版**
  - **修復軌道 B「鎖漲停分點對照卡」樣本歸零 Bug**：`sync_archive.py` 改為相容線上實際分點 JSON 的單數 `buy` 欄位與 `extract_item()` 解析，並自動套用權威 VIP 分點角色表（`build_authoritative_roles()`）。
  - **修復 5 年歷史回補卡在 2 年（509 天）設定 Bug**：`.github/workflows/backfill.yml` 正式放寬為 `--lookback-days 1825`、`--max-days 22`；同步將 `backfill_history.py` 預設回溯改為 1,825 天，並為三大 workflow 之 `actions/checkout@v4` 補齊 `ref: main` 與 `v4.1.1 / 14 策略` 標籤。
  - **補齊減資換股「向上跳空 ≥ +10.5%」除權息結算防護**：`is_corp_action_gap()` 升級為雙向 `|gap_pct| >= 10.5%`，封堵減資換股造成之虛假暴利漏洞。
  - **全站打通「空手避險濾網」至移動停利與 7-10-5 模式**：後端補齊 18 組完整輸出（14 策略 × 3 資金口徑 × 3 出場模式 × 2 濾網狀態 × 5 持有週期＝**1,260 組**），前端勾選空手濾網於所有模式皆即時生效。
  - **修正前端模式動態文案**：深檢頁權益曲線副標、交易明細進場日欄名（`進場日 (T日確認)` vs `進場日 (T+1開)`）與筆數標題隨資金／出場模式動態切換。
  - 單元測試擴充至 **28 項全數通過**，並通過 507 天真實歷史 **1,260 組**實盤壓力測試（0 負現金，`summary.json` 11.98 MB）。
- **v4.1.2（2026-12-16）**：**回補防超時與斷點安全存檔熱修版**
  - **修復 5 年歷史回補連續超時遭取消（`cancelled`）導致天數卡住 Bug**：線上檢查發現 `backfill.yml` 每次執行皆於第 30 分鐘觸發 GitHub Actions `timeout-minutes: 30` 遭強制中止（因 2024 舊日期上櫃 TPEx API 偶發逾時重試，單日耗時可逾 100 秒），導致已抓完的進度全數來不及 `git commit & push` 而白跑。
  - **新增硬性時間預算（`--max-minutes 18`）與連續異常熔斷機制**：`backfill_history.py` 執行達 18 分鐘或連續 5 日失敗即主動安全收尾存檔，保證留足時間跑完回測並提交推送，絕不再發生白跑丟失進度。
  - **優化網路重試與排程超時上限**：將重試退避由 `[10, 30, 60]` 秒（逾時 25 秒）收斂為 `[4, 12]` 秒（逾時 18 秒）、禮貌間隔由 `2.4~4.2` 秒微調為 `1.4~2.4` 秒；`backfill.yml` 上限由 30 分鐘調升至 **45 分鐘**，`daily_lab.yml` 由 25 分鐘調升至 **35 分鐘**。
  - 單元測試擴充至 **29 項全數通過**。
- **v4.2（2026-12-18）**：**7-10-5 實戰防失真校準版（固定本金單利＋鎖板成功率試算）**
  - **修復 `7-10-5` 模式複利滾雪球失真（如漲停策略滾出 +7,999% 並單筆狂買 573 張小型股）**：`r7105` 模式單檔預算升級為**固定基準本金上限（`min(cur_eq_now, initial_capital) / max_pos`）**，獲利落袋不無限放大單筆部位，虧損仍隨淨值縮倉保護本金。
  - **新增「含鎖板偏差」警示標章與「盤中鎖板成功率」即時壓力測試滑桿**：為兩支收盤鎖漲停策略（`底部放量首根漲停`、`高人氣鎖漲停`）標註 `limit_up_hindsight`；深檢頁於 `7-10-5` 模式下自動顯示盤中鎖板成功率滑桿（30%～100%、預設 65%，失敗假突破以 `-2%` 停損＋摩擦成本計），即時算出「含試錯實戰預期均報酬」與「損益兩平所需鎖板成功率」。
  - 單元測試擴充至 **31 項全數通過**。
- **v4.3（2026-12-23）**：**數據真相止血＋4 倍加速＋前端測試護欄＋5 年逐年成績單**
  - **補齊前端零依賴測試護欄（`tests/test_frontend.mjs`，16 項）與 CI 檢查**：覆蓋 HTML 無重複 ID、`getElementById()` 完整性、隱私與紅線稽核、版本同步、滑桿效能防呆與核心計算測試；3 支 `.github/workflows/*.yml` 皆補上 `actions/setup-node@v4`、`py_compile`、`node --check assets/app.js` 與 `node tests/test_frontend.mjs`。
  - **P0-1 封堵上櫃時空穿越毒資料**：移除失效的 `stk_quote_result.php` fallback；所有 TWSE/TPEx 抓取強制比對回傳日期 `resp_date == dt`；擴充 `is_day_incomplete()` 納入上櫃檔數／法人／融資檢核，並新增 `detect_cross_day_tpex_anomalies()` 跨日上櫃價格突變偵測（精準攔截 23 天污染日＋8 天籌碼歸零日，零誤判夾層正常日）；`run_backtest.py` 補上 `abs(pct) > 10.5` 訊號防呆與同日重複代號去重（量較大者優先，平手保留 TWSE）。
  - **P0-4 修復上櫃當沖全歸零與輕量單欄補丁**：`fetch_tpex_daytrade()` 改採 `POST https://www.tpex.org.tw/www/zh-tw/intraday/stat`（`type=Daily`、核對日期、動態讀取 `tables[1]` 個股明細 ÷1000 轉張）；新增 `--patch-tpex-dt` 每日僅打 1 支 API 補寫第 15/16 欄（不動 TWSE 與其他欄位），並串接至 `backfill.yml` 自動補滿後煞車。
  - **P0-2 消除大盤基準與多空環境前視偏差**：`build_market_regime_and_benchmark()` 改採前一日成交量 `>= 300` 張且排除 `00*` ETF，還原真實 5 年基準與 2022 空頭環境。
  - **P0-3 清除 ETF 污染與輕微前視**：全 14 組策略統一排除 `00*` ETF；8 組籌碼波段策略排序分數改採「法人買超金額（張數 × 收盤價）」；`T+1` 開盤進場的 3% 成交額上限改用前一日成交額。
  - **P1-2 運算加速 ＋ 2022～2026 逐年多空成績單 ＋ 前端與軌道 B 修補**：`main()` 頂層一次性 `precompute_ma5_table()` 消除 `r7105` 420 次重複計算；新增 `yearly_stats`（排除不足 20 日的零星年份如 2021-12）並於深檢頁顯示 RWD 逐年對照表；修復混搭室單策略平均 MDD 固定對照 `fixed` 無濾網 `T+5`、未平倉零股顯示 `XXX股`、散佈圖套用 `rankGroupFilter`、熱力圖固定基準提示、鎖板成功率滑桿僅限 `limit_up_hindsight` 策略顯示且滑桿拖曳改呼 `renderDeepCostAndTrades()` 不重建 Chart.js、8 張風控卡 `lg:grid-cols-4`、沙盒空輸入防呆、同步更新 `assets/demo_bundle.js`；修復 `sync_archive.py` `SWING_KEY_BRANCHES` 相容有無連字號與鎖漲停 `c0 >= h0 * 0.995`／`< 0.105` 防呆。
  - 自動化測試擴充至 **Python 44 項 ＋ 前端 16 項全數通過**。
- **v4.4（2026-12-23）**：**官方 5 年除權息減資精準還原＋首頁瘦身 94%＋r7105 同倉合併統計＋真 90 天沙盒**
  - **官方 5 年除權息與減資精準還原（`scripts/fetch_corp_actions.py`）**：逐年抓取 TWSE `TWT49U`、TPEx `exDailyQ`、TWSE `TWTAUU` 與 TPEx `revivt` 4 支免費官方 API，統一民國／西元日期輸出 `data/corp_actions.json`（支援 `--incremental` 增量合併與網路失敗保護）。回測引擎遇除權息日自動入帳現金股利、調整配股股數與還原成本基準（`adj_entry_px` / `peak_px`），消除除息跳空誤觸 `-7%` 假停損；遇減資恢復買賣日（含停牌期間 `prev_bar` 為 `None`）依官方 `exchange_ratio` 與退還現金精準銜接；保留 `±10.5%` 雙向跳空作為未收錄公司行動最後安全網。
  - **首頁瘦身 94% 與按需懶載入**：將原 14.06 MB 單一 `summary.json` 拆分為 `summary_index.json`（首頁輕量索引）、`details/<strategy_id>.json`（14 支深度體檢按需載入＋記憶體 `Map` 快取）、`portfolio.json`（混搭室專用），停止產出舊 `summary.json` 並於前端保留 404 fallback 與離線 `demo_bundle.js` 相容。
  - **`r7105` 同倉分批合併統計**：每次進場賦予唯一 `position_id`，次日開盤賣半與剩餘尾倉合併計算為 **1 筆部位層級交易**（附精簡 `legs` 摘要），徹底修正交易筆數、勝率、`t_stat` 與 `yearly_stats` 膨脹；深度體檢交易明細完整渲染兩腿出場明細。
  - **真 90 天緊湊沙盒池**：移除 `[-6000:]` 固定筆數截斷，以字典編碼完整保留近 90 個交易日全策略訊號與高流動性候選股，頂層揭露 `date_range`、`trading_days` 與 `total_signals` 並同步顯示於前端。
  - 自動化測試擴充至 **Python 50 項 ＋ 前端 21 項全數通過**。
- **v5.0（2026-12-23）**：**法人自營交易室級量化研究站（RS Rating＋自營風控矩陣＋FDR＋Risk Parity＋軌道 B 超額 Alpha＋雙向 API）**
  - **模組一（原生 5 年零前視 `RS Rating` 評級引擎與 2 組強勢新策略，14 → 16 組）**：`precompute_rs_rating_table()` 排除 `00*` ETF，依除權息／減資還原（及異常跳空防呆）計算 `0.6 * r20 + 0.4 * r60` 當日橫截面百分位映射整數 `1~99`；新增 `rs_leader_breakout`（RS 90+ 領漲創高）與 `rs_pullback_inst`（RS 85+ 強勢回檔承接），共 **1,440 組合**（16 × 3 × 5 × 2 × 3）。
  - **模組二（自營級風控矩陣、OOS、Benjamini-Hochberg FDR、胃納量與滑價壓力測試）**：新增 `sharpe`（Rf=1.5%）、`sortino`、`calmar`、`profit_factor`、`expectancy_pct`、`max_underwater_days`、`max_consecutive_losses`、`exposure_pct`、`annual_turnover`、`regime_stats`（`bull`/`sideways`/`bear` 筆數／勝率／均報酬／損益貢獻 %）、IS（`<= 2024-12-31`）vs OOS（`>= 2025-01-01`）衰退比檢定、跨同模式／同口徑全策略 × 持有期之 BH FDR 校正分級（`robust`/`pass`/`borderline`/`noise`）、5 日均成交額中位數 × 2% 單筆胃納量上限，以及 `1.0x`/`1.5x`/`2.0x` 滑價壓力測試。
  - **模組三（16×16 相關係數熱力圖＋Risk Parity 投組配置器）**：`portfolio.json` 新增 `correlation_matrix`、`annual_vol`（含三口徑 `*_by_mode`）；前端多策略混搭室升級 16×16 相關熱力圖（低相關 `< 0.30` 藍標）與三種一鍵機構配置：**等權重**、**風險平價（Inverse-Volatility）**、**低相關性精選包（`< 0.35` 且夏普最高之 3～5 組）**，同步顯示組合 Sharpe、Calmar、最長水下天數與相較單一策略平均 MDD 降幅。
  - **模組四（軌道 B 法人升級）**：分點 DNA 新增扣除同期大盤等權基準之 `t5_alpha_pct`／`alpha_pct` 與 `beat_market_rate`（前端支援「T+5 超額 Alpha / 絕對報酬 / 樣本數」排序切換）；保留主站冷備份 `macro_env`（`taiex`/`otc`/`txForeignOiNet`/`mtxRetailRatio`/`tmfRetailRatio`/`top10SpecNearNet`）與 `stock_meta`（`sector`/`revYoy`/`big400Pct`/`big1000Pct`/`vipCnt`/`vipNet`），舊檔缺欄優雅降級 `null`；新增每日單次唯讀 `GET` 讀取主站 `data/stocks.json` 累積借券快照（`sbl_history.json.gz`）。
  - **模組五（雙向生態系輕量 API＋舊 `summary.json` 清理）**：產出 `data/api/strategy_scorecard_api.json` 與 `data/api/broker_dna_api.json`（各 `< 50 KB`）供姊妹主站直接 `fetch`；更新 `daily_lab.yml` 與 `backfill.yml` 納入 `data/api/` 並於 `summary_index.json` 非空後執行 `git rm --ignore-unmatch data/results/summary.json data/summary.json`。
  - 自動化測試擴充至 **Python 56 項 ＋ 前端 26 項全數通過**。
- **v5.0.1（2026-12-23）**：**法人自營交易室級終極深度檢修＋跨站 API 定案版**
  - **P0-1 誠實揭露 `r7105` 盤後籌碼前視偏差**：全面覆核 1,440 組合中 75 組 `robust` 策略（60 組鎖漲停後見之明＋15 組 `rs_leader_breakout` 於 `r7105_filtered`），實證 `rs_leader_breakout` 於 `r7105` 之超額報酬源自 13:30 收盤進場卻使用 15:00+ 才公布之法人與當沖篩選（移除盤後前視或改用 T-1 滯後即回歸 `noise`）；全 16 策略補上 `uses_post_close_data` 欄位、`r7105` 結果補上 `post_close_lookahead` 標記，前端排行表與深檢頁同步顯示琥珀色「含盤後籌碼前視」警章與說明。
  - **P0-2 跨站生態系 API 定案對齊（`tw-stock-screener` v7.6）**：`strategy_scorecard_api.json` 新增頂層 `current_regime`（`bull`/`sideways`/`bear`）、`current_regime_zh` 與 `benchmark_5y_pct`，每組策略新增 `strict_baseline`（`whole_lot/fixed/T+5`）、`best_verified`（嚴格排除 `r7105` 盤後籌碼前視且樣本足之最佳實戰組合）與 `current_regime_fit`（`favorable`/`neutral`/`avoid`，鎖漲停策略自動降回無偏差基準判定）；`broker_dna_api.json` 與 `track_b.json` 補齊 `t5_win_rate`，並驗證 27 家分點名稱與主站 VIP 設定 100% 一致；兩支 API 皆維持 `< 50 KB`。
  - **P1 量化數學、排程效率與前端邊界修補**：(1) 修正 `r7105` 固定本金單利模式之 `slippage_stress` 幾何複利失真（誤差由 13.9pp 收斂至 < 1.5pp），並改用未四捨五入 `raw_t_stat` 計算 `p_value`；(2) `precompute_signals_and_sandbox` 之 MA 與 20 日高低點納入官方除權息／減資前向還原，封堵減資後 20 日假創高訊號；(3) `backfill.yml` 補上 `fetch_corp_actions.py --incremental` 避免每 3 小時重複全量重抓 5 年 20 支 API，並補上 `strategy_scorecard_api.json` 缺失觸發防護；(4) 前端 16×16 相關性熱力圖首欄新增手機橫向捲動固定（`sticky left-0`），補強 Risk Parity／Low-Corr／`calcPortfolioStats` 對 `0`/`NaN`/`Infinity`／全負夏普／缺欄矩陣之防呆與負夏普揭露條，並強化 XSS 與 CSV 引號轉義。
  - 自動化測試擴充至 **Python 61 項 ＋ 前端 31 項全數通過**。
- **v5.1（2026-12-23）**：**多因子零前視波段策略＋ATR 動態停損敏感度＋基金級月報酬熱力圖＋軌道 B 產業歸因與 v7.8 財報承接**
  - **模組一（2 組多因子交集零前視波段策略，16 → 18 組／1,620 組合 ＋ 90 天沙盒多條件疊加）**：新增對標姊妹主站 `v7.8` 複選邏輯之 `rs_trust_combo`（RS 85+ 投信連買共振）與 `rs_chip_clean`（RS 85+ 乾淨籌碼動能），皆標記 `limit_up_hindsight: false`、`uses_post_close_data: true`，嚴格隔離 `r7105` 盤後籌碼前視於 `best_verified` 外；`portfolio.json` 擴充為 **18×18** 策略相關性矩陣與年化波動率；90 天沙盒升級 `compact_v51`（含策略位元遮罩 `sm`、`rs` 與 `date_regimes`），前端支援多選策略、非空頭環境、RS 與價量／籌碼門檻 AND 疊加篩選。
  - **模組二（基金級「年 × 月」日曆熱力圖 ＋ ATR 動態停損風控敏感度矩陣）**：深度體檢頁將 `monthly_returns` 升級為標準自營基金「年份 × 1～12 月＋年度總計（幾何連乘）」紅漲綠跌熱力圖表格（手機版 `sticky left-0`、空月 `—`）；後端新增零前視 Wilder `atr14`（官方除權息／減資前向還原與 `±10.5%` 跳空安全網），為全 18 組策略以 `whole_lot`、`T+20`、T+1 開盤為基準輸出 6 組風控敏感度對照（`-5%`、`-7%`、`-10%`、`移動停利 -10%`、`ATR 2.0× 動態停損`、`ATR 2.5× 動態移動停損`）至 `details/<sid>.json`（不膨脹 `summary_index.json`），並於深度體檢標示最佳抗回撤與最高夏普設定。
  - **模組三（軌道 B 產業歸因 ＋ 零成本承接主站 `v7.8` 季財報 6 欄）**：維持每日單次唯讀 `GET` 主站 `stocks.json`（+0 額外請求）同步擷取 `finPeriod`/`epsYtd`/`grossMargin`/`opMargin`/`netMargin`/`threeRatesUp` 至 `sbl_history.json.gz`（舊檔缺欄優雅降級 `null`），並於 `track_b.json` 輸出 `financial_snapshot` 覆蓋摘要；新增近月（22 交易日）`sector_attribution` 產業族群籌碼歸因（事件數、T+5 平均報酬、勝率、超額 Alpha 與 `< 10` 筆小樣本警示），同步呈現於前端軌道 B 介面。
  - **模組四（跨站生態系 API 向下相容與版本同步）**：`strategy_scorecard_api.json` 自動涵蓋全部 18 組策略並維持 `< 50 KB`（100% 向下相容主站 `v7.8`），版本同步至 `v5.1`。
  - 自動化測試擴充至 **Python 66 項 ＋ 前端 36 項全數通過**。
- **v5.2（2026-12-23）**：**2019 疫情前起算・8 年無倖存偏差長週期升級**
  - **Phase 1 唯讀官方 API 探勘 100% 通過**：實測 `2019-01-02`、`2020-03-19`（疫情崩盤日）、`2021-05-12`（疫情警戒爆量日）共 8 支行情／籌碼端點（HTTP 200、`resp_date == dt` 全符合、合成 1,798／1,921／1,955 檔且 `is_day_incomplete=False`），以及 2019–2021 共 4 支除權息減資端點（合計 5,578 筆）與 4 個代表國定假日（TWSE／TPEx 雙空正確判 `holiday`），鎖定起始日 **`2019-01-01`**。
  - **回補引擎與排程擴展至 8 年（`scripts/backfill_history.py` & `.github/workflows/backfill.yml`）**：新增 `--start-date YYYY-MM-DD`（保留 `--lookback-days`／`--days` 向下相容），`backfill.yml` 預設改為 `--start-date 2019-01-01 --max-minutes 18`（搭配 `--patch-tpex-dt --max-minutes 12`，總耗時安全低於 45 分鐘）；`fetch_tpex_quotes_with_status()` 升級動態欄位對齊，同時相容 2019–2020（17 欄）與 2021+（19 欄）格式。
  - **官方除權息／減資擴展至 2019–2026（`scripts/fetch_corp_actions.py`）**：預設起始年改為 `DEFAULT_START_YEAR = 2019`，新增 `determine_fetch_years()` 於既有最早年份晚於 2019 時自動執行一次全量補齊，補齊後自動切回 `--incremental`；`backfill.yml` 新增 `corp_check` 步驟自動切換模式。
  - **動態年數支援與跨站 API 向下相容（`scripts/run_backtest.py`、`index.html`、`assets/app.js`、`assets/demo_bundle.js`）**：`ENGINE_VERSION = "5.2"`、`target_days = 1940`（保留 `five_year_target = 1220`）；`strategy_scorecard_api.json` 保留 `benchmark_5y_pct`（100% 向下相容主站 `v7.8`）並新增 `span_years` 與 `benchmark_total_pct`；前端移除硬寫死「5 年／2022–2026」文案，改為中性「歷史多年度」靜態預設並依 `date_range` 動態切換（如「5 年（2021–2026）」→ 補滿後自動變「8 年（2019–2026）」），逐年表新增手機版 `sticky left-0` 固定年度欄。
  - 自動化測試擴充至 **Python 71 項 ＋ 前端 40 項全數通過**。
- **v5.3（2026-12-25）**：**長波段 `T+40/60/90` 解鎖＋無封頂寬幅移動停利＋去飆股穩健度 `ex_top5`＋精確 `2×` 滑價重跑＋零前視滾動 60 日風險平價（`RP_rolling60`）**
  - **模組一（長波段週期擴充 ＋ 第 19 組候選策略 ＋ 7 組 `T+60` 風控矩陣）**：支援 `T+40 / T+60 / T+90`（共 8 持有期、2,736 組合，前端持有期膠囊支援手機橫向捲動）；新增 `chip_squeeze_clean`（籌碼集中純淨版，群組：`多因子波段`，額外加 `dt_ratio < 35%`，缺失放行，明確加註「2021–2026 研究候選變體，待 8 年補滿後複驗 FDR」）；`risk_sensitivity` 基準切換為 `whole_lot`、`T+60`、`avoid_bear=True`、T+1 開盤，擴充至 7 組（含無 `+15%` 封頂寬幅移動停利 `-15%/-8%`、`-20%/-10%` 與無封頂固定 `-7%`）；`portfolio.json` 升級為 **19×19** 相關性矩陣。
  - **模組二（`ex_top5` 去飆股穩健度 ＋ 精確 `2×` 滑價完整重跑）**：`details/<sid>.json` 各組合與 `strategy_scorecard_api.json` 之 `best_verified` 新增 `top5_pnl_share_pct`（淨損益 `<= 0` 時回傳 `null`）、`ex_top5_realized_pnl`、`high_top5_reliance`（`>= 90%` 前端亮琥珀警示「高度仰賴少數飆股」）；`risk_sensitivity` 全部 7 組與 `strategy_scorecard_api.json` 之 `best_verified` 改採實際 `slippage × 2` 完整重跑模擬（輸出 `exact_2x_cagr`／`exact_2x_positive`，消除 `whole_lot` 路徑依賴失真）。
  - **模組三（零前視 `RP_rolling60`）**：混搭室新增 `滾動 60 日風險平價（RP_rolling60，零前視）`，交易日 `t` 僅使用 `t-60..t-1` 已實現日報酬標準差倒數正規化配權（前 60 日等權熱身），UI 顯示相對等權重之 MDD 降幅與 Sharpe 比較。
  - **模組四（索引瘦身、API 向下相容、平行加速與測試擴充）**：`wf_verdict` 與緊湊 `yearly_stats` 移入 `details/<sid>.json`，`INDEX_KPI_KEYS` 精簡維持 `summary_index.json` `< 2.0 MB` raw / `< 300 KB` gzip；`strategy_scorecard_api.json` 維持 `< 50 KB`（100% 向下相容主站 `v7.8`）；`run_backtest.py` 支援 POSIX `fork` 多進程 `--workers` 加速；版本同步至 `v5.3`。
  - 自動化測試擴充至 **Python 76 項 ＋ 前端 44 項全數通過**。
- **v5.4（2026-12-26）**：**三站生態系合體升級（純前端改動，不動 `data/` 與 `scripts/` 回測邏輯）**
  - **統一生態鏈 3 站切換列**：頂部導覽列升級為與 `tw-macro-pulse` 一致之雙主題、手機可橫向滑動膠囊列（`📡 盤後選股`、`🧪 回測實驗室` 高亮、`🌡️ 動能水溫與輪動`），嚴格禁止連向 GitHub Repo 或 Actions 後台。
  - **非同步唯讀短線動能水溫膠囊**：主回測資料載入完成後背景讀取 `tw-macro-pulse` 公開 `market_pulse_api.json`（`5000ms` `AbortController` 逾時、`normalizeMarketPulseApi()` 嚴格正規化、`escHtml()` XSS 防護、失敗／逾時／離線靜默隱藏），於首頁狀態列插入可點擊膠囊顯示 `🌡️ 動能水溫 XX.X · 階段標籤`（`bear_override === true` 加註 `空頭反彈`），支援滑過／點擊展開 `鎖板率 / 昨漲停均報 / 主線模式`，方便對照中長線多空狀態機與短線鎖漲情緒週期。
  - **治理紅線與測試同步**：更新 `AGENTS.md` 允許生態系姊妹站連結（`tw-stock-screener`、`tw-macro-pulse`），保留 `tw_lab_theme` 鍵名與 `0 元/月` 純靜態架構；版本字串同步至 `v5.4`（`scripts/` 僅單行更新 `ENGINE_VERSION` 以通過版本同步檢查，零邏輯改動）。
  - 自動化測試擴充至 **Python 76 項 ＋ 前端 49 項全數通過**。
- **v5.5（2026-12-26）**：**四站生態鏈合體（純前端微升級）**
  - **統一生態鏈 4 站切換列**：新增第 4 站 `📊 白話基本面`（`tw-fundamental-lab`），同步升級唯讀 `market_pulse_api.json` v2.0 膠囊（維持率、`high_board_nuke` 高標核按鈕、純 14 家隔日沖留倉）並於軌道 B 唯讀附掛 `fundamental_api.json` v2.0 基本面定性微標籤與直跳連結（`5000ms` 逾時與靜默降級）。
  - 自動化測試擴充至 **Python 76 項 ＋ 前端 54 項全數通過**。
- **v5.6（2026-12-29）**：**變更面額換發新股（`par_value_split`）還原＋跨停牌最後有效價安全網＋2026–2027 休市勘誤同步＋軌道 B 14/5/8 分點切割**
  - **模組一（變更面額換發新股官方端點＋`PAR_VALUE_SPLITS`＋跨停牌安全網）**：`scripts/fetch_corp_actions.py` 新增 TWSE `TWTB8U` 與 TPEx `pvChgRslt` 官方免費端點並內建經交叉驗證之 2019–2026 共 **25 筆** `par_value_split` 基準表（涵蓋 `4763 材料*-KY` 1拆10、`5314 世紀*` 1拆20 等全部 10 上市 + 15 上櫃事件，維持既有 `ex_dividend` `stock_div` 單位不變向下相容 `tw-fundamental-lab` v2.0）；`backfill.yml` 偵測缺 `par_value_split` 自動觸發一次全量補齊。`scripts/run_backtest.py` 之 `apply_corp_actions_to_position()` 與 `_resolve_corp_action_ref()` 完整支援 `par_value_split`，同步前向還原 `RS Rating`、`MA20`、`20日高低點`、`ATR14` 與 `MA5`，並以追蹤 `last_valid_close[code]` 強化跨停牌安全網與 `detect_unrecorded_split_warnings()` 告警。
  - **模組二（2026–2027 台灣官方 36 處休市勘誤同步）**：對齊 `tw-macro-pulse` v2.0 `TW_HOLIDAY_NAMES`，於 `scripts/backfill_history.py` 建立 `OFFICIAL_TW_HOLIDAYS_2026_2027`（2026 18 日 ＋ 2027 18 日）與 `sync_known_holidays()`，明確區分 `2027-02-11`／`2027-02-12`／`2027-02-26` 為正常交易日。
  - **模組三（軌道 B VIP 分點 14/5/8 精細切割）**：`scripts/sync_archive.py` 對齊動能站 v2.0 實證名單，為全部 27 家 VIP 分點（原鍵名 100% 保留）新增 `broker_tier`／`broker_tier_zh`（`pure_daytrade` 14／`hq_hedging` 5／`swing_inst` 8）並於 `track_b.json` 與 `broker_dna_api.json`（`< 50 KB`）輸出頂層 `tier_summary`；前端新增三群組對照卡與無障礙篩選膠囊。
  - **四站生態鏈版本全面同步至 `v5.6`**，自動化測試擴充至 **Python 81 項 ＋ 前端 57 項全數通過**。
- **v5.7（2026-12-29）**：**無 `+15%` 封頂＋寬幅災難停損（`catastrophe_sl20` / `catastrophe_sl15`）實證旗艦版**
  - **回測引擎升級（`scripts/run_backtest.py`）**：新增 `catastrophe_sl20`（`-20%` 災難停損、`take_profit_pct=None`）與 `catastrophe_sl15`（`-15%` 災難停損、`take_profit_pct=None`），維持 `adj_entry_px` 還原、一字漲停跳過與一字跌停延後出場；頂層新增 `catastrophe_sl20` 6 桶（全站擴充為 19 策略 × 24 桶 × 8 持有期＝**3,648 組合**）；`risk_sensitivity` 擴充至 **9 組**出場變體與風控對照（新增 `catastrophe_sl15` 與 `catastrophe_sl20` 並列精確 `2×` 滑價重跑與前 5 股集中度）；`strategy_scorecard_api.json` 與 `broker_dna_api.json` 維持 `< 50 KB` 並 100% 保留既有鍵名。
  - **前端看板升級（`index.html`、`assets/app.js`、`assets/demo_bundle.js`）**：排行總表與深檢頁出場模式切換器新增 `🛡️ 寬停損無封頂 (-20%)`（8 年實證推薦說明條、原生 `<button>`＋`aria-pressed` 與手機換行防溢位）；深檢頁出場變體對照表並列呈現 9 組變體（首欄 sticky、含 `catastrophe_sl15` 與 `catastrophe_sl20` 高亮）；版本全面同步至 `v5.7`。
  - **自動化測試擴充至 Python 85 項 ＋ 前端 60 項全數通過**。
- **v5.8（2026-12-31）**：**雙場景「📑 量化研究備忘錄」Prompt ＋ 同步主站 v8.0 Quiet Luxury 靜奢深淺雙主題（純前端升級）**
  - **永久經典介面備份**：改版前已建立並推送 Git 標籤 `v5.7-classic-ui-backup`；如需還原經典介面可執行 `git checkout v5.7-classic-ui-backup -- index.html assets/app.js`。後端 `scripts/*.py`、`data/` 與排程維持 v5.7 **零修改**。
  - **雙按鈕「量化研究備忘錄」一鍵複製（`index.html`、`assets/app.js`）**：策略深檢頁新增 `#copyStrategyMemoBtn`（純函式 `buildStrategyMemoPrompt`：注入 8 年硬數據、`T+1..T+90`、IS/OOS、`ex_top5`、BH-FDR、逐年報酬、9 組變體、`RP60` 健康度；6 大章節＋3 圖表＋跨 AI 自適應單檔 HTML／PDF 成檔協議）；軌道 B 新增 `#copyBrokerMemoBtn`（純函式 `buildBrokerDnaMemoPrompt`：注入累積天數、14/5/8 三軌摘要、反手率 Top 8、Alpha Top 8；5 大章節＋2 圖表＋跨 AI 成檔協議）；皆具缺欄 `N/A` 容錯、剪貼簿 fallback、焦點復原與 `popover="manual"` 無障礙 Toast。
  - **Quiet Luxury 靜奢雙主題（同步主站 `v8.0`）**：`<head>` 以 `preconnect` 載入 `Inter`、`Noto Sans TC`、`JetBrains Mono`，寫入完全一致之淺色 `:root`（`#F6F5F1`）與暗色 `html.dark`（`#090A0D`）CSS 變數，移除藍紫 `slate-950/900` 底色與厚重漸層，全面收斂為 `10px～12px` 微圓角、1px 細實線、`tabular-nums` 等寬數字，並對齊 Chart.js 三圖表色票（`getQlChartColors()`）。
  - **自動化測試擴充至 Python 85 項 ＋ 前端 65 項全數通過**。
- **v5.8.1（2027-01-02）**：**防雷與生態閉環升級（`daily_lab.yml` 休市閘門＋2027 跨年稽核＋5 站統一導覽列＋PDF 沙盒防呆 Prompt）**
  - **`.github/workflows/daily_lab.yml` 休市日閘門**：新增 `id: holiday_gate`（無外部依賴，直接以 `ast` 讀取 `scripts/backfill_history.py` 之 `OFFICIAL_TW_HOLIDAYS_2026_2027` 36 日），非 `workflow_dispatch` 且命中台灣官方休市日時跳過後續所有步驟，杜絕 2027 連假空跑（如 `2027-01-01` 元旦）；手動觸發照常執行。
  - **2027 跨年邊界稽核（2026→2027 / 民國 115→116）**：完整稽核 `backfill_history.py`、`fetch_corp_actions.py`、`backfill_brokers.py`、`sync_archive.py`、`run_backtest.py` 皆無跨年硬編碼阻礙，民國 116 年日期轉換與 `data/history/2027-01.json.gz` 動態建檔（本專案 16 欄全存於 `history/`，無 `data/extra/` 目錄）皆正常。
  - **5 座研究站統一導覽列與 PDF 沙盒防呆 Prompt**：`index.html` 頂部生態列新增第 5 顆 `🗺️ 產業圖譜`（`tw-industry-atlas`）；`assets/app.js` 量化備忘錄共用交付協議更新為預設 Quiet Luxury 淺色紙本＋深淺切換、原生內嵌 `<svg>` 圖表、偵測受限 `iframe` 沙盒引導轉貼至 `report-pdf.html` 轉存 PDF。
  - **自動化測試擴充至 Python 86 項 ＋ 前端 66 項全數通過**。
