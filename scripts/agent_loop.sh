#!/usr/bin/env bash
# The improvement agent's run (agent/PROGRAM.md): fresh headless Claude Code sessions, one improvement cycle each, until
# the run's hours are up, agent/STOP appears, or cycles keep failing. Work lands on a new branch agent/<run>, one commit per
# accepted change; Gemini and search spending is capped in code (python/agent_budget.py).
#
#   scripts/agent_loop.sh [hours=12] [budget_usd=300]
#   touch agent/STOP                     ends the run after the current cycle
#   AGENT_MODEL=<model> CLAUDE_BIN=<path> optional: the sessions' model (default claude-opus-5-5, the model that set this
#                                        up), the claude binary
#
# Afterwards: read agent/journal.md and agent/for_owner.md, `git log main..agent/<run>`, then `git checkout main` and merge
# what you want. Your running server isn't touched; server changes go live when you merge and restart.
set -u
cd "$(dirname "$0")/.."
HOURS=${1:-12}
BUDGET=${2:-300}
CYCLE_LIMIT_S=${AGENT_CYCLE_LIMIT_S:-7200}
AGENT_MODEL=${AGENT_MODEL:-claude-opus-5-5}
CLAUDE=${CLAUDE_BIN:-$(command -v claude || ls -d ~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null | sort -V | tail -1)}
[ -x "$CLAUDE" ] || { echo "No claude binary found (set CLAUDE_BIN)."; exit 1; }

if [ -n "${AGENT_RESUME_RUN:-}" ]; then
  # Resume a run on its own branch (AGENT_RESUME_RUN=<run id>, AGENT_DEADLINE=<epoch seconds>): first let any cycle of it
  # still working finish.
  RUN="$AGENT_RESUME_RUN"
  BRANCH="agent/$RUN"
  [ "$(git branch --show-current)" = "$BRANCH" ] || { echo "Not on $BRANCH."; exit 1; }
  while pgrep -f "cycle $RUN-c" > /dev/null; do sleep 30; done
else
  if [ -n "$(git status --porcelain)" ]; then
    echo "The working tree has uncommitted changes: commit them first, so the agent's work is separate."; exit 1
  fi
  RUN=$(date +%Y-%m-%d-%H%M)
  BRANCH="agent/$RUN"
  git checkout -b "$BRANCH" || exit 1
fi
export AGENT_SPEND_CAP_USD="$BUDGET" AGENT_RUN_ID="$RUN"
rm -f agent/STOP
mkdir -p agent/logs

# A scratch copy of the server for tests (server tests write the live database).
mkdir -p agent/scratch-server/cache
rsync -a --delete server/src/ agent/scratch-server/src/
rsync -a --delete server/prompts/ agent/scratch-server/prompts/
rsync -a --exclude ats-discovery server/data/ agent/scratch-server/data/
cp server/package.json server/tsconfig.json agent/scratch-server/
[ -e agent/scratch-server/node_modules ] || ln -s "$PWD/server/node_modules" agent/scratch-server/node_modules

# Keep the Mac awake while this script runs.
caffeinate -i -w $$ &

DEADLINE=${AGENT_DEADLINE:-$(( $(date +%s) + HOURS * 3600 ))}
CYCLE=${AGENT_RESUME_CYCLE:-0}
FAILS=0
echo "Run $RUN on $BRANCH: ${HOURS}h, \$${BUDGET} cap. Logs in agent/logs/."
while [ "$(date +%s)" -lt "$DEADLINE" ] && [ ! -f agent/STOP ]; do
  CYCLE=$((CYCLE + 1))
  ID="$RUN-c$CYCLE"
  LEFT=$(( (DEADLINE - $(date +%s)) / 60 ))
  STARTED=$(date +%s)
  PROMPT="You are cycle $ID of the improvement agent's run $RUN, on branch $BRANCH, with $LEFT minutes left in the run. Follow agent/PROGRAM.md exactly: read the state, do one cycle, journal it, then stop."
  echo "$(date '+%H:%M') cycle $CYCLE starting ($LEFT min left)"
  "$CLAUDE" -p "$PROMPT" --settings agent/settings.json --permission-mode dontAsk --output-format stream-json --verbose \
    ${AGENT_MODEL:+--model "$AGENT_MODEL"} < /dev/null > "agent/logs/$ID.jsonl" 2>&1 &
  PID=$!
  while kill -0 "$PID" 2>/dev/null; do
    if [ $(( $(date +%s) - STARTED )) -gt "$CYCLE_LIMIT_S" ] || [ "$(date +%s)" -gt $(( DEADLINE + 1800 )) ]; then
      echo "cycle $CYCLE over its time limit: stopping it"; kill "$PID"; sleep 10; kill -9 "$PID" 2>/dev/null
    fi
    sleep 30
  done
  wait "$PID"; CODE=$?
  ELAPSED=$(( $(date +%s) - STARTED ))
  echo "$(date '+%H:%M') cycle $CYCLE ended (exit $CODE, $((ELAPSED / 60)) min)"
  if [ "$(git branch --show-current)" != "$BRANCH" ]; then
    echo "The branch changed under the run: stopping."; break
  fi
  if [ "$CODE" -ne 0 ] && [ "$ELAPSED" -lt 120 ]; then FAILS=$((FAILS + 1)); else FAILS=0; fi
  if [ "$FAILS" -ge 3 ]; then echo "Three quick failures in a row (see agent/logs): stopping."; break; fi
  sleep 5
done

echo
echo "Run $RUN finished. Commits on $BRANCH:"
git log --oneline "main..$BRANCH"
python3 python/agent_budget.py
echo "Read agent/journal.md and agent/for_owner.md; uncommitted leftovers, if any:"
git status --short
