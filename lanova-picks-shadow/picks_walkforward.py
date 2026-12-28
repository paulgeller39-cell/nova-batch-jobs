#!/usr/bin/env python3
"""Lanova Picks shadow-mode walk-forward backtester (established coins only).

STRICTLY OFFLINE RESEARCH. Produces no website output and publishes nothing.

Separation: reads ONLY the established-coin OHLCV CSVs in ./data (Binance spot
USDT pairs for BTC, ETH, SOL, BNB, XRP, ADA, AVAX, LINK, DOGE, SUI). It never
reads Alpha World scanner / safety-gate tables.

Design (pre-registered, fixed before looking at results):
  * Decision time: each UTC daily close (00:00 UTC). Horizon: next 24h close-to-close.
  * One call per coin per day (non-overlapping 24h outcomes per coin).
  * Features: strictly causal daily + 4H technical/momentum/volatility/volume and
    cross-sectional features, all computed from bars closed at or before decision time.
  * Regime: BTC market regime from causal trailing indicators (close vs SMA200,
    SMA50 vs SMA200, 20d slope of SMA50, 30d return).
  * Model: pooled L2 logistic regression, expanding window, refit every 28 days.
    Training rows must have their 24h outcome resolved strictly before the test
    fold's first decision time. Platt scaling fitted on the last 120 days of the
    training window (model fitted on the earlier part only).
  * Range bands: empirical distribution of realized 24h returns of previously
    RESOLVED out-of-time calls in the same regime and probability bin.
"""
import json, os, hashlib
from datetime import datetime, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(HERE, "results")
COINS = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "AVAX", "LINK", "DOGE", "SUI"]

OOT_START = pd.Timestamp("2021-07-01", tz="UTC")   # leaves >= 2y expanding training after 200d warmup
REFIT_DAYS = 28
CALIB_DAYS = 120
EMBARGO_DAYS = 1          # outcome of decision d resolves at d+1
L2 = 1.0
COST_RT = 0.0020          # 20 bps round trip (fees + slippage)
MIN_MATCHES = 30
PROB_BINS = [0.0, 0.40, 0.45, 0.50, 0.55, 0.60, 1.0]
SEVERE_NEG_EV = -0.0050   # gate 4: mean net per call below -50 bps in any regime
MODEL_VERSION = "picks-shadow-lr-v1"

# ---------------------------------------------------------------- data
def load_daily(coin):
    df = pd.read_csv(os.path.join(DATA, f"{coin}USDT_1d.csv"))
    df["t"] = pd.to_datetime(df["open_time_ms"], unit="ms", utc=True)
    df = df.set_index("t").sort_index()
    return df[["open", "high", "low", "close", "volume", "quote_volume"]].astype(float)

def load_4h(coin):
    df = pd.read_csv(os.path.join(DATA, f"{coin}USDT_4h.csv"))
    df["t"] = pd.to_datetime(df["open_time_ms"], unit="ms", utc=True)
    df = df.set_index("t").sort_index()
    return df[["open", "high", "low", "close", "volume"]].astype(float)

def rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)

def four_hour_features(coin, daily_index):
    """4H features aligned to each daily decision time.

    A daily bar indexed by open day D closes at D+1 00:00 UTC. The 4H bar that
    closes at the same instant opens at D 20:00 UTC. Features use only 4H bars
    with open <= D 20:00 (i.e. closed by the decision time)."""
    h = load_4h(coin)
    lc = np.log(h["close"])
    f = pd.DataFrame(index=h.index)
    f["h4_ret_12h"] = lc - lc.shift(3)
    f["h4_vol_7d"] = lc.diff().rolling(42, min_periods=36).std()
    lv = np.log1p(h["quote_volume"] if "quote_volume" in h else h["volume"])
    f["h4_volume_z_7d"] = (lv - lv.rolling(42, min_periods=36).mean()) / lv.rolling(42, min_periods=36).std()
    # gap-aware: if any of the last 42 bars is missing, rolling windows span a gap; flag via time span
    span_ok = (h.index.to_series() - h.index.to_series().shift(41)) == pd.Timedelta(hours=4 * 41)
    f.loc[~span_ok.values, ["h4_vol_7d", "h4_volume_z_7d"]] = np.nan
    span_ok3 = (h.index.to_series() - h.index.to_series().shift(3)) == pd.Timedelta(hours=12)
    f.loc[~span_ok3.values, ["h4_ret_12h"]] = np.nan
    target = daily_index + pd.Timedelta(hours=20)
    out = f.reindex(target)
    out.index = daily_index
    out["h4_bar_open_utc"] = target
    return out

def build_panel():
    daily = {c: load_daily(c) for c in COINS}
    frames = []
    for c in COINS:
        d = daily[c]
        lc = np.log(d["close"])
        r1 = lc.diff()
        f = pd.DataFrame(index=d.index)
        f["coin"] = c
        f["close"] = d["close"]
        for k in (1, 3, 7, 14, 30):
            f[f"ret_{k}d"] = lc - lc.shift(k)
        f["vol_7d"] = r1.rolling(7, min_periods=7).std()
        f["vol_30d"] = r1.rolling(30, min_periods=30).std()
        f["rsi_14"] = rsi(d["close"]) / 100.0
        for n in (20, 50, 200):
            f[f"dist_sma{n}"] = d["close"] / d["close"].rolling(n, min_periods=n).mean() - 1
        sma50 = d["close"].rolling(50, min_periods=50).mean()
        f["sma50_slope_20d"] = sma50 / sma50.shift(20) - 1
        lv = np.log1p(d["quote_volume"])
        f["volume_z_20d"] = (lv - lv.rolling(20, min_periods=20).mean()) / lv.rolling(20, min_periods=20).std()
        f["range_1d"] = (d["high"] - d["low"]) / d["close"]
        h4 = four_hour_features(c, d.index)
        for col in ("h4_ret_12h", "h4_vol_7d", "h4_volume_z_7d"):
            f[col] = h4[col]
        # label: next daily close / this daily close - 1 (resolves 24h after decision)
        nxt = d["close"].shift(-1)
        contiguous = (d.index.to_series().shift(-1) - d.index.to_series()) == pd.Timedelta(days=1)
        f["fwd_ret_24h"] = (nxt / d["close"] - 1).where(contiguous.values)
        f["label_resolved_utc"] = f.index + pd.Timedelta(days=2)  # next bar closes at open+2d
        frames.append(f)
    panel = pd.concat(frames)
    panel.index.name = "bar_open_utc"
    panel = panel.reset_index()
    panel["decision_utc"] = panel["bar_open_utc"] + pd.Timedelta(days=1)

    # cross-sectional features (same decision time, only coins available then)
    g = panel.groupby("decision_utc")
    panel["xs_ret_7d_minus_median"] = panel["ret_7d"] - g["ret_7d"].transform("median")
    btc = panel[panel["coin"] == "BTC"].set_index("decision_utc")
    panel["btc_ret_7d"] = panel["decision_utc"].map(btc["ret_7d"])
    panel["btc_ret_30d"] = panel["decision_utc"].map(btc["ret_30d"])
    panel["ret_1d_minus_btc"] = panel["ret_1d"] - panel["decision_utc"].map(btc["ret_1d"])

    # BTC market regime, causal
    b = daily["BTC"]["close"]
    sma50 = b.rolling(50, min_periods=50).mean()
    sma200 = b.rolling(200, min_periods=200).mean()
    slope = sma50 / sma50.shift(20) - 1
    ret30 = b / b.shift(30) - 1
    vol30 = np.log(b).diff().rolling(30, min_periods=30).std()
    reg = pd.Series("chop", index=b.index, dtype=object)
    bull = (b > sma200) & (sma50 > sma200) & (slope > 0) & (ret30 > 0)
    bear = (b < sma200) & (sma50 < sma200) & (slope < 0) & (ret30 < 0)
    reg[bull] = "bull"
    reg[bear] = "bear"
    reg[sma200.isna() | slope.isna() | ret30.isna()] = None
    rmap = pd.DataFrame({"regime": reg, "btc_sma50_slope_20d": slope, "btc_ret_30d_regime": ret30,
                         "btc_vol_30d": vol30, "btc_close_vs_sma200": b / sma200 - 1})
    rmap.index = rmap.index + pd.Timedelta(days=1)  # decision time
    for col in rmap.columns:
        panel[col] = panel["decision_utc"].map(rmap[col])
    panel["regime_bull"] = (panel["regime"] == "bull").astype(float)
    panel["regime_bear"] = (panel["regime"] == "bear").astype(float)
    return panel

FEATURES = ["ret_1d", "ret_3d", "ret_7d", "ret_14d", "ret_30d", "vol_7d", "vol_30d", "rsi_14",
            "dist_sma20", "dist_sma50", "dist_sma200", "sma50_slope_20d", "volume_z_20d", "range_1d",
            "h4_ret_12h", "h4_vol_7d", "h4_volume_z_7d",
            "xs_ret_7d_minus_median", "ret_1d_minus_btc", "btc_ret_7d", "btc_ret_30d",
            "regime_bull", "regime_bear"]

# ---------------------------------------------------------------- model
def fit_logistic(X, y, l2=L2, iters=50):
    n, k = X.shape
    Xb = np.hstack([np.ones((n, 1)), X])
    w = np.zeros(k + 1)
    reg = np.eye(k + 1) * l2
    reg[0, 0] = 0.0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-Xb @ w))
        W = np.clip(p * (1 - p), 1e-9, None)
        H = Xb.T @ (Xb * W[:, None]) + reg
        g = Xb.T @ (p - y) + reg @ w
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-9:
            break
    return w

def predict_logistic(w, X):
    Xb = np.hstack([np.ones((len(X), 1)), X])
    return 1 / (1 + np.exp(-Xb @ w))

def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))

class Scaler:
    def fit(self, X):
        self.mu = np.nanmean(X, axis=0)
        self.sd = np.nanstd(X, axis=0)
        self.sd[self.sd == 0] = 1.0
        return self
    def transform(self, X):
        Z = (X - self.mu) / self.sd
        return np.clip(np.nan_to_num(Z, nan=0.0), -8, 8)

def walk_forward(panel):
    df = panel.dropna(subset=FEATURES + ["regime"]).copy()
    labeled = df.dropna(subset=["fwd_ret_24h"]).copy()
    labeled["y"] = (labeled["fwd_ret_24h"] > 0).astype(int)
    end = df["decision_utc"].max()
    calls = []
    folds = []
    start = OOT_START
    fold_id = 0
    while start <= end:
        stop = start + pd.Timedelta(days=REFIT_DAYS)
        # training: outcome resolved strictly before first test decision
        train = labeled[labeled["label_resolved_utc"] < start]
        test = df[(df["decision_utc"] >= start) & (df["decision_utc"] < stop)]
        if len(test) == 0 or len(train) < 500:
            start = stop
            continue
        calib_start = start - pd.Timedelta(days=CALIB_DAYS)
        fit_rows = train[train["label_resolved_utc"] < calib_start]
        cal_rows = train[train["decision_utc"] >= calib_start]
        sc = Scaler().fit(fit_rows[FEATURES].values)
        w = fit_logistic(sc.transform(fit_rows[FEATURES].values), fit_rows["y"].values.astype(float))
        p_cal_raw = predict_logistic(w, sc.transform(cal_rows[FEATURES].values))
        platt = fit_logistic(logit(p_cal_raw)[:, None], cal_rows["y"].values.astype(float), l2=1e-6)
        # regime base rates from training rows only (naive regime base rate)
        base = {r: float(train.loc[train["regime"] == r, "y"].mean()) for r in ("bull", "bear", "chop")}
        base_all = float(train["y"].mean())
        praw = predict_logistic(w, sc.transform(test[FEATURES].values))
        pcal = predict_logistic(platt, logit(praw)[:, None])
        for (_, row), pr, pc in zip(test.iterrows(), praw, pcal):
            calls.append({
                "fold": fold_id,
                "decision_utc": row["decision_utc"],
                "coin": row["coin"],
                "regime": row["regime"],
                "p_up_raw": float(pr),
                "p_up": float(pc),
                "regime_base_rate": base.get(row["regime"], base_all),
                "fwd_ret_24h": row["fwd_ret_24h"],
                "resolved": bool(pd.notna(row["fwd_ret_24h"])),
                "close_at_decision": row["close"],
            })
        folds.append({"fold": fold_id, "test_start": str(start.date()), "test_end_exclusive": str(stop.date()),
                      "train_rows": int(len(train)), "fit_rows": int(len(fit_rows)), "calib_rows": int(len(cal_rows)),
                      "train_last_label_resolved": str(train["label_resolved_utc"].max()),
                      "test_rows": int(len(test)), "platt_a": float(platt[1]), "platt_b": float(platt[0]),
                      "base_rates": base})
        fold_id += 1
        start = stop
    calls = pd.DataFrame(calls)
    return calls, folds

# ---------------------------------------------------------------- bands
def prob_bin(p):
    for i in range(len(PROB_BINS) - 1):
        if PROB_BINS[i] <= p < PROB_BINS[i + 1] or (i == len(PROB_BINS) - 2 and p == 1.0):
            return i
    return len(PROB_BINS) - 2

def add_bands(calls):
    calls = calls.sort_values(["decision_utc", "coin"]).reset_index(drop=True)
    calls["p_bin"] = calls["p_up"].apply(prob_bin)
    res = calls[calls["resolved"]].copy()
    res["resolved_utc"] = res["decision_utc"] + pd.Timedelta(days=1)
    out = {k: [] for k in ("band_n", "band_match_rule", "band_p10", "band_p25", "band_median", "band_p75", "band_p90", "band_share_up")}
    for _, row in calls.iterrows():
        prior = res[res["resolved_utc"] <= row["decision_utc"]]
        m = prior[(prior["regime"] == row["regime"]) & (prior["p_bin"] == row["p_bin"])]
        rule = "same_regime_same_prob_bin"
        if len(m) < MIN_MATCHES:
            m = prior[prior["regime"] == row["regime"]]
            rule = "same_regime_all_bins"
        if len(m) < MIN_MATCHES:
            for k in out:
                out[k].append(None if k != "band_match_rule" else "insufficient_history")
            out["band_n"][-1] = int(len(m))
            continue
        r = m["fwd_ret_24h"].values
        out["band_n"].append(int(len(r)))
        out["band_match_rule"].append(rule)
        out["band_p10"].append(float(np.percentile(r, 10)))
        out["band_p25"].append(float(np.percentile(r, 25)))
        out["band_median"].append(float(np.median(r)))
        out["band_p75"].append(float(np.percentile(r, 75)))
        out["band_p90"].append(float(np.percentile(r, 90)))
        out["band_share_up"].append(float((r > 0).mean()))
    for k, v in out.items():
        calls[k] = v
    return calls

# ---------------------------------------------------------------- metrics
def ece(p, y, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1], right=False), 0, bins - 1)
    e = 0.0
    table = []
    for b in range(bins):
        m = idx == b
        if m.sum() == 0:
            continue
        conf = p[m].mean(); acc = y[m].mean()
        e += m.mean() * abs(acc - conf)
        table.append({"bin": f"[{edges[b]:.1f},{edges[b+1]:.1f})", "n": int(m.sum()), "mean_p": float(conf), "obs_freq": float(acc)})
    return float(e), table

def max_drawdown(returns):
    eq = np.cumprod(1 + returns)
    peak = np.maximum.accumulate(eq)
    return float((eq / peak - 1).min()) if len(eq) else 0.0

def evaluate(sub, rng):
    sub = sub[sub["resolved"]].copy()
    n = len(sub)
    if n == 0:
        return {"n": 0}
    y = (sub["fwd_ret_24h"] > 0).astype(int).values
    p = sub["p_up"].values
    praw = sub["p_up_raw"].values
    pb = sub["regime_base_rate"].values
    bs = float(np.mean((p - y) ** 2))
    bs_raw = float(np.mean((praw - y) ** 2))
    bs_base = float(np.mean((pb - y) ** 2))
    bs_half = float(np.mean((0.5 - y) ** 2))
    e, rel = ece(p, y)
    e_raw, _ = ece(praw, y)
    pos = np.where(p >= 0.5, 1.0, -1.0)
    fwd = sub["fwd_ret_24h"].values
    gross = pos * fwd
    net = gross - COST_RT
    hit = float(np.mean(np.sign(pos) == np.where(fwd > 0, 1.0, -1.0)))
    # buy and hold: always long; cost = one round trip per contiguous regime episode, amortized per call
    s = sub.sort_values(["coin", "decision_utc"])
    episodes = 0
    for coin, g in s.groupby("coin"):
        dts = g["decision_utc"].sort_values()
        episodes += 1 + int(((dts.diff() > pd.Timedelta(days=1)).sum()))
    bh_gross = float(fwd.mean())
    bh_net = bh_gross - COST_RT * episodes / n
    bh_net_daily_cost = bh_gross - COST_RT
    # long/flat variant (reported, not the primary gate strategy)
    lf_pos = np.where(p >= 0.5, 1.0, 0.0)
    lf_net = lf_pos * fwd - COST_RT * lf_pos
    # date-clustered bootstrap CI for mean net and BSS
    dates = sub["decision_utc"].values
    udates = np.unique(dates)
    groups = {d: np.where(dates == d)[0] for d in udates}
    boot_net, boot_bss = [], []
    for _ in range(1000):
        pick = rng.choice(udates, size=len(udates), replace=True)
        ii = np.concatenate([groups[d] for d in pick])
        boot_net.append(net[ii].mean())
        b1 = np.mean((p[ii] - y[ii]) ** 2); b0 = np.mean((pb[ii] - y[ii]) ** 2)
        boot_bss.append(1 - b1 / b0 if b0 > 0 else np.nan)
    # daily portfolio series (equal weight across coins called that day)
    daily_net = pd.Series(net, index=sub["decision_utc"]).groupby(level=0).mean().sort_index()
    return {
        "n": int(n),
        "unique_decision_dates": int(len(udates)),
        "coins": int(sub["coin"].nunique()),
        "first_decision_utc": str(sub["decision_utc"].min()),
        "last_decision_utc": str(sub["decision_utc"].max()),
        "observed_up_rate": float(y.mean()),
        "mean_predicted_p_up": float(p.mean()),
        "hit_rate": hit,
        "share_long_calls": float((pos > 0).mean()),
        "brier_model": bs,
        "brier_model_raw_uncalibrated": bs_raw,
        "brier_regime_base_rate": bs_base,
        "brier_coin_flip_0p5": bs_half,
        "brier_skill_score": float(1 - bs / bs_base) if bs_base > 0 else None,
        "brier_skill_score_raw": float(1 - bs_raw / bs_base) if bs_base > 0 else None,
        "bss_95ci_date_bootstrap": [float(np.nanpercentile(boot_bss, 2.5)), float(np.nanpercentile(boot_bss, 97.5))],
        "ece_10bin": e,
        "ece_10bin_raw_uncalibrated": e_raw,
        "reliability_table": rel,
        "strategy_mean_gross_per_call": float(gross.mean()),
        "strategy_mean_net_per_call": float(net.mean()),
        "strategy_mean_net_95ci_date_bootstrap": [float(np.percentile(boot_net, 2.5)), float(np.percentile(boot_net, 97.5))],
        "strategy_daily_portfolio_max_drawdown": max_drawdown(daily_net.values),
        "coinflip_expected_net_per_call": -COST_RT,
        "buy_hold_mean_gross_per_call": bh_gross,
        "buy_hold_episodes": int(episodes),
        "buy_hold_mean_net_per_call": float(bh_net),
        "buy_hold_mean_net_per_call_daily_cost": float(bh_net_daily_cost),
        "long_flat_mean_net_per_call": float(lf_net.mean()),
        "long_flat_share_in_market": float(lf_pos.mean()),
    }

def gates(per_regime, overall):
    g = {}
    counts = {r: per_regime[r]["n"] for r in ("bull", "bear", "chop")}
    g["gate1_sample_size"] = {"required": ">= 200 resolved OOT calls in EACH regime", "counts": counts,
                              "pass": all(v >= 200 for v in counts.values())}
    cal = {}
    for r in ("bull", "bear", "chop"):
        m = per_regime[r]
        cal[r] = {"bss": m["brier_skill_score"], "ece": m["ece_10bin"],
                  "pass": (m["brier_skill_score"] is not None and m["brier_skill_score"] > 0 and m["ece_10bin"] < 0.05)}
    cal["overall"] = {"bss": overall["brier_skill_score"], "ece": overall["ece_10bin"],
                      "pass": overall["brier_skill_score"] > 0 and overall["ece_10bin"] < 0.05}
    g["gate2_calibration"] = {"required": "BSS > 0 vs naive regime base rate AND ECE < 0.05 (overall and in each regime)",
                              "detail": cal, "pass": all(v["pass"] for v in cal.values())}
    econ = {}
    for r in ("bull", "bear", "chop"):
        m = per_regime[r]
        econ[r] = {"strategy_net": m["strategy_mean_net_per_call"], "coinflip_net": m["coinflip_expected_net_per_call"],
                   "buy_hold_net": m["buy_hold_mean_net_per_call"],
                   "beats_coinflip": m["strategy_mean_net_per_call"] > m["coinflip_expected_net_per_call"],
                   "beats_buy_hold": m["strategy_mean_net_per_call"] > m["buy_hold_mean_net_per_call"]}
        econ[r]["pass"] = econ[r]["beats_coinflip"] and econ[r]["beats_buy_hold"]
    g["gate3_economic_edge"] = {"required": "net of 20 bps RT beats coin-flip (-20 bps) AND buy-and-hold in EVERY regime",
                                "detail": econ, "pass": all(v["pass"] for v in econ.values())}
    stab = {r: {"strategy_net": per_regime[r]["strategy_mean_net_per_call"],
                "severe_negative_ev": per_regime[r]["strategy_mean_net_per_call"] < SEVERE_NEG_EV} for r in ("bull", "bear", "chop")}
    g["gate4_regime_stability"] = {"required": f"no regime with mean net per call < {SEVERE_NEG_EV:.4f} (-50 bps)",
                                   "detail": stab, "pass": not any(v["severe_negative_ev"] for v in stab.values())}
    allpass = all(g[k]["pass"] for k in g)
    g["verdict"] = "GO (eligible for 7-30 day live shadow probation; still not public)" if allpass else "FAIL / HOLD SHADOW MODE"
    return g

def main():
    os.makedirs(OUT, exist_ok=True)
    rng = np.random.default_rng(20261227)
    panel = build_panel()
    panel.to_csv(os.path.join(OUT, "feature_panel.csv"), index=False)
    calls, folds = walk_forward(panel)
    calls = add_bands(calls)
    calls["direction"] = np.where(calls["p_up"] >= 0.5, "up", "down")
    calls["outcome"] = np.where(~calls["resolved"], "unresolved",
                                np.where(((calls["direction"] == "up") & (calls["fwd_ret_24h"] > 0)) |
                                         ((calls["direction"] == "down") & (calls["fwd_ret_24h"] <= 0)), "win", "miss"))
    calls["model_version"] = MODEL_VERSION
    calls.to_csv(os.path.join(OUT, "oot_calls_ledger.csv"), index=False)

    resolved = calls[calls["resolved"]]
    per_regime = {r: evaluate(resolved[resolved["regime"] == r], rng) for r in ("bull", "bear", "chop")}
    overall = evaluate(resolved, rng)
    per_coin = {c: evaluate(resolved[resolved["coin"] == c], rng) for c in COINS}
    g = gates(per_regime, overall)

    # regime coverage over OOT decision dates (BTC market regime)
    btc_days = panel[(panel["coin"] == "BTC") & (panel["decision_utc"] >= OOT_START)].dropna(subset=["regime"])
    regime_days = btc_days["regime"].value_counts().to_dict()
    # regime spells
    spells = []
    prev = None
    for _, row in btc_days.sort_values("decision_utc").iterrows():
        if row["regime"] != prev:
            spells.append({"regime": row["regime"], "start": str(row["decision_utc"].date()), "end": str(row["decision_utc"].date()), "days": 1})
            prev = row["regime"]
        else:
            spells[-1]["end"] = str(row["decision_utc"].date()); spells[-1]["days"] += 1

    manifest = json.load(open(os.path.join(DATA, "manifest.json")))
    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "SHADOW / OFFLINE ONLY - not published",
        "model_version": MODEL_VERSION,
        "universe": COINS,
        "data_source": manifest["source"],
        "dataset": [{k: s[k] for k in ("symbol", "interval", "bars", "first_open_utc", "last_open_utc", "gaps", "sha256")} for s in manifest["series"]],
        "oot_start": str(OOT_START.date()),
        "oot_calls_total": int(len(calls)),
        "oot_calls_resolved": int(calls["resolved"].sum()),
        "oot_calls_unresolved": int((~calls["resolved"]).sum()),
        "regime_days_oot": regime_days,
        "regime_spells_oot": spells,
        "config": {"refit_days": REFIT_DAYS, "calib_days": CALIB_DAYS, "l2": L2, "cost_rt": COST_RT,
                   "features": FEATURES, "prob_bins": PROB_BINS, "min_matches": MIN_MATCHES,
                   "severe_neg_ev_threshold": SEVERE_NEG_EV,
                   "regime_rule": "bull: BTC close>SMA200 & SMA50>SMA200 & SMA50 20d slope>0 & 30d ret>0; bear: mirror image; else chop"},
        "overall": overall,
        "per_regime": per_regime,
        "per_coin": per_coin,
        "gates": g,
        "folds": folds,
    }
    with open(os.path.join(OUT, "backtest_results.json"), "w") as f:
        json.dump(summary, f, indent=2, default=str)

    rows = []
    for name, m in [("overall", overall)] + list(per_regime.items()) + [(f"coin_{c}", per_coin[c]) for c in COINS]:
        rows.append({"segment": name, **{k: v for k, v in m.items() if not isinstance(v, (list, dict))}})
    pd.DataFrame(rows).to_csv(os.path.join(OUT, "backtest_summary.csv"), index=False)
    pd.DataFrame(folds).drop(columns=["base_rates"]).to_csv(os.path.join(OUT, "walkforward_folds.csv"), index=False)

    print(json.dumps({"oot_calls_resolved": summary["oot_calls_resolved"], "regime_days_oot": regime_days,
                      "verdict": g["verdict"]}, indent=1))
    for name in ("overall", "bull", "bear", "chop"):
        m = overall if name == "overall" else per_regime[name]
        print(name, json.dumps({k: m[k] for k in ("n", "unique_decision_dates", "hit_rate", "observed_up_rate", "mean_predicted_p_up",
              "brier_skill_score", "brier_skill_score_raw", "ece_10bin", "ece_10bin_raw_uncalibrated", "strategy_mean_gross_per_call",
              "strategy_mean_net_per_call", "strategy_mean_net_95ci_date_bootstrap", "buy_hold_mean_net_per_call",
              "long_flat_mean_net_per_call", "share_long_calls")}, default=str))
    for k in ("gate1_sample_size", "gate2_calibration", "gate3_economic_edge", "gate4_regime_stability"):
        print(k, g[k]["pass"])

if __name__ == "__main__":
    main()
