import type { EvidenceSource, ScorecardAnswers } from './CompanyScorecard.js'

// Don't publish a score for an employer we can't be sure we found (2026-10-01): wrong-entity matches were the worst
// errors we saw (a nonprofit "Kindercare in Aného", "Kyndryl Charitable Foundation"). An answer is held back, like an
// unidentified one, when the model doubts the identity, or when the evidence has fewer than two independent sources
// (not job boards or applicant-tracking pages) and none of them is the employer's own site or an official register.
// Measured on the 506 live employers: about 8 held back, each resting on one job listing or nothing.

const JOB_BOARDS = /(^|\.)(indeed|glassdoor|jobbobs|linkedin|ziprecruiter|monster|careerbuilder|simplyhired|talents\.vaia|remotejobs|weworkremotely|jobleads|bebee|dapeer|myvisajobs|ambitionbox|careerbliss|builtin|tealhq|jobvite|icims|paylocity|oraclecloud|myworkdayjobs|workday|greenhouse|lever|smartrecruiters|thejob|emploive|decentrajobs|nyjobzone|govconcareershub|practicematch|idealist|comparably|payscale|kununu|jobstreet|seek|reed|totaljobs|stepstone|francetravail|vdab|jobat|adzuna)\./i
// Company registers and filings: an official record of the organisation.
const OFFICIAL = /(^|\.)(companyweb\.be|data\.be|kbopub\.economie\.fgov\.be|company-information\.service\.gov\.uk|opencorporates\.com|northdata\.com|sec\.gov|projects\.propublica\.org|irs\.gov|sos\.[a-z]+\.gov|europa\.eu)$/i
const GENERIC = new Set(['the', 'and', 'inc', 'llc', 'ltd', 'corp', 'company', 'group', 'services', 'service', 'health', 'healthcare', 'care',
  'center', 'centre', 'hospital', 'medical', 'international', 'global', 'solutions', 'systems', 'holdings', 'partners', 'national',
  'american', 'community', 'foundation', 'association', 'university', 'college', 'school', 'county', 'city', 'state'])

/** The employer's name as it could appear in its own domain: distinctive words, and its first two words run together. */
function nameTokens(name: string): string[] {
  const words = name.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').match(/[a-z0-9]+/g) ?? []
  const tokens = words.filter((word) => word.length >= 3 && !GENERIC.has(word))
  if (words.length >= 2) tokens.push(words[0] + words[1])
  return tokens.length > 0 ? tokens : [words.join('')]
}

/** Why an answer should be held back rather than published, or null to publish it. */
export function identityHoldReason(answers: ScorecardAnswers, sources: EvidenceSource[], employerName: string): string | null {
  if (answers?.audit?.identity === 'doubtful') return 'identity doubtful'
  const independent = [...new Set(sources.map((source) => source.domain.toLowerCase()).filter((domain) => domain && !JOB_BOARDS.test(`${domain}.`)))]
  const tokens = nameTokens(employerName)
  const ownOrOfficial = independent.some((domain) => OFFICIAL.test(domain) || tokens.some((token) => token && domain.replace(/[-.]/g, '').includes(token)))
  if (!ownOrOfficial && independent.length < 2) return `too few independent sources (${independent.length})`
  return null
}
