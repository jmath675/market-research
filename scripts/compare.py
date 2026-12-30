#!/usr/bin/env python3
"""Every strategy on every market, after tax and in a Roth. GitHub job only. To test an idea, add it to STRATEGIES or ROTH_ONLY.

  python3 compare.py run --dest results/<name> [--histories 1000] [--piece 252]

Markets: US training blocks, three regions, US 1927-46, real funds. Histories: 20 invented years made of random `piece`-session runs of
the US training blocks, with the momentum fund's past lead over the market kept, halved or removed (tests 230 and 248).
"""
import argparse, multiprocessing, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import engine as e
import roundkit as rk

US, BASE, FIRST, YEARS = "US training", "S&P 500", 2001, 20
EDGE = {"as before": 1.0, "half": 0.5, "none": 0.0}
STRATEGIES = {BASE: lambda m: e.account(m, "bench"),
              "SSO": lambda m: e.account(m, "lev"),
              "Mix 60/20/20": lambda m: e.account(dict(m, blend=[0.75 * s + 0.25 * x for s, x in zip(m["bench"], m["mom"])]), "blend", 0.8, bills_target=0.2),
              "A6": lambda m: e.account(m, "mom", 0.9, bills_target=0.1),
              "B7": lambda m: e.account(m, "mom", 0.7, sleeve=True)}
ROTH_ONLY = {"StopJan3": e.stop_account}
NO_MOMENTUM = (BASE, "SSO")                                                         # the same whatever momentum's edge


def every(m, skip=()):
    """{(account type, strategy): (money, worst drop, trades)}."""
    go = lambda xs: {k: f(m) for k, f in xs.items() if k not in skip}
    out = {("after tax", k): x for k, x in go(STRATEGIES).items()}; out.update({("Roth", k): x for k, x in e.roth(lambda: go(dict(STRATEGIES, **ROTH_ONLY))).items()})
    return {k: (x["net"], x["mdd"], x["trades"]) for k, x in out.items()}


# ------------------------------------------------------------------ markets
def unbroken(full, first):
    return e.join(full, [(first, int(full["d"][-1][:4]) + 1)])


def real(full, year, funds):
    """The market from the last session before `year`, with real funds {series: {date: (close, dividend)}} in place of the models."""
    start = max(d for d in full["d"] if d < "%d-01-01" % year); return unbroken(dict(full, **{k: e.fund_returns(px, full["d"], start) for k, px in funds.items()}), year)


def markets(full):
    out = {US: e.join(full, e.TRAIN)}
    out.update({r: unbroken(e.load_region(r), e.REGION_FROM) for r in e.REGIONS}); out["US 1927-46"] = e.join(full, [(1927, 1947)])
    sso = e.fetch("SSO", "2006-01-01"); out["Real SSO"] = real(full, 2007, {"lev": sso})
    out["Real funds"] = real(full, 2016, {"lev": sso, "mom": e.fetch("SPMO", "2015-01-01"), "up": e.fetch("UPRO", "2009-01-01")}); return out


# ------------------------------------------------------------------ histories
def pool(full):
    """(row numbers of each training block, the momentum fund's mean daily lead there)."""
    ix = [[i for i, d in enumerate(full["d"]) if "%d-01-01" % a <= d < "%d-01-01" % z] for a, z in e.TRAIN]; rows = [i for x in ix for i in x]
    return ix, sum(full["mom"][i] - full["bench"][i] for i in rows) / len(rows)


def draw(ix, n, rng, piece):
    """n row numbers: whole pieces, each from one block, running on from its last row to its first, so every row is equally likely."""
    out = []
    while len(out) < n:
        x = rng.choices(ix, [len(z) for z in ix])[0]; s = rng.randrange(len(x)); out += (x[s:] + x * (piece // len(x) + 1))[:piece]
    return out[:n]


def history(full, picked, lead, edge):
    """A year of warm-up and YEARS years with real calendar labels and the picked rows' returns."""
    at = [i for i, d in enumerate(full["d"]) if "%d-01-01" % (FIRST - 1) <= d < "%d-01-01" % (FIRST + YEARS)]; m = {k: [full[k][i] for i in at] for k in ("d", "day")}
    m.update({k: [full[k][i] for i in picked] for k in ("bench", "mom", "lev", "rf", "y")}); m["mom"] = [x - (1 - edge) * lead for x in m["mom"]]
    return e.join(m, [(FIRST, FIRST + YEARS)])


def one(seed):
    """{(edge, account type, strategy): (money, worst drop, trades)} of one history."""
    full, ix, lead, n, piece = _JOB; picked, out, same = draw(ix, n, random.Random(230000 + seed), piece), {}, {}
    for g, share in EDGE.items():
        x = every(history(full, picked, lead, share), NO_MOMENTUM if same else ()); same = same or {k: v for k, v in x.items() if k[1] in NO_MOMENTUM}
        out.update({(g,) + k: v for k, v in {**same, **x}.items()})
    return out


_JOB = None


def histories(full, n, piece):
    global _JOB
    ix, lead = pool(full); size = sum("%d-01-01" % (FIRST - 1) <= d < "%d-01-01" % (FIRST + YEARS) for d in full["d"]); _JOB = full, ix, lead, size, piece
    with multiprocessing.get_context("fork").Pool() as p:
        return p.map(one, range(n), chunksize=5)


# ------------------------------------------------------------------ report
usd = lambda v: "$" + format(round(v), ",")


def market_table(res, spans):
    L = ["Money / worst drop / trades", "account | strategy | " + " | ".join(res), "dates | | " + " | ".join(spans)]
    return L + ["%s | %s | " % k + " | ".join("%s / %.1f%% / %d" % (usd(x[k][0]), 100 * x[k][1], x[k][2]) for x in res.values()) for k in next(iter(res.values()))]


def history_table(res):
    n = len(res); share = lambda f: "%.0f%%" % (100 * sum(map(f, res)) / n)
    L = ["%d histories of %d years" % (n, YEARS), "momentum's edge | account | strategy | median money | worst 1 in 10 | beats the S&P 500 | falls over 45% | falls over 50% | median worst drop"]
    for k in sorted(res[0], key=lambda k: (k[1], list(EDGE).index(k[0]))):
        v, d = (sorted(r[k][i] for r in res) for i in (0, 1)); ref = k[:2] + (BASE,)
        L.append(" | ".join(k + (usd(v[n // 2]), usd(v[n // 10]), share(lambda r: r[k][0] > r[ref][0]), share(lambda r: r[k][1] < -0.45), share(lambda r: r[k][1] < e.LIMIT), "%.0f%%" % (100 * d[n // 2]))))
    return L


def cmd_run(a):
    full = e.load_us(); mk = markets(full); L = ["$10,000, 0.15% a side. Worst drop inside a block for the US training blocks."] + market_table({k: every(m) for k, m in mk.items()}, ["%s to %s" % (m["d"][0], m["d"][-1]) for m in mk.values()])
    if a.histories:
        L += ["", "Pieces of %d sessions." % a.piece] + history_table(histories(full, a.histories, a.piece))
    os.makedirs(a.dest, exist_ok=True); rk.write(a.dest, "verdict.txt", "\n".join(L) + "\n"); print("\n".join(L))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True)
    r = q.add_parser("run"); r.add_argument("--dest", required=True); r.add_argument("--histories", type=int, default=1000); r.add_argument("--piece", type=int, default=252)
    r.set_defaults(fn=cmd_run); a = p.parse_args(); a.fn(a)
