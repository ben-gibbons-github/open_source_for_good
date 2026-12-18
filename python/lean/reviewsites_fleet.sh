#!/bin/bash
# One-shot helper (the owner, 2026-11-22: five extra Glassdoor / Indeed searches for every employer whose QoL summary states no rating). A daemon `py` call ends after about 15 minutes, so this repeats
# `reviewsites.py run` rounds until no employer is short of REQUIRED searches (reviewsites.py audit) or three rounds in a row add nothing; it ends by itself and is not a loop attached to the daemon.
#   bash python/lean/reviewsites_fleet.sh [--reverse]
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT" || exit 1
DC="bash python/lean/dbc.sh"; LOG="/private/tmp/claude-501/rs/fleet$1$2.log"; mkdir -p "$(dirname "$LOG")"
stalls=0; last=-1
for round in $(seq 1 60); do
  short=$($DC py lean/reviewsites.py audit 2>/dev/null | tail -1 | sed -n 's/.*"short": \([0-9]*\).*/\1/p')
  echo "$(date +%T) round $round: short=$short" >> "$LOG"
  [ -z "$short" ] && { sleep 30; continue; }
  [ "$short" -le 0 ] && break
  if [ "$short" -eq "$last" ]; then stalls=$((stalls+1)); else stalls=0; fi
  [ "$stalls" -ge 3 ] && break
  last=$short
  $DC py lean/reviewsites.py run --workers 16 $1 $2 >> "$LOG" 2>&1
done
echo "$(date +%T) fleet done" >> "$LOG"
