#!/bin/bash
# Research queue for the GitHub job. A push that edits this file runs it; results/ is committed. Set -e: a failed download stops the run.
set -e
S=scripts; O=results; mkdir -p $O
# Data first, only what the test needs. compare.py: --only yahoo --names ^GSPC,^SP500TR. turns257.py: everything (no options).
# Stock tests: python $S/stocks.py fetch, then python $S/stocks.py run --lines NAME --dest $O/NAME
python $S/marketdata.py update --only yahoo,fred --names ^GSPC,^SP500TR,ICSA
python $S/def281.py run --dest $O/def281      # test 281
