import datetime as dt, math, os, random, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mixes293 as g
from test_taxed284 import market, still

e, t, C = g.e, g.t, g.e.COST


def quiet():
    m, _ = market(); n = len(m["d"]); return dict(m, **{k: [0.0] * n for k in ("bench", "mom", "lev", "rf", "y")}), n


def puts(d, bid, spot=None, k=95.0):
    """One put, sold for bid(row); far enough out from the second session."""
    spot = spot or dict.fromkeys(d, 100.0); far = (dt.date.fromisoformat(d[1]) + dt.timedelta(120)).isoformat(); Q = g.f.Chain([(x, far, "p", k, bid(i), bid(i) + 0.2) for i, x in enumerate(d) if x <= far], spot); Q.vol = {}; return Q


class T(unittest.TestCase):
    def test_blend(self):
        m, w = market(); P = g.parts(m, w, False); self.assertAlmostEqual(g.blend(m, P, {g.CX: 1.0})["net"], P[g.CX]["net"]); x = g.lines(m, w, False)["Half cl"]; self.assertAlmostEqual(x["net"], (P[g.CX]["net"] + P[g.CL]["net"]) / 2); self.assertAlmostEqual(x["v"][500], (P[g.CX]["v"][500] + P[g.CL]["v"][500]) / 2)
        for k in {**g.MIX, **g.FREE}.values():
            self.assertAlmostEqual(sum(k.values()), 1.0)
        self.assertIn("Quarter Turbo3", e.roth(lambda: g.lines(m, w, True))); q, n = quiet(); q["rf"] = [0.0, 0.01] + [0.0] * (n - 2); self.assertAlmostEqual(g.bills(q)["net"], 10000 * (1 - C) ** 2 * (1 + 0.01 * (1 - e.ST)))

    def test_no_call_changes_nothing(self):
        m, n = quiet(); Q = puts(m["d"], lambda i: 3.0 if i < 30 else 1.0); a, b = t.book(m, still(n), puts=Q), t.book(m, still(n), puts=Q, margin=True); self.assertEqual((a["net"], b["calls"]), (b["net"], 0)); self.assertAlmostEqual(b["crash"], 0.26 + 0.003 * (t.put_value(78, 95, 120 / 365, 0.8) - 3.1), delta=0.01)

    def test_margin_call_by_hand(self):
        m, n = quiet(); d = m["d"]; spot = {x: 100.0 if i < 10 else 70.0 for i, x in enumerate(d)}; Q = puts(d, lambda i: 3.0 if i < 10 else 26.0, spot); r = e.roth(lambda: t.book(m, still(n), puts=Q, margin=True, size=1.7)); self.assertEqual(r["calls"], 1); x = r["done"][0]
        self.assertEqual(x[1], d[11]); self.assertAlmostEqual(x[2], (3.0 - 26.2 * 1.05 - 2 * g.f.FEE) / 100); self.assertEqual(len(r["done"]), 1); self.assertLess(r["net"], 6700); self.assertEqual(e.roth(lambda: t.book(m, still(n), puts=Q, margin=True, size=1.5))["calls"], 0)          # by hand: 6,550 left against 6,000 needed at 150%, 6,090 against 6,280 at 170%; seen at the close of row 10, done at the next

    def test_crisis_raises_the_requirement_and_blocks_new_puts(self):
        m, n = quiet(); Q = puts(m["d"], lambda i: 3.0); full = e.roth(lambda: t.book(m, still(n), puts=Q, margin=True, size=3.0)); self.assertEqual(len(full["done"]), 1); Q.vol = dict.fromkeys(m["d"], 0.5); self.assertEqual(e.roth(lambda: t.book(m, still(n), puts=Q, margin=True, size=3.0))["done"], [])

    def test_others_are_collateral(self):
        m, n = quiet(); Q = puts(m["d"], lambda i: 3.0 if i < 30 else 1.0); a, b = (e.roth(lambda: t.book(m, still(n), puts=Q, margin=True, others=o)) for o in (None, [10000.0] * n)); base = e.roth(lambda: t.book(m, still(n)))["net"]; self.assertAlmostEqual((b["net"] - base) / (a["net"] - base), 2, delta=0.01)

    def test_size_by_date(self):
        m, n = quiet(); d = m["d"]; Q = puts(d, lambda i: 3.0 if i < 30 else 1.0); go = lambda size: t.book(m, still(n), puts=Q, margin=True, size=size); a, b = go(0.6), go(lambda x: 0.6 if x >= d[1] else 0.3); self.assertEqual((a["net"], b["sizes"][0]), (b["net"], 0.6)); z = go(lambda x: 0.0 if x < d[5] else 0.6); self.assertEqual(z["done"][0][0], d[5]); self.assertEqual(go(lambda x: 0.0)["done"], [])

    def test_calm_uses_the_close_before(self):
        d = market()[0]["d"][:600]; s, spot = 100.0, {}
        for i, q in enumerate(d):
            s *= 1 + (0.01 if i < 400 else 0.002) * (1 if i % 2 else -1); spot[q] = s
        Q = puts(d, lambda i: 3.0, spot); Q.vol = g.vol20(spot); ok = g.calm_before(Q); self.assertTrue(ok[d[430]]); self.assertFalse(ok[d[100]]); spot2 = {q: x * (1 if i < 430 else 3 if i % 2 else 0.5) for i, (q, x) in enumerate(spot.items())}; Q.spot, Q.vol = spot2, g.vol20(spot2); new = g.calm_before(Q); self.assertEqual([ok[x] for x in d[1:431]], [new[x] for x in d[1:431]]); self.assertFalse(new[d[431]])

    def test_put_value(self):
        self.assertAlmostEqual(t.put_value(100, 100, 1, 0.2), 7.9656, places=3); self.assertEqual(t.put_value(80, 95, 0, 0.8), 15)

    def test_signals_use_only_the_past(self):
        d = [x for x in market()[0]["d"][:700]]; rng = random.Random(4); s, spot = 100.0, {}
        for q in d:
            s *= 1 + rng.gauss(0, 0.01); spot[q] = s
        def run(sp, jump):
            Q = g.f.Chain([(q, (dt.date.fromisoformat(q) + dt.timedelta(120)).isoformat(), k, float(round(sp[q])), b, b + 0.1) for i, q in enumerate(d) for k in "cp" for b in [(4 + math.sin(i)) * (3 if jump and i >= 500 else 1)]], sp); Q.vol = g.vol20(sp); return g.confidence(d, Q, [{120: Q.near(q, 120)} for q in d], {q: i % 4 if i < 500 or not jump else 0 for i, q in enumerate(d)})
        a, b = run(spot, False), run({q: x if i < 500 else 0.7 * x for i, (q, x) in enumerate(spot.items())}, True)
        for k in g.SIGNALS:
            self.assertEqual(a[k][:500], b[k][:500], k); self.assertEqual({True, False, None}, set(a[k]), k); self.assertTrue(all(a[k][i] is None for i in range(3, 700, 4)))
        self.assertEqual(g.over_median([1.0] * 200 + [2.0, 0.5])[-2:], [True, False]); self.assertIsNone(g.over_median([1.0] * 50)[-1])

    def test_study(self):
        m, n = quiet(); d = m["d"][:110]; Q = puts(d, lambda i: 3.0 if i < 30 else 1.0); days, T_, S, need = g.study(Q, dict.fromkeys(d, 0)); self.assertAlmostEqual(need[0.05][0], (15 + 3.0) / 100); j, p, edge = T_[0.05][0]; self.assertAlmostEqual(p, (3.0 - 1.2 - 2 * g.f.FEE) / 100); self.assertIsNone(T_[0.10][0]); self.assertIn(g.f.PUT, g.f.LEGS); self.assertEqual(g.stats([(0, .1, .2), (1, -.2, 0.)]), (2, .5, -.05, .1, -.2))


if __name__ == "__main__":
    unittest.main()
