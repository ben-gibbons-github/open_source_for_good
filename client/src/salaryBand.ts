// The visitor's salary band for the search (the owner, 2026-10-15: "It should also offer minimum and maximum salary
// bands"), in US dollars a year as the server compares them (server SalaryScore.ts). Kept in this browser only.

export interface SalaryBand { minUsd?: number; maxUsd?: number }

const KEY = 'jobFinder_salaryBand_v1'

function positive(value: unknown): number | undefined {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? Math.round(number) : undefined
}

/** A band with at least one end, or null. */
export function cleanSalaryBand(band: SalaryBand | null | undefined): SalaryBand | null {
  const minUsd = positive(band?.minUsd)
  const maxUsd = positive(band?.maxUsd)
  if (!minUsd && !maxUsd) return null
  return { ...(minUsd ? { minUsd } : {}), ...(maxUsd ? { maxUsd } : {}) }
}

export function loadSalaryBand(): SalaryBand | null {
  try {
    const raw = window.localStorage.getItem(KEY)
    return raw ? cleanSalaryBand(JSON.parse(raw) as SalaryBand) : null
  } catch {
    return null
  }
}

export function saveSalaryBand(band: SalaryBand | null): void {
  try {
    if (band) window.localStorage.setItem(KEY, JSON.stringify(band))
    else window.localStorage.removeItem(KEY)
  } catch {
    // Not saved (private window).
  }
}

/** How pay becomes a score (the owner, 2026-12-15): 'curved' eases off after $100k; 'flat' is 2 points per $1k with no ceiling. */
export type SalaryModel = 'curved' | 'flat'
const MODEL_KEY = 'jobFinder_salaryModel_v1'

export function loadSalaryModel(): SalaryModel {
  try { return window.localStorage.getItem(MODEL_KEY) === 'flat' ? 'flat' : 'curved' } catch { return 'curved' }
}

export function saveSalaryModel(model: SalaryModel): void {
  try {
    if (model === 'flat') window.localStorage.setItem(MODEL_KEY, 'flat')
    else window.localStorage.removeItem(MODEL_KEY)
  } catch {
    // Not saved (private window).
  }
}

const thousandsOf = (usd: number) => `$${Math.round(usd / 1000)}k`

/** A band as a short label (2026-10-17, for the search bar bubble and the sidebar badge): "$60k+", "Up to $90k", "$60k–$90k". */
export function salaryBandLabel(band: SalaryBand): string {
  if (band.minUsd && band.maxUsd) return `${thousandsOf(band.minUsd)}–${thousandsOf(band.maxUsd)}`
  if (band.minUsd) return `${thousandsOf(band.minUsd)}+`
  return `Up to ${thousandsOf(band.maxUsd ?? 0)}`
}
