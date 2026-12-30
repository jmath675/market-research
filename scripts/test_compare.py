import argparse, contextlib, datetime as dt, io, os, random, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare as c
from test_engine import raw

e = c.e; f, mo, tr, g = raw(26200, 2, dt.date(1926, 7, 1), 0.009); FULL = e.build(f, mo, {k: v for k, v in tr.items() if k >= "1988-01-04"}, g)


class T(unittest.TestCase):
    def test_strategies(self):
        m = e.join(FULL, [(2003, 2008)]); x = c.every(m); self.assertEqual(len(x), 2 * len(c.STRATEGIES) + 1); self.assertEqual(x["after tax", "B7"][0], e.account(m, "mom", 0.7, sleeve=True)["net"])
        self.assertLess(x["after tax", "SSO"][1], x["after tax", "S&P 500"][1]); self.assertGreater(x["Roth", "B7"][0], x["after tax", "B7"][0]); self.assertNotIn(("after tax", "StopJan3"), x)
        z = c.every(dict(m, bench=m["bench"][:1] + [0.1] + m["bench"][2:])); self.assertNotEqual(z["after tax", "Mix 60/20/20"], x["after tax", "Mix 60/20/20"]); self.assertEqual(z["after tax", "A6"], x["after tax", "A6"])

    def test_draw(self):
        ix = [list(range(300)), list(range(300, 900))]; last = {299: 0, 899: 300}
        for piece in (252, 1260):
            x = c.draw(ix, 5000, random.Random(1), piece); self.assertEqual(len(x), 5000); self.assertTrue(all(x[i + 1] == last.get(x[i], x[i] + 1) for i in range(4999) if (i + 1) % piece))
        x, seen = c.draw(ix, 252 * 8000, random.Random(5), 252), [0] * 900
        for i in x:
            seen[i] += 1
        self.assertTrue(all(0.93 < sum(seen[a:z]) / (z - a) / (252 * 8000 / 900) < 1.07 for a, z in ((0, 50), (250, 300), (300, 350), (850, 900))))  # every row equally likely

    def test_histories_cut_only_momentum(self):
        ix, lead = c.pool(FULL); self.assertTrue(all((int(FULL["d"][i][:4]) - 1947) % 10 < 5 and FULL["d"][i] >= "1947" for x in ix for i in x)); c._JOB = FULL, ix, lead, sum("2000-01-01" <= d < "2021-01-01" for d in FULL["d"]), 252
        a = c.one(3); self.assertEqual(a, c.one(3)); self.assertEqual(len(a), 3 * 11); self.assertEqual(a["half", "Roth", "SSO"], a["none", "Roth", "SSO"]); self.assertGreater(a["as before", "Roth", "A6"][0], a["none", "Roth", "A6"][0])

    def test_history_table(self):
        r = lambda v, d: {("half", "Roth", "S&P 500"): (2, -0.1, 0), ("half", "Roth", "B7"): (v, d, 0)}; L = c.history_table([r(1, -0.46), r(3, -0.51), r(4, -0.2), r(5, -0.3)])
        self.assertTrue(L[-1].endswith("| B7 | $4 | $1 | 75% | 50% | 25% | -30%"))

    def test_real_funds_and_run(self):
        px, v = {}, {"mom": 10.0, "lev": 10.0, "up": 10.0}
        for k in v:
            px[k] = {}
            for i, d in enumerate(FULL["d"]):
                v[k] *= 1 + (FULL[k][i] if k != "up" else 3 * FULL["bench"][i]); px[k][d] = (v[k], 0.0)
        a, b = c.every(c.real(FULL, 2016, {"mom": px["mom"], "lev": px["lev"]})), c.every(c.unbroken(FULL, 2016))
        self.assertAlmostEqual(a["after tax", "B7"][0], b["after tax", "B7"][0], places=3); self.assertAlmostEqual(a["Roth", "StopJan3"][1], b["Roth", "StopJan3"][1], places=9)
        keep = e.load_us, e.load_region, e.fetch; e.load_us, e.load_region, e.fetch = lambda: FULL, lambda r: FULL, lambda s, start: px[{"SSO": "lev", "SPMO": "mom", "UPRO": "up"}[s]]
        try:
            with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
                c.cmd_run(argparse.Namespace(dest=t, histories=2, piece=252))
                with open(os.path.join(t, "verdict.txt")) as h:
                    self.assertEqual(h.read().count("\n"), 1 + 3 + 11 + 2 + 2 + 33)
        finally:
            e.load_us, e.load_region, e.fetch = keep


if __name__ == "__main__":
    unittest.main()
