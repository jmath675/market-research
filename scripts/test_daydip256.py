import contextlib, copy, datetime as dt, io, json, os, sys, tempfile, unittest
from zoneinfo import ZoneInfo
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import daydip256 as x

DAYS = ["2026-12-%02d" % k for k in range(11, 31)] + ["2027-01-04", "2027-01-05"]


def world():
    n = len(DAYS); flat = lambda: {"o": [100.0] * n, "h": [101.0] * n, "l": [99.0] * n, "c": [100.0] * n}
    D = {s: flat() for s in ["QQQ"] + x.SECTORS}; D["VIX"] = [15.0] * n; D["d"] = list(DAYS)
    return D, {s: {d: (100.0, 101.0) for d in DAYS} for s in ["QQQ"] + x.SECTORS}, {s: {d: (100.0, 0.0) for d in DAYS} for s in ("VOO", "SGOV")}


class Rules(unittest.TestCase):
    def test_each_rule(self):
        D, _, _ = world(); i = 20; q = D["QQQ"]
        self.assertEqual([x.fund(r, D, i) for r in x.RULES], [None] * 4)
        q["c"][19] = 99.3; self.assertEqual(x.fund("Weak close", D, i), "QQQ"); q["c"][19] = 99.5; self.assertIsNone(x.fund("Weak close", D, i))
        q["c"][16:20] = [100, 99.9, 99.8, 99.7]; self.assertEqual(x.fund("Three down", D, i), "QQQ"); q["c"][18] = 99.95; self.assertIsNone(x.fund("Three down", D, i))
        D["VIX"][19] = 19.0; self.assertEqual(x.fund("Fear spike", D, i), "QQQ"); D["VIX"][19] = 18.0; self.assertIsNone(x.fund("Fear spike", D, i))
        D["XLE"]["o"][i] = 98.9; D["XLU"]["o"][i] = 98.0; self.assertEqual(x.fund("Sector gap fade", D, i), "XLU")

    def test_only_data_known_at_the_time(self):
        D, _, _ = world(); i = 20; D["QQQ"]["c"][16:20] = [100, 99.9, 99.8, 99.1]; D["VIX"][19] = 25.0; D["XLE"]["o"][i] = 98.0; was = [x.fund(r, D, i) for r in x.RULES]
        self.assertEqual(was, ["QQQ", "QQQ", "XLE", "QQQ"]); E = copy.deepcopy(D)
        for s in ["QQQ"] + x.SECTORS:                                                # change everything after the open of session i
            for k in "ohlc":
                E[s][k][i + (k == "o"):] = [7.0] * (len(DAYS) - i - (k == "o"))
        E["VIX"][i:] = [99.0] * (len(DAYS) - i); self.assertEqual([x.fund(r, E, i) for r in x.RULES], was)


class Prices(unittest.TestCase):
    def test_intraday(self):
        at = lambda d, hm: int(dt.datetime.fromisoformat("%sT%s:00" % (d, hm)).replace(tzinfo=ZoneInfo("America/New_York")).timestamp())
        bars = [("2027-01-04", "09:30", 1), ("2027-01-04", "09:35", 2), ("2027-01-04", "15:55", 3), ("2027-01-04", "16:00", 9),
                ("2026-11-27", "09:35", 4), ("2026-11-27", "12:55", 5), ("2026-11-27", "13:00", 9), ("2027-01-05", "09:35", 6), ("2027-01-05", "15:50", 7), ("2027-07-06", "09:35", 8), ("2027-07-06", "15:55", 9)]
        t = json.dumps({"chart": {"result": [{"timestamp": [at(d, h) for d, h, _ in bars], "indicators": {"quote": [{"open": [p for _, _, p in bars]}]}}]}})
        self.assertEqual(x.intraday(t), {"2027-01-04": (2, 3), "2026-11-27": (4, 5), "2027-07-06": (8, 9)})


class Log(unittest.TestCase):
    def test_money(self):
        r = {"SGOV": "0.01", "Weak close real": "0.03", "Three down real": "", "Sector gap fade real": "-0.01"}
        self.assertAlmostEqual(x.line([r], x.RULES[:3], " real", 0.0)[0], 10000 * 1.01 * (1 + 0.02 / 3)); k = (1 - .0002) / (1 + .0002)
        self.assertAlmostEqual(x.line([r], ["Weak close"], " real", .0002)[0], 10000 * 1.01 * 1.03 * k)

    def test_append_only_and_missing_prices(self):
        D, five, held = world(); D["QQQ"]["c"][19] = 99.1                             # Weak close trades on 2027-01-04
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            gone = five["QQQ"].pop("2027-01-04"); self.assertEqual(x.update(t, D, five, held), [])
            self.assertIn("WARNING: 2 sessions from 2027-01-04", open(t + "/status.txt").read())
            five["QQQ"]["2027-01-04"] = gone; add = x.update(t, D, five, held); self.assertEqual([r["date"] for r in add], DAYS[-2:])
            self.assertEqual((add[0]["Weak close fund"], add[0]["Weak close open"], add[0]["Weak close real"]), ("QQQ", "0.000000", "0.010000"))
            log = open(t + "/log.csv").read(); five["QQQ"]["2027-01-04"] = (1.0, 9.0); self.assertEqual(x.update(t, D, five, held), []); self.assertEqual(open(t + "/log.csv").read(), log)
            s = open(t + "/status.txt").read(); self.assertIn("Weak close | $10096", s); self.assertIn("Mix3 (judged) | $10032", s); self.assertNotIn("WARNING", s)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
