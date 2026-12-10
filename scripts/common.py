"""Shared helpers: paths, HTTP with retries, category mapping. Standard library only
(Smart App Control on this PC blocks numpy/pandas DLLs)."""
import json, os, re, time, urllib.request, urllib.error, gzip, csv, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
RAW = os.path.join(DATA, "raw")
NAVDIR = os.path.join(DATA, "nav")
GROWW = os.path.join(DATA, "groww")
WAYBACK = os.path.join(DATA, "wayback")
OUT = os.path.join(ROOT, "output")
for d in (DATA, RAW, NAVDIR, GROWW, WAYBACK, OUT):
    os.makedirs(d, exist_ok=True)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36"


def http_get(url, timeout=40, retries=3, backoff=3.0, headers=None):
    h = {"User-Agent": UA, "Accept-Encoding": "gzip"}
    if headers:
        h.update(headers)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    b = gzip.decompress(b)
                return b
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (404, 410):
                raise
            time.sleep(backoff * (i + 1))
        except Exception as e:  # timeouts, resets
            last = e
            time.sleep(backoff * (i + 1))
    raise last


def http_json(url, **kw):
    return json.loads(http_get(url, **kw).decode("utf-8", errors="replace"))


# ---------------------------------------------------------------- categories
# AMFI currently lists funds under both the older SEBI labels and the 2026 debt
# re-categorisation labels. Map both onto one harmonised category so peer groups
# are large enough to rank; the raw AMFI label is kept in `amfi_category`.
CATEGORY_MAP = [
    # (regex on AMFI label, group, harmonised category)
    # Added Dec 2026 for the web app: the rest of the open-ended universe (ETFs are left out:
    # they trade on the exchange at a market price, so NAV-based ranks would mislead).
    (r"Equity Schemes? - Large & Mid Cap", "Equity", "Large & Mid Cap"),
    (r"Equity Schemes? - ELSS", "Equity", "ELSS"),
    (r"Equity Schemes? - Focused", "Equity", "Focused"),
    (r"Equity Schemes? - Value", "Equity", "Value"),
    (r"Equity Schemes? - Contra", "Equity", "Contra"),
    (r"Equity Schemes? - Dividend Yield", "Equity", "Dividend Yield"),
    (r"Equity Schemes? - (Sectoral|Thematic)", "Equity", "Sectoral / Thematic"),
    (r"Index Funds - Equity", "Passive", "Index Fund - Equity"),
    (r"Index Funds - Debt", "Passive", "Index Fund - Debt"),
    (r"Index Funds - Hybrid", "Passive", "Index Fund - Hybrid"),
    (r"Other Scheme - Index Funds", "Passive", "Index Fund - Other"),
    (r"Retirement Fund", "Solution Oriented", "Retirement"),
    (r"Children", "Solution Oriented", "Children's"),
    (r"Life Cycle Fund", "Solution Oriented", "Life Cycle"),
    (r"(FoF Overseas|Fund of Funds investing overseas)", "Fund of Funds", "FoF - Overseas"),
    (r"(FoF Domestic|Fund of Funds Scheme \(Domestic\))", "Fund of Funds", "FoF - Domestic"),
    (r"Equity Schemes? - Large Cap", "Equity", "Large Cap"),
    (r"Equity Schemes? - Mid Cap", "Equity", "Mid Cap"),
    (r"Equity Schemes? - Small Cap", "Equity", "Small Cap"),
    (r"Equity Schemes? - Flexi Cap", "Equity", "Flexi Cap"),
    (r"Equity Schemes? - Multi Cap", "Equity", "Multi Cap"),
    (r"Hybrid Schemes? - Aggressive Hybrid", "Hybrid", "Aggressive Hybrid"),
    (r"Hybrid Schemes? - Arbitrage", "Hybrid", "Arbitrage"),
    (r"Hybrid Schemes? - Balanced Hybrid", "Hybrid", "Balanced Hybrid"),
    (r"Hybrid Schemes? - Conservative Hybrid", "Hybrid", "Conservative Hybrid"),
    (r"Hybrid Schemes? - (Dynamic Asset Allocation|Balanced Advantage)", "Hybrid", "Balanced Advantage / DAA"),
    (r"Hybrid Schemes? - Equity Savings", "Hybrid", "Equity Savings"),
    (r"Hybrid Schemes? - Multi Asset", "Hybrid", "Multi Asset Allocation"),
    (r" - Overnight", "Debt", "Overnight"),
    (r" - Liquid", "Debt", "Liquid"),
    (r" - Money Market", "Debt", "Money Market"),
    (r" - Ultra Short to Short Term", "Debt", "Low Duration / Ultra Short to Short"),
    (r" - Low Duration", "Debt", "Low Duration / Ultra Short to Short"),
    (r" - Ultra Short (Duration|Term)", "Debt", "Ultra Short Duration"),
    (r" - Short (Duration|Term)", "Debt", "Short Duration"),
    (r" - Medium to Long (Duration|Term)", "Debt", "Medium to Long Duration"),
    (r" - Medium (Duration|Term)", "Debt", "Medium Duration"),
    (r" - Long (Duration|Term)", "Debt", "Long Duration"),
    (r" - (Dynamic Bond|Dynamic Term)", "Debt", "Dynamic Bond"),
    (r" - Corporate Bond", "Debt", "Corporate Bond"),
    (r" - Credit Risk", "Debt", "Credit Risk"),
    (r" - Banking and PSU", "Debt", "Banking & PSU"),
    (r" - 10-year Constant Maturity Gilt", "Debt", "Gilt 10Y Constant Maturity"),
    (r" - Gilt Fund.*10 year", "Debt", "Gilt 10Y Constant Maturity"),
    (r" - Gilt", "Debt", "Gilt"),
    (r" - (Floater|Floating Interest)", "Debt", "Floater"),
]
DEBT_PREFIX = re.compile(r"^(Debt Scheme|Income/Debt Oriented Schemes)")


def map_category(label):
    for rx, grp, cat in CATEGORY_MAP:
        if re.search(rx, label, re.I):
            if grp == "Debt" and not DEBT_PREFIX.search(label):
                return None
            return grp, cat
    return None


def norm_name(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def write_csv(path, rows, cols=None):
    if not rows:
        open(path, "w").close()
        return
    cols = cols or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def parse_date(s, fmts=("%d-%m-%Y", "%d-%b-%Y", "%Y-%m-%d")):
    for f in fmts:
        try:
            return dt.datetime.strptime(s[:11].strip(), f).date()
        except ValueError:
            pass
    raise ValueError(s)
