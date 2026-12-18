#!/bin/bash
# The loop between go green's step 4 and step 11 and back (the owner's goal, 2026-12-11: "optimize the throughput between the phases. The pipeline from step 11
# back to step 4 and back again"). Each command replaces a hand-run chain that cost turns, sleeps and guesses; none starts a loop, a timer or a thread, and all python
# goes through the daemon (dbc.sh).
#
#   bash scripts/loop.sh go            # start a go green run, wait for it, print what failed (one command instead of run + sleeps + status + report greps)
#   bash scripts/loop.sh wait [MIN]    # wait for the run in progress (default 12 minutes), then print the same summary
#   bash scripts/loop.sh summary       # the last run's failing checks: name, count line, first examples, the fix
#   bash scripts/loop.sh sources       # after new searches / sources: fetch the pages, compare them with their snippets, sync validity (the chain the daemon's
#                                      #   nags list in four separate paragraphs), then print what is left unjudged
#   bash scripts/loop.sh unstick       # free every stale item-judge lease so the last items are never held by a dead worker, and print what a pool can claim now
#   bash scripts/loop.sh deep [HOURS|off]  # let step 11's deep Haiku checks run for HOURS (default 4) whatever step 4 shows (the owner's idea, 2026-12-11)
#   bash scripts/loop.sh stuck         # the employers the writers' serve caps stopped offering, and the most-refused drafts of the last day: the handful to read by hand
#   bash scripts/loop.sh backlog       # what a pool could claim RIGHT NOW (the daemon's pending jobs, judged items, openings, floor audit, error queue), one screen
cd "$(dirname "$0")/.." || exit 1
DBC="bash python/lean/dbc.sh"

summary() {
  node -e '
    const fs = require("fs")
    let r; try { r = JSON.parse(fs.readFileSync("server/cache/green_report.json", "utf8")) } catch { console.log("no report yet"); process.exit(0) }
    const f = r.failures || []
    console.log(`go green ${r.generatedAt || ""}: ${f.length} failing check(s), hard stop at step ${r.hardStopStep ?? "-"}`)
    // What clears each kind of failure (the pools are launched with the Workflow tool; pull rules and the daemon fix the rest on their own).
    const NEXT = [
      [/length floor|floor_sources/i, "floor: lean_negatives.js (then lean_addfacts.js kinds floor,impactverified,impactdoeswell); employers at the search cap: loop.sh sources first"],
      [/open with|opens with|opening/i, "openings: lean_whatitdoes.js (an employer served 3 times with nothing filed waits for more searches: morefacts.py run --keys FILE, then loop.sh sources)"],
      [/rule-book|rule book|style|sentence names|states the date|states its year|cited|citation/i, "rule/style findings: the step-4 pulls drop them on the next run; rerun go green"],
      [/serious matter/i, "serious matters: lean_serious.js"],
      [/review-site rating|financial statement|QoL finding|quality of life finding|extra review-site|Glassdoor or Indeed/i, "ratings/financials/findings: lean_addfacts.js kinds qolrating,financial,qolfinding; five review-site searches: py lean/reviewsites.py run"],
      [/positive impact/i, "impact items: lean_addfacts.js kinds impactverified,impactdoeswell"],
      [/checked once by Haiku|Haiku check/i, "Haiku review: suit_check.js"],
      [/hide-worthy|hide check/i, "hide: hide_judge.py plan, lean_hide_judge.js, hide_judge.py export"],
      [/dropped sentence|error queue|ever failed a Haiku/i, "error queue: dropped_queue.py close-by-name, then list; norule/renote with an honest reason for the rest"],
      [/match judgement|judgement under/i, "step 3: lean_itemjudge.js (a stuck lease: loop.sh unstick)"],
      [/cached page|search result links|invalid source/i, "step 2: loop.sh sources"],
      [/score hash|graders saw|grading order|rubric score|Org health is graded/i, "step 6: rubric_db.py stale --regrade, build-queue, rubric_ramp.js, then rubric_rebalance.py run"],
      [/RAM|disk/i, "resources: restart the dev server (devctl) or free disk (WAL checkpoint); not a pipeline gap"],
    ]
    const hints = new Set()
    for (const c of f) {
      console.log(`- ${String(c.name).slice(0, 110)}`)
      console.log(`    ${String(c.summary).slice(0, 220)}`)
      for (const l of (c.lines || []).slice(0, 2)) console.log(`    · ${String(l).slice(0, 170)}`)
      const hit = NEXT.find(([re]) => re.test(`${c.name} ${c.summary}`))
      if (hit) hints.add(hit[1])
    }
    if (hints.size) { console.log("NEXT:"); for (const h of hints) console.log(`  → ${h}`) }
  '
}

steps() {
  $DBC green status 2>/dev/null | head -1 | node -e '
    let s = ""; process.stdin.on("data", (d) => (s += d)).on("end", () => {
      let j; try { j = JSON.parse(s) } catch { console.log("no status"); return }
      const row = (j.steps || []).map((x) => `${x.step}:${x.status === "green" ? "ok" : x.status === "failing" ? `FAIL(${x.fail})` : x.status}`).join(" ")
      console.log(`steps ${row}${j.stoppedAtStep ? ` | stopped at ${j.stoppedAtStep}` : ""}`)
    })'
}

wait_run() {
  local deadline=$(( $(date +%s) + ${1:-12} * 60 ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if $DBC green status 2>/dev/null | head -1 | grep -q '"running": false'; then break; fi
    $DBC sleep 15 >/dev/null 2>&1
  done
  steps
  summary
}

case "$1" in
  go)
    $DBC green run 2>&1 | head -1
    $DBC sleep 20 >/dev/null 2>&1
    wait_run "${2:-12}"
    ;;
  wait) wait_run "${2:-12}" ;;
  summary) steps; summary ;;
  sources)
    echo "== fetch the uncached pages (our crawler; this can take minutes)"
    $DBC py lean/source_cache.py fetch --limit 3000 2>&1 | tail -1 | cut -c1-200
    echo "== compare each page with its snippet"
    $DBC py lean/source_cache.py verdicts 2>&1 | tail -1 | cut -c1-200
    echo "== sync the validity of the sources"
    $DBC py lean/source_validity.py sync 2>&1 | tail -1 | cut -c1-200
    echo "== still unjudged"
    $DBC py lean/item_judge.py plan 2>&1 | grep -v "hot reload" | tail -1 | cut -c1-160
    ;;
  unstick)
    $DBC py lean/item_judge.py release-stale 0 2>&1 | grep -v "hot reload" | tail -1 | cut -c1-200
    $DBC py lean/item_judge.py plan 2>&1 | grep -v "hot reload" | tail -1 | cut -c1-160
    ;;
  deep)
    # Step 11's deep Haiku checks (up to 50 per employer, fewest-checked first) normally run only while go green has no failure above step 11; this lets them run for HOURS
    # (default 4) whatever step 4 shows, so the checkers stay busy while step 4 is cleared. It expires by itself. `loop.sh deep off` ends it now.
    if [ "$2" = "off" ]; then rm -f python/lean/work/deep_until.txt; echo "deep checks follow the normal rule again"; else
      echo $(( $(date +%s) + ${2:-4} * 3600 )) > python/lean/work/deep_until.txt
      echo "deep Haiku checks allowed until $(date -r "$(cat python/lean/work/deep_until.txt)" '+%H:%M') (launch agent/workflows/suit_check.js, several runs, lanes 12)"
    fi
    ;;
  stuck)
    # The employers the writers' serve caps stopped offering (MAX_SHEETS sheets in a day with their summaries unchanged): the handful that stay red until the main session
    # reads why (vet.py recent / handreview.py show KEY), then hand-fixes, records notfileable, or exempts them by the owner's path.
    for t in serious_claims addfacts_claims negatives_claims whatitdoes_claims; do
      sqlite3 -readonly python/lean/lean.sqlite "SELECT '$t', key, tries FROM $t WHERE tries >= 3 AND since > strftime('%s','now') - 86400 ORDER BY tries DESC LIMIT 40;" 2>/dev/null
    done | sed 's/|/ /g' | awk '{printf "  %-18s %-6s %s", $1, $NF, ""; for (i=2;i<NF;i++) printf "%s ", $i; print ""}'
    echo "refused drafts in the last 24 h (most refused first):"
    sqlite3 -readonly python/lean/lean.sqlite "SELECT key, tool, COUNT(*) c FROM vet_rejections WHERE at > strftime('%s','now') - 86400 GROUP BY key, tool ORDER BY c DESC LIMIT 8;" 2>/dev/null | sed 's/|/ /g; s/^/  /'
    ;;
  backlog)
    echo "pending jobs:"; node -e 'try{console.log(JSON.stringify(JSON.parse(require("fs").readFileSync("python/lean/work/pending_jobs.json","utf8")).jobs))}catch{console.log("none")}'
    echo "unjudged:"; $DBC py lean/item_judge.py plan 2>&1 | grep -v "hot reload" | tail -1 | cut -c1-120
    echo "openings missing:"; $DBC py lean/whatitdoes.py status 2>&1 | grep -v "hot reload\|WARNING" | tail -1 | cut -c1-80
    echo "floor audit:"; $DBC py lean/floor_sources.py audit 2>&1 | tail -1 | cut -c1-110
    echo "error queue:"; $DBC py lean/dropped_queue.py list --n 1 2>&1 | grep -v "hot reload" | head -1 | cut -c1-120
    echo "regrade queue:"; $DBC py rubric/rubric_db.py status 2>&1 | tail -1 | cut -c1-200
    ;;
  *) sed -n 2,16p "$0" ;;
esac
