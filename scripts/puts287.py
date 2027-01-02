#!/usr/bin/env python3
"""Paper test 287: sold puts on SPY and IWM 5% under the price, and on IWM 10% under (plan: research/tests/287.md). No orders, no real money. The log is public: shares of the strike only, no prices.

  python3 puts287.py update --dest paper/puts287      # once after each close; needs marketdata.py update for ^GSPC and ICSA first
"""
import argparse, csv, datetime as dt, json, os, re, sys, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import engine as e
import fresh282 as f
import levels278 as v
import marketdata as md

START, LEFT = "2026-12-31", 45; LINES = {"SPY": ("SPY", 0.05), "IWM": ("IWM", 0.05), "IWM10": ("IWM", 0.10)}                    # name in the log: fund, strike under the price
HEAD = ["date", "fund", "invested", "closed", "expiry", "strike", "days_left", "premium", "profit"]


def parse(snapshots, fund, closes):
    """(session, price, [(session, expiry, "p", strike, bid, ask)]): the last session that has both quotes and a close of the fund."""
    q = []
    for name, x in snapshots.items():
        k = re.fullmatch(fund + r"(\d\d)(\d\d)(\d\d)P(\d{8})", name); z = x.get("latestQuote")
        if k and z:
            q.append((z["t"][:10], "20%s-%s-%s" % k.groups()[:3], "p", int(k[4]) / 1000, float(z["bp"]), float(z["ap"])))
    day = max((x[0] for x in q), default=""); return (day, closes[day], [x for x in q if x[0] == day]) if day in closes else ("", 0.0, [])


def chain(fund, price, today, keys):
    """All put snapshots of the fund with up to 185 days left (Alpaca's free, indicative feed)."""
    out, page = {}, None
    while True:
        a = {"feed": "indicative", "type": "put", "limit": 1000, "expiration_date_gte": today, "expiration_date_lte": (dt.date.fromisoformat(today) + dt.timedelta(185)).isoformat(), "strike_price_gte": "%.0f" % (0.5 * price), "strike_price_lte": "%.0f" % (1.5 * price)}
        if page:
            a["page_token"] = page
        with urllib.request.urlopen(urllib.request.Request("https://data.alpaca.markets/v1beta1/options/snapshots/%s?%s" % (fund, urllib.parse.urlencode(a)), headers=keys), timeout=60) as h:
            x = json.load(h)
        out.update(x["snapshots"]); page = x.get("next_page_token")
        if not page:
            return out


def invested(index, claims, day):
    """Is B7claims fully in its funds after the last close before `day`?"""
    d = sorted(x for x in index if x < day); c = [index[x] for x in d]; s = v.signals([0.0] + [b / a - 1 for a, b in zip(c, c[1:])], e.claims_state(d, claims)); return bool(s["s"][-1] and not s["o"][-1])


def step(old, fund, day, price, rows, on):
    """The log row of one session. fund: a name in LINES; old: its last row or None. Money as % of the strike."""
    r = dict.fromkeys(HEAD, ""); r.update(date=day, fund=fund, invested=int(on)); Q = f.Chain(rows, {day: price}); quotes = Q.day.get(day, {})
    if old and old["expiry"]:
        x, k, got = old["expiry"], float(old["strike"]), float(old["premium"]); q = quotes.get(("p", x, k)); left = f.num(x) - f.num(day)
        if left < 0 or q and (left <= LEFT or not on):
            r["closed"] = "%.3f" % (got - (100 * (q[1] + f.FEE) / k if q else 100 * max(0.0, k - price) / k))
        else:
            r.update(expiry=x, strike="%g" % k, days_left=left, premium=old["premium"], profit="%.3f" % (got - 100 * sum(q) / 2 / k) if q else old["profit"]); return r
    legs = Q.legs(day, [("p", 1 - LINES[fund][1], -1)], Q.near(day, 120)) if on else None
    if legs:
        _, x, k = legs[0][0]; b, a = quotes["p", x, k]; got = 100 * (b - f.FEE) / k; r.update(expiry=x, strike="%g" % k, days_left=f.num(x) - f.num(day), premium="%.3f" % got, profit="%.3f" % (got - 100 * (a + b) / 2 / k))
    return r


def status(log):
    L = ["Paper test 287: sold puts on SPY and IWM, 5%% under the price (IWM10: 10%% under), from %s. No real money. Profit as a share of the strike." % START]
    if not log:
        return L[0] + "\nNot started.\n"
    L.append("fund | last session | puts closed | average | worst | open put | profit so far")
    for s in LINES:
        x = [r for r in log if r["fund"] == s]; g = [float(r["closed"]) for r in x if r["closed"] != ""]
        if x:
            z = x[-1]; L.append("%s | %s | %d | %s | %s | %s" % (s, z["date"], len(g), "%+.2f%%" % (sum(g) / len(g)) if g else "-", "%.1f%%" % min(g) if g else "-", "%s, %d days left | %+.2f%%" % (z["expiry"], int(z["days_left"]), float(z["profit"])) if z["expiry"] else "none | -"))
        if g and min(g) < -25:
            L.append("FAIL: a %s put lost more than 25%% of its strike" % s)
    return "\n".join(L + ["Backtest, share of the price a put: SPY +1.24%, 14% lost (test 285); IWM +1.44%, 18% lost; IWM10 +1.15%, 16% lost (test 294). Judged at the 2029-12-31 close."]) + "\n"


def update(dest, quotes, index, claims):
    """quotes: {fund: parse(...)}. Appends at most one row a line and session. -> rows added."""
    os.makedirs(dest, exist_ok=True); p = os.path.join(dest, "log.csv"); log = []
    if os.path.exists(p):
        with open(p, newline="") as fh:
            log = list(csv.DictReader(fh))
    add = []
    for s, (fund, _) in LINES.items():
        if fund not in quotes:
            continue
        day, price, rows = quotes[fund]
        old = next((r for r in reversed(log) if r["fund"] == s), None)
        if day >= START and (not old or day > old["date"]):
            add.append(step(old, s, day, price, rows, invested(index, claims, day)))
    if add:
        with open(p, "a", newline="") as fh:
            w = csv.DictWriter(fh, HEAD, lineterminator="\n")
            if not log:
                w.writeheader()
            w.writerows(add)
    txt = status(log + [{k: str(x) for k, x in r.items()} for r in add])
    with open(os.path.join(dest, "status.txt"), "w") as fh:
        fh.write(txt)
    print(txt); return len(add)


def cmd_update(a):
    names = "ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY"
    if not all(os.environ.get(k) for k in names):
        sys.exit("Add the repository secrets %s and %s (free Alpaca account)" % names)
    keys = dict(zip(("APCA-API-KEY-ID", "APCA-API-SECRET-KEY"), (os.environ[k].strip() for k in names))); now = dt.datetime.now(dt.timezone.utc); today = now.strftime("%Y-%m-%d"); b = md.bars("^GSPC"); index = dict(zip(b["d"], b["c"])); claims = sorted(md.fred("ICSA")); Q = {}
    for s in sorted({x for x, _ in LINES.values()}):
        closes = {d: x[0] for d, x in e.fetch(s, "2026-12-01", (now + dt.timedelta(1)).strftime("%Y-%m-%d")).items()}; Q[s] = parse(chain(s, closes[max(closes)], today, keys), s, closes); day, price, rows = Q[s]
        if not day:
            Q.pop(s); print("%s: no session with both quotes and a close" % s); continue
        on = invested(index, claims, day); t = step(None, s, day, price, rows, True)
        print("%s: session %s, %d put quotes, signal %s; index to %s, claims to %s; a put by the rule today: %s" % (s, day, len(rows), "invested" if on else "out", max(index), claims[-1][0], "%s days, premium %s%%" % (t["days_left"], t["premium"]) if t["expiry"] else "none"))
    update(a.dest, Q, index, claims)


if __name__ == "__main__":
    p = argparse.ArgumentParser(); q = p.add_subparsers(required=True); r = q.add_parser("update"); r.add_argument("--dest", required=True); r.set_defaults(fn=cmd_update); a = p.parse_args(); a.fn(a)
