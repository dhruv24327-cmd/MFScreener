"""Step 6: manager-change and sector/asset-mix-change tables.
Current state: Groww fund API.  History: Wayback snapshots of Groww fund pages (s05).

Sector comparability: Groww switched sector taxonomy in 2026, so archived equity holdings are
re-tagged to today's sectors stock-by-stock (Groww stock id, then normalised company name), with
a legacy-label concordance only as a last resort. Coverage of the re-tag is reported.
Debt/hybrid composition is tracked as a standardised asset-type mix (instrument names bucketed)."""
import json, os, re, difflib, urllib.parse, collections, datetime as dt
from common import DATA, GROWW, WAYBACK

meta = json.load(open(os.path.join(DATA, "compute_meta.json")))
asof = dt.date.fromisoformat(meta["asof"])
funds = {f["fund_id"]: f for f in json.load(open(os.path.join(DATA, "funds.json")))}
gmap = json.load(open(os.path.join(DATA, "groww_map.json")))


def gload(slug):
    p = os.path.join(GROWW, urllib.parse.quote(slug, safe="") + ".json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def d(s):
    try:
        return dt.date.fromisoformat(s[:10])
    except Exception:
        return None


OLD_TO_NEW = {
    "financial": "Financial", "insurance": "Financial", "energy": "Energy & Utilities",
    "construction": "Industrials", "capital goods": "Industrials", "services": "Industrials",
    "communication": "Technology", "technology": "Technology", "automobile": "Consumer Discretionary",
    "consumer staples": "Consumer Staples", "fmcg": "Consumer Staples",
    "consumer discretionary": "Consumer Discretionary", "textiles": "Consumer Discretionary",
    "healthcare": "Healthcare", "metals & mining": "Materials", "chemicals": "Materials",
    "diversified": "Diversified", "sovereign": "Unspecified", "others": "Unspecified",
    "unclassified": "Unspecified",
}

INSTRUMENT_RULES = [
    ("Equity", r"\bequity\b|^eq\b|\beq\b|\badr\b|\bgdr\b"),
    ("Derivatives", r"future|option|swap|\birs\b"),
    ("Govt Securities (G-Sec/SDL/T-Bill)", r"goi|gilt|\bsdl\b|state development|t-bill|treasury|\bcgl\b|government"),
    ("Money Market (CD/CP)", r"certificate of deposit|\bcd\b|commercial paper|\bcp\b"),
    ("Securitised Debt", r"securiti|sec\. debt|\bptc\b"),
    ("Corporate Debt (Bonds/NCD/Tier)", r"debenture|ncd|bond|\bfrb\b|\bfrd\b|\bzcb\b|tier|bnd|\bdeb\b"),
    ("REITs / InvITs", r"reit|invit|real estate investment|infrastructure investment"),
    ("Mutual Fund / ETF units", r"mutual fund|\betf\b|\bmf\b"),
    ("AIF", r"alternative investment"),
    ("Gold / Silver / Commodity", r"gold|silver|commodit"),
    ("Cash & Equivalents (Repo/TREPS/Net Rec.)", r"repo|treps|cblo|receivable|payable|current asset|cash|margin|deposit"),
]


def instrument_bucket(name, nature=""):
    n = f"{name or ''} {nature or ''}".lower()
    for b, rx in INSTRUMENT_RULES:
        if re.search(rx, n):
            return b
    return "Other"


def is_equity(h):
    return instrument_bucket(h["instrument"], h["nature"]) == "Equity"


def keyname(c):
    c = (c or "").lower()
    return re.sub(r"\b(ltd|limited|the|inc|corp|corporation|co)\b|[^a-z0-9]", "", c)


def std_holdings(hold):
    out = []
    for h in hold:
        out.append(dict(company=h.get("company_name", h.get("company")),
                        stock_id=h.get("stock_search_id", h.get("stock_id")),
                        sector=h.get("sector_name", h.get("sector")),
                        instrument=h.get("instrument_name", h.get("instrument")),
                        nature=h.get("nature_name", h.get("nature")),
                        weight=h.get("corpus_per", h.get("weight")) or 0))
    return out


STOCK_SECTOR, NAME_SECTOR = {}, {}


def agg(hold, current=False):
    sec, ins = collections.Counter(), collections.Counter()
    mapped = unm = 0.0
    for h in hold:
        w = h["weight"]
        ins[instrument_bucket(h["instrument"], h["nature"])] += w
        if is_equity(h):
            if current:
                sct = h["sector"] or "Unspecified"
            else:
                sct = STOCK_SECTOR.get(h["stock_id"]) or NAME_SECTOR.get(keyname(h["company"]))
                if sct:
                    mapped += w
                else:
                    unm += w
                    sct = OLD_TO_NEW.get((h["sector"] or "").lower(), "Unspecified")
            sec[sct] += w
    return dict(sector=dict(sec), instrument=dict(ins), equity_wt=sum(sec.values()),
                remap_coverage=(mapped / (mapped + unm)) if (mapped + unm) else None)


def norm(w):
    t = sum(v for v in w.values() if v > 0)
    return {k: v / t for k, v in w.items() if v > 0} if t else {}


def turnover(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return None
    return 0.5 * sum(abs(a.get(k, 0) - b.get(k, 0)) for k in set(a) | set(b))


def hhi(w):
    w = norm(w)
    return sum(v * v for v in w.values()) if w else None


# stock -> current sector map from every fund's current portfolio
for m0 in gmap.values():
    g0 = gload(m0["direct"]) if m0.get("direct") else None
    for h in std_holdings((g0 or {}).get("holdings") or []):
        if is_equity(h) and h["sector"] and h["sector"] != "Unspecified":
            if h["stock_id"]:
                STOCK_SECTOR[h["stock_id"]] = h["sector"]
            NAME_SECTOR[keyname(h["company"])] = h["sector"]

fund_rows, mgr_cur, mgr_hist, sector_long, sector_chg, groww_ref = [], [], [], [], [], []
for fid, f in funds.items():
    m = gmap.get(fid)
    g = gload(m["direct"]) if m and m.get("direct") else None
    rec = dict(fund_id=fid, groww_matched=bool(g))
    p = os.path.join(WAYBACK, f"{fid}.json")
    wb = json.load(open(p)) if os.path.exists(p) else {}
    snaps = sorted(wb.get("snapshots", []), key=lambda s: s["snapshot"])
    rec["wayback_checked"] = bool(wb)
    rec["wayback_snapshots"] = len(snaps)

    # ------------------------------------------------ fund-level info
    if g:
        rs = (g.get("return_stats") or [{}])[0]
        rec.update(aum_cr=g.get("aum"),
                   expense_ratio_direct=float(g["expense_ratio"]) / 100 if g.get("expense_ratio") else None,
                   official_benchmark=g.get("benchmark_name") or g.get("benchmark"),
                   riskometer=rs.get("risk") or g.get("nfo_risk"),
                   portfolio_turnover_pct=g.get("portfolio_turnover"), exit_load=g.get("exit_load"),
                   launch_date=(g.get("allotment_date") or "")[:10] or g.get("launch_date"),
                   groww_slug=g.get("search_id"))
        groww_ref.append(dict(fund_id=fid, plan="Direct", **{k: rs.get(k) for k in [
            "return1y", "return3y", "return5y", "return10y", "standard_deviation", "sharpe_ratio",
            "sortino_ratio", "alpha", "beta", "information_ratio", "rank1yr", "rank_count1yr", "rank3yr",
            "rank_count3yr", "rank5yr", "rank_count5yr", "rank10yr", "rank_count10yr",
            "cat_return1y", "cat_return3y", "cat_return5y", "cat_return10y"]}))

    # ------------------------------------------------ managers
    cur = []
    if g:
        for x in g.get("fund_manager_details") or []:
            nm = (x.get("person_name") or "").strip()
            df = d(x.get("date_from") or "")
            if nm:
                cur.append((nm, df))
                mgr_cur.append(dict(fund_id=fid, manager=nm, managing_since=df.isoformat() if df else None,
                                    tenure_years=round((asof - df).days / 365.25, 2) if df else None,
                                    funds_managed_count=len(x.get("funds_managed") or [])))
    def nkey(n):
        return re.sub(r"[^a-z ]", "", re.sub(r"\b(mr|ms|mrs|dr)\b\.?", "", n.lower())).strip()

    cur_names = {nkey(n) for n, _ in cur}

    def canon(n):
        """Map an archived name onto a current manager when it is only a spelling variant
        (e.g. 'Bharath S.' vs 'Bharath S', 'Akhil Thakker' vs 'Akhil Bipin Thakker')."""
        k = nkey(n)
        for c in cur_names:
            if k == c or set(k.split()) <= set(c.split()) or set(c.split()) <= set(k.split()) \
                    or difflib.SequenceMatcher(None, k.replace(" ", ""), c.replace(" ", "")).ratio() >= 0.85:
                return c
        return k
    dates = [x for _, x in cur if x]
    if cur:
        rec.update(n_current_managers=len(cur),
                   longest_current_tenure_yrs=round((asof - min(dates)).days / 365.25, 2) if dates else None,
                   shortest_current_tenure_yrs=round((asof - max(dates)).days / 365.25, 2) if dates else None,
                   mgrs_joined_last_1y=sum(1 for x in dates if (asof - x).days <= 365),
                   mgrs_joined_last_3y=sum(1 for x in dates if (asof - x).days <= 3 * 365),
                   mgrs_joined_last_5y=sum(1 for x in dates if (asof - x).days <= 5 * 365),
                   all_current_mgrs_joined_after_inception=(min(dates) > d(f["inception"]) + dt.timedelta(days=180))
                   if dates else None)
    seen, exits, events, prev = set(cur_names), {}, 0, None
    for s in snaps:
        names = {canon(x["name"]) for x in s["managers"] if x["name"]}
        mgr_hist.append(dict(fund_id=fid, snapshot_date=s["snapshot"], source="Wayback/Groww",
                             managers=", ".join(x["name"] for x in s["managers"]), n_managers=len(names)))
        seen |= names
        for n in names - cur_names:
            exits.setdefault(n, s["snapshot"])
        if prev is not None and names != prev:
            events += 1
        prev = names
    if g:
        mgr_hist.append(dict(fund_id=fid, snapshot_date=asof.isoformat(), source="Groww (current)",
                             managers=", ".join(n for n, _ in cur), n_managers=len(cur)))
        if prev is not None and cur_names != prev:
            events += 1
    if snaps:
        first = {canon(x["name"]) for x in snaps[0]["managers"] if x["name"]}
        added, gone = len(cur_names - first), len(first - cur_names)
        rec.update(mgr_history_from=snaps[0]["snapshot"],
                   mgr_history_years=round((asof - d(snaps[0]["snapshot"])).days / 365.25, 1),
                   mgrs_exited_in_history=len(exits), mgrs_exited_names=", ".join(sorted(exits)),
                   mgrs_added_in_history=added, distinct_mgrs_seen=len(seen), mgr_lineup_changes=events,
                   mgr_team_churn_ratio=round((added + gone) / max(1, (len(first) + len(cur_names)) / 2), 2)
                   if cur else None)

    # ------------------------------------------------ sectors (equity sleeve) & asset-type mix
    is_debt = f["group"] == "Debt"
    now_h = std_holdings(g.get("holdings") or []) if g else []
    now = agg(now_h, current=True) if now_h else None
    pdate = None
    if g and g.get("holdings"):
        pds = collections.Counter((h.get("portfolio_date") or "")[:10] for h in g["holdings"])
        pdate = pds.most_common(1)[0][0]
    series = []
    if now:
        series.append(("Groww (current)", asof.isoformat(), pdate, now))
    for s in snaps:
        series.append(("Wayback/Groww (sectors re-tagged)", s["snapshot"], s.get("portfolio_date"),
                       agg(std_holdings(s.get("holdings") or []))))
    for src, snapd, pd_, a in series:
        for kind, dim in (("sector", "equity_sector"), ("instrument", "asset_type")):
            if kind == "sector" and (is_debt or not a["equity_wt"]):
                continue
            tot = sum(a[kind].values())
            for k, v in a[kind].items():
                sector_long.append(dict(fund_id=fid, snapshot_date=snapd, portfolio_date=pd_, source=src,
                                        dimension=dim, bucket=k, weight_of_nav=round(v / 100, 6),
                                        weight_within_dimension=round(v / tot, 6) if tot else None))
    if now:
        rec.update(portfolio_date_current=pdate, n_holdings=len(now_h), equity_wt_current=now["equity_wt"] / 100)
        ns = norm(now["sector"])
        top = sorted(ns.items(), key=lambda x: -x[1])
        if top and not is_debt:
            rec.update(top_sector=top[0][0], top_sector_wt=top[0][1], top3_sector_wt=sum(v for _, v in top[:3]),
                       sector_hhi=hhi(now["sector"]), n_sectors=len(ns))
        na = norm(now["instrument"])
        topa = sorted(na.items(), key=lambda x: -x[1])
        rec["top_asset_type"] = f"{topa[0][0]} ({topa[0][1]*100:.0f}%)" if topa else None
        per_year = []
        for (src, snapd, pd_, a), s in zip(series[1:], snaps):
            y = s["target_years_ago"]
            rec[f"snapshot_{y}y_portfolio_date"] = pd_ or snapd
            rec[f"asset_mix_turnover_{y}y"] = turnover(now["instrument"], a["instrument"])
            if not is_debt and a["equity_wt"] and now["equity_wt"]:
                t = turnover(now["sector"], a["sector"])
                rec[f"sector_turnover_{y}y"] = t
                rec[f"sector_retag_coverage_{y}y"] = a["remap_coverage"]
                if t is not None:
                    per_year.append(t / y)
                ps = norm(a["sector"])
                deltas = sorted(((k, ns.get(k, 0) - ps.get(k, 0)) for k in set(ns) | set(ps)), key=lambda x: x[1])
                if deltas:
                    rec[f"biggest_sector_cut_{y}y"] = f"{deltas[0][0]} ({deltas[0][1]*100:+.1f}pp)"
                    rec[f"biggest_sector_add_{y}y"] = f"{deltas[-1][0]} ({deltas[-1][1]*100:+.1f}pp)"
                for k, dv in deltas:
                    sector_chg.append(dict(fund_id=fid, years_ago=y, from_portfolio_date=pd_ or snapd,
                                           to_portfolio_date=pdate, dimension="equity_sector", bucket=k,
                                           weight_then=ps.get(k, 0), weight_now=ns.get(k, 0), change_pp=dv))
            pa = norm(a["instrument"])
            for k in sorted(set(pa) | set(na)):
                sector_chg.append(dict(fund_id=fid, years_ago=y, from_portfolio_date=pd_ or snapd,
                                       to_portfolio_date=pdate, dimension="asset_type", bucket=k,
                                       weight_then=pa.get(k, 0), weight_now=na.get(k, 0),
                                       change_pp=na.get(k, 0) - pa.get(k, 0)))
        rec["sector_turnover_per_year_avg"] = sum(per_year) / len(per_year) if per_year else None
    fund_rows.append(rec)

json.dump(dict(fund_extra=fund_rows, managers_current=mgr_cur, manager_history=mgr_hist,
               sector_long=sector_long, sector_change=sector_chg, groww_ref=groww_ref),
          open(os.path.join(DATA, "mgr_sector.json"), "w"))
print("funds", len(fund_rows), "with wayback", sum(1 for r in fund_rows if r["wayback_snapshots"]),
      "mgr rows", len(mgr_cur), "sector rows", len(sector_long), "stock map", len(STOCK_SECTOR))
