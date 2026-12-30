# market-research

Backtests of simple index and fund strategies, after tax and in a tax-free account. Research only: nothing here places orders, and nothing here is financial advice.

- `scripts/compare.py` runs every strategy on every market and on invented 20-year histories; `scripts/engine.py` does the accounting.
- `research/tests/` holds each test's plan, written before its first run, and its outcome. `results/` holds the output of the runs.
- Prices are downloaded during each run and never stored here. Tax rates default to examples (24% short-term, 15% long-term).

Python 3.11, standard library only. `python3 run_tests.py` runs the offline tests.
