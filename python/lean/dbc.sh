#!/bin/bash
# The python-free client of the writer daemon (python/lean/dbd.py), the owner, 2026-11-13: "move the python calls into the daemon". Pools and workers call THIS, never python3:
#   bash python/lean/dbc.sh cleanup claim WORKER --n 8        # prints a sheet as one JSON line, or NO MORE WORK
#   bash python/lean/dbc.sh cleanup file SHEET OUT_FILE       # tools: cleanup, negatives, whatitdoes (and serious: file SHEET OUT_FILE WORKER)
#   bash python/lean/dbc.sh cleanup release SHEET
# It prints exactly what the tool's own CLI prints. While the daemon restarts (its scans warm for about 3 minutes) it waits.
SOCK="$(cd "$(dirname "$0")" && pwd)/dbd.sock"
for i in $(seq 1 180); do
  [ -S "$SOCK" ] && break
  sleep 5
done
[ -S "$SOCK" ] || { echo "the writer daemon is not running: bash python/lean/dbd.sh &" >&2; exit 1; }
# 2026-12-05 (flaw): a call waiting on a daemon that was then replaced hung for up to an hour (30 pool lanes stalled after one restart). A per-call watcher, which ends with the call, closes the connection when dbd.pid changes.
PIDF="$(dirname "$SOCK")/dbd.pid"
START="$(cat "$PIDF" 2>/dev/null)"
REQ="CLI $*"
nc -U -w 3700 "$SOCK" <<<"$REQ" &
NC=$!
( while kill -0 $NC 2>/dev/null; do sleep 5; if [ "$(cat "$PIDF" 2>/dev/null)" != "$START" ]; then sleep 10; kill $NC 2>/dev/null; break; fi; done ) >/dev/null 2>&1 &
WATCH=$!
disown $WATCH 2>/dev/null
wait $NC
RC=$?
kill $WATCH 2>/dev/null
if [ $RC -ne 0 ] && [ "$(cat "$PIDF" 2>/dev/null)" != "$START" ]; then echo "the writer daemon restarted while this call waited: run it again" >&2; fi
exit $RC
