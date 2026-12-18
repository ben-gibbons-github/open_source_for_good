import { scraperFetch } from '../scraping/core/httpCache/ScraperHttpCache.js'
import { cacheScopeForDays } from '../scraping/core/httpCache/ScraperHttpCachePolicy.js'
import { USD_PER_UNIT } from '../scraping/core/SalaryText.js'

// Exchange rates for showing a job's pay in the visitor's currency beside the posted figure (the owner's ask, 2026-10-06:
// "normalize currency": show the visitor's currency). The European Central Bank's euro reference rates (about 30
// currencies, each working day; free to reuse with the source named), read through scraperFetch like any page we fetch,
// kept half a day; currencies it doesn't publish (Taiwan's, Chile's, the Gulf's...) take the salary parser's rough table,
// marked approximate. Nothing about the visitor is sent anywhere: the client asks this server.

const ECB_URL = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
const REFRESH_MS = 12 * 60 * 60 * 1000

export interface ExchangeRates {
  /** The ECB's reference date (YYYY-MM-DD), or null when only the rough table is known. */
  date: string | null
  source: string
  /** US dollars one unit of each currency is worth. */
  usdPerUnit: Record<string, number>
  /** The currencies whose rate is the rough table's, not the ECB's. */
  approximate: string[]
}

/** The ECB's daily XML: its date and each currency's units per euro. */
export function parseEcbRates(xml: string): { date: string | null; perEur: Record<string, number> } {
  const date = /time=['"](\d{4}-\d{2}-\d{2})['"]/.exec(xml)?.[1] ?? null
  const perEur: Record<string, number> = {}
  for (const match of xml.matchAll(/currency=['"]([A-Z]{3})['"]\s+rate=['"]([\d.]+)['"]/g)) {
    const rate = Number(match[2])
    if (Number.isFinite(rate) && rate > 0) perEur[match[1]] = rate
  }
  return { date, perEur }
}

/** Dollars per unit from the ECB's units per euro (EUR itself included), then the rough table for the rest. */
export function ratesFrom(date: string | null, perEur: Record<string, number>): ExchangeRates {
  const usdPerEur = perEur.USD
  const usdPerUnit: Record<string, number> = {}
  if (usdPerEur) {
    usdPerUnit.EUR = usdPerEur
    for (const [currency, units] of Object.entries(perEur)) usdPerUnit[currency] = usdPerEur / units
  }
  const approximate: string[] = []
  for (const [currency, usd] of Object.entries(USD_PER_UNIT)) {
    if (usdPerUnit[currency] === undefined) {
      usdPerUnit[currency] = usd
      approximate.push(currency)
    }
  }
  usdPerUnit.USD = 1
  return { date: usdPerEur ? date : null, source: usdPerEur ? 'European Central Bank reference rates' : 'approximate rates', usdPerUnit, approximate: approximate.sort() }
}

let current: ExchangeRates | null = null
let fetchedAt = 0
let pending: Promise<ExchangeRates> | null = null

/** Today's rates (fetched at most every 12 hours; the last ones, or the rough table, when the ECB doesn't answer). */
export async function exchangeRates(nowMs = Date.now()): Promise<ExchangeRates> {
  if (current && nowMs - fetchedAt < REFRESH_MS) return current
  pending ??= (async () => {
    try {
      const response = await scraperFetch(ECB_URL, { method: 'GET', signal: AbortSignal.timeout(20_000) }, { cacheScope: cacheScopeForDays(1), quiet: true })
      if (!response.ok) throw new Error(`ECB rates answered ${response.status}`)
      const { date, perEur } = parseEcbRates(await response.text())
      if (!perEur.USD) throw new Error('ECB rates without USD')
      current = ratesFrom(date, perEur)
    } catch (error) {
      console.warn(`[ExchangeRates] ${error instanceof Error ? error.message : String(error)}; ${current ? 'keeping the last rates' : 'using approximate rates'}.`)
      current ??= ratesFrom(null, {})
    }
    fetchedAt = nowMs
    return current
  })().finally(() => { pending = null })
  return pending
}
