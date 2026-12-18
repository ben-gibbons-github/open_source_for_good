#!/bin/bash
# Keeps the dev server AND the dev client (vite, http://localhost:3010/) alive (the owner, 2026-11-14: "run the server & keep it alive to satisfy the check"): every 15 s, if nothing listens on :4000 the server is started (cache-only
# scraping, no file watcher: the mode the go green checks run against), and if the running server holds more than 10.3 GB resident (its heap limit is 12 GB; it crashed there once) it is
# restarted before it can crash. The pid goes to server/cache/devctl/server.pid, which go green's step 6 reads. Start/stop it with `bash python/lean/dbc.sh green keeper start|stop`.
cd "$(dirname "$0")/../server" || exit 1
STATE=cache/devctl
mkdir -p "$STATE"
echo $$ > "$STATE/keeper.pid"
start_server() {
  CACHE_ONLY_SCRAPING=1 NODE_OPTIONS=--max-old-space-size=12288 nohup npx tsx src/index.ts >> "$STATE/server.log" 2>&1 &
  echo $! > "$STATE/server.pid"
  echo "$(date '+%F %T') keeper: started the server (pid $!)" >> "$STATE/keeper.log"
}
start_client() {
  ( cd ../client && nohup npm run dev >> "../server/$STATE/client.log" 2>&1 & echo $! > "../server/$STATE/client.pid" )
  echo "$(date '+%F %T') keeper: started the client" >> "$STATE/keeper.log"
}
while true; do
  lsof -ti tcp:3010 -sTCP:LISTEN >/dev/null 2>&1 || start_client
  if ! lsof -ti tcp:4000 -sTCP:LISTEN >/dev/null 2>&1; then
    pid=$(cat "$STATE/server.pid" 2>/dev/null)
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && { sleep 30; lsof -ti tcp:4000 -sTCP:LISTEN >/dev/null 2>&1 && continue; kill "$pid" 2>/dev/null; }
    start_server
  else
    pid=$(lsof -ti tcp:4000 -sTCP:LISTEN | head -1)
    rss=$(ps -o rss= -p "$pid" 2>/dev/null | tr -d ' ')
    if [ -n "$rss" ] && [ "$rss" -gt 10800000 ]; then
      echo "$(date '+%F %T') keeper: the server holds $((rss / 1048576)) GB resident, restarting it before it crashes" >> "$STATE/keeper.log"
      kill "$pid"; sleep 10; start_server
    fi
  fi
  sleep 15
done
