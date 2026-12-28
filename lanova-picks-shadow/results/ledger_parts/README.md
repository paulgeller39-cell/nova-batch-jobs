# OOT shadow call ledger, split into parts

The full ledger `results/oot_calls_ledger.csv` (19,199 calls plus header; SHA-256 `8b04ba5ee8360c62cb0a48e11927d2a9711242297ad60cc931c9be7924d70878`) is split into four parts because of file-size limits on the upload path. Each part carries the header row.

Rebuild it from the repository root with:

```bash
cd lanova-picks-shadow/results
head -1 ledger_parts/oot_calls_ledger.part1of4.csv > oot_calls_ledger.csv
for f in ledger_parts/oot_calls_ledger.part{1,2,3,4}of4.csv; do tail -n +2 "$f"; done >> oot_calls_ledger.csv
sha256sum oot_calls_ledger.csv
```

Running `python3 picks_walkforward.py` also regenerates the full ledger directly.
