"""Step 2: download full daily NAV history from mfapi.in (mirror of AMFI NAV history)
for every Regular/Direct growth code in the universe plus benchmark-proxy codes.
Cached as data/nav/<code>.json -> {"meta":..., "nav":[["YYYY-MM-DD", nav], ...] ascending}.

Daily mode (default): a cached file is brought up to date from AMFI NAVAll.txt (one download for all
codes). If the cache is more than 4 days behind NAVAll, the full history is fetched again from mfapi.in.
--full: fetch every history again (run weekly: picks up AMFI back-corrections that mfapi.in carries)."""
import json, os, sys, re, datetime as dt
from concurrent.futures import ThreadPoolExecutor, as_completed
from common import DATA, NAVDIR, RAW, http_json

universe = json.load(open(os.path.join(DATA, "universe.json")))
codes = set()
for f in universe:
    codes.update(f["regular_codes"]); codes.update(f["direct_codes"])

# Benchmark / risk-free proxies: pick long-history index funds & a liquid fund by name from AMFI list
PROXY_PATTERNS = {
    "NIFTY50": r"^UTI Nifty 50 Index Fund$|^UTI NIFTY 50 Index Fund$|^UTI Nifty 50 Index Fund\b",
    "NIFTY_NEXT50": r"^ICICI Prudential Nifty Next 50 Index Fund",
    "NIFTY100": r"Nifty 100 Index Fund|NIFTY 100 Index Fund",
    "NIFTY500": r"Nifty 500 Index Fund|NIFTY 500 Index Fund",
    "MIDCAP150": r"Nifty Midcap 150 Index Fund|NIFTY MIDCAP 150 INDEX FUND",
    "SMALLCAP250": r"Nifty Smallcap 250 Index Fund|NIFTY SMALLCAP 250 INDEX FUND",
}
proxies = {}
for line in open(os.path.join(RAW, "NAVAll.txt"), encoding="utf-8", errors="ignore"):
    p = line.strip().split(";")
    if len(p) == 8 and p[0].isdigit() and "growth" in p[5].lower() and p[7][-4:] >= str(dt.date.today().year - 1):
        for k, rx in PROXY_PATTERNS.items():
            if re.search(rx, p[3], re.I):
                proxies.setdefault(k, []).append(dict(code=p[0], name=p[3], plan=p[4]))
json.dump(proxies, open(os.path.join(DATA, "proxy_candidates.json"), "w"), indent=1)
for v in proxies.values():
    codes.update(x["code"] for x in v)


FULL = "--full" in sys.argv
LATEST = {}
for line in open(os.path.join(RAW, "NAVAll.txt"), encoding="utf-8", errors="ignore"):
    p = line.strip().split(";")
    if len(p) == 8 and p[0].isdigit():
        try:
            LATEST[p[0]] = (dt.datetime.strptime(p[7], "%d-%b-%Y").date(), float(p[6]))
        except ValueError:
            pass


def fetch(code):
    out = os.path.join(NAVDIR, f"{code}.json")
    if os.path.exists(out) and not FULL:
        cur = json.load(open(out))
        if code not in LATEST or not cur["nav"]:
            return code, "cached"
        ld, lv = LATEST[code]
        last = dt.date.fromisoformat(cur["nav"][-1][0])
        if ld <= last:
            return code, "current"
        if (ld - last).days <= 4 and lv > 0:
            cur["nav"].append([ld.isoformat(), lv])
            json.dump(cur, open(out, "w"))
            return code, "appended"
    d = http_json(f"https://api.mfapi.in/mf/{code}", timeout=60)
    navs = []
    for x in d.get("data", []):
        try:
            dd, mm, yy = x["date"].split("-")
            v = float(x["nav"])
            if v > 0:
                navs.append([f"{yy}-{mm}-{dd}", v])
        except Exception:
            pass
    navs.sort()
    # mfapi.in can lag AMFI by a day: add AMFI's newest NAV when it is newer and close (<= 4 days)
    if navs and code in LATEST:
        ld, lv = LATEST[code]
        last = dt.date.fromisoformat(navs[-1][0])
        if last < ld and (ld - last).days <= 4 and lv > 0:
            navs.append([ld.isoformat(), lv])
    json.dump({"meta": d.get("meta", {}), "nav": navs}, open(out, "w"))
    return code, len(navs)


done = err = 0
kinds = {}
with ThreadPoolExecutor(8) as ex:
    futs = [ex.submit(fetch, c) for c in sorted(codes)]
    for fu in as_completed(futs):
        try:
            _, k = fu.result(); done += 1
            k = k if isinstance(k, str) else "fetched"
            kinds[k] = kinds.get(k, 0) + 1
        except Exception as e:
            err += 1; print("ERR", e, file=sys.stderr)
        if (done + err) % 200 == 0:
            print(done + err, "/", len(codes), flush=True)
print("done", done, "errors", err, kinds)
