"""Step 4: returns, SD, Sharpe, Sortino, alpha/beta (vs index proxy and vs peer group),
max drawdown and category ranks for 1/3/5/10/20Y + since inception.

Conventions (see Methodology sheet):
* Plan: Regular-Growth (longest-history code); Direct-Growth only if no Regular plan exists.
* Return: point-to-point CAGR (absolute for 1Y).
* SD: annualised SD of daily NAV returns (x sqrt 252).
* Risk-free: daily returns of a long-history liquid fund (Baroda BNP Paribas Liquid, Regular).
* Sharpe = (CAGR - rf CAGR) / SD.  Sortino = (CAGR - rf CAGR) / downside dev of daily excess returns.
* Alpha/Beta: Jensen OLS on daily excess returns, alpha annualised x252.
    - alpha_index: vs index-fund proxy (Direct plan, so ~TRI less a few bps).
    - alpha_peer: vs leave-one-out equal-weighted daily return of all other funds in the category.
* A fund younger than a horizon gets that horizon computed from inception (full_window = False)
  for the first horizon it cannot fill; longer horizons are left blank. Ranks use full windows only.
"""
import json, os, math, collections, datetime as dt
from common import DATA, NAVDIR, write_csv
from metrics import (Series, years_back, cagr, daily_returns, stdev, ols, max_drawdown, to_date, clean_nav)

HORIZONS = [1, 3, 5, 10, 20]
TOL = dt.timedelta(days=10)
universe = json.load(open(os.path.join(DATA, "universe.json")))
_cache = {}
NAV_NOTES = {}
_ovp = os.path.join(DATA, "nav_overrides.json")
OVERRIDES = json.load(open(_ovp)) if os.path.exists(_ovp) else {}


def load(code):
    if code not in _cache:
        p = os.path.join(NAVDIR, f"{code}.json")
        raw = json.load(open(p))["nav"] if os.path.exists(p) else []
        ov = OVERRIDES.get(code)
        if ov:  # AMFI official historical report wins over the mirror (see s08_validate.py)
            raw = sorted({**dict(raw), **ov}.items())
        pairs, notes = clean_nav(raw) if raw else ([], [])
        NAV_NOTES[code] = notes
        _cache[code] = Series(pairs)
    return _cache[code]


def pick(codes):
    best = None
    for c in codes:
        s = load(c)
        if len(s) and (best is None or s.d[0] < load(best).d[0] or
                       (s.d[0] == load(best).d[0] and len(s) > len(load(best)))):
            best = c
    return best


def splice(*parts):
    """parts: (code, from_date or None). Later parts override from their start date."""
    pts = {}
    chained = None
    for code, start in parts:
        s = load(code)
        dr = daily_returns(s.d, s.v)
        for d, r in dr.items():
            if start is None or d >= start:
                pts[d] = r
            elif d not in pts:
                pts[d] = r
    # rebuild index level from returns
    days = sorted(pts)
    lvl, out = 100.0, []
    first = min(load(c).d[0] for c, _ in parts)
    out.append((first, lvl))
    for d in days:
        lvl *= 1 + pts[d]
        out.append((d, lvl))
    return Series(out)


# ---------------------------------------------------------------- benchmarks
RF_CODE = "101408"  # Baroda BNP Paribas Liquid Fund - Regular Growth (NAV since Apr-2006)
rf = load(RF_CODE)
rf_ret = daily_returns(rf.d, rf.v)

INDEX_PROXY = {
    "Large Cap": ("Nifty 50 (UTI Nifty 50 Index Fund; Regular pre-2013, Direct after)",
                  splice(("100822", None), ("120716", dt.date(2013, 1, 2)))),
    "Mid Cap": ("Nifty Midcap 150 (Motilal Oswal Nifty Midcap 150 Index Fund - Direct)", load("147622")),
    "Small Cap": ("Nifty Smallcap 250 (Motilal Oswal Nifty Smallcap 250 Index Fund - Direct)", load("147623")),
    "Flexi Cap": ("Nifty 500 (Motilal Oswal Nifty 500 Index Fund - Direct)", load("147625")),
    "Multi Cap": ("Nifty 500 (Motilal Oswal Nifty 500 Index Fund - Direct)", load("147625")),
}
INDEX_RET = {k: (n, s, daily_returns(s.d, s.v)) for k, (n, s) in INDEX_PROXY.items()}

# ---------------------------------------------------------------- choose plan per fund
funds = []
for f in universe:
    reg = pick(f["regular_codes"])
    dirc = pick(f["direct_codes"])
    code, plan = (reg, "Regular") if reg else (dirc, "Direct")
    if not code:
        continue
    s = load(code)
    f.update(code_used=code, plan_used=plan, direct_code=dirc or "",
             inception=s.d[0], last_date=s.d[-1], latest_nav=s.v[-1])
    funds.append(f)

asof = collections.Counter(f["last_date"] for f in funds).most_common(1)[0][0]
funds = [f for f in funds if f["last_date"] >= asof - dt.timedelta(days=7)]
print("as of", asof, "funds", len(funds))

# ---------------------------------------------------------------- peer composites (sum,count per day)
peer = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0]))
fund_ret = {}
for f in funds:
    s = load(f["code_used"])
    dr = daily_returns(s.d, s.v)
    fund_ret[f["fund_id"]] = dr
    acc = peer[f["category"]]
    for d, r in dr.items():
        acc[d][0] += r; acc[d][1] += 1


def window_stats(f, start, end, full):
    s = load(f["code_used"])
    d0, v0 = s.value_on_or_before(start) if full else (s.d[0], s.v[0])
    if d0 is None:
        d0, v0 = s.d[0], s.v[0]
    d1, v1 = s.value_on_or_before(end)
    ret = cagr(v0, v1, d0, d1)
    dr = {d: r for d, r in fund_ret[f["fund_id"]].items() if d0 < d <= d1}
    days = sorted(dr)
    rv = [dr[d] for d in days]
    sd = stdev(rv)
    sd_a = sd * math.sqrt(252) if sd else None
    rd0, rv0 = rf.value_on_or_before(d0)
    rd1, rv1 = rf.value_on_or_before(d1)
    rf_c = cagr(rv0, rv1, d0, d1) if rv0 else None
    rf_daily = {d: rf_ret.get(d, 0.0) for d in days}
    ex = [dr[d] - rf_daily[d] for d in days]
    dd = math.sqrt(sum(min(x, 0) ** 2 for x in ex) / len(ex)) * math.sqrt(252) if ex else None
    o = dict(window_start=d0, window_end=d1, window_years=round((d1 - d0).days / 365.25, 2),
             return_cagr=ret, sd_ann=sd_a, rf_cagr=rf_c,
             sharpe=(ret - rf_c) / sd_a if (sd_a and rf_c is not None and ret is not None) else None,
             sortino=(ret - rf_c) / dd if (dd and rf_c is not None and ret is not None) else None,
             max_drawdown=max_drawdown([v for d, v in zip(*s.window(d0, d1))]) if days else None)
    # peer alpha (leave-one-out)
    acc = peer[f["category"]]
    ys, xs = [], []
    for d in days:
        sm, n = acc[d]
        if n >= 3:
            ys.append(dr[d] - rf_daily[d]); xs.append((sm - dr[d]) / (n - 1) - rf_daily[d])
    a, b, r2 = ols(ys, xs)
    o.update(alpha_peer=a * 252 if a is not None else None, beta_peer=b)
    # index alpha
    ix = INDEX_RET.get(f["category"])
    o.update(index_proxy=ix[0] if ix else "", alpha_index=None, beta_index=None, r2_index=None,
             index_cagr=None)
    if ix and ix[1].d[0] <= d0 + TOL:
        ir = ix[2]
        ks = [d for d in days if d in ir]
        a, b, r2 = ols([dr[d] - rf_daily[d] for d in ks], [ir[d] - rf_daily[d] for d in ks])
        bd0, bv0 = ix[1].value_on_or_before(d0); bd1, bv1 = ix[1].value_on_or_before(d1)
        o.update(alpha_index=a * 252 if a is not None else None, beta_index=b, r2_index=r2,
                 index_cagr=cagr(bv0, bv1, d0, d1))
    return o


rows = []
for f in funds:
    hist_years = (asof - f["inception"]).days / 365.25
    filled_partial = False
    for H in HORIZONS:
        start = years_back(asof, H)
        full = f["inception"] <= start + TOL
        if not full:
            if filled_partial or hist_years < 0.5:
                continue
            filled_partial = True
        o = window_stats(f, start, asof, full)
        # direct-plan return for same window (for expense-drag analysis)
        dret = None
        if f["direct_code"] and f["plan_used"] == "Regular":
            ds = load(f["direct_code"])
            if len(ds) and ds.d[0] <= o["window_start"] + TOL:
                a0 = ds.value_on_or_before(o["window_start"])[1] or ds.v[0]
                dret = cagr(a0, ds.value_on_or_before(asof)[1], o["window_start"], o["window_end"])
        rows.append(dict(fund_id=f["fund_id"], horizon=f"{H}Y", horizon_years=H, full_window=full,
                         direct_return_cagr=dret, **o))
    o = window_stats(f, f["inception"], asof, False)
    rows.append(dict(fund_id=f["fund_id"], horizon="SI", horizon_years=None, full_window=True,
                     direct_return_cagr=None, **o))

# ---------------------------------------------------------------- category averages + ranks
fmap = {f["fund_id"]: f for f in funds}
by = collections.defaultdict(list)
for r in rows:
    if r["full_window"] and r["horizon"] != "SI":
        by[(fmap[r["fund_id"]]["category"], r["horizon"])].append(r)

RANKS = [("return_cagr", True), ("sd_ann", False), ("sharpe", True), ("sortino", True),
         ("alpha_peer", True), ("alpha_index", True), ("max_drawdown", True)]


def median(x):
    x = sorted(x); n = len(x)
    return None if not n else (x[n // 2] if n % 2 else (x[n // 2 - 1] + x[n // 2]) / 2)


for key, grp in by.items():
    rets = [r["return_cagr"] for r in grp if r["return_cagr"] is not None]
    avg, med = (sum(rets) / len(rets) if rets else None), median(rets)
    for r in grp:
        r["category_avg_return"] = avg
        r["category_median_return"] = med
        r["excess_vs_category_avg"] = r["return_cagr"] - avg if avg is not None else None
        r["category_count"] = len(grp)
    for m, hi in RANKS:
        vals = [r for r in grp if r.get(m) is not None]
        vals.sort(key=lambda r: r[m], reverse=hi)
        n = len(vals)
        for i, r in enumerate(vals, 1):
            r[f"rank_{m}"] = i
            r[f"pctile_{m}"] = round(1 - (i - 1) / (n - 1), 4) if n > 1 else 1.0
            r[f"n_{m}"] = n
        if m == "return_cagr":
            for r in vals:
                r["quartile_return"] = min(4, 1 + int(4 * (r["rank_return_cagr"] - 1) / n))

json.dump({"asof": asof.isoformat(), "rf_code": RF_CODE,
           "index_proxy": {k: v[0] for k, v in INDEX_PROXY.items()}},
          open(os.path.join(DATA, "compute_meta.json"), "w"), indent=1)
for r in rows:
    for k, v in list(r.items()):
        if isinstance(v, dt.date):
            r[k] = v.isoformat()
json.dump(rows, open(os.path.join(DATA, "metrics_long.json"), "w"))
fl = []
for f in funds:
    g = {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in f.items()
         if k not in ("regular_codes", "direct_codes")}
    g["history_years"] = round((asof - f["inception"]).days / 365.25, 2)
    g["nav_data_fixes"] = "; ".join(NAV_NOTES.get(f["code_used"], []))
    fl.append(g)
json.dump(fl, open(os.path.join(DATA, "funds.json"), "w"), indent=1)
print("rows", len(rows))
