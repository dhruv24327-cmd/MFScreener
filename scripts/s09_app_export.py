"""Step 9: build the web-app data files for both plans (Regular and Direct).

Writes to output/app/:
  app_data.json        all funds, both plans, metrics for 1/3/5/7/10/15/20Y + since inception,
                       category ranks, rolling-return stats, calendar-year returns
  meta.json            as-of date, counts, validation summary, gate results
  funds/<fund_id>.json monthly NAV, 3Y rolling-return series, managers, sector weights

Quality gates (handoff C.5): if a gate fails, app_data.json is NOT replaced; meta.json says "stale".
Exit code 0 = published, 2 = gate failed (last good file kept).

Conventions (handoff Part D):
* Return = point-to-point CAGR (absolute for 1Y). SD = SD of daily returns x sqrt(252).
* Risk-free = Baroda BNP Paribas Liquid Fund (Regular) daily returns.
* Sharpe = (CAGR - rf CAGR) / SD. Sortino uses downside deviation of daily excess returns.
* alpha / beta / r2: OLS of daily excess returns on the index proxy's; alpha x 252.
  alpha_peer: same, against the leave-one-out equal-weighted daily return of the category (same plan).
* te = SD of daily (fund - index) returns x sqrt(252). ir = (CAGR - index CAGR) / te.
* A fund younger than a horizon gets that horizon from inception (full = false) for the first horizon
  it cannot fill; longer horizons are left out. Ranks use full windows only, competition ranking.
* Rolling returns use month-end end dates (one window per month).
Standard library only.
"""
import json, os, sys, math, bisect, collections, datetime as dt
from common import DATA, NAVDIR, RAW, OUT
from metrics import clean_nav, years_back, cagr, to_date

HORIZONS = [1, 3, 5, 7, 10, 15, 20]
TOL = dt.timedelta(days=10)
APP = os.path.join(OUT, "app")
os.makedirs(os.path.join(APP, "funds"), exist_ok=True)
SCHEMA = "1.0"

universe = json.load(open(os.path.join(DATA, "universe.json")))
_ovp = os.path.join(DATA, "nav_overrides.json")
OVERRIDES = json.load(open(_ovp)) if os.path.exists(_ovp) else {}
_cache = {}


class S:
    """Ascending NAV series: dates, values, daily returns aligned to dates[1:]."""

    def __init__(self, pairs):
        self.d = [to_date(a) for a, _ in pairs]
        self.v = [b for _, b in pairs]

    def __len__(self):
        return len(self.d)

    def at(self, day):
        i = bisect.bisect_right(self.d, day) - 1
        return (i, self.d[i], self.v[i]) if i >= 0 else (None, None, None)


def load(code):
    if code not in _cache:
        p = os.path.join(NAVDIR, f"{code}.json")
        raw = json.load(open(p))["nav"] if os.path.exists(p) else []
        ov = OVERRIDES.get(code)
        if ov:
            raw = sorted({**dict(raw), **ov}.items())
        pairs, _ = clean_nav(raw) if raw else ([], [])
        _cache[code] = S(pairs)
    return _cache[code]


def pick(codes):
    best = None
    for c in codes:
        s = load(c)
        if len(s) < 2:
            continue
        if best is None or s.d[0] < load(best).d[0] or (s.d[0] == load(best).d[0] and len(s) > len(load(best))):
            best = c
    return best


def rets(s):
    return {s.d[i]: s.v[i] / s.v[i - 1] - 1 for i in range(1, len(s))}


def splice(parts):
    pts = {}
    for code, start in parts:          # a later part wins from its start date
        for d, r in rets(load(code)).items():
            if start is None or d >= start or d not in pts:
                pts[d] = r
    first = min(load(c).d[0] for c, _ in parts)
    lvl, out = 100.0, [(first.isoformat(), 100.0)]
    for d in sorted(pts):
        lvl *= 1 + pts[d]
        out.append((d.isoformat(), lvl))
    return S(out)


# ------------------------------------------------------------------ benchmarks
RF = load("101408")
RF_RET = rets(RF)
N50 = ("Nifty 50 (UTI Nifty 50 Index Fund)", splice([("100822", None), ("120716", dt.date(2013, 1, 2))]))
N500 = ("Nifty 500 (Motilal Oswal Nifty 500 Index Fund)", load("147625"))
PROXY = {
    "Large Cap": N50,
    "Mid Cap": ("Nifty Midcap 150 (Motilal Oswal Nifty Midcap 150 Index Fund)", load("147622")),
    "Small Cap": ("Nifty Smallcap 250 (Motilal Oswal Nifty Smallcap 250 Index Fund)", load("147623")),
}
for c in ("Flexi Cap", "Multi Cap", "Large & Mid Cap", "ELSS", "Focused", "Value", "Contra", "Dividend Yield"):
    PROXY[c] = N500
PROXY_RET = {k: (n, s, rets(s)) for k, (n, s) in PROXY.items()}

# ------------------------------------------------------------------ plans
plans = []          # (fund, plan_key, code, series)
for f in universe:
    for key, codes in (("regular", f["regular_codes"]), ("direct", f["direct_codes"])):
        c = pick(codes)
        if c:
            plans.append((f, key, c, load(c)))
last_dates = collections.Counter(s.d[-1] for _, _, _, s in plans)
ASOF = last_dates.most_common(1)[0][0]
plans = [p for p in plans if p[3].d[-1] >= ASOF - dt.timedelta(days=7) and len(p[3]) >= 20]
print("as of", ASOF, "plan series", len(plans), flush=True)

# ------------------------------------------------------------------ peer composites per (category, plan)
peer = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0]))
PRET = {}
for f, pk, c, s in plans:
    r = rets(s)
    PRET[(f["fund_id"], pk)] = r
    acc = peer[(f["category"], pk)]
    for d, x in r.items():
        a = acc[d]; a[0] += x; a[1] += 1


class Prefix:
    """Prefix sums over a fund's return days, for O(1) window stats."""

    def __init__(self, days, fr, rf, pr, ix):
        n = len(days)
        self.days = days
        keys = ("c", "r", "rr", "dn", "pc", "px", "py", "pxx", "pxy", "pyy",
                "ic", "ix", "iy", "ixx", "ixy", "iyy", "td", "tdd")
        self.a = {k: [0.0] * (n + 1) for k in keys}
        A = self.a
        for i, d in enumerate(days):
            r = fr[i]; e = r - rf[i]
            vals = {"c": 1, "r": r, "rr": r * r, "dn": min(e, 0.0) ** 2}
            if pr[i] is not None:
                x = pr[i] - rf[i]
                vals.update(pc=1, px=x, py=e, pxx=x * x, pxy=x * e, pyy=e * e)
            if ix[i] is not None:
                x = ix[i] - rf[i]; t = r - ix[i]
                vals.update(ic=1, ix=x, iy=e, ixx=x * x, ixy=x * e, iyy=e * e, td=t, tdd=t * t)
            for k in keys:
                A[k][i + 1] = A[k][i] + vals.get(k, 0.0)

    def rng(self, d0, d1):
        """index range of days with d0 < day <= d1"""
        return bisect.bisect_right(self.days, d0), bisect.bisect_right(self.days, d1)

    def s(self, k, i, j):
        return self.a[k][j] - self.a[k][i]


def sd_from(n, s1, s2):
    if n < 3:
        return None
    var = (s2 - s1 * s1 / n) / (n - 1)
    return math.sqrt(max(var, 0.0))


def ols_from(n, sx, sy, sxx, sxy, syy):
    if n < 20:
        return None, None, None
    vx = sxx - sx * sx / n
    if vx <= 0:
        return None, None, None
    cxy = sxy - sx * sy / n
    vy = syy - sy * sy / n
    b = cxy / vx
    a = sy / n - b * sx / n
    r2 = cxy * cxy / (vx * vy) if vy > 0 else None
    return a, b, r2


def rnd(x, k=5):
    return None if x is None else round(x, k)


def window(f, pk, s, P, d0, v0, d1, v1, proxy):
    i, j = P.rng(d0, d1)
    n = j - i
    ret = cagr(v0, v1, d0, d1)
    sd = sd_from(n, P.s("r", i, j), P.s("rr", i, j))
    sd_a = sd * math.sqrt(252) if sd else None
    _, _, r0 = RF.at(d0)
    _, _, r1 = RF.at(d1)
    rfc = cagr(r0, r1, d0, d1) if r0 else None
    dd = math.sqrt(P.s("dn", i, j) / n) * math.sqrt(252) if n else None
    o = {"ret": rnd(ret), "sd": rnd(sd_a), "rf": rnd(rfc),
         "sharpe": rnd((ret - rfc) / sd_a, 3) if (sd_a and ret is not None and rfc is not None) else None,
         "sortino": rnd((ret - rfc) / dd, 3) if (dd and ret is not None and rfc is not None) else None}
    a0, _, _ = s.at(d0)
    a1, _, _ = s.at(d1)
    peak, mdd = s.v[a0], 0.0
    for v in s.v[a0:a1 + 1]:
        if v > peak:
            peak = v
        elif v / peak - 1 < mdd:
            mdd = v / peak - 1
    o["mdd"] = rnd(mdd)
    a, b, r2 = ols_from(P.s("pc", i, j), P.s("px", i, j), P.s("py", i, j), P.s("pxx", i, j),
                        P.s("pxy", i, j), P.s("pyy", i, j))
    o["alpha_peer"] = rnd(a * 252) if a is not None else None
    o.update(alpha=None, beta=None, r2=None, ir=None, te=None, index_ret=None)
    if proxy and proxy[1].d[0] <= d0 + TOL:
        ic = P.s("ic", i, j)
        a, b, r2 = ols_from(ic, P.s("ix", i, j), P.s("iy", i, j), P.s("ixx", i, j), P.s("ixy", i, j), P.s("iyy", i, j))
        te = sd_from(int(ic), P.s("td", i, j), P.s("tdd", i, j))
        _, _, b0 = proxy[1].at(d0)
        _, _, b1 = proxy[1].at(d1)
        ixr = cagr(b0, b1, d0, d1) if b0 else None
        te_a = te * math.sqrt(252) if te else None
        o.update(alpha=rnd(a * 252) if a is not None else None, beta=rnd(b, 3), r2=rnd(r2, 3),
                 te=rnd(te_a), index_ret=rnd(ixr),
                 ir=rnd((ret - ixr) / te_a, 3) if (te_a and ret is not None and ixr is not None) else None)
    return o


def month_ends(s):
    out = {}
    for k, d in enumerate(s.d):
        out[(d.year, d.month)] = k
    return [out[key] for key in sorted(out)]


# ------------------------------------------------------------------ per plan metrics
t0 = dt.datetime.now()
REC = {}            # (fund_id, pk) -> dict
ROLL = {}           # (fund_id, pk, W) -> {month: value}
for n_done, (f, pk, code, s) in enumerate(plans, 1):
    fr_d = PRET[(f["fund_id"], pk)]
    days = sorted(fr_d)
    acc = peer[(f["category"], pk)]
    proxy = PROXY_RET.get(f["category"])
    fr, rfv, pr, ixv = [], [], [], []
    for d in days:
        r = fr_d[d]
        fr.append(r)
        rfv.append(RF_RET.get(d, 0.0))
        sm, n = acc[d]
        pr.append((sm - r) / (n - 1) if n >= 4 else None)
        ixv.append(proxy[2].get(d) if proxy else None)
    P = Prefix(days, fr, rfv, pr, ixv)
    inc = s.d[0]
    h = {}
    partial_done = False
    for H in HORIZONS:
        start = years_back(ASOF, H)
        full = inc <= start + TOL
        if not full:
            if partial_done or (ASOF - inc).days < 180:
                continue
            partial_done = True
            d0, v0 = s.d[0], s.v[0]
        else:
            _, d0, v0 = s.at(start)
            if d0 is None:
                d0, v0 = s.d[0], s.v[0]
        _, d1, v1 = s.at(ASOF)
        o = window(f, pk, s, P, d0, v0, d1, v1, proxy)
        o["full"] = full
        o["from"] = d0.isoformat()
        h[f"{H}Y"] = o
    _, d1, v1 = s.at(ASOF)
    o = window(f, pk, s, P, s.d[0], s.v[0], d1, v1, proxy)
    o["full"] = True
    o["from"] = s.d[0].isoformat()
    h["SI"] = o
    # rolling returns on month-end end dates
    me = month_ends(s)
    for W in (1, 3, 5):
        series = {}
        for k in me:
            e = s.d[k]
            st = years_back(e, W)
            if st < inc - dt.timedelta(days=3):
                continue
            _, sd0, sv0 = s.at(st)
            if sd0 is None:
                continue
            series[f"{e.year}-{e.month:02d}"] = cagr(sv0, s.v[k], sd0, e)
        ROLL[(f["fund_id"], pk, W)] = series
    # calendar-year returns, last 10 full years + YTD
    cal = {}
    for y in range(ASOF.year - 10, ASOF.year + 1):
        _, a_d, a_v = s.at(dt.date(y - 1, 12, 31))
        if a_d is None or a_d < dt.date(y - 1, 12, 20):
            continue
        _, b_d, b_v = s.at(min(dt.date(y, 12, 31), ASOF))
        cal[str(y) if y < ASOF.year else f"{y} YTD"] = rnd(b_v / a_v - 1)
    REC[(f["fund_id"], pk)] = {
        "scheme_code": code, "nav": s.v[-1], "nav_date": s.d[-1].isoformat(),
        "change_1d": rnd(s.v[-1] / s.v[-2] - 1, 6) if len(s) > 1 else None,
        "inception": s.d[0].isoformat(), "h": h, "calendar": cal}
    if n_done % 500 == 0:
        print(n_done, "/", len(plans), (dt.datetime.now() - t0).seconds, "s", flush=True)

# ------------------------------------------------------------------ category ranks (competition), per plan
FUND = {f["fund_id"]: f for f in universe}
groups = collections.defaultdict(list)
for (fid, pk), rec in REC.items():
    for hk, o in rec["h"].items():
        if o["full"] and hk != "SI" and o["ret"] is not None:
            groups[(FUND[fid]["category"], pk, hk)].append(o)
for key, lst in groups.items():
    n = len(lst)
    vals = sorted((o["ret"] for o in lst), reverse=True)
    first = {}
    for i, v in enumerate(vals, 1):
        first.setdefault(v, i)
    rets_sorted = sorted(vals)
    mid = rets_sorted[n // 2] if n % 2 else (rets_sorted[n // 2 - 1] + rets_sorted[n // 2]) / 2
    for o in lst:
        r = first[o["ret"]]
        o.update(cat_rank=r, cat_n=n, quartile=min(4, math.ceil(4 * r / n)),
                 cat_avg=rnd(sum(vals) / n), cat_median=rnd(mid))

# rolling stats incl. % of windows above the category median for the same month
cat_month = collections.defaultdict(list)
for (fid, pk, W), ser in ROLL.items():
    for m, v in ser.items():
        cat_month[(FUND[fid]["category"], pk, W, m)].append(v)
cat_med = {}
for k, xs in cat_month.items():
    if len(xs) >= 3:
        xs.sort(); n = len(xs)
        cat_med[k] = xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def med(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


for (fid, pk), rec in REC.items():
    rr = {}
    for W in (1, 3, 5):
        ser = ROLL[(fid, pk, W)]
        if len(ser) < 6:
            continue
        xs = list(ser.values())
        comp = [(v, cat_med.get((FUND[fid]["category"], pk, W, m))) for m, v in ser.items()]
        comp = [(v, c) for v, c in comp if c is not None]
        rr[f"{W}Y"] = {"n": len(xs), "mean": rnd(sum(xs) / len(xs)), "median": rnd(med(xs)),
                       "min": rnd(min(xs)), "max": rnd(max(xs)),
                       "pct_positive": rnd(sum(1 for x in xs if x > 0) / len(xs), 3),
                       "pct_beat_cat_median": rnd(sum(1 for v, c in comp if v > c) / len(comp), 3) if comp else None}
    rec["rolling"] = rr

# ------------------------------------------------------------------ managers and portfolio (Groww + archive)
ms_path = os.path.join(DATA, "mgr_sector.json")
MS = json.load(open(ms_path, encoding="utf-8")) if os.path.exists(ms_path) else {}
EXTRA = {x["fund_id"]: x for x in MS.get("fund_extra", [])}
MGRS = collections.defaultdict(list)
for x in MS.get("managers_current", []):
    MGRS[x["fund_id"]].append({"name": x["manager"], "since": x.get("managing_since")})
SECT_NOW = collections.defaultdict(dict)
for x in MS.get("sector_long", []):
    if x["source"] == "Groww (current)" and x["dimension"] == "equity_sector":
        SECT_NOW[x["fund_id"]][x["bucket"]] = rnd(x["weight_within_dimension"], 4)
SECT_1Y = collections.defaultdict(dict)
TURN_1Y = collections.defaultdict(float)
for x in MS.get("sector_change", []):
    if x["years_ago"] == 1 and x["dimension"] == "equity_sector":
        SECT_1Y[x["fund_id"]][x["bucket"]] = rnd(x["weight_then"], 4)
        TURN_1Y[x["fund_id"]] += abs(x["change_pp"]) / 2
# Funds with no archived page a year ago: use the monthly holdings snapshot from 11-13 months back
SNAP_DIR = os.path.join(DATA, "holdings_snapshots")
if os.path.isdir(SNAP_DIR):
    asof_m = int(ASOF.isoformat()[:4]) * 12 + int(ASOF.isoformat()[5:7])
    olds = sorted(fn for fn in os.listdir(SNAP_DIR)
                  if fn.endswith(".json") and 11 <= asof_m - (int(fn[:4]) * 12 + int(fn[5:7])) <= 13)
    if olds:
        old = json.load(open(os.path.join(SNAP_DIR, olds[-1]), encoding="utf-8"))["funds"]
        for fid, now in SECT_NOW.items():
            then = old.get(fid, {}).get("equity_sector")
            if fid in TURN_1Y or not then or not now:
                continue
            SECT_1Y[fid] = {k: rnd(v, 4) for k, v in then.items()}
            TURN_1Y[fid] = sum(abs(now.get(k, 0) - then.get(k, 0)) for k in set(now) | set(then)) / 2

# ------------------------------------------------------------------ assemble
cats = {}
funds_out = []
for f in universe:
    p = {pk: REC[(f["fund_id"], pk)] for pk in ("regular", "direct") if (f["fund_id"], pk) in REC}
    if not p:
        continue
    cid = f["category"].lower().replace("&", "and").replace("'", "").replace("/", " ").replace("-", " ")
    cid = "_".join(cid.split())
    cats[cid] = {"id": cid, "name": f["category"], "group": f["group"]}
    ex = EXTRA.get(f["fund_id"], {})
    first_inc = min(x["inception"] for x in p.values())
    funds_out.append({
        "id": f["fund_id"], "name": f["fund_name"], "amc": f["amc"], "group": f["group"],
        "category_id": cid, "category": f["category"], "sebi_category": f["amfi_category"],
        "is_index": f["group"] == "Passive", "inception": first_inc,
        "index_proxy": PROXY[f["category"]][0] if f["category"] in PROXY else None,
        "official_benchmark": ex.get("official_benchmark"), "riskometer": ex.get("riskometer"),
        "aum_cr": ex.get("aum_cr"), "expense_ratio_direct": ex.get("expense_ratio_direct"),
        "managers": MGRS.get(f["fund_id"], []),
        "manager_tenure_longest": ex.get("longest_current_tenure_yrs"),
        "managers_joined_3y": ex.get("mgrs_joined_last_3y"),
        "manager_lineup_changes": ex.get("mgr_lineup_changes"),
        "manager_history_years": ex.get("mgr_history_years"),
        "sector_turnover_1y": rnd(TURN_1Y[f["fund_id"]], 4) if f["fund_id"] in TURN_1Y else None,
        "plans": p})

# ------------------------------------------------------------------ quality gates
latest = {}
for line in open(os.path.join(RAW, "NAVAll.txt"), encoding="utf-8", errors="ignore"):
    q = line.strip().split(";")
    if len(q) == 8 and q[0].isdigit():
        try:
            latest[q[0]] = (dt.datetime.strptime(q[7], "%d-%b-%Y").date().isoformat(), float(q[6]))
        except ValueError:
            pass
cmp_n = cmp_ok = 0
stale = 0
insane = []
for fo in funds_out:
    for pk, rec in fo["plans"].items():
        c = rec["scheme_code"]
        if c in latest and latest[c][0] == rec["nav_date"]:
            cmp_n += 1
            cmp_ok += abs(latest[c][1] - rec["nav"]) <= 1e-4 + 1e-6 * abs(rec["nav"]) or \
                abs(latest[c][1] / rec["nav"] - 1) < 1e-6
        if (ASOF - dt.date.fromisoformat(rec["nav_date"])).days > 5:
            stale += 1
        r1 = rec["h"].get("1Y", {}).get("ret")
        if r1 is not None and (r1 > 3 or r1 < -0.9):
            insane.append(f"{fo['name']} ({pk}) 1Y {r1:.2%}")
n_plans = sum(len(fo["plans"]) for fo in funds_out)
prev_meta_p = os.path.join(APP, "meta.json")
prev = json.load(open(prev_meta_p)) if os.path.exists(prev_meta_p) else {}
prev_count = (prev.get("last_good") or {}).get("fund_count")
gates = {
    "fund_count": {"value": len(funds_out), "previous": prev_count,
                   "pass": not prev_count or len(funds_out) >= 0.95 * prev_count},
    "latest_nav_match": {"compared": cmp_n, "matched": cmp_ok,
                         "pass": cmp_n > 0 and cmp_ok / cmp_n >= 0.99},
    "freshness": {"stale_plans": stale, "plans": n_plans, "pass": stale <= 0.10 * n_plans},
    "sanity": {"flagged": insane[:20], "pass": len(insane) <= 5},
}
ok = all(g["pass"] for g in gates.values())
now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
meta = {
    "schema_version": SCHEMA, "as_of": ASOF.isoformat(), "generated_at": now,
    "fund_count": len(funds_out), "plan_count": n_plans,
    "sources": ["AMFI NAVAll", "mfapi.in", "AMFI NAV history report", "Groww"],
    "validation": {"latest_nav_match_pct": round(100 * cmp_ok / cmp_n, 2) if cmp_n else None,
                   "history_corrections_applied": sum(len(v) for v in OVERRIDES.values()),
                   "status": "ok" if ok else "stale"},
    "gates": gates,
    "risk_free": "Baroda BNP Paribas Liquid Fund - Regular (101408)",
    "notes": "Returns are decimals. Ranks: competition ranking within SEBI category and plan, full windows only. "
             "Rolling returns use month-end end dates.",
}
if ok:
    meta["last_good"] = {"as_of": meta["as_of"], "generated_at": now, "fund_count": len(funds_out)}
    data = {"meta": {k: meta[k] for k in ("schema_version", "as_of", "generated_at", "fund_count", "plan_count",
                                          "sources", "validation", "risk_free", "notes")},
            "categories": sorted(cats.values(), key=lambda c: (c["group"], c["name"])),
            "funds": funds_out}
    tmp = os.path.join(APP, "app_data.json.tmp")
    json.dump(data, open(tmp, "w", encoding="utf-8"), separators=(",", ":"), ensure_ascii=False)
    os.replace(tmp, os.path.join(APP, "app_data.json"))
    # per-fund detail files
    for fo in funds_out:
        det = {"id": fo["id"], "as_of": meta["as_of"], "plans": {}, "managers": fo["managers"],
               "sector_now": SECT_NOW.get(fo["id"], {}), "sector_1y_ago": SECT_1Y.get(fo["id"], {}),
               "extra": {k: v for k, v in EXTRA.get(fo["id"], {}).items()
                         if k not in ("groww_slug", "groww_matched", "wayback_checked")}}
        for pk, rec in fo["plans"].items():
            s = load(rec["scheme_code"])
            det["plans"][pk] = {
                "scheme_code": rec["scheme_code"],
                "nav_monthly": [[s.d[k].isoformat(), round(s.v[k], 4)] for k in month_ends(s)],
                "rolling_3y": [[m, rnd(v)] for m, v in sorted(ROLL[(fo["id"], pk, 3)].items())]}
        json.dump(det, open(os.path.join(APP, "funds", f"{fo['id']}.json"), "w", encoding="utf-8"),
                  separators=(",", ":"), ensure_ascii=False)
else:
    meta["last_good"] = prev.get("last_good")
json.dump(meta, open(prev_meta_p, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
size = os.path.getsize(os.path.join(APP, "app_data.json")) / 1e6 if os.path.exists(os.path.join(APP, "app_data.json")) else 0
print(f"funds {len(funds_out)}, plans {n_plans}, status {meta['validation']['status']}, app_data {size:.1f} MB, "
      f"{(dt.datetime.now() - t0).seconds}s")
for k, g in gates.items():
    print(" ", k, g)
sys.exit(0 if ok else 2)
