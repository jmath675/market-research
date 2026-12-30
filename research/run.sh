#!/bin/bash
# Research queue for the GitHub job. A push that edits this file runs it; results/ is committed. Set -e: a failed download stops the run.
set -e
S=scripts; O=results; mkdir -p $O
# Data first, only what the test needs. compare.py: --only yahoo --names ^GSPC,^SP500TR. turns257.py: everything (no options).
# Stock tests: python $S/stocks.py fetch, then python $S/stocks.py run --lines NAME --dest $O/NAME
python $S/marketdata.py update --only yahoo --names ^GSPC,^SP500TR
python $S/marketdata.py update --only fred --names ICSA
python $S/mixes288.py mixes --dest $O/mixes288   # test 288
# Real SPY, QQQ and IWM option chains (public, MIT; commit fixed). duckdb only reads the parquet files.
git clone -q --depth 1 --filter=blob:none --no-checkout https://github.com/anahatsingh-ui/options-dataset-hist /tmp/opt && git -C /tmp/opt checkout -q 37f6c456fe1a4775c875673fb8ef907d5cd2fd66 -- spy qqq iwm
pip install -q duckdb; mkdir -p /tmp/q
python - <<'PY'
# Every contract tests 289 and 290 could pick (30 to 180 days left, near one of its strikes), on every day it was quoted.
import duckdb
run = duckdb.sql
for t in ("iwm", "spy", "qqq"):
    run("create or replace table s as select cast(date as date) d, close s from '/tmp/opt/%s/underlying_prices.parquet'" % t)
    run("create or replace table o as select cast(date as date) d, cast(expiration as date) e, left(lower(type), 1) t, strike k, max(bid) b, min(ask) a from read_parquet('/tmp/opt/%s/options_*.parquet') where bid is not null and ask is not null and cast(expiration as date) - cast(date as date) <= 180 group by all" % t)
    run("create or replace table c as select distinct e, t, k from o join s using (d) where e - d between 30 and 180 and ((t = 'c' and k / s.s between 0.97 and 1.03) or (t = 'p' and k / s.s between 0.78 and 1.03))")
    run("copy (select o.d as date, o.e as expiry, o.t as type, o.k as strike, o.b as bid, o.a as ask from o join c using (e, t, k) order by 1, 2, 3, 4) to '/tmp/q/%s_quotes.csv' (header)" % t)
    run("copy (select d as date, s as close from s order by 1) to '/tmp/q/%s_spot.csv' (header)" % t)
PY
wc -l /tmp/q/*.csv
python $S/mixes288.py margin --dir /tmp/q --dest $O/margin289   # test 289
python $S/mixes288.py confidence --dir /tmp/q --dest $O/confidence290   # test 290
