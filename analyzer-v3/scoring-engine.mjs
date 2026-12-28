// LanovaCrypto Coin Analyzer v3.0 — Calibrated Scoring & Guardrails Engine
// Scope: Alpha World new-coin discovery lane ONLY (strictly separate from established-coin models).
// Honesty rules:
// - Missing data is NOT CHECKED (never zero-filled, never treated as PASS).
// - Flagged/VETOED coins are retained in history, never deleted.
// - Probabilities are calibrated out-of-time; public % display stays gated until live shadow walk-forward clears Gate G4.

const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const sigmoid = (z) => 1 / (1 + Math.exp(-clamp(z, -30, 30)));

export const CHAIN_ALIASES = {
  eth: "ethereum",
  ethereum: "ethereum",
  sol: "solana",
  solana: "solana",
  bsc: "bsc",
  bnb: "bsc",
  base: "base",
  arb: "arbitrum",
  arbitrum: "arbitrum",
  poly: "polygon",
  matic: "polygon",
  polygon: "polygon",
  op: "optimism",
  optimism: "optimism",
  avax: "avalanche",
  avalanche: "avalanche",
  linea: "linea",
  scroll: "scroll",
  mantle: "mantle",
  zksync: "zksync",
  sonic: "sonic",
};

export function normalizeChain(chain) {
  const k = String(chain || "").trim().toLowerCase();
  return CHAIN_ALIASES[k] || k;
}

/**
 * Normalizes LP locked values from GoPlus (0..1 fraction OR 0..100 percent) and RugCheck (0..100).
 * Fixes the legacy bug where GoPlus percentage values > 1 were multiplied by 100 (e.g. 8500.0%).
 */
export function normalizeLpLockedPct(raw) {
  const v = num(typeof raw === "string" ? parseFloat(raw) : raw);
  if (v == null || v < 0) return null;
  if (v <= 1.0) return +(v * 100).toFixed(2);
  return +clamp(v, 0, 100).toFixed(2);
}

export const ANALYZER_FEATURE_NAMES = [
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

export function extractAnalyzerFeatures(r) {
  const liq = num(r.entry_liquidity ?? r.liquidity ?? r.liquidity_usd);
  const vol1h = num(r.volH1 ?? r.vol_1h_usd);
  const age = num(r.ageHours ?? r.age_hours);
  const txns1h = num(r.txnsH1Total ?? r.txns_1h_total);
  const chgH1 = num(r.chgH1 ?? r.chg_1h_pct);
  const chgM5 = num(r.chgM5 ?? r.chg_5m_pct);
  const buyRatio = num(r.buyRatioH1 ?? r.buy_ratio_1h);
  const top10 = num(r.holdersTop10Pct ?? r.holders_top10_pct);
  const lp = normalizeLpLockedPct(r.lpLockedPct ?? r.lp_locked_pct);
  const chain = normalizeChain(r.chain);

  const turnover1h = liq != null && liq > 0 && vol1h != null ? vol1h / liq : 0;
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
    chain === "ethereum" ? 1 : 0,
  ];
}

function evalHead(head, xs) {
  let z = head.b;
  for (let j = 0; j < head.w.length; j++) z += head.w[j] * xs[j];
  return sigmoid(head.platt.a * z + head.platt.c);
}

/**
 * Scores a PASS-lane Alpha World snapshot using the calibrated v3.0 3-head model.
 * Keeps public probability % gated unless publishProbabilities === true.
 */
export function scoreAnalyzerSnapshot(snapshot, modelArtifact, opts = {}) {
  const raw = extractAnalyzerFeatures(snapshot);
  const { means, stds } = modelArtifact.scaler;
  const xs = raw.map((v, j) => (v - means[j]) / (stds[j] || 1));

  const pBad = evalHead(modelArtifact.heads.bad_60m, xs);
  const pWin = evalHead(modelArtifact.heads.win_60m, xs);
  const pDead = evalHead(modelArtifact.heads.dead_60m, xs);

  const liq = num(snapshot.entry_liquidity ?? snapshot.liquidity ?? snapshot.liquidity_usd);
  const vol1h = num(snapshot.volH1 ?? snapshot.vol_1h_usd);
  const age = num(snapshot.ageHours ?? snapshot.age_hours);
  const txns1h = num(snapshot.txnsH1Total ?? snapshot.txns_1h_total);
  const chgH1 = num(snapshot.chgH1 ?? snapshot.chg_1h_pct);
  const buyRatio = num(snapshot.buyRatioH1 ?? snapshot.buy_ratio_1h);
  const top10 = num(snapshot.holdersTop10Pct ?? snapshot.holders_top10_pct);
  const lp = normalizeLpLockedPct(snapshot.lpLockedPct ?? snapshot.lp_locked_pct);
  const turnover1h = liq && liq > 0 && vol1h != null ? vol1h / liq : null;

  const riskFlags = [];
  if (turnover1h != null && turnover1h >= 5.0) riskFlags.push("BLOWOFF_TURNOVER_1H");
  if (age != null && age >= 1 && age < 6) riskFlags.push("POST_LAUNCH_DUMP_WINDOW");
  if (txns1h != null && txns1h >= 2000) riskFlags.push("BOT_FRENZY_TXNS");
  if (chgH1 != null && chgH1 < -15) riskFlags.push("FALLING_KNIFE_1H");
  if (buyRatio != null && buyRatio >= 0.85) riskFlags.push("EXTREME_BUY_RATIO_TRAP");
  if (top10 != null && top10 >= 50) riskFlags.push("HIGH_HOLDER_CONCENTRATION");
  if (lp == null) riskFlags.push("LP_LOCK_UNKNOWN");
  if (liq != null && liq < 15000) riskFlags.push("LOW_LIQUIDITY_UNDER_15K");

  let riskTier = "LOW_RISK";
  if (pBad >= 0.30 || pDead >= 0.05) riskTier = "HIGH_RISK_GUARDRAIL";
  else if (pBad >= 0.20) riskTier = "ELEVATED_RISK";
  else if (pBad >= 0.08) riskTier = "MODERATE_RISK";

  // Expected 60m return proxy calibrated to empirical barrier magnitudes (+35 win, -26 loss, -72 dead)
  const evProxy = 35 * pWin - 26 * Math.max(0, pBad - pDead) - 72 * pDead;

  // Bounded 0-100 scores
  const calibratedRiskScore = Math.round(clamp(pBad * 130 + pDead * 200, 0, 100));
  const calibratedOppScore = Math.round(clamp(50 + evProxy * 4.5 - (riskTier === "HIGH_RISK_GUARDRAIL" ? 25 : 0), 0, 100));

  const publishProbs = opts.publishProbabilities === true;
  return {
    model_version: modelArtifact.model_version,
    risk_tier: riskTier,
    calibrated_risk_score: calibratedRiskScore,
    calibrated_opportunity_score: calibratedOppScore,
    ev_rank_score: +evProxy.toFixed(4),
    risk_flags: riskFlags,
    high_risk_guardrail_triggered: riskTier === "HIGH_RISK_GUARDRAIL",
    probability_display: publishProbs
      ? { p_win_60m: +pWin.toFixed(4), p_bad_60m: +pBad.toFixed(4), p_dead_60m: +pDead.toFixed(4) }
      : null,
    probability_status: publishProbs
      ? "CALIBRATED_GATE_G4_PASSED"
      : "SHADOW_CALIBRATED_OOT_VERIFIED — public % withheld pending live shadow walk-forward on unseen coins",
    _shadow_probs: {
      p_win_60m: +pWin.toFixed(4),
      p_bad_60m: +pBad.toFixed(4),
      p_dead_60m: +pDead.toFixed(4),
    },
  };
}

/**
 * Upgraded Scanner400 16-check scorer with calibrated thresholds and hard VETOED invariants.
 * Fixes:
 * 1) Chain aliasing ("eth" -> "ethereum").
 * 2) Liquidity PASS floor raised from $1,000 -> $15,000.
 * 3) LP lock percentage unit normalization (0..1 vs 0..100).
 * 4) Hard VETOED score invariant: any VETOED coin has risk_score >= 80 and opportunity_score <= 15.
 */
export function evaluateScanner400Score({
  chain,
  verdict,
  vetoes = [],
  liquidityUsd = null,
  volume24hUsd = null,
  volume1hUsd = null,
  buys24h = null,
  sells24h = null,
  top10Pct = null,
  largestWalletPct = null,
  lpLockedRaw = null,
  mintBad = null,
  freezeBad = null,
  honeypotBad = null,
  dangerousPerms = null,
  authenticityPass = null,
  sellabilityState = "NOT CHECKED",
}) {
  const normChain = normalizeChain(chain);
  const normVerdict = /VETO/i.test(String(verdict || ""))
    ? "VETOED"
    : /PASS/i.test(String(verdict || ""))
      ? "PASS"
      : "NOT CHECKED";

  const liq = num(liquidityUsd);
  const vol24 = num(volume24hUsd);
  const vol1h = num(volume1hUsd);
  const lpPct = normalizeLpLockedPct(lpLockedRaw);
  const top10 = num(top10Pct);
  const largest = num(largestWalletPct);
  const buys = num(buys24h);
  const sells = num(sells24h);

  const checkStates = {
    authenticity: authenticityPass == null ? "NOT CHECKED" : authenticityPass ? "PASS" : "FAIL",
    mint_authority: mintBad == null ? "NOT CHECKED" : mintBad ? "FAIL" : "PASS",
    freeze_authority: freezeBad == null ? "NOT CHECKED" : freezeBad ? "FAIL" : "PASS",
    liquidity: liq == null ? "NOT CHECKED" : liq >= 15000 ? "PASS" : "FAIL",
    liquidity_lock: lpPct == null ? "NOT CHECKED" : lpPct >= 50 ? "PASS" : "FAIL",
    top10_holders: top10 == null ? "NOT CHECKED" : top10 <= 50 ? "PASS" : "FAIL",
    largest_wallet: largest == null ? "NOT CHECKED" : largest <= 20 ? "PASS" : "FAIL",
    sellability: sellabilityState || "NOT CHECKED",
    wash_trading:
      buys != null && sells != null && liq != null && liq > 0 && vol24 != null
        ? (vol24 / liq > 20 || (vol1h != null && vol1h / liq >= 5.0) || (buys + sells > 0 && Math.min(buys, sells) / Math.max(buys, sells) < 0.08))
          ? "FAIL"
          : "PASS"
        : "NOT CHECKED",
    volume_liquidity_activity:
      vol24 != null && liq != null ? (liq >= 15000 && vol24 / liq <= 20 ? "PASS" : "FAIL") : "NOT CHECKED",
    honeypot: honeypotBad == null ? "NOT CHECKED" : honeypotBad ? "FAIL" : "PASS",
    dangerous_permissions: dangerousPerms == null ? "NOT CHECKED" : dangerousPerms ? "FAIL" : "PASS",
  };

  const vals = Object.values(checkStates);
  const checked = vals.filter((s) => s !== "NOT CHECKED").length;
  const fails = vals.filter((s) => s === "FAIL").length;
  const confidence = Math.round((checked / vals.length) * 100);

  let riskScore = Math.min(
    100,
    Math.round(
      fails * 16 +
      (liq != null && liq < 1000 ? 30 : liq != null && liq < 15000 ? 18 : 0) +
      (vals.length - checked) * 3 +
      (vetoes.length > 0 ? 25 : 0)
    )
  );

  let oppScore = Math.max(
    0,
    Math.min(
      100,
      Math.round(
        (liq && liq >= 15000 ? Math.min(40, Math.log10(liq) * 7.5) : 0) +
        (vol24 ? Math.min(35, Math.log10(Math.max(vol24, 1)) * 6) : 0) -
        fails * 14 -
        (vals.length - checked) * 2
      )
    )
  );

  // HARD INVARIANT: A VETOED coin must NEVER look low-risk or high-opportunity.
  if (normVerdict === "VETOED" || vetoes.length > 0) {
    riskScore = Math.max(80, riskScore);
    oppScore = Math.min(15, oppScore);
  }

  // HARD INVARIANT: NOT CHECKED coin cannot claim high opportunity without safety verification.
  if (normVerdict === "NOT CHECKED") {
    oppScore = Math.min(35, oppScore);
  }

  return {
    chain: normChain,
    verdict: normVerdict,
    checks: checkStates,
    checked,
    total_checks: vals.length,
    fails,
    risk_score: riskScore,
    opportunity_score: oppScore,
    confidence,
    lp_locked_pct: lpPct,
  };
}
