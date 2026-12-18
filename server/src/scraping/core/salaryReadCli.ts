// Pay as today's enrichment reads it from a job's title and description (JobEnrichment.enrichScrapedJob), for the
// salaries yardstick (python/agent_metrics.py salaries, the owner's Goal 3): JSON lines of {id, name, description,
// location} on stdin; one line out per job, {id, min, max, currency, period}, or {id} when the text states no pay.
// It reads and writes nothing else.
//
//   npx tsx src/scraping/core/salaryReadCli.ts < jobs.jsonl
import { createInterface } from 'node:readline'
import { enrichScrapedJob } from './JobEnrichment.js'
import type { ScrapedJob } from './ScrapedJob.js'

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity })
for await (const line of lines) {
  if (!line.trim()) continue
  const { id, name, description, location } = JSON.parse(line) as { id: string; name?: string; description?: string; location?: string }
  const job = enrichScrapedJob({ name: name ?? '', description: description ?? '', location: location ?? '' } as ScrapedJob)
  const read = job.salary_source === 'description'
    ? { min: job.salary_min, max: job.salary_max, currency: job.salary_currency, period: job.salary_period }
    : {}
  process.stdout.write(JSON.stringify({ id, ...read }) + '\n')
}
