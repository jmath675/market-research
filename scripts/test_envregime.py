import json, unittest
import envregime as ev


class Web:
    def __init__(self, text):
        self.text = text

    def http_get(self, url, timeout=0):
        return self.text if "startDate=20" not in url or "startDate=2020" in url else '{"refRates": []}'


class Parsers(unittest.TestCase):
    """The nightly data job reads three sources through these."""
    def test_dbnomics_skips_gaps(self):
        t = json.dumps({"series": {"docs": [{"period": ["2020-01", "2020-02", "2020"], "value": [1.5, "NA", 3]}]}}); self.assertEqual(ev.dbnomics(Web(t), "X"), [("2020-01-01", 1.5)])

    def test_claims_are_summed_over_states(self):
        t = '"st","rptdate","c3"\nAL,1/4/2020,100\nAK,2020-01-04,50\nAZ,1/11/2020,7\nXX,1/11/2020,\n'; self.assertEqual(ev.dol_claims(Web(t)), [("2020-01-04", 150.0), ("2020-01-11", 7.0)])

    def test_fed_funds(self):
        t = json.dumps({"refRates": [{"effectiveDate": "2020-01-03", "percentRate": 1.55}, {"effectiveDate": "2020-01-02", "percentRate": None}]}); self.assertEqual(ev.nyfed_effr(Web(t)), [("2020-01-03", 1.55)])


if __name__ == "__main__":
    unittest.main()
