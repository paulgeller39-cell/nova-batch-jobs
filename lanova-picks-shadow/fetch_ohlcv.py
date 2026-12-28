#!/usr/bin/env python3
"""Download real historical OHLCV for established coins from Binance public market-data API.

Source: https://data-api.binance.vision/api/v3/klines (public, no key).
No synthetic bars are created. Gaps are reported, never filled.
Incomplete (still-open) bars are dropped.
"""
import json, time, csv, os, sys, urllib.request, hashlib
from datetime import datetime, timezone

BASE = "https://data-api.binance.vision/api/v3/klines"
COINS = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "AVAX", "LINK", "DOGE", "SUI"]
START_MS = int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
INTERVAL_MS = {"1d": 86_400_000, "4h": 14_400_000}

def get(url):
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "lanova-picks-shadow-research/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            print("retry", attempt, url, e, file=sys.stderr)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("failed " + url)

def fetch(symbol, interval):
    step = INTERVAL_MS[interval]
    start = START_MS
    rows = {}
    while True:
        url = f"{BASE}?symbol={symbol}&interval={interval}&startTime={start}&limit=1000"
        data = get(url)
        if not data:
            break
        for k in data:
            rows[int(k[0])] = k
        last = int(data[-1][0])
        if len(data) < 1000:
            break
        start = last + step
        time.sleep(0.15)
    now_ms = int(time.time() * 1000)
    out = []
    dropped_open = 0
    for t in sorted(rows):
        k = rows[t]
        close_time = int(k[6])
        if close_time >= now_ms:  # bar not closed yet
            dropped_open += 1
            continue
        out.append({
            "open_time_ms": t,
            "open_time_utc": datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "open": k[1], "high": k[2], "low": k[3], "close": k[4],
            "volume": k[5], "quote_volume": k[7], "trades": k[8],
        })
    return out, dropped_open

def main():
    os.makedirs(OUT, exist_ok=True)
    manifest = {"source": BASE, "downloaded_at_utc": datetime.now(timezone.utc).isoformat(), "series": []}
    for coin in COINS:
        for interval in ["1d", "4h"]:
            rows, dropped = fetch(coin + "USDT", interval)
            path = os.path.join(OUT, f"{coin}USDT_{interval}.csv")
            with open(path, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
            step = INTERVAL_MS[interval]
            gaps = []
            for a, b in zip(rows, rows[1:]):
                d = b["open_time_ms"] - a["open_time_ms"]
                if d != step:
                    gaps.append({"after": a["open_time_utc"], "missing_bars": d // step - 1})
            bad = 0
            for r in rows:
                o, h, l, c = (float(r[x]) for x in ("open", "high", "low", "close"))
                if not (h >= max(o, c) and l <= min(o, c) and l > 0):
                    bad += 1
            sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
            m = {"coin": coin, "symbol": coin + "USDT", "interval": interval, "bars": len(rows),
                 "first_open_utc": rows[0]["open_time_utc"], "last_open_utc": rows[-1]["open_time_utc"],
                 "dropped_incomplete_bars": dropped, "gaps": gaps, "ohlc_invariant_violations": bad,
                 "sha256": sha, "file": os.path.relpath(path, os.path.dirname(OUT))}
            manifest["series"].append(m)
            print(coin, interval, len(rows), m["first_open_utc"], m["last_open_utc"], "gaps", len(gaps), "bad", bad, flush=True)
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

if __name__ == "__main__":
    main()
