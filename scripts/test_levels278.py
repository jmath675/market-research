import datetime as dt, os, random, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import levels278 as g
from test_engine import flat, raw

e = g.e; C = e.COST; F = g.FEE


def made():
    m = e.build(*raw(seed=5)); return m, [(0.3, 0.0) if i % 900 > 700 else (0.0, 0.1) for i in range(len(m["d"]))]


def quiet(n, **kw):
    m = flat(n, **kw); m.setdefault("y", [0.0] * n); return m


class T(unittest.TestCase):
    def test_levels_agree_with_b7claims(self):
        f, z = made(); s = g.signals(f["bench"], z); self.assertTrue(all((k == 0) == a and (k == 2) == b for k, a, b in zip(s["3"], s["s"], s["o"])))
        self.assertTrue(all((a == 3) == (k == 2) == (b == 5) and (a == 2) == (k == 1) == (b in (3, 4)) and (a == 0) == (b in (0, 1)) for k, a, b in zip(s["3"], s["4"], s["6"]))); self.assertGreater(min(s["4"].count(j) for j in (0, 1, 3)), 50)
        strong = [q and x[1] >= 0.07 for q, x in zip(e.sleeve_signal(f["bench"]), z)]; self.assertGreater(sum(a == 0 and q for a, q in zip(s["4"], strong)), 0.95 * sum(strong))

    def test_levels_by_hand(self):
        calm, mid, wild = [0.001, -0.0005], [0.012, -0.011], [0.035, -0.034]; r = calm * 150 + mid * 30 + calm * 60 + wild * 20; s = g.signals(r, [(0.0, 1.0)] * len(r)); self.assertEqual((s["6"][299], s["4"][299]), (0, 0)); self.assertEqual((s["6"][355], s["4"][355]), (1, 0)); self.assertEqual((s["6"][479], s["4"][479]), (0, 0)); self.assertIn(s["6"][-1], (3, 4)); self.assertEqual(s["4"][-1], 2)
        down = [0.001] * 250 + [-0.004] * 60; s = g.signals(down, [(0.0, 1.0)] * 250 + [(0.3, 0.0)] * 60); self.assertEqual((s["3"][-1], s["4"][-1], s["6"][-1]), (2, 3, 5)); s = g.signals(down, [(0.0, 1.0)] * 310); self.assertEqual((s["3"][-1], s["4"][-1], s["6"][-1]), (0, 1, 2))

    def test_book_without_changes_is_the_engine_account(self):
        f, _ = made(); m = e.join(f, [(2002, 2011)]); n = len(m["d"]); a, b = g.book(m, [0] * n, g.T3), e.account(dict(m, want={"sleeve": [True] * n}), "mom", 0.7, sleeve=True); self.assertAlmostEqual(a["net"], b["net"], places=4); self.assertAlmostEqual(a["mdd"], b["mdd"], places=8)

    def test_book_all_out_and_back_is_the_engine_account(self):
        f, z = made(); m = e.join(f, [(2002, 2011)]); w = g.rows(f, m, g.signals(f["bench"], z)); lv = [2 if o else 0 for o in w["o"]]; b = e.account(dict(m, want={"sleeve": [not o for o in w["o"]], "core_out": w["o"]}), "mom", 0.7, sleeve=True, core_out=True); a = g.book(m, lv, g.T3); self.assertAlmostEqual(a["net"] / b["net"], 1, delta=0.03); self.assertGreater(a["trades"], 1)

    def test_a_level_change_by_hand(self):
        m = quiet(6, lev={2: 1.0}); r = e.roth(lambda: g.book(m, [1, 1, 1, 0, 0, 0], g.T4)); u = 1 / (1 + C); t = 3000 * u * 2 + 7000 * u; sold = 7000 * u - t / 2; self.assertAlmostEqual(r["v"][2], t); self.assertAlmostEqual(r["v"][-1], t - sold + sold * (1 - C) * u); self.assertEqual(r["trades"], 1)
        r = e.roth(lambda: g.book(m, [1, 1, 1, 3, 3, 3], g.T4)); self.assertAlmostEqual(r["v"][-1], t * (1 - C) ** 2); taxed = g.book(m, [1, 1, 1, 3, 3, 3], g.T4); self.assertAlmostEqual(taxed["net"], t * (1 - C) ** 3 - e.ST * (t * (1 - C) - 10000), places=6)

    def chain(self, m, price, spot=100.0, expiry=45):
        x = (m["day"][0] + dt.timedelta(expiry)).isoformat(); y = (m["day"][0] + dt.timedelta(expiry + 35)).isoformat(); return g.Quotes([(d, q, k, *price(i, q == x)) for i, d in enumerate(m["d"]) for q in (x, y) for k in (95.0, 100.0, 105.0) if d <= q], {d: spot for d in m["d"]})

    def test_options_by_hand(self):
        m = quiet(20); Q = self.chain(m, lambda i, near: (2.0, 2.0) if i < 10 else (6.0, 6.0)); r = e.roth(lambda: g.book(m, [0] * 20, g.T3, Q, g.SHORT, 0.03)); self.assertEqual(r["done"][0][2][1], 100.0); self.assertAlmostEqual(r["done"][0][3], (6 - F) / (2 + F) - 1); self.assertAlmostEqual(r["v"][12] - r["v"][5], 4 * 0.03 * 10000 * 1 / (2 + F), delta=2.0)
        r = e.roth(lambda: g.book(m, [0] * 5 + [1] * 15, g.T3, Q, g.SHORT, 0.03)); self.assertEqual([(q[0], q[1]) for q in r["done"]], [(m["d"][0], m["d"][5])]); r = e.roth(lambda: g.book(m, [0] * 5 + [1] * 15, g.T3, Q, g.SHORT, 0.03, 1)); self.assertEqual(r["done"][0][1], m["d"][6])

    def test_options_roll_and_losses_are_limited_to_the_part(self):
        m = quiet(60); Q = self.chain(m, lambda i, near: (2.0, 2.0) if i < 30 or not near else (0.01, 0.01)); r = e.roth(lambda: g.book(m, [0] * 60, g.T3, Q, g.SHORT, 0.03)); self.assertEqual(r["done"][0][1], m["d"][30]); self.assertEqual(r["done"][1][0], m["d"][30]); self.assertGreater(r["mdd"], -0.045); self.assertLess(r["mdd"], -0.025)

    def test_no_look_ahead(self):
        f, z = made(); k = 1500; h = {x: list(v) for x, v in f.items()}; rng = random.Random(1)
        for i in range(k, len(z)):
            for s in ("bench", "mom", "lev"):
                h[s][i] = rng.gauss(0, 0.02)
        z2 = z[:k] + [(0.3, 0.0)] * (len(z) - k); b = [(2002, 2011)]; x, y = e.join(f, b), e.join(h, b); at = x["d"].index(f["d"][k]); p, q = (g.both(lambda: g.lines(a, g.rows(a0, a, g.signals(a0["bench"], c)))) for a, a0, c in ((x, f, z), (y, h, z2)))
        for t in p:
            for s in p[t]:
                self.assertEqual(p[t][s]["v"][:at], q[t][s]["v"][:at], s); self.assertNotEqual(p[t][s]["v"][-1], q[t][s]["v"][-1])

    def test_window(self):
        m = quiet(10); w = g.window(m, m["d"][3], m["d"][6]); self.assertEqual((w["d"], len(w["mom"]), len(w["want"]["sleeve"])), (m["d"][3:7], 4, 4)); self.assertEqual(g.window(m, m["d"][3])["d"], m["d"][3:]); self.assertEqual(len(g.book(w, [0] * 4, g.T3)["v"]), 4)

    def test_pass_rule(self):
        h = {g.CX: (100, 0.22, 0), "k": (120, 0.22, 0)}; s = {g.CX: {"net": 1, "mdd": 0}, "k": {"net": 2, "mdd": -0.5}}; self.assertEqual(g.misses("k", [h, h], [s, s]), []); self.assertEqual(g.misses("k", [h, dict(h, k=(90, 0.3, 0))], [s, dict(s, k={"net": 1, "mdd": -0.6})]), ["money", "drop", "median", "falls"])
        self.assertTrue(all(abs(sum(t) - 1) < 1e-9 for t in (g.T4[0], g.T4[1], g.T6[0], g.T6[1], g.T6[2])))


if __name__ == "__main__":
    unittest.main()
