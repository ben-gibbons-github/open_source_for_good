#!/bin/sh
# Start, stop and watch the dev server, the client and the apply layer without a terminal tab for each (the owner, 2026-11-04:
# "a script that allows you to stop & start the server / client at will ... view it on the client when it's healthy").
#
#   scripts/devctl.sh status                  what is running, whether the server answers, how fast, the layer's last pass
#   scripts/devctl.sh start   [server|client|layer|all]     (default: server and client)
#   scripts/devctl.sh stop    [server|client|layer|all]     (default: server and client)
#   scripts/devctl.sh restart [server|client|layer|all]
#   scripts/devctl.sh wait [seconds]          returns 0 once the server answers fast (default wait up to 300 s), else 1
#   scripts/devctl.sh logs <server|client|layer> [-f]
#   scripts/devctl.sh open                    opens the client in the browser
#
# The server is `npm run dev` in server/ (port 4200, tsx watch: it restarts by itself when a file under server/src changes),
# the client is `npm run dev` in client/ (vite, port 3210), the layer is server/green/run_layer.sh (the scoring-versions
# apply --watch loop: it applies released answers and re-scores; it competes with the server for the database, so a bulk
# re-score runs much faster with the server stopped: 940 employers in 3 minutes against about 5 an hour of that rate with it up).
# Logs and pid files live in server/cache/devctl/ (git-ignored cache).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="$ROOT/server/cache/devctl"
mkdir -p "$STATE"
SERVER_PORT=4200
CLIENT_PORT=3210

pid_of() { [ -f "$STATE/$1.pid" ] && cat "$STATE/$1.pid"; }
alive() { [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; }
listener() { lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null | head -1; }

kill_tree() {
  # the pid and everything it started
  for child in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$child"; done
  kill "$1" 2>/dev/null
}

health_ms() {
  # milliseconds for the server's cheap endpoint, or empty when it does not answer in 5 s
  t=$(curl -s -m 5 -o /dev/null -w '%{http_code} %{time_total}' "http://localhost:$SERVER_PORT/api/dev/override" 2>/dev/null) || return 1
  code=${t%% *}; secs=${t##* }
  [ "$code" = "200" ] || return 1
  awk -v s="$secs" 'BEGIN { printf "%d", s * 1000 }'
}

start_one() {
  case "$1" in
    server)
      if [ -n "$(listener $SERVER_PORT)" ]; then echo "server: already listening on :$SERVER_PORT"; return 0; fi
      (cd "$ROOT/server" && nohup npm run dev >"$STATE/server.log" 2>&1 & echo $! >"$STATE/server.pid")
      echo "server: starting (log: $STATE/server.log); it needs a couple of minutes before it answers: scripts/devctl.sh wait" ;;
    client)
      if [ -n "$(listener $CLIENT_PORT)" ]; then echo "client: already listening on :$CLIENT_PORT"; return 0; fi
      (cd "$ROOT/client" && nohup npm run dev >"$STATE/client.log" 2>&1 & echo $! >"$STATE/client.pid")
      echo "client: starting on http://localhost:$CLIENT_PORT (log: $STATE/client.log)" ;;
    layer)
      if alive "$(pid_of layer)" || pgrep -f 'scoringVersionsCli' >/dev/null; then echo "layer: already running"; return 0; fi
      (cd "$ROOT" && nohup sh server/green/run_layer.sh >>"$STATE/layer.log" 2>&1 & echo $! >"$STATE/layer.pid")
      echo "layer: starting (log: $STATE/layer.log)" ;;
    *) echo "unknown part: $1 (server, client, layer, all)"; return 2 ;;
  esac
}

stop_one() {
  case "$1" in
    server)
      p=$(pid_of server); [ -n "$p" ] && alive "$p" && kill_tree "$p"
      for p in $(pgrep -f 'tsx watch src/index.ts' 2>/dev/null); do kill_tree "$p"; done
      p=$(listener $SERVER_PORT); [ -n "$p" ] && kill "$p" 2>/dev/null
      rm -f "$STATE/server.pid"; echo "server: stopped" ;;
    client)
      p=$(pid_of client); [ -n "$p" ] && alive "$p" && kill_tree "$p"
      p=$(listener $CLIENT_PORT); [ -n "$p" ] && kill "$p" 2>/dev/null
      rm -f "$STATE/client.pid"; echo "client: stopped" ;;
    layer)
      p=$(pid_of layer); [ -n "$p" ] && alive "$p" && kill_tree "$p"
      for p in $(pgrep -f 'server/green/run_layer.sh' 2>/dev/null); do kill_tree "$p"; done
      for p in $(pgrep -f 'scoringVersionsCli' 2>/dev/null); do kill "$p" 2>/dev/null; done
      rm -f "$STATE/layer.pid"; echo "layer: stopped" ;;
    *) echo "unknown part: $1 (server, client, layer, all)"; return 2 ;;
  esac
}

parts() {
  case "${1:-}" in
    "") echo "server client" ;;
    all) echo "server client layer" ;;
    *) echo "$1" ;;
  esac
}

cmd="${1:-status}"; shift 2>/dev/null || true
case "$cmd" in
  start)   for part in $(parts "${1:-}"); do start_one "$part"; done ;;
  stop)    for part in $(parts "${1:-}"); do stop_one "$part"; done ;;
  restart) for part in $(parts "${1:-}"); do stop_one "$part"; done; sleep 3; for part in $(parts "${1:-}"); do start_one "$part"; done ;;
  wait)
    limit="${1:-300}"; waited=0
    while [ "$waited" -lt "$limit" ]; do
      ms=$(health_ms) && { echo "server healthy: answers in ${ms} ms (after ${waited} s)"; exit 0; }
      sleep 5; waited=$((waited + 5))
    done
    echo "server did not answer within ${limit} s (scripts/devctl.sh logs server)"; exit 1 ;;
  logs)
    f="$STATE/${1:-server}.log"; [ -f "$f" ] || { echo "no log yet: $f"; exit 1; }
    if [ "${2:-}" = "-f" ]; then tail -n 40 -f "$f"; else tail -n 60 "$f"; fi ;;
  open) open "http://localhost:$CLIENT_PORT" ;;
  status)
    sp=$(listener $SERVER_PORT); cp=$(listener $CLIENT_PORT)
    if [ -n "$sp" ]; then
      ms=$(health_ms) && echo "server: up (pid $sp, :$SERVER_PORT), answers in ${ms} ms" || echo "server: listening (pid $sp) but not answering yet (still starting, or busy)"
    else echo "server: stopped"; fi
    [ -n "$cp" ] && echo "client: up (pid $cp) http://localhost:$CLIENT_PORT" || echo "client: stopped"
    lp=$(pgrep -f 'scoringVersionsCli' 2>/dev/null | head -1)
    if [ -n "$lp" ]; then
      echo "layer: running (pid $lp)"
    else echo "layer: stopped"; fi
    f="$STATE/layer.log"; [ -f "$f" ] || f="$(ls -t /private/tmp/claude-*/*/*/scratchpad/layer_apply.log 2>/dev/null | head -1)"
    [ -n "${f:-}" ] && [ -f "$f" ] && { echo "layer, last pass:"; tail -c 400000 "$f" | grep '^\[scoring-versions\] 20' | tail -1 | cut -c1-200; }
    free=$(df -g "$ROOT" | awk 'NR==2 {print $4}'); echo "disk: ${free} GB free (the scoring claims stop under 20 GB)" ;;
  *) sed -n 2,16p "$0"; exit 2 ;;
esac
