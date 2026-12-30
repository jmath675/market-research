import contextlib, datetime as dt, io, math, os, random, sys, tempfile, types, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import turns257 as t


def world(seed=1, last=202611):
    """Synthetic economy: a recession every ~70 months; the curve inverts before it, stocks fall 30%+ around it."""
    r = random.Random(seed); ms = t.span(195001, last); rec = {m: int(i % 70 >= 60) for i, m in enumerate(ms)}
    stage = {m: i % 70 for i, m in enumerate(ms)}; raw = {"USREC": rec}
    raw["TB3MS"] = {m: 4 + 0.1 * r.random() for m in ms}; raw["GS10"] = {m: 4 + (-1 if 48 <= stage[m] < 60 else 1) + 0.1 * r.random() for m in ms}
    raw["AAA"] = {m: 5.0 for m in ms}; raw["BAA"] = {m: 6 + rec[m] + 0.1 * r.random() for m in ms}
    raw["UNRATE"] = {m: 5 + 2 * rec[m] + 0.1 * r.random() for m in ms}
    for k in ("PAYEMS", "INDPRO", "PERMIT", "CPIAUCNS"):
        raw[k] = {m: 100 + i * 0.1 + r.random() for i, m in enumerate(ms)}
    d, c, x, v = [], [], dt.date(1950, 1, 2), 100.0
    while x <= dt.date(last // 100, last % 100, 28):
        m = x.year * 100 + x.month; v *= math.exp((-0.0028 if 57 <= stage[m] < 65 else 0.0009) + 0.004 * r.gauss(0, 1))
        if x.weekday() < 5:
            d.append(x.isoformat()); c.append(v)
        x += dt.timedelta(1)
    raw["spx"] = (d, c); raw["claims"] = []; x = dt.date(1967, 1, 7)
    while x.isoformat() <= d[-1]:
        raw["claims"].append((x.isoformat(), 300 + 100 * rec[x.year * 100 + x.month] + 10 * r.random())); x += dt.timedelta(7)
    return raw


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = world(); cls.q = t.questions(cls.raw)

    def test_inputs_use_only_known_data(self):
        m = 199003; a = t.inputs(self.raw, m); raw = {k: dict(v) for k, v in self.raw.items() if isinstance(v, dict)}
        for k, s in raw.items():                                        # poison everything not yet published at the end of month m
            known = m if k in ("GS10", "TB3MS", "BAA", "AAA") else t.add_m(m, -1)
            for x in s:
                if x > known or k == "USREC":
                    s[x] = 1e9
        d, c = self.raw["spx"]; raw["spx"] = (d, [v if x <= "1990-03-31" else 1e9 for x, v in zip(d, c)])
        raw["claims"] = [(x, v if x <= "1990-03-26" else 1e9) for x, v in self.raw["claims"]]
        self.assertEqual(a, t.inputs(raw, m)); self.assertEqual(len(a), 52); self.assertAlmostEqual(a['curve_avg3'], sum(t.base(self.raw, x)['curve'] for x in (199003, 199002, 199001)) / 3)
        raw["UNRATE"][199002] = 1e9; self.assertNotEqual(a, t.inputs(raw, m))

    def test_outcomes(self):
        rec = self.raw["USREC"]
        for m, y, _, _ in self.q["Q1"]:
            self.assertEqual(rec[m], 0); self.assertEqual(y, any(rec.get(t.add_m(m, k)) for k in range(1, 13)))
        run = [r for r in self.q["Q3"] if r[2] == self.q["Q3"][0][2]]; self.assertEqual([r[1] for r in run][-5:], [False, True, True, True, True])
        self.assertLessEqual(max(r[0] for r in self.q["Q1"] if not r[1]), 202511)       # no "no" without 12 known months

    def test_spells_and_low(self):
        c = [100, 90, 79, 85, 70, 95, 101, 100, 85, 102]; self.assertEqual(t.spells(None, c), [(0, 4, 6)])
        self.assertEqual(t.spells(None, [100, 75, 80]), [(0, 1, None)])
        self.assertEqual(t.bears(None, [100, 79, 70, 80, 85, 101, 80, 100]), [(0, 2, 5), (5, 6, None)])

    def test_cycles_are_never_cut_by_the_split(self):
        for q, rows in self.q.items():
            tr, ho = {r[2] for r in rows if r[3]}, {r[2] for r in rows if not r[3]}
            if q in ("Q4", "Q5"):
                self.assertFalse(tr & ho, q)
        for r in self.q["Q2"]:
            self.assertEqual(r[3], r[0] <= t.ECON_END)

    def test_loco_predicts_with_the_other_cycles(self):
        rows = [(i, i % 4 == 3, "c%d" % (i // 4), True) for i in range(24)]; x = [{"f": 1.0 if r[1] else 0.0, "g": 0.0} for r in rows]
        self.assertEqual(t.Bench(rows, x).singles()["f"][1], (6, 6, 18, 18))
        odd = [dict(v, f=1 - v["f"]) if r[2] == "c0" else v for r, v in zip(rows, x)]        # one cycle works the other way round: it must be missed
        self.assertEqual(t.Bench(rows, odd).singles()["f"][1], (5, 6, 15, 18))

    def test_rules_agree_with_masks_and_logit_learns(self):
        rows = [r for r in self.q["Q2"] if r[3]]; x = [t.inputs(self.raw, r[0]) for r in rows]; b, one, res = t.search(rows, x)
        self.assertGreater(res["4 logistic"][0], 0.9); self.assertGreater(res["2 pair"][0], 0.9)
        for k, v in res.items():
            hit = [t.call(v[2], z) for z in x]; good = sum(h == r[1] for h, r in zip(hit, rows) if h is not None); self.assertGreater(good / len(rows), 0.7, k)
        for mask, (f, op, cut) in b.cand["curve"][:6]:
            self.assertEqual(mask, t.bits(t.call({"join": "all", "cuts": [(f, op, cut)]}, z) for z in x))
        self.assertIsNone(t.call({"join": "all", "cuts": [("claims_off_low", ">", 0)]}, x[0]))

    def test_triples(self):
        r = {"cuts": [("a", ">", 0), ("b", ">", 0), ("c", ">", 0)]}; v = lambda j, a, b, c: t.call(dict(r, join=j), {"a": a, "b": b, "c": c})
        self.assertEqual([v("and_or", 1, 0, 0), v("and_or", 1, 1, 0), v("and_or", 0, 0, 1)], [False, True, True])
        self.assertEqual([v("or_and", 1, 0, 0), v("or_and", 1, 0, 1), v("or_and", 0, 0, 1)], [False, True, False])

    def test_pass_rule(self):
        self.assertTrue(t.passed((19, 20, 95, 100))); self.assertFalse(t.passed((0, 5, 95, 95))); self.assertFalse(t.passed((9, 10, 89, 100)))

    def test_commands_train_never_reads_holdout_and_holdout_runs_once(self):
        keep, seen, grid = t.inputs, [], (t.GRID, t.SHIFTS); t.inputs = lambda raw, m: seen.append(m) or keep(raw, m); t.GRID, t.SHIFTS = 3, 1
        try:
            with tempfile.TemporaryDirectory() as p, contextlib.redirect_stdout(io.StringIO()):
                a = types.SimpleNamespace(dest=p); t.cmd_averages(a, self.raw); t.cmd_train(a, self.raw)
                self.assertLessEqual(max(seen), max(r[0] for q in self.q.values() for r in q if r[3]))
                t.cmd_holdout(a, self.raw); self.assertEqual(sorted(os.listdir(p)), ["averages.txt", "frozen.json", "report.txt", "train_report.txt", "train_verdict.txt", "verdict.txt"])
                with self.assertRaises(SystemExit):
                    t.cmd_holdout(a, self.raw)
        finally:
            t.inputs = keep; t.GRID, t.SHIFTS = grid


if __name__ == "__main__":
    unittest.main()
