#!/bin/zsh
# Every morning (launchd: scripts/com.jobsearchforgood.report-reminder.plist): pull visitors' reports from production and,
# when some wait, leave agent/REPORTS_PENDING.md (which CLAUDE.md asks every agent session to clear first) and a macOS
# notification (agent/REPORTS.md; the owner, 2026-10-06: "Every 24h, make a script that reminds you to pull down the new
# issues"). The note holds only how many wait and their ids; reports themselves stay in python/data/reports/.
cd "${0:A:h}/.." || exit 1
export PATH="/opt/anaconda3/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
mkdir -p python/data/reports
LOG=python/data/reports/reminder.log
echo "== $(date '+%Y-%m-%d %H:%M')" >> "$LOG"
python3 python/report_triage.py pull >> "$LOG" 2>&1 || echo "pull failed (see above)" >> "$LOG"
PENDING=$(python3 python/report_triage.py pending 2>> "$LOG")
COUNT=${PENDING%% *}
if [[ "$COUNT" == <-> && "$COUNT" -gt 0 ]]; then
  cat > agent/REPORTS_PENDING.md <<NOTE
# Visitors' reports waiting ($(date '+%Y-%m-%d'))

$COUNT report(s) not yet handled: ${PENDING#* }

Work through them by agent/REPORTS.md: \`python3 python/report_triage.py list\`, verify each claim with outside sources,
act, and record it with \`python3 python/report_triage.py done ID --outcome ... --note ...\`. Delete this file when none wait.
NOTE
  osascript -e "display notification \"$COUNT report(s) wait: see agent/REPORTS_PENDING.md\" with title \"Job Search for Good\"" 2>/dev/null
else
  rm -f agent/REPORTS_PENDING.md
fi
