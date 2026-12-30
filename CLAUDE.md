# market-research

Public repository: everything pushed here, job logs included, can be read by anyone, and stays in the git history.

## Never put here
- Anything about the owner's accounts, holdings, trades, tax rates or other personal details, or anything copied from a private repository without checking it for these.
- Raw market data (prices, index levels, FRED series), keys or tokens. `data/` is ignored by git; keep it so, and never print prices in bulk.
- Anything from the private price files. Stock tests download their own prices (`scripts/stocks.py`).

## Testing an idea
1. One page in `research/tests/NNN.md` (idea, exact rule, dates, pass rule), pushed before any run. Numbers continue the private repository's; check both for the next free one.
2. A fund or index idea is one more line in `scripts/compare.py`. A stock idea is one function and one line in `LINES` in `scripts/stocks.py` (S&P 500 members of each date, from 2017-11-30; prices, volumes and dividends only); judge it on the top-rates column against VOO. Up to 15% of the members of 2017 have no prices (3% by 2024), mostly companies that were bought or failed. In `results/stocks_check` that made a book of every member earn about 0.9 points a year more than the real equal-weight fund, so a pass must beat VOO by clearly more than that. Prove with a unit test that it only uses data known at the time.
3. Queue it in `research/run.sh` and push. GitHub runs it and commits `results/<name>/`. Never run price backtests or download prices in the Claude container.
4. Write the outcome in the same file. One fixed version: a miss is a fail and is not re-tuned.

Judge on after-tax ending value and worst drop, with costs of 0.15% a side. Give start and end dates with every return.

## Notes
- Tax rates come from the repository secrets TAX_SHORT and TAX_LONG when set, else the example rates in `engine.py`. Never print or commit them.
- Python 3.11, standard library only. Run `python3 run_tests.py` before a commit.
- `.github/workflows/podcast.yml` runs the private budget-dashboard repository's podcast jobs. Its data, scripts and episodes never go in this repository, its logs or its artifacts.
