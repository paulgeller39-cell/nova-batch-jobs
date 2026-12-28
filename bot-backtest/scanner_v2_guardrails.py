#!/usr/bin/env python3
"""
LanovaCrypto Bot Arena v2 — Analyzer v3 Calibrated Scanner & AlphaPulse Guardrails
==================================================================================
STRICTLY 100% PAPER-TRADING ONLY.
LIVE_EXECUTION_ENABLED = False
MIRROR_TRADING_ENABLED = False

Drop-in guardrail & risk-parity sizing module for the external Bot Arena forward-test runner.
Calibrated strictly on the chronological TRAIN half (2026-12-16 to 2026-12-23, 4,300 snapshots)
of Cloudflare D1 `lanova-analyzer` (`an_snapshots` + `an_outcomes`).
"""

PAPER_TRADING_ONLY = True
LIVE_EXECUTION_ENABLED = False
MIRROR_TRADING_ENABLED = False
assert PAPER_TRADING_ONLY is True and LIVE_EXECUTION_ENABLED is False and MIRROR_TRADING_ENABLED is False

BASE_NOTIONAL_USD = 100.0
MIN_SIZE_USD = 35.0
MAX_SIZE_USD = 100.0
SOFT_DD_PCT = 0.12
HARD_DD_PCT = 0.20
DAILY_LOSS_CAP_USD = 40.0

SCANNER_V2_PROFILES = {
    "scanner_eth_sweetspot_v2": {
        "chains": {"ethereum"},
        "require_verdict": "PASS",
        "max_critical_flags": 0,
        "min_completeness_pct": 80.0,
        "min_liquidity_usd": 50000.0,
        "max_liquidity_usd": 400000.0,
        "min_age_hours": 24.0,
        "chg_h1_range": (15.0, 40.0),       # avoids dead coins (<15%) and exhausted pumps (>40%)
        "turnover_h1_range": (0.15, 1.00),  # volH1 / liquidity; rejects dead (<0.15) & wash (>1.0)
        "txns_h1_range": (50, 500),
        "min_buy_ratio_h1": 0.48,
        "min_safety_margin": 5.0,
        "stop_pct": 0.12,
        "trail_trigger_pct": 0.15,
        "trail_distance_pct": 0.08,
        "max_hold_minutes": 240,
    },
    "scanner_solana_sweetspot_v2": {
        "chains": {"solana"},
        "require_verdict": "PASS",
        "max_critical_flags": 0,
        "require_mint_renounced": True,
        "min_completeness_pct": 80.0,
        "min_liquidity_usd": 75000.0,
        "max_liquidity_usd": 300000.0,
        "min_age_hours": 24.0,
        "chg_h1_range": (15.0, 38.0),
        "turnover_h1_range": (0.25, 1.00),
        "txns_h1_range": (100, 500),
        "min_buy_ratio_h1": 0.50,
        "min_safety_margin": 6.0,
        "stop_pct": 0.12,
        "trail_trigger_pct": 0.18,
        "trail_distance_pct": 0.09,
        "max_hold_minutes": 240,
    },
    "scanner_established_clean_v2": {
        "chains": {"ethereum", "solana"},
        "require_verdict": "PASS",
        "max_critical_flags": 0,
        "min_completeness_pct": 85.0,
        "min_liquidity_usd": 150000.0,
        "max_liquidity_usd": 10000000.0,
        "min_age_hours": 168.0,
        "chg_h1_range": (5.0, 28.0),
        "turnover_h1_range": (0.05, 0.80),
        "txns_h1_range": (50, 500),
        "min_buy_ratio_h1": 0.50,
        "min_safety_margin": 7.0,
        "stop_pct": 0.10,
        "trail_trigger_pct": 0.14,
        "trail_distance_pct": 0.07,
        "max_hold_minutes": 240,
    },
    "scanner_dip_v2": {
        "chains": {"ethereum", "solana"},
        "require_verdict": "PASS",
        "max_critical_flags": 0,
        "min_completeness_pct": 80.0,
        "min_liquidity_usd": 75000.0,
        "max_liquidity_usd": 2000000.0,
        "min_age_hours": 48.0,
        "chg_h1_range": (-12.0, -1.0),
        "require_m5_bounce": True,          # chgM5 > 0 bounce confirmation (no falling knives)
        "turnover_h1_range": (0.10, 0.90),
        "txns_h1_range": (40, 500),
        "min_buy_ratio_h1": 0.50,
        "min_safety_margin": 6.0,
        "stop_pct": 0.10,
        "trail_trigger_pct": 0.12,
        "trail_distance_pct": 0.06,
        "max_hold_minutes": 180,
    },
    "alphapulse_igniting_v2": {
        "chains": {"ethereum", "solana"},
        "require_verdict": "PASS",
        "max_critical_flags": 0,
        "min_completeness_pct": 80.0,
        "min_liquidity_usd": 75000.0,
        "max_liquidity_usd": 300000.0,
        "min_age_hours": 24.0,              # <24h pairs bled -3.12% net in D1 train data
        "max_age_hours": 168.0,
        "chg_h1_range": (15.0, 38.0),
        "require_m5_bounce": True,
        "turnover_h1_range": (0.20, 1.00),
        "txns_h1_range": (50, 500),
        "min_buy_ratio_h1": 0.50,
        "min_safety_margin": 6.0,
        "stop_pct": 0.12,
        "trail_trigger_pct": 0.18,
        "trail_distance_pct": 0.09,
        "max_hold_minutes": 180,
    },
}

def evaluate_scanner_entry(profile_name: str, token: dict, current_dd_pct: float, utc_day_pnl: float, rt_cost_pct: float = 1.70):
    """
    Returns (allowed: bool, size_usd: float, reason: str).
    Strictly paper-trading only.
    """
    assert PAPER_TRADING_ONLY and not LIVE_EXECUTION_ENABLED and not MIRROR_TRADING_ENABLED
    if current_dd_pct >= HARD_DD_PCT:
        return False, 0.0, "hard_drawdown_circuit_breaker"
    if utc_day_pnl <= -DAILY_LOSS_CAP_USD:
        return False, 0.0, "daily_loss_cap"
    cfg = SCANNER_V2_PROFILES.get(profile_name)
    if not cfg:
        return False, 0.0, "unknown_profile"

    if token.get("verdict") != cfg["require_verdict"]:
        return False, 0.0, "verdict_not_pass"
    if int(token.get("critical_flags", 0)) > cfg["max_critical_flags"]:
        return False, 0.0, "critical_risk_flag"
    if str(token.get("chain", "")).lower() not in cfg["chains"]:
        return False, 0.0, "chain_excluded"
    if cfg.get("require_mint_renounced") and not token.get("mintRenounced", False):
        return False, 0.0, "mint_not_renounced"
    if float(token.get("completeness_pct", 0)) < cfg["min_completeness_pct"]:
        return False, 0.0, "low_completeness"

    liq = float(token.get("entry_liquidity") or token.get("liquidity") or 0)
    if not (cfg["min_liquidity_usd"] <= liq <= cfg["max_liquidity_usd"]):
        return False, 0.0, "liquidity_out_of_band"

    age = float(token.get("ageHours") or 0)
    if age < cfg["min_age_hours"] or ("max_age_hours" in cfg and age > cfg["max_age_hours"]):
        return False, 0.0, "age_out_of_band"

    chg_h1 = float(token.get("chgH1") or 0)
    lo_c, hi_c = cfg["chg_h1_range"]
    if not (lo_c <= chg_h1 <= hi_c):
        return False, 0.0, "chg_h1_out_of_band"

    if cfg.get("require_m5_bounce") and float(token.get("chgM5") or 0) <= 0:
        return False, 0.0, "no_m5_bounce_confirmation"

    vol_h1 = float(token.get("volH1") or 0)
    turnover = vol_h1 / max(liq, 1.0)
    lo_t, hi_t = cfg["turnover_h1_range"]
    if not (lo_t <= turnover <= hi_t):
        return False, 0.0, "turnover_out_of_band"

    txns_h1 = int(token.get("txnsH1Total") or 0)
    lo_tx, hi_tx = cfg["txns_h1_range"]
    if not (lo_tx <= txns_h1 <= hi_tx):
        return False, 0.0, "txns_h1_out_of_band"

    if float(token.get("buyRatioH1") or 0) < cfg["min_buy_ratio_h1"]:
        return False, 0.0, "weak_buy_ratio"

    if float(token.get("safety_margin") or 0) < cfg["min_safety_margin"]:
        return False, 0.0, "low_safety_margin"

    # Liquidity-scaled & drawdown-throttled paper sizing (smaller size on thinner pools)
    liq_factor = min(1.0, max(0.35, liq / 150000.0))
    size_usd = max(MIN_SIZE_USD, min(MAX_SIZE_USD, BASE_NOTIONAL_USD * liq_factor))
    if current_dd_pct >= SOFT_DD_PCT:
        size_usd *= 0.5
    return True, round(size_usd, 2), "ok"
