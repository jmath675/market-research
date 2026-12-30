"""Ken French data files and writing result files."""
import io, os, urllib.request, zipfile

URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/%s_CSV.zip"


def get_french(name):
    req = urllib.request.Request(URL % name, headers={"User-Agent": "Mozilla/5.0"})
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(req, timeout=60).read()))
    return z.read(z.namelist()[0]).decode("latin-1")


def candidates(name):
    """The name as given, then only the other case of a daily suffix."""
    for a, b in (("_Daily", "_daily"), ("_daily", "_Daily")):
        if name.endswith(a):
            return [name, name[:-len(a)] + b]
    return [name]


def fetch(name, get):
    """(text, name used)."""
    errs = []
    for n in candidates(name):
        try:
            return get(n), n
        except Exception as e:
            errs.append("%s: %s: %s" % (n, type(e).__name__, e))
    raise ValueError("file not found (%s)" % "; ".join(errs))


def parse_daily(txt):
    """(header names, {'yyyy-mm-dd': [float or None]}) of the FIRST daily table (value weighted)."""
    head, rows = None, {}
    for ln in txt.splitlines():
        p = [x.strip() for x in ln.split(",")]
        if head and len(p[0]) == 8 and p[0].isdigit():
            vals = [float(v) if v else -999.0 for v in p[1:len(head) + 1]]
            rows["%s-%s-%s" % (p[0][:4], p[0][4:6], p[0][6:])] = [None if v <= -99 else v / 100 for v in vals]
        elif rows:
            break
        elif p[0] == "" and len(p) > 1 and any(p[1:]):
            head = p[1:]
        elif ln.strip():
            head = None
    if not rows:
        raise ValueError("no daily table found")
    return head, rows


def column(head, rows, name):
    """{yyyymm: return} for the column called `name`, case and space blind; missing codes are left out."""
    key = lambda s: "".join(s.split()).lower()
    hit = [i for i, h in enumerate(head) if key(h) == key(name)]
    if len(hit) != 1:
        raise ValueError("column %r not found; headers: %s" % (name, ", ".join(head)))
    i = hit[0]
    return {m: r[i] for m, r in rows.items() if i < len(r) and r[i] is not None}


def write(dest, name, text):
    with open(os.path.join(dest, name), "w") as f:
        f.write(text)
