# Lanova Picks — Shadow-Mode Specification and Walk-Forward Backtest

**Status: FAIL / HOLD SHADOW MODE. Offline research only.**
Nothing here is deployed, and no directional outlook is published on lanovacrypto.com. `/picks/` does not exist and was not created. The `main` branch was not touched.

- Branch: `feat/lanova-picks-shadow` of `paulgeller39-cell/nova-batch-jobs`
- Model version: `picks-shadow-lr-v1`
- Data downloaded: 2026-12-28 02:31 UTC (2026-12-27 20:31 CT)
- Separation: this research uses only established-coin spot OHLCV. No Alpha World scanner, safety-gate, or new-coin outcome rows are read or mixed in.

## 1. Verdict

| Gate | Requirement | Result | Pass |
|---|---|---|---|
| 1. Sample size | >= 200 resolved out-of-time (OOT) calls in each regime | bull 4,818 · bear 3,879 · chop 10,492 | PASS |
| 2. Calibration | Brier Skill Score (BSS) > 0 vs naive regime base rate AND ECE < 0.05 | Overall BSS -0.0041, ECE 0.0290. BSS is negative in bull, bear, and chop. Bear ECE is 0.0524. | **FAIL** |
| 3. Economic edge | Net of 20 bps round trip, beats coin-flip (-20 bps) AND buy-and-hold in every regime | Loses to buy-and-hold in bull, bear, and chop. In bear it also loses to coin-flip. | **FAIL** |
| 4. Regime stability | No regime with mean net per call below -50 bps | Worst regime is bear at -33.9 bps. Bear is negative, but above the -50 bps "severe" line. | PASS (marginal) |

**Verdict: FAIL / HOLD SHADOW MODE.** Gates 2 and 3 fail. The pre-registered model shows no reliable 24h directional skill on established coins. It must not be published.

## 2. Dataset

Source: Binance public market-data endpoint `https://data-api.binance.vision/api/v3/klines` (spot, USDT pairs). `fetch_ohlcv.py` downloads it. No bars are synthetic. Gaps are reported and never filled. Still-open bars are dropped.

| Coin | Daily bars | 4H bars | First daily bar (UTC) | Last closed daily bar (UTC) |
|---|---|---|---|---|
| BTC | 2,918 | 17,503 | 2019-01-01 | 2026-12-27 |
| ETH | 2,918 | 17,503 | 2019-01-01 | 2026-12-27 |
| BNB | 2,918 | 17,503 | 2019-01-01 | 2026-12-27 |
| XRP | 2,918 | 17,503 | 2019-01-01 | 2026-12-27 |
| ADA | 2,918 | 17,503 | 2019-01-01 | 2026-12-27 |
| LINK | 2,903 | 17,411 | 2019-01-16 | 2026-12-27 |
| DOGE | 2,733 | 16,393 | 2019-07-05 | 2026-12-27 |
| SOL | 2,330 | 13,979 | 2020-08-11 | 2026-12-27 |
| AVAX | 2,288 | 13,727 | 2020-09-22 | 2026-12-27 |
| SUI | 1,335 | 8,007 | 2023-05-03 | 2026-12-27 |
| **Total** | **26,179** | **157,032** | | |

- Daily series have zero gaps and zero OHLC invariant violations.
- 4H series have a few exchange-outage gaps, all in 2019–2020 and before the OOT window: 2019-03-12, 2019-05-15, 2019-08-15, 2020-02-19. 4H features whose lookback spans a gap are set to missing, not filled.
- Cross-check against Coinbase Exchange daily closes (BTC, ETH, SOL, LINK; 120 matched days across June 2022, March 2024, and November 2026): median absolute difference 0.107%, maximum 0.243%. That is normal venue spread, and it confirms the bars are real market data.
- History starts in 2019 rather than 18–24 months ago so the 200-day warmup and the expanding training window finish before the 2021–2022 cycle. The OOT evaluation then covers about 5.5 years, including the 2022 bear market and the 2025–2026 drawdown.
- SHA-256 of every file is in `data/manifest.json`.

### Regime classification (causal, no lookahead)

The regime is the BTC market regime at each UTC daily close, using only data up to that close:

- **bull**: BTC close > SMA200 AND SMA50 > SMA200 AND 20-day change in SMA50 > 0 AND 30-day return > 0
- **bear**: BTC close < SMA200 AND SMA50 < SMA200 AND 20-day change in SMA50 < 0 AND 30-day return < 0
- **chop**: everything else

30-day realized volatility is recorded as a descriptor and is not part of the rule.

OOT decision days from 2021-07-01 to 2026-12-28: bull 498, bear 412, chop 1,097. There are 157 regime spells. Examples: bear 2022-05-04 to 2022-07-16, bull 2023-10-31 to 2024-01-07, bull 2024-10-29 to 2024-12-21, bear 2025-11-17 to 2025-12-20, bear 2026-02-01 to 2026-03-07, bear 2026-12-05 to 2026-12-28. All three regimes are genuinely represented.

Leakage check: the raw data was truncated at 2024-05-10 and the panel rebuilt. All features and regime labels on or before the cutoff were identical (0 mismatches across 16,569 rows). Every one of the 72 folds has its last training label resolved before the fold's first test decision.

## 3. Walk-forward design (pre-registered before results were viewed)

- **Decision time**: each UTC daily close. **Horizon**: next 24h close-to-close. One call per coin per day, so outcomes do not overlap within a coin.
- **Label**: up if the next 24h return is > 0. A flat return counts as not-up.
- **Features (23, all causal)**:
  - Returns over 1, 3, 7, 14, and 30 days
  - Realized volatility over 7 and 30 days
  - RSI(14)
  - Distance from SMA20, SMA50, and SMA200
  - 20-day slope of SMA50
  - 20-day volume z-score
  - Daily high-low range
  - 4H features: 12h return, 7-day 4H realized volatility, 7-day 4H volume z-score
  - Cross-sectional: 7-day return minus the universe median, 1-day return minus BTC
  - BTC 7-day and 30-day returns
  - Regime flags
- **Model**: pooled L2 logistic regression (L2 = 1.0). Features are standardized on the fit rows only.
- **Walk-forward**: expanding window, refit every 28 days, OOT from 2021-07-01. Training rows must have their 24h outcome resolved before the fold starts.
- **Calibration**: Platt scaling fitted on the last 120 days of each training window. The model itself is fitted only on the earlier part. The calibrated probability is the primary output.
- **Baseline**: naive regime base rate, meaning the up-frequency of the same regime in training rows only.
- **Primary strategy for the economic gate**: long if p_up >= 0.5, otherwise short. Each call pays 20 bps round trip.
- **Coin-flip benchmark**: expected net of -20 bps per call.
- **Buy-and-hold benchmark**: always long. It pays one 20 bps round trip per contiguous holding episode, amortized per call.
- **Long/flat variant**: reported for information only. It was not used for the gates.
- **Gate 4 "severe"**: defined as mean net per call below -50 bps.
- **Uncertainty**: 95% confidence intervals come from a bootstrap clustered by decision date (1,000 draws), because coins on the same day are highly correlated.

## 4. Empirical out-of-time results

19,199 OOT calls were issued. 19,189 are resolved and 10 are unresolved: the 2026-12-28 00:00 UTC decisions, whose 24h outcome had not closed yet.

| Segment | Resolved n | Decision dates | Hit rate | Observed up-rate | BSS (calibrated) | BSS (raw) | ECE (calibrated) | ECE (raw) | Strategy gross / call | Strategy net / call | 95% CI net | Buy-and-hold net / call | Long/flat net / call |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Overall | 19,189 | 2,006 | 51.31% | 49.30% | -0.0041 | -0.0008 | 0.0290 | 0.0234 | +5.1 bps | -14.9 bps | -29.6 to +0.0 bps | +6.9 bps | -2.0 bps |
| Bull | 4,818 | 498 | 49.71% | 50.79% | -0.0098 | +0.0012 | 0.0480 | 0.0281 | +13.9 bps | -6.1 bps | -34.0 to +23.2 bps | +26.4 bps | +7.8 bps |
| Bear | 3,879 | 411 | 49.11% | 50.58% | -0.0052 | -0.0036 | 0.0524 | 0.0334 | -13.9 bps | -33.9 bps | -69.4 to +3.9 bps | +7.5 bps | -6.1 bps |
| Chop | 10,492 | 1,097 | 52.86% | 48.14% | -0.0011 | -0.0007 | 0.0210 | 0.0310 | +8.1 bps | -11.9 bps | -31.3 to +6.1 bps | -5.0 bps | -5.1 bps |

Win/miss counts: bull 2,395 wins / 2,423 misses. Bear 1,905 wins / 1,974 misses. Chop 5,546 wins / 4,946 misses.

Per coin, all regimes combined (net of 20 bps):

| Coin | n | Hit rate | BSS | ECE | Strategy net / call | Buy-and-hold net / call |
|---|---|---|---|---|---|---|
| BTC | 2,006 | 51.40% | -0.0035 | 0.0272 | -22.4 bps | +5.5 bps |
| ETH | 2,006 | 50.00% | -0.0071 | 0.0406 | -22.6 bps | +4.8 bps |
| SOL | 2,006 | 51.60% | -0.0010 | 0.0275 | -10.2 bps | +15.0 bps |
| BNB | 2,006 | 51.05% | -0.0035 | 0.0329 | -13.7 bps | +6.8 bps |
| XRP | 2,006 | 50.45% | -0.0079 | 0.0377 | -6.1 bps | +9.7 bps |
| ADA | 2,006 | 52.64% | +0.0016 | 0.0226 | -5.7 bps | -1.8 bps |
| AVAX | 2,006 | 51.65% | -0.0075 | 0.0262 | -15.6 bps | +9.5 bps |
| LINK | 2,006 | 50.35% | -0.0124 | 0.0397 | -16.1 bps | +5.9 bps |
| DOGE | 2,006 | 52.49% | +0.0028 | 0.0196 | -10.0 bps | +2.6 bps |
| SUI | 1,135 | 51.63% | -0.0022 | 0.0334 | -35.9 bps | +14.6 bps |

### How to read this honestly

- Hit rates sit around 50–53%. BSS against the regime base rate is negative overall and in every regime for the calibrated probability. The probabilities are no better than simply quoting the regime's historical up-rate.
- Platt scaling made BSS worse than the raw model in every segment. Even the raw model's BSS is about zero or negative (overall -0.0008; bull +0.0012, which is negligible). The failure does not come from the calibration step.
- Before costs the strategy is slightly positive overall (+5.1 bps per call), but the 20 bps round trip turns it negative (-14.9 bps). In chop, the strategy net (-11.9 bps) is still worse than buy-and-hold (-5.0 bps).
- In bear markets the directional strategy lost money before costs (-13.9 bps gross) and had a hit rate below 50%.
- Every date-bootstrap confidence interval for BSS includes zero or lies below it.
- Compounding the equal-weight daily strategy portfolio over 2,006 days ends near -98% max drawdown. Daily long/short turnover at 20 bps is expensive.
- No alternative model was tuned after seeing these results. Doing that on the same OOT window would be cherry-picking. Any future candidate model must be pre-registered and tested on fresh data, or on a held-out later period.

## 5. Range-based probability band and permanent ledger specification

### Display rules (for any future UI, which stays unpublished until every gate passes)

1. Never show a bare point promise such as "+3% today". Never show a single target price.
2. Show the historical conditional range from out-of-time matches:
   "In **n** previously resolved out-of-time cases with the same market regime and a similar model probability, the next-24h return had a **median of X%**, a middle-half range (25th–75th percentile) of **A% to B%**, and an 80% range (10th–90th percentile) of **C% to D%**. Y% of those cases closed higher."
3. Matches are strictly earlier resolved shadow calls in the same regime and probability bin (bins: <0.40, 0.40–0.45, 0.45–0.50, 0.50–0.55, 0.55–0.60, >=0.60). If there are fewer than 30 matches, fall back to the same regime across all bins and say so. If there are still fewer than 30, show "insufficient history" and no range.
4. In this backtest, 18,618 calls used same-regime same-bin matches, 473 used the same-regime fallback, and 108 early calls had insufficient history. The median match count was 843.
5. Always show the calibrated probability next to the regime base rate, the sample size, the model version, and the decision timestamp (UTC).
6. Always show the running win/miss record, including misses, for the same coin and regime.
7. If any publication gate is failing, the page must not exist publicly. Internal shadow output is labeled "SHADOW — NOT FOR PUBLICATION".

### Permanent win/miss ledger

`picks_ledger_schema.sql` defines `picks_shadow_runs`, `picks_shadow_calls`, and `picks_shadow_resolutions`, plus the view `picks_shadow_ledger`.

- The tables are separate from all Alpha World tables.
- They are append-only. Triggers abort UPDATE and DELETE, so misses can never be edited or removed. Resolutions are separate inserted rows, so the original call row is never modified.
- The schema was tested locally in SQLite by loading all 19,199 calls and 19,189 resolutions. UPDATE and DELETE attempts were blocked. It has **not** been applied to any D1 database.
- Note: SQLite `INSERT OR REPLACE` can bypass delete triggers unless recursive triggers are enabled. Writers must use plain INSERT.

### Compliance wording (draft, for legal review)

> Lanova Picks is impersonal, general market research about established crypto assets. It is not individualized investment advice, not a recommendation to buy, sell, or hold any asset, and not a prediction or guarantee of future prices. The ranges shown are historical distributions from past out-of-time observations and may not repeat. Crypto assets are volatile and you can lose money. LanovaCrypto does not manage assets or execute trades based on these outlooks. Past performance is not indicative of future results.

- Publisher's exclusion: keep the content impersonal, meaning the same output for all readers, with no individualized advice. Keep it regular and bona fide, and keep it from being timed to promote any specific asset.
- Have counsel confirm the exclusion applies before any launch. This draft is not legal advice.
- Google AdSense / YMYL E-E-A-T: show the methodology, data sources, model version, full win/miss ledger, and misses. Do not use hype or guaranteed-return language. Keep a clear disclaimer and an author/methodology page.

### Shadow probation protocol (only if all four gates pass on a pre-registered model)

1. Freeze the model version, features, regime rule, and gates. Record the code commit and data manifest hash in `picks_shadow_runs`.
2. Run live shadow for a minimum of 7 days and a target of 30 days. Log every call and resolution to the append-only ledger, with no public page, sitemap entry, or bot message.
3. At the end, re-evaluate all four gates on the live shadow calls combined with the OOT history. Live shadow alone will rarely reach 200 calls per regime, so the historical gates remain binding.
4. Any gate failure, data outage, or ledger integrity issue resets the probation clock.
5. Public launch requires Paul's explicit approval after probation, plus legal review of the disclaimer.

## 6. Reproduction

```bash
pip install -r requirements.txt
python3 fetch_ohlcv.py        # downloads daily + 4H bars, writes data/manifest.json
python3 picks_walkforward.py  # writes results/
```

Daily CSVs and `data/manifest.json` are committed. The 4H CSVs (about 19 MB) are regenerated by `fetch_ohlcv.py`, and their SHA-256 hashes are in the manifest. `results/feature_panel.csv` is regenerated by the backtester and is not committed.

## 7. Files

- `fetch_ohlcv.py`: downloader with gap and integrity checks
- `picks_walkforward.py`: features, regimes, walk-forward engine, bands, metrics, gates
- `picks_ledger_schema.sql`: D1 ledger schema (specification only)
- `results/backtest_results.json`: full results, folds, reliability tables, gate details
- `results/backtest_summary.csv`: per-segment metrics
- `results/walkforward_folds.csv`: fold boundaries and training sizes
- `results/oot_calls_ledger.csv`: every OOT call with probability, band, outcome (win/miss/unresolved)
- `data/`: daily OHLCV CSVs and manifest
