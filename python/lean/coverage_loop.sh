#!/bin/bash
# Rewrites server/cache/scored_coverage.json (the dev popover's numbers) every 5 minutes. Stop: kill $(cat python/lean/coverage_loop.pid)
cd "$(dirname "$0")/../.."
echo $$ > python/lean/coverage_loop.pid
while true; do
  python3 python/rubric/scored_coverage.py >> python/lean/coverage.log 2>&1
  sleep 300
done
