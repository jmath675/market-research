#!/usr/bin/env python3
"""Tests 293 to 296: mixes of paper strategies, IWM puts with margin calls, safer and riskier puts, size by calm (plans: research/tests/293.md to 296.md). GitHub job only.

  python3 mixes293.py mixes --dest results/mixes293
  python3 mixes293.py margin --dir /tmp/q --dest results/margin294          # iwm_quotes.csv, iwm_spot.csv
  python3 mixes293.py confidence --dir /tmp/q --dest results/confidence295  # the same for spy and qqq too
  python3 mixes293.py calm --dir /tmp/q --dest results/calm296
"""
import argparse, csv, math, multiprocessing, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import compare as c
import engine as e
import fresh282 as f
import levels278 as v
import marketdata as md
import taxed284 as t

CX, CL, CLP, B7, A6, T3, BILLS = "B7claims", "B7cl", "B7clp", "B7", "A6", "Turbo3", "Bills"
MIX = {"Thirds": {CX: 1 / 3, CL: 1 / 3, CLP: 1 / 3}, "30/30/30/10": {CX: .3, CL: .3, CLP: .3, BILLS: .1}, "Half cl": {CX: .5, CL: .5}, "Half clp": {CX: .5, CLP: .5}, "Old mix": {CX: .5, B7: .25, A6: .25}}
FREE = {"Thirds with Turbo3": {CX: 1 / 3, CLP: 1 / 3, T3: 1 / 3}, "Quarter Turbo3": {CX: .75, T3: .25}, "Half and quarters": {CX: .5, CLP: .25, T3: .25}}


# ------------------------------------------------------------------ test 293
def bills(m):
    x, v_ = e.E * (1 - e.COST), []
    for i, r in enumerate(m["rf"]):
        x += (x * r - e.ST * max(0.0, x * r)) if i else 0.0; v_.append(x)
    return {"v": v_, "net": x * (1 - e.COST)}


def parts(m, w, free):
    """Every single strategy on market m with signals w (levels278.signals)."""
    out = {CX: v.cx(m, w), CL: e.level_account(m, w["4"], e.CL), CLP: e.level_account(m, w["6"], e.CLP), B7: e.account(m, "mom", 0.7, sleeve=True), A6: e.account(m, "mom", 0.9, bills_target=0.1), BILLS: bills(m)}
    if free:
        out[T3] = e.stop_account(dict(m, want=dict(m["want"], sleeve=w["s"], stop=w["o"])))
    return out


def blend(m, P, mix):
    vals = [sum(x) for x in zip(*([q * y for y in P[k]["v"]] for k, q in mix.items()))]; return {"net": sum(q * P[k]["net"] for k, q in mix.items()), "v": vals, "mdd": e.drop(vals, m["block"])}


def lines(m, w, free):
    P = parts(m, w, free); return {CX: P[CX], **{k: blend(m, P, x) for k, x in {**MIX, **(FREE if free else {})}.items()}}


both = lambda m, w: {"Taxed": lines(m, w, False), "Tax-free": e.roth(lambda: lines(m, w, True))}
_JOB = None


def one(seed):
    full, z, ix, lead, n, piece, edge = _JOB; picked = c.draw(ix, n, random.Random(230000 + seed), piece); sig = v.signals([full["bench"][i] for i in picked], [z[i] for i in picked]); warm = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % c.FIRST for d in full["d"])
    m, w = c.history(full, picked, lead, edge), {k: [q[i - 1] for i in range(warm - 1, n)] for k, q in sig.items()}; return {a: {k: (x["net"], x["mdd"]) for k, x in r.items()} for a, r in both(m, w).items()}


def chances(full, z, n, piece, edge):
    global _JOB
    ix, lead = c.pool(full); size = sum("%d-01-01" % (c.FIRST - 1) <= d < "%d-01-01" % (c.FIRST + c.YEARS) for d in full["d"]); _JOB = full, z, ix, lead, size, piece, edge
    with multiprocessing.get_context("fork").Pool() as p:
        h = p.map(one, range(n), chunksize=5)
    return {a: {k: (sorted(q[a][k][0] for q in h)[n // 2], sum(q[a][k][1] < e.LIMIT for q in h) / n, sum(q[a][k][0] > q[a][CX][0] for q in h) / n) for k in r} for a, r in h[0].items()}


def cmd_mixes(a):
    claims = md.fred("ICSA"); full = e.load_us(); z = e.claims_state(full["d"], claims); sig = v.signals(full["bench"], z); funds = {k: e.fetch(s, y) for k, s, y in (("lev", "SSO", "2006-01-01"), ("mom", "SPMO", "2015-01-01"), ("up", "UPRO", "2009-01-01"))}
    ms = e.join(full, e.TRAIN), e.join(full, v.RETIRED), c.real(full, 2016, funds); R = [both(m, v.rows(full, m, sig)) for m in ms]; H = [chances(full, z, a.histories, p, x) for p, x in ((252, 0.5), (1260, 0.5), (252, 0.0))]; O = []
    for g, block in [(full, (1927, 1947))] + [(e.load_region(r), (e.REGION_FROM, 2100)) for r in e.REGIONS]:
        s = v.signals(g["bench"], e.claims_state(g["d"], claims)); m = e.join(g, [block]); O.append(e.roth(lambda: lines(m, v.rows(g, m, s), True)))
    V = ["Test 293. $10,000: money / worst drop. %d histories of 20 years: median, share that falls over 50%%, share ahead of B7claims" % a.histories]
    for x in R[0]:
        V += ["", "%s | training blocks | retired blocks | real funds %s to %s | 1-year pieces | 5-year pieces | 1-year pieces, no momentum edge%s | verdict" % (x, ms[2]["d"][0], ms[2]["d"][-1], " | other markets won, average" if x == "Tax-free" else "")]
        for k in R[0][x]:
            bad = [] if k == CX else [q for q in t.misses(t.LOW, [{t.CX: h[x][CX], t.LOW: h[x][k]} for h in H[:2]], [{t.CX: r[x][CX], t.LOW: r[x][k]} for r in R[:2]])]; q = [o[k]["net"] / o[CX]["net"] for o in O]
            V.append("%s | %s | %s%s | %s" % (k, " | ".join(v.cell(r[x][k]) for r in R), " | ".join("%s, %.0f%%, %.0f%%" % (c.usd(h[x][k][0]), 100 * h[x][k][1], 100 * h[x][k][2]) for h in H), " | %d of 4, %+.0f%%" % (sum(y > 1 for y in q), 100 * (math.prod(q) ** 0.25 - 1)) if x == "Tax-free" else "", "" if k == CX else "FAIL: " + ", ".join(bad) if bad else "PASS"))
    f.save(a.dest, V)


# ------------------------------------------------------------------ quotes
def vol20(spot):
    """{date: volatility a year of the last 20 sessions}."""
    d = sorted(spot); r = [spot[b] / spot[a] - 1 for a, b in zip(d, d[1:])]; out = {}
    for i in range(20, len(d)):
        x = r[i - 20:i]; m = sum(x) / 20; out[d[i]] = math.sqrt(sum((y - m) ** 2 for y in x) / 19 * 252)
    return out


def load(folder, fund, kinds="p"):
    with open(os.path.join(folder, fund + "_spot.csv")) as fh:
        spot = {r["date"]: float(r["close"]) for r in csv.DictReader(fh)}
    with open(os.path.join(folder, fund + "_quotes.csv")) as fh:
        Q = f.Chain(((r["date"], r["expiry"], r["type"], float(r["strike"]), float(r["bid"]), float(r["ask"])) for r in csv.DictReader(fh) if r["type"] in kinds), spot)
    Q.vol = vol20(spot); return Q


# ------------------------------------------------------------------ test 294
SIZES, UNDER = (0.3, 0.6, 1.0, 1.5), (0.05, 0.10)


def cmd_margin(a):
    Q = load(a.dir, "iwm"); t.LONG = 0.0; full = e.load_us(); sig = v.signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA"))); ms = [e.join(full, [b]) for b in ((2008, 2026), (2008, 2017), (2017, 2026))]; W = [v.rows(full, m, sig) for m in ms]
    name = lambda s, u: "puts on %.0f%%, %.0f%% under" % (100 * s, 100 * u); ctl = lambda s, u: 0.3 + 0.07 * s / 0.3 * (1 if u == 0.05 else 0.5); show = lambda x: "%s / %.1f%%" % (c.usd(x["net"]), 100 * x["mdd"])
    def run(m, w):
        return {CX: t.book(m, w, puts=Q, margin=True, size=1e-9), **{name(s, u): t.book(m, w, puts=Q, margin=True, size=s, under=u) for s in SIZES for u in UNDER}}
    V = ["Test 294. $10,000: money / worst drop, IWM put quotes on %d days, put gains taxed as short-term" % len(Q.day)]
    for x in ("Taxed", "Tax-free"):
        do = (lambda g: g()) if x == "Taxed" else e.roth; R = [do(lambda: run(m, w)) for m, w in zip(ms, W)]; V += ["", x + " | " + " | ".join("%s to %s" % (m["d"][0], m["d"][-1]) for m in ms) + " | more 2x fund instead | one session late | puts, won, average | margin calls | worst day in a crash | sessions with a call in a crash | verdict"]
        for k in R[0]:
            if k == CX:
                V.append("%s | %s | | | | | %.0f%% | |" % (k, " | ".join(show(r[k]) for r in R), 100 * R[0][k]["crash"])); continue
            s, u = next((s, u) for s in SIZES for u in UNDER if name(s, u) == k); C_, late = (do(lambda: t.book(ms[0], W[0], **q)) for q in (dict(sleeve=ctl(s, u)), dict(puts=Q, margin=True, size=s, under=u, late=1))); y = R[0][k]; g = [q for _, _, q in y["done"]]
            bad = [q for q, z in (("money", any(r[k]["net"] <= r[CX]["net"] for r in R)), ("control", y["net"] <= C_["net"]), ("drop", y["mdd"] < e.LIMIT), ("late", late["net"] <= R[0][CX]["net"])) if z]
            V.append("%s | %s | %s | %s | %d, %.0f%%, %+.2f%% | %d | %.0f%% | %.0f%% | %s" % (k, " | ".join(show(r[k]) for r in R), show(C_), show(late), len(g), 100 * sum(q > 0 for q in g) / max(1, len(g)), 100 * sum(g) / max(1, len(g)), y["calls"], 100 * y["crash"], 100 * y["near"], "" if x == "Tax-free" else "FAIL: " + ", ".join(bad) if bad else "PASS"))
    V += ["", "Mixes, taxed | without puts: %s | with puts on 30%%, 5%% under | margin calls" % " | ".join("%s to %s" % (m["d"][0], m["d"][-1]) for m in ms)]; P = [parts(m, w, False) for m, w in zip(ms, W)]
    for k, mix in MIX.items():
        A, B, calls = [], [], []
        for m, w, p in zip(ms, W, P):
            A.append(show(blend(m, p, mix))); o = [sum(q / mix[CX] * p[j]["v"][i] for j, q in mix.items() if j != CX) for i in range(len(m["d"]))]; y = t.book(m, w, puts=Q, margin=True, others=o); calls.append(y["calls"]); B.append(show(blend(m, dict(p, **{CX: y}), mix)))
        V.append("%s | %s | %s | %d" % (k, " | ".join(A), ", ".join(B), calls[0]))
    f.save(a.dest, V)


# ------------------------------------------------------------------ test 295
FAR = (0.0, 0.05, 0.10, 0.15, 0.20); SIGNALS = ("Trend", "Calm", "Dear", "Gap", "Dip", "Economy")


def over_median(x):
    """Is each value over the median of the 252 before it? None without 200 known ones."""
    out = []
    for i, q in enumerate(x):
        b = sorted(y for y in x[max(0, i - 252):i] if y is not None); out.append(None if q is None or len(b) < 200 else q > b[len(b) // 2])
    return out


def confidence(days, Q, near, level):
    """{signal: [True high, False low, None unknown]} at each close."""
    s = [Q.spot[d] for d in days]; real = [Q.vol.get(d) for d in days]; iv = [Q.implied(d, n[120]) for d, n in zip(days, near)]; ok = lambda i: level.get(days[i], 9) <= 2; n = range(len(days)); lv = [0.0]
    for q in s:
        lv.append(lv[-1] + q)
    calm = over_median(real); X = {"Trend": [s[i] > (lv[i + 1] - lv[i - 199]) / 200 if i >= 199 else None for i in n], "Calm": [None if q is None else not q for q in calm], "Dear": over_median(iv), "Gap": [None if p is None or q is None else p >= q for p, q in zip(iv, real)], "Dip": [s[i] <= 0.97 * max(s[i - 62:i + 1]) if i >= 62 else None for i in n], "Economy": [level.get(d, 9) < 2 for d in days]}
    return {k: [q if ok(i) else None for i, q in enumerate(x)] for k, x in X.items()}


def study(Q, level):
    """(days, {distance: trades by signal row}, signals, {distance: margin a share of the price at each entry row})."""
    days = sorted(d for d in Q.spot if min(Q.day) <= d <= max(Q.day)); keep = f.LEGS, f.DAYS; f.LEGS, f.DAYS = {u: [("p", 1 - u, -1)] for u in FAR}, {120: (90, 180, 45)}
    try:
        near = [{120: Q.near(d, 120)} for d in days]; T = {k[0]: x for k, x in f.trades(days, Q, near).items() if k[2] == "time"}; need = {u: [None] * len(days) for u in FAR}
        for u in FAR:
            for i, x in enumerate(T[u]):
                if x:
                    k = Q.legs(days[i + 1], f.LEGS[u], near[i + 1][120])[0][0]; s = Q.spot[days[i + 1]]; need[u][i] = (max(0.2 * s - max(0.0, s - k[2]), 0.1 * k[2]) + Q.day[days[i + 1]][k][0]) / s
        return days, T, confidence(days, Q, near, level), need
    finally:
        f.LEGS, f.DAYS = keep


def stats(x):
    """(trades, share won, average profit, average edge, worst) of [(row, profit, edge)]."""
    n = len(x); return (n, sum(p > 0 for _, p, _ in x) / n, sum(p for _, p, _ in x) / n, sum(y for _, _, y in x) / n, min(p for _, p, _ in x)) if n else (0, 0.0, 0.0, 0.0, 0.0)


def cmd_confidence(a):
    full = e.load_us(); level = dict(zip(full["d"], e.level_signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA")))[1])); G = {s: study(load(a.dir, s, "pc"), level) for s in ("iwm", "spy", "qqq")}; show = lambda x: "%d, %.0f%%, %+.2f%%, %+.2f%%, %.1f%%" % (x[0], 100 * x[1], 100 * x[2], 100 * x[3], 100 * x[4])
    V = ["Test 295. 120-day sold puts to %s: trades, share won, average profit, average edge over the stock exposure (shares of the fund's price), worst" % G["iwm"][0][-1], "", "Strike | IWM | SPY | QQQ | profit a trade per dollar of margin: IWM, SPY, QQQ | verdict"]; D = {}
    for u in FAR:
        D[u] = []
        for days, T, S, need in G.values():
            x = f.pick([level.get(d, 9) <= 2 for d in days], T[u]); D[u].append((stats(x), sum(p / need[u][i] for i, p, _ in x) / max(1, len(x))))
    for u in FAR:
        good = all(x[0][1] > y[0][1] and x[1] > y[1] for x, y in zip(D[u], D[0.05])); V.append("%s | %s | %s | %s" % ("at the price" if not u else "%.0f%% under" % (100 * u), " | ".join(show(x) for x, _ in D[u]), ", ".join("%+.1f%%" % (100 * y) for _, y in D[u]), "" if u <= 0.05 else "PASS" if good else "FAIL"))
    V += ["", "Signal, 5% under | IWM to 2016-12-30 | IWM after | SPY | QQQ | verdict"]
    for k in SIGNALS:
        cells = {}
        for high in (True, False):
            cells[high] = []
            for s, lo, hi in (("iwm", "", "2016-12-31"), ("iwm", "2016-12-31", "9"), ("spy", "", "9"), ("qqq", "", "9")):
                days, T, S, _ = G[s]; cells[high].append(stats(f.pick([q is high and lo <= d < hi for q, d in zip(S[k], days)], T[0.05])))
        good = all(x[0] and y[0] and x[1] >= y[1] and x[2] > y[2] for x, y in zip(cells[True], cells[False]))
        for high in (True, False):
            V.append("%s, %s | %s | %s" % (k, "high" if high else "low", " | ".join(map(show, cells[high])), ("PASS" if good else "FAIL") if high else ""))
    f.save(a.dest, V)


# ------------------------------------------------------------------ test 296
def calm_before(Q):
    """{date: was the fund calm at the close before it? (20-day volatility under its own 1-year median)}."""
    d = sorted(Q.spot); wild = over_median([Q.vol.get(x) for x in d]); return {b: w is False for b, w in zip(d[1:], wild)}


def cmd_calm(a):
    t.LONG = 0.0; full = e.load_us(); sig = v.signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA"))); show = lambda x: "%s / %.1f%%" % (c.usd(x["net"]), 100 * x["mdd"]); K = []
    for fund, blocks in (("iwm", ((2008, 2026), (2008, 2017), (2017, 2026))), ("spy", ((2008, 2026),)), ("qqq", ((2012, 2026),))):
        Q = load(a.dir, fund); ok = calm_before(Q)
        for b in blocks:
            m = e.join(full, [b]); w = v.rows(full, m, sig); go = lambda size: t.book(m, w, puts=Q, margin=True, under=0.10, size=size); pick_ = lambda x, y: (lambda d: x if ok.get(d) else y)
            R = {CX: go(1e-9), "60/30": go(pick_(0.6, 0.3)), "60/0": go(pick_(0.6, 0.0)), "flat 30": go(0.3), "flat 60": go(0.6), "30/60": go(pick_(0.3, 0.6))}; tags = go(pick_(0.601, 0.6))["sizes"]; mean = lambda x: sum(x) / max(1, len(x)); share = mean([x > 0.6005 for x in tags])
            for k, size in (("60/30", mean(R["60/30"]["sizes"])), ("60/0", 0.6 * share)):
                R[k + " control"] = dict(go(size), size=size)
            K.append(("%s puts, %s to %s" % (fund.upper(), m["d"][0], m["d"][-1]), R))
    V = ["Test 296. After tax, $10,000: money / worst drop; puts 10% under, margin model", "", " | " + " | ".join(n for n, _ in K)]
    for k in K[0][1]:
        V.append("%s | %s" % (k, " | ".join(show(R[k]) + (" (%.0f%%)" % (100 * R[k]["size"]) if "size" in R[k] else "") for _, R in K)))
    V += ["", "Puts sold, margin calls, crash day | " + " | ".join(n for n, _ in K)] + ["%s | %s" % (k, " | ".join("%d, %d, %.0f%%" % (len(R[k]["done"]), R[k]["calls"], 100 * R[k]["crash"]) for _, R in K)) for k in ("60/30", "60/0", "flat 30", "flat 60")] + [""]
    for k in ("60/30", "60/0"):
        bad = [q for q, z in (("control: %d of 5" % sum(R[k]["net"] > R[k + " control"]["net"] for _, R in K), any(R[k]["net"] <= R[k + " control"]["net"] for _, R in K)), ("B7claims", any(R[k]["net"] <= R[CX]["net"] for _, R in K)), ("drop", any(R[k]["mdd"] < max(e.LIMIT, R[k + " control"]["mdd"] - 0.01) for _, R in K))) if z]; V.append("%s: %s" % (k, "FAIL: " + ", ".join(bad) if bad else "PASS"))
    f.save(a.dest, V)


if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True); r = q.add_parser("mixes"); r.add_argument("--dest", required=True); r.add_argument("--histories", type=int, default=1000); r.set_defaults(fn=cmd_mixes)
    for n, fn in (("margin", cmd_margin), ("confidence", cmd_confidence), ("calm", cmd_calm)):
        r = q.add_parser(n); r.add_argument("--dir", required=True); r.add_argument("--dest", required=True); r.set_defaults(fn=fn)
    a = p.parse_args(); a.fn(a)
