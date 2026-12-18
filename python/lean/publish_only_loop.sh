#!/bin/bash
# Publishes ready lean answers and writes their citations every 3 minutes (the re-balance has its own loop: rebalance_loop.sh)
cd "$(dirname "$0")/../.."
while true; do
  python3 python/lean/lean_db.py publish >> python/lean/publish.log 2>&1
  sleep 180
done
