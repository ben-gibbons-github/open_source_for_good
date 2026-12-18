#!/bin/bash
# The polite crawler fleet (the owner, 2026-11-19: "as soon as it detects unfetched html pages, it deploys a whole fleet of polite crawlers").
# Go green step 3 starts this detached whenever search results have no cached page. ONE fleet runs at a time (a second one would exceed this machine's connection-rate cap and hit hosts twice:
# source_cache.py already runs several crawler processes with many threads, one request at a time per host, robots.txt first, our crawler's name). It repeats fetch rounds (one call is cut off
# after about 15 minutes) until nothing is left to fetch, then compares the pages with their snippets and syncs the invalid sources. It ends by itself; it is not a loop on the daemon.
# At the start of every round and at the end it writes python/lean/work/crawl_fleet_status.js (window.FLEET = the URLs still to fetch), which greenDashboard.html reloads every 30 s
# (the owner, 2026-11-20: "urls left isn't dropping in the html").
# A count the daemon could not give (it was restarting) is NEVER read as zero (2026-11-20: a daemon restart made the first version end early): it is asked again, every 20 s, up to 30 minutes.
#   bash python/lean/crawl_fleet.sh            # starts a fleet unless one is running (prints which)
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT" || exit 1
LOCK="$ROOT/python/lean/work/crawl_fleet.lock"
LOG="$ROOT/python/lean/work/crawl_fleet.log"
STATUS="$ROOT/python/lean/work/crawl_fleet_status.js"
mkdir -p "$ROOT/python/lean/work"
if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK" 2>/dev/null)" 2>/dev/null; then echo "a crawler fleet is already running (pid $(cat "$LOCK"))"; exit 0; fi
echo $$ > "$LOCK"
trap 'rm -f "$LOCK"' EXIT
echo "$(date '+%F %T') fleet started" >> "$LOG"
DC="bash python/lean/dbc.sh"
status() {   # $1 = left, $2 = round, $3 = running (true|false)
  printf 'window.FLEET={left:%s,hosts:0,round:%s,at:"%s",ms:%s000,running:%s};\n' "$1" "$2" "$(date +%T)" "$(date +%s)" "$3" > "$STATUS.tmp" && mv "$STATUS.tmp" "$STATUS"
}
count() {   # prints the URLs left, or nothing when the daemon gave no number; retries for up to 30 minutes
  local n i
  for i in $(seq 1 90); do
    n=$($DC py lean/source_cache.py todocount 2>/dev/null | tail -1 | sed -n 's/.*"todo": \([0-9]*\).*/\1/p')
    [ -n "$n" ] && { echo "$n"; return 0; }
    sleep 20
  done
  return 1
}
stalls=0
left=0
for round in $(seq 1 400); do
  left=$(count) || { echo "$(date '+%T') the daemon gave no count for 30 minutes: stopping" >> "$LOG"; break; }
  echo "$(date '+%T') round $round: $left urls left" >> "$LOG"
  status "$left" "$round" true
  [ "$left" -le 0 ] && break
  $DC py lean/source_cache.py fetch --limit 9000 >> "$LOG" 2>&1
  after=$(count) || after=""
  [ -n "$after" ] && status "$after" "$round" true
  if [ -n "$after" ] && [ "$after" -ge "$left" ]; then stalls=$((stalls + 1)); else stalls=0; fi
  [ "$stalls" -ge 3 ] && { echo "$(date '+%T') no progress in 3 rounds: stopping" >> "$LOG"; break; }
done
$DC py lean/source_cache.py unreachable >> "$LOG" 2>&1      # the owner, 2026-11-20 (popup): a host that times out on every try is recorded as unreachable, not left uncached
$DC py lean/source_cache.py verdicts >> "$LOG" 2>&1
$DC py lean/source_validity.py sync >> "$LOG" 2>&1
final=$(count) || final="$left"
status "${final:-$left}" 0 false
echo "$(date '+%F %T') fleet finished" >> "$LOG"
