#!/usr/bin/env python3
"""Paper test 256: four "buy after a fall" day trades and their mix. Never places orders. GitHub job only.

  python3 daydip256.py update --dest paper/daydip256

log.csv: one row per session from START on, added once and never rewritten: each rule's fund, its open-to-close return and its return from
9:35 to 15:55 (blank = no trade), then the day's return of VOO and SGOV. status.txt is rebuilt from the log.
"""
import argparse, csv, datetime as dt, json, os, sys, time
from zoneinfo import ZoneInfo
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import engine as e
import marketdata as md
from metrics_extra import max_drawdown

START, CHEAP = "2027-01-04", 0.0002
SECTORS = "XLB XLE XLF XLI XLK XLP XLU XLV XLY".split()
RULES = ["Weak close", "Three down", "Sector gap fade", "Fear spike"]
HEAD = ["date"] + ["%s %s" % (r, k) for r in RULES for k in ("fund", "open", "real")] + ["VOO", "SGOV"]


def fund(rule, D, i):
    """The fund the rule buys in session i, or None. Uses the sessions before i, and the open of i for Sector gap fade."""
    q, v, p = D["QQQ"], D["VIX"], i - 1; c, h, l = q["c"], q["h"], q["l"]
    if rule == "Sector gap fade":
        gap = {s: D[s]["o"][i] / D[s]["c"][p] - 1 for s in SECTORS}; s = min(SECTORS, key=gap.get)
        return s if gap[s] <= -0.01 else None
    ok = {"Weak close": h[p] > l[p] and (c[p] - l[p]) / (h[p] - l[p]) < 0.2, "Three down": c[p] < c[p - 1] < c[p - 2] < c[p - 3],
          "Fear spike": v[p] >= 1.2 * sum(v[i - 10:i]) / 10}[rule]
    return "QQQ" if ok else None


def intraday(text):
    """{date: (price at 9:35, price at 15:55 or 12:55 on a half day)} from Yahoo's 5-minute bars; a day without both is left out."""
    x = json.loads(text)["chart"]["result"][0]; days = {}
    for t, o in zip(x.get("timestamp") or [], x["indicators"]["quote"][0]["open"]):
        n = dt.datetime.fromtimestamp(t, ZoneInfo("America/New_York"))
        if o is not None and "09:30" <= n.strftime("%H:%M") < "16:00":
            days.setdefault(n.date().isoformat(), {})[n.strftime("%H:%M")] = o
    out = {}
    for d, b in days.items():
        z = "15:55" if max(b) > "13:00" else "12:55"
        if "09:35" in b and z in b:
            out[d] = (b["09:35"], b[z])
    return out


def rows(D, five, held, after):
    """Log rows for the sessions after date `after`, oldest first; stops at the first session with a price missing."""
    out, d = [], D["d"]
    for i in range(11, len(d)):
        if d[i] <= after:
            continue
        r = {"date": d[i]}
        if any(d[i] not in held[s] or d[i - 1] not in held[s] for s in held):
            break
        for rule in RULES:
            s = fund(rule, D, i)
            if s and d[i] not in five[s]:
                return out
            r.update({rule + " fund": s or "", rule + " open": "%.6f" % (D[s]["c"][i] / D[s]["o"][i] - 1) if s else "",
                      rule + " real": "%.6f" % (five[s][d[i]][1] / five[s][d[i]][0] - 1) if s else ""})
        r.update({s: "%.6f" % (sum(held[s][d[i]]) / held[s][d[i - 1]][0] - 1) for s in held}); out.append(r)
    return out


def line(log, rules, kind, cost):
    """(ending value, worst drop) of an equal split over `rules`, reset daily; idle cash earns SGOV's return."""
    v, path, k = e.E, [e.E], (1 - cost) / (1 + cost)
    for r in log:
        v *= 1 + float(r["SGOV"]); v *= 1 + sum((1 + float(r[x + kind])) * k - 1 for x in rules if r[x + kind]) / len(rules); path.append(v)
    return v, max_drawdown(path)


def status(log):
    L = ["Test 256, paper only: day trades bought after a fall. $10,000 each from the 2026-12-31 close. Judged at the 2029-12-31 close."]
    if not log:
        return "\n".join(L + ["Not started: the first session is %s." % START]) + "\n"
    L.append("To %s | real prices | worst drop | at the open | real, 0.15%% a side | trades" % log[-1]["date"])
    for n, rs in [("Mix3 (judged)", RULES[:3])] + [(r, [r]) for r in RULES]:
        x = line(log, rs, " real", CHEAP)
        L.append("%s | $%.0f | %.1f%% | $%.0f | $%.0f | %d" % (n, x[0], 100 * x[1], line(log, rs, " open", CHEAP)[0], line(log, rs, " real", e.COST)[0],
                 sum(bool(r[x + " fund"]) for r in log for x in rs)))
    for s in ("VOO", "SGOV"):
        path = [e.E]
        for r in log:
            path.append(path[-1] * (1 + float(r[s])))
        L.append("%s held | $%.0f | %.1f%%" % (s, path[-1], 100 * max_drawdown(path)))
    gap = [float(r[x + " real"]) - float(r[x + " open"]) for r in log for x in RULES if r[x + " fund"]]
    if gap:
        L.append("Price check: real prices earned %+.3f%% a trade against the open-to-close price, over %d trades (judged from 100)." % (100 * sum(gap) / len(gap), len(gap)))
    return "\n".join(L) + "\n"


def update(dest, D, five, held):
    """Append the new sessions, rebuild status.txt. -> the rows added."""
    os.makedirs(dest, exist_ok=True); p = os.path.join(dest, "log.csv"); log = []
    if os.path.exists(p):
        with open(p, newline="") as f:
            log = list(csv.DictReader(f))
    before = (dt.date.fromisoformat(START) - dt.timedelta(days=1)).isoformat(); add = rows(D, five, held, log[-1]["date"] if log else before)
    if add:
        with open(p, "a", newline="") as f:
            w = csv.DictWriter(f, HEAD, lineterminator="\n")
            if not log:
                w.writeheader()
            w.writerows(add)
    txt = status(log + add); late = [x for x in D["d"] if x > (log + add)[-1]["date"]] if log + add else [x for x in D["d"] if x >= START]
    if late:
        txt += "WARNING: %d sessions from %s are not logged: a price is missing\n" % (len(late), late[0])
    with open(os.path.join(dest, "status.txt"), "w") as f:
        f.write(txt)
    print(txt); return add


def cmd_update(a):
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"); B, five = {}, {}
    for s in ["QQQ", "^VIX"] + SECTORS:
        B[s] = {r[0]: [float(x) for x in r[1:5]] for r in md.yahoo_rows(s)[-90:] if r[0] < today}
    d = sorted(set.intersection(*[set(b) for b in B.values()])); D = {s: {k: [b[x][j] for x in d] for j, k in enumerate("ohlc")} for s, b in B.items()}
    D["VIX"] = D.pop("^VIX")["c"]; D["d"] = d
    for s in ["QQQ"] + SECTORS:
        five[s] = intraday(md.http_get("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1mo&interval=5m&includePrePost=false" % s, ua=md.UA_BROWSER)); time.sleep(0.3)
    held = {s: e.fetch(s, "2026-09-01", today) for s in ("VOO", "SGOV")}
    if d[-1] < START:                                                               # a dry run on recent sessions, printed and not saved
        print("Dry run, not part of the test:"); print(status(rows(D, five, held, d[-16])))
    update(a.dest, D, five, held)


if __name__ == "__main__":
    p = argparse.ArgumentParser(); s = p.add_subparsers(required=True)
    r = s.add_parser("update"); r.add_argument("--dest", required=True); r.set_defaults(fn=cmd_update)
    a = p.parse_args(); a.fn(a)
