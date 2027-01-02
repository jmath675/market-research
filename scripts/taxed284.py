#!/usr/bin/env python3
"""Tests 284 and 285: B7claims with less tax and with sold puts, in a taxable account (plans: research/tests/284.md, 285.md). GitHub job only.

  python3 taxed284.py tax --dest results/tax284 --histories 1000
  python3 taxed284.py puts --dir /tmp/q --dest results/puts285              # iwm_quotes.csv and iwm_spot.csv
"""
import argparse, csv, math, multiprocessing, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import compare as c
import engine as e
import fresh282 as f
import levels278 as v
import marketdata as md
import roundkit as rk

UP = [(.7, .3), (.5, .5), (.3, .7)]; CX, LOW, HEDGE, NEW, PATIENT = "B7claims", "LowTax", "Hedge", "NewMoney", "Patient"; KIND = {HEDGE: "hedge", NEW: "new", PATIENT: "patient"}
DEPOSIT, RISE, LONG = 250.0, 1.03, 0.6                                      # LONG: long-term share of an option gain; MARKET, SSO = "Market held", "2x fund held"


class LowTax(e.Lots):
    """Sells the lots with the least tax a unit first; with `free` on, lots held over a year or at a loss come before all others."""
    free = False

    def kept(self, lot, day, px):
        return (day - lot[0]).days <= 365 and px * (1 - e.COST) > lot[2]

    def sell(self, a, day, units, px):
        self.lots.get(a, []).sort(key=lambda q: (self.free and self.kept(q, day, px), (px * (1 - e.COST) - q[2]) * (e.LT if (day - q[0]).days > 365 else e.ST))); return super().sell(a, day, units, px)


class Money:
    """Deposits, and the account's value per share so that deposits do not count as gains."""
    def __init__(self, m, first):
        self.m, self.first, self.shares = m, first, 1.0

    def due(self, i):
        d = self.m["d"]; return self.first * RISE ** ((self.m["day"][i] - self.m["day"][0]).days / 365) if self.first and d[i + 1][:7] != d[i][:7] and d[i][5:7] in ("03", "06", "09", "12") else 0.0

    def join(self, x, value):
        self.shares *= (value + x) / value


def inverse(m):
    return [-3 * b + 4 * r - 0.009 * ((y - x).days / 365) for b, r, x, y in zip(m["bench"], m["rf"], [m["day"][0]] + m["day"], m["day"])]


def put_value(s, k, years, vol):
    """Black-Scholes value of a put, no interest."""
    if years <= 0:
        return max(0.0, k - s)
    w = vol * math.sqrt(years); x = math.log(s / k) / w + w / 2; return k * f.ND.cdf(w - x) - s * f.ND.cdf(-x)


def hold(m, k, dep):
    L, px, due, vals, M = e.Lots(), 1.0, 0.0, [e.E], Money(m, dep); L.buy(k, m["day"][0], e.E, 1.0)
    for i in range(1, len(m["d"])):
        y = m["y"][i] * px if k != "lev" else 0.0; due += L.units(k) * y; px = px * (1 + m[k][i]) - y; q = M.due(i) if i < len(m["d"]) - 1 else 0.0; now = due + L.units(k) * px
        if q:
            M.join(q, now); now += q
        vals.append(now / M.shares)
        if i < len(m["d"]) - 1 and m["d"][i + 1][:7] != m["d"][i][:7] and m["d"][i][5:7] in ("03", "06", "09", "12") and due + q:
            L.buy(k, m["day"][i], due * (1 - e.LT) + q, px); due = 0.0
    net = due * (1 - e.LT) + L.sell(k, m["day"][-1], L.units(k), px)[0]; return {"net": net - L.settle(), "mdd": e.drop(vals, m["block"]), "v": vals, "trades": 0}


def book(m, w, kind="claims", low=False, dep=0.0, sleeve=0.3, puts=None, late=0, cash=0.0, size=0.3, under=0.05, margin=False, others=None):
    """B7claims with its two parts, each in its fund or in bills of its own (signals w["s"], w["o"]; B7clp's level w["6"]). kind: claims, hedge, new, patient.
    puts: a fresh282.Chain; short puts on 30% of the account while both parts are in, orders `late` sessions late. cash: that share stays in bills, covers the puts in full
    (they are then not limited to `size`) and takes their gains and losses. size: share of the account the puts cover, or a function of the date; under: how far the strike is under the price.
    margin: the margin model of test 294 (needs puts.vol). others: value of the other parts of a mix at each row, which count as collateral."""
    L, C, d, day, n, M = LowTax() if low else e.Lots(), e.COST, m["d"], m["day"], len(m["d"]), Money(m, dep); px, wash = {"lev": 1.0, "mom": 1.0, "inv": 1.0}, {}
    on, out, at, due, trades, vals, pots, inv = w["s"][0], False, 2, 0.0, 0, [e.E], {"lev": 0.0, "mom": 0.0, "cash": cash * e.E * (1 - C)}, inverse(m) if kind == "hedge" else [0.0] * n; pos, wait, done = None, 0, []
    ban, called, calls, crash, near_call, open_days, sizes, want = 0, False, 0, 0.0, 0, 0, [], [("p", 1 - under, -1)]; whole = lambda i: total() + (others[i] if others else 0.0)
    held = lambda a: L.units(a) * px[a]; owed = lambda: pos["u"] * pos["m"] - pos["got"] if pos else 0.0; total = lambda: sum(map(held, px)) + sum(pots.values()) + due - owed()
    def sell(a, i, units):
        s0 = L.st; got, g = L.sell(a, day[i], units, px[a]); wash[a] = (day[i], g, L.st - s0 <= g / 2); return got
    def buy(a, i, cash):
        e.rebuy(L, a, day[i], cash, px[a], wash.pop(a, None))
    def put_in(i, cash, split):
        for a, x in split.items():
            if x > 0 and (on if a == "lev" else not out):
                buy(a, i, cash * x)
            elif x > 0:
                pots[a] += cash * x * (1 - C)
    def short(i):
        """How far each fund is under B7clp's split if `cash` comes in, as shares of the cash; the plain split when a part is out."""
        z = w["6"][i]
        def f_(cash):
            if kind not in ("new", "patient") or z > 2 or not on or out:
                return {"lev": sleeve, "mom": 1 - sleeve}
            t = held("lev") + held("mom") + cash; need = {a: max(0.0, x * t - held(a)) for a, x in zip(("lev", "mom"), UP[z])}; q = sum(need.values()); return {a: x / q for a, x in need.items()}
        return f_
    def need(i, x, fall=0.0, more=False):
        """What the broker asks at price x of the puts' fund, `fall` = a crash in the S&P 500; without the puts' price, which the account's value already has off."""
        k = 1.5 if more or puts.vol.get(d[i], 0.0) > 0.40 else 1.0; put = pos["u"] * k * max(0.2 * x - max(0.0, x - pos["k"][2]), 0.1 * pos["k"][2]) if pos else 0.0
        return put + min(1, 0.3 * k) * held("mom") * (1 - fall) + min(1, 0.6 * k) * held("lev") * (1 - 2 * fall) + 0.05 * k * sum(pots.values()) + (min(1, 0.45 * k) * others[i] * (1 - 1.5 * fall) if others else 0.0)
    def close(i, cost):
        nonlocal pos
        x = pos["got"] - pos["u"] * cost; L.lt += LONG * x; L.st += (1 - LONG) * x; done.append((pos["d"], d[i], x / pos["u"] / pos["s"])); pos = None
        if cash:
            y = max(0.0, pots["cash"] + x); x -= y - pots["cash"]; pots["cash"] = y
        if x > 0:
            put_in(i, x, {"lev": sleeve, "mom": 1 - sleeve})
        else:
            pay(i, -x)
    def pay(i, x):
        for a in ("lev", "mom"):                                                        # never from the bills that cover the puts
            y = min(x, pots[a]); pots[a] -= y; x -= y
        for a in ("lev", "mom"):
            if x > 1e-9 and L.units(a) > 0:
                x -= L.sell(a, day[i], min(L.units(a), x / px[a] / (1 - C)), px[a])[0]
    L.buy("mom", day[0], (1 - sleeve - cash) * e.E, 1.0)
    if on:
        L.buy("lev", day[0], sleeve * e.E, 1.0)
    else:
        pots["lev"] = sleeve * e.E * (1 - C)
    for i in range(1, n):
        y = m["y"][i] * px["mom"]; due += L.units("mom") * y; px["mom"] = px["mom"] * (1 + m["mom"][i]) - y; px["lev"] *= 1 + m["lev"][i]; px["inv"] *= 1 + inv[i]
        for a in pots:
            pots[a] += pots[a] * m["rf"][i] - e.ST * max(0.0, pots[a] * m["rf"][i])
        if pos:
            q = puts.day.get(d[i], {}).get(pos["k"]); s = puts.spot.get(d[i]); pos["m"] = max(sum(q) / 2 if q else pos["m"], pos["k"][2] - s if s else 0.0)
        if i == n - 1:
            break
        if kind == "hedge" and out and not w["o"][i]:                                   # the signal is over: the inverse fund goes back to bills
            out = False; trades += 1; pots["lev"] += sell("inv", i, L.units("inv")) * (1 - C) if L.units("inv") else 0.0
        if w["s"][i] != on:
            on = w["s"][i]; trades += 1
            if on:
                buy("lev", i, pots["lev"] * (1 - C)); pots["lev"] = 0.0
            else:
                pots["lev"] += sell("lev", i, L.units("lev")) * (1 - C)
        if w["o"][i] != out:
            out = w["o"][i]; trades += 1
            if kind == "hedge":
                x = min(pots["lev"], held("mom") / 3); pots["lev"] -= x; buy("inv", i, x * (1 - C))
            elif out:
                pots["mom"] += sell("mom", i, L.units("mom")) * (1 - C) + due * (1 - e.LT); due = 0.0
            else:
                buy("mom", i, pots["mom"] * (1 - C)); pots["mom"] = 0.0
        if kind == "patient" and on and not out and w["6"][i] <= 2 and w["6"][i] != at:
            at = w["6"][i]; t = held("lev") + held("mom")
            for (a, x), b in zip(zip(("lev", "mom"), UP[at]), ("mom", "lev")):
                u = min((held(a) - x * t) / px[a], sum(q[1] for q in L.lots.get(a, []) if not L.kept(q, day[i], px[a])))
                if u > 1e-9:
                    L.free = True; got = sell(a, i, u); L.free = False; buy(b, i, got); trades += 1; break
        ban = max(0, ban - 1)
        if called:                                                                       # yesterday's margin call: the broker buys the puts back
            called, ban = False, 20
            if pos:
                q = puts.day.get(d[i], {}).get(pos["k"]); close(i, (q[1] if q else 1.1 * pos["m"]) * 1.05 + f.FEE); wait = 0
        if pos:
            left = f.num(pos["k"][1]) - f.num(d[i]); q = puts.day.get(d[i], {}).get(pos["k"])
            if f.num(d[i + 1]) > f.num(pos["k"][1]):
                close(i, max(0.0, pos["k"][2] - puts.spot.get(d[i], pos["k"][2])))
            elif left <= 45 or not on or out:
                wait += 1
                if wait > late and q:
                    close(i, q[1] + f.FEE); wait = 0
        part = size(d[i]) if callable(size) else size
        if puts and not pos and not ban and part and on and not out and d[i] in puts.spot:
            k = puts.legs(d[i], want, puts.near(d[i], 120)); wait += 1
            if k and wait > late and (pots["cash"] > 1 or not cash):
                k = k[0][0]; b, a = puts.day[d[i]][k]; s = puts.spot[d[i]]; u = pots["cash"] / k[2] if cash else part * whole(i) / s; pos = {"k": k, "u": u, "got": u * (b - f.FEE), "m": (a + b) / 2, "d": d[i], "s": s}; wait = 0; trades += 1; sizes.append(part)
                if margin and whole(i) < need(i, s):
                    pos = None; trades -= 1; sizes.pop()
        x = M.due(i)
        if x:
            M.join(x, total())
        if d[i + 1][:7] != d[i][:7] and d[i][5:7] in ("03", "06", "09", "12") and (due or x):
            y = due * (1 - e.LT); due = 0.0
            if kind in ("new", "patient"):
                put_in(i, x + y, short(i)(x + y))
            else:
                if y:
                    L.buy("mom", day[i], y, px["mom"])
                put_in(i, x, short(i)(x))
        if d[i + 1][:4] != d[i][:4]:
            bad = [q for q in L.lots.get("mom", []) if px["mom"] <= 0.95 * q[2]] if low else []
            if bad:                                                                    # swap losing lots into a similar fund
                u, all_ = sum(q[1] for q in bad), L.units("mom"); rest = [q for q in L.lots["mom"] if px["mom"] > 0.95 * q[2]]; L.lots["mom"] = bad; got = L.sell("mom", day[i], u + 1e-9, px["mom"])[0]; L.lots["mom"], L.n["mom"] = rest, all_ - u; L.buy("mom", day[i], got, px["mom"])
            pay(i, L.settle())
        if margin:
            x = puts.spot.get(d[i], pos["s"] if pos else 0.0); loss = 0.4 * held("lev") + 0.2 * held("mom") + (0.3 * others[i] if others else 0.0)
            if pos:
                called = whole(i) < need(i, x); calls += called; loss += pos["u"] * max(0.0, put_value(0.78 * x, pos["k"][2], (f.num(pos["k"][1]) - f.num(d[i])) / 365, 0.8) - pos["m"]); open_days += 1; near_call += whole(i) - loss < need(i, 0.78 * x, 0.2, True)
            crash = max(crash, loss / whole(i))
        vals.append(total() / M.shares)
    vals.append(total() / M.shares)
    if pos:
        q = puts.day.get(d[-1], {}).get(pos["k"]); x = pos["got"] - pos["u"] * (q[1] + f.FEE if q else pos["m"] * (1 + C)); L.lt += LONG * x; L.st += (1 - LONG) * x; pots["lev"] += x
    net = sum(pots.values()) * (1 - C) + due * (1 - e.LT) + sum(L.sell(a, day[-1], L.units(a), px[a])[0] for a in px); return {"net": net - L.settle(), "mdd": e.drop(vals, m["block"]), "v": vals, "trades": trades, "done": done, "calls": calls, "sizes": sizes, "crash": crash, "near": near_call / max(1, open_days)}


def lines(m, w, dep=DEPOSIT):
    out = {MARKET: hold(m, "bench", dep), SSO: hold(m, "lev", dep), CX: book(m, w, dep=dep), LOW: book(m, w, low=True, dep=dep)}; out.update({k: book(m, w, q, True, dep) for k, q in KIND.items()}); return out


_JOB = None


def one(seed):
    full, z, ix, lead, n, piece, edge = _JOB; picked = c.draw(ix, n, random.Random(230000 + seed), piece); sig = v.signals([full["bench"][i] for i in picked], [z[i] for i in picked]); warm = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % c.FIRST for d in full["d"])
    m, w = c.history(full, picked, lead, edge), {k: [q[i - 1] for i in range(warm - 1, n)] for k, q in sig.items()}; return {k: (x["net"], x["mdd"]) for k, x in lines(m, w).items()}


def chances(full, z, n, piece, edge):
    """{strategy: (median, share over 50% down, share ahead of B7claims)}."""
    global _JOB
    ix, lead = c.pool(full); size = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % (c.FIRST + c.YEARS) for d in full["d"]); _JOB = full, z, ix, lead, size, piece, edge
    with multiprocessing.get_context("fork").Pool() as p:
        h = p.map(one, range(n), chunksize=5)
    return {k: (sorted(q[k][0] for q in h)[n // 2], sum(q[k][1] < e.LIMIT for q in h) / n, sum(q[k][0] > q[CX][0] for q in h) / n) for k in h[0]}


def misses(k, H, R):
    """The parts of test 284's pass rule that version k misses. H: histories (1-year, 5-year pieces); R: training, retired."""
    return [t for t, bad in (("money", any(r[k]["net"] <= r[CX]["net"] for r in R)), ("drop", any(r[k]["mdd"] < e.LIMIT for r in R)), ("median", any(h[k][0] <= h[CX][0] for h in H)), ("falls", any(h[k][1] > max(0.20, h[CX][1]) for h in H)), ("no better than LowTax", k != LOW and any(r[k]["net"] <= r[LOW]["net"] for r in R))) if bad]


def cmd_tax(a):
    full = e.load_us(); z = e.claims_state(full["d"], md.fred("ICSA")); sig = v.signals(full["bench"], z); funds = {k: e.fetch(s, y) for k, s, y in (("lev", "SSO", "2006-01-01"), ("mom", "SPMO", "2015-01-01"))}
    ms = e.join(full, e.TRAIN), e.join(full, v.RETIRED), c.real(full, 2017, funds); W = [v.rows(full, m, sig) for m in ms]; R = [lines(m, w) for m, w in zip(ms, W)]; N = [lines(m, w, 0.0) for m, w in zip(ms, W)]; H = [chances(full, z, a.histories, p, x) for p, x in ((252, 0.5), (1260, 0.5), (252, 0.0))]
    V = ["Test 284. After tax: money / worst drop, $10,000 and deposits, 0.15%% a side. %d histories of 20 years: median, share that falls over 50%%, share ahead of B7claims" % a.histories, "", "With deposits | training blocks | retired blocks | real funds %s to %s | 1-year pieces | 5-year pieces | 1-year pieces, no momentum edge | trades a year in training | verdict" % (ms[2]["d"][0], ms[2]["d"][-1])]
    for k in R[0]:
        bad = misses(k, H[:2], R[:2]) if k in (LOW,) + tuple(KIND) else None
        V.append("%s | %s | %s | %.1f | %s" % (k, " | ".join(v.cell(r[k]) for r in R), " | ".join("%s, %.0f%%, %.0f%%" % (c.usd(h[k][0]), 100 * h[k][1], 100 * h[k][2]) for h in H), R[0][k]["trades"] / 40, "" if bad is None else "FAIL: " + ", ".join(bad) if bad else "PASS"))
    V += ["", "One sum, no deposits | training | retired | real funds"] + ["%s | %s" % (k, " | ".join(v.cell(r[k]) for r in N)) for k in N[0]] + ["", "What each tax costs B7claims (one sum) | training | retired | real funds"]
    for t, s, l in (("all taxes", e.ST, e.LT), ("no short-term tax", 0.0, e.LT), ("no long-term and dividend tax", e.ST, 0.0), ("no tax", 0.0, 0.0)):
        V.append("%s | %s" % (t, " | ".join(v.cell(e.taxed(s, l, lambda: book(m, w))) for m, w in zip(ms, W))))
    f.save(a.dest, V)


def cmd_puts(a):
    """Test 286. Test 285's own command: commit d84b5bd."""
    global LONG
    with open(os.path.join(a.dir, "iwm_spot.csv")) as fh:
        spot = {r["date"]: float(r["close"]) for r in csv.DictReader(fh)}
    with open(os.path.join(a.dir, "iwm_quotes.csv")) as fh:
        Q = f.Chain(((r["date"], r["expiry"], r["type"], float(r["strike"]), float(r["bid"]), float(r["ask"])) for r in csv.DictReader(fh) if r["type"] == "p"), spot)
    full = e.load_us(); sig = v.signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA"))); ms = [e.join(full, [b]) for b in ((2008, 2026), (2008, 2017), (2017, 2026))]; W = [v.rows(full, m, sig) for m in ms]
    A, B, CA, CB, late = "IWM beside", "IWM cash", "B7claims 37/63", "50/20/30 without puts", ", one session late"; half = dict(sleeve=0.5, cash=0.3)
    run = lambda m, w: {CX: book(m, w), CA: book(m, w, sleeve=0.37), CB: book(m, w, **half), A: book(m, w, puts=Q), A + late: book(m, w, puts=Q, late=1), B: book(m, w, puts=Q, **half), B + late: book(m, w, puts=Q, late=1, **half)}
    T = {"Taxable": [run(m, w) for m, w in zip(ms, W)], "Tax-free": [e.roth(lambda: run(m, w)) for m, w in zip(ms, W)]}; keep, LONG = LONG, 0.0; S = [run(m, w) for m, w in zip(ms, W)]; LONG = keep; V = ["Test 286. $10,000: money / worst drop, real IWM put quotes on %d days" % len(Q.day)]
    for t, R in T.items():
        V += ["", t + " | " + " | ".join("%s to %s" % (m["d"][0], m["d"][-1]) for m in ms) + " | verdict"]
        for k in R[0]:
            bad = [] if k not in (A, B) else [q for q, x in (("money", any(r[k]["net"] <= r[CX]["net"] for r in R)), ("control", R[0][k]["net"] <= R[0][CA if k == A else CB]["net"]), ("drop", R[0][k]["mdd"] < e.LIMIT), ("late", R[0][k + late]["net"] <= R[0][CX]["net"])) if x]
            V.append("%s | %s | %s" % (k, " | ".join(v.cell(r[k]) for r in R), "" if k not in (A, B) else "FAIL: " + ", ".join(bad) if bad else "PASS"))
    g = [x for _, _, x in T["Taxable"][0][A]["done"]]; f.save(a.dest, V + ["", "All put gains taxed as short-term | " + " | ".join("%s: %s" % (k, ", ".join(v.cell(r[k]) for r in S)) for k in (A, B)), "%d puts, %.0f%% lost, average %+.2f%% of IWM's price, worst %.1f%%" % (len(g), 100 * sum(x < 0 for x in g) / max(1, len(g)), 100 * sum(g) / max(1, len(g)), 100 * min(g, default=0))])

if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True); r = q.add_parser("tax"); r.add_argument("--dest", required=True); r.add_argument("--histories", type=int, default=1000); r.set_defaults(fn=cmd_tax)
    r = q.add_parser("puts"); r.add_argument("--dir", required=True); r.add_argument("--dest", required=True); r.set_defaults(fn=cmd_puts); a = p.parse_args(); a.fn(a)
