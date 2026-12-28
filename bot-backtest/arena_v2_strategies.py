#!/usr/bin/env python3
"""
LanovaCrypto Bot Arena v2.1 — Institutional-Grade Paper-Trading Strategy Engine
===============================================================================
STRICTLY 100% PAPER-TRADING ONLY.
LIVE_EXECUTION_ENABLED = False
MIRROR_TRADING_ENABLED = False

Key Structural Upgrades over v1/v2 (1H naive bar bots):
  1. 4-Hour Bar Aggregation (resampled cleanly from 1H bars) so expected swing moves (4-12%)
     clear round-trip DEX fees + slippage (0.90% majors / 1.70% memes) with margin.
  2. SOL Macro-Regime Gate: trend/breakout long-only spot strategies require SOL 4H close > SOL EMA-20
     (avoiding long-only entries into severe -20% to -49% Solana bear legs). Reclaim strategies require
     bullish confirmation bar + no panic-dump ADX breakdown.
  3. Fee- & Slippage-Aware ATR Edge Filter: require 4H ATR% >= 1.5x round-trip cost.
  4. Volatility-Adjusted (ATR) Initial Stop + Breakeven Step-Up + Chandelier Trailing TP + Time-Stop.
  5. Risk-Parity / Volatility-Scaled Paper Sizing ($40-$120 scaled inversely to ATR) +
     12-hour (3x 4H bar) Cooldown after 2 consecutive stops + Rolling Drawdown Circuit Breaker
     (half-size at 12% DD, hard pause at 20% DD or $40 UTC-day closed loss).

Evaluated on a STRICTLY OUT-OF-TIME chronological 50/50 split across all 9 Bot Arena Solana tokens.
"""

import json, math, os
from datetime import datetime, timezone
from collections import defaultdict

# === HARD SAFETY GUARDRAILS ===
PAPER_TRADING_ONLY = True
LIVE_EXECUTION_ENABLED = False
MIRROR_TRADING_ENABLED = False
assert PAPER_TRADING_ONLY is True and LIVE_EXECUTION_ENABLED is False and MIRROR_TRADING_ENABLED is False

BARS_DIR = "/workspace/lanova-bot-arena/data/bars"
OUT_JSON = "/workspace/lanova-bot-arena/results_bar_v2_oot.json"

SLIP = {"major": 0.001, "meme": 0.005}
TX_FEE_PER_SIDE = 0.001
BASE_NOTIONAL = 100.0
REF_BANKROLL = 1000.0
TARGET_VOL_PCT = 0.045          # 4.5% 4H ATR target for risk-parity sizing
MIN_SIZE_USD = 40.0
MAX_SIZE_USD = 120.0
SOFT_DD_PCT = 0.12
HARD_DD_PCT = 0.20
DAILY_LOSS_CAP_USD = 40.0
COOLDOWN_BARS_4H = 3            # 12h cooldown after 2 consecutive stops

SYMBOLS = ["SOL", "JUP", "FARTCOIN", "PYTH", "ORCA", "BONK", "WIF", "POPCAT", "PENGU"]

def resample_4h(bars_1h):
    buckets = {}
    for b in bars_1h:
        ts, o, h, l, c, v = b
        k = (ts // 14400) * 14400
        if k not in buckets:
            buckets[k] = [k, o, h, l, c, v]
        else:
            cur = buckets[k]
            cur[2] = max(cur[2], h)
            cur[3] = min(cur[3], l)
            cur[4] = c
            cur[5] += v
    return sorted(buckets.values(), key=lambda x: x[0])

def ema(vals, n):
    out = [None] * len(vals)
    if len(vals) < n:
        return out
    k = 2.0 / (n + 1.0)
    s = sum(vals[:n]) / n
    out[n - 1] = s
    for i in range(n, len(vals)):
        s = vals[i] * k + s * (1.0 - k)
        out[i] = s
    return out

def sma(vals, n):
    out = [None] * len(vals)
    if len(vals) < n:
        return out
    s = sum(vals[:n])
    out[n - 1] = s / n
    for i in range(n, len(vals)):
        s += vals[i] - vals[i - n]
        out[i] = s / n
    return out

def rsi(closes, n=14):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains, losses = [], []
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag, al = sum(gains) / n, sum(losses) / n
    out[n] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0.0)) / n
        al = (al * (n - 1) + max(-d, 0.0)) / n
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out

def atr_and_adx(bars, n=14):
    L = len(bars)
    atr_arr, adx_arr, pdi_arr, mdi_arr = [None]*L, [None]*L, [None]*L, [None]*L
    if L <= n + 2:
        return atr_arr, adx_arr, pdi_arr, mdi_arr
    tr, pdm, mdm = [0.0]*L, [0.0]*L, [0.0]*L
    for i in range(1, L):
        h, l, pc = bars[i][2], bars[i][3], bars[i-1][4]
        ph, pl = bars[i-1][2], bars[i-1][3]
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
        up, dn = h - ph, pl - l
        pdm[i] = up if (up > dn and up > 0) else 0.0
        mdm[i] = dn if (dn > up and dn > 0) else 0.0
    sm_tr, sm_p, sm_m = sum(tr[1:n+1]), sum(pdm[1:n+1]), sum(mdm[1:n+1])
    atr_arr[n] = sm_tr / n
    dx_vals = []
    for i in range(n, L):
        if i > n:
            sm_tr = sm_tr - (sm_tr/n) + tr[i]
            sm_p = sm_p - (sm_p/n) + pdm[i]
            sm_m = sm_m - (sm_m/n) + mdm[i]
            atr_arr[i] = sm_tr / n
        pdi = 100.0 * sm_p / sm_tr if sm_tr > 0 else 0.0
        mdi = 100.0 * sm_m / sm_tr if sm_tr > 0 else 0.0
        pdi_arr[i], mdi_arr[i] = pdi, mdi
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0 else 0.0
        dx_vals.append((i, dx))
    if len(dx_vals) >= n:
        adx = sum(x[1] for x in dx_vals[:n]) / n
        adx_arr[dx_vals[n-1][0]] = adx
        for k in range(n, len(dx_vals)):
            adx = (adx * (n - 1) + dx_vals[k][1]) / n
            adx_arr[dx_vals[k][0]] = adx
    return atr_arr, adx_arr, pdi_arr, mdi_arr

def build_indicators(bars):
    L = len(bars)
    opens = [b[1] for b in bars]
    highs = [b[2] for b in bars]
    lows = [b[3] for b in bars]
    closes = [b[4] for b in bars]
    vols = [b[5] for b in bars]

    ema12, ema20, ema26, ema50, ema100 = ema(closes,12), ema(closes,20), ema(closes,26), ema(closes,50), ema(closes,100)
    sma20, vol_sma20 = sma(closes,20), sma(vols,20)
    rsi2, rsi14 = rsi(closes,2), rsi(closes,14)
    atr14, adx14, pdi14, mdi14 = atr_and_adx(bars,14)

    macd_line = [ema12[i]-ema26[i] if (ema12[i] is not None and ema26[i] is not None) else None for i in range(L)]
    valid_m = [(i,v) for i,v in enumerate(macd_line) if v is not None]
    macd_sig = [None]*L
    if len(valid_m) >= 9:
        for (idx,_), sv in zip(valid_m, ema([v for _,v in valid_m], 9)):
            macd_sig[idx] = sv

    bb_lo, bb_hi, bb_bw = [None]*L, [None]*L, [None]*L
    for i in range(19, L):
        m = sma20[i]
        sd = math.sqrt(sum((closes[j]-m)**2 for j in range(i-19,i+1))/20.0)
        bb_lo[i], bb_hi[i] = m - 2.0*sd, m + 2.0*sd
        bb_bw[i] = (bb_hi[i]-bb_lo[i])/m if m > 0 else 0.0

    vwap = [None]*L
    win = 24
    for i in range(win-1, L):
        num = sum(((highs[j]+lows[j]+closes[j])/3.0)*max(vols[j],1e-9) for j in range(i-win+1,i+1))
        den = sum(max(vols[j],1e-9) for j in range(i-win+1,i+1))
        vwap[i] = num/den if den > 0 else closes[i]

    tps = [(highs[i]+lows[i]+closes[i])/3.0 for i in range(L)]
    tp_sma = sma(tps, 20)
    cci20 = [None]*L
    for i in range(19, L):
        m = tp_sma[i]
        md = sum(abs(tps[j]-m) for j in range(i-19,i+1))/20.0
        cci20[i] = (tps[i]-m)/(0.015*md) if md > 0 else 0.0

    raw_k = [None]*L
    for i in range(13, L):
        hh, ll = max(highs[i-13:i+1]), min(lows[i-13:i+1])
        raw_k[i] = 100.0*(closes[i]-ll)/(hh-ll) if hh > ll else 50.0
    stoch_k = [None]*L
    for i in range(15, L):
        if None not in (raw_k[i], raw_k[i-1], raw_k[i-2]):
            stoch_k[i] = (raw_k[i]+raw_k[i-1]+raw_k[i-2])/3.0

    don_hi20 = [max(highs[i-20:i]) if i >= 20 else None for i in range(L)]
    don_lo10 = [min(lows[i-10:i]) if i >= 10 else None for i in range(L)]

    st_dir = [0]*L
    upper_f, lower_f, direction = None, None, 1
    for i in range(14, L):
        if atr14[i] is None: continue
        hl2 = (highs[i]+lows[i])/2.0
        ub, lb = hl2 + 3.0*atr14[i], hl2 - 3.0*atr14[i]
        if upper_f is None:
            upper_f, lower_f = ub, lb
        else:
            upper_f = ub if (ub < upper_f or closes[i-1] > upper_f) else upper_f
            lower_f = lb if (lb > lower_f or closes[i-1] < lower_f) else lower_f
            if direction == 1 and closes[i] < lower_f: direction = -1
            elif direction == -1 and closes[i] > upper_f: direction = 1
        st_dir[i] = direction

    ranges = [highs[i]-lows[i] for i in range(L)]
    nr7 = [i >= 7 and ranges[i] == min(ranges[i-6:i+1]) and ranges[i] > 0 for i in range(L)]

    return {
        "open": opens, "high": highs, "low": lows, "close": closes, "vol": vols,
        "ema12": ema12, "ema20": ema20, "ema26": ema26, "ema50": ema50, "ema100": ema100,
        "sma20": sma20, "vol_sma20": vol_sma20, "rsi2": rsi2, "rsi14": rsi14,
        "atr14": atr14, "adx14": adx14, "pdi14": pdi14, "mdi14": mdi14,
        "macd": macd_line, "macd_sig": macd_sig, "bb_lo": bb_lo, "bb_hi": bb_hi, "bb_bw": bb_bw,
        "vwap": vwap, "cci20": cci20, "stoch_k": stoch_k,
        "don_hi20": don_hi20, "don_lo10": don_lo10, "st_dir": st_dir, "nr7": nr7,
    }

STRATEGY_PAIRS = [
    ("vwap_reversion",      "vwap_reclaim_v2"),
    ("rsi_reversion",       "rsi_reclaim_v2"),
    ("connors_rsi2",        "connors_rsi2_v2"),
    ("bollinger_reversion", "bollinger_reclaim_v2"),
    ("cci_reversion",       "cci_recovery_v2"),
    ("stoch_reversion",     "stoch_trend_v2"),
    ("ema_trend",           "ema_trend_v2"),
    ("ema_pullback",        "ema_pullback_v2"),
    ("donchian",            "donchian_v2"),
    ("keltner_breakout",    "keltner_v2"),
    ("supertrend_follow",   "supertrend_v2"),
    ("macd_momentum",       "macd_confirmed_v2"),
    ("nr7_breakout",        "nr7_v2"),
    ("squeeze_breakout",    "squeeze_v2"),
]

def entry_before(name, ind, i):
    c = ind["close"][i]
    if name == "vwap_reversion": return ind["vwap"][i] is not None and c < ind["vwap"][i]*0.98
    if name == "rsi_reversion": return ind["rsi14"][i] is not None and ind["rsi14"][i] < 30.0
    if name == "connors_rsi2": return ind["rsi2"][i] is not None and ind["ema100"][i] is not None and ind["rsi2"][i] < 10.0 and c > ind["ema100"][i]
    if name == "bollinger_reversion": return ind["bb_lo"][i] is not None and c < ind["bb_lo"][i]
    if name == "cci_reversion": return ind["cci20"][i] is not None and ind["cci20"][i] < -100.0
    if name == "stoch_reversion":
        k, pk = ind["stoch_k"][i], ind["stoch_k"][i-1]
        return None not in (k,pk) and pk < 20.0 and k > 20.0
    if name == "ema_trend":
        a,b,pa,pb = ind["ema12"][i], ind["ema26"][i], ind["ema12"][i-1], ind["ema26"][i-1]
        return None not in (a,b,pa,pb) and pa <= pb and a > b
    if name == "ema_pullback":
        e20,e50 = ind["ema20"][i], ind["ema50"][i]
        return None not in (e20,e50) and e20 > e50 and ind["low"][i] <= e20 and c > e20
    if name == "donchian": return ind["don_hi20"][i] is not None and c > ind["don_hi20"][i]
    if name == "keltner_breakout":
        e20,a = ind["ema20"][i], ind["atr14"][i]
        return None not in (e20,a) and c > e20 + 2.0*a
    if name == "supertrend_follow": return ind["st_dir"][i-1] == -1 and ind["st_dir"][i] == 1
    if name == "macd_momentum":
        m,s,pm,ps = ind["macd"][i], ind["macd_sig"][i], ind["macd"][i-1], ind["macd_sig"][i-1]
        return None not in (m,s,pm,ps) and pm <= ps and m > s
    if name == "nr7_breakout": return ind["nr7"][i-1] and c > ind["high"][i-1]
    if name == "squeeze_breakout":
        bw,e20,a = ind["bb_bw"][i-1], ind["ema20"][i], ind["atr14"][i]
        return None not in (bw,e20,a) and bw < 0.06 and c > e20 + 1.5*a
    return False

def exit_before(name, ind, i):
    c = ind["close"][i]
    if name == "vwap_reversion": return ind["vwap"][i] is not None and c >= ind["vwap"][i]
    if name == "rsi_reversion": return ind["rsi14"][i] is not None and ind["rsi14"][i] > 55.0
    if name == "connors_rsi2": return ind["rsi2"][i] is not None and ind["rsi2"][i] > 65.0
    if name == "bollinger_reversion": return ind["sma20"][i] is not None and c >= ind["sma20"][i]
    if name == "cci_reversion": return ind["cci20"][i] is not None and ind["cci20"][i] >= 0.0
    if name == "stoch_reversion":
        k, pk = ind["stoch_k"][i], ind["stoch_k"][i-1]
        return None not in (k,pk) and pk > 80.0 and k < 80.0
    if name == "ema_trend":
        a,b = ind["ema12"][i], ind["ema26"][i]
        return None not in (a,b) and a < b
    if name == "ema_pullback": return ind["ema20"][i] is not None and c < ind["ema20"][i]
    if name == "donchian": return ind["don_lo10"][i] is not None and c < ind["don_lo10"][i]
    if name == "keltner_breakout": return ind["ema20"][i] is not None and c < ind["ema20"][i]
    if name == "supertrend_follow": return ind["st_dir"][i] == -1
    if name == "macd_momentum":
        m,s = ind["macd"][i], ind["macd_sig"][i]
        return None not in (m,s) and m < s
    if name in ("nr7_breakout", "squeeze_breakout"): return ind["ema20"][i] is not None and c < ind["ema20"][i]
    return False

def entry_after_4h(name, ind, i, rt_cost, sol_bull_ok):
    c, o, pc = ind["close"][i], ind["open"][i], ind["close"][i-1]
    a = ind["atr14"][i]
    adx, pdi, mdi = ind["adx14"][i], ind["pdi14"][i], ind["mdi14"][i]
    e20, e50 = ind["ema20"][i], ind["ema50"][i]
    r14, r2 = ind["rsi14"][i], ind["rsi2"][i]
    v, vsma = ind["vol"][i], ind["vol_sma20"][i]
    if None in (a, adx, pdi, mdi, e20, e50, r14, vsma) or c <= 0:
        return False

    atr_pct = a / c
    # 1. Fee-aware edge filter on 4H bars: expected 4H ATR move must clear 1.5x round-trip cost
    if atr_pct < 1.5 * rt_cost:
        return False

    bullish = c > o and c > pc
    not_panic = not (adx > 36.0 and mdi > pdi)
    trend_up = sol_bull_ok and e20 > e50 and adx >= 20.0 and pdi > mdi
    vol_ok = v >= 1.1 * vsma
    not_exhausted = r14 < 74.0 and (c - e20) < 2.2 * a

    # Reclaim / Mean-Reversion v2 (4H confirmation bar + no panic breakdown)
    if name == "vwap_reclaim_v2":
        vw, pvw = ind["vwap"][i], ind["vwap"][i-1]
        return None not in (vw,pvw) and pc < pvw * 0.99 and c > vw and bullish and not_panic and sol_bull_ok
    if name == "rsi_reclaim_v2":
        pr = ind["rsi14"][i-1]
        return pr is not None and pr < 34.0 and r14 > 37.0 and bullish and not_panic
    if name == "connors_rsi2_v2":
        pr2 = ind["rsi2"][i-1]
        return None not in (pr2, r2) and pr2 < 12.0 and r2 > 28.0 and bullish and not_panic and sol_bull_ok
    if name == "bollinger_reclaim_v2":
        lo, plo = ind["bb_lo"][i], ind["bb_lo"][i-1]
        return None not in (lo,plo) and pc < plo and c > lo and bullish and not_panic
    if name == "cci_recovery_v2":
        cc, pcc = ind["cci20"][i], ind["cci20"][i-1]
        return None not in (cc,pcc) and pcc < -110.0 and cc > -95.0 and bullish and not_panic
    if name == "stoch_trend_v2":
        k, pk = ind["stoch_k"][i], ind["stoch_k"][i-1]
        return None not in (k,pk) and pk < 24.0 and k > 28.0 and bullish and not_panic and sol_bull_ok

    # Trend / Breakout v2 (SOL macro regime gate + ADX + volume + anti-exhaustion)
    if name == "ema_trend_v2":
        a1,b1,pa,pb = ind["ema12"][i], ind["ema26"][i], ind["ema12"][i-1], ind["ema26"][i-1]
        return None not in (a1,b1,pa,pb) and pa <= pb and a1 > b1 and sol_bull_ok and adx >= 20.0 and vol_ok and not_exhausted
    if name == "ema_pullback_v2":
        return trend_up and ind["low"][i-1] <= e20 * 1.01 and c > e20 and bullish and r14 < 66.0 and not_exhausted
    if name == "donchian_v2":
        dh = ind["don_hi20"][i]
        return dh is not None and c > dh and trend_up and vol_ok and not_exhausted
    if name == "keltner_v2":
        return c > e20 + 1.6 * a and trend_up and vol_ok and not_exhausted
    if name == "supertrend_v2":
        return ind["st_dir"][i-1] == -1 and ind["st_dir"][i] == 1 and sol_bull_ok and adx >= 20.0 and vol_ok and not_exhausted
    if name == "macd_confirmed_v2":
        m,s,pm,ps = ind["macd"][i], ind["macd_sig"][i], ind["macd"][i-1], ind["macd_sig"][i-1]
        return None not in (m,s,pm,ps) and pm <= ps and m > s and m > 0 and sol_bull_ok and adx >= 18.0 and not_exhausted
    if name == "nr7_v2":
        return ind["nr7"][i-1] and c > ind["high"][i-1] and trend_up and vol_ok and not_exhausted
    if name == "squeeze_v2":
        bw = ind["bb_bw"][i-1]
        return bw is not None and bw < 0.12 and c > e20 + 1.4 * a and trend_up and vol_ok and not_exhausted
    return False

def simulate_before_1h(strategy_name, ds_1h, split_mode, swap_fee=0.0025):
    events = []
    for sym, d in ds_1h.items():
        bars = d["bars"]
        mid = len(bars) // 2
        lo = 105 if split_mode == "train" else mid
        hi = mid if split_mode == "train" else len(bars) - 1
        for i in range(lo, hi):
            events.append((bars[i][0], sym, i))
    events.sort()
    positions, trades = {}, []
    equity = peak_eq = max_dd = 0.0
    daily_pnl = defaultdict(float)
    kill_tripped = False
    for ts, sym, i in events:
        d = ds_1h[sym]; bars = d["bars"]; ind = d["ind"]; cls = d["class"]
        cost_side = SLIP[cls] + swap_fee + TX_FEE_PER_SIDE
        day_key = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        if sym in positions:
            pos = positions[sym]; o,h,l,c = bars[i][1],bars[i][2],bars[i][3],bars[i][4]
            pos["bars_held"] += 1
            exit_p = None
            stop_p = pos["entry_raw"] * 0.92
            if l <= stop_p: exit_p = min(o, stop_p)
            elif exit_before(strategy_name, ind, i): exit_p = bars[i+1][1] if i+1 < len(bars) else c
            if exit_p is not None:
                ret = ((exit_p*(1-cost_side)) - (pos["entry_raw"]*(1+cost_side))) / (pos["entry_raw"]*(1+cost_side))
                ret_w = max(-1.0, min(2.0, ret))
                pnl = BASE_NOTIONAL * ret_w
                equity += pnl; daily_pnl[day_key] += pnl
                peak_eq = max(peak_eq, equity); max_dd = max(max_dd, peak_eq - equity)
                if peak_eq - equity >= HARD_DD_PCT * REF_BANKROLL: kill_tripped = True
                trades.append({"pnl": pnl, "bars_held_h": pos["bars_held"]})
                del positions[sym]
                continue
        if sym in positions or i+1 >= len(bars) or kill_tripped or daily_pnl[day_key] <= -50.0:
            continue
        if entry_before(strategy_name, ind, i):
            ep = bars[i+1][1]
            if ep > 0:
                positions[sym] = {"entry_raw": ep, "bars_held": 0}
    return summarize(trades, max_dd, kill_tripped)

def simulate_after_4h(strategy_name, ds_4h, sol_regime_map, split_mode, swap_fee=0.0025):
    events = []
    for sym, d in ds_4h.items():
        bars = d["bars"]
        mid = len(bars) // 2
        lo = 55 if split_mode == "train" else mid
        hi = mid if split_mode == "train" else len(bars) - 1
        for i in range(lo, hi):
            events.append((bars[i][0], sym, i))
    events.sort()
    positions, trades = {}, []
    consec_losses = defaultdict(int)
    cooldown_until = defaultdict(lambda: -1)
    equity = peak_eq = max_dd = 0.0
    daily_pnl = defaultdict(float)
    kill_tripped = False
    for ts, sym, i in events:
        d = ds_4h[sym]; bars = d["bars"]; ind = d["ind"]; cls = d["class"]
        cost_side = SLIP[cls] + swap_fee + TX_FEE_PER_SIDE
        rt_cost = 2.0 * cost_side
        day_key = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        if sym in positions:
            pos = positions[sym]; o,h,l,c = bars[i][1],bars[i][2],bars[i][3],bars[i][4]
            pos["bars_held"] += 1
            pos["peak_high"] = max(pos["peak_high"], h)
            a0 = pos["entry_atr"]
            if not pos["be_armed"] and pos["peak_high"] >= pos["entry_raw"] + 1.8 * a0:
                pos["be_armed"] = True
                pos["stop"] = max(pos["stop"], pos["entry_raw"] * (1.0 + rt_cost * 0.5))
            if pos["peak_high"] >= pos["entry_raw"] + 2.4 * a0:
                pos["stop"] = max(pos["stop"], pos["peak_high"] - 2.0 * a0)
            exit_p = None
            if l <= pos["stop"]: exit_p = min(o, pos["stop"])
            elif pos["bars_held"] >= pos["max_hold"]: exit_p = c
            if exit_p is not None:
                ret = ((exit_p*(1-cost_side)) - (pos["entry_raw"]*(1+cost_side))) / (pos["entry_raw"]*(1+cost_side))
                ret_w = max(-1.0, min(2.0, ret))
                pnl = pos["size_usd"] * ret_w
                equity += pnl; daily_pnl[day_key] += pnl
                peak_eq = max(peak_eq, equity); max_dd = max(max_dd, peak_eq - equity)
                if pnl < 0:
                    consec_losses[sym] += 1
                    if consec_losses[sym] >= 2: cooldown_until[sym] = i + COOLDOWN_BARS_4H
                else:
                    consec_losses[sym] = 0
                if peak_eq - equity >= HARD_DD_PCT * REF_BANKROLL: kill_tripped = True
                trades.append({"pnl": pnl, "bars_held_h": pos["bars_held"] * 4})
                del positions[sym]
                continue
        if sym in positions or i+1 >= len(bars) or kill_tripped or daily_pnl[day_key] <= -DAILY_LOSS_CAP_USD or i < cooldown_until[sym]:
            continue
        sol_bull_ok = sol_regime_map.get(ts, False)
        if entry_after_4h(strategy_name, ind, i, rt_cost, sol_bull_ok):
            ep = bars[i+1][1]
            if ep <= 0: continue
            a0 = ind["atr14"][i]
            atr_pct = a0 / ep
            size_usd = max(MIN_SIZE_USD, min(MAX_SIZE_USD, BASE_NOTIONAL * (TARGET_VOL_PCT / max(atr_pct, 0.01))))
            if peak_eq - equity >= SOFT_DD_PCT * REF_BANKROLL:
                size_usd *= 0.5
            is_mr = any(k in strategy_name for k in ("reclaim", "recovery", "rsi2", "stoch_trend"))
            stop_p = ep - (2.4 if is_mr else 2.6) * a0
            max_hold = 12 if is_mr else 24   # 48h MR / 96h trend
            positions[sym] = {"entry_raw": ep, "entry_atr": a0, "stop": stop_p, "peak_high": ep, "be_armed": False, "size_usd": size_usd, "bars_held": 0, "max_hold": max_hold}
    return summarize(trades, max_dd, kill_tripped)

def summarize(trades, max_dd, kill_tripped):
    n = len(trades)
    if n == 0:
        return {"trades": 0, "win_rate_pct": 0.0, "net_pnl_usd": 0.0, "expectancy_usd": 0.0,
                "profit_factor": 0.0, "max_drawdown_usd": round(max_dd, 2), "avg_hold_h": 0.0, "kill_tripped": kill_tripped}
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
    net = sum(t["pnl"] for t in trades)
    gw, gl = sum(wins), abs(sum(losses))
    pf = round(gw / gl, 2) if gl > 0 else (99.0 if gw > 0 else 0.0)
    return {
        "trades": n, "win_rate_pct": round(100.0*len(wins)/n, 1),
        "net_pnl_usd": round(net, 2), "expectancy_usd": round(net/n, 2),
        "profit_factor": pf, "max_drawdown_usd": round(max_dd, 2),
        "avg_hold_h": round(sum(t["bars_held_h"] for t in trades)/n, 1),
        "kill_tripped": kill_tripped,
    }

def main():
    ds_1h, ds_4h = {}, {}
    for sym in SYMBOLS:
        with open(os.path.join(BARS_DIR, f"{sym}.json")) as f:
            d = json.load(f)
        b1 = d["bars"]
        b4 = resample_4h(b1)
        ds_1h[sym] = {"class": d["class"], "bars": b1, "ind": build_indicators(b1)}
        ds_4h[sym] = {"class": d["class"], "bars": b4, "ind": build_indicators(b4)}

    # Build causal SOL 4H macro-regime map (SOL close > SOL EMA-20 on closed 4H bar)
    sol_b4 = ds_4h["SOL"]["bars"]
    sol_e20 = ds_4h["SOL"]["ind"]["ema20"]
    sol_regime_map = {}
    for idx, b in enumerate(sol_b4):
        if sol_e20[idx] is not None:
            sol_regime_map[b[0]] = (b[4] > sol_e20[idx])

    results = {"meta": {"paper_only": PAPER_TRADING_ONLY, "live_enabled": LIVE_EXECUTION_ENABLED, "mirror_enabled": MIRROR_TRADING_ENABLED}, "pairs": []}
    tot_b, tot_a, tot_b_tr, tot_a_tr = 0.0, 0.0, 0, 0
    tot_b50, tot_a50 = 0.0, 0.0

    print("=== STRICTLY OUT-OF-TIME (OOT) BAR LANE: BEFORE (1H Naive) vs AFTER (4H Institutional v2) ===")
    print(f"{'BEFORE -> AFTER':44s} | {'B_Tr':>4s} {'B_WR':>5s} {'B_PnL':>8s} {'B_PF':>5s} {'B_DD':>6s} || {'A_Tr':>4s} {'A_WR':>5s} {'A_PnL':>8s} {'A_PF':>5s} {'A_DD':>6s} | {'Delta':>8s}")
    print("-" * 124)

    for b_name, a_name in STRATEGY_PAIRS:
        b_oot = simulate_before_1h(b_name, ds_1h, "test", 0.0025)
        a_oot = simulate_after_4h(a_name, ds_4h, sol_regime_map, "test", 0.0025)
        b_tr  = simulate_before_1h(b_name, ds_1h, "train", 0.0025)
        a_tr  = simulate_after_4h(a_name, ds_4h, sol_regime_map, "train", 0.0025)
        b_50  = simulate_before_1h(b_name, ds_1h, "test", 0.005)
        a_50  = simulate_after_4h(a_name, ds_4h, sol_regime_map, "test", 0.005)
        delta = round(a_oot["net_pnl_usd"] - b_oot["net_pnl_usd"], 2)
        tot_b += b_oot["net_pnl_usd"]; tot_a += a_oot["net_pnl_usd"]
        tot_b_tr += b_oot["trades"]; tot_a_tr += a_oot["trades"]
        tot_b50 += b_50["net_pnl_usd"]; tot_a50 += a_50["net_pnl_usd"]
        results["pairs"].append({
            "before_name": b_name, "after_name": a_name,
            "before_oot": b_oot, "after_oot": a_oot,
            "before_train": b_tr, "after_train": a_tr,
            "before_oot_05fee": b_50, "after_oot_05fee": a_50,
            "delta_oot_usd": delta,
        })
        lbl = f"{b_name} -> {a_name}"
        print(f"{lbl:44s} | {b_oot['trades']:4d} {b_oot['win_rate_pct']:4.1f}% {b_oot['net_pnl_usd']:8.2f} {b_oot['profit_factor']:5.2f} {b_oot['max_drawdown_usd']:6.1f} || {a_oot['trades']:4d} {a_oot['win_rate_pct']:4.1f}% {a_oot['net_pnl_usd']:8.2f} {a_oot['profit_factor']:5.2f} {a_oot['max_drawdown_usd']:6.1f} | {delta:+8.2f}")

    print("-" * 124)
    print(f"{'TOTAL (0.25% swap fee / Arena live model)':44s} | {tot_b_tr:4d}       {tot_b:8.2f}              || {tot_a_tr:4d}       {tot_a:8.2f}              | {tot_a - tot_b:+8.2f}")
    print(f"{'TOTAL (0.50% swap fee sensitivity)':44s} |           {tot_b50:8.2f}              ||           {tot_a50:8.2f}              | {tot_a50 - tot_b50:+8.2f}")
    results["totals"] = {
        "before_oot_trades": tot_b_tr, "after_oot_trades": tot_a_tr,
        "before_oot_pnl_usd": round(tot_b, 2), "after_oot_pnl_usd": round(tot_a, 2),
        "delta_oot_pnl_usd": round(tot_a - tot_b, 2),
        "before_oot_05fee_pnl_usd": round(tot_b50, 2), "after_oot_05fee_pnl_usd": round(tot_a50, 2),
        "delta_oot_05fee_pnl_usd": round(tot_a50 - tot_b50, 2),
    }
    with open(OUT_JSON, "w") as f:
        json.dump(results, f, indent=2)

if __name__ == "__main__":
    main()
