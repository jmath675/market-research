import unittest
import roundkit as rk

CSV = """Notes about the file, with a comma

  Average Value Weighted Returns -- Daily
,SMALL LoPRIOR,BIG HiPRIOR,Rf
19260701,  0.10, 1.00, 0.01
19260702, -99.99, -2.00, 0.01
19260706,,-0.50,0.01

  Average Equal Weighted Returns -- Daily
,SMALL LoPRIOR,BIG HiPRIOR,Rf
19260701, 55.00, 55.00, 55.00
"""


class French(unittest.TestCase):
    def test_first_daily_table_and_missing_codes(self):
        head, rows = rk.parse_daily(CSV); self.assertEqual(list(rows), ["1926-07-01", "1926-07-02", "1926-07-06"])       # not the second (equal-weighted) table
        self.assertEqual(rk.column(head, rows, "big hiprior"), {"1926-07-01": 0.01, "1926-07-02": -0.02, "1926-07-06": -0.005})
        self.assertEqual(list(rk.column(head, rows, "SMALL LoPRIOR")), ["1926-07-01"])                                    # -99.99 and blank are left out
        self.assertRaises(ValueError, rk.column, head, rows, "MOM"); self.assertRaises(ValueError, rk.parse_daily, "nothing here")

    def test_fetch_tries_only_the_other_case(self):
        asked = []

        def get(n):
            asked.append(n)
            if n.endswith("_Daily"):
                raise OSError("404")
            return "text"
        self.assertEqual(rk.fetch("X_Daily", get), ("text", "X_daily")); self.assertEqual(asked, ["X_Daily", "X_daily"]); self.assertRaises(ValueError, rk.fetch, "Y_Daily", lambda n: 1 / 0)


if __name__ == "__main__":
    unittest.main()
