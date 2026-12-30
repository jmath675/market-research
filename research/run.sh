#!/bin/bash
# Research queue for the GitHub job. A push that edits this file runs it; results/ is committed. Set -e: a failed download stops the run.
set -e
S=scripts; O=results; mkdir -p $O
# Data first, only what the test needs. compare.py: --only yahoo --names ^GSPC,^SP500TR. turns257.py: everything (no options).
# Stock tests: python $S/stocks.py fetch, then python $S/stocks.py run --lines NAME --dest $O/NAME
python $S/marketdata.py update --only yahoo --names ^GSPC,^SP500TR
python $S/marketdata.py update --only fred --names ICSA
python $S/levels278.py levels --dest $O/levels279   # tests 279 and 280
# Real SPY option chains, 2008-2025 (public, MIT; commit fixed). duckdb only reads the parquet files.
git clone -q --depth 1 --filter=blob:none --no-checkout https://github.com/anahatsingh-ui/options-dataset-hist /tmp/opt && git -C /tmp/opt checkout -q 37f6c456fe1a4775c875673fb8ef907d5cd2fd66 -- spy 
pip install -q duckdb 
python - <<'PY'
# Calls that test 278 could pick (the two expiries nearest 45 and 120 days, the three strikes nearest SPY), on every day they were quoted.
import duckdb
run = duckdb.sql
run("create table s as select cast(date as date) d, close s from '/tmp/opt/spy/underlying_prices.parquet'")
run("create table o as select cast(date as date) d, cast(expiration as date) e, strike k, bid b, ask a from read_parquet([%s]) where left(lower(type), 1) = 'c' and bid is not null and ask is not null and cast(expiration as date) - cast(date as date) <= 180" % ",".join("'/tmp/opt/spy/options_%d.parquet'" % y for y in range(2008, 2026)))
run("create table x as select d, e from (select d, e, row_number() over (partition by d, w order by abs(e - d - w), e) r from (select distinct d, e, w from o cross join (values (45), (120)) t(w) where (w = 45 and e - d between 30 and 60) or (w = 120 and e - d between 90 and 180))) where r <= 2")
run("create table c as select distinct e, k from (select o.e, o.k, row_number() over (partition by o.d, o.e order by abs(o.k - s.s), o.k) r from o join x using (d, e) join s using (d) where o.b > 0) where r <= 3")
run("copy (select o.d as date, o.e as expiry, o.k as strike, o.b as bid, o.a as ask from o join c using (e, k) order by 1, 2, 3) to '/tmp/quotes.csv' (header)")
run("copy (select d as date, s as close from s order by 1) to '/tmp/spot.csv' (header)")
PY
python $S/levels278.py options --quotes /tmp/quotes.csv --spot /tmp/spot.csv --dest $O/options278   # test 278
python $S/levels278.py curves --quotes /tmp/quotes.csv --spot /tmp/spot.csv --dest $O/curves278   # chart data
