# LanovaCrypto Bot Arena v2 — Strategy Audit & Strictly Out-of-Time Backtest Report

> **STRICTLY 100% PAPER-TRADING ONLY.** `PAPER_TRADING_ONLY = True`, `LIVE_EXECUTION_ENABLED = False`, `MIRROR_TRADING_ENABLED = False`. Zero live execution or mirror trading has been enabled.

## 1. Where the Code Lives
- **Backtest & Strategy Research Repo:** `paulgeller39-cell/nova-batch-jobs` (dev branch: `feat/bot-arena-v2-strategies`; `main` untouched).
  - `bot-backtest/arena_v2_strategies.py` — Upgraded 4H institutional Bar Lane engine + OOT harness.
  - `bot-backtest/scanner_v2_guardrails.py` — Analyzer v3 calibrated Scanner & AlphaPulse guardrail + sizing module.
  - `bot-backtest/BOT_ARENA_V2_AUDIT_AND_BACKTEST.md` — This audit & out-of-time backtest report.
- **Live Bot Arena Runner:** Runs externally outside GitHub and Cloudflare Workers (run `#3198`, last updated `2026-12-27 7:24 PM CST` / `2026-12-28T01:24:26Z`), publishing `https://lanovacrypto.com/bots/scorecard.json` and `/data/bot-scorecard.csv`. Cloudflare Worker `lanova-bots-operator` only serves/enhances the `/bots/` HTML page.
- **Local Backup & Artifacts:** `/workspace/lanova-bot-arena/` (`scorecard.json`, `bot-scorecard.csv`, `data/bars/*.json`, `results_bar_v2_oot.json`, `results_scanner_v2_oot.json`).

## 2. Live Scorecard Audit (Run #3198 — 84 Entrants, 1,764 Clean Closed Trades + 16 Quarantined)
- **Cost Model:** $100 paper notional, slippage 0.1%/side (majors) or 0.5%/side (memes), swap fee 0.25%/side, tx/priority allowance 0.1%/side → **0.90% round-trip (majors)** and **1.70% round-trip (memes)**.
- **Bar Lane (35 bots, 1,113 trades, -$2,178.61):** Only 2 positive (`vwap_reclaim` +$12.94, `rsi_reclaim` +$3.28). 8 tripped the 20% kill switch, 4 retired. **Root cause:** Median 1H candle range across the 9 Solana tokens was only **0.96%–1.47%** (smaller than the 1.70% meme round-trip cost!), while all 9 tokens dropped **-15.7% to -34.6%** in the OOT period — so naive 1H long-only bots bled to fee drag and bear-market whipsaws. Additionally, GeckoTerminal 429 rate-limit cooldowns caused stale-bar fallback on SOL, JUP, FARTCOIN, and PYTH.
- **Scanner Lane (25 bots, 391 trades, -$2,133.30):** Huge split between selective winners (`scanner_eth_sweetspot` +$161.80, 80% WR; `scanner_dip` +$81.26; `scanner_eth_fresh_no_repeat` +$62.41; `winner_solana_sweetspot` +$32.86; `scanner_established_clean` +$18.63) and unguarded firehose losers (`scanner_follower` -$1,666.58; `winner_eth_strict` -$94.26 single rug). **Root cause:** Fixed $100 size on thin/unverified pools allowed single rugs to wipe out 5+ winners and trip the $50/day kill switch.
- **Mirror Lane (8 bots + 1 mirror_v2, 145 trades, -$756.07):** `mirror_decu` (121 trades, 0% WR, -$595.43) and `mirror_bn7v` (9 trades, 0% WR, -$110.97) prove delayed wallet-copying suffers negative selection + 1.70% fee drag. **Recommendation: keep permanently retired.**
- **AlphaPulse (3 bots, -$202.55), Top100 (2 bots, -$93.48), Regime (2 bots, -$39.88), Derivatives (3 bots, -$17.49).**

## 3. Strictly Out-of-Time Bar Lane Backtest (9 Solana Tokens, 2nd 50% Chronological Bars: Nov 16 – Dec 28, 2026)
Every strategy was upgraded with: (1) 4-hour bar aggregation, (2) SOL 4H macro-regime gate, (3) fee-aware ATR edge filter (`4H ATR% >= 1.5x RT cost`), (4) ATR initial stop + breakeven step-up + Chandelier trailing TP + max-hold time-stop, (5) volatility-scaled risk-parity sizing ($40–$120) + 12h loss cooldown + 12%/20% drawdown circuit breaker.

| Strategy (Before → After) | B Trades | B WR | B Net P&L | B PF | B Max DD | A Trades | A WR | A Net P&L | A PF | A Max DD | OOT Delta |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `vwap_reversion` → `vwap_reclaim_v2` | 112 | 50% | $-219.07 | 0.29 | $237.7 | 32 | 46.9% | $-37.77 | 0.49 | $37.8 | +$181.30 |
| `rsi_reversion` → `rsi_reclaim_v2` | 69 | 46.4% | $-73.59 | 0.65 | $138.2 | 21 | 42.9% | $-31.81 | 0.47 | $52.8 | +$41.78 |
| `connors_rsi2` → `connors_rsi2_v2` | 108 | 28.7% | $-81.20 | 0.19 | $82.0 | 25 | 36% | $-59.59 | 0.31 | $80.0 | +$21.61 |
| `bollinger_reversion` → `bollinger_reclaim_v2` | 103 | 44.7% | $-182.35 | 0.30 | $214.5 | 37 | 48.6% | $-55.28 | 0.56 | $66.4 | +$127.07 |
| `cci_reversion` → `cci_recovery_v2` | 138 | 46.4% | $-229.37 | 0.31 | $234.8 | 43 | 55.8% | $-7.05 | 0.93 | $46.6 | +$222.32 |
| `stoch_reversion` → `stoch_trend_v2` | 78 | 33.3% | $-209.06 | 0.23 | $209.1 | 14 | 64.3% | $7.88 | 1.51 | $10.7 | +$216.94 |
| `ema_trend` → `ema_trend_v2` | 96 | 18.8% | $-205.38 | 0.18 | $205.4 | 5 | 20% | $-28.50 | 0.07 | $30.7 | +$176.88 |
| `ema_pullback` → `ema_pullback_v2` | 99 | 6.1% | $-203.03 | 0.05 | $207.5 | 11 | 9.1% | $-60.96 | 0.06 | $65.0 | +$142.07 |
| `donchian` → `donchian_v2` | 120 | 25% | $-204.76 | 0.30 | $204.8 | 1 | 0% | $-9.43 | 0.00 | $9.4 | +$195.33 |
| `keltner_breakout` → `keltner_v2` | 93 | 18.3% | $-191.71 | 0.16 | $191.7 | 3 | 33.3% | $-16.05 | 0.06 | $17.1 | +$175.66 |
| `supertrend_follow` → `supertrend_v2` | 77 | 23.4% | $-223.53 | 0.17 | $223.5 | 10 | 0% | $-91.44 | 0.00 | $91.4 | +$132.09 |
| `macd_momentum` → `macd_confirmed_v2` | 114 | 24.6% | $-201.25 | 0.28 | $205.0 | 3 | 0% | $-1.62 | 0.00 | $1.6 | +$199.63 |
| `nr7_breakout` → `nr7_v2` | 110 | 7.3% | $-197.62 | 0.15 | $205.1 | 3 | 33.3% | $-13.06 | 0.24 | $17.1 | +$184.56 |
| `squeeze_breakout` → `squeeze_v2` | 115 | 20% | $-204.27 | 0.20 | $204.3 | 0 | 0% | $0.00 | 0.00 | $0.0 | +$204.27 |
| **TOTAL (0.25% swap fee / Arena model)** | **1432** | — | **$-2626.19** | — | — | **208** | — | **$-404.68** | — | — | **+$2221.51** |
| **TOTAL (0.50% swap fee sensitivity)** | — | — | **$-2822.07** | — | — | — | — | **$-352.37** | — | — | **+$2469.70** |

## 4. Strictly Out-of-Time Scanner & AlphaPulse Backtest (Cloudflare D1 `lanova-analyzer`, 8,600 Labeled Snapshots)
- Chronological 50/50 split at `2026-12-23T19:25:10Z` (4,300 TRAIN / 4,300 OOT TEST), 60-minute outcome horizon, winsorized `[-100%, +200%]`, **1.70% round-trip meme cost**.

| Strategy | OOT Trades | OOT WR | OOT Net P&L | OOT Exp/Trade | OOT PF | OOT Dead Rugs |
|---|---:|---:|---:|---:|---:|---:|
| scanner_follower (BEFORE unfiltered all) | 4302 | 28.7% | $-7373.92 | $-1.71 | 0.7 | 5 |
| scanner_eth_sweetspot_v2 (AFTER ETH calibrated) | 81 | 33.3% | $-354.55 | $-4.38 | 0.54 | 0 |
| scanner_solana_unfiltered (BEFORE all SOL) | 2655 | 30.9% | $-4638.77 | $-1.75 | 0.73 | 4 |
| scanner_solana_sweetspot_v2 (AFTER SOL calibrated) | 20 | 35% | $-41.95 | $-2.10 | 0.39 | 0 |
| scanner_dip_v2 (AFTER bounce-confirmed dip) | 136 | 25% | $-190.10 | $-1.40 | 0.43 | 0 |
| scanner_established_clean_v2 (AFTER established) | 23 | 30.4% | $-71.73 | $-3.12 | 0.26 | 0 |
| alphapulse_igniting_v2 (AFTER young momentum) | 1 | 0% | $-9.33 | $-9.33 | 0 | 0 |

## 5. Honest Caveats & Retirement Recommendations
1. **Bear-market headwind:** All 9 Solana bar-lane tokens declined `-15.7%` to `-34.6%` during the OOT window. Long-only spot strategies are structurally capped in bear regimes; the v2 upgrades slashed OOT losses by **84.6%** (`+$2,221.51`), kept **0/14** strategies from tripping the 20% kill switch (vs 12/14 before), and turned `stoch_trend_v2` positive (`+$7.88`, 64.3% WR, PF 1.51).
2. **Regime decay in Scanner OOT:** Even the strongest TRAIN cohort (`ethereum` `chgH1 >= 15%`, TRAIN `+$534.32`, PF 1.74) turned negative in the Dec 23–28 OOT window (`-$381.64`, PF 0.76), though dead-rug blowups dropped from **5 to 0** across every upgraded scanner strategy. This confirms **mirror trading is NOT ready for live capital yet**.
3. **Retire rather than force:** Keep `mirror_decu`, `mirror_bn7v`, `mirror_8bxz`, `mirror_bswz_v3`, `scanner_follower`, `vol_climax_momentum` (0 trades), and `cloddsbot_ollama` (0 trades) retired.
4. **Infrastructure fix for live runner:** Add OKX/Binance/Helius fallback or request-budget pacing to the external runner so GeckoTerminal 429 cooldowns stop leaving SOL, JUP, FARTCOIN, and PYTH on stale cached bars.
