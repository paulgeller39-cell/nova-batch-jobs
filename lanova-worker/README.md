# Lanova Worker backup (lanova-ads-inject)

Source-of-truth backup of the Cloudflare Worker running on
lanovacrypto.com/* and www.lanovacrypto.com/*, saved 2026-12-17.

- `worker.js` — exact live script after the 2026-12-17 patches
  (426,309 UTF-16 units, sha256 fd557d3f64d4a56c4fad5aa59e53c6c2b5294761fd9e4b0a98a69c9931f836d5).
- Bindings: `AI` (Workers AI), `ANALYZER_DB` (D1 lanova-analyzer
  476082fe-8945-4cb6-9e29-7894c71510ff). Compatibility date 2024-11-01.
- Cron trigger runs `anRun` (analyzer freeze + mature) about every 5 min.

## Patches applied 2026-12-17 (must be in builder source or rebuild loses them)

1. **Klaviyo newsletter swap** — FIXES entries at the top of the FIXES array:
   Beehiiv embed replaced with Klaviyo form (list UZiDLn), Beehiiv subscribe
   links point to newsletter.lanovacrypto.com. One newsletter platform.
2. **Analyzer v2.2 repair** — the analyzer was labeling 733/734 outcomes
   "censored" because DexScreener 429s permanently burned observation
   offsets and the 60m label window could almost never close:
   - DexScreener pricing batched (30 tokens per call instead of 1)
   - Transient failures (429/5xx) retry next run instead of recording a
     permanent unknown
   - GeckoTerminal fallback pricing by pool address
   - Fresh snapshots prioritized over the stale backlog
   - `anLabel` timeout can close on the first known price just after the
     horizon (barrier-crossed closing price stays unlabeled, never guessed)
   - Observation offsets now [1,5,15,30,45,60,240,1440]
   - Label version `label-triple-barrier-2026-12-17.1`
   First run after deploy: 80 observed, 34 labeled, 1 DexScreener call,
   0 missing prices (before: 17 observed, 0 labeled, 11 calls).

## Analyzer math (summary)

- Freeze: every PASS coin from the scanner feed becomes a snapshot
  (max 1 per coin per 15 min), features stored leak-free.
- Observe: price/liquidity at offsets above, feed first, then
  DexScreener batch, then GeckoTerminal. Unknowns stay unknown.
- Label (triple barrier, 60m): win +25% before -15%; loss -15% before
  +25%; dead = liquidity -50%+ or price -70%+; timeout = neither barrier
  with the window closed by a known price; censored = insufficient known
  path (unknown, never counted as a loss).
- Calibration: outcome rates by grade/feature bucket with Wilson
  intervals; minimum samples before any "proved" claim.
