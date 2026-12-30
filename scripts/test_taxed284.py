import datetime as dt, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import taxed284 as t
from test_engine import flat, raw

e, C = t.e, t.e.COST


def market():
    f = e.build(*raw(seed=5)); z = [(0.3, 0.0) if i % 900 > 700 else (0.0, 0.1) for i in range(len(f["d"]))]; m = e.join(f, [(2002, 2011)]); return m, t.v.rows(f, m, t.v.signals(f["bench"], z))


def still(n, **w):
    return {"s": [True] * n, "o": [False] * n, "6": [2] * n, **w}


class T(unittest.TestCase):
    def test_plain_is_b7claims(self):
        m, w = market(); a, b = t.v.cx(m, w), t.book(m, w); self.assertGreater(b["trades"], 5); self.assertAlmostEqual(a["net"], b["net"], places=6); self.assertAlmostEqual(a["mdd"], b["mdd"], places=9); x, y = e.account(m, "bench"), t.hold(m, "bench", 0.0); self.assertAlmostEqual(x["net"], y["net"], places=6)

    def test_low_tax_lots(self):
        L, d = t.LowTax(), dt.date(2020, 1, 1); [L.buy("a", d + dt.timedelta(x), 100 * p * (1 + C), p) for x, p in ((0, 1.0), (400, 2.0), (500, 4.0))]; day = d + dt.timedelta(600); L.sell("a", day, 100, 3.0); self.assertAlmostEqual(L.st, 300 * (1 - C) - 400 * (1 + C)); L.free = True; L.sell("a", day, 100, 3.0); self.assertGreater(L.lt, 190); self.assertEqual(L.units("a"), 100)

    def test_deposits_are_not_gains(self):
        m, w = market(); n = len(m["d"]); m = dict(m, **{k: [0.0] * n for k in ("bench", "mom", "lev", "rf", "y")}); x = e.roth(lambda: t.book(m, still(n), dep=250.0)); self.assertGreater(x["mdd"], -0.004); self.assertGreater(x["net"], 18000); self.assertAlmostEqual(x["net"], e.roth(lambda: t.hold(m, "bench", 250.0))["net"], places=4)

    def test_hedge_keeps_the_core(self):
        m = flat(8, mom={4: -0.10}, bench={4: -0.10}); w = still(8, s=[True, True, False, False, False, False, True, True], o=[False, False, True, True, True, True, False, False]); r = e.roth(lambda: t.book(m, w, "hedge", True)); u = 1 / (1 + C); core = 7000 * u; bills = 3000 * u * (1 - C) ** 2; x = core / 3; inv = x * (1 - C) * u; self.assertAlmostEqual(r["v"][3], core + bills - x + inv, delta=0.2); self.assertAlmostEqual(r["v"][4], core * 0.9 + bills - x + inv * 1.3, delta=0.2)

    def test_new_money_and_patient(self):
        m, w = market(); n = len(m["d"]); w = still(n, **{"6": [2] * 50 + [0] * (n - 50)}); a, b, c_ = (t.book(m, w, k, True, 250.0) for k in ("claims", "new", "patient")); self.assertEqual((a["trades"], b["trades"]), (0, 0)); self.assertEqual(a["v"][:50], b["v"][:50]); self.assertNotEqual(a["net"], b["net"]); self.assertEqual(c_["trades"], 0 if c_["v"] == b["v"] else 1)
        q = dict(m, mom=[0.0005] * n, y=[0.0] * n); w["6"] = [2] * 400 + [0] * (n - 400); self.assertEqual([t.book(q, dict(w, **{"6": [2] * k + [0] * (n - k)}), "patient", True)["trades"] for k in (100, 400)], [0, 1])          # gains under a year stay, older ones may go

    def test_loss_swap_lowers_tax_now(self):
        m, w = market(); n = len(m["d"]); k = next(i for i in range(200, n) if m["d"][i][:4] != m["d"][i - 1][:4]); z = [0.0] * n; q = dict(m, y=z, rf=z, bench=z, lev=[1.0 if i == 5 else 0.0 for i in range(n)], mom=[-0.2 if i == 5 else 0.0 for i in range(n)]); s = still(n, s=[i < 20 for i in range(n)]); self.assertGreater(t.book(q, s, low=True)["v"][k + 5], t.book(q, s)["v"][k + 5] + 300)

    def test_sold_puts_by_hand(self):
        m, w = market(); d = m["d"]; n = len(d); z = [0.0] * n; q = dict(m, **{k: z for k in ("bench", "mom", "lev", "rf", "y")}); spot = dict.fromkeys(d, 100.0); far = (dt.date.fromisoformat(d[1]) + dt.timedelta(120)).isoformat(); Q = t.f.Chain([(x, far, "p", 95.0, 3.0 if i < 30 else 1.0, 3.2 if i < 30 else 1.2) for i, x in enumerate(d) if x <= far], spot)
        r = e.roth(lambda: t.book(q, still(n), puts=Q)); a = r["done"][0]; self.assertEqual(a[0], d[1]); self.assertAlmostEqual(a[2], (3.0 - 1.2 - 2 * t.f.FEE) / 100); self.assertLessEqual(t.f.num(far) - t.f.num(a[1]), 45); base = e.roth(lambda: t.book(q, still(n))); self.assertAlmostEqual(r["net"] - base["net"], 0.3 * base["v"][1] * a[2] * (1 - C) / (1 + C), places=2)
        x = e.roth(lambda: t.book(q, still(n, s=[i < 10 for i in range(n)]), puts=Q)); self.assertEqual(x["done"][0][1], d[10]); self.assertLess(x["done"][0][2], 0); y = e.roth(lambda: t.book(q, still(n), puts=Q, late=1)); self.assertEqual(y["done"][0][0], d[2])

    def test_puts_covered_by_cash(self):
        m, w = market(); d = m["d"]; n = len(d); z = [0.0] * n; q = dict(m, **{k: z for k in ("bench", "mom", "lev", "rf", "y")}); spot = dict.fromkeys(d, 100.0); far = (dt.date.fromisoformat(d[1]) + dt.timedelta(120)).isoformat(); half = dict(sleeve=0.5, cash=0.3)
        for end, sign in ((1.0, 1), (9.0, -1)):
            Q = t.f.Chain([(x, far, "p", 95.0, 3.0 if i < 30 else end, 3.2 if i < 30 else end + 0.2) for i, x in enumerate(d) if x <= far], spot); a, b = (e.roth(lambda: t.book(q, still(n), puts=x, **half)) for x in (None, Q)); gain = 3.0 - end - 0.2 - 2 * t.f.FEE; self.assertGreater(gain * sign, 0); self.assertAlmostEqual(b["net"] - a["net"], 3000 * (1 - C) / 95 * gain * (1 - C), places=4)          # shares x strike = the bills
        self.assertAlmostEqual(a["net"], 10000 * (0.7 / (1 + C) * (1 - C) + 0.3 * (1 - C) ** 2), places=4)

    def test_pass_rule(self):
        r = {k: {"net": x, "mdd": -.4} for k, x in ((t.CX, 1), (t.LOW, 2), (t.HEDGE, 3), (t.NEW, 1.5))}; h = {k: (x["net"], .22, 0) for k, x in r.items()}; self.assertEqual([t.misses(k, [h, h], [r, r]) for k in (t.LOW, t.HEDGE, t.NEW)], [[], [], ["no better than LowTax"]]); h[t.LOW] = (2, .23, 0); self.assertEqual(t.misses(t.LOW, [h, h], [r, r]), ["falls"])


if __name__ == "__main__":
    unittest.main()
