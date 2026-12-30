import datetime as dt, os, random, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare as c
import def281 as t
import engine as e


def market(first, last, seed=1):
    rng = random.Random(seed); d, x = [], dt.date(first, 1, 1)
    while x.year <= last:
        if x.weekday() < 5:
            d.append(x)
        x += dt.timedelta(1)
    n = len(d); b = [rng.gauss(0.0004, 0.01) for _ in d]
    return {"d": [x.isoformat() for x in d], "day": d, "bench": b, "mom": [x + rng.gauss(0.0001, 0.003) for x in b], "lev": [2 * x for x in b], "rf": [0.0001] * n, "y": [0.0001] * n, "def": [0.6 * x for x in b]}


def flips(n, seed, p=0.02):
    rng, x, out = random.Random(seed), False, []
    for _ in range(n):
        x ^= rng.random() < p; out.append(x)
    return out


class Test281(unittest.TestCase):
    def setUp(self):
        self.m = e.join(market(2000, 2005), [(2001, 2006)]); self.n = len(self.m["d"]); self.w = {"s": flips(self.n, 1), "o": flips(self.n, 2), "b": flips(self.n, 3)}

    def test_same_as_engine_without_a_refuge(self):
        """Never away: engine.account to the cent, with and without tax."""
        no = [False] * self.n; f = lambda: account_pair(self.m, self.w, no)
        for a, b in (f(), e.roth(f)):
            self.assertAlmostEqual(a["net"], b["net"], places=6); self.assertEqual(a["trades"], b["trades"]); self.assertAlmostEqual(a["mdd"], b["mdd"], places=9)

    def test_refuge_that_pays_bills_is_like_bills(self):
        m = dict(self.m, y=[0.0] * self.n, ref=self.m["rf"]); a, b = e.roth(lambda: (t.account(m, self.w, self.w["o"], "ref"), e.account(dict(m, want={"sleeve": self.w["s"], "core_out": self.w["o"]}), "mom", 0.7, sleeve=True, core_out=True)))
        self.assertAlmostEqual(a["net"] / b["net"], 1, places=3); self.assertGreater(a["trades"], 20)

    def test_refuge_by_hand(self):
        """Roth: in the refuge from the close of row 10 to the close of row 20, so it earns rows 11 to 20."""
        z = [0.0] * self.n; m = dict(self.m, bench=z, mom=z, lev=z, rf=z, y=z, ref=[0.01] * self.n); w = {"s": z and [False] * self.n}
        x = e.roth(lambda: t.account(m, w, [10 <= i < 20 for i in range(self.n)], "ref")); C = e.COST; core = 0.7 * e.E / (1 + C) * ((1 - C) / (1 + C)) ** 2 * 1.01 ** 10 * (1 - C)
        self.assertAlmostEqual(x["net"], core + 0.3 * e.E * (1 - C) ** 2, places=5)

    def test_tax_on_leaving(self):
        """A gain on the core is taxed in the year it goes to the refuge."""
        z = [0.0] * self.n; m = dict(self.m, bench=z, mom=[0.0, 1.0] + z[2:], lev=z, rf=z, y=z, ref=z); w = {"s": [False] * self.n}; go = lambda: t.account(m, w, [i >= 5 for i in range(self.n)], "ref")
        self.assertAlmostEqual((e.roth(go)["net"] - go()["net"]) / (0.7 * e.E * e.ST), 1, places=1)

    def test_no_look_ahead(self):
        """Other prices and claims after a date leave every line's value up to it as it was."""
        full = market(1999, 2005); z = [(random.Random(i // 60).random() * 0.5, random.Random(i // 60 + 9).random() * 0.15) for i in range(len(full["d"]))]; k = 1200; rng = random.Random(5)
        alt = {q: v if q in ("d", "day") else v[:k + 1] + [x + rng.gauss(0, 0.02) for x in v[k + 1:]] for q, v in full.items()}; z2 = z[:k + 1] + [(0.9, 0.0)] * (len(z) - k - 1); r = []
        for f, zz in ((full, z), (alt, z2)):
            m = e.join(f, [(2001, 2006)]); r.append({q: x["v"][:m["d"].index(full["d"][k]) + 1] for q, x in t.lines(m, t.at(f, m, t.signals(f["bench"], zz))).items()})
        self.assertEqual(r[0], r[1]); self.assertGreater(len(r[0][t.OUT]), 500)

    def test_bad_economy_covers_the_bills_signal(self):
        full = market(1999, 2005); z = [(0.3, 0.0) if 700 < i < 1000 else (0.0, 0.1) for i in range(len(full["d"]))]; s = t.signals(full["bench"], z)
        self.assertTrue(all(b for o, b in zip(s["o"], s["b"]) if o)); self.assertEqual([i for i, b in enumerate(s["b"]) if b], list(range(701, 1000)))

    def test_basket(self):
        full = {"d": ["2020-01-01", "2020-01-02", "2020-01-03"], "day": [dt.date(2020, 1, x) for x in (1, 2, 3)], "bench": [0, 0.5, 0.7]}; ind = {"A": {"2020-01-02": 0.01}, "B": {"2020-01-02": 0.03}}
        x = t.basket(full, ind, ("A", "B")); self.assertAlmostEqual(x[1], 0.02 - t.FEE / 365); self.assertEqual(x[2], 0.7)

    def test_whole_study(self):
        full = market(1945, 2024); rng = random.Random(3); ind = {k: {d: 0.7 * b + rng.gauss(0, 0.004) for d, b in zip(full["d"], full["bench"])} for k in t.INDUSTRIES}; z = [(0.3, 0.0) if i % 2000 < 300 else (0.0, 0.1) for i in range(len(full["d"]))]
        keep = t.INDUSTRIES; t.INDUSTRIES = ["NoDur", "Utils", "Hlth", "Money"]
        try:
            V = t.study(full, ind, z, 4, None)
        finally:
            t.INDUSTRIES = keep
        self.assertTrue(any(x.startswith("DefOut: ") for x in V)); self.assertTrue(any("| retired |" in x for x in V)); self.assertTrue(any("best: " in x for x in V))

    def test_verdict(self):
        good = {"net": 2.0, "mdd": -0.4}; base = {"net": 1.0, "mdd": -0.4}; sets = {"training": {t.CX: base, t.OUT: good}}; hist = {252: {t.CX: (1, 0.2, 0), t.OUT: (2, 0.25, 1)}}
        self.assertEqual(t.verdict(t.OUT, sets, hist, 0.9), []); self.assertEqual(t.verdict(t.OUT, sets, hist, 0.8), ["luck"]); self.assertEqual(len(t.verdict(t.OUT, {"training": {t.CX: good, t.OUT: base}}, {252: {t.CX: (2, 0.1, 0), t.OUT: (1, 0.1, 1)}}, 1)), 2)


def account_pair(m, w, no):
    return t.account(m, w, no, "def"), e.account(dict(m, want={"sleeve": w["s"]}), "mom", 0.7, sleeve=True)


if __name__ == "__main__":
    unittest.main()
