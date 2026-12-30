import datetime as dt, json, os, random, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine as e

D, C = dt.date, e.COST


def raw(n=3000, seed=5, start=D(2001, 1, 1), sd=0.013):
    """Invented inputs for engine.build: factors, momentum, S&P closes with and without dividends."""
    rng, f, m, tr, g, d, a, b = random.Random(seed), {}, {}, {}, {}, start, 100.0, 100.0
    while len(f) < n:
        if d.weekday() < 5:
            k, x = d.isoformat(), rng.gauss(0.0003, sd); f[k] = (x, 0.0001); m[k] = x + rng.gauss(0.0002, 0.004)
            a *= 1 + x + 0.0001; b *= 1 + x + 0.00005; tr[k], g[k] = a, b
        d += dt.timedelta(1)
    return f, m, tr, g


def flat(n, sleeve=None, stop=None, start=D(2001, 1, 1), **kw):
    """n calendar days on which nothing moves, except what `kw` = {series: {row: return}} says."""
    day = [start + dt.timedelta(i) for i in range(n)]; m = {"d": [x.isoformat() for x in day], "day": day, "block": [0] * n, "want": {"sleeve": sleeve or [True] * n, "stop": stop or [False] * n}}
    m.update({k: [kw.get(k, {}).get(i, 0.0) for i in range(n)] for k in ("bench", "mom", "lev", "rf", "y")}); return m


class Data(unittest.TestCase):
    def test_build_by_hand(self):
        f = {"1988-01-04": (0.01, 0.001), "1988-01-05": (0.02, 0.001), "1988-01-07": (0.03, 0.001)}; mom = dict.fromkeys(f, 0.05)
        m = e.build(f, mom, {"1988-01-04": 100, "1988-01-05": 110, "1988-01-07": 121}, {"1988-01-04": 100, "1988-01-05": 109, "1988-01-07": 119.9})
        self.assertAlmostEqual(m["bench"][0], 0.011); self.assertAlmostEqual(m["y"][0], 0.045 / 365)                   # model before the splice
        self.assertAlmostEqual(m["bench"][1], 0.10); self.assertAlmostEqual(m["y"][1], 0.01); self.assertAlmostEqual(m["y"][2], 0.0)  # real closes after it
        self.assertAlmostEqual(m["lev"][2], 0.2 - 0.001 - 0.013 * 2 / 365); self.assertAlmostEqual(m["mom"][2], 0.05 - 0.01 * 2 / 365)
        r = e.build(f, mom, old_yield=0.025, splice="9999"); self.assertAlmostEqual(r["bench"][1], 0.021); self.assertAlmostEqual(r["y"][2], 0.05 / 365)

    def test_fund_returns(self):
        px = {"2020-01-02": (10, 0), "2020-01-03": (11, 0), "2020-01-07": (10.5, 0.5)}; d = ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]
        for a, b in zip(e.fund_returns(px, d, "2020-01-02"), [0, 0, 0.1, 0, 0]):                                      # no trade on the 6th; the 7th only pays a dividend
            self.assertAlmostEqual(a, b)
        self.assertRaises(ValueError, e.fund_returns, px, d, "2020-01-01")

    def test_parse_yahoo(self):
        ts = lambda x: int(dt.datetime.fromisoformat(x + "T14:30:00+00:00").timestamp())
        t = json.dumps({"chart": {"result": [{"timestamp": [ts("2027-01-04"), ts("2027-01-05"), ts("2027-01-06")], "indicators": {"quote": [{"close": [10.0, None, 12.0]}]}, "events": {"dividends": {"1": {"amount": 0.5, "date": ts("2027-01-04")}}}}]}})
        self.assertEqual(e.parse_yahoo(t, "2027-01-06"), {"2027-01-04": (10.0, 0.5)})                                 # an empty close and today's open session are dropped


class Signals(unittest.TestCase):
    def test_latch(self):
        self.assertEqual(e.latch([1, 3, 1, -1, -3, 1], lambda x: x > 2, lambda x: x < -2), [False, True, True, True, False, False])

    def test_sleeve(self):
        up = [0.001] * 300; self.assertTrue(e.sleeve_signal(up)[-1]); self.assertFalse(e.sleeve_signal(up + [-0.005] * 60)[-1])  # below the average by more than 2%
        self.assertFalse(e.sleeve_signal(up + [0.02, -0.018] * 10)[-1])                                               # still above the average, but wild (30%)
        self.assertFalse(e.sleeve_signal(up + [0.02, -0.018] * 10 + [0.014, -0.013] * 10)[-1]); self.assertTrue(e.sleeve_signal(up + [0.02, -0.018] * 10 + [0.001] * 20)[-1])  # 21% is not calm enough yet

    def test_stop(self):
        x = e.stop_signal([0.0, -0.14, -0.02, 0.05, 0.05, 0.0]); self.assertEqual(x, [False, False, True, True, False, False])  # 0.86, 0.843, 0.885, 0.929
        self.assertTrue(e.stop_signal([0.0] + [0.0] * 5 + [-0.2] + [0.0] * 61)[-1]); self.assertFalse(e.stop_signal([0.0] * 6 + [-0.2] + [0.0] * 62)[-1])  # the high leaves the 63-day window

    def test_join_takes_the_previous_real_close(self):
        m = e.build(*raw()); j = e.join(m, [(2003, 2005), (2009, 2011)]); i = next(k for k, x in enumerate(j["d"]) if x[:4] == "2009"); r = m["d"].index(j["d"][i])
        self.assertEqual(j["want"]["sleeve"][i], e.sleeve_signal(m["bench"])[r - 1]); self.assertEqual(j["want"]["stop"][i], e.stop_signal(m["lev"])[r - 1])
        self.assertEqual(j["d"][i - 1][:4], "2004"); self.assertLessEqual((j["day"][i] - j["day"][i - 1]).days, 4); self.assertEqual(sorted({x[:4] for x in j["d"][1:]}), ["2003", "2004", "2009", "2010"])

    def test_nothing_looks_ahead(self):
        f, mo, tr, g = raw(); a = e.join(e.build(f, mo, tr, g), [(2002, 2011)]); cut = sorted(f)[1500]
        for d in f:
            if d >= cut:
                f[d] = (-0.03, 0.0001); mo[d] = 0.04; tr[d] *= 0.5; g[d] *= 0.5
        b = e.join(e.build(f, mo, tr, g), [(2002, 2011)]); k = a["d"].index(cut)
        for v in a["want"]:
            self.assertEqual(a["want"][v][:k + 1], b["want"][v][:k + 1])
        for fn in (lambda m: e.account(m, "bench"), lambda m: e.account(m, "mom", 0.9, bills_target=0.1), lambda m: e.account(m, "mom", 0.7, sleeve=True), e.stop_account):
            x, y = fn(a)["v"], fn(b)["v"]; self.assertEqual(x[:k], y[:k]); self.assertNotEqual(x[-1], y[-1])

    def test_drop_inside_blocks(self):
        self.assertAlmostEqual(e.drop([100, 80, 72, 90], [0, 0, 1, 1]), -0.2); self.assertEqual(e.cuts([0, 0, 1, 1, 1]), [(0, 1), (1, 4)])  # 100 to 72 spans two blocks


class Tax(unittest.TestCase):
    def test_oldest_lot_first_and_one_year(self):
        L = e.Lots(); L.buy("x", D(2020, 1, 1), 100 * (1 + C), 1.0); L.buy("x", D(2020, 12, 1), 200 * (1 + C), 2.0); L.sell("x", D(2021, 1, 2), 150, 3.0)
        self.assertAlmostEqual(L.lt, 100 * (3 * (1 - C) - (1 + C))); self.assertAlmostEqual(L.st, 50 * (3 * (1 - C) - 2 * (1 + C))); self.assertAlmostEqual(L.units("x"), 50)
        L = e.Lots(); L.buy("x", D(2021, 1, 1), 100, 1.0); L.sell("x", D(2022, 1, 1), 10, 2.0); self.assertGreater(L.st, 0); self.assertEqual(L.lt, 0)  # exactly 365 days is short-term

    def test_losses_carry(self):
        L = e.Lots(); L.st, L.lt = -100.0, 40.0; self.assertEqual(L.settle(), 0); self.assertEqual((L.cs, L.cl), (-60, 0))
        L.lt = 100.0; self.assertAlmostEqual(L.settle(), 40 * e.LT); L.st, L.lt = 100.0, -30.0; self.assertAlmostEqual(L.settle(), 70 * e.ST)

    def test_roth_has_no_tax_and_restores_the_rates(self):
        m = flat(800, bench={400: 1.0}); rates = e.ST, e.LT; a, b = e.account(m, "bench"), e.roth(lambda: e.account(m, "bench")); u = e.E / (1 + C); got = 2 * u * (1 - C)
        self.assertAlmostEqual(a["net"], got - e.LT * (got - e.E), places=6); self.assertAlmostEqual(b["net"], got, places=6); self.assertEqual((e.ST, e.LT), rates)

    def test_dividend_taxed_once(self):
        x = e.account(flat(500, bench={100: 0.04}, y={100: 0.04}), "bench"); u = e.E / (1 + C); self.assertAlmostEqual(x["net"], (u + 0.04 * u * (1 - e.LT) / (1 + C)) * (1 - C), places=6)

    def test_bill_interest_is_short_term(self):
        x = e.account(flat(50, sleeve=[False] * 50, rf={10: 0.01}), "mom", 0.7, sleeve=True); core = 7000 / (1 + C) * (1 - C); self.assertAlmostEqual(x["net"], core + 3000 * (1 - C) ** 2 * (1 + 0.01 * (1 - e.ST)), places=6)

    def test_wash_sale(self):
        on = lambda back: [not 80 <= i < back for i in range(300)]; net = lambda back: e.account(flat(300, sleeve=on(back), lev={50: -0.5}), "mom", 0.7, sleeve=True)
        m = flat(500, sleeve=[not 80 <= i < 100 for i in range(500)], lev={50: -0.5, 150: 1.0}); self.assertAlmostEqual(e.account(m, "mom", 0.7, sleeve=True)["net"], e.roth(lambda: e.account(m, "mom", 0.7, sleeve=True))["net"], places=6)  # back to cost: no tax
        self.assertEqual(net(100)["trades"], 2)

    def test_tax_bill_larger_than_the_sleeve_comes_from_the_core(self):
        """A big short-term gain, back in, then a crash: the 2x fund cannot cover the year's tax."""
        m = flat(5, sleeve=[True, False, True, True, True], lev={1: 4.0, 3: -0.95}); m["d"] = ["2000-01-03", "2000-03-01", "2000-03-02", "2000-12-29", "2001-01-02"]; m["day"] = [D.fromisoformat(x) for x in m["d"]]
        rate = 0.4; got = 3000 / (1 + C) * 5 * (1 - C); left = 0.05 * got * (1 - C) ** 2 / (1 + C) * (1 - C); owed = rate * (got - 3000) - left; self.assertGreater(owed, 3000)
        self.assertAlmostEqual(e.taxed(rate, 0.2, lambda: e.account(m, "mom", 0.7, sleeve=True))["net"], (7000 / (1 + C) - owed / (1 - C)) * (1 - C), places=6)


class Accounts(unittest.TestCase):
    def test_sso_is_the_2x_fund_only(self):
        x = e.account(flat(400, lev={100: 0.5}, bench={100: 0.25}, y={100: 0.01}), "lev"); got = 1.5 * e.E / (1 + C) * (1 - C); self.assertAlmostEqual(x["net"], got - e.LT * (got - e.E), places=6)

    def test_bills_share_goes_back_only_outside_the_band(self):
        run = lambda r: e.account(flat(800, mom={300: r}), "mom", 0.8, bills_target=0.2)["trades"]; self.assertEqual([run(0.0), run(0.1), run(1.0), run(-0.5)], [0, 0, 1, 1])

    def test_sleeve_moves_and_the_core_stays(self):
        n = 300; m = flat(n, sleeve=[not 100 <= i < 200 for i in range(n)], lev={150: -0.9}); x = e.account(m, "mom", 0.7, sleeve=True); self.assertEqual(x["trades"], 2); self.assertGreater(x["mdd"], -0.01)
        self.assertAlmostEqual(e.account(dict(m, lev=[-0.5 if i == 50 else 0.0 for i in range(n)]), "mom", 0.7, sleeve=True)["mdd"], -0.15, delta=0.003)  # plus costs

    def test_stop_and_reset_by_hand(self):
        def run(mom, **kw):
            m = flat(4, stop=[True] * 4, mom=mom); m["d"] = ["2000-12-28", "2000-12-29", "2001-01-02", "2001-01-03"]; keep = e.COST; e.COST = 0.0
            try:
                return [round(v) for v in e.stop_account(m, **kw)["v"]]
            finally:
                e.COST = keep
        self.assertEqual(run({1: 1.0}), [10000, 13500, 13500, 13500]); self.assertEqual(run({1: 1.0, 3: 1.0}), [10000, 13500, 13500, 13500 + 4725])  # half the core is out; reset, then 35% of 13,500
        self.assertEqual(run({1: 1.0, 3: 1.0}, reset=False)[-1], 20500)

    def test_stop_account_without_a_stop(self):
        m = e.join(e.build(*raw()), [(2003, 2010)]); z = dict(m, want=dict(m["want"], stop=[False] * len(m["d"]))); b7 = e.roth(lambda: e.account(z, "mom", 0.7, sleeve=True))
        self.assertAlmostEqual(e.stop_account(z, 2, False)["net"] / b7["net"], 1, delta=0.005); self.assertAlmostEqual(e.stop_account(z, 2, False)["mdd"], b7["mdd"], delta=0.005)

    def test_3x_fund(self):
        m = flat(3, bench={1: 0.1}, rf={1: 0.001}); x = e.stop_account(m)["v"]; s = 3000 / (1 + C); self.assertAlmostEqual(x[2] - 7000 / (1 + C), s * (1.3 - 0.002 - 0.029 / 365) * (1 - 0.029 / 365), places=6)
        self.assertAlmostEqual(e.stop_account(dict(m, up=[0, 0.2, 0]))["v"][1], 7000 / (1 + C) + s * 1.2, places=6)                       # a real fund replaces the model


class Claims(unittest.TestCase):
    def test_claims_signal(self):
        d0 = e.dt.date(2000, 1, 1); d = [(d0 + e.dt.timedelta(i)).isoformat() for i in range(1500)]; weekly = [((d0 + e.dt.timedelta(7 * i)).isoformat(), 300.0 if 100 <= i < 130 else 200.0) for i in range(215)]
        r = [0.001] * 600 + [-0.002] * 400 + [0.001] * 500; go, out = e.claims_signal(r, d, weekly); bad = [i for i, x in enumerate(out) if x]
        self.assertEqual(bad[0], 7 * 101 + 5)                                       # the second high week lifts the average 25%, known five days later
        self.assertEqual(bad[-1], 7 * 130 + 4); self.assertEqual(go, [not x for x in out])                   # the first normal week cuts it by 8%
        self.assertFalse(any(e.claims_signal([0.001] * 1500, d, weekly)[1]))        # trend up: stay in
        wild = r[:300] + [0.04, -0.04] * 20 + r[340:]; self.assertFalse(all(e.claims_signal(wild, d, weekly)[0][310:340])); self.assertEqual(e.claims_signal(wild, d, weekly)[1][300:340], [False] * 40)
        w2 = [(x, v if x < d[800] else 900.0) for x, v in weekly]; a, b = e.claims_signal(r, d, w2), e.claims_signal(r[:800] + [-0.05] * 700, d, weekly)
        self.assertEqual((a[0][:800], a[1][:800], b[0][:800], b[1][:800]), (go[:800], out[:800]) * 2)        # nothing looks ahead

    def test_core_out_by_hand(self):
        m = flat(500, sleeve=[False] * 500, mom={150: -0.5, 300: 1.0}); m["want"]["core_out"] = [100 <= i < 200 for i in range(500)]; C = e.COST; x = e.roth(lambda: e.account(m, "mom", 0.7, sleeve=True, core_out=True))
        self.assertEqual(x["trades"], 2); self.assertAlmostEqual(x["net"], 7000 / (1 + C) * (1 - C) ** 4 / (1 + C) * 2 + 3000 * (1 - C) ** 2, places=6)


class Levels(unittest.TestCase):
    def test_levels_by_hand(self):
        calm, mid, wild = [0.001, -0.0005], [0.012, -0.011], [0.035, -0.034]; r = calm * 150 + mid * 30 + calm * 60 + wild * 20; a, b = e.level_signals(r, [(0.0, 1.0)] * len(r)); self.assertEqual([(a[i], b[i]) for i in (299, 355, 479)], [(0, 0), (0, 1), (0, 0)]); self.assertEqual(a[-1], 2); self.assertIn(b[-1], (3, 4))
        down = [0.001] * 250 + [-0.004] * 60; self.assertEqual([x[-1] for x in e.level_signals(down, [(0.0, 1.0)] * 250 + [(0.3, 0.0)] * 60)], [3, 5]); self.assertEqual([x[-1] for x in e.level_signals(down, [(0.0, 1.0)] * 310)], [1, 2])
        x = [random.Random(3).gauss(0, 0.01) for _ in range(500)]; z = [(0.0, 1.0)] * 500; p, q = e.level_signals(x, z), e.level_signals(x[:400] + [0.05] * 100, z[:400] + [(0.3, 0.0)] * 100); self.assertEqual([y[:400] for y in p], [y[:400] for y in q])            # no look-ahead

    def test_level_account(self):
        m = flat(6, lev={2: 1.0}); u = 1 / (1 + C); t = 3000 * u * 2 + 7000 * u; sold = 7000 * u - t / 2; r = e.roth(lambda: e.level_account(m, [1, 1, 1, 0, 0, 0], e.CL)); self.assertAlmostEqual(r["v"][2], t); self.assertAlmostEqual(r["v"][-1], t - sold + sold * (1 - C) * u); self.assertEqual(r["trades"], 1)
        self.assertAlmostEqual(e.level_account(m, [1, 1, 1, 3, 3, 3], e.CL)["net"], t * (1 - C) ** 3 - e.ST * (t * (1 - C) - 10000), places=6); m = e.join(e.build(*raw()), [(2002, 2011)]); n = len(m["d"])
        a, b = e.level_account(m, [1] * n, e.CL), e.account(dict(m, want={"sleeve": [True] * n}), "mom", 0.7, sleeve=True); self.assertAlmostEqual(a["net"], b["net"], places=4)                                                              # no level change: B7's account

if __name__ == "__main__":
    unittest.main()
