import { COUNTRY_ALIASES } from './constants.js'
import { CODE_WEIGHTS, COUNTRY_BY_CITY, COUNTRY_BY_CJK_NAME, COUNTRY_BY_ISO2, COUNTRY_BY_ISO3, COUNTRY_BY_NAME, COUNTRY_BY_REGION } from './gazetteer.js'
import { containsAlias, toSafeText } from './text.js'

function detectCountryFromText(text: string): string | null {
  const normalized = toSafeText(text)
  if (!normalized) {
    return null
  }

  for (const entry of COUNTRY_ALIASES) {
    for (const alias of entry.aliases) {
      if (containsAlias(normalized, alias)) {
        return entry.canonical
      }
    }
  }

  return null
}

// Job locations repeat constantly (every search scores thousands of jobs); remember each one's country.
interface LocationCountry {
  country: string | null
  /** The winning country's votes: 40 is a lone city, 50+ a named state, region, country or code. */
  weight: number
}

const countryByLocation = new Map<string, LocationCountry>()
const COUNTRY_BY_LOCATION_LIMIT = 200_000
const CITY_WEIGHT = 40

function locationCountry(text: string): LocationCountry {
  const cached = countryByLocation.get(text)
  if (cached !== undefined) {
    return cached
  }
  const found = detectCountryFromLocationUncached(text)
  if (countryByLocation.size >= COUNTRY_BY_LOCATION_LIMIT) {
    countryByLocation.clear()
  }
  countryByLocation.set(text, found)
  return found
}

export function detectCountryFromLocation(text: string): string | null {
  return locationCountry(text).country
}

/** The location's country when it names more than a city ("Austin, TX" or "Paris, France", not "Austin"). */
export function detectNamedCountryFromLocation(text: string): string | null {
  const found = locationCountry(text)
  return found.weight > CITY_WEIGHT ? found.country : null
}

// Location text -> country. Every place name, region, city and code found in the location votes for
// its country (country names and ISO codes 100, regions 60, state/province codes 45-50, cities 40);
// the most votes win, ties going to the earliest mention. Names are matched longest first, so
// "New Mexico" isn't read as Mexico nor "British Columbia" as Colombia.

const LETTER_FOLDS: Record<string, string> = { ß: 'ss', ø: 'o', æ: 'ae', œ: 'oe', ł: 'l', đ: 'd', ð: 'd', þ: 'th', ı: 'i' }

/** Lower-case, accents folded, every run of other characters a single space: "Baden-Württemberg" -> "baden wurttemberg". */
export function foldLocationText(text: string): string {
  return String(text ?? '')
    .toLowerCase()
    .normalize('NFKD')
    .replace(/\p{M}+/gu, '')
    .replace(/[ßøæœłđðþı]/g, (letter) => LETTER_FOLDS[letter] ?? letter)
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
}

const NAME_WEIGHTS = new Map<string, [country: string, weight: number]>()
for (const [name, country] of COUNTRY_BY_CITY) NAME_WEIGHTS.set(name, [country, CITY_WEIGHT])
for (const [name, country] of COUNTRY_BY_REGION) NAME_WEIGHTS.set(name, [country, 60])
for (const [name, country] of COUNTRY_BY_NAME) NAME_WEIGHTS.set(name, [country, 100])
// The names are found word by word: at each word, the longest run of words that is a name (what a regex
// alternation of every name, longest first, between spaces, found; a location took ~93 µs with it, ~19 µs now).
const NAME_MAX_WORDS = Math.max(1, ...[...NAME_WEIGHTS.keys()].map((name) => name.split(' ').length))

/** Each name in the folded text (" words "), with its offset, left to right, longest first at each word. */
function namesIn(folded: string): Array<[name: string, index: number]> {
  const inner = folded.slice(1, -1)
  if (inner === '') return NAME_WEIGHTS.has('') && folded === '  ' ? [['', 1]] : []
  const words = inner.split(' ')
  const starts: number[] = []
  let offset = 1
  for (const word of words) {
    starts.push(offset)
    offset += word.length + 1
  }
  const found: Array<[string, number]> = []
  for (let i = 0; i < words.length;) {
    let matched = 0
    for (let n = Math.min(NAME_MAX_WORDS, words.length - i); n >= 1; n--) {
      const name = n === 1 ? words[i] : words.slice(i, i + n).join(' ')
      if (NAME_WEIGHTS.has(name)) {
        found.push([name, starts[i]])
        matched = n
        break
      }
    }
    i += matched || 1
  }
  return found
}
// Swedish counties: "Stockholms län", "Västra Götalands län".
const SWEDISH_COUNTY = /(?<= )[a-z]+ lan(?= )/g
// "Fairfax County", "Maricopa County": US counties (Irish ones come first: "County Cork").
const US_COUNTY = /(?<= )[a-z]+ county(?= )/g
const HAS_CJK = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/
const UPPER_CASE_CODE = /(?<![A-Za-z])[A-Z]{2,3}(?![A-Za-z])/g
// "austin, tx" (lower case): a comma-separated part that is a US state code, optionally with a ZIP.
const LOWER_CASE_STATE_PART = /^([a-z]{2})(?:\s+\d{5}(?:-\d{4})?)?$/

// Positions are part index * 1000 + offset, so earlier parts come first on ties.
const PART_STRIDE = 1000

function detectCountryFromLocationUncached(text: string): LocationCountry {
  const votes = new Map<string, { weight: number; first: number }>()
  const vote = (country: string, weight: number, position: number) => {
    const current = votes.get(country)
    if (current) {
      current.weight += weight
      current.first = Math.min(current.first, position)
    } else {
      votes.set(country, { weight, first: position })
    }
  }

  const raw = String(text ?? '')
  const parts = raw.split(',')
  // A list of countries ("Argentina, Colombia") names countries throughout.
  const isCountryList = parts.length > 1 && parts.every((part) => COUNTRY_BY_NAME.has(foldLocationText(part)))
  parts.forEach((part, index) => {
    const base = index * PART_STRIDE
    const isLast = index === parts.length - 1
    // A country's name leading a longer location is a town ("Lebanon, TN", "Jamaica, NY") or a
    // street ("43 New Scotland Avenue, Albany, NY"), not the country.
    const namesAreTowns = index === 0 && parts.length > 1 && !isCountryList
    const folded = ` ${foldLocationText(part)} `
    for (const [name, index] of namesIn(folded)) {
      const entry = NAME_WEIGHTS.get(name)
      if (entry) vote(entry[0], namesAreTowns && entry[1] === 100 ? 40 : entry[1], base + index)
    }
    for (const match of folded.matchAll(SWEDISH_COUNTY)) vote('sweden', 60, base + (match.index ?? 0))
    for (const match of folded.matchAll(US_COUNTY)) vote('united states', 30, base + (match.index ?? 0))

    if (HAS_CJK.test(part)) {
      for (const [name, country, weight] of COUNTRY_BY_CJK_NAME) {
        const position = part.indexOf(name)
        if (position >= 0) vote(country, weight, base + position)
      }
    }
    // Codes before the last part are regions ("Chur, GR, Switzerland", "Munich, BY, DE"): there a
    // country code only counts a little; state and province codes count anywhere.
    for (const match of part.matchAll(UPPER_CASE_CODE)) {
      for (const [country, weight] of CODE_WEIGHTS[match[0]] ?? []) {
        vote(country, !isLast && weight >= 90 ? 20 : weight, base + (match.index ?? 0))
      }
    }
    const state = part.trim().match(LOWER_CASE_STATE_PART)?.[1]
    for (const [country, weight] of state ? CODE_WEIGHTS[state.toUpperCase()] ?? [] : []) {
      if (country === 'united states') vote(country, weight, base)
    }
  })

  let best: string | null = null
  let bestWeight = 0
  let bestFirst = Number.POSITIVE_INFINITY
  for (const [country, { weight, first }] of votes) {
    if (weight > bestWeight || (weight === bestWeight && first < bestFirst)) {
      best = country
      bestWeight = weight
      bestFirst = first
    }
  }
  return { country: best, weight: bestWeight }
}

/** Whether the text is just a country's name or code ("Germany", "Deutschland", "DE", "DEU"). */
export function isCountryName(text: string): boolean {
  const trimmed = String(text ?? '').trim()
  return COUNTRY_BY_NAME.has(foldLocationText(trimmed))
    || (/^[A-Z]{2}$/.test(trimmed) && trimmed in COUNTRY_BY_ISO2)
    || (/^[A-Z]{3}$/.test(trimmed) && trimmed in COUNTRY_BY_ISO3)
}

export function detectCountryFromTextValue(text: string): string | null {
  return detectCountryFromText(text)
}
