#!/bin/bash
# Part 4: every fact-check re-scores its employer; this loop re-balances and exports the new grades every 10 minutes
# (stop it with: kill $(cat python/lean/rebalance_loop.pid))
cd "$(dirname "$0")/../.."
while true; do
  python3 python/rubric/rubric_rebalance.py run >> python/lean/rebalance.log 2>&1
  sleep 600
done
