#!/usr/bin/env python3
"""Test 257: can recessions, crashes and upturns be called 90% of the time? Its holdout has been used. GitHub job only.

  python3 turns257.py averages --dest results/turns257   # length of recessions and crashes (dates only, no indicators)
  python3 turns257.py train    --dest results/turns257   # the search on training cycles; writes frozen.json
  python3 turns257.py holdout  --dest results/turns257   # frozen rules on the sealed cycles; refuses to run twice

Month rows are bits of an integer, so scoring a cut-off is a few popcounts.
"""
import argparse, bisect, calendar, datetime as dt, itertools, json, math, multiprocessing, os, random, statistics as st, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import marketdata as md
import roundkit as rk

START, ECON_END, SPELL_END = 195406, 200111, "2007-01-01"
TARGET, GRID, MIN_CYCLES, SHIFTS = 0.90, 12, 5, 200
ASK = {"Q1": "recession starts within 12 months", "Q2": "recession now", "Q3": "recession ends within 3 months",
       "Q4": "S&P falls 20% within 12 months", "Q5": "the crash low is already in"}


# ------------------------------------------------------------------ data and inputs
def add_m(m, k):
    y, mo = divmod(m // 100 * 12 + m % 100 - 1 + k, 12)
    return y * 100 + mo + 1


def span(a, b):
    out = []
    while a <= b:
        out.append(a); a = add_m(a, 1)
    return out


def recessions(flags):
    """[(last month before it, its last month)] from {month: 0/1}; a recession still open is skipped."""
    out, peak, prev = [], None, None
    for m in sorted(flags):
        if flags[m] and prev is not None and not flags[prev]:
            peak = prev
        if not flags[m] and peak is not None:
            out.append((peak, prev)); peak = None
        prev = m
    return out


def month(d):
    return int(d[:4]) * 100 + int(d[5:7])


def month_end(m):
    return "%04d-%02d-%02d" % (m // 100, m % 100, calendar.monthrange(m // 100, m % 100)[1])


def load():
    g = md.bars("^GSPC")
    raw = {k: {month(d): v for d, v in md.fred(k)} for k in
           ("USREC", "GS10", "TB3MS", "BAA", "AAA", "UNRATE", "PAYEMS", "INDPRO", "PERMIT", "CPIAUCNS")}
    raw["spx"], raw["claims"] = (g["d"], g["c"]), md.fred("ICSA")
    return raw


def base(raw, m):
    """{input: value} known at the end of month m. Markets: through m. Monthly economic data: through m-1. Claims: weeks ended 5+ days earlier."""
    x, back = {}, lambda s, k: raw[s].get(add_m(m, -k))
    def put(name, fn):
        try:
            x[name] = fn()
        except (TypeError, ValueError, ZeroDivisionError, IndexError):          # a missing month: the input does not exist yet
            pass
    curve = lambda k: back("GS10", k) - back("TB3MS", k)
    credit = lambda k: back("BAA", k) - back("AAA", k)
    u3 = lambda k: sum(back("UNRATE", k + j) for j in range(3)) / 3
    grow = lambda s, n: back(s, 1) / back(s, 1 + n) - 1
    put("curve", lambda: curve(0)); put("curve_low12", lambda: min(curve(k) for k in range(12)))
    put("bill_chg12", lambda: back("TB3MS", 0) - back("TB3MS", 12)); put("bill_off_high", lambda: back("TB3MS", 0) - max(back("TB3MS", k) for k in range(12)))
    put("credit", lambda: credit(0)); put("credit_chg6", lambda: credit(0) - credit(6))
    put("credit_off_high", lambda: credit(0) - max(credit(k) for k in range(12)))
    put("sahm", lambda: u3(1) - min(u3(1 + k) for k in range(1, 13))); put("unemp_chg3", lambda: back("UNRATE", 1) - back("UNRATE", 4))
    put("jobs_3m", lambda: grow("PAYEMS", 3)); put("jobs_6m", lambda: grow("PAYEMS", 6))
    put("output_3m", lambda: grow("INDPRO", 3)); put("output_6m", lambda: grow("INDPRO", 6))
    put("output_off_low", lambda: back("INDPRO", 1) / min(back("INDPRO", 1 + k) for k in range(12)) - 1)
    put("permits_6m", lambda: grow("PERMIT", 6)); put("permits_12m", lambda: grow("PERMIT", 12)); put("inflation", lambda: grow("CPIAUCNS", 12))
    d, c = raw["spx"]; end = month_end(m); i = bisect.bisect_right(d, end)
    if i > 260:
        y = c[i - 252:i]; p = c[i - 1]
        r = [math.log(c[j] / c[j - 1]) for j in range(i - 63, i)]
        x.update(spx_12m=p / c[i - 253] - 1, spx_6m=p / c[i - 127] - 1, spx_3m=p / c[i - 64] - 1, spx_trend=p / (sum(c[i - 200:i]) / 200) - 1,
                 spx_off_low=p / min(y) - 1, spx_off_high=p / max(c[:i]) - 1, spx_vol=st.pstdev(r) * math.sqrt(252))
    cut = (dt.date.fromisoformat(end) - dt.timedelta(days=5)).isoformat()
    w = [v for _, v in raw["claims"][:bisect.bisect_right(raw["claims"], (cut, math.inf))]]
    if len(w) >= 60:
        a = [sum(w[k - 4:k]) / 4 for k in range(len(w) - 51, len(w) + 1)]
        x.update(claims_off_low=a[-1] / min(a) - 1, claims_off_high=a[-1] / max(a[-26:]) - 1)
    return x


def inputs(raw, m):
    """base() plus the average of each input over months m-2 to m, as <input>_avg3 (round 6 only)."""
    x, y, z = (base(raw, add_m(m, -k)) for k in range(3))
    return dict(x, **{f + "_avg3": (x[f] + y[f] + z[f]) / 3 for f in x if f in y and f in z})


# ------------------------------------------------------------------ questions: outcome and cycle of each month
def spells(d, c, drop=0.20):
    """[(record day, day of the low, next record day or None)] as indexes: stretches below a record close that fell `drop` or more."""
    out, top, low = [], 0, 0
    for i in range(1, len(c)):
        if c[i] >= c[top]:
            if c[low] <= (1 - drop) * c[top]:
                out.append((top, low, i))
            top = low = i
        elif c[i] < c[low]:
            low = i
    if c[low] <= (1 - drop) * c[top]:
        out.append((top, low, None))
    return out


def questions(raw):
    """{Q: [(month, outcome, cycle name, is training)]}"""
    rec = raw["USREC"]; d, c = raw["spx"]; last = max(rec); q = {k: [] for k in ASK}
    if month_end(last) > d[-1]:
        last = add_m(last, -1)
    ends = [t for _, t in recessions(rec) if t >= START]; sp = spells(d, c)
    lows = [d[l] for t, l, n in sp if n is not None and d[l] >= month_end(START)]
    for m in span(START, last):
        e = next((t for t in ends if t >= m), None); name = "recession ending %s" % e if e else "since the last recession"; tr = m <= ECON_END
        nxt = [rec.get(add_m(m, k)) for k in range(1, 13)]
        if not rec[m] and (1 in nxt or None not in nxt):
            q["Q1"].append((m, 1 in nxt, name, tr))
        q["Q2"].append((m, bool(rec[m]), name, tr))
        if rec[m] and e:
            q["Q3"].append((m, add_m(m, 3) >= e, name, tr))
        i = bisect.bisect_right(d, month_end(m)) - 1; top = max(c[:i + 1])
        if c[i] > 0.8 * top:
            j = bisect.bisect_right(d, month_end(add_m(m, 12))); hit = min(c[i:j]) <= 0.8 * c[i]
            low = next((x for x in lows if x > month_end(m)), None)
            if hit or month_end(add_m(m, 12)) <= d[-1]:
                q["Q4"].append((m, hit, "low of %s" % low if low else "since the last low", low is not None and low < "2003"))
        else:
            s = next((x for x in sp if x[0] <= i and (x[2] is None or i < x[2])), None)
            if s and s[2] is not None:
                q["Q5"].append((m, i >= s[1], "record of %s" % d[s[0]], d[s[0]] < SPELL_END))
    return q


# ------------------------------------------------------------------ scoring
def bits(flags):
    return sum(1 << i for i, f in enumerate(flags) if f)


def balanced(tp, p, tn, n):
    return ((tp / p if p else 0) + (tn / n if n else 0)) / 2


def holds(v, op, cut):
    return v > cut if op == ">" else v <= cut


class Bench:
    """One question's training rows with every input's cut-offs as bit masks."""
    def __init__(self, rows, feats):
        self.rows, self.x, self.n = rows, feats, len(rows)
        self.names = sorted({r[2] for r in rows}, key=[r[2] for r in rows].index)
        self.y = bits(r[1] for r in rows); self.all = (1 << self.n) - 1
        self.cyc = [bits(r[2] == k for r in rows) for k in self.names]
        self.has, self.cand = {}, {}
        for f in sorted({k for x in feats for k in x}):
            has = bits(f in x for x in feats)
            if not self.usable(has):
                continue
            v = sorted(x[f] for x in feats if f in x); cuts = sorted({v[len(v) * k // (GRID + 1)] for k in range(1, GRID + 1)})
            self.has[f] = has; self.cand[f] = []
            for cut in cuts:
                up = bits(f in x and x[f] > cut for x in feats)
                self.cand[f] += [(up, (f, ">", cut)), (has & ~up, (f, "<=", cut))]

    def usable(self, has):
        return sum(1 for k in self.cyc if k & has & self.y) >= MIN_CYCLES and sum(1 for k in self.cyc if k & has & ~self.y) >= MIN_CYCLES

    def loco(self, cands, has):
        """Leave one cycle out: fit on the other cycles, predict the one left out. -> (tp, p, tn, n), chosen index per cycle, index fitted on all."""
        yes = [k & has & self.y for k in self.cyc]; no = [k & has & ~self.y for k in self.cyc]
        ny, nn = [v.bit_count() for v in yes], [v.bit_count() for v in no]; P, N = sum(ny), sum(nn); J = range(len(yes))
        best = [(-1.0, 0, 0, 0)] * len(yes); full = (-1.0, 0); Y, X = has & self.y, has & ~self.y
        rest = [(P - a or 1, N - z or 1) for a, z in zip(ny, nn)]; lp, ln = map(min, zip(*rest)); floor = -1.0
        for i, s in enumerate(cands):
            tp = (s & Y).bit_count(); tn = N - (s & X).bit_count()
            b = (tp / P + tn / N) / 2                                                # usable() rules out P or N of 0
            if b > full[0]:
                full = (b, i)
            if b < 0.5 or (tp / lp + tn / ln) / 2 <= floor:                          # cannot beat the best of any cycle
                continue
            for j in J:
                if (tp / rest[j][0] + tn / rest[j][1]) / 2 <= best[j][0]:            # nor of this one, whatever it got right there
                    continue
                a, z = (s & yes[j]).bit_count(), nn[j] - (s & no[j]).bit_count()
                b = balanced(tp - a, P - ny[j], tn - z, N - nn[j])
                if b > best[j][0]:
                    best[j] = (b, a, z, i); floor = min(x[0] for x in best)
        return (sum(b[1] for b in best), P, sum(b[2] for b in best), N), [b[3] for b in best], full[1]

    def singles(self):
        out = {}
        for f, c in self.cand.items():
            t, per, full = self.loco([s for s, _ in c], self.has[f])
            out[f] = (balanced(*t), t, {"join": "all", "cuts": [c[full][1]]}, [c[i][0] for i in per], c[full][1])
        return out

    def pairs(self):
        """Every pair of inputs with AND and OR, best first."""
        out = []
        for f, g in itertools.combinations(self.cand, 2):
            has = self.has[f] & self.has[g]
            if not self.usable(has):
                continue
            combo = [(a, b) for a in self.cand[f] for b in self.cand[g]]
            for join in ("all", "any"):
                t, _, full = self.loco([a[0] & b[0] if join == "all" else (a[0] | b[0]) & has for a, b in combo], has); s = balanced(*t)
                out.append((s, t, {"join": join, "cuts": [combo[full][0][1], combo[full][1][1]]}))
        return sorted(out, key=lambda z: -z[0])

    def triples(self, pairs, top=10):
        """The best pairs with a third input the other way round: (A and B) or C, (A or B) and C. Every cut-off is refitted, on half the grid."""
        best = None; half = {f: [x for i, x in enumerate(c) if i // 2 % 2 == 0] for f, c in self.cand.items()}
        for _, _, p in pairs[:top]:
            f, g = (c[0] for c in p["cuts"]); both = p["join"] == "all"
            for h in self.cand:
                has = self.has[f] & self.has[g] & self.has[h]
                if h in (f, g) or not self.usable(has):
                    continue
                two = [(a[0] & b[0] if both else a[0] | b[0], a, b) for a in half[f] for b in half[g]]; combo = [(s, a, b, c) for s, a, b in two for c in half[h]]
                t, _, full = self.loco([(s | c[0] if both else s & c[0]) & has for s, _, _, c in combo], has); s = balanced(*t)
                if best is None or s > best[0]:
                    best = (s, t, {"join": "and_or" if both else "or_and", "cuts": [z[1] for z in combo[full][1:]]})
        return best

    def votes(self, one, top=9):
        best = None; names = sorted(one, key=lambda f: -one[f][0])[:top]
        for k in (3, 5):
            for fs in itertools.combinations(names, k):
                has = self.all
                for f in fs:
                    has &= self.has[f]
                if not self.usable(has):
                    continue
                tp = tn = 0
                for j, cyc in enumerate(self.cyc):
                    maj = 0
                    for part in itertools.combinations([one[f][3][j] for f in fs], k // 2 + 1):
                        z = self.all
                        for s in part:
                            z &= s
                        maj |= z
                    tp += (maj & cyc & has & self.y).bit_count(); tn += (~maj & cyc & has & ~self.y).bit_count()
                t = (tp, (has & self.y).bit_count(), tn, (has & ~self.y).bit_count()); s = balanced(*t)
                if best is None or s > best[0]:
                    best = (s, t, {"join": "vote", "cuts": [one[f][4] for f in fs]})
        return best

    def logit(self, groups=None):
        """Ridge logistic regression on the inputs with full history. `groups` replaces the cycles (used only to show the leak of a random split)."""
        fs = [f for f in self.has if self.has[f] == self.all]; X = [[x[f] for f in fs] for x in self.x]; Y = [r[1] for r in self.rows]
        g = groups or [self.names.index(r[2]) for r in self.rows]; tp = tn = 0
        for j in sorted(set(g)):
            tr = [i for i in range(self.n) if g[i] != j]; w = fit([X[i] for i in tr], [Y[i] for i in tr])
            for i in range(self.n):
                if g[i] == j:
                    hit = score(w, X[i]) > 0; tp += hit and Y[i]; tn += not hit and not Y[i]
        t = (tp, sum(Y), tn, self.n - sum(Y))
        return balanced(*t), t, {"join": "logit", "inputs": fs, "model": fit(X, Y)}


def fit(X, Y, ridge=10.0, steps=12):
    """Class-balanced ridge logistic regression by Newton steps -> [means, sds, weights with the constant last]."""
    k = len(X[0]); mu = [st.fmean(c) for c in zip(*X)]; sd = [st.pstdev(c) or 1.0 for c in zip(*X)]
    Z = [[(v - a) / s for v, a, s in zip(x, mu, sd)] + [1.0] for x in X]; p = sum(Y); n = len(Y); w = [0.0] * (k + 1)
    if p in (0, n):
        return [mu, sd, [0.0] * k + [1.0 if p else -1.0]]
    cw = [n / (2 * p) if y else n / (2 * (n - p)) for y in Y]
    for _ in range(steps):
        H = [[ridge * (a == b and a < k) for b in range(k + 1)] for a in range(k + 1)]; G = [-ridge * w[a] * (a < k) for a in range(k + 1)]
        for z, y, c in zip(Z, Y, cw):
            q = 1 / (1 + math.exp(-max(-30, min(30, sum(a * b for a, b in zip(w, z)))))); e, h = c * (y - q), c * q * (1 - q) + 1e-9
            for a in range(k + 1):
                G[a] += e * z[a]; ha, row = h * z[a], H[a]
                for b in range(a, k + 1):
                    row[b] += ha * z[b]
        for a in range(k + 1):
            for b in range(a):
                H[a][b] = H[b][a]
        s = solve(H, G); w = [a + b for a, b in zip(w, s)]
        if max(map(abs, s)) < 1e-6:
            break
    return [mu, sd, w]


def solve(A, b):
    n = len(b); M = [r[:] + [v] for r, v in zip(A, b)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(M[r][i])); M[i], M[p] = M[p], M[i]
        for r in range(i + 1, n):
            k = M[r][i] / M[i][i]
            if k:
                M[r] = [u - k * v for u, v in zip(M[r], M[i])]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (M[i][n] - sum(M[i][j] * x[j] for j in range(i + 1, n))) / M[i][i]
    return x


def score(w, x):
    return sum(c * (v - a) / s for v, a, s, c in zip(x, *w)) + w[2][-1]


def call(rule, x):
    """The rule's yes/no for one month's inputs, or None when an input is missing."""
    need = rule.get("inputs") or [c[0] for c in rule["cuts"]]
    if any(f not in x for f in need):
        return None
    if rule["join"] == "logit":
        return score(rule["model"], [x[f] for f in need]) > 0
    h = [holds(x[f], op, cut) for f, op, cut in rule["cuts"]]; k = sum(h)
    if rule["join"] in ("and_or", "or_and"):
        return (h[0] and h[1]) or h[2] if rule["join"] == "and_or" else (h[0] or h[1]) and h[2]
    return k >= {"all": len(need), "any": 1, "vote": len(need) // 2 + 1}[rule["join"]]


def search(rows, feats):
    b = Bench(rows, [{f: v for f, v in x.items() if not f.endswith("_avg3")} for x in feats]); one = b.singles(); top = lambda o: max((v[:3] for v in o.values()), key=lambda v: v[0])
    two = b.pairs(); res = {"1 one indicator": top(one), "2 pair": two[0], "3 vote": b.votes(one), "4 logistic": b.logit(), "5 triple": b.triples(two)}
    s = Bench(rows, feats); o = s.singles(); res["6 averages"] = max((v for v in (top(o), s.pairs()[0], s.votes(o)) if v), key=lambda v: v[0])
    return b, one, {k: v for k, v in res.items() if v}


def pick(res):
    """The simplest round that reaches the target, else the best."""
    return next((k for k in sorted(res) if res[k][0] >= TARGET), max(res, key=lambda k: res[k][0]))


def words(rule):
    if rule["join"] == "logit":
        w = sorted(zip(rule["inputs"], rule["model"][2]), key=lambda z: -abs(z[1]))[:6]
        return "logistic, largest weights: " + ", ".join("%s %+.2f" % z for z in w)
    s = ["%s %s %.4g" % tuple(c) for c in rule["cuts"]]
    if rule["join"] in ("and_or", "or_and"):
        return ("(%s AND %s) OR %s" if rule["join"] == "and_or" else "(%s OR %s) AND %s") % tuple(s)
    return {"all": " AND ", "any": " OR ", "vote": " / "}[rule["join"]].join(s) + (" (majority)" if rule["join"] == "vote" else "")


def tally(t):
    tp, p, tn, n = t
    return "balanced %5.1f%%  plain %5.1f%%  always-one-answer %5.1f%%  yes called %d/%d  no called %d/%d" % (
        100 * balanced(*t), 100 * (tp + tn) / (p + n), 100 * max(p, n) / (p + n), tp, p, tn, n)


def shifted(job):
    rows, feats, months, k = job; at = {m: i for i, m in enumerate(months)}
    res = search(rows, [feats[months[(at[r[0]] + k) % len(months)]] for r in rows])[2]
    return max(v[0] for v in res.values())


# ------------------------------------------------------------------ commands
def bears(d, c, x=0.20):
    """[(high, low, day back above the high or None)] as indexes: a bear market is a fall of x from a high and ends with a rise of x from the low."""
    out, hi, lo, down = [], 0, 0, False
    for i in range(len(c)):
        if down:
            lo = i if c[i] < c[lo] else lo
            if c[i] >= (1 + x) * c[lo]:
                out.append((hi, lo, next((j for j in range(lo, len(c)) if c[j] >= c[hi]), None))); down, hi = False, i
        else:
            hi = i if c[i] > c[hi] else hi
            if c[i] <= (1 - x) * c[hi]:
                down, lo = True, i
    return out


def cmd_averages(a, raw):
    rec = recessions(raw["USREC"]); d, c = raw["spx"]; days = lambda i, j: (dt.date.fromisoformat(d[j]) - dt.date.fromisoformat(d[i])).days / 30.44
    L = ["Averages. Recession months are NBER's; crash = S&P 500 close 20% below a high, over once it is 20% above the low. Price index, no dividends."]
    n = lambda p, t: len(span(p, t)) - 1
    for lab, lo in (("since 1945", 194501), ("since 1857", 185701)):
        z = [n(p, t) for p, t in rec if p >= lo]; gap = [n(rec[i][1], rec[i + 1][0]) for i in range(len(rec) - 1) if rec[i + 1][0] >= lo]
        L.append("Recessions %s: %d, average %.1f months, median %g, range %d-%d. Expansions between them: average %.1f, median %g" % (
            lab, len(z), st.fmean(z), st.median(z), min(z), max(z), st.fmean(gap), st.median(gap)))
    B = bears(d, c)
    for lab, lo in (("since 1945", "1945"), ("since 1928", "1928")):
        z = [b for b in B if d[b[0]] >= lo]; down = [days(h, l) for h, l, _ in z]; back = [days(l, k) for _, l, k in z if k]; dep = [c[l] / c[h] - 1 for h, l, _ in z]
        L.append("Crashes %s: %d, high to low average %.1f months, median %.1f; fall average %.1f%%, median %.1f%%; low back to the old high average %.1f months, median %.1f" % (
            lab, len(z), st.fmean(down), st.median(down), 100 * st.fmean(dep), 100 * st.median(dep), st.fmean(back), st.median(back)))
    L += ["", "S&P high | low | fall | months down | months back to the high | NBER recession months in the fall"]
    for h, l, k in B:
        if d[h] >= "1945":
            inrec = sum(raw["USREC"].get(m, 0) for m in span(month(d[h]), month(d[l])))
            L.append("%s | %s | %.1f%% | %.1f | %s | %d" % (d[h], d[l], 100 * (c[l] / c[h] - 1), days(h, l), "%.1f" % days(l, k) if k else "not yet", inrec))
    L += ["", "Recession: last month before it | last month | length | S&P high before the start (months) | S&P low before the end (months)"]
    lead = []
    for p, t in rec:
        if p >= 194501:
            f = bisect.bisect_left(d, month_end(add_m(p, -18))); s = bisect.bisect_right(d, month_end(p)); e = bisect.bisect_right(d, month_end(t))
            z = bisect.bisect_right(d, month_end(add_m(t, 12)))
            hi = max(range(f, e), key=lambda i: c[i]); lo = min(range(s, z), key=lambda i: c[i])
            lead.append((days(hi, s - 1), days(lo, e - 1))); L.append("%d | %d | %d | %+.1f | %+.1f" % (p, t, n(p, t), *lead[-1]))
    L.append("Average lead: S&P high %+.1f months before the start, S&P low %+.1f before the end (median %+.1f and %+.1f)" % (
        *[st.fmean(z) for z in zip(*lead)], *[st.median(z) for z in zip(*lead)]))
    save(a.dest, "averages.txt", L)


def cmd_train(a, raw):
    Q = questions(raw); frozen = {}; L = ["Test 257 training: leave-one-cycle-out scores. The holdout is not read."]; V = []
    end = max(r[0] for q in Q.values() for r in q if r[3]); months = span(START, end); feats = {m: inputs(raw, m) for m in months}
    with multiprocessing.Pool() as pool:                                    # every question's search and luck check side by side
        work = {}
        for q, rows in Q.items():
            rows = [r for r in rows if r[3]]; rng = random.Random(208); g = list(range(len(rows))); rng.shuffle(g)
            jobs = [(rows, feats, months, rng.randrange(24, len(months) - 24)) for _ in range(SHIFTS)]
            work[q] = rows, g, pool.apply_async(search, (rows, [feats[r[0]] for r in rows])), jobs
        luck_z = {q: pool.map_async(shifted, w[3], chunksize=1) for q, w in work.items()}
        work = {q: (rows, g, found.get(), sorted(luck_z[q].get())) for q, (rows, g, found, _) in work.items()}
    for q, (rows, g, (b, one, res), z) in work.items():
        k = pick(res); g = [i % len(b.names) for i in g]
        L += ["", "== %s: %s | %d months, %d cycles ==" % (q, ASK[q], len(rows), len(b.names))]
        L += ["round %-16s %s\n      %s" % (r, tally(v[1]), words(v[2])) for r, v in sorted(res.items())]
        L.append("best single indicators: " + "; ".join("%s %.0f%%" % (words(one[f][2]), 100 * one[f][0]) for f in sorted(one, key=lambda f: -one[f][0])[:8]))
        L.append("logistic split by cycle %.1f%%, by random months %.1f%% (the difference is leaked answers)" % (100 * b.logit()[0], 100 * b.logit(g)[0]))
        top = max(v[0] for v in res.values()); luck = (1 + sum(v >= top for v in z)) / (1 + SHIFTS)
        L.append("luck check: best score with shifted indicators: median %.1f%%, 95th percentile %.1f%%; as good as the real one: %.2f" % (100 * st.median(z), 100 * z[int(0.95 * len(z))], luck))
        frozen[q] = dict(res[k][2], round=k, train=res[k][1])
        V.append("%s %-34s | round %-15s | balanced %.1f%% | %s | luck %.2f | %s" % (q, ASK[q], k, 100 * res[k][0], "reaches 90%" if res[k][0] >= TARGET else "below 90%", luck, words(res[k][2])))
    save(a.dest, "train_report.txt", L); save(a.dest, "train_verdict.txt", ["Test 257 training picks (holdout still sealed)"] + V)
    rk.write(a.dest, "frozen.json", json.dumps(frozen, indent=1))


def passed(t):
    tp, p, tn, n = t; plain = (tp + tn) / (p + n)
    return balanced(*t) >= TARGET and plain >= TARGET and plain > max(p, n) / (p + n)


def cmd_holdout(a, raw):
    if os.path.exists(os.path.join(a.dest, "verdict.txt")):
        raise SystemExit("the holdout was already used; one run only")
    with open(os.path.join(a.dest, "frozen.json")) as f:
        frozen = json.load(f)
    Q = questions(raw); V = ["Test 257 holdout, frozen rules, one run"]; L = V[:]
    for q, rows in Q.items():
        rows = [r for r in rows if not r[3]]; hit = [call(frozen[q], inputs(raw, r[0])) for r in rows]; use = [(r, h) for r, h in zip(rows, hit) if h is not None]
        t = (sum(h and r[1] for r, h in use), sum(r[1] for r, _ in use), sum(not h and not r[1] for r, h in use), sum(not r[1] for r, _ in use))
        V.append("%s %-34s | %s | %s" % (q, ASK[q], "PASS" if passed(t) else "FAIL", tally(t)))
        L += ["", "== %s: %s ==" % (q, ASK[q]), words(frozen[q]), "training " + tally(frozen[q]["train"]), "holdout  " + tally(t), "months %d-%d, without inputs: %d" % (rows[0][0], rows[-1][0], len(rows) - len(use))]
        for name in dict.fromkeys(r[2] for r in rows):
            z = [(r, h) for r, h in use if r[2] == name]; yes = [h for r, h in z if r[1]]; no = [h for r, h in z if not r[1]]
            L.append("  %s: yes months called %d of %d, false alarms %d of %d" % (name, sum(yes), len(yes), sum(no), len(no)))
        L.append("  months called yes: " + (", ".join("%d%s" % (r[0], "" if r[1] else "x") for r, h in use if h) or "none") + "  (x = wrong)")
    m = max(raw["USREC"]); now = inputs(raw, m)
    L += ["", "Rules at the end of %d: %s" % (m, ", ".join("%s %s" % (q, {None: "n/a", True: "yes", False: "no"}[call(frozen[q], now)]) for q in frozen))]
    L += [""] + turning(raw); save(a.dest, "report.txt", L); save(a.dest, "verdict.txt", V)


def turning(raw):
    """When each indicator turned, in months from the last recession month (minus = before the end). Extremes dated in hindsight."""
    wk = {}
    for x, v in raw["claims"]:
        wk.setdefault(month(x), []).append(v)
    d, c = raw["spx"]; px = {month(x): v for x, v in zip(d, c)}
    S = {"S&P 500 low": (px, min), "jobless claims high": ({m: st.fmean(v) for m, v in wk.items()}, max),
         "credit spread high": ({m: v - raw["AAA"][m] for m, v in raw["BAA"].items() if m in raw["AAA"]}, max), "permits low": (raw["PERMIT"], min),
         "output low": (raw["INDPRO"], min), "payrolls low": (raw["PAYEMS"], min), "unemployment high": (raw["UNRATE"], max)}
    rec = [(p, t) for p, t in recessions(raw["USREC"]) if p >= 194501]
    L = ["Turning month of each indicator, months from the last recession month (minus = earlier)", "indicator | " + " | ".join(str(t) for _, t in rec) + " | median"]
    for name, (s, best) in S.items():
        out = []
        for p, t in rec:
            w = span(p, add_m(t, 18)); ok = all(m in s for m in w); m = best(w, key=s.get) if ok else None
            out.append(None if not ok else w.index(m) - w.index(t))
        L.append("%s | %s | %+g" % (name, " | ".join("-" if v is None else "%+d" % v for v in out), st.median(v for v in out if v is not None)))
    return L


def save(dest, name, lines):
    os.makedirs(dest, exist_ok=True); rk.write(dest, name, "\n".join(lines) + "\n"); print("\n".join(lines))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("cmd", choices=("averages", "train", "holdout")); p.add_argument("--dest", required=True)
    a = p.parse_args(); globals()["cmd_" + a.cmd](a, load())
