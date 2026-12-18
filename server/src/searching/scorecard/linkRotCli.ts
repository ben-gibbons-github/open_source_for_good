import { listRewriteMarks } from './SummaryLinkCheck.js'

// `npm run linkRot`: the employers whose AI summaries cite a dead or changed page (SummaryLinkCheck.ts, read at each server
// start), and why. `python3 python/ai_batch.py send --link-rot` asks them again with fresh research.
const marks = listRewriteMarks()
console.log(`${marks.length} employer(s) marked for a summary rewrite`)
for (const mark of marks) {
  console.log(`- ${mark.employerName} (marked ${new Date(mark.markedAtMs).toISOString().slice(0, 10)})`)
  for (const reason of mark.reasons as Array<{ n: number; summary: string; url: string; outcome: string; detail: string }>) {
    console.log(`    [${reason.n}] ${reason.summary}: ${reason.outcome} — ${reason.detail} <${reason.url}>`)
  }
}
