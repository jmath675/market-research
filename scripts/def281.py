#!/usr/bin/env python3
"""Test 281: defensive industries instead of bills when jobless claims jump (plan: research/tests/281.md). GitHub job only.

  python3 def281.py run --dest results/def281 [--histories 1000]
"""
import argparse, itertools, multiprocessing, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import compare as c
import engine as e
import marketdata as md
import roundkit as rk

RETIRED = [(y, y + 5) for y in range(1952, 2023, 10)]; FEE, TOP_ST, TOP_LT = 0.002, 0.37, 0.20
INDUSTRIES = "NoDur Durbl Manuf Enrgy Chems BusEq Telcm Utils Shops Hlth Money Other".split(); DEF = ("NoDur", "Utils", "Hlth")
CX, OUT, EARLY, SP_OUT, SP_EARLY = "B7claims", "DefOut", "DefEarly", "S&P 500 instead of bills", "S&P 500 when claims are bad"


def signals(bench, z):
    """After each close: s = sleeve in the 2x fund, o = core in bills (B7claims), b = economy bad whatever the trend."""
    s, o = e.claims_rule(bench, z); return {"s": s, "o": o, "b": [not g for g in e.latch(z, lambda x: x[1] >= 0.07, lambda x: x[0] >= 0.20)]}


def account(m, w, away, refuge):
    """engine.account(m, "mom", 0.7, sleeve=True, core_out=True), with the core in the fund m[refuge] instead of bills while `away` is on."""
    C, d, day, n = e.COST, m["d"], m["day"], len(m["d"]); L, px, want = e.Lots(), {"mom": 1.0, "lev": 1.0, "ref": 1.0}, w["s"]
    on, out, bills, due, trades, vals, wash = want[0], False, 0.0, 0.0, 0, [e.E], {}
    def leave(a, i):
        s0 = L.st; got, g = L.sell(a, day[i], L.units(a), px[a]); wash[a] = (day[i], g, L.st - s0 <= g / 2); return got
    L.buy("mom", day[0], 0.7 * e.E, 1.0)
    if on:
        L.buy("lev", day[0], 0.3 * e.E, 1.0)
    else:
        bills = 0.3 * e.E * (1 - C)
    for i in range(1, n):
        for a, r in (("mom", m["mom"][i]), ("ref", m[refuge][i])):
            y = m["y"][i] * px[a]; due += L.units(a) * y; px[a] = px[a] * (1 + r) - y
        px["lev"] *= 1 + m["lev"][i]; bills += bills * m["rf"][i] - e.ST * max(0.0, bills * m["rf"][i])
        if i < n - 1:
            if want[i] != on:
                on = want[i]; trades += 1
                if on:
                    e.rebuy(L, "lev", day[i], bills * (1 - C), px["lev"], wash.get("lev")); bills = 0.0
                else:
                    bills += leave("lev", i) * (1 - C)
            if away[i] != out:
                out = away[i]; trades += 1; a, b = ("mom", "ref") if out else ("ref", "mom"); cash = leave(a, i) + due * (1 - e.LT); due = 0.0; e.rebuy(L, b, day[i], cash, px[b], wash.get(b))
            if d[i + 1][:7] != d[i][:7] and d[i][5:7] in ("03", "06", "09", "12") and due:
                L.buy("ref" if out else "mom", day[i], due * (1 - e.LT), px["ref" if out else "mom"]); due = 0.0
            if d[i + 1][:4] != d[i][:4]:
                tax = L.settle(); k = min(tax, bills); bills -= k; tax -= k
                for a in ("lev", "ref", "mom"):
                    if tax > 1e-9 and L.units(a) > 0:
                        tax -= L.sell(a, day[i], tax / px[a] / (1 - C), px[a])[0]
        vals.append(bills + due + sum(L.units(a) * px[a] for a in px))
    net = bills * (1 - C) + due * (1 - e.LT) + sum(L.sell(a, day[-1], L.units(a), px[a])[0] for a in px); return {"v": vals, "net": net - L.settle(), "mdd": e.drop(vals, m["block"]), "trades": trades}


def lines(m, w, extra=True):
    out = {CX: e.account(dict(m, want={"sleeve": w["s"], "core_out": w["o"]}), "mom", 0.7, sleeve=True, core_out=True), OUT: account(m, w, w["o"], "def"), EARLY: account(m, w, w["b"], "def")}
    if extra:
        out = dict({c.BASE: e.account(m, "bench")}, **out, **{SP_OUT: account(m, w, w["o"], "bench"), SP_EARLY: account(m, w, w["b"], "bench")})
    return out


def at(full, m, sig):
    """The signals of the close before each row of m."""
    pos = {d: i for i, d in enumerate(full["d"])}; return {k: [q[pos[d] - 1] for d in m["d"]] for k, q in sig.items()}


def basket(full, ind, names):
    """Daily return of equal parts of `names`, less the fee; a day missing in the industry file earns the S&P 500's return."""
    out = [0.0]
    for i, d in enumerate(full["d"][1:], 1):
        r = [ind[k].get(d) for k in names]; out.append(full["bench"][i] if None in r else sum(r) / len(r) - FEE * (full["day"][i] - full["day"][i - 1]).days / 365)
    return out


def spells(full, sig, blocks):
    """[(kind, first date, last date, block set, bills, defensives, S&P 500, momentum fund)] for every spell of o and b."""
    out = []
    for k, name in (("o", OUT), ("b", EARLY)):
        i, q = 1, [False] + sig[k][:-1]                                             # q: in the refuge during that row's return, one session after the signal's trade
        q = [False] + q[:-1]
        while i < len(q):
            if q[i]:
                j = i
                while j + 1 < len(q) and q[j + 1]:
                    j += 1
                g = [1.0] * 4
                for t in range(i, j + 1):
                    g = [x * (1 + full[f][t]) for x, f in zip(g, ("rf", "def", "bench", "mom"))]
                y = int(full["d"][i][:4]); out.append((name, full["d"][i], full["d"][j], next((s for s, bs in blocks.items() if any(a <= y < z for a, z in bs)), "neither")) + tuple(x - 1 for x in g)); i = j
            i += 1
    return out


# ------------------------------------------------------------------ luck and histories
_JOB = None


def pooled(fn, xs, job):
    global _JOB
    _JOB = job
    with multiprocessing.get_context("fork").Pool() as p:
        return p.map(fn, xs, chunksize=4)


def triple(names):
    full, ind, sets = _JOB; b = dict(zip(full["d"], basket(full, ind, names))); g = {OUT: 1.0, EARLY: 1.0}
    for m, w in sets:
        q = dict(m, ref=[b[d] for d in m["d"]]); g[OUT] *= account(q, w, w["o"], "ref")["net"] / e.E; g[EARLY] *= account(q, w, w["b"], "ref")["net"] / e.E
    return names, g


def one(seed):
    full, z, ix, lead, n, warm, piece = _JOB; picked = c.draw(ix, n, random.Random(230000 + seed), piece); sig = signals([full["bench"][i] for i in picked], [z[i] for i in picked])
    m = dict(c.history(full, picked, lead, 0.5), **{"def": [full["def"][i] for i in picked[warm - 1:]]}); return {k: (x["net"], x["mdd"]) for k, x in lines(m, {k: [q[i - 1] for i in range(warm - 1, n)] for k, q in sig.items()}, False).items()}


def histories(full, z, n, piece):
    """{strategy: (median money, share falling over 50%, share ahead of B7claims)}."""
    ix, lead = c.pool(full); size = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % (c.FIRST + c.YEARS) for d in full["d"]); warm = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % c.FIRST for d in full["d"])
    h = pooled(one, range(n), (full, z, ix, lead, size, warm, piece)); return {k: (sorted(q[k][0] for q in h)[n // 2], sum(q[k][1] < e.LIMIT for q in h) / n, sum(q[k][0] > q[CX][0] for q in h) / n) for k in h[0]}


# ------------------------------------------------------------------ run
cell = lambda x: "%s / %.1f%%" % (c.usd(x["net"]), 100 * x["mdd"])
pct = lambda x: "%+.1f%%" % (100 * x)


def table(title, cols):
    return ["", title + " | " + " | ".join(cols)] + ["%s | " % k + " | ".join(cell(x[k]) for x in cols.values()) for k in next(iter(cols.values()))]


def verdict(k, sets, hist, luck):
    """The reasons for a fail (none = PASS)."""
    bad = ["less money or too deep a drop on the %s blocks" % s for s, x in sets.items() if x[k]["net"] <= x[CX]["net"] or x[k]["mdd"] < e.LIMIT]
    return bad + ["histories of %d sessions" % p for p, h in hist.items() if h[k][0] <= h[CX][0] or h[k][1] > h[CX][1] + 0.05] + (["luck"] if luck < 0.9 else [])


def study(full, ind, z, n, funds):
    full = dict(full, **{"def": basket(full, ind, DEF)}); sig = signals(full["bench"], z); blocks = {"training": e.TRAIN, "retired": RETIRED}; ms = {k: e.join(full, b) for k, b in blocks.items()}; ws = {k: at(full, m, sig) for k, m in ms.items()}
    sets = {k: lines(ms[k], ws[k]) for k in ms}; V = ["Test 281. $10,000: money / worst drop, 0.15%% a side, tax %.0f%% and %.0f%%. Data to %s." % (100 * e.ST, 100 * e.LT, full["d"][-1])]
    V += table("After tax", sets) + table("Roth", {k: e.roth(lambda: lines(ms[k], ws[k])) for k in ms})
    if funds:
        d = {k: e.fund_returns(funds[k], full["d"], max(x for x in full["d"] if x < "2007-01-01")) for k in ("XLP", "XLU", "XLV")}; f = dict(full, **{"def": [sum(x) / 3 for x in zip(*d.values())]}); cols = {}
        for y, names in ((2007, {"lev": "SSO"}), (2016, {"lev": "SSO", "mom": "SPMO"})):
            m = c.real(f, y, {k: funds[s] for k, s in names.items()}); cols["%s, %s to %s" % (" and ".join(names.values()), m["d"][0], m["d"][-1])] = m
        V += table("Real XLP, XLU, XLV, after tax", {k: lines(m, at(full, m, sig)) for k, m in cols.items()}) + table("Real XLP, XLU, XLV, Roth", {k: e.roth(lambda: lines(m, at(full, m, sig))) for k, m in cols.items()})
    V += ["", "Spells out of the momentum fund | from | to | blocks | bills | defensives | S&P 500 | momentum fund"] + [" | ".join(x[:4] + tuple(map(pct, x[4:]))) for x in spells(full, sig, blocks)]
    g = dict(pooled(triple, list(itertools.combinations(INDUSTRIES, 3)), (full, ind, [(ms[k], ws[k]) for k in ms]))); mine = {k: sum(x[k] < g[DEF][k] for x in g.values()) / (len(g) - 1) for k in (OUT, EARLY)}; V.append("")
    for k in mine:
        top = sorted(g, key=lambda t: -g[t][k]); base = sets["training"][CX]["net"] * sets["retired"][CX]["net"] / e.E ** 2
        V.append("Luck, %s: the defensives beat %.0f%% of the other groups of three; %.0f%% of all groups beat B7claims; best: %s" % (k, 100 * mine[k], 100 * sum(x[k] > base for x in g.values()) / len(g), ", ".join("+".join(t) for t in top[:3])))
    hist = {p: histories(full, z, n, p) for p in (252, 1260)}
    for p, h in hist.items():
        V += ["", "%d histories, pieces of %d sessions | median | falls over 50%% | ahead of B7claims" % (n, p)] + ["%s | %s | %.1f%% | %.0f%%" % (k, c.usd(x[0]), 100 * x[1], 100 * x[2]) for k, x in h.items()]
    V.append("")
    for k in (OUT, EARLY):
        bad = verdict(k, sets, hist, mine[k]); V.append("%s: %s" % (k, "FAIL: " + "; ".join(bad) if bad else "PASS"))
    return V


def cmd_run(a):
    full = e.load_us(); icsa = md.fred("ICSA"); ind = dict(zip(INDUSTRIES, e.french("12_Industry_Portfolios_Daily", *INDUSTRIES)))
    if not icsa or icsa[0][0] > "1967-02-01":
        raise SystemExit("jobless claims are missing")
    funds = {s: e.fetch(s, "1998-01-01") for s in ("XLP", "XLU", "XLV", "SSO", "SPMO")}
    V = e.taxed(TOP_ST, TOP_LT, lambda: study(full, ind, e.claims_state(full["d"], icsa), a.histories, funds)); gone = sum(d not in ind["NoDur"] for d in full["d"]); V.append("Sessions missing in the industry file: %d" % gone)
    os.makedirs(a.dest, exist_ok=True); rk.write(a.dest, "verdict.txt", "\n".join(V) + "\n"); print("\n".join(V))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True); r = q.add_parser("run"); r.add_argument("--dest", required=True); r.add_argument("--histories", type=int, default=1000); r.set_defaults(fn=cmd_run); a = p.parse_args(); a.fn(a)
