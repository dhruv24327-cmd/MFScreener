"""Pure-python return / risk maths on NAV series."""
import math, bisect, datetime as dt

TRADING_DAYS = 252


def to_date(s):
    return dt.date(int(s[:4]), int(s[5:7]), int(s[8:10]))


class Series:
    """Ascending NAV series with helpers."""

    def __init__(self, pairs):
        self.d = [to_date(a) if isinstance(a, str) else a for a, _ in pairs]
        self.v = [b for _, b in pairs]

    def __len__(self):
        return len(self.d)

    def value_on_or_before(self, day):
        i = bisect.bisect_right(self.d, day) - 1
        return (self.d[i], self.v[i]) if i >= 0 else (None, None)

    def window(self, start, end):
        i = bisect.bisect_left(self.d, start)
        j = bisect.bisect_right(self.d, end)
        return self.d[i:j], self.v[i:j]


def clean_nav(pairs):
    """Fix two data artefacts in AMFI NAV history; real market moves are left alone.
    1) one-day spikes that fully reverse next day (bad print) -> drop the point
    2) face-value redenomination (NAV jumps by ~10x/100x/1000x) -> rescale earlier history
    Returns (clean_pairs, notes)."""
    notes = []
    p = [list(x) for x in pairs]
    i = 1
    while i < len(p) - 1:
        a, b, c = p[i - 1][1], p[i][1], p[i + 1][1]
        if abs(b / a - 1) > 0.15 and abs(c / a - 1) < 0.03:
            notes.append(f"dropped bad print {p[i][0]} ({b} between {a} and {c})")
            del p[i]
            continue
        i += 1
    for i in range(1, len(p)):
        r = p[i][1] / p[i - 1][1]
        lg = math.log10(r)
        k = round(lg)
        if k != 0 and abs(lg - k) < 0.03:
            f = 10 ** k
            for j in range(i):
                p[j][1] *= f
            notes.append(f"rescaled history before {p[i][0]} x{f:g} (face value change)")
    return [tuple(x) for x in p], notes


def years_back(day, n):
    try:
        return day.replace(year=day.year - n)
    except ValueError:  # 29 Feb
        return day.replace(year=day.year - n, day=28)


def cagr(v0, v1, d0, d1):
    yrs = (d1 - d0).days / 365.25
    if yrs <= 0 or v0 <= 0:
        return None
    if yrs < 1:  # absolute return for sub-year windows
        return v1 / v0 - 1
    return (v1 / v0) ** (1 / yrs) - 1


def daily_returns(dates, vals):
    return {dates[i]: vals[i] / vals[i - 1] - 1 for i in range(1, len(vals))}


def monthly_points(dates, vals):
    """Last NAV of each calendar month."""
    out = {}
    for d, v in zip(dates, vals):
        out[(d.year, d.month)] = (d, v)
    return [out[k] for k in sorted(out)]


def mean(x):
    return sum(x) / len(x) if x else None


def stdev(x):
    n = len(x)
    if n < 3:
        return None
    m = sum(x) / n
    return math.sqrt(sum((a - m) ** 2 for a in x) / (n - 1))


def ols(y, x):
    """Return (alpha, beta, r2) of y = a + b x."""
    n = len(x)
    if n < 10:
        return None, None, None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx == 0:
        return None, None, None
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    b = sxy / sxx
    a = my - b * mx
    syy = sum((c - my) ** 2 for c in y)
    r2 = (sxy * sxy) / (sxx * syy) if syy else None
    return a, b, r2


def max_drawdown(vals):
    peak, mdd = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return mdd
