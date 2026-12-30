"""Downloads of macro series that FRED may refuse to serve: DBnomics, US Labor Department, New York Fed.
"""
import csv, datetime as dt, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)


def dbnomics(scan, code):
    doc = json.loads(scan.http_get("https://api.db.nomics.world/v22/series/%s?observations=1" % code, timeout=60))["series"]["docs"][0]
    out = []
    for per, v in zip(doc["period"], doc["value"]):
        if isinstance(v, (int, float)) and len(per) == 7:
            out.append((per + "-01", float(v)))
    return out


def us_date(x):
    x = x.strip().strip('"')
    if "/" in x:
        m, d, y = x.split("/"); return "%04d-%02d-%02d" % (int(y), int(m), int(d))
    return x[:10]


def dol_claims(scan):
    """National NSA initial claims per week: sum of ETA 539 column c3 over states, keyed by rptdate."""
    rows = csv.reader(scan.http_get("https://oui.doleta.gov/unemploy/csv/ar539.csv", timeout=120).splitlines())
    head = [h.strip().strip('"') for h in next(rows)]; di, ci = head.index("rptdate"), head.index("c3")
    tot = {}
    for r in rows:
        try:
            tot[us_date(r[di])] = tot.get(us_date(r[di]), 0.0) + float(r[ci])
        except (ValueError, IndexError):
            pass
    return sorted(tot.items())


def nyfed_effr(scan):
    out = {}
    for y in range(2000, dt.date.today().year + 1):
        u = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate=%d-01-01&endDate=%d-12-31" % (y, y)
        for r in json.loads(scan.http_get(u, timeout=60)).get("refRates", []):
            if r.get("percentRate") is not None:
                out[r["effectiveDate"]] = float(r["percentRate"])
    return sorted(out.items())
