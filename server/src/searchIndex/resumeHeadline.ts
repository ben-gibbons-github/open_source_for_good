// A résumé's headline: the line that names the person's own occupation, which résumé matching weighs above the rest
// (indexedResumeScore.ts HEADLINE_WEIGHT). Until 2026-10-17 it was the text's first sentence, and on a real résumé that is
// the name and contact block, then a heading: a security analyst's résumé was matched to security officers, IT support to
// teachers (python/experiments/2026-10-17_resume_vector_search.ipynb: on 8 real-format résumés P@20 0.656, 0.969 with the
// block and headings skipped). Now the name, contact lines and section headings are skipped first.
// RESUME_HEADLINE_RULE=legacy keeps the old first sentence (for the yardstick's comparisons).

const SECTION_HEADING = /^(?:professional\s+|career\s+|executive\s+)?(?:summary|profile|objective|about(?:\s+me)?|overview|introduction|experience|work\s+(?:experience|history)|employment(?:\s+history)?|skills|technical\s+skills|core\s+(?:skills|competencies)|competencies|education|certifications?|licen[cs]es?(?:\s+(?:and|&)\s+certifications?)?|projects|contact(?:\s+(?:info|information|details))?|qualifications|highlights|achievements|references|languages|interests|publications|volunteer(?:ing)?(?:\s+experience)?|curriculum\s+vitae|resume|résumé|cv|top\s+skills|honou?rs(?:-|\s+(?:and|&)\s+)awards)\s*:?\s*$/i
const INLINE_HEADING = /^(?:professional\s+|career\s+|executive\s+)?(?:summary|profile|objective|about(?:\s+me)?|overview)\s*[:\-–—]\s*/i
const EMAIL = /[\w.+-]+@[\w-]+\.[\w.-]+/
const URL = /\b(?:https?:\/\/|www\.)\S+|\b(?:linkedin|github|gitlab|behance|dribbble)\.com\b/i
const PHONE = /(?:\+?\d[\d\s().-]{7,}\d)/
const ADDRESS = /\b\d{1,6}\s+\w+(?:\s+\w+)?\s+(?:street|st|avenue|ave|road|rd|boulevard|blvd|lane|ln|drive|dr|way|court|ct)\b|\b[A-Z][a-z]+,\s*[A-Z]{2}\s+\d{5}\b/

/** Whether a line is contact details: an email, a web address, a phone number, a street address or "City, ST 12345". */
export function isContactLine(line: string): boolean {
  return EMAIL.test(line) || URL.test(line) || PHONE.test(line) || ADDRESS.test(line)
}

/**
 * Whether a short line is a person's name: two to four capitalised words, no digits, none of them a job word
 * ("Jordan A. Smith", "MARIA LOPEZ"; not "Registered Nurse", "Data Analyst").
 */
export function isNameLine(line: string, isJobWord: (word: string) => boolean): boolean {
  const words = line.trim().split(/\s+/).filter(Boolean)
  if (words.length < 2 || words.length > 4 || /\d/.test(line)) return false
  if (!words.every((word) => /^[\p{Lu}][\p{L}'’.-]*$/u.test(word))) return false
  return !words.some((word) => isJobWord(word.toLowerCase().replace(/[^\p{L}]/gu, '')))
}

/** The 2026-10-17 morning rule (RESUME_HEADLINE_RULE=v1): its first sentence after the name, contact lines and headings. */
function resumeHeadlineV1(text: string, isJobWord: (word: string) => boolean): string {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
  let seenName = false
  for (const raw of lines.slice(0, 40)) {
    if (SECTION_HEADING.test(raw) || isContactLine(raw)) continue
    // Lines of contact pieces joined by "|" or "·": skipped if any piece is contact details.
    if (/[|·•]/.test(raw) && raw.split(/[|·•]/).some((piece) => isContactLine(piece.trim()))) continue
    if (!seenName && isNameLine(raw, isJobWord)) {
      seenName = true
      continue
    }
    const line = raw.replace(INLINE_HEADING, '')
    if (!line) continue
    return line.split(/(?<=[.!?])\s+/)[0] ?? line
  }
  return text.split(/[.\n]/)[0] ?? ''
}

// 2026-10-17 evening (python/experiments/2026-10-17_resume_headline_v2.ipynb; agent/resume-improver-log.md): the v1 rule
// still read 57 of half A's 112 real-format résumés' headlines as a name ("JORDAN OKAFOR": a given name is a title-pool
// word, so the line didn't look like a name), a name with credentials ("Dana Whitlock, OTR/L"), a town ("Minneapolis, MN"),
// half a name ("Elaine M.", "Dr.": the sentence split at an initial) or a stock objective ("Motivated, hard-working
// professional seeking a challenging role"). Now: a town or "City, ST" counts as contact details; a short line is a name
// when its part before a comma or bar has a name's shape and it sits next to contact details or isn't all job words;
// sentences split only after a lowercase letter, a digit or an acronym; and a stock objective gives way to the next
// sentence that isn't one.
const COUNTRY = /^(?:united states(?: of america)?|usa|us|uk|united kingdom|canada|australia|new zealand|ireland|india|germany|france|spain|italy|netherlands|singapore|philippines|nigeria|kenya|south africa|mexico|brazil|japan)$/i
const TOWN = /^[\p{Lu}][\p{L}.'’-]*(?:\s+[\p{Lu}][\p{L}.'’-]*){0,3},\s*([\p{L} ]+?)(?:\s+[\dA-Z]{3,6}(?:[- ]\w{3,4})?)?\s*$/u
/** "Minneapolis, MN", "Leeds, United Kingdom", "Austin, TX 78701". */
export function isTownLine(line: string): boolean {
  const match = TOWN.exec(line.trim())
  return Boolean(match && (/^[A-Z]{2}$/.test(match[1]) || COUNTRY.test(match[1].trim())))
}
const isContactish = (line: string) => isContactLine(line) || isTownLine(line)
  || (/[|·•]/.test(line) && line.split(/[|·•]/).some((piece) => isContactLine(piece.trim()) || isTownLine(piece.trim())))
const NAME_WORD = /^[\p{Lu}][\p{L}'’.-]*$/u
/** The name-shaped part of a short line ("Dr. Harriet Osei-Lambert", "Dana Whitlock, OTR/L", 'TERRENCE "TJ" OYELARAN'), or null. */
function namePart(line: string): string[] | null {
  if (line.split(/\s+/).length > 10 || /\d/.test(line.split(/[|·•,]/)[0])) return null
  const head = line.replace(/["“”][^"“”]{1,20}["“”]|\([^()]{1,20}\)/g, ' ').split(/[|·•,]/)[0].replace(/^(?:dr|mr|mrs|ms|mx|prof)\.?\s+/i, '').trim()
  const words = head.split(/\s+/).filter(Boolean)
  return words.length >= 2 && words.length <= 4 && words.every((word) => NAME_WORD.test(word)) ? words : null
}
const STOCK_OBJECTIVE = /^(?:[\p{L}-]+,?\s+(?:and\s+)?){0,5}(?:professional|individual|person|candidate|self-starter|team player|leader)\b.*\b(?:seeking|looking|eager|aiming|hoping)\b/iu
// A headline that only says what the writer studies ("Computer Science student", "Recent graduate", "B.S. candidate,
// State University") names no job, so the next line that does leads (2026-10-19: a student's résumé headed so scored
// 0.06 against intern jobs and 0.00 against entry level ones, against 0.31 and 0.21 headed "Software Engineering
// Intern"). It stays the fallback, as a stock objective does. "Student Nurse" and "Graduate Engineer" end in a job.
const EDUCATION_STATUS = /^(?:(?:a|an|the)\s+)?(?:[\p{L}&.'-]+,?\s+){0,6}(?:student|students|undergraduate|undergrad|graduate|grad|candidate|major|senior|freshman|sophomore)(?:\s+(?:at|of|in|from)\s+[^.]{0,80})?[.,]?$/iu
const SENTENCE_END = /(?<=(?:[\p{Ll}\d)%]|\p{Lu}{2,})[.!?])\s+/u

// 2026-10-17 night, rule v3 (python/experiments/2026-10-17_resume_weird_shapes.ipynb; agent/resume-improver-log.md round
// 7): odd layouts put other text before the occupation. A two-column PDF read column by column, and a LinkedIn export,
// start with the sidebar (contact, skills, languages, education): the headline was the first skill ("ADP Workforce Now",
// "Top Skills"). Now a sidebar section met before the headline is passed over up to the next main heading (summary,
// profile, objective, experience), when one follows. And a headline line a PDF wrapped mid-sentence takes the lines below
// it that start in lower case ("... seeking a challenging role" + "where I can grow. Payroll specialist ..."), so its
// sentence isn't cut. RESUME_HEADLINE_RULE=v2: the rule before.
const SIDE_HEADING = /^(?:technical\s+|core\s+|key\s+|top\s+)?(?:skills|competencies|strengths|languages|certifications?|licen[cs]es?(?:\s+(?:and|&)\s+certifications?)?|education(?:\s+(?:and|&)\s+(?:certifications?|training))?|interests|references|tools|contact(?:\s+(?:info|information|details))?|honou?rs(?:-|\s+(?:and|&)\s+)awards|awards|software|systems)\s*:?\s*$/i
const MAIN_HEADING = /^(?:professional\s+|career\s+|executive\s+|work\s+|relevant\s+)?(?:summary|profile|objective|about(?:\s+me)?|overview|introduction|experience|history|employment(?:\s+history)?)\s*:?\s*$/i

// 2026-10-18, rule v4 (python/experiments/2026-10-18_resume_headings.ipynb; agent/resume-improver-log.md round 8): a
// heading the list above lacks ("HIGHLIGHTS OF QUALIFICATIONS", "AT A GLANCE", "WHAT I BRING"), or a table's header row
// of headings ("AT A GLANCE | EXPERIENCE"), was read as the headline: 149 of 178 such résumés. Now a line of up to six
// words, all of them headings' words, with no sentence ending, is a heading too (a job title has job words: "Key Account
// Manager" isn't one), and so is a row of headings split by "|". And a headline line opening with a bullet ("- Tax manager
// with nine years ...") loses the bullet, so its occupation phrase is read. RESUME_HEADLINE_RULE=v3: the rule before.
const HEADING_WORDS = new Set(['highlights', 'highlight', 'qualifications', 'qualification', 'glance', 'snapshot', 'summary', 'profile', 'overview', 'brief',
  'value', 'bring', 'what', 'i', 'a', 'at', 'of', 'in', 'and', '&', 'my', 'key', 'selected', 'career', 'professional', 'core', 'executive', 'personal',
  'statement', 'achievements', 'accomplishments', 'strengths', 'competencies', 'expertise', 'areas', 'skills', 'experience', 'history', 'background',
  'about', 'me', 'introduction', 'objective', 'notable', 'relevant', 'additional', 'information', 'interests', 'offer', 'can', 'who', 'am', 'quick',
  'facts', 'at-a-glance', 'synopsis', 'capabilities', 'proficiencies', 'attributes', 'contributions', 'impact', 'focus', 'specialties', 'specialities'])
function isHeadingByWords(line: string): boolean {
  const text = line.trim().replace(/[:\s]+$/, '')
  if (!text || /[.!?,;]$/.test(text)) return false
  const words = text.toLowerCase().split(/\s+/)
  return words.length <= 6 && words.every((word) => HEADING_WORDS.has(word))
}
const isHeadingV4 = (line: string) => SECTION_HEADING.test(line) || isHeadingByWords(line)
  || (/\|/.test(line) && line.split('|').every((piece) => piece.trim() !== '' && (SECTION_HEADING.test(piece.trim()) || isHeadingByWords(piece))))
const BULLET = /^[-–•*▪●◦➢\uf0b7·]\s*/
// 2026-10-18, rule v5 (python/experiments/2026-10-18_resume_tables.ipynb; agent/resume-improver-log.md round 9): a Word
// table read a row at a time ("SKILLS | EXPERIENCE", then "Python | Data Scientist, a national insurer ...") gave the
// left cell, a skill, as the occupation (303 of 306 such résumés). Now after a header row of headings, the rows with as
// many cells are read from the main heading's column (summary, profile, experience). RESUME_HEADLINE_RULE=v4: the rule before.
function tableColumn(row: string): { cells: number; main: number } | null {
  const pieces = row.split('|').map((piece) => piece.trim())
  const main = pieces.findIndex((piece) => MAIN_HEADING.test(piece))
  return pieces.length >= 2 && main >= 0 && pieces.filter((piece) => MAIN_HEADING.test(piece)).length === 1 ? { cells: pieces.length, main } : null
}

/** The résumé's headline text: its first sentence after the name, contact lines and section headings. */
export function resumeHeadline(text: string, isJobWord: (word: string) => boolean = () => false): string {
  const rule = process.env.RESUME_HEADLINE_RULE
  if (rule === 'legacy') return text.split(/[.\n]/)[0] ?? ''
  if (rule === 'v1') return resumeHeadlineV1(text, isJobWord)
  const v3 = rule !== 'v2'
  const v4 = v3 && rule !== 'v3'
  const v5 = v4 && rule !== 'v4'
  const v6 = v5 && rule !== 'v5'
  let table: { cells: number; main: number } | null = null
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).slice(0, 40)
  let seenName = false
  let stock: string | null = null
  for (let at = 0; at < lines.length; at += 1) {
    let raw = lines[at]
    if (v5 && raw.includes('|') && isHeadingV4(raw)) {
      table = tableColumn(raw)
      continue
    }
    if (v5 && table && raw.includes('|')) {
      const pieces = raw.split('|')
      if (pieces.length === table.cells) raw = pieces[table.main].trim()
      if (!raw) continue
    }
    if (v3 && SIDE_HEADING.test(raw)) {
      const main = lines.findIndex((line, k) => k > at && MAIN_HEADING.test(line))
      if (main > at) { at = main; continue }
    }
    if ((v4 ? isHeadingV4(raw) : SECTION_HEADING.test(raw)) || isContactish(raw)) continue
    if (!seenName) {
      const name = namePart(raw)
      const nextToContact = (at > 0 && isContactish(lines[at - 1])) || (at + 1 < lines.length && isContactish(lines[at + 1]))
      if (name && (nextToContact || !name.every((word) => isJobWord(word.toLowerCase().replace(/[^\p{L}]/gu, ''))))) {
        seenName = true
        continue
      }
    }
    let line = (v4 ? raw.replace(BULLET, '') : raw).replace(INLINE_HEADING, '')
    if (!line) continue
    if (v3) for (let next = at + 1; next < lines.length && next <= at + 3 && !/[.!?:;]$/.test(line) && /^[\p{Ll}]/u.test(lines[next]) && !isContactish(lines[next]) && !SECTION_HEADING.test(lines[next]); next += 1) line = `${line} ${lines[next]}`
    for (const sentence of line.split(SENTENCE_END)) {
      if (!STOCK_OBJECTIVE.test(sentence) && !(v6 && EDUCATION_STATUS.test(sentence.trim()))) return sentence
      stock ??= sentence
    }
  }
  return stock ?? text.split(/[.\n]/)[0] ?? ''
}
