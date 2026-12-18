import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { detectNamedCountryFromLocation } from '../searching/searchDistance/country.js'
import { FLAG_BELOW_MINIMUM_PAY, getIndexedJobInfo } from '../searchIndex/indexedJobInfo.js'

// Pay far below the country's minimum wage (the owner's ask, 2026-10-08: "Hide full time jobs that have unrealistic below
// minimum wage salaries for that country. (like a US job that pays 400 / month for full time work)"). Reading them
// (experiments/2026-10-08_below_minimum_wage.ipynb: 6,639 of 1.35M jobs with pay are under 60% of their country's
// minimum), nearly all are real jobs with a wrong figure: a referral fee, a meal allowance or a teaching allowance read
// as the pay, a month filed as a year, an hourly rate as a year ("$22 a year"); the rest are interns' and apprentices'
// legal pay or part-time pay for the hours worked. So the figure goes: it isn't shown (the job shows the estimate
// instead, when there is one). And as the owner asked, a full-time job whose own posted pay is implausible is hidden
// (hidesForMinimumWage): a figure the employer or the source published, which the visitor would meet on its page too.
// A figure our parser read from a description only goes (our misreading shouldn't cost the job its place).
//
// A figure is implausible when, brought to a month of full-time work (40 hours a week), its top is under MINIMUM_SHARE of
// the country's monthly minimum (data/minimum_wages.json: ILOSTAT's national minimum wages, python/minimum_wages.py),
// in the country's own currency (or none stated), and the job isn't one paid less by law or by design (an internship,
// apprenticeship, traineeship, student, volunteer or fellowship role, a school coach's season stipend), nor an ad that
// mentions tips (the US tipped minimum is $2.13 an hour). A rate per hour is a rate per hour whatever the hours; a day's,
// week's, month's or year's pay is questioned only when nothing says the job is part time (its pay would be for fewer
// hours: "part-time", "20 hours per week", or a title's "16h" or "weekend").

export const MINIMUM_SHARE = 0.6
const MONTHS: Record<string, number> = { hour: 173.33, day: 21.67, week: 4.333, month: 1, year: 1 / 12 }
// Read in the title and type. (A word starting with an accent goes outside the \b group: \b only knows ASCII letters.)
const LOWER_PAY_ROLE = /\b(?:intern(?:ship)?s?|stage|stagiaire|praktik\w*|werkstudent\w*|beca(?:rio|ria)?|apprentice\w*|apprentissage|alternan\w*|ausbildung|auszubildende\w*|azubi|duale[sr]?\s+studi\w*|trainee\w*|student\w*|volunteer\w*|b[ée]n[ée]vol\w*|stipend|fellowship|ph\.?d|doktorand\w*|pr[áa]cticas|tirocin\w*|est[áa]gi\w*|afstudeer\w*|meewerkstage|snuffelstage|varsity|jv|coach(?:es)?)\b|[ée]tudiant|工讀|實習|实习|インターン/i
const PART_TIME = /part[\s-]*time|temps partiel|teilzeit|deeltijd|media jornada|tiempo parcial|term[\s-]*time|per diem|\bprn\b|casual|seasonal|\d+(?:[.,]\d+)?\s*(?:hours|hrs|uur|stunden|heures)\s*(?:per|a|\/|pro|par)\s*(?:week|wk|woche|semaine)|(?:pro rata|prorated|pro-rata)|兼職|兼职|計時|パート|アルバイト|아르바이트|파트타임/i
// A title's weekly hours under 30 ("Masajista 16h", "Contrat étudiant 10H"; not a shift's length, "12hr Day Shift"), or a
// weekend job.
const PART_TIME_TITLE = /\b(?:[1-9]|[12]\d)\s*(?:h|hrs?|heures|horas|uur|stunden|std)\b(?![\s-]*(?:(?:day|night)\s+)?shifts?\b)|fin de semana|week-?ends?\b|wochenend/i
const TIPS = /\btip(?:s|ped|ping)?\b|gratuit|pourboire|trinkgeld/i
// "Full time" as a job states it (not "full-time equivalent", the pay a part-time job's salary is pro rata of).
const FULL_TIME = /full[\s-]*time(?![\s-]*equiv)|\bfulltime\b|vollzeit|temps plein|tiempo completo|jornada completa|voltijd|tempo (?:integral|pieno)|\bheltid\b/i

interface Minimum { monthly: number; currency: string; year: number; iso3: string }
const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const MINIMUM_WAGES_FILE = path.resolve(moduleDir, '../../data/minimum_wages.json')
let minimums: Record<string, Minimum> | null = null

function minimumFor(country: string): Minimum | undefined {
  if (!minimums) {
    try {
      minimums = (JSON.parse(readFileSync(MINIMUM_WAGES_FILE, 'utf8')) as { countries: Record<string, Minimum> }).countries
    } catch {
      minimums = {}
    }
  }
  return minimums[country]
}

function positive(value: unknown): number | undefined {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? number : undefined
}

function plain(text: unknown, limit = 6000): string {
  return String(text ?? '').slice(0, limit).replace(/<[^>]+>/g, ' ')
}

/** Why the job's posted pay is implausible (its share of the minimum, and the minimum), or null. */
export function implausiblePay(job: ScrapedJob): { share: number; minimum: Minimum } | null {
  const top = Math.max(positive(job.salary_min) ?? 0, positive(job.salary_max) ?? 0)
  const months = MONTHS[String(job.salary_period ?? '')]
  if (!top || !months || job.salary_is_estimated) return null
  const country = detectNamedCountryFromLocation(String(job.location ?? ''))
  const minimum = country ? minimumFor(country) : undefined
  if (!minimum) return null
  const currency = String(job.salary_currency ?? '').trim().toUpperCase()
  if (currency && currency !== minimum.currency) return null
  const share = (top * months) / minimum.monthly
  if (share >= MINIMUM_SHARE) return null
  const heading = `${job.name ?? ''} ${job.type ?? ''}`
  const text = plain(job.description)
  if (LOWER_PAY_ROLE.test(heading) || TIPS.test(text)) return null
  if (job.salary_period !== 'hour' && partTime(heading, text)) return null
  return { share, minimum }
}

function partTime(heading: string, text: string): boolean {
  return PART_TIME.test(heading) || PART_TIME_TITLE.test(heading) || PART_TIME.test(text)
}

/**
 * Whether the job is hidden for its pay: a full-time job (its title, type or description says so, and nothing says part
 * time) whose posted pay (the source's own figure, not one read from the description) is implausible for its country. The
 * search index marks these jobs as it indexes them (FLAG_BELOW_MINIMUM_PAY), since light jobs carry no pay.
 */
export function hidesForMinimumWage(job: ScrapedJob): boolean {
  if (job.salary_source !== 'posted' || !implausiblePay(job)) return false
  const heading = `${job.name ?? ''} ${job.type ?? ''}`
  const text = plain(job.description)
  return (FULL_TIME.test(heading) || FULL_TIME.test(text)) && !partTime(heading, text)
}

/** hidesForMinimumWage, read from the search index's mark on a light job (it has no pay to read). */
export function isHiddenForPay(job: ScrapedJob): boolean {
  const info = getIndexedJobInfo(job)
  return info ? (info.flags & FLAG_BELOW_MINIMUM_PAY) !== 0 : hidesForMinimumWage(job)
}

/**
 * The postings going to the browser without pay figures that are implausible for their country (implausiblePay): their
 * pay fields cleared, so the estimate stands in. Changes the given (hydrated, per-request) postings in place.
 */
export function dropImplausiblePay(jobs: Iterable<ScrapedJob>): void {
  for (const job of jobs) {
    if (!implausiblePay(job)) continue
    delete job.salary_min
    delete job.salary_max
    delete job.salary_period
    delete job.salary_currency
    delete job.salary_source
  }
}
