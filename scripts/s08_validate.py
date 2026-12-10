"""Step 8: triangulate the daily NAVs used (mfapi.in mirror of AMFI) against two independent sources.
  A) AMFI NAVAll.txt (official, latest day)                      - every plan used
  B) AMFI official historical NAV report, by date                 - every fund, on every return-window
     start/end date actually used + 24 random dates since 2006
  C) Groww NAV chart feed (independent distributor copy)          - every fund, every overlapping day
Outputs data/validation.json (summary + mismatch rows) used by s07 for the Validation sheet."""
import json, os, re, random, datetime as dt, collections, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from common import DATA, RAW, NAVDIR, http_get, http_json
from metrics import clean_nav, Series, years_back, cagr

funds = json.load(open(os.path.join(DATA, "funds.json")))
mlong = json.load(open(os.path.join(DATA, "metrics_long.json")))
HIST = os.path.join(RAW, "amfi_hist"); os.makedirs(HIST, exist_ok=True)
GSER = os.path.join(DATA, "groww_nav"); os.makedirs(GSER, exist_ok=True)

codes = {}  # code -> (fund_id, plan role)
for f in funds:
    codes[f["code_used"]] = (f["fund_id"], "used")
    if f.get("direct_code") and f["direct_code"] not in codes:
        codes[f["direct_code"]] = (f["fund_id"], "direct")


def raw_nav(code):
    return {d: v for d, v in json.load(open(os.path.join(NAVDIR, f"{code}.json")))["nav"]}


RAWNAV = {c: raw_nav(c) for c in codes}


def same(a, b):
    """NAVs agree if equal to the published precision (abs <= 0.0001 or rel <= 1e-6), allowing
    one source to round to fewer decimals (abs diff < half a unit of the coarser precision)."""
    if abs(a - b) <= 1e-4 + 1e-9:
        return True
    for dp in (3, 2):
        if round(a, dp) == round(b, dp) and (abs(a - round(a, dp)) < 1e-9 or abs(b - round(b, dp)) < 1e-9):
            return True
    return False


def parse_amfi(text):
    out = {}
    for line in text.splitlines():
        p = line.strip().split(";")
        if len(p) >= 8 and p[0].isdigit():
            try:
                out[p[0]] = float(p[-2])
            except ValueError:
                pass
    return out


summary, mism = {}, []

# ---------------------------------------------------------------- A) latest day vs NAVAll.txt
latest = {}
for line in open(os.path.join(RAW, "NAVAll.txt"), encoding="utf-8", errors="ignore"):
    p = line.strip().split(";")
    if len(p) == 8 and p[0].isdigit():
        try:
            latest[p[0]] = (dt.datetime.strptime(p[7], "%d-%b-%Y").date().isoformat(), float(p[6]))
        except ValueError:
            pass
n = ok = 0
for c in codes:
    if c in latest:
        d, v = latest[c]
        if d in RAWNAV[c]:
            n += 1
            if same(RAWNAV[c][d], v):
                ok += 1
            else:
                mism.append(dict(check="A_latest_AMFI", code=c, fund_id=codes[c][0], date=d,
                                 mfapi=RAWNAV[c][d], other=v))
summary["A_latest_AMFI"] = dict(compared=n, matched=ok)
print("A", summary["A_latest_AMFI"], flush=True)

# ---------------------------------------------------------------- B) AMFI official history by date
dates = set()
for r in mlong:
    dates.add(r["window_start"]); dates.add(r["window_end"])
rnd = random.Random(42)
start, end = dt.date(2006, 4, 3), dt.date(2026, 11, 10)
while len(dates) < len(set(dates)) + 24 and len([1 for _ in range(1)]):
    break
extra = set()
while len(extra) < 24:
    d = start + dt.timedelta(days=rnd.randrange((end - start).days))
    if d.weekday() < 5:
        extra.add(d.isoformat())
dates |= extra
# keep only dates where at least one fund actually has a NAV (window dates can be holidays for some)
dates = sorted(dates)
print("B dates to fetch:", len(dates), flush=True)


def fetch_day(d):
    p = os.path.join(HIST, f"{d}.txt")
    if not os.path.exists(p):
        dd = dt.date.fromisoformat(d).strftime("%d-%b-%Y")
        b = http_get(f"https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={dd}&todt={dd}", timeout=180)
        open(p, "wb").write(b)
        time.sleep(1)
    return d, parse_amfi(open(p, encoding="utf-8", errors="ignore").read())


official = {}
with ThreadPoolExecutor(3) as ex:
    for fu in as_completed([ex.submit(fetch_day, d) for d in dates]):
        try:
            d, m = fu.result(); official[d] = m
        except Exception as e:
            print("ERR day", e, file=sys.stderr)
n = ok = miss_amfi = 0
per_date = collections.Counter()
for d, m in official.items():
    for c in codes:
        if d not in RAWNAV[c]:
            continue
        if c not in m:
            miss_amfi += 1; continue
        n += 1; per_date[d] += 1
        if same(RAWNAV[c][d], m[c]):
            ok += 1
        else:
            mism.append(dict(check="B_AMFI_history", code=c, fund_id=codes[c][0], date=d,
                             mfapi=RAWNAV[c][d], other=m[c]))
# AMFI's official report is the primary source: store its value as an override wherever the mirror differs
ov_path = os.path.join(DATA, "nav_overrides.json")
ov = json.load(open(ov_path)) if os.path.exists(ov_path) else {}
for m in mism:
    if m["check"] == "B_AMFI_history":
        ov.setdefault(m["code"], {})[m["date"]] = m["other"]
json.dump(ov, open(ov_path, "w"), indent=0)
summary["B_AMFI_history"] = dict(dates=len(official), compared=n, matched=ok, not_in_amfi_report=miss_amfi,
                                 window_dates=len({r['window_start'] for r in mlong} | {r['window_end'] for r in mlong}))
print("B", summary["B_AMFI_history"], flush=True)

# ---------------------------------------------------------------- C) Groww full daily series
def fetch_groww(c):
    p = os.path.join(GSER, f"{c}.json")
    if not os.path.exists(p):
        d = http_json(f"https://groww.in/v1/api/data/mf/web/v1/scheme/{c}/graph?benchmark=false", timeout=60)
        ser = [[(dt.datetime.fromtimestamp(t / 1000 + 19800, dt.timezone.utc)).date().isoformat(), v]
               for t, v in (d.get("folio") or {}).get("data") or []]
        json.dump(ser, open(p, "w"))
        time.sleep(0.2)
    return c, {a: b for a, b in json.load(open(p))}


groww = {}
used_codes = [f["code_used"] for f in funds]
with ThreadPoolExecutor(4) as ex:
    for i, fu in enumerate(as_completed([ex.submit(fetch_groww, c) for c in used_codes]), 1):
        try:
            c, s = fu.result(); groww[c] = s
        except Exception as e:
            print("ERR groww", e, file=sys.stderr)
        if i % 200 == 0:
            print("C", i, flush=True)
fund_rows = []
tot_n = tot_ok = 0
for f in funds:
    c = f["code_used"]; g = groww.get(c) or {}; a = RAWNAV[c]
    common = sorted(set(a) & set(g))
    bad = [d for d in common if not same(a[d], g[d])]
    only_mfapi = len(set(a) - set(g)); only_groww_after = len([d for d in g if d >= min(a) and d not in a]) if a else 0
    tot_n += len(common); tot_ok += len(common) - len(bad)
    fund_rows.append(dict(fund_id=f["fund_id"], code=c, groww_points=len(g), mfapi_points=len(a), common_days=len(common),
                          mismatched_days=len(bad), pct_days_matched=(1 - len(bad) / len(common)) if common else None,
                          days_only_in_mfapi=only_mfapi, days_only_in_groww=only_groww_after,
                          groww_history_start=min(g) if g else None, mfapi_history_start=min(a) if a else None))
    for d in bad[:50]:
        mism.append(dict(check="C_Groww_series", code=c, fund_id=f["fund_id"], date=d, mfapi=a[d], other=g[d]))
summary["C_Groww_series"] = dict(funds=sum(1 for r in fund_rows if r["common_days"]), compared=tot_n, matched=tot_ok,
                                 funds_100pct=sum(1 for r in fund_rows if r["common_days"] and r["mismatched_days"] == 0))
print("C", summary["C_Groww_series"], flush=True)

# ---------------------------------------------------------------- D) return-level agreement with Groww
# Groww adjusts history for face-value changes, so levels differ by x10/x100; returns do not.
# Compare (1) daily returns on consecutive common days and (2) the period returns actually reported.
overrides = json.load(open(os.path.join(DATA, "nav_overrides.json"))) if os.path.exists(os.path.join(DATA, "nav_overrides.json")) else {}
asof = max(r["window_end"] for r in mlong)
win = {(r["fund_id"], r["horizon"]): r for r in mlong}
ret_rows, dd_n, dd_ok = [], 0, 0
rowmap = {r["fund_id"]: r for r in fund_rows}
for f in funds:
    c = f["code_used"]; g = groww.get(c) or {}
    raw = dict(RAWNAV[c]); raw.update({d: v for d, v in overrides.get(c, {}).items()})
    ours = dict(clean_nav(sorted(raw.items()))[0])
    common = sorted(set(ours) & set(g))
    n = ok = 0
    for d0, d1 in zip(common, common[1:]):
        ra, rg = ours[d1] / ours[d0] - 1, g[d1] / g[d0] - 1
        tol = max(3e-4, 0.011 / ours[d1] if ours[d1] < 50 else 3e-4)
        n += 1; ok += abs(ra - rg) <= tol
    dd_n += n; dd_ok += ok
    rr = rowmap[f["fund_id"]]
    rr.update(daily_returns_compared=n, daily_returns_matched=ok, pct_daily_returns_matched=ok / n if n else None)
    so, sg = Series(sorted(ours.items())), Series(sorted(g.items()))
    for h in ("1Y", "3Y", "5Y", "10Y", "20Y", "SI"):
        w = win.get((f["fund_id"], h))
        if not w or not len(sg):
            continue
        d0, d1 = dt.date.fromisoformat(w["window_start"]), dt.date.fromisoformat(w["window_end"])
        a0, a1 = so.value_on_or_before(d0)[1], so.value_on_or_before(d1)[1]
        gd0, g0 = sg.value_on_or_before(d0); gd1, g1 = sg.value_on_or_before(d1)
        if gd0 is None or gd1 is None or (d0 - gd0).days > 5 or (d1 - gd1).days > 5:
            continue
        ro, rg = cagr(a0, a1, d0, d1), cagr(g0, g1, d0, d1)
        ret_rows.append(dict(fund_id=f["fund_id"], horizon=h, ours=ro, groww=rg, diff_pp=(ro - rg) * 100))
ad = sorted(abs(r["diff_pp"]) for r in ret_rows)
summary["D_daily_returns_vs_Groww"] = dict(compared=dd_n, matched=dd_ok)
summary["E_period_returns_vs_Groww"] = dict(compared=len(ad), within_0_01pp=sum(x <= 0.01 for x in ad),
                                            within_0_10pp=sum(x <= 0.10 for x in ad), median_abs_pp=ad[len(ad) // 2] if ad else None,
                                            max_abs_pp=ad[-1] if ad else None)
print("D", summary["D_daily_returns_vs_Groww"]); print("E", summary["E_period_returns_vs_Groww"])

# ---------------------------------------------------------------- F) arbitration with AMFI official
# For funds whose reported period returns differ from Groww by > 0.01pp, fetch AMFI's official report for
# every day where the two daily returns disagree and record which source AMFI confirms. Where AMFI confirms
# Groww, AMFI's official level is added to nav_overrides.json (applied by s04 on the next run).
arb = []
flag_funds = sorted({r["fund_id"] for r in ret_rows if abs(r["diff_pp"]) > 0.01})
fid2f = {f["fund_id"]: f for f in funds}
for fid in flag_funds:
    c = fid2f[fid]["code_used"]; g = groww.get(c) or {}
    raw = dict(RAWNAV[c]); raw.update(overrides.get(c, {}))
    ours = dict(clean_nav(sorted(raw.items()))[0])
    common = sorted(set(ours) & set(g))
    for d0, d1 in zip(common, common[1:]):
        ra, rg = ours[d1] / ours[d0] - 1, g[d1] / g[d0] - 1
        if abs(ra - rg) <= 3e-4:
            continue
        try:
            a0, a1 = fetch_day(d0)[1].get(c), fetch_day(d1)[1].get(c)
        except Exception:
            a0 = a1 = None
        ro = None if a0 is None or a1 is None else a1 / a0 - 1
        v = "AMFI missing" if ro is None else ("AMFI confirms our series" if abs(ro - ra) < 3e-4 else
                                               ("AMFI confirms Groww" if abs(ro - rg) < 3e-4 else "matches neither"))
        arb.append(dict(fund_id=fid, code=c, from_date=d0, to_date=d1, our_return=ra, groww_return=rg,
                        amfi_return=ro, verdict=v))
        if v == "AMFI confirms Groww":
            for d, a in ((d0, a0), (d1, a1)):
                if abs(RAWNAV[c].get(d, a) - a) > 1e-4:
                    ov.setdefault(c, {})[d] = a
json.dump(ov, open(ov_path, "w"), indent=0)
summary["F_arbitration"] = dict(disputed_days=len(arb), **collections.Counter(a["verdict"] for a in arb))
print("F", summary["F_arbitration"])
json.dump(dict(summary=summary, mismatches=mism, fund_rows=fund_rows, period_returns=ret_rows, arbitration=arb),
          open(os.path.join(DATA, "validation.json"), "w"))
