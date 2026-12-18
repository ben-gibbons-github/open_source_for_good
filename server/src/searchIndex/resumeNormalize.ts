// A résumé's text tidied before it is matched (2026-10-17, the owner: "make sure it handles weird resumes & weird pdf
// shapes without harming it's current accuracy"; python/experiments/2026-10-17_resume_weird_shapes.ipynb,
// agent/resume-improver-log.md round 7). Text from PDFs, word processors and copy-paste comes in odd shapes that split or
// hide words: zero-width spaces and soft hyphens inside words, old Mac line ends (\r alone: one long line, so the headline
// rules see no lines), words hyphenated across a line end, mojibake (UTF-8 read as Windows-1252: "â€™", "Ã©"), and
// letter-spaced headings ("P A Y R O L L"). Each step only touches text with that fault, so a clean résumé comes back
// unchanged. Ligatures and full-width letters are already folded by the tokenizer (searchText.foldAccents: NFKD); here
// they are folded too so the headline's line rules (contact details, headings) see them. RESUME_NORMALIZE=false: off.

import { foldAccents, stemWord } from './searchText.js'

const ENABLED = String(process.env.RESUME_NORMALIZE ?? 'true').toLowerCase() !== 'false'

const ZERO_WIDTH = /[​-‍⁠﻿­]/g
const ODD_SPACE = /[   -   　]/g
const LIGATURES: Record<string, string> = { 'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl', 'ﬅ': 'st', 'ﬆ': 'st' }
const LIGATURE = /[ﬀ-ﬆ]/g
const FULL_WIDTH = /[！-～]/g
const MOJIBAKE = /Ã[\u0080-¿‘-›ŒœŠšŽžŸˆ˜™ƒ]|â€[\u0080-¿‘-›™œŒŽšŸ˜]?|Â[ -¿]/g
// Windows-1252's 0x80-0x9f, back to their bytes (the rest of Latin-1 maps to itself).
const CP1252: Record<string, number> = {
  '€': 0x80, '‚': 0x82, 'ƒ': 0x83, '„': 0x84, '…': 0x85, '†': 0x86, '‡': 0x87, 'ˆ': 0x88, '‰': 0x89, 'Š': 0x8a, '‹': 0x8b, 'Œ': 0x8c,
  'Ž': 0x8e, '‘': 0x91, '’': 0x92, '“': 0x93, '”': 0x94, '•': 0x95, '–': 0x96, '—': 0x97, '˜': 0x98, '™': 0x99, 'š': 0x9a, '›': 0x9b,
  'œ': 0x9c, 'ž': 0x9e, 'Ÿ': 0x9f,
}
// A lower-case word broken with a hyphen at a line end, its second half and what follows it on the next line.
const HYPHEN_BREAK = /(\p{Ll}{2,})-\n[ \t]*(\p{Ll}{2,}\S*)([ \t]+|(?=\n)|$)/gu
// Four or more single letters with single spaces between ("M A N A G E R"), alone or a run of such words.
const LETTER_SPACED = /(?<![\p{L}\p{N}])\p{L}(?: \p{L}){3,}(?![\p{L}\p{N}])/gu

// A page number alone on its line ("Page 2 of 3", "2/3", "- 2 -"): a PDF's footer, not the person's words. A near-empty
// extraction (a scanned PDF) was just these, and its one word ("page") matched jobs titled Page at 88% after the stretch.
const PAGE_LINE = /^[ \t]*(?:page[ \t]+\d{1,3}(?:[ \t]*(?:of|\/)[ \t]*\d{1,3})?|\d{1,3}[ \t]*(?:of|\/)[ \t]*\d{1,3}|-[ \t]*\d{1,3}[ \t]*-)[ \t]*$/gim
// A résumé that lost its line breaks (a PDF read as one line, a paste into one line): its contact details and its first
// words are one line, which the headline rules skip as contact details. When text of 300+ characters has no line break,
// holds contact details and two or more all-caps section headings, each such heading gets a line of its own again.
// The headings, in capitals or in title case ("PROFILE:", "Professional Summary", "Work History"; round 9 added title case,
// "ABOUT ME", "OTHER EXPERIENCE" and a colon after the heading: 4 of dev's 12 one-line résumés kept no line; 2026-10-18,
// python/experiments/2026-10-18_resume_tables.ipynb section 3).
const HEADING_NAMES = ['Professional Summary', 'Career Summary', 'Executive Summary', 'Summary', 'Professional Profile', 'Profile', 'Objective',
  'About Me', 'Professional Experience', 'Work Experience', 'Relevant Experience', 'Other Experience', 'Experience', 'Work History',
  'Employment History', 'Technical Skills', 'Core Skills', 'Key Skills', 'Skills', 'Core Competencies', 'Competencies', 'Education & Certifications',
  'Education and Certifications', 'Education', 'Licenses & Certifications', 'Certifications', 'Licenses', 'Projects', 'Volunteering', 'Volunteer',
  'Languages', 'Publications', 'Awards', 'Interests', 'Qualifications', 'Achievements']
// Round 8's headings, in capitals only (RESUME_ONELINE_HEADINGS=caps).
const CAPS_HEADING_R8 = /(?<=\S)\s+((?:PROFESSIONAL |CAREER |WORK |EMPLOYMENT |RELEVANT |TECHNICAL |CORE |KEY )?(?:SUMMARY|PROFILE|OBJECTIVE|EXPERIENCE|HISTORY|SKILLS|COMPETENCIES|EDUCATION(?: & CERTIFICATIONS| AND CERTIFICATIONS)?|CERTIFICATIONS|LICENSES|PROJECTS|VOLUNTEER(?:ING)?|LANGUAGES|PUBLICATIONS|AWARDS|INTERESTS|QUALIFICATIONS|ACHIEVEMENTS))(?=\s+[\p{Lu}\p{Ll}\d(-])/gu
const ONELINE_ALL = String(process.env.RESUME_ONELINE_HEADINGS ?? 'all').toLowerCase() !== 'caps'
const CAPS_HEADING_ALL = new RegExp(`(?<=\\S)\\s+((?:${HEADING_NAMES.map((name) => name.toUpperCase()).join('|')}|${HEADING_NAMES.join('|')}):?)(?=\\s+[\\p{Lu}\\p{Ll}\\d(-])`, 'gu')
const CONTACT = /[\w.+-]+@[\w-]+\.[\w.-]+|\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}/
const SPLIT_LETTERS = 400
const SHORT_WORDS = new Set(['an', 'and', 'at', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with', 'by', 'as', 'is', 'my', 'from', 'into'])

/**
 * A letter-spaced run with its spaces gone ("PAYROLLSPECIALIST"), split into words: the split whose pieces are commonest
 * in the index (each piece costs its rarity, log of jobs over jobs holding it, plus 1; a piece the index lacks costs 8
 * plus 2 a letter, and such pieces next to each other stay one: "KOWALCZYK"). The index's vocabulary holds joined junk ("serverand"), so
 * the fewest pieces would be wrong. Without `wordCost`, the run as it is.
 */
function splitRun(run: string, wordCost?: (word: string) => number | undefined): string {
  if (!wordCost || run.length > 400) return run
  const lower = run.toLowerCase()
  const n = run.length
  const cost = new Array<number>(n + 1).fill(Infinity)
  const from = new Array<number>(n + 1).fill(-1)
  const known = new Array<boolean>(n + 1).fill(false)
  cost[0] = 0
  for (let end = 1; end <= n; end += 1) {
    for (let start = Math.max(0, end - 20); start < end; start += 1) {
      if (cost[start] === Infinity) continue
      const piece = lower.slice(start, end)
      const rarity = SHORT_WORDS.has(piece) ? 1 : piece.length >= 2 ? wordCost(piece) : undefined
      const c = cost[start] + (rarity === undefined ? 8 + 2 * piece.length : rarity + 1)
      if (c < cost[end]) { cost[end] = c; from[end] = start; known[end] = rarity !== undefined }
    }
  }
  const pieces: Array<{ text: string; known: boolean }> = []
  for (let end = n; end > 0; end = from[end]) {
    const piece = { text: run.slice(from[end], end), known: known[end] }
    if (!piece.known && pieces[0] && !pieces[0].known) pieces[0].text = piece.text + pieces[0].text
    else pieces.unshift(piece)
  }
  return pieces.map((piece) => piece.text).join(' ')
}

// 2026-10-18 (python/experiments/2026-10-18_resume_headings.ipynb; agent/resume-improver-log.md round 8): keyword
// stuffing, a long list of generic keywords pasted in for applicant-tracking systems ("Leadership, Communication, Excel,
// Salesforce, Python, Forklift, ..."), pulled the candidate pick to generic pools ("operations, analyst, senior") and
// lifted other occupations' jobs (an aircraft mechanic's fitting candidates 29 -> 8). A line of 30+ short items of which
// 80%+ appear nowhere else in the résumé is a dump: its unsupported items are dropped, when the rest of the résumé holds
// 60+ words (a résumé that is only keywords keeps them). The yardsticks' longest real skills line has 22 items.
// RESUME_KEYWORD_DUMP=false: off.
const KEYWORD_DUMP = String(process.env.RESUME_KEYWORD_DUMP ?? 'true').toLowerCase() !== 'false'
const DUMP_ITEMS = 30
const LIST_SPLIT = /\s*[,;|•·]\s*/
const wordsOf = (text: string) => text.toLowerCase().match(/[\p{L}\p{N}][\p{L}\p{N}+#.-]*/gu) ?? []

/** The text with keyword-dump lines' unsupported items dropped (see KEYWORD_DUMP). */
function dropKeywordDumps(text: string): string {
  const lines = text.split('\n')
  let changed = false
  for (let at = 0; at < lines.length; at += 1) {
    const items = lines[at].split(LIST_SPLIT).map((item) => item.trim()).filter(Boolean)
    if (items.length < DUMP_ITEMS || items.some((item) => item.split(/\s+/).length > 4)) continue
    const rest = new Set(wordsOf(lines.filter((_, k) => k !== at).join(' ')))
    if (rest.size < 60) continue
    const supported = items.filter((item) => wordsOf(item).every((word) => word.length < 3 || rest.has(word)))
    if (supported.length > items.length * 0.2) continue
    lines[at] = supported.join(', ')
    changed = true
  }
  return changed ? lines.join('\n') : text
}

/** UTF-8 text that was decoded as Windows-1252, decoded again; null when it isn't that. */
function undoMojibake(text: string): string | null {
  const bytes: number[] = []
  for (const ch of text) {
    const code = ch.codePointAt(0)!
    const byte = code < 0x80 ? code : CP1252[ch] ?? (code >= 0xa0 && code <= 0xff ? code : code >= 0x80 && code < 0xa0 ? code : -1)
    if (byte < 0) return null
    bytes.push(byte)
  }
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(Uint8Array.from(bytes))
  } catch {
    return null
  }
}

/** The text with its odd shapes tidied (see the top of this file); clean text comes back as it is. `wordCost` (a
 *  word's rarity in the index, storeWords) splits letter-spaced runs into words. */
export function normalizeResumeText(text: string, wordCost?: (word: string) => number | undefined): string {
  if (!ENABLED || !text) return text
  let out = text
  if (out.includes('\r')) out = out.replace(/\r\n?/g, '\n')
  if (/[​-‍⁠﻿­]/.test(out)) out = out.replace(ZERO_WIDTH, '')
  if (/[   -   　]/.test(out)) out = out.replace(ODD_SPACE, ' ')
  if (/[ﬀ-ﬆ]/.test(out)) out = out.replace(LIGATURE, (ch) => LIGATURES[ch] ?? ch)
  if (/[！-～]/.test(out)) out = out.replace(FULL_WIDTH, (ch) => String.fromCharCode(ch.charCodeAt(0) - 0xfee0))
  const mojibake = out.match(MOJIBAKE)
  if (mojibake && mojibake.length >= 2) out = undoMojibake(out) ?? out
  // The whole word on the first line; the rest of the next line stays on its own line.
  if (out.includes('-\n')) out = out.replace(HYPHEN_BREAK, (_, a: string, b: string, gap: string) => `${a}${b}${gap ? '\n' : ''}`)
  if (/\p{L} \p{L} \p{L} \p{L}/u.test(out)) {
    // At most SPLIT_LETTERS letters split into words (a few ms each); past them runs are only closed up.
    let budget = SPLIT_LETTERS
    out = out.replace(LETTER_SPACED, (run) => {
      const letters = run.replace(/ /g, '')
      budget -= letters.length
      return splitRun(letters, budget >= 0 ? wordCost : undefined)
    })
  }
  if (/\d/.test(out)) out = out.replace(PAGE_LINE, '')
  if (KEYWORD_DUMP && out.length > 300) out = dropKeywordDumps(out)
  if (out.length >= 300 && !out.includes('\n') && CONTACT.test(out)) {
    const CAPS_HEADING = ONELINE_ALL ? CAPS_HEADING_ALL : CAPS_HEADING_R8
    const headings = out.match(CAPS_HEADING)
    if (headings && headings.length >= 2) out = out.replace(CAPS_HEADING, '\n$1\n').replace(/\n[ \t]+/g, '\n')
  }
  return out
}

// Levels that mean nearly the same thing (2026-10-19, the owner: "my resume includes principal engineer, but it grades me
// low on staff engineer roles. intern -> entry level, staff =~ principal"). A rank the résumé holds before a job word
// ("Principal Engineer", "Staff Software Engineer") is matched by its siblings in a job too, and an internship by the words
// entry level jobs are titled with: the scorer gives those résumé words the siblings as extra forms
// (indexedResumeScore.contextFor), so nothing is added to the text (a line of added words diluted every job without them:
// a principal engineer's senior engineer jobs fell from 0.76 to 0.45). "Staff Nurse" and "Staff Accountant" are a grade,
// not a rank: only ranks before an engineering, science, design or product word count. RESUME_LEVEL_SIBLINGS=false: off.
const LEVEL_SIBLINGS = String(process.env.RESUME_LEVEL_SIBLINGS ?? 'true').toLowerCase() !== 'false'
const RANK_FIELD = String.raw`(?:software|hardware|firmware|systems?|data|machine|ml|ai|platform|infrastructure|cloud|security|site|reliability|frontend|front-end|backend|back-end|full[- ]?stack|mobile|ios|android|web|devops|network|product|ux|ui|design|research|technical|solutions?|application|applications|test|qa|quality|embedded|electrical|mechanical|civil|chemical|process|controls?|automation|analytics)?`
const RANK = new RegExp(String.raw`\b(staff|principal|distinguished)\s+${RANK_FIELD}\s*(?:engineer|engineering|developer|scientist|architect|designer|researcher|analyst|programmer|technologist|consultant|manager|product manager)s?\b`, 'gi')
const RANK_SIBLINGS: Record<string, string[]> = { staff: ['principal'], principal: ['staff'], distinguished: ['principal', 'staff'] }
const INTERN = /\b(?:intern|interns|internship|internships)\b/i
const INTERN_SIBLINGS = ['entry', 'junior', 'graduate']

/** The résumé words that a job may match by a sibling level ("principal" by "staff"), with those siblings; empty when off. */
export function levelSiblings(text: string): Map<string, string[]> {
  const out = new Map<string, string[]>()
  if (!LEVEL_SIBLINGS || !text) return out
  for (const match of text.matchAll(RANK)) {
    const rank = match[1].toLowerCase()
    out.set(rank, RANK_SIBLINGS[rank])
  }
  if (INTERN.test(text)) for (const word of ['intern', 'interns', 'internship', 'internships']) out.set(word, INTERN_SIBLINGS)
  return out
}

/** A store's vocabulary as a word's rarity (log of jobs over jobs holding it; undefined when no job does), per store. */
const vocabularies = new WeakMap<object, (word: string) => number | undefined>()
export function storeWords(store: { termId(term: string, create: boolean): number | undefined; termStats(id: number): { docCount: number } | undefined; jobsTotal(): number }): (word: string) => number | undefined {
  let wordCost = vocabularies.get(store)
  if (!wordCost) {
    const total = store.jobsTotal()
    const known = new Map<string, number | undefined>()
    vocabularies.set(store, (wordCost = (word: string) => {
      if (known.has(word)) return known.get(word)
      if (known.size >= 200_000) known.clear()
      // The word as written and its English stem (the index keeps stems, not every word as written), the commonest
      // counting; only English: a split runs over every piece of a run, and stemming in every language took a second.
      let docs = 0
      const folded = foldAccents(word)
      for (const form of [folded, foldAccents(stemWord(word, 'english'))]) {
        const id = store.termId(form, false)
        docs = Math.max(docs, id === undefined ? 0 : store.termStats(id)?.docCount ?? 0)
      }
      const rarity = docs > 0 ? Math.log((total + 1) / (docs + 1)) : undefined
      known.set(word, rarity)
      return rarity
    }))
  }
  return wordCost
}

let last: { text: string; words: boolean; normalized: string } | null = null
/** normalizeResumeText for the same résumé asked for again and again (each search's consumers ask once each). */
export function normalizedResume(text: string, wordCost?: (word: string) => number | undefined): string {
  if (last?.text === text && last.words === Boolean(wordCost)) return last.normalized
  const normalized = normalizeResumeText(text, wordCost)
  last = { text, words: Boolean(wordCost), normalized }
  return normalized
}
