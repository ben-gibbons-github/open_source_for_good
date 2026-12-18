#!/usr/bin/env bash
# Vibe ranks for every employer with jobs (python/vibe/rank_db.py; the owner, 2026-10-11): fresh headless Claude Code
# sessions, one sheet of 100 employers each, WORKERS at a time, biggest employers first, until MAX more employers are ranked,
# python/vibe/RANK_STOP appears, or sheets keep failing. A reader may only read its sheet and write its lines; this script
# files them (rank_db.py add) and gives a failed sheet's employers back to the pool (release).
#
#   scripts/rank_loop.sh [max_employers=20000] [workers=4]
#   touch python/vibe/RANK_STOP           ends the run after the sheets being read
#   RANK_MODEL=<model> CLAUDE_BIN=<path>  optional: the readers' model (default claude-haiku-5-5: on 600 employers the
#                                         pipeline had scored, the small model's ranks agreed with its scores as well as the
#                                         larger models' did, 2026-10-11), the claude binary
#
# Progress: python3 python/vibe/rank_db.py status; this run's log is python/vibe/rank_logs/<run>.log.
set -u
cd "$(dirname "$0")/.."
ROOT=$(pwd)
NEUTRAL=$(mktemp -d /tmp/rank-reader.XXXXXX)
MAX=${1:-20000}
WORKERS=${2:-4}
SIZE=100
RANK_MODEL=${RANK_MODEL:-claude-haiku-5-5}
SHEET_LIMIT_S=${RANK_SHEET_LIMIT_S:-600}
CLAUDE=${CLAUDE_BIN:-$(command -v claude || ls -d ~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null | sort -V | tail -1)}
[ -x "$CLAUDE" ] || { echo "No claude binary found (set CLAUDE_BIN)."; exit 1; }
RUN=$(date +%Y%m%d-%H%M%S)
mkdir -p python/vibe/rank_answers python/vibe/rank_logs
LOG="python/vibe/rank_logs/$RUN.log"
rm -f python/vibe/RANK_STOP
SHEETS_EACH=$(( (MAX / SIZE + WORKERS - 1) / WORKERS ))
echo "$(date '+%H:%M') run $RUN: up to $MAX employers, $WORKERS workers, $SHEETS_EACH sheets each, model $RANK_MODEL" | tee -a "$LOG"

worker() {
  local w=$1 done_=0 failed=0 tag file out
  while [ "$done_" -lt "$SHEETS_EACH" ] && [ ! -e python/vibe/RANK_STOP ] && [ "$failed" -lt 3 ]; do
    out=$(python3 python/vibe/rank_db.py sheets --reader "loop-$RUN-w$w" --count 1 --size "$SIZE" 2>> "$LOG")
    tag=$(basename "${out%%.md*}")
    [ -n "$out" ] && [ -f "python/vibe/rank_sheets/$tag.md" ] || { echo "$(date '+%H:%M') w$w: nobody left to rank" >> "$LOG"; break; }
    file="python/vibe/rank_answers/$tag.jsonl"
    PROMPT="You are a blind reader. Read exactly one file, $ROOT/python/vibe/rank_sheets/$tag.md; its header is your complete instructions. Open no other file (no guide, even if your context names one) and run no search of any kind. Grade every employer in the sheet's order, one line of JSON each, and write them all to the file $ROOT/$file in one go. This is a quick first-impression grade, a few seconds an employer. Then reply with the single word done."
    # Run from outside the repository, so a reader loads none of the repo's instructions (CLAUDE.md, memory): it sees only its
    # prompt and the sheet, which it reads by its absolute path.
    (cd "$NEUTRAL" && exec "$CLAUDE" -p "$PROMPT" --model "$RANK_MODEL" --allowedTools "Read" "Write" --permission-mode acceptEdits \
      < /dev/null > "$ROOT/python/vibe/rank_logs/$tag.out" 2>&1) &
    local pid=$! started=$(date +%s)
    while kill -0 "$pid" 2>/dev/null; do
      [ $(( $(date +%s) - started )) -gt "$SHEET_LIMIT_S" ] && { kill "$pid"; sleep 5; kill -9 "$pid" 2>/dev/null; }
      sleep 2
    done
    if [ -f "$file" ] && python3 python/vibe/rank_db.py add "$tag" "$file" >> "$LOG" 2>&1; then
      done_=$((done_ + 1)); failed=0; rm -f "python/vibe/rank_logs/$tag.out"
    else
      failed=$((failed + 1))
      echo "$(date '+%H:%M') w$w: $tag failed ($(( $(date +%s) - started ))s): $(tail -c 300 "python/vibe/rank_logs/$tag.out" 2>/dev/null | tr '\n' ' ')" >> "$LOG"
      python3 python/vibe/rank_db.py release "$tag" >> "$LOG" 2>&1
    fi
  done
  echo "$(date '+%H:%M') w$w: finished, $done_ sheets filed, last failures in a row $failed" >> "$LOG"
}

for w in $(seq 1 "$WORKERS"); do worker "$w" & done
wait
echo "$(date '+%H:%M') run $RUN over" | tee -a "$LOG"
python3 python/vibe/rank_db.py status | tee -a "$LOG"
