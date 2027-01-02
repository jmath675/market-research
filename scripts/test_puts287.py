import contextlib, io, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import puts287 as s

FEE = s.f.FEE


def chain(day, bid, ask, price=100.0, exp="270430"):
    q = lambda b, a, d=day: {"latestQuote": {"t": d + "T20:59:59.1Z", "bp": b, "ap": a}}; return s.parse({"SPY%sP00095000" % exp: q(bid, ask), "SPY%sC00095000" % exp: q(9, 9.1), "SPYX%sP00095000" % exp: q(1, 1.1), "SPY%sP00060000" % exp: q(1, 1.1, "2026-11-02"), "SPY%sP00061000" % exp: {}}, "SPY", {day: price})


class T(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(chain("2026-12-31", 3.0, 3.1), ("2026-12-31", 100.0, [("2026-12-31", "2027-04-30", "p", 95.0, 3.0, 3.1)])); self.assertEqual(s.parse({"SPY270430P00095000": {"latestQuote": {"t": "2027-01-04T21:00:00Z", "bp": 1, "ap": 2}}}, "SPY", {"2026-12-31": 1.0}), ("", 0.0, []))          # no close for that day yet

    def test_sell_hold_and_close(self):
        a = s.step(None, "SPY", *chain("2026-12-31", 3.0, 3.1), True); self.assertEqual((a["expiry"], a["strike"], a["days_left"]), ("2027-04-30", "95", 120)); self.assertAlmostEqual(float(a["premium"]), 100 * (3 - FEE) / 95, places=3)
        b = s.step(a, "SPY", *chain("2027-02-01", 1.0, 1.2), True); self.assertEqual((b["closed"], b["expiry"]), ("", "2027-04-30")); self.assertAlmostEqual(float(b["profit"]), 100 * (3 - FEE - 1.1) / 95, places=2)
        for day, on in (("2027-03-16", True), ("2027-02-01", False)):                       # 45 days left, or B7claims leaves
            c = s.step(b, "SPY", *chain(day, 1.0, 1.2), on); self.assertAlmostEqual(float(c["closed"]), 100 * (3 - 1.2 - 2 * FEE) / 95, places=2); self.assertEqual(c["expiry"], "")
        self.assertEqual(s.step(a, "SPY", "2027-02-01", 100.0, [], True)["profit"], a["profit"]); self.assertAlmostEqual(float(s.step(a, "SPY", "2027-05-03", 90.0, [], True)["closed"]), float(a["premium"]) - 100 * 5 / 95, places=2); self.assertEqual(s.step(None, "SPY", *chain("2026-12-31", 3.0, 3.1), False)["expiry"], "")

    def test_the_10_percent_line(self):
        q = lambda b: {"latestQuote": {"t": "2027-01-04T20:59:59Z", "bp": b, "ap": b + 0.1}}; Q = s.parse({"IWM270504P00095000": q(3.0), "IWM270504P00090000": q(2.0)}, "IWM", {"2027-01-04": 100.0}); self.assertEqual([s.step(None, k, *Q, True)["strike"] for k in ("IWM", "IWM10")], ["95", "90"])
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            keep = s.invested; s.invested = lambda *a: True
            try:
                self.assertEqual(s.update(t, {"IWM": Q}, {}, []), 2); self.assertEqual(s.update(t, {"IWM": Q}, {}, []), 0); self.assertIn("IWM10 | 2027-01-04 | 0", open(os.path.join(t, "status.txt")).read())
            finally:
                s.invested = keep

    def test_signal_uses_only_closes_before_the_session(self):
        d = ["%d-%02d-%02d" % (y, m, x) for y in (2025, 2026) for m in range(1, 13) for x in range(1, 28)]; idx = {q: 100 + i * 0.1 for i, q in enumerate(d)}; claims = [("2020-01-04", 200.0), ("2020-01-11", 200.0)] + [(q, 200.0) for q in d[::7]]; last = d[-1]
        self.assertTrue(s.invested(idx, claims, last)); idx[last] = 1.0; self.assertTrue(s.invested(idx, claims, last))

    def test_log_is_append_only_without_prices(self):
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            keep = s.invested; s.invested = lambda *a: True
            try:
                run = lambda day, *q: s.update(t, {"SPY": chain(day, *q)}, {}, []); self.assertEqual(run("2026-12-30", 3.0, 3.1), 0); self.assertEqual(run("2026-12-31", 3.0, 3.1), 1); self.assertEqual(run("2026-12-31", 9.0, 9.1), 0); one = open(os.path.join(t, "log.csv")).read(); self.assertEqual(run("2027-01-04", 2.0, 2.1), 1); two = open(os.path.join(t, "log.csv")).read(); self.assertTrue(two.startswith(one)); self.assertNotIn("100.0", two); self.assertIn("SPY | 2027-01-04 | 0 | - | - | 2027-04-30, 116 days left", open(os.path.join(t, "status.txt")).read())
            finally:
                s.invested = keep


if __name__ == "__main__":
    unittest.main()
