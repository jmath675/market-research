import datetime as dt, json, os, sys, unittest, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine as e
import stocks as s


def days(a, n):
    out, d = [], dt.date.fromisoformat(a)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(1)
    return out


def bars(cal, px, div=None):
    return {"d": list(cal), "o": list(px), "c": list(px), "v": [100] * len(cal), "div": div or {}}


class Lists(unittest.TestCase):
    def test_assign(self):
        cal = days("2020-01-01", 100); a, b = cal[10], cal[59]; full = set(cal)
        iv = {"CUR": [("2000-01-01", "")], "OLD": [("2000-01-01", b)], "GONE": [(a, b)], "HALF": [(a, b)], "OK": [(a, b)], "REUSED": [(a, b)], "PAST": [("2000-01-01", "2010-01-01")]}
        got = {t: f for t, _, _, f in s.assign(iv, {"OLD": "NEW", "REUSED": ""}, {"CUR": full, "NEW": full, "HALF": set(cal[:40]), "OK": set(cal[:60]), "REUSED": full, "OLD": full}, cal)}
        self.assertEqual(got, {"CUR": "CUR", "OLD": "NEW", "GONE": None, "HALF": None, "OK": "OK", "REUSED": None})
        self.assertEqual(s.needed(iv, {"OLD": "NEW", "REUSED": ""}), ["CUR", "GONE", "HALF", "NEW", "OK", "OLD", "REUSED"])

    def test_real_lists(self):
        iv, tmap = s.read_lists(); n = sum(any(a < "2020-06-01" and (not b or b >= "2020-06-01") for a, b in xs) for xs in iv.values())
        self.assertTrue(495 <= n <= 510, n); self.assertEqual(tmap["FB"], "META"); self.assertEqual(tmap["STI"], "")

    def test_member_from_the_day_after_to_the_last_day(self):
        cal = days("2020-01-01", 20); m = s.Market({"A": bars(cal, [1.0] * 20)}, [("A", cal[5], cal[9], "A")], cal)
        self.assertEqual([i for i in range(20) if m.members(i)], [6, 7, 8, 9])


class Download(unittest.TestCase):
    def test_parse_and_errors(self):
        t = [int(dt.datetime(2020, 1, d, 14, 30, tzinfo=dt.timezone.utc).timestamp()) for d in (2, 3, 6)]
        text = json.dumps({"chart": {"result": [{"timestamp": t, "events": {"dividends": {"x": {"date": t[1], "amount": 0.5}}},
                                                "indicators": {"quote": [{"open": [1, 2, 3], "close": [1, None, 3], "volume": [5, 5, None]}]}}]}})
        self.assertEqual(s.parse(text, "2020-01-07"), {"d": ["2020-01-02", "2020-01-06"], "o": [1, 3], "c": [1, 3], "v": [5, 0], "div": {"2020-01-03": 0.5}})
        self.assertEqual(s.parse(text, "2020-01-06")["d"], ["2020-01-02"])                # today is not finished
        def get(u):
            if "/GONE?" in u or "/BUSY?" in u:
                raise urllib.error.HTTPError(u, 404 if "GONE" in u else 429, "", {}, None)
            return text
        got, unknown, failed = s.download(["A", "GONE", "BUSY"], get, rate=1000)
        self.assertEqual((list(got), unknown, failed), (["A"], ["GONE"], [("BUSY", "HTTP 429")]))


class Book(unittest.TestCase):
    def setUp(self):
        self.cal = days("2020-01-01", 600)

    def market(self, px, div=None, cut=None, rows=None):
        b = {t: bars(self.cal[:(cut or {}).get(t, 600)], x[:(cut or {}).get(t, 600)], (div or {}).get(t)) for t, x in px.items()}
        return s.Market(b, rows or [(t, "2019-01-01", "", t) for t in px], self.cal)

    def test_hold_by_hand(self):
        m = self.market({"A": [10.0] * 300 + [20.0] * 300}, div={"A": {self.cal[100]: 1.0}}); C, u = e.COST, e.E / (1 + e.COST) / 10
        x = s.simulate(m, s.hold("A"), self.cal[0]); sale, cash = u * 20 * (1 - C), u * 1.0 * (1 - e.LT)
        self.assertAlmostEqual(x["net"], cash + sale - e.LT * (sale - e.E), places=4); self.assertAlmostEqual(x["vals"][-1], cash + u * 20, places=4)
        r = e.roth(lambda: s.simulate(m, s.hold("A"), self.cal[0])); self.assertAlmostEqual(r["net"], u + sale, places=4)

    def test_trades_at_the_next_open(self):
        m = self.market({"A": [10.0] * 50 + [20.0] * 550}); buy = lambda v: {"A": 1.0} if v.date == self.cal[49] else None
        self.assertAlmostEqual(e.roth(lambda: s.simulate(m, buy, self.cal[0]))["net"], e.E * (1 - e.COST) / (1 + e.COST), places=4)       # the jump is missed

    def test_dead_stock_is_sold_at_its_last_price(self):
        m = self.market({"A": [10.0] * 600, "B": [10.0] * 600}, cut={"B": 100}); x = e.roth(lambda: s.simulate(m, s.hold("B"), self.cal[0]))
        self.assertAlmostEqual(x["net"], e.E * (1 - e.COST) / (1 + e.COST), places=4); self.assertEqual(x["trades"], 2)

    def test_tax_is_paid_by_selling(self):
        m = self.market({"A": [10.0] * 50 + [30.0] * 550, "B": [10.0] * 600}); go = lambda v: {"A": 1.0} if v.date == self.cal[0] else {"B": 1.0} if v.date == self.cal[60] else None
        x = s.simulate(m, go, self.cal[0]); r = e.roth(lambda: s.simulate(m, go, self.cal[0])); i = next(k for k, d in enumerate(self.cal) if d[:4] == "2021") - 1
        self.assertAlmostEqual(x["vals"][i] / r["vals"][i], 1 - e.ST * (r["vals"][i] - e.E) / r["vals"][i], places=2); self.assertGreater(min(x["vals"]), 0)

    def test_weights_checked(self):
        with self.assertRaises(ValueError):
            s.simulate(self.market({"A": [10.0] * 600}), lambda v: {"A": 1.5}, self.cal[0])

    def test_no_look_ahead(self):
        """Changing every price after session k leaves each line's signals up to k as they were."""
        import random
        rng = random.Random(1); px = {}
        for t in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            x = [50.0]
            for _ in range(599):
                x.append(x[-1] * (1 + rng.gauss(0, 0.02)))
            px[t] = x
        k = 450; other = {t: x[:k + 1] + [q * rng.uniform(0.2, 5) for q in x[k + 1:]] for t, x in px.items()}; a, b = self.market(px), self.market(other)
        for name, make in s.LINES.items():
            f, g = make(), make(); xs = [f(s.View(a, i)) for i in range(260, k + 1)]; self.assertEqual(xs, [g(s.View(b, i)) for i in range(260, k + 1)], name); self.assertTrue(any(xs), name)

    def test_report(self):
        cal = days("2017-11-01", 600); m = s.Market({t: bars(cal, [10.0 + i * k for i in range(600)]) for t, k in (("VOO", .01), ("RSP", .01), ("A", .02), ("B", .0))},
                                                    [("A", "2000-01-01", "", "A"), ("B", "2000-01-01", "", "B"), ("C", "2000-01-01", "2018-06-01", None)], cal)
        txt = s.report(m, ["all"]); self.assertIn("2017 2 of 3", txt); self.assertIn("(1 former members", txt); self.assertIn("): C", txt)
        top, _, example, roth = [x.strip() for x in txt.splitlines()[2].split("|")][1:5]; self.assertTrue(top < example < roth, txt)

    def test_view_and_young_stock(self):
        m = self.market({"A": [float(i + 1) for i in range(600)]}); v = s.View(m, 9)
        self.assertEqual(v.closes("A", 3), [8.0, 9.0, 10.0]); self.assertIsNone(v.closes("A", 11)); self.assertIsNone(v.closes("NONE", 2)); self.assertEqual(v.members(), ["A"])


if __name__ == "__main__":
    unittest.main()
