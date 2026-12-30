#!/usr/bin/env python3
"""Tests 278 to 280: B7co, B7cl and B7clp against B7claims (plans: research/tests/278.md to 280.md). GitHub job only.

  python3 levels278.py levels  --dest results/levels279 [--histories 1000]
  python3 levels278.py options --quotes /tmp/quotes.csv --spot /tmp/spot.csv --dest results/options278
  python3 levels278.py curves  --quotes /tmp/quotes.csv --spot /tmp/spot.csv --dest results/curves278      # the last 10 and 5 years, for a chart
"""
import argparse, csv, datetime as dt, math, multiprocessing, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import compare as c
import engine as e
import marketdata as md
import roundkit as rk

e.ST, e.LT = 0.37, 0.20                                                             # top federal rates, not anyone's own

RETIRED = [(y, y + 5) for y in range(1952, 2023, 10)]; RARE = 0.20; CX, SSO, RESET, CL, CLP = "B7claims", "SSO held", "B7claims, split reset", "B7cl", "B7clp"
# target shares (SSO, SPMO), the rest in bills
T3, T4, T6 = [(.3, .7), (0, .7), (0, 0)], [(.5, .5), (.3, .7), (0, .7), (0, 0)], [(.7, .3), (.5, .5), (.3, .7), (0, .5), (0, .3), (0, 0)]
NAMES = {CL: ["Strong", "Normal", "Wild", "Recession"], CLP: ["Boom", "High", "Med", "Volatile", "Low", "Recession"]}
SHORT, MEDIUM = dict(days=45, lo=30, hi=60, left=15), dict(days=120, lo=90, hi=180, left=45); FEE, WIDE, LONG = 0.0065, 0.10, 0.6
num = lambda d: dt.date.fromisoformat(d).toordinal()


# ------------------------------------------------------------------ levels after each close of an unbroken series
def signals(r, z):
    """{"s", "o": B7claims' signals, "3", "4", "6": level numbers}."""
    s, o = e.claims_rule(r, z); good = e.latch(z, lambda x: x[1] >= 0.07, lambda x: x[0] >= 0.20); lv, pre, gap, vol = e.levels(r), 0.0, [], []
    for i, x in enumerate(lv):
        pre += x - (lv[i - 200] if i >= 200 else 0.0); gap.append(x / (pre / min(200, i + 1)) - 1); q = r[max(0, i - 19):i + 1]; m = sum(q) / len(q); vol.append(math.sqrt(sum((y - m) ** 2 for y in q) / max(1, len(q) - 1) * 252))
    up = e.latch(gap, lambda g: g > 0.02, lambda g: g < -0.02); wild, rough, still = e.latch(vol, lambda v: v > 0.40, lambda v: v < 0.30), e.latch(vol, lambda v: v > 0.25, lambda v: v < 0.20), e.latch(vol, lambda v: v < 0.12, lambda v: v > 0.16); a, b, k = [], [], []
    for g, u, w, h, t in zip(good, up, wild, rough, still):
        rec, high = not g and not u, g and u and not h; k.append(2 if rec else 1 if w else 0); a.append(3 if rec else 2 if w else 0 if high else 1); b.append(5 if rec else (3 if u else 4) if w else (0 if t else 1) if high else 2)
    return {"s": s, "o": o, "3": k, "4": a, "6": b}


# ------------------------------------------------------------------ option quotes
class Quotes:
    """Usable call quotes by day: {date: {(expiry, strike): (bid, ask)}}."""
    def __init__(self, rows, spot):
        self.spot, self.day = spot, {}
        for d, x, k, b, a in rows:
            if d in spot and 0 <= b <= a and a > 0 and 0.97 * max(0.0, spot[d] - k) <= (a + b) / 2 <= spot[d]:
                self.day.setdefault(d, {})[x, k] = (b, a)

    def tight(self, q):
        return q[0] > 0 and (q[1] - q[0]) / (q[1] + q[0]) <= WIDE

    def pick(self, d, r):
        if d not in self.spot:
            return None
        n = num(d); xs = [k for k, q in self.day.get(d, {}).items() if r["lo"] <= num(k[0]) - n <= r["hi"] and self.tight(q)]
        if not xs:
            return None
        x = min({k[0] for k in xs}, key=lambda x: (abs(num(x) - n - r["days"]), x)); return min((k for k in xs if k[0] == x), key=lambda k: (abs(k[1] - self.spot[d]), k[1]))


# ------------------------------------------------------------------ account
def book(m, level, target, Q=None, rule=None, part=0.0, late=0):
    """Goes to target[level] when the level changes and drifts in between; taxes as in engine.account. With options: `part` of the account in calls while
    the level is 0, out of the SPMO share. late: option orders wait that many sessions."""
    L, C, d, day, n = e.Lots(), e.COST, m["d"], m["day"], len(m["d"]); px = {"lev": 1.0, "mom": 1.0}; at, bills, due, trades, wash, vals, pos, done, wait = level[0], 0.0, 0.0, 0, {}, [e.E], None, [], 0
    held = lambda a: L.units(a) * px[a]
    def mark(i):
        q = Q.day.get(d[i], {}).get(pos["c"])
        if q:
            pos["m"] = sum(q) / 2
        return max(pos["m"], Q.spot[d[i]] - pos["c"][1] if d[i] in Q.spot else 0.0)
    opt = lambda i: pos["u"] * mark(i) if pos else 0.0; total = lambda i: held("lev") + held("mom") + bills + due + opt(i)
    def sell(a, i, cash):
        """Sell for about `cash`; returns what came in."""
        s0 = L.st; got, g = L.sell(a, day[i], min(L.units(a), cash / px[a]), px[a]); wash[a] = (day[i], g, L.st - s0 <= g / 2); return got
    def buy(a, i, cash):
        e.rebuy(L, a, day[i], cash, px[a], wash.pop(a, None))
    def move(i, t, cash=0.0):
        """To the target shares of the money outside options (t: that money)."""
        nonlocal bills
        lev, mom = target[at]; aim = {"lev": lev * t, "mom": mom * t}; goal = t - sum(aim.values()); goal = 0.0 if goal < 1e-9 * t else goal
        if bills > goal:
            cash += (bills - goal) * (1 - C); bills = goal
        for a in aim:
            if held(a) > aim[a]:
                cash += sell(a, i, held(a) - aim[a])
        need = {a: max(0.0, aim[a] - held(a)) for a in aim}; low = max(0.0, goal - bills); q = low + sum(need.values())
        if q <= 0:
            bills += cash; return
        bills += cash * low / q * (1 - C)
        for a, x in need.items():
            if x > 0:
                buy(a, i, cash * x / q)
    def shut(i, force=False):
        """Sell the calls; False when no usable quote is there and it is not forced."""
        nonlocal pos, bills
        q = Q.day.get(d[i], {}).get(pos["c"]); price = q[0] - FEE if q and Q.tight(q) else mark(i) * (1 - C) if force else None
        if price is None:
            return False
        x = max(0.0, pos["u"] * price); g = x - pos["basis"]; L.lt += LONG * g; L.st += (1 - LONG) * g; bills += x; done.append((d[pos["i"]], d[i], pos["c"], x / pos["paid"] - 1)); pos = None; return True
    def open_(i):
        """`part` of the account in calls, from idle cash first, then from SPMO; spare cash goes back to SPMO."""
        nonlocal pos, bills, trades
        k = Q.pick(d[i], rule); want = part * total(i)
        if k:
            if bills < want:
                bills += sell("mom", i, want - bills)
            x = min(want, bills); b, a = Q.day[d[i]][k]; pos = {"c": k, "u": x / (a + FEE), "basis": x, "paid": x, "m": (a + b) / 2, "i": i}; bills -= x; trades += 1
        if bills > 1e-9 and k:
            buy("mom", i, bills); bills = 0.0
    move(0, e.E, e.E); wash.clear()
    if Q and at == 0:
        open_(0)
    for i in range(1, n):
        y = m["y"][i] * px["mom"]; due += L.units("mom") * y; px["mom"] = px["mom"] * (1 + m["mom"][i]) - y; px["lev"] *= 1 + m["lev"][i]; bills += bills * m["rf"][i] - e.ST * max(0.0, bills * m["rf"][i])
        if i == n - 1:
            break
        if pos:
            if num(d[i + 1]) > num(pos["c"][0]):
                shut(i, True)
            elif level[i] or num(pos["c"][0]) - num(d[i]) <= rule["left"]:
                wait += 1
                if wait > late and shut(i, False):
                    wait = 0
        if level[i] != at:
            at = level[i]; trades += 1; wait = 0 if not pos else wait; move(i, total(i) - due - opt(i))
        if Q and not pos and at == 0:
            wait += 1
            if wait > late:
                open_(i); wait = 0 if pos else wait
        if d[i + 1][:7] != d[i][:7] and d[i][5:7] in ("03", "06", "09", "12") and due:
            L.buy("mom", day[i], due * (1 - e.LT), px["mom"]); due = 0.0
        if d[i + 1][:4] != d[i][:4]:
            if pos:
                x = opt(i); g = x - pos["basis"]; L.lt += LONG * g; L.st += (1 - LONG) * g; pos["basis"] = x
            tax = L.settle(); x = min(tax, bills); bills -= x; tax -= x
            for a in ("lev", "mom"):
                if tax > 1e-9 and L.units(a) > 0:
                    tax -= L.sell(a, day[i], min(L.units(a), tax / px[a] / (1 - C)), px[a])[0]
        vals.append(total(i))
    vals.append(total(n - 1))
    if pos:
        shut(n - 1, True)
    net = bills * (1 - C) + due * (1 - e.LT) + sum(L.sell(a, day[-1], L.units(a), px[a])[0] for a in px); return {"v": vals, "net": net - L.settle(), "mdd": e.drop(vals, m["block"]), "trades": trades, "done": done}


def cx(m, w):
    return e.account(dict(m, want={"sleeve": w["s"], "core_out": w["o"]}), "mom", 0.7, sleeve=True, core_out=True)


def lines(m, w):
    return {c.BASE: e.account(m, "bench"), SSO: e.account(m, "lev"), CX: cx(m, w), RESET: book(m, w["3"], T3), CL: book(m, w["4"], T4), CLP: book(m, w["6"], T6)}


both = lambda f: {"Roth": e.roth(f), "Taxable": f()}


def rows(full, m, sig):
    at = {d: i for i, d in enumerate(full["d"])}; ix = [at[d] for d in m["d"]]; return {k: [q[i - 1] for i in ix] for k, q in sig.items()}


# ------------------------------------------------------------------ histories
_JOB = None


def one(seed):
    full, z, ix, lead, n, piece, edge = _JOB; picked = c.draw(ix, n, random.Random(230000 + seed), piece); sig = signals([full["bench"][i] for i in picked], [z[i] for i in picked]); warm = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % c.FIRST for d in full["d"])
    m, w = c.history(full, picked, lead, edge), {k: [q[i - 1] for i in range(warm - 1, n)] for k, q in sig.items()}; return {t: {k: (x["net"], x["mdd"]) for k, x in r.items()} for t, r in both(lambda: lines(m, w)).items()}


def chances(full, z, n, piece, edge):
    """{account: {strategy: (median, share over 50% down, share ahead of B7claims)}}."""
    global _JOB
    ix, lead = c.pool(full); size = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % (c.FIRST + c.YEARS) for d in full["d"]); _JOB = full, z, ix, lead, size, piece, edge
    with multiprocessing.get_context("fork").Pool() as p:
        h = p.map(one, range(n), chunksize=5)
    return {t: {k: (sorted(q[t][k][0] for q in h)[n // 2], sum(q[t][k][1] < e.LIMIT for q in h) / n, sum(q[t][k][0] > q[t][CX][0] for q in h) / n) for k in r} for t, r in h[0].items()}


def misses(k, hist, sets):
    """Which parts of the pass rule of tests 279 and 280 version k misses."""
    return [t for t, bad in (("money", any(x[k]["net"] <= x[CX]["net"] for x in sets)), ("drop", any(x[k]["mdd"] < e.LIMIT for x in sets)), ("median", any(h[k][0] <= h[CX][0] for h in hist)), ("falls", any(h[k][1] > max(RARE, h[CX][1]) for h in hist))) if bad]


cell = lambda x: "%s / %.1f%%" % (c.usd(x["net"]), 100 * x["mdd"])


def cmd_levels(a):
    full = e.load_us(); z = e.claims_state(full["d"], md.fred("ICSA")); sig = signals(full["bench"], z); funds = {k: e.fetch(s, y) for k, s, y in (("lev", "SSO", "2006-01-01"), ("mom", "SPMO", "2015-01-01"))}
    ms = e.join(full, e.TRAIN), e.join(full, RETIRED), c.real(full, 2016, funds); W = [rows(full, m, sig) for m in ms]; R = [both(lambda: lines(m, w)) for m, w in zip(ms, W)]; H = [chances(full, z, a.histories, p, x) for p, x in ((252, 0.5), (1260, 0.5), (252, 0.0))]
    V = ["Tests 279 and 280. $10,000: money / worst drop, 0.15%% a side. %d histories of 20 years: median, share that falls over 50%%, share ahead of B7claims" % a.histories]
    for t in ("Roth", "Taxable"):
        V += ["", "%s | training blocks | retired blocks | real funds %s to %s | 1-year pieces | 5-year pieces | 1-year pieces, no momentum edge | verdict" % (t, ms[2]["d"][0], ms[2]["d"][-1])]
        for k in R[0][t]:
            bad = misses(k, [h[t] for h in H[:2]], [r[t] for r in R[:2]]) if k in NAMES else None
            V.append("%s | %s | %s | %s" % (k, " | ".join(cell(r[t][k]) for r in R), " | ".join("%s, %.0f%%, %.0f%%" % (c.usd(h[t][k][0]), 100 * h[t][k][1], 100 * h[t][k][2]) for h in H), "" if bad is None else "FAIL: " + ", ".join(bad) if bad else "PASS"))
    V.append("")
    for k, q in ((CL, "4"), (CLP, "6")):
        V.append("%s: %s; trades a year in training %.1f (B7claims %.1f); level at the %s close: %s" % (k, ", ".join("%s %.0f%%" % (s, 100 * W[0][q].count(j) / len(W[0][q])) for j, s in enumerate(NAMES[k])), R[0]["Roth"][k]["trades"] / 40, R[0]["Roth"][CX]["trades"] / 40, full["d"][-1], NAMES[k][sig[q][-1]]))
    V += ["", "Blocks one by one, taxable | " + " | ".join(R[0]["Taxable"])]
    for b in sorted(e.TRAIN + RETIRED):
        m = e.join(full, [b]); V.append("%d-%d%s | " % (b[0], b[1] - 1, "" if b in e.TRAIN else " (retired)") + " | ".join("%s / %.0f%%" % (c.usd(x["net"]), 100 * x["mdd"]) for x in lines(m, rows(full, m, sig)).values()))
    os.makedirs(a.dest, exist_ok=True); rk.write(a.dest, "verdict.txt", "\n".join(V) + "\n"); print("\n".join(V))


VERSIONS = {"B7co %s %d%%" % (n, 100 * x): (r, x) for n, r in (("short", SHORT), ("medium", MEDIUM)) for x in (0.01, 0.03)}


def load(a):
    with open(a.spot) as fh:
        spot = {r["date"]: float(r["close"]) for r in csv.DictReader(fh)}
    with open(a.quotes) as fh:
        return Quotes(((r["date"], r["expiry"], float(r["strike"]), float(r["bid"]), float(r["ask"])) for r in csv.DictReader(fh)), spot)


def window(m, start, end="9999"):
    """The rows of market m from the last session on or before `start` to `end`."""
    a = max(i for i, d in enumerate(m["d"]) if d <= start); z = sum(d <= end for d in m["d"]); return {k: {x: y[a:z] for x, y in v.items()} if k == "want" else v[a:z] for k, v in m.items()}


def cmd_curves(a):
    """Weekly values of $10,000 with real funds, started 10 and 5 years before the last session. B7co stops where the option quotes do."""
    Q = load(a); full = e.load_us(); sig = signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA"))); funds = {k: e.fetch(s, y) for k, s, y in (("lev", "SSO", "2006-01-01"), ("mom", "SPMO", "2015-01-01"))}; m = c.real(full, 2016, funds); last, stop = m["d"][-1], max(Q.day); L, V = ["years,account,strategy,date,value"], []
    for years in (10, 5):
        x = window(m, "%d%s" % (int(last[:4]) - years, last[4:])); y = window(x, x["d"][0], stop); w, v = rows(full, x, sig), rows(full, y, sig)
        def run():
            out = {k: (x, r) for k, r in lines(x, w).items() if k != RESET}; out.update({k: (y, book(y, v["3"], T3, Q, r, p)) for k, (r, p) in VERSIONS.items()}); return out
        for t, R in both(run).items():
            for k, (q, r) in R.items():
                n = len(q["d"]); V.append("%d years, %s | %s | %s to %s | %s" % (years, t, k, q["d"][0], q["d"][-1], cell(r))); L += ["%d,%s,%s,%s,%.0f" % (years, t, k, q["d"][i], r["v"][i]) for i in range(n) if k not in (c.BASE, SSO) and (i % 5 == 0 or i == n - 1)]      # no index or single-fund levels in a public file
    os.makedirs(a.dest, exist_ok=True); rk.write(a.dest, "curves.csv", "\n".join(L) + "\n"); rk.write(a.dest, "verdict.txt", "\n".join(V) + "\n"); print("\n".join(V))


def cmd_options(a):
    Q = load(a)
    full = e.load_us(); sig = signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA"))); ms = [e.join(full, [b]) for b in ((2008, 2026), (2008, 2017), (2017, 2026))]; W = [rows(full, m, sig) for m in ms]
    def run(m, w, late=0):
        out = {} if late else {c.BASE: e.account(m, "bench"), SSO: e.account(m, "lev"), CX: cx(m, w), RESET: book(m, w["3"], T3), "Same, 40% SSO": book(m, w["3"], [(.4, .6)] + T3[1:])}; out.update({k: book(m, w["3"], T3, Q, r, x, late) for k, (r, x) in VERSIONS.items()}); return out
    R, S = [both(lambda: run(m, w)) for m, w in zip(ms, W)], both(lambda: run(ms[0], W[0], 1)); V = ["Test 278. $10,000: money / worst drop, real SPY call quotes on %d days" % len(Q.day)]
    for t in ("Roth", "Taxable"):
        V += ["", t + " | " + " | ".join("%s to %s" % (m["d"][0], m["d"][-1]) for m in ms) + " | options one session later | option positions, share that lost, average gain on the premium | verdict"]
        for k in R[0][t]:
            x = [r[t][k] for r in R]; g = [q[3] for q in x[0].get("done", [])]; o = k in VERSIONS; ok = o and all(p["net"] > r[t][CX]["net"] for p, r in zip(x, R)) and x[0]["mdd"] >= e.LIMIT and S[t][k]["net"] > R[0][t][CX]["net"]
            V.append("%s | %s | %s | %s | %s" % (k, " | ".join(map(cell, x)), cell(S[t][k]) if o else "", "%d, %.0f%%, %+.1f%%" % (len(g), 100 * sum(q < 0 for q in g) / len(g), 100 * sum(g) / len(g)) if g else "", ("PASS" if ok else "FAIL") if o else ""))
    os.makedirs(a.dest, exist_ok=True); rk.write(a.dest, "verdict.txt", "\n".join(V) + "\n"); print("\n".join(V))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True); r = q.add_parser("levels"); r.add_argument("--dest", required=True); r.add_argument("--histories", type=int, default=1000); r.set_defaults(fn=cmd_levels)
    for name, fn in (("options", cmd_options), ("curves", cmd_curves)):
        r = q.add_parser(name); r.set_defaults(fn=fn)
        for k in ("--quotes", "--spot", "--dest"):
            r.add_argument(k, required=True)
    a = p.parse_args(); a.fn(a)
