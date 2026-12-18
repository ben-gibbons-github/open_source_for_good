#!/bin/bash
# Publishes ready lean answers and re-balances every 5 minutes (stop it with: kill $(cat python/lean/publish_loop.pid))
cd "$(dirname "$0")/../.."
while true; do
  python3 python/lean/lean_db.py publish >> python/lean/publish.log 2>&1
  python3 python/rubric/rubric_rebalance.py run >> python/lean/publish.log 2>&1
  sleep 300
done
