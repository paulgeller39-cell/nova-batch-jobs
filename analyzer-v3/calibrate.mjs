import fs from "node:fs";

const DATA_PATH = process.argv[2] || "/workspace/lanova-calibration/analyzer_dataset.json";
const OUT_MODEL_PATH = process.argv[3] || "/workspace/lanova-calibration/calibrated_model_v3.json";

const rawRows = JSON.parse(fs.readFileSync(DATA_PATH, "utf8"));
const valid = rawRows
  .filter(r => r.outcome && r.outcome !== "censored" && r.entry_price > 0 && r.entry_liquidity > 0)
  .sort((a, b) => String(a.scan_t0).localeCompare(String(b.scan_t0)));

const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const sigmoid = (z) => 1 / (1 + Math.exp(-clamp(z, -30, 30)));

export const FEATURE_NAMES = [
  "log_liq",
  "log_vol1h",
  "log_turnover1h",
  "blowoff_flag",
  "log_age",
  "post_launch_dump",
  "log_txns1h",
  "bot_frenzy_flag",
  "chgH1_norm",
  "falling_knife_flag",
  "parabolic_flag",
  "chgM5_norm",
  "buyRatio_dev",
  "buyRatio_missing",
  "extreme_buy_trap",
  "holders_top10_norm",
  "high_conc_flag",
  "lp_locked_norm",
  "lp_locked_missing",
  "is_solana",
  "is_ethereum",
];

export function extractFeatures(r) {
  const liq = num(r.entry_liquidity ?? r.liquidity);
  const vol1h = num(r.volH1);
  const age = num(r.ageHours);
  const txns1h = num(r.txnsH1Total);
  const chgH1 = num(r.chgH1);
  const chgM5 = num(r.chgM5);
  const buyRatio = num(r.buyRatioH1);
  const top10 = num(r.holdersTop10Pct ?? r.holders_top10_pct);
  const lp = num(r.lpLockedPct ?? r.lp_locked_pct);
  const chain = String(r.chain || "").toLowerCase();

  const turnover1h = liq && liq > 0 && vol1h != null ? vol1h / liq : 0;
  return [
    liq != null && liq > 0 ? Math.log10(Math.max(liq, 1)) : 4.5,
    vol1h != null && vol1h > 0 ? Math.log10(Math.max(vol1h, 1)) : 3.0,
    Math.log10(Math.max(turnover1h, 1e-4)),
    turnover1h >= 5.0 ? 1 : 0,
    age != null ? Math.log10(Math.max(age, 0.05)) : 1.0,
    age != null && age >= 1 && age < 6 ? 1 : 0,
    txns1h != null ? Math.log10(Math.max(txns1h, 1)) : 1.5,
    txns1h != null && txns1h >= 2000 ? 1 : 0,
    chgH1 != null ? clamp(chgH1, -80, 300) / 100 : 0,
    chgH1 != null && chgH1 < -15 ? 1 : 0,
    chgH1 != null && chgH1 >= 100 ? 1 : 0,
    chgM5 != null ? clamp(chgM5, -40, 80) / 50 : 0,
    buyRatio != null ? clamp(buyRatio - 0.5, -0.5, 0.5) : 0,
    buyRatio == null ? 1 : 0,
    buyRatio != null && buyRatio >= 0.85 ? 1 : 0,
    top10 != null ? clamp(top10, 0, 100) / 100 : 0.3,
    top10 != null && top10 >= 50 ? 1 : 0,
    lp != null ? clamp(lp, 0, 100) / 100 : 0,
    lp == null ? 1 : 0,
    chain === "solana" ? 1 : 0,
    chain === "ethereum" || chain === "eth" ? 1 : 0,
  ];
}

// Chronological split: 60% train, 15% val (calibration), 25% untouched out-of-time test
const n = valid.length;
const iTrain = Math.floor(n * 0.60);
const iVal = Math.floor(n * 0.75);
const trainRows = valid.slice(0, iTrain);
const valRows = valid.slice(iTrain, iVal);
const testRows = valid.slice(iVal);

const trainCoinSet = new Set(trainRows.concat(valRows).map(r => r.chain + ":" + String(r.contract || "").toLowerCase()));
const unseenTestRows = testRows.filter(r => !trainCoinSet.has(r.chain + ":" + String(r.contract || "").toLowerCase()));
const unseenCoinCount = new Set(unseenTestRows.map(r => r.chain + ":" + String(r.contract || "").toLowerCase())).size;

// Standardize on TRAIN only
const XtrainRaw = trainRows.map(extractFeatures);
const d = FEATURE_NAMES.length;
const means = new Array(d).fill(0);
const stds = new Array(d).fill(1);
for (let j = 0; j < d; j++) {
  let s = 0;
  for (let i = 0; i < XtrainRaw.length; i++) s += XtrainRaw[i][j];
  means[j] = s / XtrainRaw.length;
  let v = 0;
  for (let i = 0; i < XtrainRaw.length; i++) v += (XtrainRaw[i][j] - means[j]) ** 2;
  stds[j] = Math.sqrt(v / XtrainRaw.length) || 1;
}
const standardize = (x) => x.map((v, j) => (v - means[j]) / stds[j]);

// L2-regularized Logistic Regression (Newton-IRLS / Batch Gradient Descent with Adam)
function fitLogReg(X, y, lambda = 10.0, epochs = 600, lr = 0.08) {
  const m = X.length;
  const p = X[0].length;
  const w = new Array(p).fill(0);
  const posRate = y.reduce((a, b) => a + b, 0) / m;
  let b = Math.log(clamp(posRate, 1e-4, 1 - 1e-4) / (1 - clamp(posRate, 1e-4, 1 - 1e-4)));
  const mw = new Array(p).fill(0), vw = new Array(p).fill(0);
  let mb = 0, vb = 0;
  const b1 = 0.9, b2 = 0.999, eps = 1e-8;
  for (let t = 1; t <= epochs; t++) {
    const gw = new Array(p).fill(0);
    let gb = 0;
    for (let i = 0; i < m; i++) {
      let z = b;
      const xi = X[i];
      for (let j = 0; j < p; j++) z += w[j] * xi[j];
      const err = sigmoid(z) - y[i];
      gb += err;
      for (let j = 0; j < p; j++) gw[j] += err * xi[j];
    }
    gb /= m;
    for (let j = 0; j < p; j++) {
      gw[j] = gw[j] / m + (lambda / m) * w[j];
      mw[j] = b1 * mw[j] + (1 - b1) * gw[j];
      vw[j] = b2 * vw[j] + (1 - b2) * gw[j] * gw[j];
      const mHat = mw[j] / (1 - b1 ** t);
      const vHat = vw[j] / (1 - b2 ** t);
      w[j] -= lr * mHat / (Math.sqrt(vHat) + eps);
    }
    mb = b1 * mb + (1 - b1) * gb;
    vb = b2 * vb + (1 - b2) * gb * gb;
    b -= lr * (mb / (1 - b1 ** t)) / (Math.sqrt(vb / (1 - b2 ** t)) + eps);
  }
  return { w, b };
}

function predictLogit(model, xs) {
  let z = model.b;
  for (let j = 0; j < model.w.length; j++) z += model.w[j] * xs[j];
  return z;
}

// Platt calibration on validation set: fit sigmoid(a * logit + c)
function fitPlatt(logits, y) {
  let a = 1.0, c = 0.0;
  const m = logits.length;
  for (let t = 1; t <= 400; t++) {
    let ga = 0, gc = 0;
    for (let i = 0; i < m; i++) {
      const p = sigmoid(a * logits[i] + c);
      const err = p - y[i];
      ga += err * logits[i];
      gc += err;
    }
    a -= 0.05 * (ga / m + 0.01 * (a - 1));
    c -= 0.05 * (gc / m);
  }
  return { a, c };
}

// Evaluation metrics
function auc(scores, y) {
  const pairs = scores.map((s, i) => [s, y[i]]).sort((a, b) => b[0] - a[0]);
  let pos = 0, neg = 0, tp = 0, fp = 0, prevS = null, prevTp = 0, prevFp = 0, area = 0;
  for (const [, yi] of pairs) { if (yi === 1) pos++; else neg++; }
  if (pos === 0 || neg === 0) return null;
  for (const [s, yi] of pairs) {
    if (prevS !== null && s !== prevS) {
      area += (fp - prevFp) * (tp + prevTp) / 2;
      prevTp = tp; prevFp = fp;
    }
    if (yi === 1) tp++; else fp++;
    prevS = s;
  }
  area += (fp - prevFp) * (tp + prevTp) / 2;
  return area / (pos * neg);
}

function brier(probs, y) {
  let s = 0;
  for (let i = 0; i < y.length; i++) s += (probs[i] - y[i]) ** 2;
  return s / y.length;
}

function brierSkill(probs, y) {
  const pBar = y.reduce((a, b) => a + b, 0) / y.length;
  const bsRef = pBar * (1 - pBar);
  if (bsRef === 0) return 0;
  return 1 - brier(probs, y) / bsRef;
}

function ece(probs, y, bins = 10) {
  let err = 0;
  const m = y.length;
  for (let b = 0; b < bins; b++) {
    const lo = b / bins, hi = (b + 1) / bins;
    let cnt = 0, sumP = 0, sumY = 0;
    for (let i = 0; i < m; i++) {
      if (probs[i] >= lo && (b === bins - 1 ? probs[i] <= hi : probs[i] < hi)) {
        cnt++; sumP += probs[i]; sumY += y[i];
      }
    }
    if (cnt > 0) err += (cnt / m) * Math.abs(sumP / cnt - sumY / cnt);
  }
  return err;
}

const Xtrain = XtrainRaw.map(standardize);
const Xval = valRows.map(r => standardize(extractFeatures(r)));
const Xtest = testRows.map(r => standardize(extractFeatures(r)));
const Xunseen = unseenTestRows.map(r => standardize(extractFeatures(r)));

function trainAndEvalHead(name, labelFn, lambda = 15.0) {
  const yTrain = trainRows.map(labelFn);
  const yVal = valRows.map(labelFn);
  const yTest = testRows.map(labelFn);
  const yUnseen = unseenTestRows.map(labelFn);

  const model = fitLogReg(Xtrain, yTrain, lambda);
  const valLogits = Xval.map(x => predictLogit(model, x));
  const platt = fitPlatt(valLogits, yVal);

  const pred = (X) => X.map(x => sigmoid(platt.a * predictLogit(model, x) + platt.c));
  const pTest = pred(Xtest);
  const pUnseen = pred(Xunseen);

  const res = {
    name,
    base_rate_train: +(yTrain.reduce((a,b)=>a+b,0)/yTrain.length).toFixed(4),
    base_rate_test: +(yTest.reduce((a,b)=>a+b,0)/yTest.length).toFixed(4),
    oot_test: {
      n: yTest.length,
      auc: +(auc(pTest, yTest) ?? 0).toFixed(4),
      brier: +brier(pTest, yTest).toFixed(4),
      brier_skill: +brierSkill(pTest, yTest).toFixed(4),
      ece: +ece(pTest, yTest).toFixed(4),
    },
    unseen_coins_test: {
      n: yUnseen.length,
      unique_coins: unseenCoinCount,
      base_rate: +(yUnseen.reduce((a,b)=>a+b,0)/Math.max(1, yUnseen.length)).toFixed(4),
      auc: +(auc(pUnseen, yUnseen) ?? 0).toFixed(4),
      brier: +brier(pUnseen, yUnseen).toFixed(4),
      brier_skill: +brierSkill(pUnseen, yUnseen).toFixed(4),
      ece: +ece(pUnseen, yUnseen).toFixed(4),
    },
    model,
    platt,
    pTest,
    pUnseen,
  };
  return res;
}

const headBad  = trainAndEvalHead("bad_60m (loss or dead)", r => (r.outcome === "loss" || r.outcome === "dead") ? 1 : 0, 20.0);
const headWin  = trainAndEvalHead("win_60m (+25% before -15%)", r => r.outcome === "win" ? 1 : 0, 20.0);
const headDead = trainAndEvalHead("dead_60m (rug/liq-50%/price-70%)", r => r.outcome === "dead" ? 1 : 0, 30.0);

console.log("=== DATASET SPLIT ===");
console.log(`Total non-censored: ${n} | Train: ${trainRows.length} (${trainRows[0].scan_t0.slice(0,10)}..${trainRows.at(-1).scan_t0.slice(0,10)})`);
console.log(`Val (Platt):        ${valRows.length} (${valRows[0].scan_t0.slice(0,10)}..${valRows.at(-1).scan_t0.slice(0,10)})`);
console.log(`Test (OOT):         ${testRows.length} (${testRows[0].scan_t0.slice(0,10)}..${testRows.at(-1).scan_t0.slice(0,10)})`);
console.log(`Unseen-coin Test:   ${unseenTestRows.length} snapshots across ${unseenCoinCount} brand-new coins`);

for (const h of [headBad, headWin, headDead]) {
  console.log(`\n=== HEAD: ${h.name} ===`);
  console.log("  OOT Test (all):    ", JSON.stringify(h.oot_test));
  console.log("  OOT Unseen Coins:  ", JSON.stringify(h.unseen_coins_test));
}

// Baseline vs Calibrated v3 comparison on untouched OOT Test Set
// Baseline 1: Current anAnalyze ranking = sort by [completeness_pct DESC, -missing_core.length, entry_liquidity DESC]
const baselineRankScore = (r) => {
  const miss = (() => { try { return JSON.parse(r.missing_core || "[]").length; } catch { return 0; } })();
  return (r.completeness_pct || 0) * 1e9 - miss * 1e7 + (r.entry_liquidity || 0);
};
// Baseline 2: Current Scanner400 risk_score proxy (liquidity<1k/10k + missing checks)
const baselineRiskProxy = (r) => {
  const miss = (() => { try { return JSON.parse(r.missing_core || "[]").length; } catch { return 0; } })();
  const liq = r.entry_liquidity || 0;
  return Math.min(100, Math.round((liq < 1000 ? 20 : liq < 10000 ? 8 : 0) + miss * 3 + (r.holdersTop10Pct > 50 ? 18 : 0)));
};

const yBadTest = testRows.map(r => (r.outcome === "loss" || r.outcome === "dead") ? 1 : 0);
const yWinTest = testRows.map(r => r.outcome === "win" ? 1 : 0);
const yDeadTest = testRows.map(r => r.outcome === "dead" ? 1 : 0);

const baseRiskScores = testRows.map(baselineRiskProxy);
const baseOppScores = testRows.map(baselineRankScore);

console.log("\n=== BEFORE vs AFTER ON UNTOUCHED OUT-OF-TIME TEST (n=" + testRows.length + ") ===");
console.log(`Bad (Loss+Dead) ROC-AUC:  Baseline=${auc(baseRiskScores, yBadTest).toFixed(4)}  ->  Calibrated v3=${headBad.oot_test.auc.toFixed(4)}`);
console.log(`Dead (Rug)      ROC-AUC:  Baseline=${auc(baseRiskScores, yDeadTest).toFixed(4)}  ->  Calibrated v3=${headDead.oot_test.auc.toFixed(4)}`);
console.log(`Win (+25%)      ROC-AUC:  Baseline=${auc(baseOppScores, yWinTest).toFixed(4)}  ->  Calibrated v3=${headWin.oot_test.auc.toFixed(4)}`);

// Risk Tier Calibration Table on OOT Test Set
console.log("\n=== CALIBRATED RISK TIERS ON OOT TEST SET ===");
const tiers = [
  ["LOW RISK    (P(bad) < 0.08)",  (i) => headBad.pTest[i] < 0.08],
  ["MODERATE    (0.08 - 0.20)",    (i) => headBad.pTest[i] >= 0.08 && headBad.pTest[i] < 0.20],
  ["ELEVATED    (0.20 - 0.35)",    (i) => headBad.pTest[i] >= 0.20 && headBad.pTest[i] < 0.35],
  ["HIGH RISK   (P(bad) >= 0.35)", (i) => headBad.pTest[i] >= 0.35],
];
for (const [label, fn] of tiers) {
  const idxs = testRows.map((_, i) => i).filter(fn);
  const cnt = idxs.length;
  const predBad = cnt ? idxs.reduce((a, i) => a + headBad.pTest[i], 0) / cnt : 0;
  const actBad = cnt ? idxs.reduce((a, i) => a + yBadTest[i], 0) / cnt : 0;
  const actDead = cnt ? idxs.reduce((a, i) => a + yDeadTest[i], 0) / cnt : 0;
  const actWin = cnt ? idxs.reduce((a, i) => a + yWinTest[i], 0) / cnt : 0;
  const avgChg = cnt ? idxs.reduce((a, i) => a + (testRows[i].chg_pct || 0), 0) / cnt : 0;
  console.log(`${label.padEnd(30)} n=${String(cnt).padStart(4)} | predBad=${(100*predBad).toFixed(1).padStart(5)}% | actualBad=${(100*actBad).toFixed(1).padStart(5)}% | actualDead=${(100*actDead).toFixed(1).padStart(4)}% | actualWin=${(100*actWin).toFixed(1).padStart(5)}% | avgChg=${avgChg>=0?"+":""}${avgChg.toFixed(2)}%`);
}

// Top-20% Opportunity Ranking: Baseline anAnalyze vs Calibrated v3 (EV-adjusted)
const evScores = testRows.map((_, i) => {
  const pW = headWin.pTest[i];
  const pB = headBad.pTest[i];
  const pD = headDead.pTest[i];
  // Expected 60m return proxy using empirical train magnitudes (+35 win, -26 loss, -72 dead)
  return 35 * pW - 26 * Math.max(0, pB - pD) - 72 * pD;
});

function evalTopK(name, scores, kPct) {
  const k = Math.max(1, Math.floor(testRows.length * kPct));
  const idxs = scores.map((s, i) => [s, i]).sort((a, b) => b[0] - a[0]).slice(0, k).map(x => x[1]);
  const w = idxs.filter(i => yWinTest[i] === 1).length;
  const b = idxs.filter(i => yBadTest[i] === 1).length;
  const d = idxs.filter(i => yDeadTest[i] === 1).length;
  const avgChg = idxs.reduce((a, i) => a + (testRows[i].chg_pct || 0), 0) / k;
  console.log(`${name.padEnd(40)} top ${Math.round(kPct*100)}% (n=${k}): win=${(100*w/k).toFixed(1)}% | bad=${(100*b/k).toFixed(1)}% | dead=${(100*d/k).toFixed(1)}% | avgChg=${avgChg>=0?"+":""}${avgChg.toFixed(2)}%`);
}

console.log("\n=== TOP-RANKED COINS: BASELINE vs CALIBRATED v3 (OOT TEST) ===");
evalTopK("Baseline anAnalyze (comp+liq)", baseOppScores, 0.15);
evalTopK("Calibrated v3 P(win) rank", headWin.pTest, 0.15);
evalTopK("Calibrated v3 EV-adjusted rank", evScores, 0.15);
evalTopK("Calibrated v3 Safe-Alpha (P(bad)<0.20)", testRows.map((_, i) => headBad.pTest[i] < 0.20 ? headWin.pTest[i] : -1), 0.15);

// High-risk filter evaluation (suppressing coins with P(bad) >= 0.30)
const keptIdxs = testRows.map((_, i) => i).filter(i => headBad.pTest[i] < 0.30);
const flaggedIdxs = testRows.map((_, i) => i).filter(i => headBad.pTest[i] >= 0.30);
const badCaptured = flaggedIdxs.filter(i => yBadTest[i] === 1).length;
const totalBad = yBadTest.reduce((a, b) => a + b, 0);
const deadCaptured = flaggedIdxs.filter(i => yDeadTest[i] === 1).length;
const totalDead = yDeadTest.reduce((a, b) => a + b, 0);
console.log("\n=== HIGH-RISK GUARDRAIL (P(bad) >= 0.30) ON OOT TEST ===");
console.log(`Flagged as High-Risk: ${flaggedIdxs.length}/${testRows.length} (${(100*flaggedIdxs.length/testRows.length).toFixed(1)}%)`);
console.log(`Captures ${badCaptured}/${totalBad} (${(100*badCaptured/totalBad).toFixed(1)}%) of all Loss+Dead events; ${deadCaptured}/${totalDead} (${(100*deadCaptured/Math.max(1,totalDead)).toFixed(1)}%) of all Dead/Rug events`);
console.log(`Remaining PASS-Clear bad rate drops from ${(100*totalBad/testRows.length).toFixed(1)}% -> ${(100*keptIdxs.filter(i=>yBadTest[i]===1).length/keptIdxs.length).toFixed(1)}%`);
console.log(`Remaining PASS-Clear dead rate drops from ${(100*totalDead/testRows.length).toFixed(1)}% -> ${(100*keptIdxs.filter(i=>yDeadTest[i]===1).length/keptIdxs.length).toFixed(1)}%`);

// Top feature weights for Bad head
console.log("\n=== TOP FEATURE WEIGHTS (Bad_60m standardized) ===");
const weightsBad = FEATURE_NAMES.map((fn, j) => ({ feature: fn, w: +headBad.model.w[j].toFixed(3) })).sort((a, b) => Math.abs(b.w) - Math.abs(a.w));
for (const x of weightsBad.slice(0, 10)) console.log(`  ${x.feature.padEnd(22)} ${x.w >= 0 ? "+" : ""}${x.w}`);

// Save portable JSON model artifact
const gateG4BadPass = headBad.oot_test.auc >= 0.65 && headBad.oot_test.brier_skill > 0 && headBad.oot_test.ece < 0.05 && headBad.unseen_coins_test.unique_coins >= 30 && headBad.unseen_coins_test.auc >= 0.65;
const gateG4WinPass = headWin.oot_test.auc >= 0.65 && headWin.oot_test.brier_skill > 0 && headWin.oot_test.ece < 0.05 && headWin.unseen_coins_test.unique_coins >= 30 && headWin.unseen_coins_test.auc >= 0.65;

const artifact = {
  model_version: "analyzer-calibrated-v3.0-2026-12-27",
  trained_at: new Date().toISOString(),
  data_source: "ANALYZER_DB (an_snapshots JOIN an_outcomes, non-censored, Alpha World new-coin lane ONLY)",
  horizon_min: 60,
  split: {
    total_non_censored: n,
    train_n: trainRows.length,
    val_n: valRows.length,
    test_oot_n: testRows.length,
    unseen_coins_test_n: unseenTestRows.length,
    unseen_unique_coins: unseenCoinCount,
    train_range: [trainRows[0].scan_t0, trainRows.at(-1).scan_t0],
    test_range: [testRows[0].scan_t0, testRows.at(-1).scan_t0],
  },
  gate_g4: {
    risk_head_pass: gateG4BadPass,
    win_head_pass: gateG4WinPass,
    criteria: "OOT AUC >= 0.65, Brier Skill > 0, ECE < 0.05, Unseen-coin ESS >= 30 & Unseen-coin AUC >= 0.65",
  },
  feature_names: FEATURE_NAMES,
  scaler: { means: means.map(v => +v.toFixed(6)), stds: stds.map(v => +v.toFixed(6)) },
  heads: {
    bad_60m: { w: headBad.model.w.map(v => +v.toFixed(6)), b: +headBad.model.b.toFixed(6), platt: { a: +headBad.platt.a.toFixed(6), c: +headBad.platt.c.toFixed(6) }, metrics: { oot_test: headBad.oot_test, unseen_coins_test: headBad.unseen_coins_test } },
    win_60m: { w: headWin.model.w.map(v => +v.toFixed(6)), b: +headWin.model.b.toFixed(6), platt: { a: +headWin.platt.a.toFixed(6), c: +headWin.platt.c.toFixed(6) }, metrics: { oot_test: headWin.oot_test, unseen_coins_test: headWin.unseen_coins_test } },
    dead_60m: { w: headDead.model.w.map(v => +v.toFixed(6)), b: +headDead.model.b.toFixed(6), platt: { a: +headDead.platt.a.toFixed(6), c: +headDead.platt.c.toFixed(6) }, metrics: { oot_test: headDead.oot_test, unseen_coins_test: headDead.unseen_coins_test } },
  },
};
fs.writeFileSync(OUT_MODEL_PATH, JSON.stringify(artifact, null, 2));
console.log("\nSaved calibrated model artifact ->", OUT_MODEL_PATH);
console.log("Gate G4 audit:", JSON.stringify(artifact.gate_g4));
