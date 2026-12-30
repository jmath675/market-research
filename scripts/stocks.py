#!/usr/bin/env python3
"""Stock books on the historical S&P 500 list, after tax. Prices are downloaded for each run and never committed.

  python3 stocks.py fetch                              # about 2 minutes; exit code 1 if the download is not good enough to test on
  python3 stocks.py run --lines momentum20 --dest results/stocks300

A new idea is one function here and one line in LINES. It gets a View of one close and returns {ticker: weight} to hold from the next open,
{} for all cash, or None for no change. A View cannot show anything after its close.
Members: lists/sp500_intervals.csv (github.com/fja05680/sp500) with the renames in lists/ticker_map.csv. A former member whose prices do not
cover 95% of its membership is left out: delisted losers are the likeliest to be missing, which flatters every book. `run` prints how many.
Accounting: engine.py's lots, 0.15% a side, tax paid at the last session of the year, dividends taxed when paid, cash earns the 13-week bill
rate, a stock without a price for 5 sessions is sold at its last one. The S&P 500 beside it is VOO held in the same kind of account.
"""
import argparse, bisect, csv, datetime as dt, json, os, sys, threading, time, urllib.error, urllib.parse
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import engine as e
import marketdata as md
from metrics_extra import max_drawdown

LISTS, CACHE = os.path.join(HERE, "..", "lists"), os.path.join(md.DATA, "stocks")
FROM, START = "2016-12-01", "2017-11-30"                    # a year of prices before the first signal
NEED, RATE, DEAD, FUNDS = 0.95, 10, 5, ("VOO", "RSP")
norm = lambda s: s.strip().replace(".", "-")


# ------------------------------------------------------------------ members
def read_lists(folder=LISTS):
    """({ticker: [(start, end or '')]}, {old ticker: new ticker, or '' when the ticker now belongs to another company})."""
    iv = {}
    with open(os.path.join(folder, "sp500_intervals.csv")) as f:
        for r in csv.DictReader(f):
            iv.setdefault(norm(r["ticker"]), []).append((r["start_date"], (r["end_date"] or "").strip()))
    with open(os.path.join(folder, "ticker_map.csv")) as f:
        return iv, {norm(r["old"]): norm(r["new"] or "") for r in csv.DictReader(f)}


def needed(iv, tmap):
    """Every price file a member since FROM may use."""
    ever = {t for t, xs in iv.items() if any(not b or b >= FROM for _, b in xs)}; return sorted(ever | {tmap[t] for t in ever if tmap.get(t)})


def assign(iv, tmap, days, cal):
    """[(ticker, start, end, price file or None)] for memberships that reach past FROM. days {file: set of dates}. The 95% rule looks at the
    whole membership, later dates too: it decides whether the file is the right company, never which stock to buy."""
    out = []
    for t, xs in sorted(iv.items()):
        for a, b in xs:
            if b and b < FROM:
                continue
            if not b:
                f = t
            elif t in tmap:
                f = tmap[t]
            else:
                own = [d for d in cal if a < d <= b]; f = t if own and sum(d in days.get(t, ()) for d in own) >= NEED * len(own) else None
            out.append((t, a, b, f if f in days else None))
    return out


# ------------------------------------------------------------------ download
def parse(text, today):
    """Yahoo chart -> {d, o, c, v, div {date: amount}}, split-adjusted, finished sessions only."""
    r = json.loads(text)["chart"]["result"][0]; q = r["indicators"]["quote"][0]; iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d")
    b = {"d": [], "o": [], "c": [], "v": [], "div": {}}
    for t, o, c, v in zip(r.get("timestamp") or [], q.get("open") or [], q.get("close") or [], q.get("volume") or []):
        if o and c and iso(t) < today:
            for k, x in zip("docv", (iso(t), o, c, v or 0)):
                b[k].append(x)
    for x in ((r.get("events") or {}).get("dividends") or {}).values():
        b["div"][iso(x["date"])] = b["div"].get(iso(x["date"]), 0.0) + x["amount"]
    return b


def download(names, get, rate=RATE):
    """-> ({name: bars}, [names Yahoo does not know], [(name, error)]). At most `rate` requests a second over all threads."""
    lock, nxt, today = threading.Lock(), [0.0], dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"); t0 = int(dt.datetime.fromisoformat(FROM + "T00:00:00+00:00").timestamp())
    def one(s):
        with lock:
            at = max(time.monotonic(), nxt[0]); nxt[0] = at + 1.0 / rate
        time.sleep(max(0.0, at - time.monotonic()))
        try:
            b = parse(get("https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d&events=div" % (urllib.parse.quote(s), t0, time.time())), today)
            return s, b if b["d"] else None, None
        except urllib.error.HTTPError as x:
            return s, None, None if x.code in (400, 404) else "HTTP %d" % x.code
        except Exception as x:
            return s, None, "%s: %s" % (type(x).__name__, x)
    with ThreadPoolExecutor(8) as ex:
        rs = list(ex.map(one, names))
    return {s: b for s, b, _ in rs if b}, [s for s, b, x in rs if not b and not x], [(s, x) for s, b, x in rs if x]


def cmd_fetch(a):
    iv, tmap = read_lists(); names = needed(iv, tmap); got, unknown, failed = download(list(FUNDS) + names, lambda u: md.http_get(u, ua=md.UA_BROWSER))
    print("%d price files, %d tickers Yahoo does not know, %d failed" % (len(got), len(unknown), len(failed))); md.update("yahoo", ["^GSPC", "^IRX"])
    current = [t for t, xs in iv.items() if any(not b for _, b in xs)]; lost = [t for t in current if t not in got]
    print("current members without prices: %s" % (" ".join(lost) or "none"))
    if failed or len(lost) > 0.02 * len(current) or any(f not in got for f in FUNDS) or not (md.bars("^GSPC") and md.bars("^IRX")):
        raise SystemExit("not good enough to test on: %s" % (failed[:10] or lost[:10] or "a fund or index is missing"))
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, "bars.json"), "w") as f:
        json.dump(got, f)


# ------------------------------------------------------------------ the market
class Market:
    """Lists per session of `cal`: op (None without a trade), last (close, carried forward), at (row of that close), vol, div {row: amount}."""
    def __init__(self, bars, rows, cal, rf=None):
        self.cal, self.day, self.rf = cal, [dt.date.fromisoformat(d) for d in cal], rf or [0.0] * len(cal); pos = {d: i for i, d in enumerate(cal)}; n = len(cal)
        self.op, self.last, self.at, self.vol, self.div = {}, {}, {}, {}, {}
        for t, b in bars.items():
            op, last, at, vol = [None] * n, [None] * n, [-10 ** 6] * n, [0.0] * n
            for d, o, c, v in zip(b["d"], b["o"], b["c"], b["v"]):
                if d in pos:
                    i = pos[d]; op[i], last[i], at[i], vol[i] = o, c, i, v
            for i in range(1, n):
                if last[i] is None:
                    last[i], at[i] = last[i - 1], at[i - 1]
            self.op[t], self.last[t], self.at[t], self.vol[t] = op, last, at, vol; self.div[t] = {pos[d]: x for d, x in b["div"].items() if d in pos}
        self.rows, self.start = rows, [set() for _ in cal]
        for _, a, b, f in rows:
            if f:
                for i in range(bisect.bisect_right(cal, a), bisect.bisect_right(cal, b) if b else n):
                    self.start[i].add(f)

    def members(self, i):
        return {t for t in self.start[i] if self.at[t][i] == i}


class View:
    """What is known at the close of session i."""
    def __init__(self, m, i):
        self._m, self._i, self.date = m, i, m.cal[i]; self.month_end = i + 1 < len(m.cal) and m.cal[i + 1][:7] != m.cal[i][:7]      # the exchange calendar is known ahead

    def members(self):
        """S&P 500 members with a price in this session."""
        return sorted(self._m.members(self._i))

    def _tail(self, xs, t, n):
        i = self._i; x = xs[t][i + 1 - n:i + 1] if t in xs and 0 < n <= i + 1 else []; return x if x and self._m.last[t][i + 1 - n] is not None else None

    def closes(self, t, n):
        """The last n closes, oldest first, split-adjusted without dividends. None if the stock is younger than that."""
        return self._tail(self._m.last, t, n)

    def volumes(self, t, n):
        return self._tail(self._m.vol, t, n)


def simulate(m, signal, start=START):
    """-> {net: after tax if all is sold at the end, vals, mdd, trades}. The signal of a close trades at the next open. e.roth(...) = no tax."""
    a, n = bisect.bisect_left(m.cal, start), len(m.cal); L, cash, vals, sold, trades = e.Lots(), e.E, [e.E], {}, 0; want = signal(View(m, a)); worth = lambda i: sum(L.units(t) * m.last[t][i] for t in L.n if L.units(t) > 0)
    def sell(t, i, u, px):
        nonlocal cash, trades
        s0 = L.st; got, gain = L.sell(t, m.day[i], u, px); cash += got; trades += 1; sold[t] = (m.day[i], gain, L.st != s0)
    for i in range(a + 1, n):
        cash += cash * m.rf[i] - e.ST * max(0.0, cash * m.rf[i]); held = [t for t in L.n if L.units(t) > 0]
        cash += sum(L.units(t) * m.div[t].get(i, 0.0) for t in held) * (1 - e.LT)
        if want is not None:
            if any(w < 0 for w in want.values()) or sum(want.values()) > 1 + 1e-9:
                raise ValueError("weights must be 0 or more and add up to 1 at most")
            px = {t: m.op[t][i] or m.last[t][i] for t in {*held, *want}}; total = cash + sum(L.units(t) * px[t] for t in held); aim = {t: total * w for t, w in want.items()}
            for t in held:
                u = L.units(t) - aim.get(t, 0.0) / px[t]
                if u * px[t] > 1e-6 and m.op[t][i]:                                  # no trade that day: kept until the next signal or DEAD
                    sell(t, i, u, px[t])
            need = {t: x - L.units(t) * px[t] for t, x in aim.items() if m.op[t][i] and x - L.units(t) * px[t] > 1e-6}; k = min(1.0, max(0.0, cash) / sum(need.values())) if need else 0.0
            for t, x in need.items():
                e.rebuy(L, t, m.day[i], x * k, px[t], sold.pop(t, None)); cash -= x * k; trades += 1
        for t in [t for t in L.n if L.units(t) > 0 and i - m.at[t][i] >= DEAD]:
            sell(t, i, L.units(t), m.last[t][i])
        if i + 1 < n and m.cal[i + 1][:4] != m.cal[i][:4]:
            tax = L.settle(); w = worth(i)
            if tax > cash and w > 0:
                share = min(1.0, (tax - cash) / w / (1 - e.COST))
                for t in [t for t in L.n if L.units(t) > 0]:
                    sell(t, i, L.units(t) * share, m.last[t][i])
            cash -= tax
        vals.append(cash + worth(i)); want = signal(View(m, i))
    for t in [t for t in L.n if L.units(t) > 0]:
        sell(t, n - 1, L.units(t), m.last[t][n - 1])
    return {"net": cash - L.settle(), "vals": vals, "mdd": max_drawdown(vals), "trades": trades}


# ------------------------------------------------------------------ ideas
def hold(fund):
    """Buy at the first signal and keep."""
    done = []
    return lambda v: None if done else done.append(1) or {fund: 1.0}


def monthly(pick):
    """Equal amounts of pick(view), set again after each month's last close and at the start."""
    begun = []
    def signal(v):
        if begun and not v.month_end:
            return None
        begun.append(1); xs = pick(v); return {t: 1.0 / len(xs) for t in xs}
    return signal


def momentum(v, n=20):
    """The n members with the best return from 12 months to 1 month ago."""
    r = [(c[-22] / c[0], t) for t in v.members() for c in [v.closes(t, 253)] if c]; return [t for _, t in sorted(r, reverse=True)[:n]]


LINES = {"all": lambda: monthly(lambda v: v.members()), "momentum20": lambda: monthly(momentum)}


# ------------------------------------------------------------------ run
def load():
    with open(os.path.join(CACHE, "bars.json")) as f:
        bars = json.load(f)
    voo = set(bars["VOO"]["d"]); cal = [d for d in md.bars("^GSPC")["d"] if d in voo]; irx = md.bars("^IRX"); rf = []
    for d in cal:
        i = bisect.bisect_left(irx["d"], d) - 1; rf.append(max(0.0, irx["c"][i]) / 100 / 252 if i >= 0 else 0.0)              # yesterday's rate
    iv, tmap = read_lists(); return Market(bars, assign(iv, tmap, {t: set(b["d"]) for t, b in bars.items()}, cal), cal, rf)


def coverage(m):
    """{year: (memberships with prices, all memberships)} at each year's last session, and the former members left out since START."""
    out = {}
    for i, d in enumerate(m.cal):
        if d >= START and (i + 1 == len(m.cal) or m.cal[i + 1][:4] != d[:4]):
            on = [f for _, a, b, f in m.rows if a < d and (not b or b >= d)]; out[d[:4]] = (sum(f is not None and m.at[f][i] == i for f in on), len(on))
    return out, sorted(t for t, a, b, f in m.rows if not f and (not b or b >= START))


def report(m, names):
    usd = lambda x: "$" + format(round(x), ","); L = ["Stock books on the historical S&P 500 list, $10,000 from the %s close to %s, 0.15%% a side. Paper only." % (m.cal[bisect.bisect_left(m.cal, START)], m.cal[-1]),
                                                     "book | after tax, top rates (37%, 20%) | worst drop | after tax, example rates | Roth | worst drop | trades"]
    for name, make in [("S&P 500 (VOO)", lambda: hold("VOO")), ("equal-weight fund (RSP)", lambda: hold("RSP"))] + [(n, LINES[n]) for n in names]:
        t = e.taxed(0.37, 0.20, lambda: simulate(m, make())); x = simulate(m, make()); r = e.roth(lambda: simulate(m, make()))
        L.append("%s | %s | %.1f%% | %s | %s | %.1f%% | %d" % (name, usd(t["net"]), 100 * t["mdd"], usd(x["net"]), usd(r["net"]), 100 * r["mdd"], x["trades"]))
    c, lost = coverage(m); L.append("Members with prices: " + ", ".join("%s %d of %d" % (y, a, b) for y, (a, b) in c.items()))
    return "\n".join(L + ["Left out (%d former members, no usable prices; this flatters the books): %s" % (len(lost), " ".join(lost))]) + "\n"


def cmd_run(a):
    txt = report(load(), a.lines.split(",")); os.makedirs(a.dest, exist_ok=True); print(txt)
    with open(os.path.join(a.dest, "verdict.txt"), "w") as f:
        f.write(txt)


if __name__ == "__main__":
    p = argparse.ArgumentParser(); s = p.add_subparsers(required=True); s.add_parser("fetch").set_defaults(fn=cmd_fetch)
    r = s.add_parser("run"); r.add_argument("--lines", required=True); r.add_argument("--dest", required=True); r.set_defaults(fn=cmd_run); a = p.parse_args(); a.fn(a)
