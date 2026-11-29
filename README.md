# Nova Batch Jobs

Nova HQ batch jobs: bot strategy backtests and coin outcome tracking (public data only).

- `bot-backtest/` — backtests bot strategies against public market data.
- `coin-outcomes/` — tracks what happens to scanned coins after they are picked, building the history behind outcome predictions.
- `lean/` — Lean backtesting jobs.

Runs on a schedule via GitHub Actions (`.github/workflows/`).

## Built by Lanova

Part of [Lanova Crypto](https://lanovacrypto.com) — the crypto hub with live scanners, a Safety Desk, bot arena and charts.

- Live trading terminal: [Vorix](https://vorix-psi.vercel.app/)
- Early-token scanner: [AlphaPulse](https://lanova-alphapulse.pages.dev/)
