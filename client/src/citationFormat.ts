/** A source's date as "Mar 2025" (the date as given when it can't be read). */
export function formatCitationDate(date?: string): string {
  if (!date) return ''
  const parsed = new Date(`${date.slice(0, 10)}T00:00:00`)
  return Number.isNaN(parsed.getTime()) ? date : parsed.toLocaleDateString(undefined, { year: 'numeric', month: 'short' })
}

/** What a citation popover shows for a source's dates (the owner, 2026-11-23): the search date and, when the page text states a different one, both. */
export interface CitationDateFields { date?: string; textDate?: string; dateYearOnly?: boolean }
export function citationDateLabel(source: CitationDateFields): string {
  const search = source.date ? (source.dateYearOnly ? source.date.slice(0, 4) : formatCitationDate(source.date)) : ''
  const page = source.textDate ? formatCitationDate(source.textDate) : ''
  if (page && search) return `page text dated ${page} · search date ${search}`
  if (page) return `page text dated ${page} · no search date`
  return search || 'no source date from search'
}
