#!/bin/bash
# Research queue for the GitHub job. A push that edits this file runs it; results/ is committed. Set -e: a failed download stops the run.
set -e
S=scripts; O=results; mkdir -p $O
# Data first, only what the test needs. compare.py: --only yahoo --names ^GSPC,^SP500TR. turns257.py: everything (no options).
echo "Queue is empty"
