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
  - 頁面禁止放置連回本專案 GitHub 後台或 Actions 的連結（僅允許連向生態系姊妹站 `tw-stock-screener` 與 `tw-macro-pulse`）。
  - 保留既有 `localStorage` 鍵名：`tw_lab_theme`。

## 2. 回測引擎核心會計紅線（`scripts/run_backtest.py`）
- **零負現金保證**：所有資金口徑（`whole_lot`、`whole_lot_10m`、`research_equal`）與所有出場模式（`fixed`、`trailing`、`r7105`）任何時刻 `cash >= 0`，禁止超買、禁止同日重複回收資金突破 `max_positions=5` 名額上限。
- **MTM 全口徑一致**：`total_ret_pct`、`cagr_pct`、`calmar_ratio`、`mdd_pct`、月度報酬與權益曲線一律採「可用現金 ＋ 持倉市值（MTM）」，並與期末未平倉清單一致。
- **寫實成交防護**：維持一字漲停跳過進場、一字跌停延後出場、官方 8 年（2019–2026）除權息／減資精準還原並保留雙向跳空（`±10.5%`）前一日收盤結算作為未收錄公司行動安全網、`whole_lot_10m` 單筆 ≤ 3% 日成交額上限、`research_equal` 零股 1 元低消與 5,000 元最低下單門檻。
- **`r7105` 防失真與前視揭露口徑**：維持固定基準本金上限（`min(cur_eq_now, initial_capital) / max_pos`，獲利落袋不滾雪球、虧損仍縮倉保護）、同倉分批合併統計（`position_id` + `legs` 摘要，修正筆數與 `t_stat` 膨脹）、固定基準本金 `slippage_stress` 計算，並保留兩支鎖漲停策略的 `limit_up_hindsight` 偏差標記與鎖板成功率壓力測試，以及 13 組盤後籌碼策略（`uses_post_close_data=True`）於 `r7105` 下之 `post_close_lookahead=True` 誠實前視揭露。
- **v5.3 策略規模、長波段解鎖、去飆股穩健度與跨站生態系 API**：支援自 **`2019-01-01`** 疫情前起算之 8 年長週期（`target_days=1940`、動態 `span_years` 與前端年數自動切換，TPEx `dailyQuotes` 動態相容 17/19 欄，`fetch_corp_actions.py` 預設 2019 起算並於既有最早年份晚於 2019 時自動全量補齊）；全站共 **19 組策略 × 8 持有期（`T+1/3/5/10/20/40/60/90`）＝ 2,736 組合**（6 組主站動能 ＋ 8 組籌碼波段 ＋ 2 組零前視 RS 強勢策略：`rs_leader_breakout`、`rs_pullback_inst` ＋ 3 組多因子波段策略：`rs_trust_combo`、`rs_chip_clean`、`chip_squeeze_clean`［`dt_ratio < 35%`、缺失放行，2021–2026 研究候選變體待 8 年補滿複驗 FDR］；MA／20 日高低點與 Wilder ATR14 皆採官方除權息減資前向還原）；`risk_sensitivity` 基準升級為 **`whole_lot`、`T+60`、`avoid_bear=True`、T+1 開盤** 共 **7 組風控對照**（含無 `+15%` 封頂寬幅移動停利 `-15%/-8%`、`-20%/-10%` 與無封頂固定 `-7%`），並對全部 7 組與 `strategy_scorecard_api.json` 之 `best_verified` 執行**實際 `2×` 滑價完整重跑**（`exact_2x_cagr`／`exact_2x_positive`）與**前 5 大獲利個股集中度**（`ex_top5_stats`、`high_top5_reliance` ≥ 90% 亮琥珀警示）；混搭室新增嚴格零前視 **滾動 60 日風險平價（`RP_rolling60`）**；`summary_index.json` 維持 `< 2.0 MB` raw / `< 300 KB` gzip（`wf_verdict` 與緊湊 `yearly_stats` 移入 `details/<sid>.json`），兩支唯讀生態系 API（`data/api/strategy_scorecard_api.json`、`data/api/broker_dna_api.json`）維持 `< 50 KB` 並 100% 向下相容主站 `v7.8`。

## 3. 資料抓取與排程防呆（`scripts/backfill_*.py` & `.github/workflows/*.yml`）
- **嚴格區分休市與失敗**：唯有 TWSE 與 TPEx 皆回傳 HTTP 200 空資料才可寫入 `holidays.json`；任何連線錯誤、逾時或盤後法人尚未公布皆進 `failed_dates.json` 等待重試。
- **防超時安全存檔**：歷史回補必須維持時間預算（`--max-minutes`）與連續異常熔斷機制，確保永遠留足時間完成回測與 `git commit & push`。
- **三支 workflow 必檢事項**：皆須指定 `ref: main`、共用 `concurrency.group: tw-lab-data-lock`（`cancel-in-progress: false`），並在跑回測前執行完整單元測試；推送一律採 `git pull --rebase --autostash origin main` 重試。

## 4. 改版必跑驗證與同步清單
每次開立 PR 前，必須全部通過並於 PR 說明附上實測輸出：
1. `python3 -m py_compile scripts/*.py tests/*.py`
2. `python3 -m unittest discover -s tests -v`（目前基準 76 項，新功能須同步補齊回歸測試）
3. `node --check assets/app.js`
4. `node tests/test_frontend.mjs`（目前基準 49 項；前端 DOM ID 完整性、無重複 ID、無違規彈窗、隱私標籤、三站生態切換連結、跨站 API 正規化／靜默降級／XSS 防護、懶載入與核心計算測試）
5. 同步更新版本號至：`index.html`、`assets/app.js`、`assets/demo_bundle.js`、`scripts/run_backtest.py`、`scripts/sync_archive.py`、`scripts/fetch_corp_actions.py`、`scripts/backfill_history.py`、3 支 `.github/workflows/*.yml` 與 `PROJECT_MEMORY.md`。
