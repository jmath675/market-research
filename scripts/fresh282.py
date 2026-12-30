#!/usr/bin/env python3
"""Tests 282 and 283: B7clp and B7cl on other markets; option lessons from SPY checked on QQQ and IWM (plans: research/tests/282.md, 283.md). GitHub job only.

  python3 fresh282.py markets --dest results/markets282
  python3 fresh282.py options --dir /tmp/q --dest results/options283        # /tmp/q/spy_quotes.csv, spy_spot.csv, the same for qqq and iwm
"""
import argparse, bisect, csv, datetime as dt, math, os, random, sys
from statistics import NormalDist
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import compare as c
import engine as e
import marketdata as md
import roundkit as rk

e.ST, e.LT = 0.37, 0.20                                                             # top federal rates, not anyone's own
CX, CL, CLP = "B7claims", "B7cl", "B7clp"; usd = c.usd


# ------------------------------------------------------------------ test 282
def lines(full, z, block):
    """The strategies on the years `block` of an unbroken market; z: economy state per row."""
    s, o = e.claims_rule(full["bench"], z); a, b = e.level_signals(full["bench"], z); m = e.join(dict(full, sig={"in": s, "out": o, "cl": a, "clp": b}), [block]); w = m["want"]
    return m, {"Market held": e.account(m, "bench"), CX: e.account(dict(m, want={"sleeve": w["in"], "core_out": w["out"]}), "mom", 0.7, sleeve=True, core_out=True), CL: e.level_account(m, w["cl"], e.CL), CLP: e.level_account(m, w["clp"], e.CLP)}


def wins(R, k):
    """(markets with more money than B7claims, average ratio, deepest extra fall) of version k; R: one result table per market."""
    r = [x[k]["net"] / x[CX]["net"] for x in R]; return sum(q > 1 for q in r), math.exp(sum(map(math.log, r)) / len(r)), min(x[k]["mdd"] - x[CX]["mdd"] for x in R)


def passed(w):
    return w[0] >= 3 and w[1] > 1 and w[2] >= -0.05


def cmd_markets(a):
    claims = md.fred("ICSA"); us = e.load_us(); V = ["Test 282. $10,000: money / worst drop / trades, 0.15% a side"]; R, T, names = [], [], []
    for name, full, block in [("US 1927-46", us, (1927, 1947))] + [(r.replace("_", " "), e.load_region(r), (e.REGION_FROM, 2100)) for r in e.REGIONS]:
        z = e.claims_state(full["d"], claims); m, _ = lines(full, z, block); R.append(e.roth(lambda: lines(full, z, block)[1])); T.append(lines(full, z, block)[1]); names.append("%s, %s to %s" % (name, m["d"][0], m["d"][-1])); V.append("%s: B7clp's levels %s" % (names[-1], ", ".join("%.0f%%" % (100 * m["want"]["clp"].count(k) / len(m["d"])) for k in range(6))))
    for t, X in (("Tax-free", R), ("Taxed", T)):
        V += ["", t + " | " + " | ".join(names)] + ["%s | " % k + " | ".join("%s / %.1f%% / %d" % (usd(x[k]["net"]), 100 * x[k]["mdd"], x[k]["trades"] if "trades" in x[k] else 0) for x in X) for k in X[0]]
        for k in (CLP, CL):
            w = wins(X, k); V.append("%s: more than B7claims in %d of 4, %+.0f%% on average, worst drop at most %.1f points deeper%s" % (k, w[0], 100 * (w[1] - 1), -100 * min(0, w[2]), (": PASS" if passed(w) else ": FAIL") if t == "Tax-free" else ""))
    save(a.dest, V)


# ------------------------------------------------------------------ test 283: quotes and trades
BUY, DEEP, PUT, SPREAD = "buy call at the price", "buy call 10% under", "sell put 5% under", "sell 95/85 put spread"
LEGS = {BUY: [("c", 1.00, 1)], DEEP: [("c", 0.90, 1)], PUT: [("p", 0.95, -1)], SPREAD: [("p", 0.95, -1), ("p", 0.85, 1)]}
DAYS = {45: (30, 60, 15), 120: (90, 180, 45)}; EXITS = ("time", "gain or loss"); WHEN = ("always", "Boom or High", "after a 3% fall", "options cheap", "options dear"); FEE, WIDE, LEAST, TOP, NEED, COPIES = 0.0065, 0.10, 20, 5, 2.33, 1000
num = lambda d: dt.date.fromisoformat(d).toordinal(); ND = NormalDist()


def delta(kind, s, k, years, price):
    """Black-Scholes delta (no interest) at the volatility that gives `price`."""
    def value(v):
        w = v * math.sqrt(years); x = math.log(s / k) / w + w / 2; return s * ND.cdf(x) - k * ND.cdf(x - w) - (0 if kind == "c" else s - k), ND.cdf(x) - (0 if kind == "c" else 1)
    lo, hi = 0.01, 3.0
    for _ in range(30):
        m = (lo + hi) / 2; lo, hi = (m, hi) if value(m)[0] < price else (lo, m)
    return value(lo)[1]


class Chain:
    def __init__(self, rows, spot):
        """rows (date, expiry, kind, strike, bid, ask); spot {date: close}."""
        self.day, self.spot = {}, spot
        for d, x, kind, k, b, a in rows:
            if d in spot and 0 <= b <= a and a > 0 and (a + b) / 2 >= 0.97 * max(0.0, spot[d] - k if kind == "c" else k - spot[d]):
                self.day.setdefault(d, {})[kind, x, k] = (b, a)

    def near(self, d, days):
        """[(expiry, {(kind): [strikes]})] with tight quotes, nearest to `days` first."""
        lo, hi, _ = DAYS[days]; n, Q = num(d), {}
        for (kind, x, k), (b, a) in self.day.get(d, {}).items():
            if lo <= num(x) - n <= hi and b > 0 and (a - b) / (a + b) <= WIDE:
                Q.setdefault(x, {}).setdefault(kind, []).append(k)
        return sorted(Q.items(), key=lambda q: (abs(num(q[0]) - n - days), q[0]))

    def legs(self, d, want, near):
        s = self.spot[d]
        for x, q in near:
            out = [((kind, x, min(q[kind], key=lambda k: (abs(k - at * s), k))), sign) for kind, at, sign in want if kind in q]
            if len(out) == len(want) and all(abs(c_[2] / s - w[1]) <= 0.02 for (c_, _), w in zip(out, want)):
                return out
        return None

    def implied(self, d, near):
        """Volatility a year from the call and put nearest the price, middle quotes; None without both at one strike."""
        s = self.spot[d]
        for x, q in near:
            ks = set(q.get("c", [])) & set(q.get("p", []))
            if ks:
                k = min(ks, key=lambda k: (abs(k - s), k))
                if abs(k / s - 1) <= 0.02:
                    m = sum(sum(self.day[d][t, x, k]) / 2 for t in "cp") / 2 / s; return 2 * ND.inv_cdf(min(0.999, (m + 1) / 2)) / math.sqrt((num(x) - num(d)) / 365)
        return None


def times(days, Q, near, level):
    """{when: [bool]} at each close. level {date: B7clp's level after that close}."""
    c_ = [Q.spot[d] for d in days]; r = [0.0] + [b / a - 1 for a, b in zip(c_, c_[1:])]; out = {w: [False] * len(days) for w in WHEN}
    for i, d in enumerate(days):
        if i < 63 or level.get(d, 9) > 2:
            continue
        x = r[i - 19:i + 1]; m = sum(x) / 20; real = math.sqrt(sum((y - m) ** 2 for y in x) / 19 * 252); v = Q.implied(d, near[i][45])
        for w, ok in zip(WHEN, (True, level[d] < 2, c_[i] <= 0.97 * max(c_[i - 62:i + 1]), v is not None and v <= real, v is not None and v >= real + 0.05)):
            out[w][i] = ok
    return out


def trades(days, Q, near):
    """{(structure, days, exit): [(exit row, profit, edge) or None]} per signal row; the trade starts at the next close. Shares of the fund's price."""
    n, out = len(days), {(s, t, x): [None] * len(days) for s in LEGS for t in DAYS for x in EXITS}; D = [num(d) for d in days]
    for i in range(n - 1):
        j = i + 1; d = days[j]; s0 = Q.spot[d]
        for t, (_, _, left) in DAYS.items():
            for name, want in LEGS.items():
                legs = Q.legs(d, want, near[j][t])
                if not legs:
                    continue
                q = Q.day[d]; cost = sum((q[k][1] if g > 0 else -q[k][0]) + FEE for k, g in legs); exp = num(legs[0][0][1])
                if name == SPREAD and cost >= 0:
                    continue
                h = sum(g * delta(k[0], s0, k[2], (exp - D[j]) / 365, sum(q[k]) / 2) for k, g in legs); base, hit = abs(cost), False; got = {}
                done = lambda i2, val: (i2, (val - cost) / s0, (val - cost - h * (Q.spot[days[i2]] - s0)) / s0)
                for u in range(j + 1, n):
                    if D[u] > exp:                                                  # no quote since the planned exit: worth at the last close before expiry
                        v = u - 1; worth = done(v, sum(g * max(0.0, Q.spot[days[v]] - k[2] if k[0] == "c" else k[2] - Q.spot[days[v]]) for k, g in legs)); [got.setdefault(x, worth) for x in EXITS]; break
                    w = Q.day.get(days[u], {})
                    if any(k not in w for k, _ in legs):
                        continue
                    val = sum((w[k][0] if g > 0 else -w[k][1]) - FEE for k, g in legs); late = exp - D[u] <= left
                    if (hit or late) and EXITS[1] not in got:
                        got[EXITS[1]] = done(u, val)
                    if late:
                        got[EXITS[0]] = done(u, val); break
                    gain = (val - cost) / base; hit = hit or (gain >= 1 or gain <= -0.5 if cost > 0 else gain >= 0.5 or gain <= -1)
                for x, y in got.items():
                    out[name, t, x][i] = y
    return out


def pick(when, tr):
    out, free = [], -1
    for i, ok in enumerate(when):
        if ok and i >= free and tr[i]:
            out.append((i,) + tr[i][1:]); free = tr[i][0]
    return out


def tval(x):
    n = len(x); m = sum(x) / n if n else 0.0; s = math.sqrt(sum((q - m) ** 2 for q in x) / (n - 1)) if n > 1 else 0.0; return m, m / s * math.sqrt(n) if s else 0.0


def cluster(x):
    """(average, t) of [(month, value)] with months as clusters."""
    if not x:
        return 0.0, 0.0
    m = sum(v for _, v in x) / len(x); g = {}
    for k, v in x:
        g[k] = g.get(k, 0.0) + v - m
    n = len(g); s = math.sqrt(sum(v * v for v in g.values()) * n / (n - 1)) if n > 1 else 0.0; return m, m * len(x) / s if s else 0.0


def luck(found, days, seed=283):
    """Best score of each copy in which whole months flip sign."""
    rng = random.Random(seed); names = sorted({d[:7] for d in days}); X = [[(days[i][:7], y) for i, _, y in x] for x in found.values()]; out = []
    for _ in range(COPIES):
        f = {k: rng.choice((-1, 1)) for k in names}; out.append(max(tval([f[k] * y for k, y in x])[1] for x in X))
    return sorted(out)


def study(rows, spot, level):
    """(days, {(structure, days, exit, when): [(row, profit, edge)]})."""
    Q = Chain(rows, spot); days = sorted(d for d in spot if min(Q.day) <= d <= max(Q.day)); near = [{t: Q.near(d, t) for t in DAYS} for d in days]; W, T = times(days, Q, near, level), trades(days, Q, near); return days, {k + (w,): pick(W[w], tr) for k, tr in T.items() for w in WHEN}


def cmd_options(a):
    full = e.load_us(); level = dict(zip(full["d"], e.level_signals(full["bench"], e.claims_state(full["d"], md.fred("ICSA")))[1])); G = {}
    for t in ("spy", "qqq", "iwm"):
        with open(os.path.join(a.dir, t + "_spot.csv")) as fh:
            spot = {r["date"]: float(r["close"]) for r in csv.DictReader(fh)}
        with open(os.path.join(a.dir, t + "_quotes.csv")) as fh:
            G[t] = study(((r["date"], r["expiry"], r["type"], float(r["strike"]), float(r["bid"]), float(r["ask"])) for r in csv.DictReader(fh)), spot, level)
    days, S = G["spy"]; found = {k: x for k, x in S.items() if len(x) >= LEAST}; order = sorted(found, key=lambda k: -tval([y for _, _, y in found[k]])[1]); d = luck(found, days); top, seen = [], set()
    for k in order:
        if (k[0], k[3]) not in seen and len(top) < TOP:
            seen.add((k[0], k[3])); top.append(k)
    name = lambda k: "%s, %d days, exit by %s, %s" % k; show = lambda x: "%d, %+.2f%%, %+.2f%%, %.1f" % (len(x), 100 * tval([p for _, p, _ in x])[0], 100 * tval([y for _, _, y in x])[0], tval([y for _, _, y in x])[1]) if x else "0"; t0 = tval([y for _, _, y in found[order[0]]])[1]
    V = ["Test 283. Training SPY %s to %s; unseen QQQ from %s, IWM from %s. Each cell: trades, average profit, average edge (shares of the fund's price), t of the edge" % (days[0], days[-1], G["qqq"][0][0], G["iwm"][0][0]), "%d spots with %d trades or more. Best t on SPY %.2f; best of a coin-flip copy: middle %.2f, best 5%% from %.2f; copies as good %.0f%%" % (len(found), LEAST, t0, d[len(d) // 2], d[int(0.95 * len(d))], 100 * sum(x >= t0 for x in d) / len(d)), "", "spot | SPY | QQQ | IWM | QQQ and IWM together: edge, t | worst trade QQQ, IWM | verdict"]
    for k in top:
        q, w = G["qqq"][1][k], G["iwm"][1][k]; m, t = cluster([(G[f][0][i][:7], y) for f, x in (("qqq", q), ("iwm", w)) for i, _, y in x]); good = tval([y for _, _, y in found[k]])[0] > 0 and all(x and tval([y[j] for y in x])[0] > 0 for x in (q, w) for j in (1, 2)) and t >= NEED
        V.append("%s | %s | %s | %s | %+.2f%%, %.1f | %s | %s" % (name(k), show(found[k]), show(q), show(w), 100 * m, t, ", ".join("%.1f%%" % (100 * min((p for _, p, _ in x), default=0)) for x in (q, w)), "PASS" if good else "FAIL"))
    V += ["", "The lessons: every structure by when, exit by time | SPY | QQQ | IWM | share of SPY trades that lost"]
    for s in LEGS:
        for t in DAYS:
            for w in WHEN:
                k = (s, t, "time", w); x = S[k]; V.append("%s, %d days, %s | %s | %s | %s | %.0f%%" % (s, t, w, show(x), show(G["qqq"][1][k]), show(G["iwm"][1][k]), 100 * sum(p < 0 for _, p, _ in x) / max(1, len(x))))
    P = [k for k in order if tval([y for _, _, y in found[k]])[1] >= 2]; V += ["", "Spots with t of 2 or more on SPY: %d; edge above 0 on both QQQ and IWM: %d" % (len(P), sum(all(G[f][1][k] and tval([y for _, _, y in G[f][1][k]])[0] > 0 for f in ("qqq", "iwm")) for k in P))]
    save(a.dest, V); rk.write(a.dest, "report.txt", "\n".join("%s | %s | %s | %s" % (name(k), show(S[k]), show(G["qqq"][1][k]), show(G["iwm"][1][k])) for k in order) + "\n")


def save(dest, V):
    os.makedirs(dest, exist_ok=True); rk.write(dest, "verdict.txt", "\n".join(V) + "\n"); print("\n".join(V))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True); r = q.add_parser("markets"); r.add_argument("--dest", required=True); r.set_defaults(fn=cmd_markets)
    r = q.add_parser("options"); r.add_argument("--dir", required=True); r.add_argument("--dest", required=True); r.set_defaults(fn=cmd_options); a = p.parse_args(); a.fn(a)
