# Analyzer v3.0 Production Deployment Report

**Deployed:** 2026-12-27 19:54–20:06 CST (2026-12-28 01:54–02:06 UTC)  
**Cloudflare Account:** `39191d004df35bff4a571c0788361f8a`  
**D1 Database:** `ANALYZER_DB` (`476082fe-8945-4cb6-9e29-7894c71510ff`)  
**Scope:** Alpha World new-coin Analyzer & Scanner400 ONLY (established-coin `PREDICT_DB` untouched; zero historical/flagged rows deleted).

## Deployed Workers & Preserved Bindings
1. **`lanova-ads-inject`** — ETag `e5e83e83950892cc67dc1458b36255209b1ed2046c86c43d6edcd9683f1d80b7`
   - Bindings preserved: `ai:AI`, `d1:ANALYZER_DB`, `d1:PREDICT_DB`, `TURNSTILE_SECRET`, `WHOP_MONTHLY_PLAN_ID`, `WHOP_WEBHOOK_SECRET`, `WHOP_YEARLY_PLAN_ID`; Cron: `*/5 * * * *`
   - Changes: Wired `anScoreV3` (`analyzer-calibrated-v3.0-2026-12-27`) into `anAnalyze()` with calibrated risk tiers, EV-adjusted ranking, `P(bad) >= 0.30` high-risk guardrail, explicit risk flags, and gated raw `%` probabilities; added `/api/v1/scoreboard`.
2. **`lanova-homepage`** — ETag `a217b13fd52c89f97d321b378040c71551624c6c3adffb45954d0f063df70e93`
   - Bindings preserved: `d1:ANALYZER_DB`
   - Changes: Added `/api/v1/scoreboard` backed by live `ANALYZER_DB` queries so both public `https://lanovacrypto.com/api/v1/scoreboard` and `lanova-developers-mcp` (`env.HOME` service binding -> `analyzer_scoreboard`) return HTTP 200 instead of 404.
3. **`lanova-scanner300-gateway`** — ETag `c3b38d2ed3be8be8688a965f7156cc45359dcae0fa70e70bd1cf3a3756c31f4a`
   - Bindings preserved: `d1:ANALYZER_DB`, `secret_text:HELIUS_API_KEY`; Cron: `3,8,13,18,23,28,33,38,43,48,53,58 * * * *`
   - Changes: Added `lnvNormChain` (`eth` -> `ethereum`), `lnvNormLpPct`, raised liquidity PASS floor to `$15,000`, enforced hard VETOED score invariant (`risk_score >= 80`, `opportunity_score <= 15`) in both `twelveChecks` and the `ON CONFLICT` upsert, and fixed `lnvRecordFlips` D1 100-variable limit using 50-key chunks + lightweight `scanner400_coins` seeding.
4. **`lanova-check-queue`** — ETag `61df77ea5e5671c6962a456d1799d3ee0ae5e477832d2ef396ae04d89da5a814`
   - Bindings preserved: `d1:ANALYZER_DB`; Cron: `4,9,14,19,24,29,34,39,44,49,54,59 * * * *`
   - Changes: Added `normChain`, fixed `STABLE_DECIMALS` (BSC USDT = 18) & GoPlus `srcDecimals`, distinguished aggregator 4xx no-route from genuine upstream 5xx/429 errors, skipped redundant sellability probes on GoPlus-confirmed honeypots, raised batch size `40 -> 80`, and drained unsupported chains / exhausted retries.

## Verified Live Production Telemetry (2026-12-27 19:56–20:06 CST)
- **`https://lanovacrypto.com/api/analyzer/keyless/`:** HTTP 200; 12 live PASS coins scored with `analyzer-calibrated-v3.0-2026-12-27`; 5 high-risk coins (`RUSHMINE`, `CLAVICULAR`, `POTTER`, `CLINK`, `BONNIE`) flagged with `HIGH_RISK_GUARDRAIL` and demoted; `probability_display: null` (gated).
- **`https://lanovacrypto.com/api/v1/scoreboard` & MCP `analyzer_scoreboard`:** Both return HTTP 200 with live `ANALYZER_DB` stats (`losses_60m: 861`, `dead_60m: 93`, `wins_60m: 479`, `snapshots_frozen: 10,751`, `freshness: LIVE`).
- **`lanova-check-queue`:** Run `#833` (`processed: 80`, `errors: 1/40 = 2.5%`, `pending: 15,142`) and Run `#834` (`processed: 80`, `errors: 1/76 = 1.3%`, `pending: 15,068`) — error rate dropped from **90.5% -> 1.3%** and backlog drained **205 rows in 10 minutes**.
- **`lanova-scanner300-gateway`:** Run `#795` verified chain normalization (`ethereum: 67`, `eth: 0`) and `$15k` liquidity floor (`277` rows with `PASS>=$15k`); follow-up deploy `c3b38d2e...` added sticky-VETOED SQL invariant and lightweight `scanner400_coins` flip seeding for the `:08` cycle onward.
