# AGENTS.md — 台股籌碼與分點回測實驗室（tw-backtest-lab）開發紅線與規範

本檔案為所有 AI 代理（Antigravity 等）修改本專案時必須嚴格遵守的最高準則。

## 1. 專案定位與不可違背鐵律
- **零成本純靜態架構**：維持 `100% 免費（$0/月）` 之 Python + GitHub Actions + GitHub Pages 純靜態架構，禁止引入付費 API、後端伺服器或需要帳號金鑰的服務。
- **嚴禁動到 `data/` 資料夾**：任何功能開發、重構或修補 PR 皆**禁止修改、刪除或提交 `data/` 下任何歷史行情或結果檔**，亦禁止提交 `__pycache__/` 或 `.pyc` 暫存檔。
- **誠實量化原則（零造假、零曲線擬合）**：所有回測數據必須 100% 源自真實歷史資料與嚴格會計帳本；若存在日 K 限制（如倖存者偏差、收盤鎖漲停後見之明偏差），必須在前端明顯揭露，絕不美化或隱藏不利指標。
- **台灣股市視覺與隱私規範**：
  - 全站繁體中文（台灣），嚴格遵守台股色票（**紅漲／賺／買超、綠跌／賠／賣超**）。
  - 保留 `index.html` 隱私標籤（`noindex, nofollow, noarchive, nosnippet`、`referrer="no-referrer"`）與 `robots.txt`（`Disallow: /`）。
  - 嚴禁使用原生瀏覽器彈窗 `alert()`、`confirm()`、`prompt()`。
  - 頁面禁止放置連回本專案 GitHub 後台或 Actions 的連結（僅允許連向生態系姊妹站 `tw-stock-screener`、`tw-macro-pulse` 與 `tw-fundamental-lab`）。
  - 保留既有 `localStorage` 鍵名：`tw_lab_theme`。

## 2. 回測引擎核心會計紅線（`scripts/run_backtest.py`）
- **零負現金保證**：所有資金口徑（`whole_lot`、`whole_lot_10m`、`research_equal`）與所有出場模式（`fixed`、`trailing`、`catastrophe_sl20`、`r7105`）任何時刻 `cash >= 0`，禁止超買、禁止同日重複回收資金突破 `max_positions=5` 名額上限。
- **MTM 全口徑一致**：`total_ret_pct`、`cagr_pct`、`calmar_ratio`、`mdd_pct`、月度報酬與權益曲線一律採「可用現金 ＋ 持倉市值（MTM）」，並與期末未平倉清單一致。
- **寫實成交防護**：維持一字漲停跳過進場、一字跌停延後出場、官方 8 年（2019–2026）除權息／減資／**變更面額換發新股（`par_value_split`）**精準還原並保留**跨停牌最後有效收盤價（`last_valid_close`）雙向跳空（`±10.5%`）**前一日收盤結算作為未收錄公司行動安全網（同步輸出疑似未收錄分割股告警）、`whole_lot_10m` 單筆 ≤ 3% 日成交額上限、`research_equal` 零股 1 元低消與 5,000 元最低下單門檻。
- **`r7105` 防失真與前視揭露口徑**：維持固定基準本金上限（`min(cur_eq_now, initial_capital) / max_pos`，獲利落袋不滾雪球、虧損仍縮倉保護）、同倉分批合併統計（`position_id` + `legs` 摘要，修正筆數與 `t_stat` 膨脹）、固定基準本金 `slippage_stress` 計算，並保留兩支鎖漲停策略的 `limit_up_hindsight` 偏差標記與鎖板成功率壓力測試，以及 13 組盤後籌碼策略（`uses_post_close_data=True`）於 `r7105` 下之 `post_close_lookahead=True` 誠實前視揭露。
- **v5.7 策略規模、寬幅災難停損無封頂（`catastrophe_sl20`/`catastrophe_sl15`）、變更面額還原、官方休市勘誤、14/5/8 分點切割與四站生態鏈向下相容**：支援自 **`2019-01-01`** 疫情前起算之 8 年長週期（`target_days=1940`、動態 `span_years`，TPEx `dailyQuotes` 動態相容 17/19 欄，`fetch_corp_actions.py` 納入 TWSE `TWTB8U` 與 TPEx `pvChgRslt` 並內建 25 筆 `PAR_VALUE_SPLITS` 基準表；**`ex_dividend` 之 `stock_div` 單位嚴禁更動**以相容 `tw-fundamental-lab` v2.0）；`backfill_history.py` 同步 `tw-macro-pulse` v2.0 校對之 2026–2027 年全部 36 處官方平日休市勘誤；全站擴充為 **19 組策略 × 24 桶（含 `catastrophe_sl20` 6 桶）× 8 持有期（`T+1/3/5/10/20/40/60/90`）＝ 3,648 組合**（`RS Rating`、`MA20`、20 日高低點、Wilder `ATR14` 與 `MA5` 皆採含 `par_value_split` 之前向還原與跨停牌跳空隔離）；`risk_sensitivity` 維持 `whole_lot`、`T+60`、`avoid_bear=True`、T+1 開盤擴充至 **9 組出場變體與風控對照**（含無 `+15%` 封頂之 `catastrophe_sl15` / `catastrophe_sl20`、實際 `2×` 滑價重跑與 `ex_top5_stats`）；混搭室維持零前視 **`RP_rolling60`**；軌道 B 為全部 27 家 VIP 分點（原鍵名 100% 不變）新增 `broker_tier`／`broker_tier_zh`（`pure_daytrade` 14／`hq_hedging` 5／`swing_inst` 8）與頂層 `tier_summary`；`summary_index.json` 維持 `< 2.0 MB` raw / `< 300 KB` gzip，兩支唯讀生態系 API（`data/api/strategy_scorecard_api.json`、`data/api/broker_dna_api.json`）維持 `< 50 KB` 並 100% 保留既有鍵名向下相容 `tw-stock-screener` v7.11。

## 3. 資料抓取與排程防呆（`scripts/backfill_*.py` & `.github/workflows/*.yml`）
- **嚴格區分休市與失敗**：唯有 TWSE 與 TPEx 皆回傳 HTTP 200 空資料（或列於 `KNOWN_TW_HOLIDAYS` 2022–2027 官方基準）才可寫入 `holidays.json`；任何連線錯誤、逾時或盤後法人尚未公布皆進 `failed_dates.json` 等待重試。
- **防超時安全存檔**：歷史回補必須維持時間預算（`--max-minutes`）與連續異常熔斷機制，確保永遠留足時間完成回測與 `git commit & push`。
- **三支 workflow 必檢事項**：皆須指定 `ref: main`、共用 `concurrency.group: tw-lab-data-lock`（`cancel-in-progress: false`），並在跑回測前執行完整單元測試；`backfill.yml` 偵測缺 `2019–2021` 或 `par_value_split` 時自動執行一次全量補齊；推送一律採 `git pull --rebase --autostash origin main` 重試。

## 4. 改版必跑驗證與同步清單
每次開立 PR 前，必須全部通過並於 PR 說明附上實測輸出：
1. `python3 -m py_compile scripts/*.py tests/*.py`
2. `python3 -m unittest discover -s tests -v`（目前基準 85 項，新功能須同步補齊回歸測試）
3. `node --check assets/app.js`
4. `node tests/test_frontend.mjs`（目前基準 65 項；前端 DOM ID 完整性、無重複 ID、無違規彈窗、無行內 `onclick=`、隱私標籤、四站生態切換連結、跨站 API 正規化／靜默降級／XSS 防護、`catastrophe_sl20` 出場模式與 9 組出場變體表、軌道 B 14/5/8 分層篩選與群組對照卡、`v5.8` Quiet Luxury 雙主題 CSS 變數與雙場景量化備忘錄 Prompt 生成器、懶載入與核心計算測試）
5. 同步更新版本號至：`index.html`、`assets/app.js`、`assets/demo_bundle.js`、`scripts/run_backtest.py`、`scripts/sync_archive.py`、`scripts/fetch_corp_actions.py`、`scripts/backfill_history.py`、3 支 `.github/workflows/*.yml` 與 `PROJECT_MEMORY.md`（**純前端改版如 `v5.8` 不更動 Python 腳本、`data/` 與排程，經典舊版 UI 永久備份於標籤 `v5.7-classic-ui-backup`**）。
