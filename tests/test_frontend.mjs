import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");

const indexHtml = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const appJs = fs.readFileSync(path.join(ROOT, "assets/app.js"), "utf8");
const demoJs = fs.readFileSync(path.join(ROOT, "assets/demo_bundle.js"), "utf8");
const robotsTxt = fs.readFileSync(path.join(ROOT, "robots.txt"), "utf8");
const runBacktestPy = fs.readFileSync(path.join(ROOT, "scripts/run_backtest.py"), "utf8");
const syncArchivePy = fs.readFileSync(path.join(ROOT, "scripts/sync_archive.py"), "utf8");
const fetchCorpActionsPy = fs.readFileSync(path.join(ROOT, "scripts/fetch_corp_actions.py"), "utf8");
const backfillHistoryPy = fs.readFileSync(path.join(ROOT, "scripts/backfill_history.py"), "utf8");
const backfillYml = fs.readFileSync(path.join(ROOT, ".github/workflows/backfill.yml"), "utf8");
const dailyLabYml = fs.readFileSync(path.join(ROOT, ".github/workflows/daily_lab.yml"), "utf8");
const backfillBrokersYml = fs.readFileSync(path.join(ROOT, ".github/workflows/backfill_brokers.yml"), "utf8");

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log(`PASS ${name}`);
  } catch (err) {
    console.error(`FAIL ${name}`);
    console.error(err);
    process.exitCode = 1;
  }
}

function loadAppTestApi(customGetElementById = null) {
  const noop = () => {};
  const makeEl = () => ({
    className: "",
    textContent: "",
    innerHTML: "",
    value: "",
    checked: false,
    classList: { add: noop, remove: noop, contains: () => false },
    addEventListener: noop,
    querySelector: () => null,
    querySelectorAll: () => [],
    getAttribute: () => "",
    setAttribute: noop,
    getContext: () => ({}),
  });
  const doc = {
    documentElement: { classList: { add: noop, remove: noop, contains: () => true } },
    getElementById: (id) => (customGetElementById ? (customGetElementById(id) || makeEl()) : makeEl()),
    addEventListener: noop,
    createElement: () => makeEl(),
    body: { appendChild: noop, removeChild: noop },
  };
  const sandbox = {
    console,
    Math,
    Date,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Set,
    Map,
    URL,
    AbortController,
    setTimeout,
    clearTimeout,
    Blob: class {},
    window: {},
    document: doc,
    localStorage: { getItem: () => null, setItem: noop },
    fetch: async () => ({ ok: false }),
    Chart: undefined,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(appJs, sandbox, { filename: "assets/app.js" });
  return sandbox.__TW_LAB_TEST_API__;
}

function loadDemoBundle() {
  const sandbox = { window: {}, Date, Math, Array, Object, Number, String };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(demoJs, sandbox, { filename: "assets/demo_bundle.js" });
  return sandbox.window;
}

// 1. DOM ID 無重複
test("index.html has zero duplicate element IDs", () => {
  const ids = [...indexHtml.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(ids.length > 50, `expected > 50 IDs, got ${ids.length}`);
  const counts = new Map();
  for (const id of ids) counts.set(id, (counts.get(id) || 0) + 1);
  const dups = [...counts.entries()].filter(([, c]) => c > 1);
  assert.deepEqual(dups, [], `Duplicate IDs found: ${JSON.stringify(dups)}`);
});

// 2. app.js 所有 getElementById 目標皆存在於 index.html
test("all getElementById targets in assets/app.js exist in index.html", () => {
  const htmlIds = new Set([...indexHtml.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]));
  const jsIds = [...new Set([...appJs.matchAll(/getElementById\(\s*["']([^"']+)["']\s*\)/g)].map((m) => m[1]))];
  assert.ok(jsIds.length > 30, `expected > 30 getElementById calls, got ${jsIds.length}`);
  const missing = jsIds.filter((id) => !htmlIds.has(id));
  assert.deepEqual(missing, [], `Missing HTML IDs referenced by app.js: ${JSON.stringify(missing)}`);
});

// 3. 隱私與紅線靜態稽核
test("privacy meta tags and robots.txt disallow rules are intact", () => {
  assert.match(indexHtml, /name="robots"\s+content="noindex,\s*nofollow,\s*noarchive,\s*nosnippet"/i);
  assert.match(indexHtml, /name="referrer"\s+content="no-referrer"/i);
  assert.match(robotsTxt, /Disallow:\s*\//i);
});

test("no native alert/confirm/prompt dialogs in assets/app.js", () => {
  const stripped = appJs.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
  const hits = [...stripped.matchAll(/(?<![\w.])(alert|confirm|prompt)\s*\(/g)].map((m) => m[0]);
  assert.deepEqual(hits, [], `Forbidden native dialogs found: ${JSON.stringify(hits)}`);
});

test("no links to tw-backtest-lab GitHub backend or Actions in index.html", () => {
  const links = [...indexHtml.matchAll(/https?:\/\/github\.com\/[^\s"'<>]+/gi)].map((m) => m[0]);
  assert.deepEqual(links, [], `Forbidden GitHub backend links found: ${JSON.stringify(links)}`);
  assert.equal(/\/actions\b/i.test(indexHtml), false, "Found /actions reference in index.html");
  assert.match(indexHtml, /https:\/\/traderdreamk\.github\.io\/tw-stock-screener\//);
});

test("localStorage key tw_lab_theme is preserved", () => {
  assert.match(appJs, /["']tw_lab_theme["']/);
});

// 4. 版本同步檢查 (v5.8.1 前端防雷升級；後端引擎、示範包與回補工作流程維持 v5.7 零更動)
test("version v5.8.1 frontend and v5.7 backend engine are cleanly synchronized", () => {
  assert.match(indexHtml, /v5\.8\.1/);
  assert.match(appJs, /v5\.8/);
  assert.match(demoJs, /engine_version:\s*"5\.7"/);
  assert.match(runBacktestPy, /ENGINE_VERSION\s*=\s*"5\.7"/);
  assert.match(syncArchivePy, /ENGINE_VERSION\s*=\s*"5\.7"/);
  assert.match(fetchCorpActionsPy, /ENGINE_VERSION\s*=\s*"5\.7"/);
  assert.match(backfillHistoryPy, /ENGINE_VERSION\s*=\s*"5\.7"/);
  assert.match(backfillYml, /v5\.7/);
  assert.match(dailyLabYml, /v5\.7/);
  assert.match(backfillBrokersYml, /v5\.7/);
});

// 5. 成本滑桿不得在 input 事件重呼叫完整 renderDeep()（避免重建 Chart.js）
test("cost and lock sliders call renderDeepCostAndTrades instead of full renderDeep", () => {
  const updateCostBlock = appJs.match(/const updateCost\s*=\s*\(\)\s*=>\s*\{[\s\S]*?\};/);
  assert.ok(updateCostBlock, "updateCost handler not found");
  assert.match(updateCostBlock[0], /renderDeepCostAndTrades\(\)/);
  assert.equal(/\brenderDeep\(\)/.test(updateCostBlock[0]), false, "updateCost must not rebuild charts via renderDeep()");

  const lockBlock = appJs.match(/lockSlider\?\.addEventListener\("input",[\s\S]*?\}\);/);
  assert.ok(lockBlock, "lockSlider handler not found");
  assert.match(lockBlock[0], /renderDeepCostAndTrades\(\)/);
  assert.equal(/\brenderDeep\(\)/.test(lockBlock[0]), false, "lockSlider must not rebuild charts via renderDeep()");
});

// 6. 核心邏輯測試（vm 沙盒載入真實 assets/app.js）
const api = loadAppTestApi();

test("app.js exposes __TW_LAB_TEST_API__", () => {
  assert.ok(api, "__TW_LAB_TEST_API__ is missing");
  for (const fn of [
    "escHtml",
    "normalizeMarketPulseApi",
    "renderMarketPulsePillHtml",
    "fetchMarketPulseApi",
    "loadMarketPulseInBackground",
    "calcAdjustedTradeRet",
    "calcLockStressMetrics",
    "getStratHorizonRes",
    "getFixedBaselineHorizonRes",
    "formatPositionQty",
    "parseOptionalNum",
    "isLimitUpHindsightStrat",
    "usesPostCloseDataStrat",
    "loadTrackAData",
    "ensureStrategyDetail",
    "ensurePortfolioData",
    "formatTradeReasonHtml",
    "decodeSandboxRows",
    "normalizeYearlyRow",
  ]) {
    assert.equal(typeof api[fn], "function", `missing exported function ${fn}`);
  }
});

test("calcAdjustedTradeRet accurately handles stock vs ETF tax and custom slippage/fee", () => {
  const stockAdj = api.calcAdjustedTradeRet({ raw_ret: 5.0, net_ret: 4.2, is_etf: false }, 2.8, 0.2);
  // fee = 0.1425 * 0.28 * 2 = 0.0798, slip = 0.4, tax = 0.3 => 5.0 - 0.7798 = 4.22
  assert.equal(stockAdj, 4.22);

  const etfAdj = api.calcAdjustedTradeRet({ raw_ret: 5.0, net_ret: 4.4, is_etf: true }, 2.8, 0.2);
  // tax = 0.1 => 5.0 - 0.5798 = 4.42
  assert.equal(etfAdj, 4.42);

  const highCost = api.calcAdjustedTradeRet({ raw_ret: 5.0, net_ret: 4.2, is_etf: false }, 6.0, 0.5);
  // fee = 0.1425 * 0.6 * 2 = 0.171, slip = 1.0, tax = 0.3 => 5.0 - 1.471 = 3.53
  assert.equal(highCost, 3.53);
});

test("calcLockStressMetrics computes blended return and breakeven rate", () => {
  const m65 = api.calcLockStressMetrics(4.0, 65, 0.78);
  assert.equal(m65.failLoss, -2.78);
  // 0.65 * 4.0 + 0.35 * (-2.78) = 2.6 - 0.973 = 1.627 => 1.63
  assert.equal(m65.blendedAvg, 1.63);
  // 2.78 / (4.0 + 2.78) = 41.00295% => Math.ceil => >= 42% (41% 仍為 -0.0002%)
  assert.equal(m65.beRate, 42);
  assert.equal(m65.beStr, "≥ 42%");

  const m100 = api.calcLockStressMetrics(4.0, 100, 0.78);
  assert.equal(m100.blendedAvg, 4.0);

  const mNeg = api.calcLockStressMetrics(-0.5, 65, 0.78);
  assert.equal(mNeg.beRate, null);
  assert.equal(mNeg.beStr, "無法兩平");
});

test("getStratHorizonRes and getFixedBaselineHorizonRes resolve exact mode keys", () => {
  const s = {
    horizons: { "T+5": { tag: "wl_fix" } },
    horizons_filtered: { "T+5": { tag: "wl_fix_f" } },
    horizons_10m: { "T+5": { tag: "10m_fix" } },
    horizons_10m_filtered: { "T+5": { tag: "10m_fix_f" } },
    horizons_research: { "T+5": { tag: "re_fix" } },
    horizons_research_filtered: { "T+5": { tag: "re_fix_f" } },
    horizons_trailing_10m_filtered: { "T+5": { tag: "10m_trl_f" } },
    horizons_r7105_research: { "T+5": { tag: "re_r75" } },
    horizons_r7105_filtered: { "T+5": { tag: "wl_r75_f" } },
  };
  assert.equal(api.getStratHorizonRes(s, "T+5", { sizingMode: "whole_lot", exitMode: "fixed", useRegimeFilter: false }).tag, "wl_fix");
  assert.equal(api.getStratHorizonRes(s, "T+5", { sizingMode: "whole_lot_10m", exitMode: "trailing", useRegimeFilter: true }).tag, "10m_trl_f");
  assert.equal(api.getStratHorizonRes(s, "T+5", { sizingMode: "research_equal", exitMode: "r7105", useRegimeFilter: false }).tag, "re_r75");
  assert.equal(api.getStratHorizonRes(s, "T+5", { sizingMode: "whole_lot", exitMode: "r7105", useRegimeFilter: true }).tag, "wl_r75_f");

  // 混搭室基準永遠固定讀取 fixed + unfiltered
  assert.equal(api.getFixedBaselineHorizonRes(s, "T+5", "whole_lot").tag, "wl_fix");
  assert.equal(api.getFixedBaselineHorizonRes(s, "T+5", "whole_lot_10m").tag, "10m_fix");
  assert.equal(api.getFixedBaselineHorizonRes(s, "T+5", "research_equal").tag, "re_fix");
});

test("formatPositionQty displays odd lots in 股 instead of 0張", () => {
  assert.equal(api.formatPositionQty(230), "230股");
  assert.equal(api.formatPositionQty(1000), "1張");
  assert.equal(api.formatPositionQty(3000), "3張");
  assert.equal(api.formatPositionQty(1250), "1,250股");
  assert.equal(api.formatPositionQty(0), "0股");
});

test("parseOptionalNum prevents empty sandbox inputs from coercing to 0", () => {
  assert.equal(api.parseOptionalNum("", 100), 100);
  assert.equal(api.parseOptionalNum("   ", 99999), 99999);
  assert.equal(api.parseOptionalNum("0", 100), 0);
  assert.equal(api.parseOptionalNum("-5.5", 100), -5.5);
  assert.equal(api.parseOptionalNum("abc", 100), 100);
});

test("isLimitUpHindsightStrat matches only limit-up strategies", () => {
  assert.equal(api.isLimitUpHindsightStrat({ id: "main_first_limit", limit_up_hindsight: true }), true);
  assert.equal(api.isLimitUpHindsightStrat({ id: "main_all_limit" }), true);
  assert.equal(api.isLimitUpHindsightStrat({ id: "road_vol_ma5", limit_up_hindsight: false }), false);
  assert.equal(api.isLimitUpHindsightStrat({ id: "inst_sync_breakout" }), false);
});

// 7. v4.4 拆分索引懶載入、快取、分批 legs 與緊湊沙盒解碼
test("formatTradeReasonHtml renders multi-leg r7105 breakdown safely", () => {
  const html = api.formatTradeReasonHtml({
    reason: "分批50%+目標停利(+10%)",
    legs: [
      { exit_date: "2026-11-25", exit_px: 103, shares: 1000, reason: "次日開盤分批(50%)", net_ret: 2.22 },
      { exit_date: "2026-11-27", exit_px: 110, shares: 1000, reason: "目標停利<script>", net_ret: 9.20 },
    ],
  });
  assert.match(html, /分批1 1張: 2026-11-25 @103\.00/);
  assert.match(html, /尾倉 1張: 2026-11-27 @110\.00/);
  assert.match(html, /\+2\.22%/);
  assert.match(html, /\+9\.20%/);
  assert.equal(html.includes("<script>"), false, "HTML must be escaped");
});

test("decodeSandboxRows decodes compact_v44 and legacy 17-col formats identically", () => {
  const compact = api.decodeSandboxRows({
    dates: ["2026-08-12"],
    stocks: [["2330", "台積電"]],
    rows: [[0, 0, 2.8, 35000, 1.5, 1200, 300, -400, 22.5, 3, 1.1, 2.2, 3.3, 4.4]],
  });
  assert.equal(compact.length, 1);
  assert.equal(compact[0].dt, "2026-08-12");
  assert.equal(compact[0].code, "2330");
  assert.equal(compact[0].name, "台積電");
  assert.equal(compact[0].aboveMa20, true);
  assert.equal(compact[0].locked, true);
  assert.equal(compact[0].r5, 3.3);

  const legacy = api.decodeSandboxRows({
    rows: [["2026-08-12", "2330", "台積電", 2.8, 35000, 1.5, 1200, 300, 1500, 1, -400, 22.5, 1, 1.1, 2.2, 3.3, 4.4]],
  });
  assert.deepEqual(compact[0], legacy[0]);
});

test("normalizeYearlyRow expands compact v4.4 tuple with yearly_benchmark", () => {
  const row = api.normalizeYearlyRow(["2022", -11.4, -16.2, 42, 44.5], { "2022": -17.8 });
  assert.deepEqual({ ...row }, {
    year: "2022",
    ret_pct: -11.4,
    bench_ret_pct: -17.8,
    mdd_pct: -16.2,
    trades: 42,
    win_rate_pct: 44.5,
  });
});

// 8. 離線 demo_bundle.js 完整性 (v5.7)
test("demo_bundle.js matches v5.7 8-year 19-strategy schema with par_value_split_count, long-swing horizons, chip_squeeze_clean, catastrophe_sl20 buckets, 9-preset risk_sensitivity, compact_v51 sandbox, 19x19 correlation_matrix, and Track B tier_summary", () => {
  const win = loadDemoBundle();
  const a = win.DEMO_TRACK_A;
  assert.equal(a.engine_version, "5.7");
  assert.equal(a.span_years, 8.0);
  assert.equal(a.current_regime, "bear");
  assert.ok(a.corp_actions_meta && a.corp_actions_meta.par_value_split_count >= 25);
  assert.equal(a.strategies.length, 19);
  for (const h of ["T+1", "T+3", "T+5", "T+10", "T+20", "T+40", "T+60", "T+90"]) {
    assert.ok(a.strategies[0].horizons[h], `Missing ${h} in DEMO_TRACK_A`);
    assert.ok(a.strategies[0].horizons_catastrophe_sl20[h], `Missing catastrophe_sl20 ${h} in DEMO_TRACK_A`);
  }
  assert.ok(a.strategies[0].horizons_catastrophe_sl20_filtered["T+60"]);
  assert.ok(a.strategies[0].horizons_catastrophe_sl20_10m["T+20"]);
  assert.ok(a.strategies[0].horizons_catastrophe_sl20_10m_filtered["T+20"]);
  assert.ok(a.strategies[0].horizons_catastrophe_sl20_research["T+20"]);
  assert.ok(a.strategies[0].horizons_catastrophe_sl20_research_filtered["T+20"]);
  assert.ok(a.strategies[0].horizons["T+60"].ex_top5_stats, "Missing ex_top5_stats in DEMO_TRACK_A");
  assert.ok(Array.isArray(a.strategies[0].horizons["T+5"].yearly_stats) && a.strategies[0].horizons["T+5"].yearly_stats.length === 8);
  assert.ok(a.strategies[0].horizons_r7105["T+5"].recent_trades[0].legs.length === 2);
  assert.equal(a.strategies[0].risk_sensitivity.length, 9);
  const rsKeys = a.strategies[0].risk_sensitivity.map((x) => x.key);
  assert.ok(rsKeys.includes("catastrophe_sl15"));
  assert.ok(rsKeys.includes("catastrophe_sl20"));
  assert.ok(typeof a.strategies[0].risk_sensitivity[0].exact_2x_cagr === "number");
  assert.ok(typeof a.strategies[0].risk_sensitivity[0].exact_2x_positive === "boolean");
  assert.ok("top5_pnl_share_pct" in a.strategies[0].risk_sensitivity[0]);
  assert.ok(typeof a.strategies[0].risk_sensitivity[0].high_top5_reliance === "boolean");
  assert.equal(win.DEMO_SANDBOX.engine_version, "5.7");
  assert.equal(win.DEMO_SANDBOX.schema, "compact_v51");
  assert.equal(win.DEMO_SANDBOX.strategy_ids.length, 19);
  assert.equal(win.DEMO_SANDBOX.date_regimes.length, win.DEMO_SANDBOX.dates.length);
  assert.equal(win.DEMO_SANDBOX.trading_days, 90);
  const byId = Object.fromEntries(a.strategies.map((s) => [s.id, s]));
  assert.ok(byId.rs_leader_breakout, "Missing rs_leader_breakout in DEMO_TRACK_A");
  assert.ok(byId.rs_pullback_inst, "Missing rs_pullback_inst in DEMO_TRACK_A");
  assert.ok(byId.rs_trust_combo, "Missing rs_trust_combo in DEMO_TRACK_A");
  assert.ok(byId.rs_chip_clean, "Missing rs_chip_clean in DEMO_TRACK_A");
  assert.ok(byId.chip_squeeze_clean, "Missing chip_squeeze_clean in DEMO_TRACK_A");
  assert.equal(byId.rs_trust_combo.group, "多因子波段");
  assert.equal(byId.rs_chip_clean.group, "多因子波段");
  assert.equal(byId.chip_squeeze_clean.group, "多因子波段");
  assert.equal(byId.rs_trust_combo.limit_up_hindsight, false);
  assert.equal(byId.rs_chip_clean.limit_up_hindsight, false);
  assert.equal(byId.chip_squeeze_clean.limit_up_hindsight, false);
  assert.equal(byId.rs_trust_combo.uses_post_close_data, true);
  assert.equal(byId.rs_chip_clean.uses_post_close_data, true);
  assert.equal(byId.chip_squeeze_clean.uses_post_close_data, true);
  assert.equal(byId.chip_squeeze_clean.horizons_r7105["T+5"].post_close_lookahead, true);
  assert.equal(byId.rs_trust_combo.horizons_r7105["T+5"].post_close_lookahead, true);
  assert.equal(byId.rs_chip_clean.horizons["T+5"].post_close_lookahead, false);
  assert.equal(byId.main_first_limit.limit_up_hindsight, true);
  assert.equal(byId.main_all_limit.limit_up_hindsight, true);
  assert.equal(byId.road_vol_ma5.limit_up_hindsight, false);
  assert.equal(byId.road_vol_ma5.uses_post_close_data, false);
  assert.equal(byId.rs_leader_breakout.uses_post_close_data, true);
  assert.equal(byId.rs_leader_breakout.horizons_r7105["T+5"].post_close_lookahead, true);
  assert.equal(byId.rs_leader_breakout.horizons["T+5"].post_close_lookahead, false);
  assert.ok(a.portfolio && a.portfolio.correlation_matrix && a.portfolio.annual_vol);
  assert.equal(Object.keys(a.portfolio.correlation_matrix).length, 19);
  assert.ok(a.portfolio.dates.length >= 75, "DEMO_TRACK_A should have >=75 days for RP_rolling60");
  assert.equal(win.DEMO_TRACK_B.engine_version, "5.7");
  assert.ok(typeof win.DEMO_TRACK_B.brokers_no_etf[0].t5_win_rate === "number");
  assert.ok(win.DEMO_TRACK_B.brokers_no_etf.every((b) => b.broker_tier && b.broker_tier_zh));
  assert.ok(win.DEMO_TRACK_B.tier_summary && win.DEMO_TRACK_B.tier_summary.pure_daytrade && win.DEMO_TRACK_B.tier_summary.hq_hedging && win.DEMO_TRACK_B.tier_summary.swing_inst);
  assert.ok(win.DEMO_TRACK_B.tier_summary_all && win.DEMO_TRACK_B.tier_summary_all.hq_hedging);
  assert.ok(win.DEMO_TRACK_B.limit_up_broker_compare.length === 3);
  assert.ok(win.DEMO_TRACK_B.derivatives_env && win.DEMO_TRACK_B.sbl_tracker);
  assert.ok(win.DEMO_TRACK_B.sector_attribution && win.DEMO_TRACK_B.sector_attribution.sectors.length >= 2);
  assert.ok(win.DEMO_TRACK_B.financial_snapshot && win.DEMO_TRACK_B.financial_snapshot.fields.length === 6);
});

// 9. v5.0 / v5.0.1 自營風控徽章、Risk Parity 配置器、低相關精選、盤後前視揭露與分點 Alpha 排序
test("statGradeBadgeHtml renders all 4 FDR grades and escapes unsafe strings", () => {
  assert.match(api.statGradeBadgeHtml("robust", 0.012), /穩健/);
  assert.match(api.statGradeBadgeHtml("pass", 0.03), /通過/);
  assert.match(api.statGradeBadgeHtml("borderline", 0.08), /邊緣/);
  assert.match(api.statGradeBadgeHtml("noise", 0.5), /雜訊/);
  const xss = api.statGradeBadgeHtml("<script>alert(1)</script>", 0.5);
  assert.equal(xss.includes("<script>"), false);
});

test("computePortfolioWeights supports equal and inverse-volatility risk parity summing to 100%", () => {
  const sids = ["low_vol", "high_vol", "mid_vol"];
  const eq = api.computePortfolioWeights(sids, {}, "equal", { low_vol: 10, high_vol: 40, mid_vol: 20 });
  assert.ok(Math.abs(sids.reduce((a, k) => a + eq[k], 0) - 1.0) < 1e-9);
  assert.ok(Math.abs(eq.low_vol - 1 / 3) < 1e-9);

  const rp = api.computePortfolioWeights(sids, {}, "risk_parity", { low_vol: 10, high_vol: 40, mid_vol: 20 });
  assert.ok(Math.abs(sids.reduce((a, k) => a + rp[k], 0) - 1.0) < 1e-9);
  assert.ok(rp.low_vol > rp.mid_vol && rp.mid_vol > rp.high_vol);
});

test("selectLowCorrPack picks 3-5 strategies with pairwise correlation < 0.35 prioritizing Sharpe", () => {
  const strats = [{ id: "a" }, { id: "b" }, { id: "c" }, { id: "d" }, { id: "e" }];
  const sharpeMap = { a: 2.0, b: 1.9, c: 1.5, d: 1.2, e: 0.9 };
  const corr = {
    a: { a: 1, b: 0.85, c: 0.1, d: 0.2, e: 0.15 },
    b: { a: 0.85, b: 1, c: 0.1, d: 0.2, e: 0.15 },
    c: { a: 0.1, b: 0.1, c: 1, d: 0.25, e: 0.05 },
    d: { a: 0.2, b: 0.2, c: 0.25, d: 1, e: 0.12 },
    e: { a: 0.15, b: 0.15, c: 0.05, d: 0.12, e: 1 },
  };
  const picked = Array.from(api.selectLowCorrPack(strats, corr, sharpeMap, { maxCorr: 0.35, minCount: 3, maxCount: 5 }));
  assert.deepEqual(picked, ["a", "c", "d", "e"]);
  assert.ok(picked.length >= 3 && picked.length <= 5);
});

test("calcPortfolioStats computes Sharpe, Calmar, MDD, and maxUnderwaterDays accurately", () => {
  const drets = [1.0, -0.5, 0.8, -0.4, 1.2, 0.5, -0.2, 0.9, 0.6, -0.3];
  const st = api.calcPortfolioStats(["s1"], { s1: 1.0 }, { s1: drets }, drets.map(() => 0.1), 1.5);
  assert.ok(Number.isFinite(st.sharpe));
  assert.ok(Number.isFinite(st.calmar));
  assert.ok(st.maxDd < 0);
  assert.ok(st.maxUnderwaterDays >= 1);
  assert.ok(st.totalRet > 0);
});

test("sortBrokers sorts by t5_alpha, t5_ret, and buy_events with nulls last", () => {
  const rows = [
    { name: "B", t5_alpha_pct: null, t5_avg_ret: 1.5, buy_events: 10 },
    { name: "A", t5_alpha_pct: 2.8, t5_avg_ret: 0.5, buy_events: 5 },
    { name: "C", t5_alpha_pct: -0.4, t5_avg_ret: 3.1, buy_events: 20 },
  ];
  assert.deepEqual(api.sortBrokers(rows, "t5_alpha").map((r) => r.name), ["A", "C", "B"]);
  assert.deepEqual(api.sortBrokers(rows, "t5_ret").map((r) => r.name), ["C", "B", "A"]);
  assert.deepEqual(api.sortBrokers(rows, "buy_events").map((r) => r.name), ["C", "B", "A"]);
});

// 10. v5.0.1 盤後籌碼前視揭露、Risk Parity / Low-Corr 邊界與行動裝置相關性矩陣保護
test("usesPostCloseDataStrat accurately separates pure price/volume vs post-close chip strategies", () => {
  assert.equal(api.usesPostCloseDataStrat({ id: "main_vol_attack" }), false);
  assert.equal(api.usesPostCloseDataStrat({ id: "road_vol_ma5" }), false);
  assert.equal(api.usesPostCloseDataStrat({ id: "rs_leader_breakout" }), true);
  assert.equal(api.usesPostCloseDataStrat({ id: "road_healthy_turnover" }), true);
  assert.equal(api.usesPostCloseDataStrat({ id: "custom_strat", uses_post_close_data: true }), true);
  assert.equal(api.usesPostCloseDataStrat({ id: "rs_leader_breakout", uses_post_close_data: false }), false);
});

test("frontend discloses r7105 post-close look-ahead bias and uses sticky column for 16x16 heatmap", () => {
  assert.match(indexHtml, /含盤後籌碼前視/);
  assert.match(appJs, /含盤後籌碼前視/);
  assert.match(appJs, /sticky left-0 z-10/);
  assert.match(appJs, /皆為負夏普/);
});

test("computePortfolioWeights guards against zero, NaN, and Infinity volatilities", () => {
  const sids = ["z1", "z2", "z3"];
  const allBad = api.computePortfolioWeights(sids, {}, "risk_parity", { z1: 0, z2: NaN, z3: Infinity });
  assert.ok(Math.abs(sids.reduce((a, k) => a + allBad[k], 0) - 1.0) < 1e-9);
  assert.ok(Math.abs(allBad.z1 - 1 / 3) < 1e-9);

  const partial = api.computePortfolioWeights(["good", "bad"], {}, "risk_parity", { good: 15, bad: NaN });
  assert.equal(partial.good, 1.0);
  assert.equal(partial.bad, 0.0);
});

test("selectLowCorrPack handles all-negative Sharpe, NaN Sharpe, and missing correlation pairs", () => {
  const strats = [{ id: "a" }, { id: "b" }, { id: "c" }, { id: "d" }];
  const sharpeMap = { a: -1.1, b: -1.5, c: NaN, d: -2.0 };
  const corr = {
    a: { a: 1, b: 0.2, d: 0.1 },
    b: { a: 0.2, b: 1, d: 0.15 },
    d: { a: 0.1, b: 0.15, d: 1 },
    // c deliberately missing from corrMatrix -> conservatively treated as 1.0, not 0
  };
  const picked = Array.from(api.selectLowCorrPack(strats, corr, sharpeMap, { maxCorr: 0.35, minCount: 3, maxCount: 4 }));
  assert.deepEqual(picked, ["a", "b", "d"]);
});

test("calcPortfolioStats resists NaN and missing daily return entries without NaN output", () => {
  const st = api.calcPortfolioStats(
    ["s1", "s2"],
    { s1: 0.5, s2: 0.5 },
    { s1: [1.0, NaN, 0.5, -0.3, 0.8], s2: [0.2, 0.4, undefined, -0.1] },
    [0.1, NaN, 0.2, -0.1, 0.0],
    1.5,
  );
  assert.ok(Number.isFinite(st.totalRet));
  assert.ok(Number.isFinite(st.cagr));
  assert.ok(Number.isFinite(st.sharpe));
  assert.ok(Number.isFinite(st.maxDd));
});

// 11. v5.1 基金級月報酬日曆熱力圖、ATR 風控敏感度表、沙盒多條件 AND 疊加與軌道 B 產業歸因
test("buildMonthlyCalendarMatrix and renderMonthlyCalendarHtml render sticky year x 12 months + geometric YTD", () => {
  const sample = [
    { ym: "2025-01", ret_pct: 10.0 },
    { ym: "2025-02", ret_pct: -5.0 },
    { ym: "2026-06", ret_pct: 4.2 },
  ];
  const mat = api.buildMonthlyCalendarMatrix(sample);
  assert.equal(mat.years.length, 2);
  assert.equal(mat.years[0].year, "2025");
  // (1.10 * 0.95 - 1) * 100 = 4.5%
  assert.equal(mat.years[0].ytd, 4.5);
  assert.equal(mat.years[0].months[2], null);
  assert.equal(mat.years[1].year, "2026");
  assert.equal(mat.years[1].months[5], 4.2);

  const html = api.renderMonthlyCalendarHtml(sample);
  assert.match(html, /sticky left-0/);
  assert.match(html, /全年/);
  assert.match(html, /12月/);
  assert.match(html, /\+4\.50%/);
  assert.match(html, /—/);
  assert.match(html, /rose-/);
  assert.match(html, /emerald-/);
});

test("analyzeRiskSensitivity and renderRiskSensitivityHtml tag best MDD and highest Sharpe ignoring zero-trade presets", () => {
  const rs = [
    { key: "fixed_sl5", label: "固定停損 -5%", cagr: 4.0, mdd: -9.5, sharpe: 0.65, win_rate: 45.0, stop_rate: 42.0, trades: 50 },
    { key: "fixed_sl7", label: "固定停損 -7%", cagr: 6.2, mdd: -11.0, sharpe: 0.85, win_rate: 49.0, stop_rate: 31.0, trades: 48 },
    { key: "fixed_sl10", label: "固定停損 -10%", cagr: 0.0, mdd: 0.0, sharpe: 9.9, win_rate: 0.0, stop_rate: 0.0, trades: 0 },
    { key: "trailing_10", label: "移動停利 -10%", cagr: 7.5, mdd: -10.2, sharpe: 0.98, win_rate: 48.0, stop_rate: 46.0, trades: 45 },
    { key: "atr_fixed_2x", label: "ATR 2.0× 動態停損", cagr: 8.1, mdd: -7.8, sharpe: 1.18, win_rate: 52.0, stop_rate: 28.5, trades: 47 },
    { key: "atr_trailing_2_5x", label: "ATR 2.5× 動態移動停損", cagr: 9.0, mdd: -8.4, sharpe: 1.32, win_rate: 53.5, stop_rate: 38.0, trades: 46 },
  ];
  const best = api.analyzeRiskSensitivity(rs);
  assert.equal(best.bestMddKey, "atr_fixed_2x");
  assert.equal(best.bestSharpeKey, "atr_trailing_2_5x");

  const html = api.renderRiskSensitivityHtml(rs);
  assert.match(html, /ATR 2\.0× 動態停損/);
  assert.match(html, /最抗回撤/);
  assert.match(html, /最高夏普/);
});

test("filterSandboxRows applies AND intersection across multiple strategies, nonBearOnly, minRs, and chip thresholds", () => {
  const sids = ["rs_trust_combo", "rs_chip_clean", "other"];
  const decoded = api.decodeSandboxRows({
    dates: ["2026-11-25", "2026-11-26", "2026-11-27"],
    date_regimes: ["多頭", "空頭", "盤整"],
    stocks: [["2330", "台積電"], ["2317", "鴻海"], ["2454", "聯發科"]],
    rows: [
      [0, 0, 3.0, 5000, 1.5, 500, 200, -50, 20.0, 1, 1.0, 2.0, 3.0, 4.0, 3, 92], // both strategies + bull + RS92
      [1, 1, 3.0, 5000, 1.5, 500, 200, -50, 20.0, 1, 1.0, 2.0, 2.5, 3.0, 3, 90], // both strategies + bear (excluded by nonBearOnly)
      [2, 2, 3.0, 5000, 1.5, 500, 200, -50, 20.0, 1, 1.0, 2.0, 1.5, 2.0, 1, 88], // only strategy 0 (excluded by AND)
    ],
  });
  const res = api.filterSandboxRows(
    decoded,
    {
      minF: 300, minT: 100, minVol: 2000, minVr5: 1.2, pctMin: 0, pctMax: 9,
      mbMax: 99999, dtMax: 40, minRs: 85, aboveMa20: true, noEtf: true, nonBearOnly: true,
      selectedStrategyIds: ["rs_trust_combo", "rs_chip_clean"], horizonKey: "r5",
    },
    {
      strategyIds: sids,
      strategyNameMap: { rs_trust_combo: "投信共振", rs_chip_clean: "乾淨籌碼" },
      hasRegimeData: true,
    },
  );
  assert.equal(res.matched.length, 1);
  assert.equal(res.matched[0].code, "2330");
  assert.match(res.summaryText, /命中 1 \/ 3 筆/);
  assert.match(res.summaryText, /投信共振 ∩ 乾淨籌碼/);
  assert.match(res.summaryText, /非空頭環境/);
  assert.match(res.summaryText, /RS≥85/);
});

test("renderSectorAttributionHtml displays sector stats, XSS escaping, and small-sample warning (< 10)", () => {
  const html = api.renderSectorAttributionHtml({
    days_evaluated: 12,
    verifiable_t5_days: 7,
    sector_coverage_days: 12,
    date_range: ["2026-12-07", "2026-12-22"],
    total_events: 45,
    total_t5_samples: 18,
    sectors: [
      { sector: "半導體業", events: 30, t5_samples: 14, t5_avg_ret: 2.4, t5_win_rate: 64.3, t5_alpha_pct: 1.5, low_sample: false },
      { sector: "生技<script>", events: 6, t5_samples: 4, t5_avg_ret: -0.8, t5_win_rate: 25.0, t5_alpha_pct: -1.1, low_sample: true },
    ],
  });
  assert.match(html, /半導體業/);
  assert.match(html, /\+1\.50%/);
  assert.match(html, /小樣本 &lt;10/);
  assert.equal(html.includes("<script>"), false, "Sector name must be HTML escaped");
});

test("index.html and app.js support v5.3 19-strategy multi-factor group, sandbox AND UI, and 19x19 matrix", () => {
  assert.match(indexHtml, /19 組策略/);
  assert.match(indexHtml, /19×19/);
  assert.match(indexHtml, /id="exTop5CardBox"/);
  assert.match(indexHtml, /id="riskSensitivityBox"/);
  assert.match(indexHtml, /id="sectorAttributionBox"/);
  assert.match(indexHtml, /id="sbNonBearOnly"/);
  assert.match(indexHtml, /id="sandboxFilterSummary"/);
  assert.match(appJs, /多因子波段/);
  assert.match(appJs, /rs_trust_combo/);
  assert.match(appJs, /rs_chip_clean/);
  assert.match(appJs, /chip_squeeze_clean/);
  assert.match(appJs, /rp_rolling60/);
});

// 12. v5.2 動態年數支援、8 年逐年表與月報酬熱力圖排版、workflow 檢查
test("computeHistorySpanMeta dynamically formats 5-year, 8-year, fractional, and neutral fallback labels", () => {
  const m5 = api.computeHistorySpanMeta(["2021-12-21", "2026-12-23"], 1214);
  assert.equal(m5.shortLabel, "5 年");
  assert.equal(m5.fullLabel, "5 年（2021–2026）");

  const m8 = api.computeHistorySpanMeta(["2019-01-02", "2026-12-23"], 1937);
  assert.equal(m8.shortLabel, "8 年");
  assert.equal(m8.fullLabel, "8 年（2019–2026）");

  const mFrac = api.computeHistorySpanMeta(["2020-06-01", "2026-12-23"], 1600);
  assert.equal(mFrac.shortLabel, "6.6 年");
  assert.equal(mFrac.fullLabel, "6.6 年（2020–2026）");

  const mNeutral = api.computeHistorySpanMeta([], 0);
  assert.equal(mNeutral.shortLabel, "歷史多年度");
  assert.equal(mNeutral.fullLabel, "歷史多年度");
});

test("index.html uses neutral 歷史多年度 static defaults and dynamic span label IDs", () => {
  for (const id of [
    "headerSpanBadge",
    "equityChartTitle",
    "equityBenchLegendLabel",
    "yearlyStatsTitle",
    "monthlyHeatmapTitle",
    "monthlyHeatmapDesc",
    "portChartTitle",
    "portBenchLegendLabel",
    "footerSpanLabel",
  ]) {
    assert.match(indexHtml, new RegExp(`id="${id}"`), `Missing dynamic span ID ${id}`);
  }
  assert.match(indexHtml, /歷史多年度/);
  assert.equal(/2022～2026/.test(indexHtml), false, "Hardcoded 2022～2026 should be removed from index.html");
  assert.equal(/原生 5 年零前視/.test(indexHtml), false, "Hardcoded 原生 5 年零前視 should be removed from index.html");
});

test("renderMonthlyCalendarHtml renders 8-year (2019-2026) x 12-month sticky matrix cleanly", () => {
  const sample8y = [];
  for (let y = 2019; y <= 2026; y++) {
    sample8y.push({ ym: `${y}-01`, ret_pct: 2.0 });
    sample8y.push({ ym: `${y}-06`, ret_pct: y === 2022 ? -4.5 : 1.5 });
  }
  const mat = api.buildMonthlyCalendarMatrix(sample8y);
  assert.equal(mat.years.length, 8);
  assert.equal(mat.years[0].year, "2019");
  assert.equal(mat.years[7].year, "2026");

  const html = api.renderMonthlyCalendarHtml(sample8y);
  for (let y = 2019; y <= 2026; y++) {
    assert.match(html, new RegExp(`>${y}<`), `Missing year row ${y} in heatmap`);
  }
  assert.match(html, /sticky left-0/);
  assert.match(html, /min-w-\[780px\]/);
});

test("yearlyStats table supports 8-year mobile sticky year column and v5.3 backfill workflow checks", () => {
  assert.match(appJs, /sticky left-0 z-10[\s\S]{0,220}\$\{esc\(y\.year\)\}/);
  assert.match(backfillYml, /--start-date/);
  assert.match(backfillYml, /2019-01-01/);
  assert.match(backfillYml, /--max-minutes 18/);
  assert.match(backfillYml, /corp_check/);
  assert.match(dailyLabYml, /--start-year 2019 --incremental/);
});

// 13. v5.3 長波段持有期、RP_rolling60 嚴格零前視、ex_top5 集中度與 7 組風控表
test("HORIZON_LIST includes T+40/60/90 and index.html pills are horizontally scrollable", () => {
  assert.deepEqual([...api.HORIZON_LIST], ["T+1", "T+3", "T+5", "T+10", "T+20", "T+40", "T+60", "T+90"]);
  assert.match(indexHtml, /id="rankHorizonPills"[^>]*overflow-x-auto/);
  assert.match(indexHtml, /id="horizonPills"[^>]*overflow-x-auto/);
});

test("computeRolling60WeightsSeries is strictly zero-lookahead, sums to 100%, and handles warmup/zero-vol/NaN", () => {
  const sids = ["low_vol", "high_vol"];
  const n = 75;
  const lowArr = Array.from({ length: n }, (_, i) => (i % 2 === 0 ? 0.5 : -0.5));
  const highArr = Array.from({ length: n }, (_, i) => (i % 2 === 0 ? 2.0 : -2.0));
  const baseMap = { low_vol: lowArr, high_vol: highArr };
  const rp = api.computeRolling60WeightsSeries(sids, baseMap, 60);
  assert.equal(rp.dailyWeights.length, n);

  // Warmup days 0..59 must be equal weight
  for (let i = 0; i < 60; i++) {
    assert.ok(Math.abs(rp.dailyWeights[i].low_vol - 0.5) < 1e-9, `warmup day ${i} must be EW`);
    assert.ok(Math.abs(rp.dailyWeights[i].high_vol - 0.5) < 1e-9, `warmup day ${i} must be EW`);
  }
  // Every day sums to 1.0, and after warmup low_vol gets ~4x weight of high_vol
  for (let i = 60; i < n; i++) {
    const w = rp.dailyWeights[i];
    assert.ok(Math.abs((w.low_vol + w.high_vol) - 1.0) < 1e-9);
    assert.ok(w.low_vol > w.high_vol * 3.5, `expected low_vol weight >> high_vol on day ${i}`);
  }

  // Zero-lookahead proof: mutating day t=65 must NOT alter weights on day t=65, and MUST alter day t=66
  const mutMap = { low_vol: [...lowArr], high_vol: [...highArr] };
  mutMap.low_vol[65] = 25.0;
  const rpMut = api.computeRolling60WeightsSeries(sids, mutMap, 60);
  assert.deepEqual(rpMut.dailyWeights[65], rp.dailyWeights[65], "day t weight must not peek at day t return");
  assert.ok(rpMut.dailyWeights[66].low_vol < rp.dailyWeights[66].low_vol, "day t+1 weight must react to day t shock");

  // calcPortfolioStats supports per-day weight array
  const pStats = api.calcPortfolioStats(sids, rp.dailyWeights, baseMap, Array(n).fill(0), 1.5);
  assert.equal(pStats.portCurve.length, n);
  assert.ok(Number.isFinite(pStats.sharpe));

  // Zero-vol and NaN fallback to equal weight
  const flatStats = api.computeRolling60WeightsSeries(sids, { low_vol: Array(70).fill(0), high_vol: Array(70).fill(Number.NaN) }, 60);
  assert.ok(Math.abs(flatStats.dailyWeights[65].low_vol - 0.5) < 1e-9);
  assert.ok(Math.abs(flatStats.dailyWeights[65].high_vol - 0.5) < 1e-9);
});

test("renderExTop5CardHtml handles normal, high reliance warning, null non-positive, and XSS escaping", () => {
  const normal = api.renderExTop5CardHtml({
    top5_pnl_share_pct: 62.5,
    ex_top5_realized_pnl: 185000,
    high_top5_reliance: false,
    top5_stocks: [["2330", "台積電", 120000]],
  });
  assert.match(normal, /62\.5%/);
  assert.match(normal, /\+185,000 元/);
  assert.match(normal, /分散度相對健康/);

  const warn = api.renderExTop5CardHtml({
    top5_pnl_share_pct: 96.4,
    ex_top5_realized_pnl: -15000,
    high_top5_reliance: true,
    top5_stocks: [["3231", "緯創<img src=x>", 320000]],
  });
  assert.match(warn, /高度仰賴少數飆股/);
  assert.match(warn, /96\.4%/);
  assert.equal(warn.includes("<img"), false, "stock name must be escaped");

  const nonPos = api.renderExTop5CardHtml({
    top5_pnl_share_pct: null,
    ex_top5_realized_pnl: -80000,
    high_top5_reliance: false,
    top5_stocks: [],
  });
  assert.match(nonPos, /淨損益 ≤ 0/);
});

test("renderRiskSensitivityHtml renders 7 T+60 presets, exact 2x CAGR, and high top-5 reliance warning badge", () => {
  const rows = [
    { key: "fixed_sl7", label: "固定停損 -7%", cagr: 8.1, mdd: -22.0, sharpe: 0.65, win_rate: 45.0, stop_rate: 38.0, trades: 90, exact_2x_cagr: -1.2, exact_2x_positive: false, top5_pnl_share_pct: 94.5, high_top5_reliance: true },
    { key: "trailing_10", label: "移動停利 -10%", cagr: 12.2, mdd: -21.0, sharpe: 0.85, win_rate: 42.0, stop_rate: 52.0, trades: 85, exact_2x_cagr: 10.1, exact_2x_positive: true, top5_pnl_share_pct: 61.0, high_top5_reliance: false },
    { key: "atr_fixed_2x", label: "ATR 2.0× 動態停損", cagr: 9.4, mdd: -19.5, sharpe: 0.72, win_rate: 47.0, stop_rate: 34.0, trades: 88, exact_2x_cagr: 7.5, exact_2x_positive: true, top5_pnl_share_pct: 55.0, high_top5_reliance: false },
    { key: "atr_trailing_2_5x", label: "ATR 2.5× 動態移動停損（台股波段偏緊）", cagr: 10.0, mdd: -18.0, sharpe: 0.78, win_rate: 46.0, stop_rate: 49.0, trades: 86, exact_2x_cagr: 8.0, exact_2x_positive: true, top5_pnl_share_pct: 58.2, high_top5_reliance: false },
    { key: "trailing_15_uncapped", label: "寬幅移動停利 -15% / 初始 -8%（無 +15% 封頂）", cagr: 24.3, mdd: -29.7, sharpe: 1.26, win_rate: 41.5, stop_rate: 33.2, trades: 64, exact_2x_cagr: 22.7, exact_2x_positive: true, top5_pnl_share_pct: 65.5, high_top5_reliance: false },
    { key: "trailing_20_uncapped", label: "寬幅移動停利 -20% / 初始 -10%（無 +15% 封頂）", cagr: 21.8, mdd: -31.0, sharpe: 1.11, win_rate: 43.0, stop_rate: 25.0, trades: 58, exact_2x_cagr: 20.1, exact_2x_positive: true, top5_pnl_share_pct: 69.0, high_top5_reliance: false },
    { key: "fixed_sl7_uncapped", label: "固定停損 -7%（無 +15% 封頂）", cagr: 19.5, mdd: -25.4, sharpe: 1.04, win_rate: 39.8, stop_rate: 41.0, trades: 70, exact_2x_cagr: 17.6, exact_2x_positive: true, top5_pnl_share_pct: 64.2, high_top5_reliance: false },
  ];
  const html = api.renderRiskSensitivityHtml(rows);
  assert.match(html, /T\+60・空手避險/);
  assert.match(html, /精確 2× CAGR/);
  assert.match(html, /前 5 股集中度/);
  assert.match(html, /寬幅移動停利 -15%/);
  assert.match(html, /高度仰賴少數飆股/);
  assert.match(html, /轉負/);
  assert.match(html, /存活/);
  assert.match(html, /最抗回撤/);
  assert.match(html, /最高夏普/);
});

// 14. v5.5 四站生態系合體（統一生態切換列、唯讀動能水溫膠囊 v2.0、基本面 API v2.0、逾時靜默降級與 XSS 防護）
test("v5.5 4-site ecosystem switcher bar and privacy redlines in index.html", () => {
  assert.match(indexHtml, /aria-label="台股生態系切換"/);
  assert.match(indexHtml, /id="ecosystemNav"[^>]*overflow-x-auto[^>]*whitespace-nowrap/);
  assert.match(indexHtml, /<a\s+href="https:\/\/traderdreamk\.github\.io\/tw-stock-screener\/"[^>]*target="_blank"\s+rel="noopener noreferrer"[^>]*>[\s\S]*?📡 盤後選股[\s\S]*?<\/a>/);
  assert.match(indexHtml, /<span\s+aria-current="page"[^>]*>[\s\S]*?🧪 回測實驗室[\s\S]*?<\/span>/);
  assert.match(indexHtml, /<a\s+href="https:\/\/traderdreamk\.github\.io\/tw-macro-pulse\/"[^>]*target="_blank"\s+rel="noopener noreferrer"[^>]*>[\s\S]*?🌡️ 動能水溫與輪動[\s\S]*?<\/a>/);
  assert.match(indexHtml, /<a\s+href="https:\/\/traderdreamk\.github\.io\/tw-fundamental-lab\/"[^>]*target="_blank"\s+rel="noopener noreferrer"[^>]*>[\s\S]*?📊 白話基本面[\s\S]*?<\/a>/);
  assert.match(indexHtml, /四站生態/);
  assert.match(indexHtml, /id="marketPulseSlot"/);
  assert.equal(/raw\.githubusercontent\.com/i.test(indexHtml), false, "index.html must not embed raw GitHub URLs directly");
  assert.equal(/github\.com/i.test(indexHtml), false, "index.html must not contain github.com backend links");
  assert.equal(/\/actions\b/i.test(indexHtml), false, "index.html must not contain /actions links");
});

test("v5.5 Pulse v2.0 margin_maint_ratio, high_board_nuke, and vip.dt_pure_overnight_yi normalize and render gracefully", () => {
  const v2 = api.normalizeMarketPulseApi({
    trade_date: "2026-12-26",
    temperature: 42.5,
    stage: "startup",
    bear_override: false,
    sentiment: { lock_rate: 55.2, prev_lu_close_ret: 0.8 },
    mainline: { mode: "dual" },
    margin_maint_ratio: { twse: 138.2, otc: 134.9, all: 137.4, valid_days: 120, pctile: 6 },
    high_board_nuke: { today_base: 12, today_nuke_cnt: 3, alert: true, avg20_nuke_rate: 9.5 },
    vip: { dt_pure_overnight_yi: -8.45 },
  });
  assert.ok(v2);
  assert.equal(v2.marginMaintRatio.all, 137.4);
  assert.equal(v2.marginMaintRatio.pctile, 6);
  assert.equal(v2.highBoardNuke.todayNukeCnt, 3);
  assert.equal(v2.highBoardNuke.alert, true);
  assert.equal(v2.dtPureOvernightYi, -8.45);

  const htmlAlert = api.renderMarketPulsePillHtml(v2);
  assert.match(htmlAlert, /維持率 137\.4% \(P6\)/);
  assert.match(htmlAlert, /bg-rose-500\/20/, "all < 140 must render red alert pill");
  assert.match(htmlAlert, /💣 高標核按鈕 3檔/);
  assert.match(htmlAlert, /純 14 家隔日沖留倉/);
  assert.match(htmlAlert, /-8\.45 億/);

  // Non-alert margin >= 140 and missing v2.0 fields hide cleanly
  const v1 = api.normalizeMarketPulseApi({
    temperature: 50,
    stage: "startup",
    margin_maint_ratio: { all: 162.5, pctile: 60 },
    high_board_nuke: { today_base: 10, today_nuke_cnt: 0, alert: false },
  });
  const htmlNormal = api.renderMarketPulsePillHtml(v1);
  assert.match(htmlNormal, /維持率 162\.5% \(P60\)/);
  assert.equal(htmlNormal.includes("高標核按鈕"), false, "zero nuke count and alert=false must hide nuke badge");
  assert.equal(htmlNormal.includes("純 14 家隔日沖留倉"), false);
  const htmlMinimal = api.renderMarketPulsePillHtml(api.normalizeMarketPulseApi({ temperature: 30, stage: "ice" }));
  assert.equal(htmlMinimal.includes("維持率"), false);
  assert.equal(htmlMinimal.includes("高標核按鈕"), false);
});

test("v5.5 decodeFundamentalEntry decodes full 5-column bitmask accurately", () => {
  // vm=12 -> verdict=1 (🔥真業績), ruler=2 (PSR); vp=78; rm=1+4+16=21; ry=35
  // fl: db=3 (🚨塞貨), hasCb=4, hasSpo=8, seps=1<<4=16 (🚀自結優), seas=2<<6=128 (📉旺季不旺) -> 3+4+8+16+128=159
  const d = api.decodeFundamentalEntry([12, 78, 21, 35, 159]);
  assert.ok(d);
  assert.equal(d.verdictCode, 1);
  assert.equal(d.verdict, "🔥真業績");
  assert.equal(d.ruler, "PSR");
  assert.equal(d.vp, 78);
  assert.equal(d.rm, 21);
  assert.deepEqual([...d.redFlags], ["現金流", "高設質", "財務壓力"]);
  assert.equal(d.ry, 35);
  assert.equal(d.db, 3);
  assert.equal(d.dbLabel, "🚨塞貨");
  assert.equal(d.hasCb, true);
  assert.equal(d.hasSpo, true);
  assert.equal(d.seps, 1);
  assert.equal(d.sepsLabel, "🚀自結優");
  assert.equal(d.seas, 2);
  assert.equal(d.seasLabel, "📉旺季不旺");

  // Verdict 5 (💨空氣局), PB ruler (51), red flags 2+8=10, db=1 (📦真接單), seps=3 (🚨自結雷), seas=1 (⚡超季節)
  const d2 = api.decodeFundamentalEntry([51, 95, 10, -12, 1 | (3 << 4) | (1 << 6)]);
  assert.equal(d2.verdict, "💨空氣局");
  assert.equal(d2.ruler, "PB");
  assert.deepEqual([...d2.redFlags], ["本業純度", "內部人賣股"]);
  assert.equal(d2.dbLabel, "📦真接單");
  assert.equal(d2.sepsLabel, "🚨自結雷");
  assert.equal(d2.seasLabel, "⚡超季節");
});

test("v5.5 decodeFundamentalEntry supports 4-column backward compatibility and rejects invalid rows", () => {
  const legacy4 = api.decodeFundamentalEntry([30, null, 0, null]);
  assert.ok(legacy4);
  assert.equal(legacy4.verdict, "⚖️穩健");
  assert.equal(legacy4.ruler, "PE");
  assert.equal(legacy4.vp, null);
  assert.equal(legacy4.rm, 0);
  assert.deepEqual([...legacy4.redFlags], []);
  assert.equal(legacy4.ry, null);
  assert.equal(legacy4.fl, 0);
  assert.equal(legacy4.db, 0);
  assert.equal(legacy4.hasCb, false);
  assert.equal(legacy4.hasSpo, false);
  assert.equal(legacy4.seps, 0);
  assert.equal(legacy4.seas, 0);

  for (const bad of [null, undefined, {}, [], [10, 50, 0], ["bad", 50, 0, 10], [-1, 50, 0, 10]]) {
    assert.equal(api.decodeFundamentalEntry(bad), null);
  }
});

test("v5.5 renderFundamentalBadgeHtml renders links, warning icons, tooltip, and escapes safely", () => {
  const norm = api.normalizeFundamentalApi({
    schema_version: 2,
    rev_ym: "2026-11",
    fin_period: "2026Q3",
    s: {
      "2330": [10, 62, 0, 28, 1 | 4],
      "9999": [52, 94, 5, -18, 3 | 8 | (3 << 4)],
    },
  });
  assert.ok(norm);
  assert.equal(norm.count, 2);

  const cleanHtml = api.renderFundamentalBadgeHtml("2330", norm);
  assert.match(cleanHtml, /href="https:\/\/traderdreamk\.github\.io\/tw-fundamental-lab\/\?code=2330"/);
  assert.match(cleanHtml, /target="_blank"\s+rel="noopener noreferrer"/);
  assert.match(cleanHtml, /🔥真業績/);
  assert.equal(cleanHtml.includes("🔴"), false);
  assert.equal(cleanHtml.includes("📢"), false);
  assert.match(cleanHtml, /PE P62/);
  assert.match(cleanHtml, /🎫CB/);

  const warnHtml = api.renderFundamentalBadgeHtml("9999", norm);
  assert.match(warnHtml, /💨空氣局/);
  assert.match(warnHtml, /🔴/);
  assert.match(warnHtml, /📢/);
  assert.match(warnHtml, /🚨塞貨/);
  assert.match(warnHtml, /🚨自結雷/);
  assert.match(warnHtml, /現金流\/高設質/);

  assert.equal(api.renderFundamentalBadgeHtml("0000", norm), "");
  assert.equal(api.renderFundamentalBadgeHtml("2330", null), "");
});

test("normalizeMarketPulseApi strictly validates schema, enums, bear_override, and rejects invalid inputs", () => {
  const full = api.normalizeMarketPulseApi({
    trade_date: "2026-12-24",
    temperature: 65.74,
    temp_ema3: 64.72,
    stage: "main_rally",
    stage_label: "🔥 主升",
    bear_override: true,
    lab_regime: "bear",
    lab_regime_zh: "空頭",
    action_advice: "短打控倉",
    sentiment: { lock_rate: 69.68, prev_lu_close_ret: 2.064, prev_lu_win_rate: 61.1, lu: 46, broken: 20 },
    mainline: {
      mode: "dual",
      label: "⚖️ 雙軌輪動",
      top3_sectors: [{ name: "電子零組件業", share_pct: 21.1 }, { name: "半導體業", share_pct: 11.6 }],
    },
  });
  assert.ok(full);
  assert.equal(full.tradeDate, "2026-12-24");
  assert.equal(full.temperature, 65.7);
  assert.equal(full.tempEma3, 64.7);
  assert.equal(full.stageLabel, "🔥 主升");
  assert.equal(full.bearOverride, true);
  assert.equal(full.lockRate, 69.7);
  assert.equal(full.prevLuCloseRet, 2.06);
  assert.equal(full.mainlineMode, "dual");
  assert.equal(full.mainlineLabel, "⚖️ 雙軌輪動");
  assert.equal(full.top3Sectors.length, 2);

  // Enum fallbacks, missing sentiment/mainline, and strict boolean bear_override check
  const fb = api.normalizeMarketPulseApi({
    temperature: 48.2,
    stage: "main_rally",
    bear_override: "true",
    mainline: { mode: "fan" },
  });
  assert.ok(fb);
  assert.equal(fb.stageLabel, "🔥 主升");
  assert.equal(fb.mainlineLabel, "🌀 電風扇亂轉");
  assert.equal(fb.bearOverride, false, "string 'true' must not trigger bearOverride");
  assert.equal(fb.lockRate, null);
  assert.equal(fb.prevLuCloseRet, null);

  // Invalid / out-of-range inputs rejected
  for (const bad of [
    null,
    undefined,
    [],
    {},
    { temperature: -0.1 },
    { temperature: 100.1 },
    { temperature: "not-a-number" },
    { temperature: true },
    { temperature: Number.NaN },
  ]) {
    assert.equal(api.normalizeMarketPulseApi(bad), null, `expected null for ${JSON.stringify(bad)}`);
  }
});

test("renderMarketPulsePillHtml renders key metrics, bear_override tag, and escapes XSS payloads", () => {
  assert.equal(api.renderMarketPulsePillHtml(null), "");

  const bearPulse = api.normalizeMarketPulseApi({
    trade_date: "2026-12-24",
    temperature: 65.7,
    stage: "main_rally",
    stage_label: "🔥 主升",
    bear_override: true,
    sentiment: { lock_rate: 69.7, prev_lu_close_ret: 2.06 },
    mainline: { mode: "dual", label: "⚖️ 雙軌輪動" },
  });
  const htmlBear = api.renderMarketPulsePillHtml(bearPulse);
  assert.match(htmlBear, /🌡️ 動能水溫/);
  assert.match(htmlBear, /65\.7/);
  assert.match(htmlBear, /🔥 主升/);
  assert.match(htmlBear, /空頭反彈/);
  assert.match(htmlBear, /鎖板率/);
  assert.match(htmlBear, /69\.7%/);
  assert.match(htmlBear, /昨漲停均報/);
  assert.match(htmlBear, /\+2\.06%/);
  assert.match(htmlBear, /主線模式/);
  assert.match(htmlBear, /雙軌輪動/);
  assert.match(htmlBear, /href="https:\/\/traderdreamk\.github\.io\/tw-macro-pulse\/"/);
  assert.match(htmlBear, /target="_blank"\s+rel="noopener noreferrer"/);

  const normalPulse = api.normalizeMarketPulseApi({
    temperature: 32.1,
    stage: "ice",
    bear_override: false,
  });
  const htmlNormal = api.renderMarketPulsePillHtml(normalPulse);
  assert.equal(htmlNormal.includes("空頭反彈"), false, "bear_override=false must not show 空頭反彈");

  const xssPulse = api.normalizeMarketPulseApi({
    trade_date: `2026'"><script>alert(1)</script>`,
    temperature: 55.0,
    stage: "startup",
    stage_label: `<script>alert(1)</script>`,
    bear_override: false,
    mainline: {
      mode: "dual",
      label: `" onmouseover="alert(1)`,
      top3_sectors: [{ name: `<img src=x onerror=alert(1)>`, share_pct: 20 }],
    },
    action_advice: `x' onclick='evil()`,
  });
  const htmlXss = api.renderMarketPulsePillHtml(xssPulse);
  assert.equal(htmlXss.includes("<script>"), false, "stage_label script tag must be escaped");
  assert.equal(htmlXss.includes("<img"), false, "sector img tag must be escaped");
  assert.equal(htmlXss.includes('onmouseover="'), false, "double-quote attribute injection must be escaped");
  assert.equal(htmlXss.includes("onclick='"), false, "single-quote attribute injection must be escaped");
  assert.match(htmlXss, /&lt;script&gt;/);
  assert.match(htmlXss, /&#39;/);
});

// 15. v5.6 軌道 B VIP 分點 14/5/8 分層篩選、群組對照卡與版本同步
test("v5.6 inferBrokerTier and filterBrokersList accurately classify and filter 14/5/8 tiers", () => {
  assert.deepEqual({ ...api.inferBrokerTier({ name: "凱基-台北" }) }, { key: "pure_daytrade", zh: "純隔日沖" });
  assert.deepEqual({ ...api.inferBrokerTier({ name: "凱基" }) }, { key: "hq_hedging", zh: "總公司避險單" });
  assert.deepEqual({ ...api.inferBrokerTier({ name: "元大" }) }, { key: "hq_hedging", zh: "總公司避險單" });
  assert.deepEqual({ ...api.inferBrokerTier({ name: "凱基-信義" }) }, { key: "swing_inst", zh: "波段外資主力" });
  assert.deepEqual({ ...api.inferBrokerTier({ name: "大摩-摩根士丹利" }) }, { key: "swing_inst", zh: "波段外資主力" });
  assert.deepEqual(
    { ...api.inferBrokerTier({ name: "凱基（示範）" }) },
    { key: "hq_hedging", zh: "總公司避險單" },
  );
  assert.deepEqual(
    { ...api.inferBrokerTier({ name: "自訂測試", broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單" }) },
    { key: "hq_hedging", zh: "總公司避險單" },
  );

  const sample = [
    { name: "凱基-台北", role: "隔日沖主力", grade_label: "偏弱", hq: "9200" },
    { name: "凱基", role: "總公司避險", grade_label: "雜訊", hq: "9200" },
    { name: "瑞銀", role: "外資券商", grade_label: "穩健", hq: "1470" },
  ];
  assert.equal(api.filterBrokersList(sample, { tierFilter: "all" }).length, 3);
  assert.deepEqual(api.filterBrokersList(sample, { tierFilter: "pure_daytrade" }).map((x) => x.name), ["凱基-台北"]);
  assert.deepEqual(api.filterBrokersList(sample, { tierFilter: "hq_hedging" }).map((x) => x.name), ["凱基"]);
  assert.deepEqual(api.filterBrokersList(sample, { tierFilter: "swing_inst" }).map((x) => x.name), ["瑞銀"]);
  assert.deepEqual(api.filterBrokersList(sample, { tierFilter: "all", query: "總公司避險單" }).map((x) => x.name), ["凱基"]);
});

test("v5.6 renderBrokerTierPillsHtml and renderBrokerTierSummaryHtml render accessible controls and escape XSS", () => {
  const list = [
    { name: "凱基-台北", broker_tier: "pure_daytrade", broker_tier_zh: "純隔日沖" },
    { name: "凱基", broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單" },
    { name: "高盛", broker_tier: "swing_inst", broker_tier_zh: "波段外資主力" },
  ];
  const pillsHtml = api.renderBrokerTierPillsHtml(list, "pure_daytrade");
  assert.match(pillsHtml, /<button[^>]*data-btier="all"[^>]*aria-pressed="false"/);
  assert.match(pillsHtml, /<button[^>]*data-btier="pure_daytrade"[^>]*aria-pressed="true"/);
  assert.match(pillsHtml, /<button[^>]*data-btier="hq_hedging"[^>]*aria-pressed="false"/);
  assert.match(pillsHtml, /<button[^>]*data-btier="swing_inst"[^>]*aria-pressed="false"/);
  assert.match(pillsHtml, /\(3\)/);
  assert.match(pillsHtml, /\(1\)/);

  const summaryHtml = api.renderBrokerTierSummaryHtml({
    pure_daytrade: {
      broker_tier: "pure_daytrade", broker_tier_zh: `<script>alert(1)</script>`,
      broker_count: 14, t1_samples: 420, t5_samples: 380,
      t1_avg_ret: -0.45, t5_avg_ret: -1.12, t5_alpha_pct: -1.55,
      t5_win_rate: 41.2, reverse_dump_pct: 68.5,
    },
    hq_hedging: {
      broker_tier: "hq_hedging", broker_tier_zh: "總公司避險單",
      broker_count: 5, t1_samples: 180, t5_samples: 160,
      t1_avg_ret: 0.12, t5_avg_ret: 0.35, t5_alpha_pct: -0.08,
      t5_win_rate: 48.0, reverse_dump_pct: 52.1,
    },
    swing_inst: {
      broker_tier: "swing_inst", broker_tier_zh: "波段外資主力",
      broker_count: 8, t1_samples: 260, t5_samples: 230,
      t1_avg_ret: 0.55, t5_avg_ret: 1.88, t5_alpha_pct: 1.45,
      t5_win_rate: 56.4, reverse_dump_pct: 29.8,
    },
  }, "swing_inst");
  assert.equal(summaryHtml.includes("<script>"), false, "broker_tier_zh must be escaped");
  assert.match(summaryHtml, /&lt;script&gt;/);
  assert.match(summaryHtml, /data-btier-card="pure_daytrade"/);
  assert.match(summaryHtml, /data-btier-card="hq_hedging"/);
  assert.match(summaryHtml, /data-btier-card="swing_inst"[^>]*aria-pressed="true"/);
  assert.match(summaryHtml, /顯示全部/);
  assert.match(summaryHtml, /68\.5%/);
  assert.match(summaryHtml, /\+1\.45%/);
});

test("v5.6 index.html wires brokerTierSummaryBox, brokerTierPills, and preserves v5.5 4-site ecosystem bar", () => {
  assert.match(indexHtml, /<title>[\s\S]*v5\.8[\s\S]*<\/title>/);
  assert.match(indexHtml, /id="brokerTierSummaryBox"/);
  assert.match(indexHtml, /id="brokerTierPills"[^>]*role="group"[^>]*aria-label="VIP 分點三層分組篩選"/);
  assert.match(indexHtml, /純隔日沖 14 \/ 總公司避險單 5 \/ 波段外資主力 8/);
  assert.match(indexHtml, /id="ecosystemNav"/);
  assert.match(indexHtml, /id="marketPulseSlot"/);
  assert.match(indexHtml, /tw-fundamental-lab/);
});

// 16. v5.7 無 +15% 封頂＋寬幅災難停損（catastrophe_sl20 / catastrophe_sl15）
test("v5.7 getStratHorizonRes resolves all 6 catastrophe_sl20 buckets and falls back safely on legacy data", () => {
  const strat = {
    id: "s_cat",
    horizons: { "T+60": { total_ret_pct: 10.0 } },
    horizons_catastrophe_sl20: { "T+60": { total_ret_pct: 42.0 } },
    horizons_catastrophe_sl20_filtered: { "T+60": { total_ret_pct: 48.0 } },
    horizons_catastrophe_sl20_10m: { "T+60": { total_ret_pct: 35.0 } },
    horizons_catastrophe_sl20_10m_filtered: { "T+60": { total_ret_pct: 39.0 } },
    horizons_catastrophe_sl20_research: { "T+60": { total_ret_pct: 51.0 } },
    horizons_catastrophe_sl20_research_filtered: { "T+60": { total_ret_pct: 56.0 } },
  };
  assert.equal(api.getStratHorizonRes(strat, "T+60", { sizingMode: "whole_lot", exitMode: "catastrophe_sl20", useRegimeFilter: false }).total_ret_pct, 42.0);
  assert.equal(api.getStratHorizonRes(strat, "T+60", { sizingMode: "whole_lot", exitMode: "catastrophe_sl20", useRegimeFilter: true }).total_ret_pct, 48.0);
  assert.equal(api.getStratHorizonRes(strat, "T+60", { sizingMode: "whole_lot_10m", exitMode: "catastrophe_sl20", useRegimeFilter: false }).total_ret_pct, 35.0);
  assert.equal(api.getStratHorizonRes(strat, "T+60", { sizingMode: "whole_lot_10m", exitMode: "catastrophe_sl20", useRegimeFilter: true }).total_ret_pct, 39.0);
  assert.equal(api.getStratHorizonRes(strat, "T+60", { sizingMode: "research_equal", exitMode: "catastrophe_sl20", useRegimeFilter: false }).total_ret_pct, 51.0);
  assert.equal(api.getStratHorizonRes(strat, "T+60", { sizingMode: "research_equal", exitMode: "catastrophe_sl20", useRegimeFilter: true }).total_ret_pct, 56.0);

  // Legacy strategy without catastrophe_sl20 buckets falls back gracefully to fixed
  const legacy = { id: "s_old", horizons: { "T+60": { total_ret_pct: 12.5 } } };
  assert.equal(api.getStratHorizonRes(legacy, "T+60", { sizingMode: "whole_lot", exitMode: "catastrophe_sl20", useRegimeFilter: false }).total_ret_pct, 12.5);
});

test("v5.7 renderExitPillsHtml renders accessible 4-mode toggle with catastrophe_sl20 recommendation and preserves index.html wiring", () => {
  const htmlCat = api.renderExitPillsHtml("catastrophe_sl20");
  assert.match(htmlCat, /data-emode="fixed"[^>]*aria-pressed="false"/);
  assert.match(htmlCat, /data-emode="trailing"[^>]*aria-pressed="false"/);
  assert.match(htmlCat, /data-emode="catastrophe_sl20"[^>]*aria-pressed="true"/);
  assert.match(htmlCat, /data-emode="r7105"[^>]*aria-pressed="false"/);
  assert.match(htmlCat, /🛡️ 寬停損無封頂 \(-20%\)/);
  assert.match(htmlCat, /8 年實證推薦：解除 \+15% 封頂、保留右尾主升飆股/);

  assert.match(indexHtml, /id="globalExitPills"[^>]*role="group"[^>]*aria-label="出場模式切換"/);
  assert.match(indexHtml, /id="deepExitPills"[^>]*role="group"[^>]*aria-label="出場模式切換"/);
  assert.match(indexHtml, /id="riskSensitivityBox"[^>]*tabindex="0"[^>]*role="region"/);
  assert.match(appJs, /8 年實證推薦：/);
  assert.match(indexHtml, /四站生態/);
});

test("v5.7 renderRiskSensitivityHtml renders catastrophe_sl15 and catastrophe_sl20 alongside fixed_sl7 with sticky column and XSS escaping", () => {
  const rows = [
    { key: "fixed_sl7", label: "固定停損 -7% / 停利 +15%", cagr: 5.1, mdd: -16.4, sharpe: 0.35, win_rate: 51.0, stop_rate: 48.0, trades: 120, exact_2x_cagr: 3.1, exact_2x_positive: true, top5_pnl_share_pct: 45.0, high_top5_reliance: false },
    { key: "catastrophe_sl15", label: "🛡️ 時間出場＋寬停損 -15%（無 +15% 封頂）", cagr: 18.4, mdd: -22.1, sharpe: 1.12, win_rate: 46.5, stop_rate: 22.0, trades: 92, exact_2x_cagr: 16.5, exact_2x_positive: true, top5_pnl_share_pct: 58.0, high_top5_reliance: false },
    { key: "catastrophe_sl20", label: `🛡️ 時間出場＋寬停損 -20% <script>alert(1)</script>`, cagr: 23.6, mdd: -24.5, sharpe: 1.38, win_rate: 48.2, stop_rate: 14.2, trades: 86, exact_2x_cagr: 21.8, exact_2x_positive: true, top5_pnl_share_pct: 61.5, high_top5_reliance: false },
  ];
  const html = api.renderRiskSensitivityHtml(rows);
  assert.match(html, /固定停損 -7% \/ 停利 \+15%/);
  assert.match(html, /寬停損 -15%/);
  assert.match(html, /寬停損 -20%/);
  assert.match(html, /sticky left-0/);
  assert.match(html, /最高夏普/);
  assert.match(html, /text-sky-700/);
  assert.equal(html.includes("<script>"), false, "risk_sensitivity label must be escaped");
  assert.match(html, /&lt;script&gt;/);
  assert.match(api.renderRiskSensitivityHtml([]), /9 組 T\+60 長波段風控/);
});

// 17. v5.8 量化研究備忘錄雙按鈕 Prompt ＋ Quiet Luxury 靜奢深淺雙主題
test("v5.8 buildStrategyMemoPrompt injects 8-year metrics, 6 sections, 3 charts, RP60, and cross-AI protocol", () => {
  const win = loadDemoBundle();
  const s = win.DEMO_TRACK_A.strategies[0];
  const p = api.buildStrategyMemoPrompt(s, {
    exitMode: "catastrophe_sl20",
    sizingMode: "whole_lot",
    useRegimeFilter: true,
    selectedHorizon: "T+60",
    spanYears: 8.0,
    dateRange: ["2019-01-02", "2026-12-30"],
    daysCount: 1941,
    currentRegimeZh: "空頭",
    benchmarkTotalRet: 224.8,
    yearlyBenchmark: win.DEMO_TRACK_A.yearly_benchmark,
    portfolioData: { daily_returns: { [s.id]: Array.from({ length: 70 }, (_, i) => (i % 3 === 0 ? 1.2 : -0.3)) } },
  });
  assert.match(p, /策略自營體檢備忘錄/);
  assert.match(p, /T\+1/);
  assert.match(p, /T\+90/);
  assert.match(p, /BH-FDR/);
  assert.match(p, /ex_top5/);
  assert.match(p, /RP60/);
  assert.match(p, /毒舌量化審計師 3 大致命漏洞/);
  assert.match(p, /實盤資金配置與停用紅線/);
  assert.match(p, /持有期高原柱狀圖/);
  assert.match(p, /2019–2026 逐年報酬對比圖/);
  assert.match(p, /9 組出場變體 Sharpe × MDD 散佈圖/);
  assert.match(p, /跨 AI 環境自適應交付協議/);
  assert.match(p, /Claude Artifacts/);
  assert.match(p, /Gemini Canvas/);
  assert.match(p, /#F6F5F1/);
  assert.match(p, /近 60 交易日/);
});

test("v5.8 buildStrategyMemoPrompt handles missing fields gracefully with N/A", () => {
  const p = api.buildStrategyMemoPrompt({ id: "empty_strat", name: "空策略" }, {});
  assert.match(p, /空策略/);
  assert.match(p, /N\/A/);
  assert.equal(/undefined|\[object Object\]/.test(p), false);
});

test("v5.8 buildBrokerDnaMemoPrompt injects 14/5/8 tier summary, Top 8 dump/alpha, 5 sections, 2 charts, and short-sample warning", () => {
  const win = loadDemoBundle();
  const tb = { ...win.DEMO_TRACK_B, days_count: 18, unlock_target_days: 30, sample_warning: true };
  const p = api.buildBrokerDnaMemoPrompt(tb);
  assert.match(p, /27 VIP 分點月度行為健檢與攻防報告/);
  assert.match(p, /短樣本警示：目前僅累積 18 天/);
  assert.match(p, /純隔日沖/);
  assert.match(p, /總公司避險單/);
  assert.match(p, /波段外資主力/);
  assert.match(p, /反手倒貨率最高 Top 8/);
  assert.match(p, /T\+5 超額 Alpha 最佳 Top 8/);
  assert.match(p, /三軌反手率與 T\+5 Alpha 對比圖/);
  assert.match(p, /27 分點反手率 vs T\+5 Alpha 象限圖/);
  assert.match(p, /跨 AI 環境自適應交付協議/);
  assert.equal(/undefined|\[object Object\]/.test(p), false);
});

test("v5.8 buildBrokerDnaMemoPrompt handles missing/null trackB data gracefully with N/A", () => {
  const p = api.buildBrokerDnaMemoPrompt(null);
  assert.match(p, /N\/A/);
  assert.equal(/undefined|NaN|\[object Object\]/.test(p), false);
});

test("v5.8 index.html has Quiet Luxury v8.0 dual-theme tokens, fonts, memo buttons, toast region, and zero inline onclick", () => {
  assert.match(indexHtml, /name="color-scheme"\s+content="light dark"/);
  assert.match(indexHtml, /rel="preconnect"\s+href="https:\/\/fonts\.googleapis\.com"/);
  assert.match(indexHtml, /Inter.*JetBrains\+Mono.*Noto\+Sans\+TC/);
  for (const tok of ["--ql-bg: #F6F5F1", "--ql-surface: #FFFFFF", "--ql-border: #E6E4DD", "--ql-up: #B91C1C", "--ql-down: #15803D", "--ql-bg: #090A0D", "--ql-surface: #111318", "--ql-border: #23262F", "--ql-up: #F87171", "--ql-down: #4ADE80"]) {
    assert.ok(indexHtml.includes(tok), `Missing Quiet Luxury token: ${tok}`);
  }
  assert.match(indexHtml, /id="copyStrategyMemoBtn"/);
  assert.match(indexHtml, /id="copyBrokerMemoBtn"/);
  assert.match(indexHtml, /id="toastRegion"[^>]*popover="manual"/);
  assert.match(indexHtml, /v5\.7-classic-ui-backup/);
  assert.equal(/\bonclick\s*=/i.test(indexHtml), false, "index.html must have zero inline onclick handlers");
  assert.equal(typeof api.getQlChartColors, "function");
  assert.equal(api.getQlChartColors().up, "#F87171");
});

test("v5.8.1 upgrades to 5-site ecosystem nav and enforces PDF sandbox-safe inline SVG rules in both memo prompts", () => {
  assert.match(indexHtml, /<title>[\s\S]*v5\.8\.1[\s\S]*<\/title>/);
  assert.match(indexHtml, /<a\s+href="https:\/\/traderdreamk\.github\.io\/tw-industry-atlas\/"[^>]*target="_blank"\s+rel="noopener noreferrer"[^>]*>[\s\S]*?🗺️ 產業圖譜[\s\S]*?<\/a>/);
  assert.match(dailyLabYml, /id:\s*holiday_gate/);

  const sp = api.buildStrategyMemoPrompt({ id: "s1", name: "測試" }, {});
  const bp = api.buildBrokerDnaMemoPrompt(null);
  for (const text of [sp, bp]) {
    assert.match(text, /預設為 Quiet Luxury 淺色紙本/);
    assert.match(text, /原生內嵌 `<svg>`/);
    assert.match(text, /iframe/);
    assert.match(text, /https:\/\/traderdreamk\.github\.io\/tw-fundamental-lab\/report-pdf\.html/);
  }
});

async function runAsyncTests() {
  async function asyncTest(name, fn) {
    try {
      await fn();
      passed += 1;
      console.log(`PASS ${name}`);
    } catch (err) {
      console.error(`FAIL ${name}`);
      console.error(err);
      process.exitCode = 1;
    }
  }

  await asyncTest("loadTrackAData loads summary_index.json first and falls back to summary.json on 404", async () => {
    const calls1 = [];
    const resIdx = await api.loadTrackAData(async (url) => {
      calls1.push(url);
      if (url.includes("summary_index.json")) return { ready: true, strategies: [{ id: "s1" }] };
      return null;
    });
    assert.equal(resIdx.source, "index");
    assert.deepEqual(calls1, ["data/results/summary_index.json"]);

    const calls2 = [];
    const resFb = await api.loadTrackAData(async (url) => {
      calls2.push(url);
      if (url.includes("summary_index.json")) return null;
      if (url.includes("summary.json")) return { ready: true, strategies: [{ id: "s1" }] };
      return null;
    });
    assert.equal(resFb.source, "legacy");
    assert.deepEqual(calls2, ["data/results/summary_index.json", "data/results/summary.json"]);
  });

  await asyncTest("ensureStrategyDetail caches per strategy in Map with zero duplicate fetches", async () => {
    const st = api._getState();
    st.trackASource = "index";
    st.detailCache.clear();
    const fetched = [];
    const mockFetch = async (url) => {
      fetched.push(url);
      return {
        id: "inst_sync_breakout",
        horizons: { "T+5": { equity_curve: [[0, 0], [5, -1]], recent_trades: [{ code: "2330" }] } },
      };
    };
    const d1 = await api.ensureStrategyDetail("inst_sync_breakout", mockFetch);
    const d2 = await api.ensureStrategyDetail("inst_sync_breakout", mockFetch);
    assert.deepEqual(fetched, ["data/results/details/inst_sync_breakout.json"]);
    assert.strictEqual(d1, d2);

    const merged = api.getStratHorizonRes(
      { id: "inst_sync_breakout", horizons: { "T+5": { total_ret_pct: 5.0 } } },
      "T+5",
      { sizingMode: "whole_lot", exitMode: "fixed", useRegimeFilter: false },
    );
    assert.equal(merged.total_ret_pct, 5.0);
    assert.equal(merged.recent_trades[0].code, "2330");
  });

  await asyncTest("fetchMarketPulseApi enforces 5000ms timeout, AbortController abort, and silent null fallback", async () => {
    assert.equal(api.MACRO_PULSE_TIMEOUT_MS, 5000);
    assert.equal(
      api.MACRO_PULSE_API_URL,
      "https://raw.githubusercontent.com/traderdreamk/tw-macro-pulse/main/data/api/market_pulse_api.json",
    );

    const seenUrls = [];
    const okRes = await api.fetchMarketPulseApi(async (url, opts) => {
      seenUrls.push(url);
      assert.equal(opts.cache, "no-store");
      assert.ok(opts.signal, "AbortController signal must be passed");
      return {
        ok: true,
        json: async () => ({
          temperature: 65.7,
          stage: "main_rally",
          stage_label: "🔥 主升",
          bear_override: true,
          sentiment: { lock_rate: 69.7, prev_lu_close_ret: 2.06 },
          mainline: { mode: "dual", label: "⚖️ 雙軌輪動" },
        }),
      };
    });
    assert.ok(okRes);
    assert.equal(okRes.temperature, 65.7);
    assert.equal(okRes.bearOverride, true);
    assert.ok(seenUrls[0].startsWith(api.MACRO_PULSE_API_URL));

    // HTTP error, thrown network error, invalid JSON, malformed payload -> silent null
    assert.equal(await api.fetchMarketPulseApi(async () => ({ ok: false, status: 500 })), null);
    assert.equal(await api.fetchMarketPulseApi(async () => { throw new Error("network down"); }), null);
    assert.equal(await api.fetchMarketPulseApi(async () => ({ ok: true, json: async () => { throw new SyntaxError("bad json"); } })), null);
    assert.equal(await api.fetchMarketPulseApi(async () => ({ ok: true, json: async () => ({}) })), null);

    // Timeout abort verification
    let aborted = false;
    const timedOut = await api.fetchMarketPulseApi((_url, opts) => new Promise((_resolve, reject) => {
      opts.signal.addEventListener("abort", () => {
        aborted = true;
        reject(new Error("aborted"));
      });
    }), 20);
    assert.equal(aborted, true, "AbortController signal must abort on timeout");
    assert.equal(timedOut, null);
  });

  await asyncTest("loadMarketPulseInBackground mounts pill on success and silently hides slot on failure", async () => {
    const makeClassList = (initial = []) => {
      const s = new Set(initial);
      return {
        add: (...ks) => ks.forEach((k) => s.add(k)),
        remove: (...ks) => ks.forEach((k) => s.delete(k)),
        contains: (k) => s.has(k),
      };
    };
    const panel = { classList: makeClassList(["hidden"]) };
    const toggleAttrs = { "aria-expanded": "false" };
    let clickHandler = null;
    const toggleBtn = {
      textContent: "明細 ▾",
      getAttribute: (k) => toggleAttrs[k] || "",
      setAttribute: (k, v) => { toggleAttrs[k] = v; },
      addEventListener: (ev, fn) => { if (ev === "click") clickHandler = fn; },
    };
    const slot = {
      innerHTML: "",
      classList: makeClassList(["hidden"]),
      querySelector: (sel) => (sel === "[data-pulse-toggle]" ? toggleBtn : (sel === "[data-pulse-panel]" ? panel : null)),
    };
    const isoApi = loadAppTestApi((id) => (id === "marketPulseSlot" ? slot : null));

    const mounted = await isoApi.loadMarketPulseInBackground(async () => ({
      ok: true,
      json: async () => ({
        temperature: 65.7,
        stage: "main_rally",
        stage_label: "🔥 主升",
        bear_override: true,
        sentiment: { lock_rate: 69.7, prev_lu_close_ret: 2.06 },
        mainline: { mode: "dual", label: "⚖️ 雙軌輪動" },
      }),
    }));
    assert.ok(mounted);
    assert.equal(slot.classList.contains("hidden"), false);
    assert.match(slot.innerHTML, /動能水溫/);
    assert.match(slot.innerHTML, /空頭反彈/);
    assert.ok(clickHandler, "toggle click handler must be wired");
    clickHandler();
    assert.equal(toggleAttrs["aria-expanded"], "true");
    assert.equal(panel.classList.contains("hidden"), false);
    assert.equal(panel.classList.contains("block"), true);

    // Silent hide on failure
    const failed = await isoApi.loadMarketPulseInBackground(async () => { throw new Error("offline"); });
    assert.equal(failed, null);
    assert.equal(slot.classList.contains("hidden"), true);
    assert.equal(slot.innerHTML, "");
  });

  await asyncTest("fetchFundamentalApi enforces timeout, AbortController abort, and silent null fallback", async () => {
    assert.equal(
      api.FUNDAMENTAL_API_URL,
      "https://raw.githubusercontent.com/traderdreamk/tw-fundamental-lab/main/data/api/fundamental_api.json",
    );
    const okRes = await api.fetchFundamentalApi(async (url, opts) => {
      assert.ok(url.startsWith(api.FUNDAMENTAL_API_URL));
      assert.equal(opts.cache, "no-store");
      assert.ok(opts.signal);
      return {
        ok: true,
        json: async () => ({
          schema_version: 2,
          rev_ym: "2026-11",
          fin_period: "2026Q3",
          s: { "2330": [10, 55, 0, 22, 1] },
        }),
      };
    });
    assert.ok(okRes);
    assert.equal(okRes.s["2330"].verdict, "🔥真業績");

    assert.equal(await api.fetchFundamentalApi(async () => ({ ok: false, status: 404 })), null);
    assert.equal(await api.fetchFundamentalApi(async () => { throw new Error("offline"); }), null);

    let aborted = false;
    const timedOut = await api.fetchFundamentalApi((_url, opts) => new Promise((_resolve, reject) => {
      opts.signal.addEventListener("abort", () => {
        aborted = true;
        reject(new Error("aborted"));
      });
    }), 20);
    assert.equal(aborted, true);
    assert.equal(timedOut, null);
  });

  console.log(`\nFrontend tests finished: ${passed} passed.`);
  if (process.exitCode && process.exitCode !== 0) process.exit(process.exitCode);
}

runAsyncTests();
