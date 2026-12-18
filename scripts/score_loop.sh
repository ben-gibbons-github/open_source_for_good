#!/usr/bin/env bash
# Evidence scoring from the vibe ranks, top down (the owner, 2026-10-11): headless Claude Code sessions, one employer each,
# WORKERS at a time, on a small model, by agent/hand_score_brief.md. Each worker takes the next employer in the queue
# (python/vibe/rank_db.py claim: highest adjusted vibe score first), has its evidence prepared if it isn't, scores it, and
# the outcome is logged with its time, so the rate can be read (python/vibe/rank_db.py rate).
#
#   scripts/score_loop.sh [max_employers=1000] [workers=8]
#   touch agent/SCORE_STOP                 ends the run after the employers being scored
#   SCORE_MODEL=<model>                    the workers' model (default claude-haiku-5-5)
#   SCORE_PREPARE_BUDGET=<usd>             most to spend preparing evidence in this run (default 25; about 2.2 cents each)
set -u
cd "$(dirname "$0")/.."
MAX=${1:-1000}
WORKERS=${2:-8}
SCORE_MODEL=${SCORE_MODEL:-claude-haiku-5-5}
BUDGET=${SCORE_PREPARE_BUDGET:-25}
LIMIT_S=${SCORE_LIMIT_S:-2400}
CLAUDE=${CLAUDE_BIN:-$(command -v claude || ls -d ~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null | sort -V | tail -1)}
[ -x "$CLAUDE" ] || { echo "No claude binary found (set CLAUDE_BIN)."; exit 1; }
RUN=$(date +%Y%m%d-%H%M%S)
mkdir -p agent/score_logs /tmp/jsfg-hand-answers
LOG="agent/score_logs/$RUN.log"
RATE="agent/score_logs/outcomes.tsv"       # time, worker, key, outcome, seconds: one line an employer, across runs
SPENT="agent/score_logs/$RUN.prepared"     # one line for each employer whose evidence this run paid to prepare
: > "$SPENT"
rm -f agent/SCORE_STOP
EACH=$(( (MAX + WORKERS - 1) / WORKERS ))
echo "$(date '+%H:%M') run $RUN: up to $MAX employers, $WORKERS workers, model $SCORE_MODEL, prepare budget \$$BUDGET" | tee -a "$LOG"

worker() {
  local w=$1 n=0 key who="hk-$1" started pid outcome
  while [ "$n" -lt "$EACH" ] && [ ! -e agent/SCORE_STOP ]; do
    key=$(python3 python/vibe/rank_db.py claim "$who" 2>> "$LOG")
    [ -n "$key" ] || { echo "$(date '+%H:%M') $who: the queue is empty" >> "$LOG"; break; }
    n=$((n + 1)); started=$(date +%s)
    if ! python3 python/hand_score.py view "$key" > /dev/null 2>&1; then
      # Not prepared yet: its searches cost about 2.2 cents; stop preparing when the run's budget is spent.
      if [ "$(wc -l < "$SPENT")" -ge "$(python3 -c "print(int($BUDGET / 0.022))")" ]; then
        echo "$(date '+%H:%M') $who: prepare budget spent; $key left for a later run" >> "$LOG"
        python3 python/vibe/rank_db.py finish "$key" "$who" "unprepared" >> "$LOG" 2>&1; break
      fi
      echo "$key" >> "$SPENT"
      python3 python/hand_score.py prepare "$key" --max-spend 0.10 >> "$LOG" 2>&1
      python3 python/hand_score.py view "$key" > /dev/null 2>&1 || {
        python3 python/vibe/rank_db.py finish "$key" "$who" "not-preparable" >> "$LOG" 2>&1
        printf '%s\t%s\t%s\t%s\t%s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$who" "$key" "not-preparable" "$(( $(date +%s) - started ))" >> "$RATE"; continue; }
    fi
    PROMPT="Read agent/hand_score_brief.md and follow it exactly. KEY is: $key   WHO is: $who"
    "$CLAUDE" -p "$PROMPT" --model "$SCORE_MODEL" --settings agent/settings.json --permission-mode dontAsk \
      < /dev/null > "agent/score_logs/$RUN-$who-$n.out" 2>&1 &
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
      [ $(( $(date +%s) - started )) -gt "$LIMIT_S" ] && { kill "$pid"; sleep 5; kill -9 "$pid" 2>/dev/null; }
      sleep 5
    done
    # Recorded if the ledger holds a row for this key by this worker; else what the session said.
    if python3 - "$key" "$who" <<'PY' 2>/dev/null
import json, sys
key, who = sys.argv[1:3]
hit = any(json.loads(line).get('key') == key and json.loads(line).get('by', '').endswith(':' + who)
          for line in open('python/experiments/hand_answers/pipeline_hand.jsonl') if line.strip())
sys.exit(0 if hit else 1)
PY
    then outcome=recorded
    elif grep -q "RESULT: dropped" "agent/score_logs/$RUN-$who-$n.out"; then outcome=dropped
    else outcome=failed; fi
    grep -q "GRAVE: yes" "agent/score_logs/$RUN-$who-$n.out" && echo "$key" >> agent/score_logs/grave.txt
    python3 python/vibe/rank_db.py finish "$key" "$who" "$outcome" >> "$LOG" 2>&1
    printf '%s\t%s\t%s\t%s\t%s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$who" "$key" "$outcome" "$(( $(date +%s) - started ))" >> "$RATE"
    echo "$(date '+%H:%M') $who: $key $outcome ($(( $(date +%s) - started ))s)" >> "$LOG"
  done
}

for w in $(seq 1 "$WORKERS"); do worker "$w" & done
wait
echo "$(date '+%H:%M') run $RUN over" | tee -a "$LOG"
