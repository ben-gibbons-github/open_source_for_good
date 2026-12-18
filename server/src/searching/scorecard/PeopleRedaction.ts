// Summaries name no one and tell nothing personal about anyone (the owner, 2026-10-06: "Make sure that all job summaries
// never call out people by name... also make sure that job summaries never reveal any personal details about a specific
// individual. Flag and rewrite summaries that do"). The model's summaries named someone in about 18% of published answers
// ("CEO Ali Ansari", "founded by Elon Musk"; python/experiments/2026-10-06_people_in_summaries.ipynb). Applied as summaries
// are read (ScrapedEmployerCache.employerFromRow), so every page and every stored answer gets it; the stored text keeps what
// the model wrote. Deterministic: a person's name goes to their role ("its CEO"), later mentions of them too, and a
// sentence telling something personal about someone (family, health, age, home) goes.
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { titlePools } from '../../searchIndex/titlePools.js'

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
// The Names Corpus (Mark Kantrowitz, CMU, 1991; free to use with credit: data/people/README-names-corpus.txt).
const FIRST_NAMES_FILE = path.resolve(moduleDir, '../../../data/people/first-names.txt')
let firstNames: Set<string> | null = null

function fold(word: string): string {
  return word.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
}

/** A word job titles use: one of the résumé matcher's title words with a pool deep enough to pick jobs (40+ terms:
 * "software", "engineer", "recruiting", "program"); a surname with a small pool of its own ("rose", "li") isn't one. */
function isTitleWord(word: string): boolean {
  return (titlePools()?.pools.get(fold(word))?.terms.length ?? 0) >= 40
}

function isFirstName(word: string): boolean {
  if (!firstNames) {
    firstNames = new Set(existsSync(FIRST_NAMES_FILE) ? readFileSync(FIRST_NAMES_FILE, 'utf8').split('\n').map((name) => fold(name.trim())).filter(Boolean) : [])
  }
  return firstNames.has(fold(word))   // "André" is the list's "Andre"
}

// A name: two to four capitalised words (an initial or a particle such as "van" between them), none of them a role or a
// sentence's opening word ("Chief Executive Officer Job Ruigrok" is "Job Ruigrok"; "McDonald" is one word).
const NOT_NAME = String.raw`(?!(?:Chief|Executive|Officer|President|Vice|Founder|Co-[Ff]ounder|Cofounder|Owner|Chair|Chairman|Chairwoman|Chairperson|Director|Managing|General|Manager|Dean|Principal|Superintendent|Board|Member|Trustee|Mayor|Governor|Commissioner|Pastor|Bishop|Rabbi|The|Its|Their|Our|This|That|These|In|On|At|Under|After|Before|Since|During|When|While|As|Former|Founding|Interim|Acting|New|Senior|Head|Saint|St)(?![\p{L}'’-]))`
const TOKEN = String.raw`${NOT_NAME}\p{Lu}(?:[\p{Ll}'’-]|\p{Lu}(?=\p{Ll}))+(?![\p{L}])`
const NAME = new RegExp(String.raw`${TOKEN}(?:\s+(?:\p{Lu}\.|(?:de|van|von|der|den|da|del|della|di|la|le|bin|al|du|dos|das|ter|ten)(?=\s)|${TOKEN})){1,3}`, 'gu')
// Words that make a capitalised phrase an organisation, a place or a product rather than a person.
const ORG_WORDS = new Set(`inc llc ltd plc lp llp group partners capital holdings ventures company co corporation corp foundation bank fund
  funds equity management associates university college school academy hospital hospitals health healthcare clinic systems services
  solutions technologies technology tech international global brands industries investments trust board council department agency
  authority network labs lab ag sa nv bv gmbh se institute center centre church society association club media energy motors pharma
  therapeutics sciences logistics consulting financial insurance realty properties hotels hotel resorts airlines communications studios
  entertainment america americas usa county city state national federal court commission union fund museum library press news times post
  journal magazine review reviews glassdoor indeed reddit linkedin google amazon microsoft apple street avenue road park valley river
  lake mountain north south east west island bay coast county parish district region province republic kingdom village town township
  advisers advisors scheme sensors advantage rent owners traditional sachs kreme stanley schwab service course courses balance
  one two three four five six seven eight nine ten`.split(/\s+/))
// Roles a name can stand beside ("CEO Jane Doe", "Jane Doe, its founder"). Matched without regard to case.
const ROLE = String.raw`(?:chief\s+(?:[a-z]+\s+){1,2}officer|chief\s+executive|ceo|cto|cfo|coo|cio|cmo|chro|cro|cso|cpo|co-?founders?|founders?|co-?owners?|owners?|(?:executive\s+)?vice[\s-]+president|president|chair(?:man|woman|person)?|(?:executive|managing|medical|athletic|program|regional|general|creative|artistic|nursing)\s+director|director|superintendent|principal|dean|chancellor|provost|managing\s+partner|general\s+manager|board\s+member|trustee|mayor|governor|commissioner|pastor|bishop|rabbi|imam|spokes(?:person|man|woman)|executive|manager|supervisor)`
const DETERMINER = String.raw`(?:(?:its|the|a|an|their|our|former|then-|new|interim|acting|longtime|long-time|current|founding|incoming|outgoing)\s+|[\p{L}&.'’-]+['’]s\s+)`
// A role may be two joined ("co-founder and CEO"): the "its" goes before both.
const ROLE_BEFORE = new RegExp(String.raw`(${DETERMINER}*)(${ROLE}(?:\s*(?:,|and|&)\s*${ROLE})*)(\s*,)?\s+$`, 'iu')
const ROLE_AFTER = new RegExp(String.raw`^\s*,\s*(${DETERMINER}*)(${ROLE})(?:\s+(?:of|at)\s+[^,.;]+)?\s*,?`, 'iu')
const BY_BEFORE = /\b(co-?founded|founded|started|created|established|launched|led|headed|run|chaired)\s+by\s+$/iu
const FOUNDING = /^(?:co-?founded|founded|started|created|established|launched)$/i
const FUNDING = /\b(?:round|funding|financing|investment|raise|series [a-z])\b[^.]{0,60}$/i
// Personal details about someone: their family, age, home, private life or wealth, beside a role or he/she. Lower case
// only: "Daughters of Charity" or "Smith & Sons" is an organisation's name. Deaths aren't here: a worker's death is a
// safety finding, not a personal detail.
const PERSONAL = /\b(?:wife|husband|spouse|ex-wife|ex-husband|widow(?:er)?|sons?|daughters?|grandchildren|father|mother|brother|sister|divorc\w*|married|marriage|girlfriend|boyfriend|\d{2}-year-old|aged \d{2}|age of \d{2}|home address|lives in|resides in|net worth|sexual orientation|personal life)\b/u
const INDIVIDUAL = new RegExp(String.raw`\b(?:${ROLE})\b|\b(?:he|she|his|her|him)\b`, 'iu')
// Health or faith only as someone's own: "his wife's cancer treatment", "an executive's cancer diagnosis" (not "a children's
// cancer charity" or "cancer medicines").
const OWN_HEALTH = new RegExp(String.raw`\b(?:his|her|(?:${ROLE})['’]s?)\s+(?:[\p{L}'’-]+\s+){0,2}(?:cancer|illness|diagnos\w*|disease|medical (?:condition|emergency)|religio\w*|faith)\b`, 'iu')
// Words between which a role needs its own "its" ("under CEO Jane Doe" -> "under its CEO"); after any other word ("the
// identified founder, Jane Doe,") the role keeps the phrase it's in.
const NEEDS_ITS = /(?:^|[.!?;:(\[\]"“]\s*|\b(?:by|of|with|under|from|to|into|onto|for|and|or|but|said|says|is|was|as|at|in|on|over|about|against|between|among|through|within|without|toward|towards|upon|via|amid|behind|despite|during|after|before|including|like|when|while|than|whom|which|that)\s+)$/iu

export interface Redaction {
  text: string
  /** The names taken out, as written. */
  names: string[]
  /** The sentences dropped for telling something personal about someone. */
  dropped: string[]
}

/** The role as running text: lower case, but an acronym ("CEO") as written. */
function lowerRole(role: string): string {
  return role.replace(/\s+/g, ' ').split(' ').map((word) => (/^[A-Z]{2,4}$/.test(word) ? word : word.toLowerCase())).join(' ')
}

function personLike(name: string, employer: string): boolean {
  const words = name.split(/\s+/).map((word) => word.replace(/['’]s$/, '').toLowerCase())
  // Hyphenated words count by their parts for an organisation's words ("Work-Life Balance") and a first name ("Paul-Adrien").
  if (words.flatMap((word) => [word, ...word.split('-')]).some((word) => ORG_WORDS.has(word))) return false
  // A name not starting with a known first name needs no job-title word in it ("Software Engineer", "Customer Success").
  if (!isFirstName(words[0]) && !isFirstName(words[0].split('-')[0]) && words.some((word) => isTitleWord(word))) return false
  const folded = name.toLowerCase()
  return !(employer && (employer.includes(folded) || folded.includes(employer)))
}

function sentenceStart(text: string, at: number): boolean {
  return /(?:^|[.!?]["”’)]?\s+)$/.test(text.slice(0, at))
}

/** A summary without anyone's name or personal details. `employer`: the employer's own name, never taken for a person's. */
export function redactPeople(summary: string, employer = ''): Redaction {
  const names: string[] = []
  if (!summary || !/\p{Lu}/u.test(summary)) return { text: summary, names, dropped: [] }
  const employerName = employer.trim().toLowerCase()
  let text = summary
  const roleOf = new Map<string, string>()
  // Names beside a role, or after "founded by" / "led by": each replaced, from the end so offsets hold.
  const edits: Array<{ start: number; end: number; with: string; name: string; role: string }> = []
  for (const match of summary.matchAll(NAME)) {
    const name = match[0].replace(/['’]s$/, '')
    const start = match.index!
    const end = start + name.length
    if (!personLike(name, employerName)) continue
    const before = summary.slice(Math.max(0, start - 80), start)
    const after = summary.slice(end, end + 100)
    const roleBefore = before.match(ROLE_BEFORE)
    const roleAfter = after.match(ROLE_AFTER)
    const by = before.match(BY_BEFORE)
    if (roleBefore) {
      const role = lowerRole(roleBefore[2])
      const commaAfter = roleBefore[3] && /^\s*,/.test(after) ? after.match(/^\s*,/)![0].length : 0
      const from = start - roleBefore[0].length
      const its = roleBefore[1] || !NEEDS_ITS.test(summary.slice(Math.max(0, from - 40), from)) ? '' : 'its '
      edits.push({ start: from, end: end + commaAfter, with: `${roleBefore[1]}${its}${role}`, name, role })
    } else if (roleAfter) {
      const role = lowerRole(roleAfter[2])
      const its = roleAfter[1] || !NEEDS_ITS.test(summary.slice(Math.max(0, start - 40), start)) ? '' : 'its '
      edits.push({ start, end: end + roleAfter[0].length, with: `${roleAfter[1]}${its}${role}`, name, role })
    } else if (by && (FOUNDING.test(by[1]) || (isFirstName(name.split(/\s+/)[0]) && !/^['’]s\b/.test(after) && !FUNDING.test(before)))) {
      // Founders are people (a name with no organisation's or job title's word); "led by" needs a first name, and never
      // a funding round's lead ("a round led by Andreessen Horowitz", "led by Peter Thiel's Founders Fund").
      const verb = by[1]
      const founding = FOUNDING.test(verb)
      edits.push({ start: start - by[0].length, end, with: founding ? `${verb} ` : `${verb} by its leadership `, name, role: founding ? 'founder' : 'leadership' })
    }
  }
  if (edits.length === 0 && !PERSONAL.test(summary) && !OWN_HEALTH.test(summary)) return { text: summary, names, dropped: [] }
  edits.sort((a, b) => b.start - a.start)
  let lastStart = Infinity
  for (const edit of edits) {
    if (edit.end > lastStart) continue   // overlapping matches: the later one is already done
    let replacement = edit.with
    const tail = text.slice(edit.end)
    if (replacement.endsWith(' ') && /^\s/.test(tail)) replacement = replacement.trimEnd()
    if (!replacement.endsWith(' ') && /^[\p{L}\p{N}]/u.test(tail)) replacement += ' '
    if (sentenceStart(text, edit.start)) replacement = replacement.charAt(0).toUpperCase() + replacement.slice(1)
    text = text.slice(0, edit.start) + replacement + tail
    lastStart = edit.start
    names.push(edit.name)
    roleOf.set(edit.name, edit.role)
  }
  // Later mentions of the same people, by full name or surname (with a possessive): "the CEO", "the founder's".
  for (const [name, role] of roleOf) {
    const surname = name.split(/\s+/).pop()!
    const forms = [name, ...(surname.length >= 3 && !employerName.split(/\s+/).includes(surname.toLowerCase()) ? [surname] : [])]
    for (const form of forms) {
      const pattern = new RegExp(String.raw`(?<![\p{L}-])${form.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(['’]s)?(?![\p{L}-])`, 'gu')
      text = text.replace(pattern, (_all, possessive: string | undefined, offset: number, whole: string) => {
        const phrase = role === 'leadership' ? 'its leadership' : `the ${role}`
        const said = `${phrase}${possessive ? '’s' : ''}`
        return sentenceStart(whole, offset) ? said.charAt(0).toUpperCase() + said.slice(1) : said
      })
    }
  }
  // Sentences telling something personal about an individual go.
  const sentences = text.split(/(?<=[.!?]['"’”)]*(?:\s*\[[\d,\s]+\])*)\s+(?=[\p{Lu}"“'‘])/u)
  const dropped = sentences.filter((sentence) => (PERSONAL.test(sentence) && INDIVIDUAL.test(sentence)) || OWN_HEALTH.test(sentence))
  if (dropped.length > 0) text = sentences.filter((sentence) => !dropped.includes(sentence)).join(' ')
  return { text: text.replace(/[ \t]{2,}/g, ' ').replace(/\s+([,.;:])/g, '$1'), names, dropped }
}
