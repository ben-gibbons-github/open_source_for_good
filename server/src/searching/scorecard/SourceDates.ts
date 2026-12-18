import { textDate } from './EvidenceMeta.js'

/**
 * The dates a citation popover shows for a source (the owner, 2026-11-23: "show both dates", "treat site-wide placeholder dates as missing", "show year-only dates as just the year").
 *
 * A source has two dates that can differ: the SEARCH date (the search engine's publish_date, the page's first-publication metadata) and the date its own TEXT states ("Updated October 17, 2026",
 * which the summaries' "updated Month YYYY" markers copy). For a living page (Indeed, Glassdoor, LinkedIn, Salary.com) the two are years apart, so the popover now shows both. Measured 2026-11-23:
 * 7,171 sentence/citation pairs name a year the popover's date does not (2,560 of them a newer date the page text states).
 *
 *  - date: the search date, '' when it is no page's own date: a date every page of a site shares (ProPublica Nonprofit Explorer's launch day on 803 pages, Revelio's refresh day, Glassdoor help pages,
 *    plainworker) or the 2001-01-01 default.
 *  - dateYearOnly: the search date is YYYY-01-01 (a year with no month): shown as the year alone.
 *  - textDate: the latest full date the title or excerpt states (EvidenceMeta.textDate), only when it adds something: no search date, or another month than it.
 */
export interface SourceDateFields {
  date?: string
  datedFromText?: boolean
  domain?: string
  url?: string
  title?: string
  excerpt?: string
}

/** Sites whose results all carry one date that no page of the site owns: any date from them is dropped. */
export const SITEWIDE_DATE_HOSTS: readonly string[] = [
  'projects.propublica.org',   // 803 older + 222 lean pages dated 2013-05-09, the day Nonprofit Explorer launched
  'reveliolabs.com', 'reveliolabs.vercel.app',   // 98% of pages dated 2026-08-31, the data refresh day, not the date the figures are "as of"
  'help.glassdoor.com',   // 93% of 617 pages dated 2026-04-06
  'plainworker.com',   // every page dated 2026-09-25
  'britannica.com',   // 182 of 290 cited pages dated 1998-07-20 (2026-12-10)
  'iea.org',   // 177 of 179 cited pages dated 2026-03-27 (2026-12-10)
  'findlaw.com',   // 308 of 330 cited pages dated 2023-10-16 (2026-12-10)
  'unhcr.org',   // 334 of 381 cited pages dated 2024-09-26 (2026-12-10)
  'clodura.ai',   // 159 of 203 cited pages dated 2025-11-20 (2026-12-10)
  'lownhospitalsindex.org',   // 120 of 162 cited pages dated 2026-09-08 (2026-12-10)
  'nma.gov.au',   // 196 of 197 cited pages dated 2022-12-16 (2026-12-10)
  'iwins.com',   // 154 of 161 cited pages dated 2024-09-23 (2026-12-10)
  'seyfarth.com',   // 198 of 203 cited pages dated 2025-11-24 (2026-12-10)
  'ssb.no',   // 165 of 251 cited pages dated 2019-10-22 (2026-12-10)
  'carf.org',   // 569 of 878 cited pages dated 2023-11-08 (2026-12-10)
  'plaincharity.com',   // 106 of 156 cited pages dated 2026-09-10 (2026-12-10)
  'hospitalsafetygrade.org',   // 105 of 168 cited pages dated 2024-06-30 (2026-12-10)
  'research.com',   // 217 of 223 cited pages dated 2025-01-24 (2026-12-10)
  'deutsche-rentenversicherung.de',   // 129 of 171 cited pages dated 2026-05-17 (2026-12-10)
  'collegefactual.com',   // 480 of 521 cited pages dated 2013-05-01 (2026-12-10)
  'ascc.wsu.edu',   // 150 of 151 cited pages dated 2022-12-29 (2026-12-10)
  'carnegieclassifications.acenet.edu',   // 187 of 214 cited pages dated 2025-04-13 (2026-12-10)
  'aacc.nche.edu',   // 150 of 180 cited pages dated 2024-08-19 (2026-12-10)
]
const DEFAULT_DATES = new Set(['2001-01-01'])

function hostOf(source: SourceDateFields): string {
  const raw = String(source.url || source.domain || '').toLowerCase().replace(/^https?:\/\//, '')
  return raw.split('/')[0].replace(/^www\./, '')
}

export function presentSourceDates<T extends SourceDateFields>(source: T, today: Date = new Date()): T & { textDate?: string; dateYearOnly?: boolean } {
  let date = String(source.date ?? '').slice(0, 10)
  let page = ''
  if (source.datedFromText) {      // a date the pipeline read from the page text (source_dates.py): it is the page's text date, not a search date
    page = date
    date = ''
  }
  const host = hostOf(source)
  if (date && (DEFAULT_DATES.has(date) || SITEWIDE_DATE_HOSTS.some((h) => host === h || host.endsWith(`.${h}`)))) date = ''
  const yearOnly = /^\d{4}-01-01$/.test(date)
  if (!page) page = textDate(`${source.title ?? ''} ${source.excerpt ?? ''}`, today)
  if (page && date && (yearOnly ? page.slice(0, 4) === date.slice(0, 4) : page.slice(0, 7) === date.slice(0, 7))) page = ''
  const out: T & { textDate?: string; dateYearOnly?: boolean } = { ...source, date, datedFromText: false }
  if (page) out.textDate = page
  if (yearOnly) out.dateYearOnly = true
  return out
}
