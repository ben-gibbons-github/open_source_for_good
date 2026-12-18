#!/bin/bash
# Keeps the central database daemon (python/lean/dbd.py) running, always (the owner, 2026-11-15: "make sure that the daemon is always running & never shuts itself down without explicit direction").
#   - it restarts the daemon whenever it is gone (a crash, a kill, a failed start) after 2 seconds;
#   - it restarts a daemon that is alive but does not answer PING (a hang): 10 misses 30 s apart once its socket exists, or 15 minutes with no socket (the warm-up takes about 3);
#   - it ignores hangups, so closing the terminal that started it does not end it;
#   - it parks (stays alive, starts nothing) while python/lean/dbd.stop exists: `bash python/lean/dbc.sh daemon stop` writes it, `rm python/lean/dbd.stop` starts the daemon again.
# Start it once, detached:  cd <repo> && setsid nohup bash python/lean/dbd.sh > /dev/null 2>&1 &     Stop everything: bash python/lean/dbc.sh daemon stop, then kill $(cat python/lean/dbd_loop.pid)
cd "$(dirname "$0")/../.."
case "${1:-}" in
  -h|--help) echo "usage: bash python/lean/dbd.sh   (no arguments: keeps the writer daemon up; start it once, detached, see the header)"; exit 0 ;;
esac
# One supervisor only (the owner: never a second one; two daemons fail go green step 1). A second launch exits at once, starting nothing.
if [ -f python/lean/dbd_loop.pid ]; then
  other=$(cat python/lean/dbd_loop.pid 2>/dev/null)
  if [ -n "$other" ] && [ "$other" != "$$" ] && kill -0 "$other" 2>/dev/null && ps -o command= -p "$other" 2>/dev/null | grep -q dbd.sh; then
    echo "dbd.sh: a supervisor is already running (pid $other); not starting a second one" >&2
    exit 1
  fi
fi
trap '' HUP
echo $$ > python/lean/dbd_loop.pid
while true; do
  if [ -f python/lean/dbd.stop ]; then sleep 5; continue; fi
  python3 python/lean/dbd.py >> python/lean/dbd.log 2>&1 &
  DP=$!
  waited=0
  misses=0
  while kill -0 "$DP" 2>/dev/null; do
    sleep 30
    if [ -f python/lean/dbd.stop ]; then kill "$DP" 2>/dev/null; break; fi
    if [ -S python/lean/dbd.sock ]; then
      if printf 'PING\n' | nc -U -w 5 python/lean/dbd.sock 2>/dev/null | grep -q PONG; then misses=0; else misses=$((misses + 1)); fi
      if [ "$misses" -ge 10 ]; then echo "dbd.sh: the daemon (pid $DP) did not answer PING for 5 minutes: restarting it" >> python/lean/dbd.log; kill -9 "$DP" 2>/dev/null; break; fi
    else
      waited=$((waited + 30))
      if [ "$waited" -ge 900 ]; then echo "dbd.sh: the daemon (pid $DP) has no socket after 15 minutes: restarting it" >> python/lean/dbd.log; kill -9 "$DP" 2>/dev/null; break; fi
    fi
  done
  wait "$DP" 2>/dev/null
  rc=$?
  echo "dbd.sh: the daemon (pid $DP) ended with status $rc at $(date '+%Y-%m-%d %H:%M:%S'); restarting it unless dbd.stop exists" >> python/lean/dbd.log
  sleep 2
done
