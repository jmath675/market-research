import datetime as dt, math, os, random, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fresh282 as g
from test_engine import raw

e = g.e; F = g.FEE


def dates(n):
    out, x = [], dt.date(2015, 1, 5)
    while len(out) < n:
        if x.weekday() < 5:
            out.append(x.isoformat())
        x += dt.timedelta(1)
    return out


def chain(d, spot, price, expiry=130, first=0):
    """One expiry, quoted every day; price(kind, strike, row) -> (bid, ask)."""
    x = (dt.date.fromisoformat(d[first]) + dt.timedelta(expiry)).isoformat(); return [(q, x, t, k, *price(t, k, i)) for i, q in enumerate(d) if first <= i and q <= x for t, k in (("c", 90.0), ("c", 100.0), ("p", 100.0), ("p", 95.0), ("p", 85.0))]


class T(unittest.TestCase):
    def test_markets(self):
        f = e.build(*raw(seed=5)); z = [(0.3, 0.0) if i % 900 > 700 else (0.0, 0.1) for i in range(len(f["d"]))]; m, r = g.lines(f, z, (2003, 2009)); a, _ = e.level_signals(f["bench"], z); at = {d: i for i, d in enumerate(f["d"])}; self.assertEqual(m["want"]["cl"], [a[at[d] - 1] for d in m["d"]])
        self.assertAlmostEqual(r[g.CL]["net"], e.level_account(m, m["want"]["cl"], e.CL)["net"]); self.assertEqual(set(r), {"Market held", g.CX, g.CL, g.CLP})
        x = lambda n, d: {"net": n, "mdd": d}; R = [{g.CX: x(1, -.4), "k": x(n, d)} for n, d in ((2, -.4), (2, -.44), (2, -.3), (.5, -.4))]; self.assertTrue(g.passed(g.wins(R, "k"))); R[1]["k"]["mdd"] = -.46; self.assertFalse(g.passed(g.wins(R, "k"))); self.assertFalse(g.passed((2, 1.5, 0))); self.assertFalse(g.passed((3, .9, 0)))

    def test_trade_by_hand(self):
        d = dates(110); spot = dict.fromkeys(d, 100.0); price = lambda t, k, i: (3.0, 3.2) if k in (100.0, 95.0) else (1.0, 1.1) if k == 85.0 else (11.0, 11.2); Q = g.Chain(chain(d, spot, price), spot); near = [{t: Q.near(q, t) for t in g.DAYS} for q in d]; T_ = g.trades(d, Q, near); k = (g.BUY, 120, "time")
        j, p, edge = T_[k][0]; self.assertAlmostEqual(p, (3.0 - 3.2 - 2 * F) / 100); self.assertAlmostEqual(p, edge); x = dt.date.fromisoformat(d[0]) + dt.timedelta(130); self.assertLessEqual((x - dt.date.fromisoformat(d[j])).days, 45); self.assertGreater((x - dt.date.fromisoformat(d[j - 1])).days, 45)
        self.assertAlmostEqual(T_[g.PUT, 120, "time"][0][1], (3.0 - 3.2 - 2 * F) / 100); self.assertAlmostEqual(T_[g.SPREAD, 120, "time"][0][1], (3.0 - 1.1 - 3.2 + 1.0 - 4 * F) / 100); self.assertAlmostEqual(T_[g.DEEP, 120, "time"][0][1], (11 - 11.2 - 2 * F) / 100)

    def test_exit_on_gain_is_done_a_session_later_and_edge_takes_out_the_stock(self):
        d = dates(110); spot = {q: 100.0 if i < 10 else 106.0 for i, q in enumerate(d)}; price = lambda t, k, i: ((3.0, 3.1) if i < 10 else (7.0, 7.1) if i == 10 else (6.5, 6.6)) if (t, k) == ("c", 100.0) else (11.0, 11.2) if k == 90.0 and i < 10 else (17.0, 17.2) if k == 90.0 else (3.0, 3.1); Q = g.Chain(chain(d, spot, price), spot); near = [{t: Q.near(q, t) for t in g.DAYS} for q in d]; T_ = g.trades(d, Q, near)
        j, p, edge = T_[g.BUY, 120, "gain or loss"][0]; self.assertEqual(j, 11); self.assertAlmostEqual(p, (6.5 - 3.1 - 2 * F) / 100); x = Q.near(d[1], 120)[0][0]; h = g.delta("c", 100, 100, (g.num(x) - g.num(d[1])) / 365, 3.05); self.assertAlmostEqual(edge, p - h * 0.06); self.assertGreater(T_[g.BUY, 120, "time"][0][0], 11)

    def test_implied_volatility(self):
        d = dates(3); m = 100 * (2 * g.ND.cdf(0.2 * math.sqrt(45 / 365) / 2) - 1); Q = g.Chain(chain(d, None, lambda t, k, i: (m + 1, m + 1) if t == "c" else (m - 1, m - 1), 45), dict.fromkeys(d, 100.0)); self.assertAlmostEqual(Q.implied(d[0], Q.near(d[0], 45)), 0.2, places=6); self.assertAlmostEqual(g.delta("c", 100, 100, 1, 7.9656), 0.5398, places=3)

    def test_when_uses_only_the_past(self):
        d = dates(200); rng = random.Random(2); s, spot = 100.0, {}
        for q in d:
            s *= 1 + rng.gauss(0, 0.004); spot[q] = s
        def rows(sp, n):
            return [(q, (dt.date.fromisoformat(q) + dt.timedelta(45)).isoformat(), t, float(round(sp[q])), 2.0 if i < n else 9.0, 2.1 if i < n else 9.1) for i, q in enumerate(d) for t in "cp"]
        lv = {q: 1 if i % 3 else 2 for i, q in enumerate(d)}; hot = {q: v if i < 150 else v * 0.8 for i, (q, v) in enumerate(spot.items())}; W = []
        for sp, n, l in ((spot, 999, lv), (hot, 150, {q: v if i < 150 else 5 for i, (q, v) in enumerate(lv.items())})):
            Q = g.Chain(rows(sp, n), sp); W.append(g.times(d, Q, [{t: Q.near(q, t) for t in g.DAYS} for q in d], l))
        for w in g.WHEN:
            self.assertEqual(W[0][w][:150], W[1][w][:150], w)
        self.assertTrue(any(W[0]["options dear"])); self.assertFalse(any(W[1]["always"][150:])); self.assertFalse(any(W[0]["always"][:63])); self.assertLess(sum(W[0]["Boom or High"]), sum(W[0]["always"]))

    def test_pick_luck_and_cluster(self):
        tr = [(i + 3, 0.1, 0.1) if i < 7 else None for i in range(10)]; self.assertEqual([x[0] for x in g.pick([True] * 10, tr)], [0, 3, 6]); m, t = g.cluster([("a", 1.0), ("a", 1.0), ("b", -0.9), ("b", -0.9)]); self.assertAlmostEqual(m, 0.05); self.assertLess(t, 0.2)
        rng = random.Random(1); d = dates(600); x = {"k": [(i, 0, rng.gauss(0.02, 0.02)) for i in range(0, 600, 10)]}; keep = g.COPIES; g.COPIES = 200
        try:
            self.assertLess(g.luck(x, d)[190], g.tval([y for _, _, y in x["k"]])[1])
        finally:
            g.COPIES = keep


if __name__ == "__main__":
    unittest.main()
