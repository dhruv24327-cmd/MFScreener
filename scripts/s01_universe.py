"""Step 1: build the fund universe from AMFI's NAVAll.txt.
One row per fund (scheme), with candidate Regular-Growth and Direct-Growth scheme codes."""
import re, collections, datetime as dt, os, json
from common import RAW, DATA, http_get, http_json, map_category, norm_name, write_csv

path = os.path.join(RAW, "NAVAll.txt")
if not os.path.exists(path) or (dt.datetime.now().timestamp() - os.path.getmtime(path)) > 86400:
    open(path, "wb").write(http_get("https://portal.amfiindia.com/spages/NAVAll.txt", timeout=120))

rows, label, amc = [], None, None
for line in open(path, encoding="utf-8", errors="ignore"):
    line = line.strip()
    if not line:
        continue
    m = re.match(r"Open Ended Schemes\s*\((.*)\)", line)
    if m:
        label = m.group(1).strip(); continue
    if re.match(r"(Close|Interval) Ended", line):
        label = None; continue
    p = line.split(";")
    if len(p) == 8 and p[0].isdigit():
        if label:
            rows.append(dict(label=label, amc=amc, code=p[0], isin=p[1], isin_reinv=p[2], name=p[3].strip(),
                             plan=p[4], option=p[5], nav=p[6], date=p[7]))
    elif ";" not in line:
        amc = line  # AMC header line

maxd = max(dt.datetime.strptime(r["date"], "%d-%b-%Y") for r in rows)
active = [r for r in rows if dt.datetime.strptime(r["date"], "%d-%b-%Y") >= maxd - dt.timedelta(days=15)]


# AMFI leaves Plan/Option blank for some codes (often IDCW variants). Resolve those labels from
# Groww's NAV feed, whose series name carries plan + option (e.g. "... Direct IDCW").
LABELS_P = os.path.join(DATA, "code_labels.json")
labels = json.load(open(LABELS_P)) if os.path.exists(LABELS_P) else {}


def groww_label(code):
    if code not in labels:
        try:
            d = http_json(f"https://groww.in/v1/api/data/mf/web/v1/scheme/{code}/graph?benchmark=false&months=1", timeout=40)
            labels[code] = ((d.get("folio") or {}).get("name") or "")
        except Exception:
            labels[code] = ""
    return labels[code]


def resolve(r):
    """Return (plan, is_growth, label_source)."""
    plan_txt, opt_txt = r["plan"].strip(), r["option"].strip()
    if plan_txt and opt_txt:
        src = "AMFI"
    else:
        gl = groww_label(r["code"])
        if gl:
            plan_txt = plan_txt or ("Direct" if "direct" in gl.lower() else "Regular")
            opt_txt = opt_txt or gl
            src = "Groww label"
        else:
            src = "ISIN rule"
    pl = "Direct" if "direct" in (plan_txt + " " + r["name"]).lower() else "Regular"
    o = (opt_txt or r["name"]).lower()
    if any(k in o for k in ("idcw", "dividend", "bonus", "payout", "reinvest", "income distribution")):
        return pl, False, src
    if "growth" in o:
        return pl, True, src
    # no label anywhere: an IDCW-reinvestment ISIN means this is not the growth option
    return pl, (not opt_txt and r["isin_reinv"] in ("-", "") and "idcw" not in r["name"].lower()), src


funds = collections.OrderedDict()
for r in active:
    mc = map_category(r["label"])
    if not mc:
        continue
    pl, growth, src = resolve(r)
    if not growth:
        continue
    key = (norm_name(r["name"]), mc[1])
    f = funds.setdefault(key, dict(fund_name=re.sub(r"\s+", " ", r["name"]).strip(), amc=r["amc"],
                                   group=mc[0], category=mc[1], amfi_category=r["label"],
                                   regular_codes=[], direct_codes=[]))
    (f["regular_codes"] if pl == "Regular" else f["direct_codes"]).append(r["code"])
    f.setdefault("label_source", {})[r["code"]] = src
json.dump(labels, open(LABELS_P, "w"), indent=0)

# keep fund_ids stable across runs (manager/portfolio history caches are keyed by fund_id)
prev = {}
up = os.path.join(DATA, "universe.json")
if os.path.exists(up):
    for x in json.load(open(up)):
        prev[(norm_name(x["fund_name"]), x["category"])] = x["fund_id"]
nxt = max([int(v[1:]) for v in prev.values()] or [0]) + 1
out = []
for key, f in funds.items():
    if key in prev:
        f["fund_id"] = prev[key]
    else:
        f["fund_id"] = f"F{nxt:04d}"; nxt += 1
    out.append(f)
json.dump(out, open(os.path.join(DATA, "universe.json"), "w"), indent=1)
c = collections.Counter((f["group"], f["category"]) for f in out)
for k, v in sorted(c.items()):
    print(f"{v:4d}  {k[0]:7s} {k[1]}")
print("funds:", len(out), " no regular plan:", sum(1 for f in out if not f["regular_codes"]))
