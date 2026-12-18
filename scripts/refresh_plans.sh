#!/bin/bash
# Refreshes every pool's stored plan through the writer daemon (all python goes through python/lean/dbc.sh), in one command.
# Why (2026-11-30): the writer pools (lean_negsweep, lean_opensweep, lean_fixsweep, lean_serious, lean_whatitdoes, lean_addfacts)
# claim from a stored plan snapshot; a pool launched on a stale plan answers NO MORE WORK at once while go green still flags work.
# Run this before launching pools:  bash scripts/refresh_plans.sh [quick]
#   quick  = only the cheap plans (the sweeps and the serious matters); without it the add-facts plan and its flagged-employer scan run too (about 10 minutes).
cd "$(dirname "$0")/.." || exit 1
D="bash python/lean/dbc.sh py"
run() { echo "== $*"; $D "$@" 2>&1 | tail -1 | cut -c1-140; }
run lean/negsweep.py plan
run lean/negsweep.py plan --rest
run lean/opensweep.py plan
run lean/fixsweep.py plan personal
run lean/fixsweep.py plan entity
run lean/fixsweep.py plan stale
run lean/serious.py plan
run lean/item_judge.py plan
if [ "$1" != "quick" ]; then
  run lean/addfacts.py plan
  run lean/addfacts.py prewarm
fi
