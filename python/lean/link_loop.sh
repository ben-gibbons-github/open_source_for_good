#!/bin/bash
# Reads the cited links politely (python/lean/link_check.py), then refreshes the dead-link queue (linkrot.py). Stop: kill $(cat python/lean/link_loop.pid)
cd "$(dirname "$0")/../.."
echo $$ > python/lean/link_loop.pid
while true; do
  python3 python/lean/link_check.py --limit 3000 --workers 8 >> python/lean/link_check.log 2>&1
  python3 python/lean/linkrot.py >> python/lean/link_check.log 2>&1
  sleep 120
done
