// Text rules the live prompt-8.0 research shares with python/search_first.py and public_records.py, written to give
// Python's results exactly: the evidence a live answer sees must match what the scorecard's points were fitted on.
// Python's \s, strip() and slicing differ from JavaScript's at the edges (some control and Unicode spaces; slices
// count code points, not UTF-16 units), so they're spelled out here.

// Python's whitespace (str.isspace(), and \s in str patterns).
const PY_SPACE = '\\t\\n\\v\\f\\r \\x1c-\\x1f\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000'
const SPACE_RUNS = new RegExp(`[${PY_SPACE}]+`, 'g')
const EDGE_SPACE = new RegExp(`^[${PY_SPACE}]+|[${PY_SPACE}]+$`, 'g')
const TRAILING_SPACE = new RegExp(`[${PY_SPACE}]+$`)

/** str.strip() */
export function strip(text: string): string {
  return text.replace(EDGE_SPACE, '')
}

/** str.rstrip() */
export function rstrip(text: string): string {
  return text.replace(TRAILING_SPACE, '')
}

/** re.sub(r'\s+', ' ', text) */
export function collapseSpaces(text: string): string {
  return text.replace(SPACE_RUNS, ' ')
}

/** text[:n] (code points) */
export function head(text: string, n: number): string {
  let out = ''
  let count = 0
  for (const char of text) {
    if (count++ >= n) break
    out += char
  }
  return out
}

/** str(value) for what f-strings print: None, True and False as Python writes them. */
export function pyStr(value: unknown): string {
  if (value === null || value === undefined) return 'None'
  if (value === true) return 'True'
  if (value === false) return 'False'
  return String(value)
}

const BRACKETED = new RegExp(`[${PY_SPACE}]*\\([^)]*\\)`, 'g')

/** re.sub(r'\s*\([^)]*\)', '', text): notes in brackets removed. */
export function removeBracketed(text: string): string {
  return text.replace(BRACKETED, '')
}

/** str.format for {name} fields. */
export function fillTemplate(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (_, field: string) => values[field] ?? '')
}

const LEGAL_SUFFIX = new RegExp(`[,.]?[${PY_SPACE}]+(inc|llc|l\\.l\\.c|ltd|limited|corp|corporation|co|company|plc|gmbh|pty|p\\.c|pc|s\\.a|sa|ag|group)\\.?$`, 'i')
const BRACKETED_END = new RegExp(`[${PY_SPACE}]*\\([^)]*\\)[${PY_SPACE}]*$`)

/** search_first.clean_name: the employer's name without its legal suffix, the " (domain)" we add, or " / X". */
export function cleanName(name: unknown): string {
  let out = strip(String(name ?? '').replace(BRACKETED_END, '').split(' / ')[0])
  for (let i = 0; i < 2; i++) {
    out = strip(out.replace(LEGAL_SUFFIX, ''))
  }
  return out
}

const SEARCH_KEEPS_SUFFIX = `[,.]?[${PY_SPACE}]+(co|company|group)\\b\\.?`
const escapeForRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/**
 * search_first.search_name: the name research searches for and matches results by: cleanName, except that "Company",
 * "Group" or "Co" stays when without it the name is one generic word ("Southern Company", "Public Group").
 */
export function researchName(name: unknown, genericWords: ReadonlySet<string>): string {
  const cleaned = cleanName(name)
  if (/\s/.test(cleaned) || !genericWords.has(cleaned.toLowerCase())) return cleaned
  const base = strip(String(name ?? '').replace(BRACKETED_END, '').split(' / ')[0])
  const kept = new RegExp(`^${escapeForRegExp(cleaned)}${SEARCH_KEEPS_SUFFIX}`, 'i').exec(base)
  return kept ? strip(kept[0].replace(/[.,]+$/, '')) : cleaned
}

/** public_records.norm: letters and digits only, upper case, legal suffix removed. */
export function norm(name: unknown): string {
  return strip(cleanName(name).toUpperCase().replace(/[^A-Z0-9]+/g, ' '))
}

/** urllib.parse.urlparse(url).netloc */
export function netloc(url: string): string {
  let rest = url
  const colon = rest.indexOf(':')
  if (colon > 0 && /^[A-Za-z][A-Za-z0-9+.-]*$/.test(rest.slice(0, colon))) {
    rest = rest.slice(colon + 1)
  }
  if (!rest.startsWith('//')) return ''
  const end = rest.slice(2).search(/[/?#]/)
  return end === -1 ? rest.slice(2) : rest.slice(2, 2 + end)
}

/** netloc without a leading "www." (str.removeprefix). */
export function host(url: string): string {
  const found = netloc(url)
  return found.startsWith('www.') ? found.slice(4) : found
}

const WEBSITE = new RegExp(`Employer's website:[${PY_SPACE}]*([^${PY_SPACE}]+)`)

/** search_first.employer_domain: the employer's website's host, from the prompt's employer lines. */
export function employerDomain(context: string): string {
  const match = WEBSITE.exec(context)
  if (!match) return ''
  return host(match[1].includes('//') ? match[1] : `https://${match[1]}`)
}
