// Whether a feed's job is remote, hybrid or not said, from its title, location and description (2026-10-19, the owner: "some
// jobs have a buggy remote when they aren't actually remote. 'Located Remotely? N' in the job text results in remote =
// true"). Adzuna and Jooble marked a job 'Remote' when "remote", "wfh" or even "hybrid" appeared anywhere in its text: of
// their 228,284 stored jobs marked Remote, about 47,800 said only "hybrid", 69,000 used "remote" some other way ("remote
// patient monitoring", "remote sensing") and 993 said "Located Remotely? N". A remote job takes the full location score
// wherever the searcher is, so these in-person jobs outranked local ones.
// Now: the title or location saying remote is taken at its word; the description counts only for a clear remote phrase; a
// stated "no" (Located Remotely? N, Remote: No, not remote) wins over the description; hybrid is hybrid, never remote.

export type FeedRemote = 'Remote' | 'Hybrid' | 'Unknown'

const OWN_REMOTE = /\bremote\b|work from home|\bwfh\b|\banywhere\b|\btelework\b|\bhome[- ]based\b/i
const OWN_HYBRID = /\bhybrid\b/i
const SAYS_NOT_REMOTE = /located remotely\??\s*:?\s*(?:n|no)\b|\bremote(?:\s+(?:work|working|option|eligible))?\s*[:?]\s*(?:n|no|not available|none)\b|\b(?:not|no)\s+(?:a\s+)?remote\b|\bnon[- ]remote\b|\bremote work is not\b/i
// Where the ad states how the job is worked: a label ("Location: Remote", "Work type: Remote"), a place pair ("Remote, United
// States", "India - Remote", "Remote (within South Africa)"), or a phrase that can only mean the job ("fully remote", "remote
// position"). Not "working from home" or "working remotely" alone: UK ads list those as a perk of hybrid jobs.
const PLACES = String.raw`us|usa|u\.s\.?|united states|uk|united kingdom|canada|india|europe|emea|apac|latam|australia|new zealand|ireland|germany|france|spain|netherlands|poland|portugal|mexico|brazil|philippines|south africa|nationwide|anywhere|global|worldwide`
const SAYS_REMOTE = new RegExp([
  String.raw`located remotely\??\s*:?\s*(?:y|yes)\b`, String.raw`\blocated remotely (?:within|in|anywhere)\b`,
  String.raw`\bremote(?:\s+(?:work|working|option|eligible))?\s*:\s*yes\b`,
  String.raw`\b(?:location|location type|work(?:place)? type|work model|work setting|work ?style|work arrangement|work location|job type|office type|position type|arrangement)\s*[:\-–]\s*(?:100%\s*|fully\s*)?remote\b`,
  String.raw`\bremote\s*[(,\-–/|]\s*(?:within\b|in\s|${PLACES})`, String.raw`\b(?:${PLACES})\s*[\-–,(|]\s*remote\b`,
  String.raw`\b(?:fully|100%|completely|entirely|permanently|full[- ]time)\s+remote\b`, String.raw`\bremote[- ](?:first|eligible|possible)\b`, String.raw`\(remote(?: possible| ok| eligible)?\)`,
  String.raw`\bremote\s+(?:role|position|job|opportunity|contract|employee|team member|worker)\b`,
  String.raw`\bwork from home\b(?! \d)`, String.raw`\bwork remotely\b`, String.raw`\bwork from anywhere\b`,
  String.raw`\bthis (?:role|position|job) is (?:fully |100% )?remote\b`, String.raw`\bcan be (?:done|performed|worked|based) remotely\b`,
  String.raw`\b100\s*%\s*remote\b`, String.raw`\b(?:roles?|positions?|jobs?) (?:is|are) (?:fully )?remote\b`, String.raw`\bopen to remote\b`, String.raw`\bbased remotely\b`,
  String.raw`\bremote work option\b`, String.raw`\bremote or hybrid\b`, String.raw`\bor remote\b(?!\s+(?:sites?|locations?|areas?))`, String.raw`\s[-–—]\s*remote\b`,
  String.raw`\b(?:us|usa|uk|eu|emea)\s+remote\b`, String.raw`\bremote (?:with|working with) (?:ad[- ]hoc|occasional|regular|some|monthly|quarterly)\b`, String.raw`\b(?:hiring|seeking|recruiting|for) an? remote\b`, String.raw`\blocation\s+remote\b`, String.raw`\bwork is remote\b`, String.raw`\bremote capacity\b`,
  String.raw`,\s*remote\s*\)`, String.raw`\b(?:predominantly|primarily|mainly|mostly) remote\b`, String.raw`\/\s*remote\b(?!\s*(?:support|access|sites?|locations?))`, String.raw`\bworking remotely\b`, String.raw`\bremote\s*(?:\((?!\s*(?:sensing|monitoring|patient))|—|–|-\s)`, String.raw`[|–—]\s*remote\s*(?:[|–—)]|$)`,
].join('|'), 'i')
// Any "hybrid" but a tech or product use ("hybrid cloud", "native and hybrid apps", "hybrid pension schemes").
const SAYS_HYBRID = new RegExp([
  String.raw`(?<!native and |native & |native\/)\bhybrid\b(?![\s/-]*(?:cloud|multi-?cloud|environments?|infrastructure|it\b|data|apps?\b|applications?|mobile|solutions?|architectures?|integrations?|vehicles?|cars?|electric|engines?|systems?|platforms?|networks?|pension|prompt|specialty|seeds?|varieties|corn|power|energy|inverters?|work ?flows?|on-?prem|identity|storage|search|models? of care|instruction|learning|classes?|courses?|teaching|program\b|threats?|warfare|training|propulsion|rice|plants?|operating room|imaging|capture|bonds?|securities|funds?|structures?|testing|approach to (?!work)))`,
  String.raw`\bpartial(?:ly)?\s+remote\b`, String.raw`\b\d\s*days?\s*(?:a week\s*|per week\s*)?(?:remote|wfh|from home|at home|home[- ]based)\b`,
  String.raw`\b(?:wfh|work from home|remote)\s*\d\s*days?\b`, String.raw`\boption to wfh\b`,
].join('|'), 'i')

const SAYS_NOT_HYBRID = /\b(?:no|not)\s+(?:a\s+)?(?:remote\s*(?:or|\/)\s*)?hybrid\b/i

/** A description that clearly says the job is remote, and doesn't also say it isn't. */
export function descriptionSaysRemote(description: string): boolean {
  const text = String(description ?? '')
  return SAYS_REMOTE.test(text) && !SAYS_NOT_REMOTE.test(text) && !SAYS_HYBRID.test(text)
}

/** A description that says the job is worked hybrid ("hybrid role", "hybrid, 3 days in the office"; not "hybrid cloud"). */
export function descriptionSaysHybrid(description: string): boolean {
  return SAYS_HYBRID.test(String(description ?? ''))
}

/** A feed job's remote field from its own text. */
export function remoteFromText(title: string, description: string, location: string): FeedRemote {
  const own = `${title ?? ''} ${location ?? ''}`
  const text = String(description ?? '')
  if (OWN_HYBRID.test(own)) return 'Hybrid'
  if (OWN_REMOTE.test(own) && !SAYS_NOT_REMOTE.test(text)) return 'Remote'
  if (SAYS_NOT_REMOTE.test(text)) return SAYS_HYBRID.test(text) && !SAYS_NOT_HYBRID.test(text) ? 'Hybrid' : 'Unknown'
  if (SAYS_HYBRID.test(text)) return 'Hybrid'
  if (SAYS_REMOTE.test(text)) return 'Remote'
  return 'Unknown'
}
