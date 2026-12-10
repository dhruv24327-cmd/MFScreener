"""Step 10 (monthly job): check the Groww refresh, then save this month's holdings snapshot.

1. Gate: the number of funds with Groww data must not fall below 80% of the last committed
   mgr_sector.json (Groww can block or change its pages). Exit 2 = keep the old file.
2. Save data/holdings_snapshots/<YYYY-MM>.json: equity-sector weights and asset-type mix per fund.
   After 12 months s09 uses them for the 1Y sector turnover of funds with no archived page.
Usage: py s10_holdings_snapshot.py <path of the previous mgr_sector.json>
"""
import json, os, sys, collections, datetime as dt
from common import DATA

new = json.load(open(os.path.join(DATA, "mgr_sector.json"), encoding="utf-8"))
prev_p = sys.argv[1] if len(sys.argv) > 1 else None
n_new = sum(1 for x in new["fund_extra"] if x.get("groww_matched"))
if prev_p and os.path.exists(prev_p):
    prev = json.load(open(prev_p, encoding="utf-8"))
    n_prev = sum(1 for x in prev["fund_extra"] if x.get("groww_matched"))
    print(f"funds with Groww data: before {n_prev}, now {n_new}")
    if n_new < 0.8 * n_prev:
        print("GATE FAILED: Groww coverage fell more than 20%. The old file is kept.")
        sys.exit(2)

snap = collections.defaultdict(lambda: {"equity_sector": {}, "asset_type": {}})
pdate = {}
for r in new["sector_long"]:
    if r["source"] != "Groww (current)":
        continue
    snap[r["fund_id"]][r["dimension"]][r["bucket"]] = round(r["weight_within_dimension"], 5)
    pdate[r["fund_id"]] = r.get("portfolio_date")
meta = json.load(open(os.path.join(DATA, "compute_meta.json")))
month = meta["asof"][:7]
out_dir = os.path.join(DATA, "holdings_snapshots")
os.makedirs(out_dir, exist_ok=True)
out = {"as_of": meta["asof"], "funds": {fid: {"portfolio_date": pdate.get(fid), **v} for fid, v in snap.items()}}
json.dump(out, open(os.path.join(out_dir, f"{month}.json"), "w", encoding="utf-8"), separators=(",", ":"))
print(f"snapshot {month}: {len(out['funds'])} funds")
