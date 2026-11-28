#!/bin/sh
tmux new-session -d -s v3fresh "caffeinate -dimsu .venv/bin/python -m eval.v3_fresh run --berka ../lookahead-runs/data/berka --jobs 8 > logs/v3-fresh-run.log 2>&1"
