#!/bin/sh
# The production start (Dockerfile CMD; DEPLOY_FLY.md). A database uploaded as <name>.next is moved into place before the
# server opens anything: the old file's WAL and shared-memory files go first, so they can't be replayed onto the new one
# (the server quarantines a malformed database and starts empty). The old file stays as <name>.previous until the new one
# is checked, then is deleted by hand.
cd /app/server/cache 2>/dev/null && for name in scraped_jobs.sqlite search_index.sqlite; do
  if [ -f "$name.next" ]; then
    rm -f "$name-wal" "$name-shm"
    if [ -f "$name" ]; then mv "$name" "$name.previous"; fi
    mv "$name.next" "$name"
    echo "[start] $name replaced by the uploaded copy"
  fi
done
cd /app/server && exec node dist/index.js
