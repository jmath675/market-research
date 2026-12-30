"""The engine behind B7, A6 and StopJan3: market data, signals, tax lots and accounts. Used by compare.py.

A market is a dict of equal-length lists: d (ISO dates), day (dates), bench (S&P 500 or region), mom (momentum fund), lev (2x fund),
rf (bills), y (dividend yield) as daily returns after fund fees. `join` adds want (signals of the PREVIOUS close) and block.
Accounting: 0.15% a side; oldest lot sold first, long-term if held over 365 days; dividends taxed when paid and reinvested quarterly;
bill interest taxed daily; tax on gains paid at the last session of the year, from bills, then the 2x fund, then the core; losses carry
forward; a 2x loss bought back within 30 days moves into the new lot. `net` is after selling everything and paying the tax.
"""
import datetime as dt, math, os, sys, time, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import roundkit as rk
from metrics_extra import max_drawdown

ST, LT = (float(os.environ.get(k) or v) for k, v in (("TAX_SHORT", 0.24), ("TAX_LONG", 0.15)))       # example rates; set your own in the environment
COST, E, LIMIT = 0.0015, 10000.0, -0.50
FUND_FEE, LEV_FEE, UP_FEE = 0.010, 0.013, 0.029                                     # momentum, 2x and 3x fund a year (3x: 0.9% plus 2%, tests 224 and 226)
TRAIN = [(y, y + 5) for y in range(1947, 2018, 10)]
REGIONS, REGION_FROM, REGION_YIELD = ("Europe", "Japan", "Asia_Pacific_ex_Japan"), 1992, 0.025


def roth(fn):
    """fn() in a Roth IRA: the same rules and trading costs, no tax."""
    return taxed(0.0, 0.0, fn)


def taxed(st, lt, fn):
    global ST, LT
    keep = ST, LT; ST, LT = st, lt
    try:
        return fn()
    finally:
        ST, LT = keep


# ------------------------------------------------------------------ data
def build(factors, momentum, tr=None, price=None, old_yield=0.045, splice="1988-01-04"):
    """factors {date: (market minus bills, bills)}, momentum {date: return}; after `splice` S&P closes with (tr) and without (price) dividends."""
    tr, price = tr or {}, price or {}
    sp = [d for d in sorted(tr) if d in price and d in factors and d in momentum]
    real = {b: (tr[b] / tr[a] - 1, price[b] / price[a] - 1) for a, b in zip(sp, sp[1:])}
    out = {k: [] for k in ("d", "day", "bench", "mom", "lev", "rf", "y")}; prev = None
    for d in sorted(x for x in factors if x in momentum):
        day = dt.date.fromisoformat(d); yr = ((day - prev).days if prev else 1) / 365.0; prev = day
        rf = factors[d][1]; r, y = factors[d][0] + rf, old_yield * yr
        if d > splice:
            r, y = (real[d][0], real[d][0] - real[d][1]) if d in real else (r, 0.0)
        for k, v in zip(out, (d, day, r, momentum[d] - FUND_FEE * yr, 2 * r - rf - LEV_FEE * yr, rf, y)):
            out[k].append(v)
    return out


def french(name, *cols):
    head, rows = rk.parse_daily(rk.fetch(name, rk.get_french)[0]); return [rk.column(head, rows, c) for c in cols]


def load_us():
    import marketdata as md
    mk, rf = french("F-F_Research_Data_Factors_daily", "Mkt-RF", "RF"); big, = french("6_Portfolios_ME_Prior_12_2_Daily", "BIG HiPRIOR")
    t, g = md.bars("^SP500TR"), md.bars("^GSPC")
    return build({d: (mk[d], rf[d]) for d in mk if d in rf}, big, dict(zip(t["d"], t["c"])), dict(zip(g["d"], g["c"])))


def load_region(region):
    mk, rf = french(region + "_3_Factors_Daily", "Mkt-RF", "RF"); big, = french(region + "_6_Portfolios_ME_Prior_250_20_Daily", "BIG HiPRIOR")
    return build({d: (mk[d], rf[d]) for d in mk if d in rf}, big, old_yield=REGION_YIELD, splice="9999")


def parse_yahoo(text, today):
    """{date: (close, dividend)} from a Yahoo chart with events=div; sessions not yet over (date >= today, UTC) are dropped."""
    import json
    r = json.loads(text)["chart"]["result"][0]; iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d"); div = {}
    for x in ((r.get("events") or {}).get("dividends") or {}).values():
        div[iso(x["date"])] = div.get(iso(x["date"]), 0.0) + x["amount"]
    out = {iso(t): (float(c), div.get(iso(t), 0.0)) for t, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0]["close"]) if c is not None}
    return {d: v for d, v in out.items() if d < today}


def fetch(sym, start, today=None):
    import marketdata as md
    t0 = int(dt.datetime.fromisoformat(start + "T00:00:00+00:00").timestamp()); today = today or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d&events=div" % (urllib.parse.quote(sym), t0, time.time())
    return parse_yahoo(md.http_get(url, ua=md.UA_BROWSER), today)


def fund_returns(px, dates, first):
    """A real fund's return with dividends for each of `dates` after `first`, 0 before. px {date: (close, dividend)}; a day it did not trade is 0."""
    ds = sorted(px); lv, x = {}, 1.0
    for p, d in zip([ds[0]] + ds, ds):
        x *= (px[d][0] + px[d][1]) / px[p][0] if d != p else 1.0; lv[d] = x
    if ds[0] > first:
        raise ValueError("fund starts %s, after %s" % (ds[0], first))
    out, last = [], None
    for d in dates:
        now = lv.get(d, last) if d >= first else None
        if d >= first and now is None:                                              # `first` itself is not a trading day of the fund
            now = lv[max(k for k in ds if k <= d)]
        out.append(now / last - 1 if last else 0.0); last = now
    return out


# ------------------------------------------------------------------ signals
def latch(xs, on, off):
    """State that turns True when on(x), False when off(x), and otherwise keeps its last value."""
    out, s = [], False
    for x in xs:
        s = True if on(x) else False if off(x) else s
        out.append(s)
    return out


def levels(r):
    out, x = [], 1.0
    for y in r:
        x *= 1 + y; out.append(x)
    return out


def sleeve_signal(r):
    """True after a close when the index is in an uptrend (200-day average, 2% buffer) and calm (20-day volatility, out above 25%, back below 20%)."""
    lv, pre, gap, vol = levels(r), [0.0], [], []
    for i, x in enumerate(lv):
        pre.append(pre[-1] + x); k = min(200, i + 1); gap.append(x / ((pre[i + 1] - pre[i + 1 - k]) / k) - 1)
        z = r[max(0, i - 19):i + 1]; a = sum(z) / len(z); vol.append(math.sqrt(sum((q - a) ** 2 for q in z) / max(1, len(z) - 1) * 252))
    trend = latch(gap, lambda g: g > 0.02, lambda g: g < -0.02); wild = latch(vol, lambda v: v > 0.25, lambda v: v < 0.20)
    return [t and not x for t, x in zip(trend, wild)]


def claims_signal(r, dates, weekly):
    """B7claims (test 261) -> (sleeve in the 2x fund, core in bills) after each close. weekly: [(week end, initial claims)], used five days later.
    Economy bad: 4-week average claims 20% above their 1-year low, until 7% below their 6-month high. Core in bills: economy bad and the 200-day
    trend down (2% buffer). Sleeve in: not that, and 20-day volatility not wild (out above 40%, back below 30%)."""
    return claims_rule(r, claims_state(dates, weekly))


def claims_state(dates, weekly):
    """[(above the 1-year low, below the 6-month high)] of 4-week average claims, as known on each date."""
    a = [sum(x for _, x in weekly[k - 3:k + 1]) / 4 for k in range(3, len(weekly))]; ds = [(dt.date.fromisoformat(d) + dt.timedelta(5)).isoformat() for d, _ in weekly[3:]]; z, k = [], 0
    for d in dates:
        while k < len(ds) and ds[k] <= d:
            k += 1
        z.append((a[k - 1] / min(a[k - 52:k]) - 1, 1 - a[k - 1] / max(a[k - 26:k])) if k > 52 else (0.0, 1.0))
    return z


def claims_rule(r, z):
    good = latch(z, lambda x: x[1] >= 0.07, lambda x: x[0] >= 0.20); lv, s, gap, vol = levels(r), 0.0, [], []
    for i, x in enumerate(lv):
        s += x - (lv[i - 200] if i >= 200 else 0.0); gap.append(x / (s / min(200, i + 1)) - 1)
        q = r[max(0, i - 19):i + 1]; m = sum(q) / len(q); vol.append(math.sqrt(sum((y - m) ** 2 for y in q) / max(1, len(q) - 1) * 252))
    up, wild = latch(gap, lambda g: g > 0.02, lambda g: g < -0.02), latch(vol, lambda v: v > 0.40, lambda v: v < 0.30)
    out = [not (g or u) for g, u in zip(good, up)]; return [not o and not w for o, w in zip(out, wild)], out


def stop_signal(lev):
    """True after a close when the 2x fund is 15% below its 63-day high, until it is within 7.5% of it."""
    lv = levels(lev); return latch([x / max(lv[max(0, i - 62):i + 1]) - 1 for i, x in enumerate(lv)], lambda g: g <= -0.15, lambda g: g >= -0.075)


def join(m, blocks):
    """The sessions of `blocks` [(first year, year after the last)] as one market; row 0 is the session before. Signals come from the
    REAL previous close, and so do extra ones in m["sig"]. Lot dates are shifted so that joined blocks follow each other."""
    sig = {"sleeve": sleeve_signal(m["bench"]), "stop": stop_signal(m["lev"]), **m.get("sig", {})}; ix, block = [], []
    for k, (a, b) in enumerate(blocks):
        xs = [i for i, x in enumerate(m["d"]) if "%d-01-01" % a <= x < "%d-01-01" % b]
        if not ix:
            ix.append(xs[0] - 1); block.append(k)
        ix += xs; block += [k] * len(xs)
    if ix[0] < 1:
        raise ValueError("no history before the first block")
    day = [m["day"][ix[0]]]
    for i in ix[1:]:
        day.append(day[-1] + (m["day"][i] - m["day"][i - 1]))
    out = {k: [v[i] for i in ix] for k, v in m.items() if k not in ("day", "sig")}
    out.update(day=day, block=block, want={k: [v[i - 1] for i in ix] for k, v in sig.items()}); return out


def cuts(block):
    """(first row, last row) of each block; a block starts from the value at the end of the row before it."""
    starts = [i for i in range(len(block)) if not i or block[i] != block[i - 1]]
    return [(max(0, a - 1), z - 1) for a, z in zip(starts, starts[1:] + [len(block)])]


def drop(vals, block):
    """The worst fall inside any one block (joining blocks would invent crashes)."""
    return min(max_drawdown(vals[a:b + 1]) for a, b in cuts(block))


# ------------------------------------------------------------------ accounts
class Lots:
    """First-in first-out lots in units, with realized gains and carried losses."""
    def __init__(self):
        self.lots, self.n, self.st, self.lt, self.cs, self.cl = {}, {}, 0.0, 0.0, 0.0, 0.0

    def units(self, a):
        return self.n.get(a, 0.0)

    def buy(self, a, day, cash, px, extra=0.0):
        """Spend `cash` including cost; `extra` = disallowed loss added to the basis."""
        if cash > 0:
            u = cash / (1 + COST) / px; self.lots.setdefault(a, []).append([day, u, (cash + extra) / u]); self.n[a] = self.units(a) + u

    def sell(self, a, day, units, px):
        """-> (cash received, realized gain)."""
        got = gain = 0.0; q = self.lots.get(a, [])
        while units > 1e-12 and q:
            d, u, b = q[0]; n = min(u, units); cash = n * px * (1 - COST); g = cash - n * b
            if (day - d).days > 365:
                self.lt += g
            else:
                self.st += g
            got += cash; gain += g; units -= n; self.n[a] -= n
            if n >= u - 1e-12:
                q.pop(0)
            else:
                q[0][1] = u - n
        if not q:
            self.n[a] = 0.0
        return got, gain

    def settle(self):
        """Tax on the year's net gains; losses offset the other kind, then carry forward."""
        s, l = self.st + self.cs, self.lt + self.cl
        if s < 0 < l or l < 0 < s:
            s, l = (s + l, 0.0) if abs(s) > abs(l) else (0.0, s + l)
        self.st = self.lt = 0.0; self.cs, self.cl = min(s, 0.0), min(l, 0.0)
        return ST * max(s, 0.0) + LT * max(l, 0.0)


def rebuy(L, a, day, cash, px, sale):
    """Buy back after `sale` = (day, gain, was short-term). Within 30 days of a loss (a wash sale) the loss moves into the new lot."""
    extra = -sale[1] if sale and sale[1] < 0 and (day - sale[0]).days <= 30 else 0.0
    if extra and sale[2]:
        L.st += extra
    elif extra:
        L.lt += extra
    L.buy(a, day, cash, px, extra)


def account(m, core, share=1.0, sleeve=False, bills_target=None, core_out=False):
    """`share` in the fund m[core]. The rest: in the 2x fund while the sleeve signal is on, else bills (sleeve=True); or bills put back to
    `bills_target` each February when more than 5 points off. core_out: the core is in bills of its own while the signal m["want"]["core_out"] is on. Bought at the close of row 0, sold at the close of the last row."""
    L, C, px, d, day, n, wash = Lots(), COST, {core: 1.0, "lev": 1.0}, m["d"], m["day"], len(m["d"]), None
    want = m["want"]["sleeve"] if sleeve else [False] * n; on, due, bills, pend, trades, vals = want[0], 0.0, 0.0, False, 0, [E]
    away = m["want"]["core_out"] if core_out else [False] * n; out, aside, cwash = False, 0.0, None
    L.buy(core, day[0], share * E, 1.0)
    if on:
        L.buy("lev", day[0], (1 - share) * E, 1.0)
    else:
        bills = (1 - share) * E * (1 - C)
    for i in range(1, n):
        y = m["y"][i] * px[core] if core != "lev" else 0.0                          # the 2x fund pays no dividends
        due += L.units(core) * y; px[core] = px[core] * (1 + m[core][i]) - y
        if core != "lev":
            px["lev"] *= 1 + m["lev"][i]
        bills += bills * m["rf"][i] - ST * max(0.0, bills * m["rf"][i]); aside += aside * m["rf"][i] - ST * max(0.0, aside * m["rf"][i])
        if i == n - 1:
            break
        if pend:                                                                    # back to the fixed bill share
            x = bills - bills_target * (L.units(core) * px[core] + bills); pend = False; trades += 1
            if x > 0:
                L.buy(core, day[i], x * (1 - C), px[core]); bills -= x
            else:
                bills += L.sell(core, day[i], -x / px[core], px[core])[0] * (1 - C)
        elif want[i] != on:
            on = want[i]; trades += 1
            if on:
                rebuy(L, "lev", day[i], bills * (1 - C), px["lev"], wash); bills = 0.0
            else:
                s0 = L.st; got, g = L.sell("lev", day[i], L.units("lev"), px["lev"]); bills += got * (1 - C); wash = (day[i], g, L.st - s0 <= g / 2)
        if away[i] != out:
            out = away[i]; trades += 1
            if out:
                s0 = L.st; got, g = L.sell(core, day[i], L.units(core), px[core]); aside += got * (1 - C) + due * (1 - LT); due = 0.0; cwash = (day[i], g, L.st - s0 <= g / 2)
            else:
                rebuy(L, core, day[i], aside * (1 - C), px[core], cwash); aside = 0.0
        nx = d[i + 1]
        if nx[:7] != d[i][:7]:
            if d[i][5:7] in ("03", "06", "09", "12") and due:
                L.buy(core, day[i], due * (1 - LT), px[core]); due = 0.0
            if bills_target and d[i][5:7] == "01":
                pend = abs(bills / (bills + due + L.units(core) * px[core]) - bills_target) > 0.05
        if nx[:4] != d[i][:4]:
            tax = L.settle(); k = min(tax, bills); bills -= k; tax -= k; k = min(tax, aside); aside -= k; tax -= k
            for a in dict.fromkeys(("lev", core)):
                if tax > 1e-9 and L.units(a) > 0:
                    tax -= L.sell(a, day[i], tax / px[a] / (1 - C), px[a])[0]
        vals.append(bills + aside + due + sum(L.units(a) * px[a] for a in px))
    if n > 1:
        vals.append(bills + aside + due + sum(L.units(a) * px[a] for a in px))
    net = (bills + aside) * (1 - C) + due * (1 - LT) + sum(L.sell(a, day[-1], L.units(a), px[a])[0] for a in px)
    return {"v": vals, "net": net - L.settle(), "mdd": drop(vals, m["block"]), "trades": trades}


def stop_account(m, lev=3, reset=True):
    """Roth only (no tax). B7's sleeve in a `lev` = 2x or 3x fund, plus the stop: while it is on, the sleeve and half of the core are in bills.
    reset: back to 70/30 on the first session of January. lev=3, reset=True is StopJan3; lev=2, reset=False is B7stop."""
    c, d, n, stop = COST, m["d"], len(m["d"]), m["want"]["stop"]; want = [x and not s for x, s in zip(m["want"]["sleeve"], stop)]
    up = m["lev"] if lev == 2 else m.get("up") or [0.0] + [3 * r - 2 * f - UP_FEE * (q - p).days / 365 for r, f, p, q in zip(m["bench"][1:], m["rf"][1:], m["day"], m["day"][1:])]
    on, out = want[0], stop[0]; half = lambda t: (0.35 * t, 0.35 * t) if out else (0.7 * t, 0.0)
    a, ab = (x / (1 + c) for x in half(E)); s = 0.3 * E / (1 + c); turn, vals, trades = (1 - c) / (1 + c), [E], 0
    for i in range(1, n):
        a *= 1 + m["mom"][i]; ab *= 1 + m["rf"][i]; s *= 1 + (up[i] if on else m["rf"][i])
        if i < n - 1:
            if stop[i] != out:
                out = stop[i]; trades += 1; a, ab = (a / 2, ab + a / 2 * turn) if out else (a + ab * turn, 0.0)
            if want[i] != on:
                on = want[i]; s *= turn; trades += 1
            if reset and d[i][5:7] == "01" and d[i - 1][5:7] != "01":
                t = a + ab + s; (ga, gb), gs = half(t), 0.3 * t; k = 1 - c * (abs(ga - a) + (abs(gs - s) if on else 0.0)) / t; a, ab, s = ga * k, gb * k, gs * k
        vals.append(a + ab + s)
    return {"v": vals, "net": vals[-1] * (1 - c), "mdd": drop(vals, m["block"]), "trades": trades}


# ------------------------------------------------------------------ B7cl and B7clp (tests 279 and 280)
CL, CLP = [(.5, .5), (.3, .7), (0, .7), (0, 0)], [(.7, .3), (.5, .5), (.3, .7), (0, .5), (0, .3), (0, 0)]                     # (2x fund, momentum fund) at each level, the rest in bills


def level_signals(r, z):
    """(level in CL, level in CLP) after each close. z: claims_state. CL: 0 strong (economy good, uptrend, calm as in B7), 1 normal, 2 wild (volatility
    over 40%, until under 30%), 3 recession (economy bad and downtrend). CLP: 0 boom (strong, volatility under 12%, until over 16%), 1 strong, 2 normal, 3 wild, 4 wild in a downtrend, 5 recession."""
    good = latch(z, lambda x: x[1] >= 0.07, lambda x: x[0] >= 0.20); lv, s, gap, vol, a, b = levels(r), 0.0, [], [], [], []
    for i, x in enumerate(lv):
        s += x - (lv[i - 200] if i >= 200 else 0.0); gap.append(x / (s / min(200, i + 1)) - 1); q = r[max(0, i - 19):i + 1]; m = sum(q) / len(q); vol.append(math.sqrt(sum((y - m) ** 2 for y in q) / max(1, len(q) - 1) * 252))
    up = latch(gap, lambda g: g > 0.02, lambda g: g < -0.02); wild, rough, still = latch(vol, lambda v: v > 0.40, lambda v: v < 0.30), latch(vol, lambda v: v > 0.25, lambda v: v < 0.20), latch(vol, lambda v: v < 0.12, lambda v: v > 0.16)
    for g, u, w, h, t in zip(good, up, wild, rough, still):
        out, high = not g and not u, g and u and not h; a.append(3 if out else 2 if w else 0 if high else 1); b.append(5 if out else (3 if u else 4) if w else (0 if t else 1) if high else 2)
    return a, b


def level_account(m, level, target):
    """Goes to the shares target[level] at the close where the level changes and drifts in between; costs and taxes as in account()."""
    L, C, d, day, n = Lots(), COST, m["d"], m["day"], len(m["d"]); px = {"lev": 1.0, "mom": 1.0}; at, bills, due, trades, wash, vals = level[0], 0.0, 0.0, 0, {}, [E]
    held = lambda a: L.units(a) * px[a]; total = lambda: held("lev") + held("mom") + bills + due
    def move(i, t, cash=0.0):
        nonlocal bills
        aim = dict(zip(("lev", "mom"), (x * t for x in target[at]))); goal = t - sum(aim.values()); goal = 0.0 if goal < 1e-9 * t else goal
        if bills > goal:
            cash += (bills - goal) * (1 - C); bills = goal
        for a in aim:
            if held(a) > aim[a]:
                s0 = L.st; got, g = L.sell(a, day[i], min(L.units(a), (held(a) - aim[a]) / px[a]), px[a]); wash[a] = (day[i], g, L.st - s0 <= g / 2); cash += got
        need = {a: max(0.0, aim[a] - held(a)) for a in aim}; low = max(0.0, goal - bills); q = low + sum(need.values())
        if q <= 0:
            bills += cash; return
        bills += cash * low / q * (1 - C)
        for a, x in need.items():
            if x > 0:
                rebuy(L, a, day[i], cash * x / q, px[a], wash.pop(a, None))
    move(0, E, E)
    for i in range(1, n):
        y = m["y"][i] * px["mom"]; due += L.units("mom") * y; px["mom"] = px["mom"] * (1 + m["mom"][i]) - y; px["lev"] *= 1 + m["lev"][i]; bills += bills * m["rf"][i] - ST * max(0.0, bills * m["rf"][i])
        if i == n - 1:
            break
        if level[i] != at:
            at = level[i]; trades += 1; move(i, total() - due)
        if d[i + 1][:7] != d[i][:7] and d[i][5:7] in ("03", "06", "09", "12") and due:
            L.buy("mom", day[i], due * (1 - LT), px["mom"]); due = 0.0
        if d[i + 1][:4] != d[i][:4]:
            tax = L.settle(); x = min(tax, bills); bills -= x; tax -= x
            for a in px:
                if tax > 1e-9 and L.units(a) > 0:
                    tax -= L.sell(a, day[i], min(L.units(a), tax / px[a] / (1 - C)), px[a])[0]
        vals.append(total())
    if n > 1:
        vals.append(total())
    net = bills * (1 - C) + due * (1 - LT) + sum(L.sell(a, day[-1], L.units(a), px[a])[0] for a in px); return {"v": vals, "net": net - L.settle(), "mdd": drop(vals, m["block"]), "trades": trades}
