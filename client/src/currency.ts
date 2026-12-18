import { useEffect, useState, useSyncExternalStore } from 'react'
import { serverBaseUrl } from './socket'

// Pay in the visitor's currency beside the posted figure (the owner's ask, 2026-10-06: "normalize currency"): the visitor's
// currency from the browser's languages (their region, or the one a language implies), today's rates from our server
// (salary/ExchangeRates.ts: the ECB's reference rates). Nothing about the visitor leaves the browser for this.
// The visitor can pick another currency, or none, in the top-right options menu (ActionsMenu.tsx), and see hourly, daily, weekly
// and monthly pay as a yearly amount ("also normalize currency in yearly salary"); the choice stays in this browser.

export interface ExchangeRates {
  date: string | null
  source: string
  usdPerUnit: Record<string, number>
  approximate: string[]
}

// Regions to their currency: the euro area's members and the currencies the server has rates for.
const EURO = ['AT', 'BE', 'CY', 'DE', 'EE', 'ES', 'FI', 'FR', 'GR', 'HR', 'IE', 'IT', 'LT', 'LU', 'LV', 'MT', 'NL', 'PT', 'SI', 'SK']
const REGION_CURRENCY: Record<string, string> = {
  ...Object.fromEntries(EURO.map((region) => [region, 'EUR'])),
  US: 'USD', GB: 'GBP', CA: 'CAD', AU: 'AUD', NZ: 'NZD', CH: 'CHF', SE: 'SEK', NO: 'NOK', DK: 'DKK', PL: 'PLN', CZ: 'CZK',
  HU: 'HUF', RO: 'RON', BG: 'BGN', IS: 'ISK', JP: 'JPY', CN: 'CNY', HK: 'HKD', TW: 'TWD', SG: 'SGD', IN: 'INR', KR: 'KRW',
  MX: 'MXN', BR: 'BRL', ZA: 'ZAR', IL: 'ILS', TR: 'TRY', MY: 'MYR', PH: 'PHP', TH: 'THB', ID: 'IDR', AE: 'AED', SA: 'SAR',
  CL: 'CLP', CO: 'COP', AR: 'ARS', PE: 'PEN', NG: 'NGN', KE: 'KES', EG: 'EGP', VN: 'VND',
}

/** The visitor's currency from their browser's languages, or null when none names a region we know. */
export function visitorCurrency(languages: readonly string[] = typeof navigator === 'undefined' ? [] : (navigator.languages?.length ? navigator.languages : [navigator.language])): string | null {
  for (const tag of languages) {
    try {
      const locale = new Intl.Locale(tag)
      const region = locale.region ?? locale.maximize().region
      if (region && REGION_CURRENCY[region]) return REGION_CURRENCY[region]
    } catch {
      // Not a language tag: the next one.
    }
  }
  return null
}

let rates: ExchangeRates | null = null
let loading: Promise<ExchangeRates | null> | null = null

function loadRates(): Promise<ExchangeRates | null> {
  loading ??= fetch(`${serverBaseUrl}/api/exchange-rates`)
    .then((response) => (response.ok ? response.json() as Promise<ExchangeRates> : null))
    .then((data) => (rates = data))
    .catch(() => null)
  return loading
}

/** Today's rates once loaded (the component re-renders when they arrive), else null. */
export function useExchangeRates(): ExchangeRates | null {
  const [loaded, setLoaded] = useState<ExchangeRates | null>(rates)
  useEffect(() => {
    if (loaded) return
    let live = true
    void loadRates().then((data) => { if (live && data) setLoaded(data) })
    return () => { live = false }
  }, [loaded])
  return loaded
}

/** An amount in another currency, or null when either rate is unknown. */
export function convert(amount: number, from: string, to: string, table: ExchangeRates | null): number | null {
  const fromUsd = table?.usdPerUnit[from.toUpperCase()]
  const toUsd = table?.usdPerUnit[to.toUpperCase()]
  return fromUsd && toUsd ? (amount * fromUsd) / toUsd : null
}

// ── The visitor's choice (top bar) ──────────────────────────────────────────────────────────────

/** 'auto': the browser's currency; 'off': pay as posted; else a currency code. */
export type CurrencyChoice = string
export interface PayDisplay {
  currency: CurrencyChoice
  /** Hourly, daily, weekly and monthly pay also shown as a yearly amount. */
  yearly: boolean
}

const PAY_DISPLAY_KEY = 'jsfg.payDisplay'
const DEFAULT_PAY_DISPLAY: PayDisplay = { currency: 'auto', yearly: true }

function readPayDisplay(): PayDisplay {
  try {
    const saved = JSON.parse(localStorage.getItem(PAY_DISPLAY_KEY) ?? 'null') as Partial<PayDisplay> | null
    if (saved && typeof saved.currency === 'string' && typeof saved.yearly === 'boolean') return { currency: saved.currency, yearly: saved.yearly }
  } catch {
    // Storage blocked or unreadable: the defaults.
  }
  return DEFAULT_PAY_DISPLAY
}

let payDisplay: PayDisplay = typeof window === 'undefined' ? DEFAULT_PAY_DISPLAY : readPayDisplay()
const payDisplayListeners = new Set<() => void>()

export function setPayDisplay(next: PayDisplay): void {
  payDisplay = next
  try {
    localStorage.setItem(PAY_DISPLAY_KEY, JSON.stringify(next))
  } catch {
    // Not saved (private window): it still applies until the page closes.
  }
  for (const listener of payDisplayListeners) listener()
}

/** The visitor's pay display choice; components re-render when it changes. */
export function usePayDisplay(): PayDisplay {
  return useSyncExternalStore(
    (listener) => { payDisplayListeners.add(listener); return () => { payDisplayListeners.delete(listener) } },
    () => payDisplay,
    () => DEFAULT_PAY_DISPLAY,
  )
}

/** The currency pay is shown in, or null for "as posted". */
export function displayCurrency(display: PayDisplay = payDisplay): string | null {
  if (display.currency === 'off') return null
  return display.currency === 'auto' ? visitorCurrency() : display.currency
}

// Periods a posting's pay can be stated in, as multiples of a year (a 40-hour, 5-day week).
const PERIODS: Array<[RegExp, number, string]> = [
  [/year|annual|yr/i, 1, '/ yr'],
  [/month|mo\b/i, 12, '/ mo'],
  [/week|wk/i, 52, '/ wk'],
  [/day/i, 260, '/ day'],
  [/hour|hr/i, 2080, '/ hr'],
]

/** How many of a pay period make a year (hour 2,080, day 260, week 52, month 12), or null when unknown. */
export function periodsPerYear(period: string | undefined): number | null {
  return PERIODS.find(([pattern]) => pattern.test(period ?? ''))?.[1] ?? null
}

/**
 * "≈ €44,700 – €54,600 / yr": the posted pay in the visitor's chosen currency and, when they asked for yearly amounts,
 * as a year's pay (an hourly wage times 2,080 hours). Null when it would only repeat the posted figure, or when a
 * conversion's rate is unknown and there's nothing else to add. Rounded, as a day's rate is only a guide.
 */
export function payForVisitor(min: number | null, max: number | null, currency: string | undefined, period: string | undefined,
  table: ExchangeRates | null, options: { short?: boolean; display?: PayDisplay; visitor?: string | null } = {}): string | null {
  const display = options.display ?? payDisplay
  const from = String(currency || 'USD').toUpperCase()
  const perYear = periodsPerYear(period)
  const annualize = display.yearly && perYear !== null && perYear !== 1
  let to = (options.visitor === undefined ? displayCurrency(display) : options.visitor) ?? from
  if (to !== from && convert(1, from, to, table) === null) to = from
  if (to === from && !annualize) return null
  const scale = (amount: number) => (to === from ? amount : convert(amount, from, to, table) as number) * (annualize ? perYear : 1)
  const low = min === null ? null : scale(min)
  const high = max === null ? null : scale(max)
  if (low === null && high === null) return null
  const top = Math.max(low ?? 0, high ?? 0)
  let format = (amount: number) => `${Math.round(amount).toLocaleString()} ${to}`
  try {
    const formatter = new Intl.NumberFormat(undefined, {
      style: 'currency', currency: to,
      ...(options.short && top >= 10_000 ? { notation: 'compact' as const, maximumFractionDigits: 0 } : { maximumFractionDigits: top >= 1_000 ? 0 : 2 }),
    })
    format = (amount: number) => formatter.format(top >= 1_000 && !options.short ? Math.round(amount / 100) * 100 : amount)
  } catch {
    // An unknown currency code: the plain form.
  }
  const span = low !== null && high !== null ? (Math.round(low) === Math.round(high) ? format(low) : `${format(low)} – ${format(high)}`)
    : format((low ?? high) as number)
  const suffix = annualize ? '/ yr' : PERIODS.find(([pattern]) => pattern.test(period ?? ''))?.[2]
  return `≈ ${span}${suffix ? ` ${suffix}` : ''}`
}

/** The tooltip line under a converted amount. */
export function conversionNote(table: ExchangeRates | null, currency: string | undefined): string {
  const approximate = table?.approximate.includes(String(currency || '').toUpperCase())
  return approximate || !table?.date
    ? 'Converted at an approximate rate, as a guide.'
    : `Converted at the European Central Bank's reference rate of ${table.date}, as a guide.`
}

/** The currencies pay can be shown in (those with a rate), named in the visitor's language: [code, name]. */
export function currencyChoices(table: ExchangeRates | null): Array<[string, string]> {
  let names: Intl.DisplayNames | null = null
  try {
    names = new Intl.DisplayNames(undefined, { type: 'currency' })
  } catch {
    // Older browsers: codes only.
  }
  return Object.keys(table?.usdPerUnit ?? { USD: 1 }).sort().map((code) => [code, names?.of(code) ?? code])
}
