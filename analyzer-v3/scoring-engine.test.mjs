import assert from "node:assert/strict";
import fs from "node:fs";
import {
  normalizeChain,
  normalizeLpLockedPct,
  scoreAnalyzerSnapshot,
  evaluateScanner400Score,
} from "./scoring-engine.mjs";

const model = JSON.parse(fs.readFileSync(new URL("./calibrated_model_v3.json", import.meta.url), "utf8"));

// 1. Chain normalization
assert.equal(normalizeChain("eth"), "ethereum");
assert.equal(normalizeChain("ETH"), "ethereum");
assert.equal(normalizeChain("sol"), "solana");
assert.equal(normalizeChain("matic"), "polygon");
assert.equal(normalizeChain("base"), "base");

// 2. LP lock unit normalization (fixes 8500% bug)
assert.equal(normalizeLpLockedPct(0.85), 85);
assert.equal(normalizeLpLockedPct(85), 85);
assert.equal(normalizeLpLockedPct("0.995"), 99.5);
assert.equal(normalizeLpLockedPct(null), null);

// 3. Scanner400 hard VETOED invariant (fixes VETOED with risk=24, opp=67 bug)
const vetoed = evaluateScanner400Score({
  chain: "eth",
  verdict: "VETOED",
  vetoes: ["honeypot"],
  liquidityUsd: 250000,
  volume24hUsd: 1000000,
  honeypotBad: true,
});
assert.equal(vetoed.chain, "ethereum");
assert.ok(vetoed.risk_score >= 80, `Expected VETOED risk_score >= 80, got ${vetoed.risk_score}`);
assert.ok(vetoed.opportunity_score <= 15, `Expected VETOED opp_score <= 15, got ${vetoed.opportunity_score}`);

// 4. Scanner400 raised liquidity floor ($1,200 must FAIL, $20,000 PASS)
const microLiq = evaluateScanner400Score({ chain: "solana", verdict: "PASS", liquidityUsd: 1200, volume24hUsd: 5000 });
assert.equal(microLiq.checks.liquidity, "FAIL");
const healthyLiq = evaluateScanner400Score({ chain: "solana", verdict: "PASS", liquidityUsd: 20000, volume24hUsd: 40000 });
assert.equal(healthyLiq.checks.liquidity, "PASS");

// 5. Missing data remains NOT CHECKED
const sparse = evaluateScanner400Score({ chain: "base", verdict: "NOT CHECKED" });
assert.equal(sparse.checks.liquidity, "NOT CHECKED");
assert.equal(sparse.checks.honeypot, "NOT CHECKED");
assert.ok(sparse.opportunity_score <= 35);

// 6. Calibrated v3 scoring: blow-off trap vs healthy coin + latency benchmark
const blowoffTrap = scoreAnalyzerSnapshot({
  chain: "solana",
  entry_liquidity: 18000,
  volH1: 180000,
  ageHours: 2.5,
  txnsH1Total: 4200,
  chgH1: -22,
  chgM5: -8,
  buyRatioH1: 0.91,
  holdersTop10Pct: 58,
  lpLockedPct: null,
}, model);
assert.equal(blowoffTrap.risk_tier, "HIGH_RISK_GUARDRAIL");
assert.ok(blowoffTrap.risk_flags.includes("BLOWOFF_TURNOVER_1H"));
assert.ok(blowoffTrap.risk_flags.includes("POST_LAUNCH_DUMP_WINDOW"));
assert.ok(blowoffTrap.risk_flags.includes("LP_LOCK_UNKNOWN"));
assert.equal(blowoffTrap.probability_display, null); // gated by default

const calmCoin = scoreAnalyzerSnapshot({
  chain: "solana",
  entry_liquidity: 350000,
  volH1: 15000,
  ageHours: 300,
  txnsH1Total: 80,
  chgH1: 3.5,
  chgM5: 0.4,
  buyRatioH1: 0.56,
  holdersTop10Pct: 18,
  lpLockedPct: 95,
}, model);
assert.equal(calmCoin.risk_tier, "LOW_RISK");
assert.ok(calmCoin.calibrated_risk_score < blowoffTrap.calibrated_risk_score);

// 7. Inference latency check on 2,000 coins
const t0 = performance.now();
for (let i = 0; i < 2000; i++) scoreAnalyzerSnapshot({ chain: "solana", entry_liquidity: 45000, volH1: 25000, ageHours: 12, txnsH1Total: 300, chgH1: 8, chgM5: 1, buyRatioH1: 0.62, holdersTop10Pct: 24, lpLockedPct: 80 }, model);
const elapsedMs = performance.now() - t0;
console.log(`ALL TESTS PASSED! Inference latency: ${(elapsedMs / 2000).toFixed(4)} ms/coin (${elapsedMs.toFixed(1)} ms for 2,000 coins)`);
