# LanovaCrypto Coin Analyzer v3.0 — Audit, Calibration & Worker Patch Plan

**Branch:** `feat/analyzer-calibration` (Development branch — **NOT deployed to Cloudflare production**)  
**Date:** 2026-12-27 (CST / America/Chicago)  
**Scope:** Alpha World new-coin Analyzer & Scanner400 (`ANALYZER_DB: 476082fe-8945-4cb6-9e29-7894c71510ff`). Established-coin prediction models (`PREDICT_DB`) remain strictly separate.

---

## 1. Live System Audit Findings (Verified on Production D1 & Workers)

1. **`lanova-ads-inject` (`anAnalyze`, `an_snapshots`, `an_outcomes`):**
   - Actively collecting snapshots every 5 minutes: **10,737** snapshots, **9,862** labeled +60m outcomes (**8,669** non-censored across **366** unique coins), plus **3,850** +4h/+24h outcomes.
   - **Critical gap:** `anAnalyze()` currently performs **no calibrated scoring** — it ranks PASS coins purely by `[completeness_pct DESC, -missing_core, liquidity DESC]` and hardcodes `calibration_gate.gate_g4_pass = false`. On the untouched out-of-time test set, that baseline ranking has a **0.2267 ROC-AUC for +25% wins** (inverted: sleepy high-liquidity coins timeout 98% of the time!).
2. **`lanova-developers-mcp` (`analyzer_scoreboard` tool):**
   - **Live 404 bug:** Calling `analyzer_scoreboard` on `https://lanovacrypto.com/mcp` proxies to `https://lanovacrypto.com/api/v1/scoreboard`, which returns **HTTP 404 Not Found**.
3. **`lanova-scanner300-gateway` (Scanner400 16-check scoring engine):**
   - **VETOED score inversion bug:** Live `scanner400_coins` contains VETOED tokens with `risk_score = 24` and `opportunity_score = 67`.
   - **Chain alias mismatch:** `scanner400_coins` splits Ethereum into `"eth"` (738 rows) and `"ethereum"` (50 rows), breaking `CHAIN_ID` lookups and cross-table joins.
   - **Liquidity PASS floor too low:** `liquidity >= $1,000` currently passes, exposing users to extreme micro-pool slippage/rugs.
   - **`lpLocked` unit bug:** GoPlus `lp_holders` percentages > 1 are multiplied by 100 in display strings.
   - **Empty flip-tracking tables:** `coin_last_verdict` (0 rows) and `verdict_flips` (0 rows) are currently unpopulated.
   - **High NOT CHECKED rate:** ~262/400 coins (66%) per scan end up `NOT CHECKED` with 44–55 upstream errors and 83–249s run durations.
4. **`lanova-check-queue`:**
   - **15,277** rows stuck in `status = 'pending'` (`verdict = 'NOT CHECKED'`), processing 40/5m with **~93% error rate** (39 errors / 42 calls in the latest run) due to `"eth"` alias mismatch, unsupported chains sent to EVM aggregators, and hardcoded `srcDecimals=18` on ParaSwap/OpenOcean quotes.
   - *(Note: `pass = 0` in `check_queue` is intentional by design due to its shadow rule: VETOED on evidence else NOT CHECKED, never PASS.)*
5. **`/trade/` Quote Engine (Quick Check):**
   - `https://lanovacrypto.com/trade/` returns **HTTP 200** (144,811 bytes) with Jupiter and LI.FI integrations wired through Lanova's backend routes.

---

## 2. Verified Out-of-Time Calibration Results (Backtest on Real `ANALYZER_DB` Data)

> **Label:** All metrics below are **strictly chronological out-of-time backtest/calibration results** on real `an_snapshots JOIN an_outcomes` data (non-censored, `n = 8,669`), NOT live production trading results.
> - **Train:** `n = 5,201` (2026-12-16 to 2026-12-24)
> - **Validation (Platt calibration):** `n = 1,300` (2026-12-24 to 2026-12-25)
> - **Untouched Out-of-Time Test:** `n = 2,168` (2026-12-25 to 2026-12-28)
> - **Unseen-Coin-Only Test (brand-new launches never in Train/Val):** `n = 598` across **77 unique coins**

| Metric (Untouched OOT Test, n=2,168) | Current Baseline | Calibrated Analyzer v3.0 | Delta |
|---|---:|---:|---:|
| **Bad (Loss + Dead) ROC-AUC** | 0.4430 | **0.8885** | +0.4455 |
| **Dead (Rug / -50% liq / -70% px) ROC-AUC** | 0.4578 | **0.8329** | +0.3751 |
| **Win (+25% before -15%) ROC-AUC** | 0.2267 | **0.9018** | +0.6751 |
| **Bad Brier Skill Score / ECE** | N/A (uncalibrated) | **+0.2392 / 0.0343** | Calibrated |
| **Win Brier Skill Score / ECE** | N/A (uncalibrated) | **+0.1683 / 0.0189** | Calibrated |
| **Unseen-Coin Bad / Win / Dead AUC (77 coins)** | — | **0.7915 / 0.8131 / 0.7587** | Strong generalization |
| **Top-15% Rank Win Rate / Avg 60m Return** | 0.6% / -0.37% | **10.8% / +1.16%** (EV rank) | 18x win lift |
| **High-Risk Guardrail (`P(bad) >= 0.30`)** | None | Flags **17.3%** -> captures **67.1%** of Loss+Dead & **60.0%** of Dead/Rugs; cuts remaining bad rate **11.1% -> 4.4%** | Major risk cut |
| **Inference Latency (Node/Worker)** | — | **0.004 ms / coin** | Zero-dep, instant |

### Honest Caveat on Gate G4 & Public Probability Display
- While OOT overall ECE is `0.0343` (Bad) and `0.0189` (Win), **Unseen-Coin `bad_60m` ECE is `0.0684`** (slightly above the 0.05 target because brand-new coins have a higher 24.9% bad base rate vs 11.1% overall).
- **Recommendation:** Deploy v3.0 first with **calibrated risk tiers, risk/opportunity scores, EV ranking, and explicit risk flags** live, while keeping raw public `%` probabilities gated (`publishProbabilities: false`) for a **7-day live shadow walk-forward** on unseen launches until unseen-coin ECE drops below `0.05`.

---

## 3. Exact Production Deployment Checklist (Requires Paul's Approval)

Do **NOT** deploy until Paul explicitly approves each Worker update:
1. **`lanova-ads-inject`:** Import `scoreAnalyzerSnapshot` + `calibrated_model_v3.json` into `anAnalyze()`; expose `/api/v1/scoreboard` (backed by `anTracking` + `calibration_gate`) so MCP and API clients stop getting 404.
2. **`lanova-developers-mcp`:** Verify `analyzer_scoreboard` returns HTTP 200 JSON from `/api/v1/scoreboard`.
3. **`lanova-scanner300-gateway`:** Integrate `normalizeChain`, `normalizeLpLockedPct`, `$15,000` liquidity PASS floor, and hard `VETOED` invariant (`risk_score >= 80`, `opportunity_score <= 15`); verify `coin_last_verdict` and `verdict_flips` write path.
4. **`lanova-check-queue`:** Normalize `"eth" -> "ethereum"`, restrict EVM aggregator probes to supported EVM chains with real token decimals, and drain the 15,277 stuck pending queue items cleanly.
