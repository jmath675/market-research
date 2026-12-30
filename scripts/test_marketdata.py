"""Offline tests for marketdata.py (temporary data dir, no network)."""
import datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import marketdata as md

CHART = {"chart": {"result": [{"timestamp": [1734532200, 1734618600, 1734705000],
                                "indicators": {"quote": [{"open": [1.0, None, 3.0], "high": [1.5, 2.5, 3.5], "low": [0.5, 1.5, 2.5],
                                                          "close": [1.2, 2.2, None], "volume": [100, None, 300]}]}}]}}


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.old = md.DATA; md.DATA = self.tmp.name

    def tearDown(self):
        md.DATA = self.old; self.tmp.cleanup()

    def test_unfinished_day_is_dropped(self):
        rows = [["2026-12-24"], ["2026-12-28"]]; at = lambda h, m: dt.datetime(2026, 12, 28, h, m, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(md.final_rows(rows, at(21, 14)), rows[:1]); self.assertEqual(md.final_rows(rows, at(21, 15)), rows)

    def test_yahoo_parse_and_roundtrip(self):
        rows = md.yahoo_parse(json.dumps(CHART))
        self.assertEqual([r[0] for r in rows], ["2024-12-18", "2024-12-19"])     # bar without a close is dropped
        self.assertEqual(rows[1][1], "2.2000")                                    # missing open -> close
        self.assertEqual(rows[1][5], "0")                                         # missing volume -> 0
        self.assertEqual(md.safe_write(md.path("yahoo", "^GSPC"), md.bars_text(rows)), "ok")
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "yahoo", "_GSPC.csv")))
        b = md.bars("%5EGSPC")
        self.assertEqual(b["d"], ["2024-12-18", "2024-12-19"]); self.assertEqual(b["c"], [1.2, 2.2])
        self.assertEqual(md.bars("^GSPC", since="2024-12-19")["d"], ["2024-12-19"])
        self.assertIsNone(md.bars("NOPE"))

    def test_safe_write_keeps_longer_file(self):
        p = md.path("fred", "ICSA")
        full = "date,ICSA\n" + "".join("2020-01-%02d,%d\n" % (i, i) for i in range(1, 21))
        self.assertEqual(md.safe_write(p, full), "ok")
        self.assertEqual(md.safe_write(p, full), "same")
        self.assertEqual(md.safe_write(p, "date,ICSA\n2020-01-01,1\n"), "shorter")
        self.assertEqual(md.safe_write(p, "date,ICSA\n"), "empty")
        self.assertEqual(len(md.fred("ICSA")), 20)

    def test_parse_series_skips_missing(self):
        self.assertEqual(md.parse_series("date,X\n2020-01-01,.\n2020-01-02,1.5\n2020-01-03,\n"), [("2020-01-02", 1.5)])

    def test_seed_and_manifest(self):
        md.safe_write(md.path("yahoo", "^VIX"), "date,open,high,low,close,volume\n2024-01-02,1,2,0.5,1.5,0\n")
        cd = os.path.join(self.tmp.name, "cache")
        self.assertEqual(md.seed(cd, ["^VIX", "XLK"]), ["^VIX"])
        self.assertEqual(json.load(open(os.path.join(cd, "%5EVIX.json")))["c"], [1.5])
        md.write_manifest({("yahoo", "^VIX"): {"kind": "yahoo", "name": "^VIX", "status": "ok"}})
        self.assertEqual(md.read_manifest()[("yahoo", "^VIX")]["status"], "ok")

    def test_update_keeps_going_when_one_source_is_down(self):
        keep = md.yahoo_rows, md.fred_text, md.macro_text, os.environ.pop("FRED_API_KEY", None); asked = []
        def fred(sid, key=None):
            asked.append(sid); raise RuntimeError("timed out")
        md.yahoo_rows = lambda s: [["2026-01-02", "1", "1", "1", "1", "5"]]; md.fred_text = fred; md.macro_text = lambda n: "date,%s\n2026-01-01,4\n" % n
        try:
            bad = md.update(log=lambda s: None)
        finally:
            md.yahoo_rows, md.fred_text, md.macro_text = keep[:3]
            if keep[3] is not None:
                os.environ["FRED_API_KEY"] = keep[3]
        m = md.read_manifest(); self.assertEqual((bad, len(asked)), (len(md.FRED), 1))              # one FRED timeout skips the rest of FRED only
        self.assertEqual(len(m), len(md.YAHOO) + len(md.FRED) + len(md.MACRO))
        self.assertTrue(all((r["status"] == "ok") == (kind != "fred") for (kind, _), r in m.items()))

    def test_summary_without_data(self):
        self.assertIn("Cache health", md.summary())


if __name__ == "__main__":
    unittest.main()
