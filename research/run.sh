#!/bin/bash
# Research queue for the GitHub job. A push that edits this file runs it; results/ is committed. Set -e: a failed download stops the run.
set -e
S=scripts; O=results; mkdir -p $O
# Data first, only what the test needs. compare.py: --only yahoo --names ^GSPC,^SP500TR. turns257.py: everything (no options).
# Stock tests: python $S/stocks.py fetch, then python $S/stocks.py run --lines NAME --dest $O/NAME
python $S/stocks.py fetch
python $S/stocks.py run --lines all,momentum20 --dest $O/stocks_check      # checks the data and the accounting, not a test of an idea
