"""Step 5: historical snapshots of each fund's Groww page from the Internet Archive (Wayback
Machine). Pages archived since ~2022 embed the fund's managers (with start dates) and full
portfolio (holdings with sector / instrument / rating) as of that date.
For each fund we take the snapshot closest to 1, 2, 3 and 4 years before the as-of date
(within +/-120 days). Only a compact parsed record is stored: data/wayback/<fund_id>.json"""
import json, os, re, sys, time, datetime as dt, collections
from concurrent.futures import ThreadPoolExecutor, as_completed
from common import DATA, WAYBACK, http_get

TARGET_YEARS = [1, 3]
GAP = 3.0  # seconds between requests (Internet Archive rate limit)
WINDOW = 120
meta = json.load(open(os.path.join(DATA, "compute_meta.json")))
asof = dt.date.fromisoformat(meta["asof"])
gmap = json.load(open(os.path.join(DATA, "groww_map.json")))
only = set(sys.argv[1:])


import threading
_lock = threading.Lock()
_last = [0.0]


def polite_get(url):
    """Serialised, rate-limited GET; on connection refusal waits 5 min and retries (up to 6x)."""
    for attempt in range(6):
        with _lock:
            wait = _last[0] + GAP - time.time()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        try:
            return http_get(url, timeout=90, retries=1)
        except Exception as e:
            code = getattr(e, "code", None)
            if code in (404, 410):
                raise
            print("  archive unavailable (", e, ") - pausing 5 min", flush=True)
            time.sleep(300)
    raise RuntimeError("archive unreachable")


def cdx(slug):
    url = ("https://web.archive.org/cdx/search/cdx?url=groww.in/mutual-funds/" + slug +
           "&output=json&fl=timestamp,statuscode&filter=statuscode:200&collapse=timestamp:8")
    rows = json.loads(polite_get(url))
    return [(r[0], slug) for r in rows[1:]]


def parse(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        nd = json.loads(m.group(1))
    except Exception:
        return None
    # locate the scheme object (has fund_manager_details / holdings)
    stack = [nd]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if "holdings" in o and "fund_manager_details" in o:
                return o
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    return None


def compact(sch, ts):
    hold = sch.get("holdings") or []
    sec, ins, rat = collections.Counter(), collections.Counter(), collections.Counter()
    pdates = collections.Counter()
    for h in hold:
        w = h.get("corpus_per") or 0
        sec[h.get("sector_name") or "Unclassified"] += w
        ins[h.get("instrument_name") or h.get("nature_name") or "Other"] += w
        rat[h.get("rating") or "Unrated/NA"] += w
        if h.get("portfolio_date"):
            pdates[h["portfolio_date"][:10]] += 1
    return dict(snapshot=f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", wayback_ts=ts,
                portfolio_date=pdates.most_common(1)[0][0] if pdates else None,
                managers=[dict(name=(m.get("person_name") or "").strip(),
                               date_from=(m.get("date_from") or "")[:10])
                          for m in (sch.get("fund_manager_details") or [])],
                fund_manager_field=sch.get("fund_manager"), aum=sch.get("aum"),
                n_holdings=len(hold), sector=dict(sec), instrument=dict(ins), rating=dict(rat),
                holdings=[dict(company=h.get("company_name"), stock_id=h.get("stock_search_id"),
                               sector=h.get("sector_name"), instrument=h.get("instrument_name") or h.get("nature_name"),
                               nature=h.get("nature_name"), rating=h.get("rating"), weight=h.get("corpus_per"))
                          for h in hold])


def run(fid, slugs):
    out = os.path.join(WAYBACK, f"{fid}.json")
    if os.path.exists(out):
        return fid, "cached"
    snaps = cdx(slugs[0]) if slugs[0] else []
    if len(snaps) < 2 and slugs[1]:
        try:
            snaps += cdx(slugs[1])
        except Exception:
            pass
    res = {"fund_id": fid, "slugs": slugs, "n_archived": len(snaps), "snapshots": []}
    used = set()
    for y in TARGET_YEARS:
        tgt = asof.replace(year=asof.year - y)
        cands = sorted(snaps, key=lambda x: abs((dt.date(int(x[0][:4]), int(x[0][4:6]), int(x[0][6:8])) - tgt).days))
        for ts, slug in cands[:4]:  # try a few nearest in case an old capture lacks data
            d = dt.date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))
            if abs((d - tgt).days) > WINDOW or ts in used:
                break
            try:
                html = polite_get(f"https://web.archive.org/web/{ts}id_/https://groww.in/mutual-funds/{slug}"
                                  ).decode("utf-8", "ignore")
            except Exception as e:
                if getattr(e, "code", None) in (404, 410):
                    continue
                raise
            sch = parse(html)
            if sch:
                c = compact(sch, ts); c["target_years_ago"] = y
                res["snapshots"].append(c); used.add(ts)
                break
    json.dump(res, open(out, "w"))
    return fid, len(res["snapshots"])


grp = {f["fund_id"]: f["group"] for f in json.load(open(os.path.join(DATA, "funds.json")))}
order = {"Equity": 0, "Hybrid": 1, "Debt": 2}
jobs = [(fid, [m.get("direct"), m.get("regular")]) for fid, m in sorted(gmap.items(), key=lambda x: (order.get(grp.get(x[0]), 3), x[0]))
        if (not only or fid in only) and fid in grp]
done = 0
with ThreadPoolExecutor(2) as ex:
    futs = [ex.submit(run, fid, s) for fid, s in jobs]
    for fu in as_completed(futs):
        done += 1
        try:
            fid, n = fu.result()
        except Exception as e:
            print("ERR", e, file=sys.stderr, flush=True)
        if done % 25 == 0 or only:
            print(done, "/", len(jobs), fid, n, flush=True)
print("finished")
