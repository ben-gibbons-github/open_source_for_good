// Summaries say where things were found as "the search results", never "the evidence" (2026-10-19, the owner: "in the
// summaries, don't say 'in the evidence', say 'in the search results'. Please fix the summaries that say 'in the
// evidence'"). About 6,700 sentences of the stored hand answers said it ("found no audited accounts in the evidence",
// "the evidence shows no ..."), and some model answers too. Applied as a summary is read, beside PeopleRedaction; the
// record keeps what was written. The tray has its own wording (Citations.searchPhrased: "found in search").

// The verbs that follow "the evidence", for "the search results" (plural).
const PLURAL: Record<string, string> = {
  is: 'are', was: 'were', has: 'have', does: 'do', "doesn't": "don't", shows: 'show', states: 'state', gives: 'give',
  holds: 'hold', names: 'name', records: 'record', says: 'say', reports: 'report', lists: 'list', counts: 'count',
  describes: 'describe', mentions: 'mention', includes: 'include', contains: 'contain', suggests: 'suggest',
  indicates: 'indicate', notes: 'note', points: 'point', confirms: 'confirm', supports: 'support', cites: 'cite',
  offers: 'offer', provides: 'provide', puts: 'put', ties: 'tie', links: 'link', dates: 'date', places: 'place',
}

const capital = (match: string, replacement: string) =>
  match[0] === match[0].toUpperCase() && match[0] !== match[0].toLowerCase() ? replacement[0].toUpperCase() + replacement.slice(1) : replacement

/** A summary's "in the evidence" wording as "in the search results". */
export function searchResultsWording(summary: string): string {
  if (!summary || !/evidence/i.test(summary)) return summary
  return summary
    // "an evidence item", "evidence items"
    .replace(/\b(an?\s+)?evidence (items?)\b/gi, (m, article: string | undefined, item: string) =>
      capital(m, `${article ? 'a ' : ''}${item.toLowerCase() === 'items' ? 'search results' : 'search result'}`))
    // "the evidence shows no ..." -> "the search results show no ..." when "the evidence" is the subject: after "in" or
    // "from" it isn't ("the only court record in the evidence is a 2020 case" keeps its "is")
    .replace(/(?<!\b(?:in|from|within|of|across|by|through|among|on)\s+)\b(?:the|its|their)\s+(?:prepared\s+|stored\s+|gathered\s+)?evidence\s+(\w+(?:'t)?)\b/gi, (m, verb: string) => {
      const plural = PLURAL[verb.toLowerCase()]
      return plural ? capital(m, `the search results ${plural}`) : capital(m, `the search results ${verb}`)
    })
    // "in the evidence", "in its evidence", "from the evidence", and "the evidence" anywhere else
    .replace(/\b(?:the|its|their)\s+(?:prepared\s+|stored\s+|gathered\s+)?evidence\b/gi, (m) => capital(m, 'the search results'))
    .replace(/\b(this|our)\s+evidence\b/gi, (m, which: string) => capital(m, which.toLowerCase() === 'this' ? 'these search results' : 'our search results'))
}
