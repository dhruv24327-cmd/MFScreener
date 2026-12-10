"""Step 3: Groww public fund data -> current managers (with start dates), current holdings
(sector, instrument, rating), AUM, expense ratio, benchmark, vendor 3Y risk stats & ranks.
Cached as data/groww/<search_id>.json.
--refresh: download the listing and every fund page again (monthly job)."""
import json, os, sys, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from common import DATA, GROWW, http_json

REFRESH = "--refresh" in sys.argv
universe = json.load(open(os.path.join(DATA, "universe.json")))
code2fund = {}
for f in universe:
    for c in f["direct_codes"] + f["regular_codes"]:
        code2fund[c] = f["fund_id"]

# 1) listing of all schemes (Direct growth plans) -> map AMFI scheme_code -> groww search id
lst_path = os.path.join(GROWW, "_listing.json")
if REFRESH or not os.path.exists(lst_path):
    allrows, page = [], 0
    while True:
        url = ("https://groww.in/v1/api/search/v1/derived/scheme?available_for_investment=true"
               f"&doc_type=scheme&page={page}&size=100")
        d = http_json(url)
        rows = d.get("content", [])
        allrows += rows
        if not rows or len(allrows) >= d.get("total_results", 0):
            break
        page += 1
        time.sleep(0.5)
    json.dump(allrows, open(lst_path, "w"))
listing = json.load(open(lst_path))
print("listing rows", len(listing))

fund2slug = {}
for r in listing:
    fid = code2fund.get(str(r.get("scheme_code")))
    if fid and fid not in fund2slug:
        fund2slug[fid] = r.get("direct_search_id") or r.get("id")
print("matched funds", len(fund2slug), "of", len(universe))


def fetch(slug):
    out = os.path.join(GROWW, urllib.parse.quote(slug, safe="") + ".json")
    if os.path.exists(out) and not REFRESH:
        return json.load(open(out, encoding="utf-8"))
    d = http_json("https://groww.in/v1/api/data/mf/web/v4/scheme/search/" + urllib.parse.quote(slug))
    json.dump(d, open(out, "w", encoding="utf-8"))
    time.sleep(0.3)
    return d


# 2) scheme detail: direct page (managers/holdings/fund-level data are shared by both plans).
#    Regular-plan pages mostly redirect/404 on Groww, so they are not fetched.
mapping = {}
with ThreadPoolExecutor(4) as ex:
    futs = {ex.submit(fetch, s): fid for fid, s in fund2slug.items()}
    for i, fu in enumerate(as_completed(futs), 1):
        fid = futs[fu]
        try:
            d = fu.result()
            mapping[fid] = {"direct": d.get("search_id"), "regular": d.get("regular_search_id")}
        except Exception as e:
            print("ERR", fid, e, file=sys.stderr)
        if i % 100 == 0:
            print("direct", i, flush=True)
json.dump(mapping, open(os.path.join(DATA, "groww_map.json"), "w"), indent=1)
print("done", len(mapping))
