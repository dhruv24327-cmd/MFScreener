"""Step 7: assemble analysis-ready outputs.
  output/MF_Analysis_<asof>.xlsx  - formatted workbook (Excel tables, filters, freeze panes)
  output/csv/*.csv                - same tables as tidy CSVs (for Python / Power BI / Sheets)
Run with the project venv (xlsxwriter):  .venv/Scripts/python.exe scripts/s07_excel.py"""
import json, os, sys, csv, collections, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA, OUT
import xlsxwriter

meta = json.load(open(os.path.join(DATA, "compute_meta.json")))
ASOF = meta["asof"]
funds = json.load(open(os.path.join(DATA, "funds.json")))
mlong = json.load(open(os.path.join(DATA, "metrics_long.json")))
ms = json.load(open(os.path.join(DATA, "mgr_sector.json")))
extra = {r["fund_id"]: r for r in ms["fund_extra"]}
fmap = {f["fund_id"]: f for f in funds}
GROUP_ORDER = {"Equity": 0, "Hybrid": 1, "Debt": 2}
CAT_ORDER = ["Large Cap", "Mid Cap", "Small Cap", "Flexi Cap", "Multi Cap"]
funds.sort(key=lambda f: (GROUP_ORDER[f["group"]], CAT_ORDER.index(f["category"]) if f["category"] in CAT_ORDER else 99,
                          f["category"], f["fund_name"].lower()))
HZ = ["1Y", "3Y", "5Y", "10Y", "20Y"]
by_fh = {(r["fund_id"], r["horizon"]): r for r in mlong}


def fund_info(f):
    e = extra.get(f["fund_id"], {})
    return dict(fund_id=f["fund_id"], fund_name=f["fund_name"], amc=f["amc"], group=f["group"],
                category=f["category"], amfi_category=f["amfi_category"], plan_used=f["plan_used"],
                scheme_code=f["code_used"], direct_scheme_code=f["direct_code"], launch_date=e.get("launch_date"), nav_history_start=f["inception"],
                history_years=f["history_years"], latest_nav=f["latest_nav"], nav_date=f["last_date"],
                aum_cr=e.get("aum_cr"), expense_ratio_direct=e.get("expense_ratio_direct"),
                official_benchmark=e.get("official_benchmark"), riskometer=e.get("riskometer"),
                portfolio_turnover_pct=e.get("portfolio_turnover_pct"),
                index_proxy_for_alpha=meta["index_proxy"].get(f["category"], ""),
                nav_data_fixes=f.get("nav_data_fixes", ""), groww_slug=e.get("groww_slug"))


METRICS_WIDE = ["return_cagr", "category_avg_return", "excess_vs_category_avg", "rank_return_cagr",
                "n_return_cagr", "pctile_return_cagr", "quartile_return", "direct_return_cagr",
                "sd_ann", "rank_sd_ann", "sharpe", "rank_sharpe", "sortino", "rank_sortino",
                "alpha_peer", "rank_alpha_peer", "alpha_index", "rank_alpha_index", "beta_index", "max_drawdown"]
EXTRA_KEYS = ["n_current_managers", "longest_current_tenure_yrs", "shortest_current_tenure_yrs",
              "mgrs_joined_last_1y", "mgrs_joined_last_3y", "mgrs_joined_last_5y",
              "all_current_mgrs_joined_after_inception", "mgr_history_from", "mgr_history_years",
              "mgrs_added_in_history", "mgrs_exited_in_history", "mgrs_exited_names", "distinct_mgrs_seen",
              "mgr_lineup_changes", "mgr_team_churn_ratio",
              "portfolio_date_current", "n_holdings", "equity_wt_current", "top_asset_type", "top_sector",
              "top_sector_wt", "top3_sector_wt", "sector_hhi", "sector_turnover_1y", "sector_turnover_2y",
              "sector_turnover_3y", "sector_turnover_4y", "sector_turnover_per_year_avg",
              "biggest_sector_add_1y", "biggest_sector_cut_1y", "biggest_sector_add_3y", "biggest_sector_cut_3y",
              "asset_mix_turnover_1y", "asset_mix_turnover_2y", "asset_mix_turnover_3y", "asset_mix_turnover_4y",
              "wayback_snapshots"]

summary = []
for f in funds:
    row = fund_info(f)
    partial = []
    for h in HZ:
        r = by_fh.get((f["fund_id"], h))
        if r and not r["full_window"]:
            partial.append(f"{h}=since inception ({r['window_years']}y)")
    row["partial_horizons"] = "; ".join(partial)
    for metric in METRICS_WIDE:
        for h in HZ:
            r = by_fh.get((f["fund_id"], h))
            row[f"{metric}|{h}"] = r.get(metric) if r else None
    si = by_fh.get((f["fund_id"], "SI"), {})
    for m in ("return_cagr", "sd_ann", "sharpe", "sortino", "max_drawdown"):
        row[f"{m}|SI"] = si.get(m)
    for h in ["3Y", "5Y", "10Y"]:
        r = by_fh.get((f["fund_id"], h)) or {}
        ps = [r.get(k) for k in ("pctile_return_cagr", "pctile_sharpe", "pctile_sortino", "pctile_alpha_peer")]
        ps = [p for p in ps if p is not None]
        row[f"composite_pctile|{h}"] = sum(ps) / len(ps) if len(ps) == 4 and r.get("full_window") else None
    e = extra.get(f["fund_id"], {})
    for k in EXTRA_KEYS:
        row[k] = e.get(k)
    summary.append(row)

for h in ["3Y", "5Y", "10Y"]:
    grp = collections.defaultdict(list)
    for r in summary:
        if r[f"composite_pctile|{h}"] is not None:
            grp[r["category"]].append(r)
    for g in grp.values():
        g.sort(key=lambda r: -r[f"composite_pctile|{h}"])
        for i, r in enumerate(g, 1):
            r[f"composite_rank|{h}"] = i

LABELS = {
    "return_cagr": ("Return (CAGR)", "pct"), "category_avg_return": ("Category avg return", "pct"),
    "excess_vs_category_avg": ("Excess vs category avg", "pct"), "rank_return_cagr": ("Rank: return", "int"),
    "n_return_cagr": ("Funds ranked", "int"), "pctile_return_cagr": ("Percentile: return", "pct0"),
    "quartile_return": ("Quartile: return", "int"), "direct_return_cagr": ("Direct-plan return", "pct"),
    "sd_ann": ("SD (ann.)", "pct"), "rank_sd_ann": ("Rank: SD (1=lowest)", "int"), "sharpe": ("Sharpe", "num2"),
    "rank_sharpe": ("Rank: Sharpe", "int"), "sortino": ("Sortino", "num2"), "rank_sortino": ("Rank: Sortino", "int"),
    "alpha_peer": ("Alpha vs peers", "pct"), "rank_alpha_peer": ("Rank: alpha vs peers", "int"),
    "alpha_index": ("Alpha vs index", "pct"), "rank_alpha_index": ("Rank: alpha vs index", "int"),
    "beta_index": ("Beta vs index", "num2"), "max_drawdown": ("Max drawdown", "pct"),
    "composite_pctile": ("Composite percentile", "pct0"), "composite_rank": ("Composite rank", "int"),
}
PCT_KEYS = {"expense_ratio_direct", "equity_wt_current", "top_sector_wt", "top3_sector_wt",
            "sector_turnover_1y", "sector_turnover_2y", "sector_turnover_3y", "sector_turnover_4y",
            "sector_turnover_per_year_avg", "asset_mix_turnover_1y", "asset_mix_turnover_2y",
            "asset_mix_turnover_3y", "asset_mix_turnover_4y"}

blocks = [("Fund", [(k, k, "text") for k in ["fund_id", "fund_name", "amc", "group", "category"]] +
           [("plan_used", "plan_used", "text"), ("launch_date", "launch_date", "text"), ("nav_history_start", "nav_history_start", "text"),
            ("history_years", "history_years", "num1"), ("aum_cr", "aum_cr", "num0"),
            ("expense_ratio_direct", "expense_ratio_direct", "pct"), ("partial_horizons", "partial_horizons", "text")])]
for metric, hs in [("return_cagr", HZ + ["SI"]), ("category_avg_return", HZ), ("excess_vs_category_avg", HZ),
                   ("rank_return_cagr", HZ), ("n_return_cagr", HZ), ("quartile_return", HZ),
                   ("sd_ann", HZ + ["SI"]), ("sharpe", HZ + ["SI"]), ("rank_sharpe", HZ), ("sortino", HZ + ["SI"]),
                   ("rank_sortino", HZ), ("alpha_peer", HZ), ("rank_alpha_peer", HZ), ("alpha_index", HZ),
                   ("rank_alpha_index", HZ), ("beta_index", ["3Y", "5Y"]), ("max_drawdown", HZ + ["SI"]),
                   ("direct_return_cagr", HZ), ("composite_pctile", ["3Y", "5Y", "10Y"]),
                   ("composite_rank", ["3Y", "5Y", "10Y"])]:
    lab, kind = LABELS[metric]
    blocks.append((lab, [(f"{lab} {h}", f"{metric}|{h}", kind) for h in hs]))
mgr_keys = EXTRA_KEYS[:15]
blocks.append(("Fund managers", [(k, k, "num2" if ("yrs" in k or "ratio" in k or "years" in k) else
                                  ("text" if k in ("mgr_history_from", "mgrs_exited_names", "all_current_mgrs_joined_after_inception") else "int"))
                                 for k in mgr_keys]))
sec_keys = EXTRA_KEYS[15:]
blocks.append(("Sector / asset mix", [(k, k, "pct" if k in PCT_KEYS else ("num3" if k == "sector_hhi" else
                                                                         ("int" if k in ("n_holdings", "wayback_snapshots") else "text")))
                                      for k in sec_keys]))

ML_COLS = ["fund_id", "horizon", "full_window", "window_start", "window_end", "window_years", "return_cagr",
           "direct_return_cagr", "category_avg_return", "category_median_return", "excess_vs_category_avg",
           "sd_ann", "sharpe", "sortino", "rf_cagr", "alpha_peer", "beta_peer", "alpha_index", "beta_index",
           "r2_index", "index_cagr", "max_drawdown", "category_count", "rank_return_cagr", "pctile_return_cagr",
           "quartile_return", "rank_sd_ann", "rank_sharpe", "rank_sortino", "rank_alpha_peer", "rank_alpha_index",
           "rank_max_drawdown", "pctile_sharpe", "pctile_sortino", "pctile_alpha_peer", "index_proxy"]
ML_PCT = {"return_cagr", "direct_return_cagr", "category_avg_return", "category_median_return",
          "excess_vs_category_avg", "sd_ann", "rf_cagr", "alpha_peer", "alpha_index", "index_cagr", "max_drawdown",
          "pctile_return_cagr", "pctile_sharpe", "pctile_sortino", "pctile_alpha_peer"}
hz_order = {h: i for i, h in enumerate(HZ + ["SI"])}
fund_pos = {f["fund_id"]: i for i, f in enumerate(funds)}
mlong_rows = []
for r in sorted(mlong, key=lambda r: (fund_pos[r["fund_id"]], hz_order[r["horizon"]])):
    f = fmap[r["fund_id"]]
    mlong_rows.append(dict(fund_name=f["fund_name"], group=f["group"], category=f["category"], **r))

cat_stats = []
for (g, c) in sorted({(f["group"], f["category"]) for f in funds},
                     key=lambda x: (GROUP_ORDER[x[0]], CAT_ORDER.index(x[1]) if x[1] in CAT_ORDER else 99, x[1])):
    for h in HZ:
        rs = [r for r in mlong if r["horizon"] == h and r["full_window"] and fmap[r["fund_id"]]["category"] == c]
        if not rs:
            continue
        row = dict(group=g, category=c, horizon=h, n_funds=len(rs))
        for m in ["return_cagr", "sd_ann", "sharpe", "sortino", "alpha_peer", "alpha_index", "max_drawdown"]:
            v = sorted(x[m] for x in rs if x.get(m) is not None)
            if len(v) >= 2:
                q = statistics.quantiles(v, n=4)
                row.update({f"{m}_mean": sum(v) / len(v), f"{m}_p25": q[0], f"{m}_median": q[1],
                            f"{m}_p75": q[2], f"{m}_min": v[0], f"{m}_max": v[-1]})
        dr = [x["direct_return_cagr"] - x["return_cagr"] for x in rs if x.get("direct_return_cagr") is not None]
        row["avg_direct_minus_regular"] = sum(dr) / len(dr) if dr else None
        cat_stats.append(row)


def with_names(rows):
    return [dict(fund_name=fmap[r["fund_id"]]["fund_name"], category=fmap[r["fund_id"]]["category"], **r) for r in rows]


mgr_cur = with_names(ms["managers_current"])
mgr_hist = with_names(ms["manager_history"])
sec_long = with_names(ms["sector_long"])
sec_chg = with_names(ms["sector_change"])
groww_ref = with_names(ms["groww_ref"])
# ------------------------------------------------------------------ validation (from s08_validate.py)
VAL = json.load(open(os.path.join(DATA, "validation.json")))
VS = VAL["summary"]
univ = {u["fund_id"]: u for u in json.load(open(os.path.join(DATA, "universe.json")))}
ovr = json.load(open(os.path.join(DATA, "nav_overrides.json"))) if os.path.exists(os.path.join(DATA, "nav_overrides.json")) else {}
pr_by = collections.defaultdict(list)
for r in VAL["period_returns"]:
    pr_by[r["fund_id"]].append(r)
arb_by = collections.defaultdict(collections.Counter)
for a in VAL.get("arbitration", []):
    arb_by[a["fund_id"]][a["verdict"]] += 1


def pct(a, b):
    return a / b if b else None


bm = VS["B_AMFI_history"]["compared"] - VS["B_AMFI_history"]["matched"]
val_summary = [
    dict(check="1. Latest NAV", compared_against="AMFI NAVAll.txt (official, today)",
         what="Latest NAV of every Regular & Direct plan used", points_compared=VS["A_latest_AMFI"]["compared"],
         points_matched=VS["A_latest_AMFI"]["matched"], match_rate=pct(VS["A_latest_AMFI"]["matched"], VS["A_latest_AMFI"]["compared"]),
         action="None needed"),
    dict(check="2. Official history on key dates", compared_against="AMFI historical NAV report (official, by date)",
         what=f"Every fund's NAV on all {VS['B_AMFI_history']['dates']} dates used as a return window start/end, plus 24 random dates 2006-2026",
         points_compared=VS["B_AMFI_history"]["compared"], points_matched=VS["B_AMFI_history"]["matched"],
         match_rate=pct(VS["B_AMFI_history"]["matched"], VS["B_AMFI_history"]["compared"]),
         action=f"{bm} mirror values differed slightly from AMFI (late AMC revisions, mostly Dec-2018 to Feb-2019); "
                f"AMFI's official value now overrides them -> 100% after correction"),
    dict(check="3. Full daily price series (levels)", compared_against="Groww NAV chart feed (independent distributor copy)",
         what="Every daily NAV of every fund", points_compared=VS["C_Groww_series"]["compared"],
         points_matched=VS["C_Groww_series"]["matched"], match_rate=pct(VS["C_Groww_series"]["matched"], VS["C_Groww_series"]["compared"]),
         action="Gaps are Groww back-adjusting history for face-value changes (x10/x100) - levels differ, returns do not. See check 4."),
    dict(check="4. Full daily return series", compared_against="Groww NAV chart feed",
         what="Every day-on-day return of every fund (scale-free, what all metrics use)",
         points_compared=VS["D_daily_returns_vs_Groww"]["compared"], points_matched=VS["D_daily_returns_vs_Groww"]["matched"],
         match_rate=pct(VS["D_daily_returns_vs_Groww"]["matched"], VS["D_daily_returns_vs_Groww"]["compared"]),
         action="Disagreeing days arbitrated with AMFI official reports (check 6)"),
    dict(check="5. Reported period returns", compared_against="Same returns recomputed from Groww's series",
         what="Every 1Y/3Y/5Y/10Y/20Y/SI return in this workbook", points_compared=VS["E_period_returns_vs_Groww"]["compared"],
         points_matched=VS["E_period_returns_vs_Groww"]["within_0_01pp"],
         match_rate=pct(VS["E_period_returns_vs_Groww"]["within_0_01pp"], VS["E_period_returns_vs_Groww"]["compared"]),
         action=f"Matched = within 0.01pp; {VS['E_period_returns_vs_Groww']['within_0_10pp']} within 0.10pp. "
                "Remaining gaps: AMFI confirms our data (check 6) or Groww's series starts a day apart."),
    dict(check="6. Tie-break on disputed days", compared_against="AMFI historical NAV report (official)",
         what="Each day where our daily return and Groww's disagree, for funds whose reported returns differ",
         points_compared=VS["F_arbitration"]["disputed_days"],
         points_matched=VS["F_arbitration"].get("AMFI confirms our series", 0),
         match_rate=pct(VS["F_arbitration"].get("AMFI confirms our series", 0), VS["F_arbitration"]["disputed_days"]),
         action="Matched = AMFI official agrees with our series. Earlier runs' Groww-confirmed points were corrected to AMFI."),
    dict(check="7. Scheme-code labels", compared_against="Groww series names",
         what="Plan/option of every scheme code AMFI lists with a blank Plan or Option",
         points_compared=sum(1 for u in univ.values() for c, s in u.get("label_source", {}).items() if s != "AMFI"),
         points_matched=None, match_rate=None,
         action="Fixed: 7 funds had been using an IDCW (dividend) code and some a Direct code as 'Regular'; 23 funds re-pointed to the true Regular-Growth code."),
]
val_funds = []
for f in funds:
    fr = next((r for r in VAL["fund_rows"] if r["fund_id"] == f["fund_id"]), {})
    prs = pr_by.get(f["fund_id"], [])
    mx = max(prs, key=lambda r: abs(r["diff_pp"])) if prs else None
    val_funds.append(dict(fund_id=f["fund_id"], fund_name=f["fund_name"], category=f["category"], scheme_code=f["code_used"],
                          code_label_source=univ.get(f["fund_id"], {}).get("label_source", {}).get(f["code_used"], "AMFI"),
                          amfi_overrides_applied=len(ovr.get(f["code_used"], {})),
                          groww_days_compared=fr.get("daily_returns_compared"),
                          pct_daily_returns_matched=fr.get("pct_daily_returns_matched"),
                          max_period_return_gap_pp=mx["diff_pp"] if mx else None,
                          max_gap_horizon=mx["horizon"] if mx else None,
                          disputed_days_amfi_confirms_ours=arb_by[f["fund_id"]].get("AMFI confirms our series", 0),
                          status="OK" if (mx is None or abs(mx["diff_pp"]) <= 0.01) else
                          ("OK - AMFI official confirms our NAVs" if arb_by[f["fund_id"]] else "Gap from Groww series start date")))
val_disputes = [dict(fund_name=fmap[a["fund_id"]]["fund_name"], **a) for a in VAL.get("arbitration", [])]
val_overrides = [dict(scheme_code=c, date=d, amfi_official_nav=v) for c, dd in sorted(ovr.items()) for d, v in sorted(dd.items())]

dq = []
for f in funds:
    e = extra.get(f["fund_id"], {})
    issues = []
    prs = pr_by.get(f["fund_id"], [])
    gap = max((r for r in prs if r["horizon"] in ("10Y", "20Y", "SI")), key=lambda r: abs(r["diff_pp"]), default=None)
    if gap and abs(gap["diff_pp"]) > 0.1 and arb_by[f["fund_id"]]:
        issues.append(f"AMFI official NAVs include unexplained one-day drops (likely payouts); Groww's adjusted series gives "
                      f"{-gap['diff_pp']:+.2f}pp/yr more over {gap['horizon']} - long-run NAV return may understate total return")
    if f.get("nav_data_fixes"):
        issues.append("NAV fixes: " + f["nav_data_fixes"])
    if f["plan_used"] == "Direct":
        issues.append("No Regular plan - Direct plan used")
    if not e.get("groww_matched"):
        issues.append("Not matched on Groww - no manager/holdings data")
    elif not e.get("wayback_snapshots"):
        issues.append("No archived snapshots - manager/sector change history unavailable")
    if issues:
        dq.append(dict(fund_id=f["fund_id"], fund_name=f["fund_name"], category=f["category"], issue=" | ".join(issues)))

# ------------------------------------------------------------------ CSV export
csvdir = os.path.join(OUT, "csv")
os.makedirs(csvdir, exist_ok=True)


def dump_csv(name, rows, cols=None):
    if not rows:
        return
    cols = cols or list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(csvdir, name + ".csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=[c.replace("|", "_") for c in cols], extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k.replace("|", "_"): v for k, v in r.items()})


sum_cols = [k for _, cols in blocks for _, k, _ in cols]
dump_csv("summary_wide", summary, sum_cols)
dump_csv("funds", [fund_info(f) for f in funds])
dump_csv("metrics_long", mlong_rows, ["fund_name", "group", "category"] + ML_COLS)
dump_csv("category_stats", cat_stats)
dump_csv("managers_current", mgr_cur)
dump_csv("manager_history", mgr_hist)
dump_csv("portfolio_mix_long", sec_long)
dump_csv("portfolio_mix_change", sec_chg)
dump_csv("groww_reference_direct", groww_ref)
dump_csv("data_quality", dq)
dump_csv("validation_summary", val_summary)
dump_csv("validation_per_fund", val_funds)
dump_csv("validation_disputes", val_disputes)
dump_csv("validation_amfi_fixes", val_overrides)

# ------------------------------------------------------------------ Excel
path = os.path.join(OUT, f"MF_Analysis_{ASOF}.xlsx")
try:  # if the previous file is open in Excel (locked), write a new version instead
    if os.path.exists(path):
        os.rename(path, path)
except PermissionError:
    n = 2
    while os.path.exists(os.path.join(OUT, f"MF_Analysis_{ASOF}_v{n}.xlsx")):
        n += 1
    path = os.path.join(OUT, f"MF_Analysis_{ASOF}_v{n}.xlsx")
wb = xlsxwriter.Workbook(path, {"nan_inf_to_errors": True})
F = {"pct": wb.add_format({"num_format": "0.00%"}), "pct0": wb.add_format({"num_format": "0%"}),
     "num2": wb.add_format({"num_format": "0.00"}), "num1": wb.add_format({"num_format": "0.0"}),
     "num3": wb.add_format({"num_format": "0.000"}), "num0": wb.add_format({"num_format": "#,##0"}),
     "int": wb.add_format({"num_format": "0"}), "text": wb.add_format({})}
PARTIAL = {k: wb.add_format({"num_format": n, "italic": True, "font_color": "#7F7F7F", "bg_color": "#EDEDED"})
           for k, n in (("pct", "0.00%"), ("num2", "0.00"))}
BAND = ["#1F4E79", "#2E75B6", "#548235", "#BF8F00", "#7030A0", "#C55A11", "#2F5597", "#375623"]
title_f = wb.add_format({"bold": True, "font_size": 14})
wrap = wb.add_format({"text_wrap": True, "valign": "top"})
bold = wb.add_format({"bold": True, "valign": "top"})


def write_table(ws, rows, cols, start_row=0, band_headers=None, partial_lookup=None):
    if band_headers:
        c = 0
        for i, (lab, n) in enumerate(band_headers):
            fmt = wb.add_format({"bold": True, "font_color": "white", "bg_color": BAND[i % len(BAND)], "align": "center"})
            if n > 1:
                ws.merge_range(start_row, c, start_row, c + n - 1, lab, fmt)
            else:
                ws.write(start_row, c, lab, fmt)
            c += n
        start_row += 1
    data = []
    for r in rows:
        line = []
        for _, k, kind in cols:
            v = r.get(k)
            if isinstance(v, bool):
                v = "Yes" if v else "No"
            line.append(v)
        data.append(line)
    ws.add_table(start_row, 0, start_row + max(1, len(data)), len(cols) - 1, {
        "data": data, "style": "Table Style Light 9", "autofilter": True,
        "columns": [{"header": h, "format": F.get(kind, F["text"])} for h, _, kind in cols]})
    if partial_lookup:
        for i, r in enumerate(rows):
            for j, (_, k, kind) in enumerate(cols):
                if kind in PARTIAL and r.get(k) is not None and partial_lookup(r, k):
                    ws.write(start_row + 1 + i, j, r.get(k), PARTIAL[kind])


ws = wb.add_worksheet("README")
ws.set_column(0, 0, 22); ws.set_column(1, 1, 130)
ws.write(0, 0, f"Indian mutual fund analysis dataset - as of {ASOF}", title_f)
readme = [
    ("Universe", f"{len(funds)} open-ended funds: Equity (Large, Mid, Small, Flexi, Multi Cap) plus every Hybrid and Debt "
                 "sub-category, from AMFI's scheme master (NAVAll.txt). One row per fund in Summary."),
    ("Plan", "Regular plan, Growth option (longest-history scheme code). Direct plan only where no Regular plan exists "
             "(column plan_used). Direct-plan returns for the same windows are included for expense-drag analysis."),
    ("Horizons", "1Y, 3Y, 5Y, 10Y, 20Y ending on the as-of date, plus SI (since inception). If a fund is younger than a horizon, "
                 "that horizon is computed from inception (grey italic in Summary; full_window = FALSE in Metrics_Long; listed in "
                 "partial_horizons) and longer horizons stay blank. Ranks only use funds with the full window."),
    ("Return", "Point-to-point CAGR on NAV (absolute for 1Y)."),
    ("Since inception", "SI starts at nav_history_start. AMFI's public NAV archive begins in April 2006, so for funds launched "
                        "earlier (see launch_date) SI means 'since Apr-2006' and history_years is capped at ~20.6."),
    ("SD", "Annualised standard deviation of daily NAV returns (x sqrt 252)."),
    ("Risk-free", "Daily return of a long-history liquid fund (Baroda BNP Paribas Liquid Fund - Regular, NAV since 2006), "
                  "a time-varying T-bill proxy instead of one fixed rate."),
    ("Sharpe", "(CAGR - risk-free CAGR) / SD."),
    ("Sortino", "(CAGR - risk-free CAGR) / annualised downside deviation of daily excess returns."),
    ("Alpha vs peers", "Jensen alpha (annualised) from OLS of daily fund excess returns on the equal-weighted daily return of all "
                       "OTHER funds in the same category. Available for every category including debt and hybrid."),
    ("Alpha vs index", "Jensen alpha vs an index-fund proxy (Direct plan, roughly TRI minus a few bps). Large Cap: Nifty 50 (UTI, "
                       "history to 2006). Mid: Nifty Midcap 150, Small: Nifty Smallcap 250, Flexi/Multi: Nifty 500 (Motilal Oswal "
                       "index funds, history from Sep-2019, so 10Y/20Y index alpha is blank there). Not computed for hybrid/debt."),
    ("Ranks", "Within harmonised category and horizon; 1 = best (SD: 1 = lowest). Quartile 1 = top 25%. Composite percentile = "
              "average of return, Sharpe, Sortino and peer-alpha percentiles."),
    ("Caution", "Sharpe/Sortino for Overnight, Liquid, Money Market and Ultra Short funds are dominated by tiny SDs and the "
                "liquid-fund risk-free proxy - compare those on return and drawdown instead."),
    ("Categories", "AMFI currently lists funds under both older SEBI debt labels and the 2026 re-categorisation labels (e.g. "
                   "Short Duration vs Short Term). Equivalent labels are merged; the raw AMFI label is Funds.amfi_category."),
    ("Managers", "Current managers and 'managing since' dates from Groww. History from archived Groww pages (Internet Archive) "
                 "nearest 1/2/3/4 years ago (+/-120 days): additions, exits, line-up changes, churn ratio = (added + exited) / "
                 "average team size. mgrs_joined_last_Ny uses current managers' start dates, so it exists even without archives."),
    ("Sectors", "Equity sleeve only, in Groww's current sector taxonomy. Archived holdings are re-tagged stock-by-stock to today's "
                "sectors (coverage: sector_retag_coverage). Turnover = 1/2 x sum|w_now - w_then| (0 = same mix, 1 = completely "
                "different). Debt and hybrid funds also get asset-type mix turnover (G-Sec, corporate debt, money market, cash, ...)."),
    ("NAV cleaning", "Face-value redenominations (x10/x100/x1000 jumps) are rescaled and one-day bad prints that reverse the next day "
                     "are dropped; every fix is listed in Data_Quality. Real events (e.g. 2019-20 credit write-downs) are kept."),
    ("Sources", "AMFI NAVAll.txt (universe, categories) | mfapi.in (AMFI NAV history) | Groww public fund API (managers, holdings, "
                "AUM, expense ratio, vendor 3Y stats) | Internet Archive Wayback Machine (historical Groww pages)."),
    ("Cross-check", "Groww_Reference holds Groww's own Direct-plan stats and ranks (vendor method, fixed risk-free rate) for "
                    "spot-checks. Groww's 3Y SD reads ~1pp higher than ours (vendor uses a different measurement date/frequency); "
                    "rankings are unaffected because one method is used for every fund."),
    ("Price validation", "Every NAV was triangulated against AMFI's official reports and Groww's independent series - see the "
                         "Validation sheet (summary, per-fund status), Validation_Disputes and Validation_AMFI_Fixes."),
    ("Sheets", "Summary (1 row per fund, wide) | Metrics_Long (fund x horizon, tidy - best for pivots) | Category_Stats | "
               "Managers_Current | Manager_History | Portfolio_Mix_Long | Portfolio_Mix_Change | Funds | Groww_Reference | "
               "Validation | Validation_Disputes | Validation_AMFI_Fixes | Data_Quality. The same tables are in output/csv/."),
    ("Refresh", "Run run_all.ps1 (scripts s01..s07). Caches in data/ make re-runs fast; delete data/nav and data/groww to refresh."),
]
for i, (a, b) in enumerate(readme, 2):
    ws.write(i, 0, a, bold); ws.write(i, 1, b, wrap)

ws = wb.add_worksheet("Summary")
cols = [c for _, cs in blocks for c in cs]
write_table(ws, summary, cols, band_headers=[(lab, len(cs)) for lab, cs in blocks],
            partial_lookup=lambda r, k: "|" in k and (k.split("|")[1] + "=") in r["partial_horizons"])
ws.freeze_panes(2, 2)
ws.set_column(0, 0, 7); ws.set_column(1, 1, 42); ws.set_column(2, 2, 24); ws.set_column(3, 4, 13)
ws.set_column(5, len(cols) - 1, 11)
ws.set_row(1, 48, wb.add_format({"text_wrap": True, "bold": True}))
for j, (h, k, kind) in enumerate(cols):
    if k.startswith(("excess_vs_category_avg|", "alpha_peer|", "composite_pctile|", "alpha_index|")):
        ws.conditional_format(2, j, 1 + len(summary), j, {"type": "3_color_scale", "min_color": "#F8696B",
                                                          "mid_color": "#FFFFFF", "max_color": "#63BE7B"})
    if k.startswith("quartile_return|"):
        ws.conditional_format(2, j, 1 + len(summary), j, {"type": "3_color_scale", "min_color": "#63BE7B",
                                                          "mid_color": "#FFEB84", "max_color": "#F8696B"})

ws = wb.add_worksheet("Metrics_Long")
mcols = [(c, c, "text") for c in ["fund_name", "group", "category"]] + \
        [(c, c, "pct" if c in ML_PCT else ("num2" if c in ("sharpe", "sortino", "beta_peer", "beta_index", "r2_index", "window_years")
                                           else ("int" if c.startswith("rank") or c in ("category_count", "quartile_return") else "text")))
         for c in ML_COLS]
write_table(ws, mlong_rows, mcols)
ws.freeze_panes(1, 1); ws.set_column(0, 0, 40); ws.set_column(1, len(mcols), 12)

ws = wb.add_worksheet("Category_Stats")
ccols = list(dict.fromkeys(k for r in cat_stats for k in r))
write_table(ws, cat_stats, [(c, c, "text" if c in ("group", "category", "horizon") else
                             ("int" if c == "n_funds" else ("num2" if c.startswith(("sharpe", "sortino")) else "pct")))
                            for c in ccols])
ws.freeze_panes(1, 3); ws.set_column(0, 1, 24); ws.set_column(2, len(ccols), 11)


def simple_sheet(name, rows, pct=(), num=(), widths=None):
    ws = wb.add_worksheet(name)
    if not rows:
        ws.write(0, 0, "No data"); return
    cs = list(dict.fromkeys(k for r in rows for k in r))
    write_table(ws, rows, [(c, c, "pct" if c in pct else ("num2" if c in num else "text")) for c in cs])
    ws.freeze_panes(1, 1)
    ws.set_column(0, 0, 40); ws.set_column(1, len(cs), 14)
    for c, w in (widths or {}).items():
        if c in cs:
            ws.set_column(cs.index(c), cs.index(c), w)


simple_sheet("Managers_Current", mgr_cur, num=("tenure_years",))
simple_sheet("Manager_History", mgr_hist, widths={"managers": 80})
simple_sheet("Portfolio_Mix_Long", sec_long, pct=("weight_of_nav", "weight_within_dimension"))
simple_sheet("Portfolio_Mix_Change", sec_chg, pct=("weight_then", "weight_now", "change_pp"))
simple_sheet("Funds", [fund_info(f) for f in funds], pct=("expense_ratio_direct",), num=("history_years",))
simple_sheet("Groww_Reference", groww_ref)
# Validation sheet: summary block + per-fund table
ws = wb.add_worksheet("Validation")
ws.write(0, 0, "Daily price (NAV) validation - our NAVs vs AMFI official reports and Groww's independent series", title_f)
vcols = [("Check", "check", "text"), ("Compared against", "compared_against", "text"), ("What was compared", "what", "text"),
         ("Points compared", "points_compared", "num0"), ("Points matched", "points_matched", "num0"),
         ("Match rate", "match_rate", "pct"), ("Result / action", "action", "text")]
write_table(ws, val_summary, vcols, start_row=2)
ws.set_column(0, 0, 32); ws.set_column(1, 1, 38); ws.set_column(2, 2, 60); ws.set_column(3, 5, 14); ws.set_column(6, 6, 100)
r0 = len(val_summary) + 5
ws.write(r0 - 1, 0, "Per-fund status", bold)
fcols = [(k, k, "pct" if k == "pct_daily_returns_matched" else ("num2" if k == "max_period_return_gap_pp" else
                                                                 ("num0" if k in ("groww_days_compared",) else "text")))
         for k in val_funds[0]]
write_table(ws, val_funds, fcols, start_row=r0)
simple_sheet("Validation_Disputes", val_disputes, pct=("our_return", "groww_return", "amfi_return"))
simple_sheet("Validation_AMFI_Fixes", val_overrides)
simple_sheet("Data_Quality", dq, widths={"issue": 140})
wb.close()
print("wrote", path)
