// The opening line of an Impact summary (the owner, 2026-10-16: "some impact summaries drop the starting line: X is a
// company / organization that does Y. If that line gets dropped, it should be added back in to the start"). Applied as
// summaries are read (ScrapedEmployerCache.toResult), so stored answers get it too; it adds no claim of its own: the
// employer's name goes where the summary's own first sentence says "It" or "The district", and the kind of body it names is
// taken from the summary's own words or, for "It", a plain "organisation" or "company". It never writes a sentence of its own that
// only names a kind ("X is an organisation."): where there is nothing to attach a kind to, the name simply takes the place of "It" (2026-11-08).

// Subjects a summary may open with in place of the employer's name, and the noun each names.
const GENERIC_SUBJECTS = ['district', 'school district', 'school', 'university', 'college', 'hospital', 'health system', 'clinic',
  'charity', 'nonprofit', 'non-profit', 'organisation', 'organization', 'agency', 'company', 'firm', 'employer', 'council',
  'county', 'city', 'department', 'foundation', 'trust', 'system', 'centre', 'center', 'network', 'cooperative', 'co-op']
const GENERIC = new RegExp(`^(?:The|This) (${GENERIC_SUBJECTS.map((word) => word.replace('-', '\\-')).join('|')})\\b\\s*`, 'i')

// Words in the employer's other summaries that mark a public body or nonprofit (then "organisation", else "company").
const NOT_A_COMPANY = /\b(nonprofit|non-profit|charit|501\(c\)|public (body|agency|school|university|hospital|health)|government|agency|district|university|college|school|foundation|church|ministry|council|authority|NHS|trust|municipal|county|association|society|cooperative|union)\b/i

function article(noun: string): string {
  // "a university", "a union", "a European ...": a vowel letter sounded as "you" takes "a".
  return /^[aeiou]/i.test(noun) && !/^(uni|use|usu|eu|one)/i.test(noun) ? 'an' : 'a'
}

/** True when the summary opens without naming the employer: "It ...", "Its ...", "The district ...". */
export function lacksIdentityLead(summary: string): boolean {
  return /^(It|Its)\s/.test(summary.trim()) || GENERIC.test(summary.trim())
}

/**
 * The summary with its first sentence naming the employer and what it is. `otherSummaries` (the employer's run and
 * quality of life summaries) only say whether it reads as a company or an organisation. A name kept all in lower case (a
 * job board's key, not how the employer writes it) is left alone.
 */
export function withIdentityLead(summary: string, name: string, otherSummaries = ''): string {
  const text = summary.trim()
  const display = name.trim()
  if (!text || !display || display === display.toLowerCase() || !lacksIdentityLead(text)) return summary
  // A name with abbreviation periods inside it ("Sp. z o.o.", "St. Marien", "Abt. iv/5") would read as several sentences once it is the subject of one (2026-11-08).
  if (/\.\s/.test(display)) return summary
  const kind = NOT_A_COMPANY.test(`${otherSummaries} ${text}`) ? 'organisation' : 'company'
  const generic = text.match(GENERIC)
  if (generic) {
    const noun = generic[1].toLowerCase()
    const rest = text.slice(generic[0].length)
    // "The district runs schools" -> "<Name> is a district that runs schools"; "The district is ..." -> "<Name> is ...".
    if (/^is\b/.test(rest)) return `${display} ${rest}`
    if (/^[a-z]+s\b/.test(rest)) return `${display} is ${article(noun)} ${noun} that ${rest}`
    return `${display} ${rest}`      // never a bare "X is a district." line (the owner, 2026-11-07: a sentence that says nothing is not allowed): the name takes the subject's place
  }
  if (/^Its\s/.test(text)) return text.replace(/^Its\s+/, `${display}'s `)
  const rest = text.replace(/^It\s+/, '')
  // "It is ..." -> "<Name> is ..."; "It runs X" -> "<Name> is an organisation that runs X"; "It enrolled ..." -> name first.
  if (/^(is|was)\b/.test(rest)) return `${display} ${rest}`
  if (/^(has|does)\b/.test(rest) || /^[a-z]+s\b/.test(rest)) return `${display} is ${article(kind)} ${kind} that ${rest}`
  return `${display} ${rest}`
}
