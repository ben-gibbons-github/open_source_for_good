import { readFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../../database/connection.js'
import { getEmployerScorecard, listEmployerScorecardKeys, saveEmployerScorecard, scorecardGeneration, scorecardsChangedSince } from './EmployerScorecardStore.js'
import { legalTextOf, type ScorecardAnswers, type ScorecardScores } from './CompanyScorecard.js'
import { isHiddenByOverride } from './OverrideMode.js'
import { rubricGradeOf, rubricSpellingKeyOf } from './RubricGrades.js'

// Employers with serious red flags are hidden on the live site (the owner's decision, 2026-10-03: "For any jobs with
// serious red flags or issues: lawsuits, safety violations, or serious controversies, just hide them unless the server
// is in dev mode"; the rule as worded, matters still alleged or pending included, hidden outright with no way to show
// them). Measured on the 648 published scorecards before it was built: 198 employers, 11% of the index's jobs
// (python/experiments/2026-10-03_hide_red_flag_employers.ipynb).
//
// The rule reads each employer's scorecard answers as stored after the citation check (so a finding resting only on a
// site research may not use has already fallen back: ResearchSites.ts). In dev mode (NODE_ENV isn't 'production') they
// stay, marked with the reasons they'd be hidden on the live site.

/** The answers that hide an employer: [part, question, levels]. */
export const RED_FLAG_RULES: ReadonlyArray<readonly [part: 'audit' | 'qualityOfLife' | 'impact', key: string, levels: readonly string[], label: string]> = [
  ['audit', 'legal_severity', ['serious', 'severe'], 'lawsuit'],
  ['audit', 'worker_protection', ['serious'], 'worker protection'],
  ['qualityOfLife', 'physical_safety', ['serious_concerns'], 'safety'],
  ['audit', 'regulatory_enforcement', ['severe'], 'enforcement'],
  ['audit', 'public_controversies', ['major'], 'controversy'],
  // A matter alleging deaths or abuse (the Seriousness meter's grave; the owner's call, 8.32.0).
  ['audit', 'allegation_gravity', ['grave'], 'deaths or abuse alleged'],
  // The owner's decision, 2026-10-06: "any defence, the military or police, crypto or gambling, child harm etc now causes
  // the employer to be hidden": a harmful industry or harmful ties as its Area of Impact (weapons or their parts,
  // military, defence or police business, predatory lending, fossil extraction, gambling, crypto, surveillance), or
  // severe harm (the same, and harm to children). 95 published employers; 85 were hidden already, mostly by the floor.
  ['impact', 'impact_area', ['harmful_industry', 'harmful_ties'], 'harmful industry or ties'],
  ['impact', 'harm', ['severe'], 'severe harm'],
  // Scorecard v11 (python/scorecard_v11.py): a harmful business (as Area of Impact's harmful levels were); a fossil-fuel or
  // coal-power business (as v10's severe harm was). No v10 answer has these keys.
  ['impact', 'harmful_business', ['core', 'ties'], 'harmful business'],
  ['impact', 'environment', ['severe'], 'fossil-fuel business'],
  // The owner's decision, 2026-10-07: "hide employers or postings that appear to be scams, not score them"; "if you find
  // pay to work or other shady practices, hide the employer or job". Only on a cited item (CITED_ONLY): an uncited
  // `likely_scam` was an unnamed employer ("LTd" on EURES), not a scam.
  ['audit', 'posting_legitimacy', ['likely_scam'], 'scam'],
  ['audit', 'hiring_model', ['mlm_or_pay_to_work'], 'pay to work'],
  // 9.14.0: what kind of organisation it is (the main call's organisation type, cited): a fossil-fuel, gambling, crypto,
  // military or high-cost lending business, whatever its harmful-business and environment answers say (the vibe pool hides
  // 78-100% of these).
  ['impact', 'organisation_type', ['crypto', 'gambling', 'fossil_fuels', 'military_or_defence', 'high_cost_lending'], 'business type'],
]
const CITED_ONLY = new Set(['posting_legitimacy', 'hiring_model', 'organisation_type'])

// 9.13.0 (the owner's goal, 2026-10-09: "get our evidence based pipeline to score as close as possible to the vibe pool";
// "feel free to adjust the hiding and the lawsuit / legal rules (especially for big companies)"): an employer of 100 or more
// staff (SIZED, by its organisation_size answer) is hidden for what its business is, not for the record its size brings.
// Only SIZED_RULES hide it: a harmful business, a fossil-fuel business, a scam or pay to work; lawsuits, enforcement, press,
// worker-protection and safety findings, a grave allegation and a death named in its record lower its scores instead (the
// floor still hides the worst). Measured on the vibe pool (python/experiments/2026-10-09_vibe_aligned_version.ipynb): the
// vibes would hide 13% of these employers; the old rules hid 66% of large ones. python/live_site.py keeps the same rules.
export const SIZED = new Set(['large_1000_plus', 'medium_100_to_999'])
export const SIZED_RULES = new Set(['harmful_business', 'environment', 'posting_legitimacy', 'hiring_model', 'impact_area', 'harm', 'organisation_type'])
// 9.14.0: nor does a `ties` harmful-business answer (a smaller part of its business: a payments firm's crypto trading, a
// paint maker's military coatings). The organisation type hides one whose main work is military, fossil fuels, gambling,
// crypto or high-cost lending; ties hid 14 employers of the vibe pool's tuning half that the vibes list, for 4 they'd hide.

/** Whether answers are an employer of 100 or more staff's (read for its size). */
export function isSized(answers: ScorecardAnswers | null | undefined): boolean {
  return SIZED.has(String((answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit?.organisation_size ?? ''))
}

// Class actions (the owner's decision, 2026-10-07: "hide companies based on class action severity"): a `serious` legal
// answer resting on a class action hides only when the action was settled, ruled against or penalised, and is about harm
// to people (safety, discrimination, harassment, wage theft, consumer fraud) or $1 million or more. An action still
// alleged, a small one, or a business dispute lowers Org Health and stays on the page. Read from the cited item's title and
// excerpt (python/live_site.class_action_spared reads the same words from the prompt).
// A complaint's caption names a class or collective action too (9.1.1: "individually and on behalf of all others similarly
// situated", The Judge Group's FLSA action).
// "Class suit" or "class lawsuit" for a class action (9.1.3: "Ex-Quanta Services Employees File Class Suit Over 401(k) Funds").
// California's Private Attorneys General Act spelled out, with a PDF's line numbers between its words ("PRIVATE ATTORNEYS 2
// GENERAL ACT", 9.1.2: Autodesk's settlement of its employees' class and PAGA claims). A PAGA claim is always about the
// Labor Code, so it is harm to people too.
// 9.2.2: a caption whose OCR joined its words is one ("individually andon behalf of others similarly situated", Accura), and
// a law firm's page furniture ("stay informed of new case launches and settlement deadlines", Ralliant's Levi & Korsinsky
// notice; classaction.org's title "Breaking Class Action Lawsuit & Settlement News", cut at 500 characters as "Settlement Ne")
// doesn't make a filed action a settled one.
// 9.2.4: the rule reads the cited item's first 2,000 characters (the scorecard's legalText, kept for this and never served),
// not the drawer's 500-character excerpt: Graybar's final approval of a wage class settlement named its hourly employees'
// wage claims past 500 characters, and The Judge Group's caption came after them. A sentence saying there is no settlement
// doesn't make one ("No settlement exists and no claim form is open", Coast Medical), and "50 million US dollars" is a sum
// (Sumitomo Electric). A privacy matter (a data breach, data shared or recorded without consent) is harm to people by its
// words only at $1M+, as the weekly file's question 12 describes: its complaints' "injuries", "negligence" and identity
// "fraud" are the data's (the wider read would have hidden Nebraska Medicine's 2021 breach settlement on them). 9.3.6:
// unwanted calls and texts are one too (the TCPA's own name has "Consumer" in it: Integrity Marketing Group's TCPA cases).
const NOT_SETTLED = /\bno settlements?\s+(?:exists?|has been|have been|was|were|yet|is|so far)\b[^.;]*|\b(?:has|have|had|was|were)\s+not\s+(?:yet\s+)?(?:been\s+)?settled\b|\bnot\s+(?:yet\s+)?settled\b|\b(?:before|without)\s+(?:any|a)\s+settlement\b/gi
const PRIVACY_MATTER = /\bdata breach\w*|\bdata security incident|\bcyber[- ]?(?:attack|security incident)|\bransomware\b|\bunauthori[sz]ed (?:access|disclosure|acquisition)|\b(?:personal(?:ly identifiable)?|protected health|health|private) information\b|\bPHI\b|\bPII\b|\btracking (?:pixel|technolog)\w*|\bMeta Pixel\b|\bVideo Privacy Protection Act\b|\bVPPA\b|\bBIPA\b|\bbiometric\w*|\bTelephone Consumer Protection Act\b|\bTCPA\b|\brobo-?calls?\b|\btelemarketing\b|\bauto-?dial\w*|\bunsolicited\s+(?:(?:phone|telephone|text|fax)\s+)?(?:calls?|texts?|messages?|faxes)\b/i
// 9.4.4: an insurer's breach names its policyholders.
const PRIVACY_WORDS = /\binjur\w*|\bnegligen\w*|\bexposure\b|\bconsumer\b|\bfraud\w*|\bdeceptive\b|\bmisled\b|\bmislead\w*|\bpolicyholders?\b/gi
const PRIVATE_ATTORNEYS_GENERAL = '\\bprivate attorneys\\W+(?:\\d+\\W+)?general\\W+(?:\\d+\\W+)?act\\b'
export const CLASS_ACTION = new RegExp(
  // 9.3.2: a securities class action's "lead plaintiff(s)" (the PSLRA's term for a class's representative); 9.3.4: an FLSA
  // collective action's "opt-in plaintiff(s)" (workers who join it by written consent).
  '\\bclass[- ]actions?\\b|\\bclass[- ](?:suits?|lawsuits?|claims)\\b|\\bcollective actions?\\b|\\brepresentative actions?\\b|\\bPAGA\\b|' +
    '\\b(?:co-)?lead plaintiffs?\\b|\\bopt[- ]in plaintiffs?\\b|' +
    // 9.3.5: a suit brought "on behalf of a class" (UND v. Whelan: "on behalf of a class of flight instructors").
    '\\bon\\s+behalf\\s+of\\s+(?:a|the)\\s+(?:(?:proposed|putative|nationwide|certified|statewide)\\s+)?class\\b|' +
    // 9.3.6: "a certified class of shareholders' lawsuit" (DocuSign's, tossed in 2026).
    '\\b(?:certified|proposed|putative)\\s+class\\s+of\\b|' + PRIVATE_ATTORNEYS_GENERAL +
    // 9.3.1: "on behalf of himself (herself, itself) and all others", and a PDF caption's ')' between its words.
    '|on\\s+behalf\\s+of\\s+\\)?\\s*(?:(?:him|her|them|it)sel(?:f|ves)\\s*\\)?\\s*(?:and|&)\\s+\\)?\\s*)?(?:all\\s+\\)?\\s*)?' +
    '(?:others|those|(?:other\\s+)?persons)\\s+\\)?\\s*similarly\\s+situated\\b', 'i')
// 9.3.5: a settlement the court declined to approve isn't one (Little v. Unilever's $3.6M dry-shampoo settlement, denied
// preliminary approval in 2026), unless the item also says approval was granted.
const APPROVAL_DENIED = /\b(?:declin\w*|den(?:y|ies|ied)|refus\w*|reject\w*)\s+(?:to\s+(?:grant|give)\s+)?(?:(?:preliminary|final)\s+)?approv\w*/gi
const APPROVED = /\b(?:grant\w*|gave|giv\w*)\s+(?:(?:preliminary|final)\s+)?approval\b|\b(?:preliminar\w*|finally)\s+approved\b|\bfinal\s+approval\b(?!\s+hearing)|\bcourt[- ]approved\b/i
const SETTLED_OR_PROVEN = /\bsettle(?:d|s|ment|ments)?\b(?!\s+(?:deadlines?|news|ne)\b)|\bagree[sd]? to pay\b|\bjudgments?\b|\bverdicts?\b|\bfound liable\b|\bruled against\b|\bpenalt(?:y|ies)\b|\bfined\b|\bconvicted\b|\bcourt[- ]approved\b|\bawarded\b/i
// 9.4.4: customers' money, products and homes too (live_site.py: Auto-Owners' policyholders' payments "wrongfully deducted").
const HARM_TO_PEOPLE = new RegExp(String.raw`\bwages?\b|\bovertime\b|\bunpaid\b|\bFLSA\b|\bfair (?:labor )?standards\b|\bnon-exempt\b|\bhourly\b|\bcollective action\b|\bwheelchair\b|\baccessib\w*|\bmeal (?:and|&) rest\b|\brest breaks?\b|\bwage theft\b|\bpaga\b|\bdiscriminat\w*|\bharass\w*|\bretaliat\w*|\bhostile work\w*|\bsexual\b|\brac(?:e|ial)\b|\bdisabilit\w*|\bADA\b|\bsafety\b|\binjur\w*|\bwrongful death\b|\bnegligen\w*|\btoxic\b|\bexposure\b|\bcontaminat\w*|\bconsumer\b|\bfraud\w*|\bdeceptive\b|\bmisled\b|\bmislead\w*|\bpolicyholders?\b|\bunderpa(?:id|y\w*)\b|\bovercharg\w*|\b(?:wrongful|improper|unlawful)ly\s+(?:deduct|withh[eo]ld|charg|den(?:y|ie))\w*|\bproduct liability\b|\bdefective\b|\bhabitab\w*|\buninhabitable\b|\bmold\b|\bpests?\b|${PRIVATE_ATTORNEYS_GENERAL}`, 'i')
const MILLION_OR_MORE = new RegExp(String.raw`(?:[$€£]\s?\d[\d,.]*\s?(?:million|billion|mn|bn|m)\b)|(?:[$€£]\s?\d{1,3}(?:,\d{3}){2,})|` +
  String.raw`\b\d[\d,.]*\s?(?:million|billion)\s+(?:(?:US|U\.S\.|American|Canadian|Australian|Singapore|Hong Kong)\s+)?(?:dollars|euros|pounds)\b|` +
  String.raw`\b(?:USD|EUR|GBP|CAD|AUD)\s?\d[\d,.]*\s?(?:million|billion|mn|bn|m)\b|\b\d[\d,.]*\s?(?:million|billion)\s+(?:USD|EUR|GBP|CAD|AUD)\b`, 'i')
const PROVEN_STATUSES = ['settled', 'ruled_against_or_penalised', 'criminal_conviction']
// A suit many people bring together rather than as a class action ("Over 200 workers sue...", "the lawsuit, filed by 510
// women", "604 plaintiffs") is read as one (9.1.0): spared while it's pending, as a class action is.
const GROUP = '(?:current and former\\s+|former\\s+)?(?:workers|employees|nurses|staff|women|men|patients|residents|families|homeowners|tenants|customers)'
const MANY = '(?:\\d{2,}(?:,\\d{3})*|hundreds of|dozens of|thousands of)'
export const GROUP_SUIT = new RegExp(
  `\\b${MANY}\\s+${GROUP}\\b[^.;]{0,40}\\b(?:sue|sues|sued|suing)\\b|` +
    `\\b(?:lawsuits?|suits?|complaints?)\\b[^.;]{0,40}\\b(?:by|from|of)\\s+(?:more than\\s+|over\\s+)?${MANY}\\s+${GROUP}\\b|` +
    '\\b\\d{2,}(?:,\\d{3})*\\s+plaintiffs\\b|' +
    // 9.3.6: "181 employees, believing they were not receiving fair working conditions, ..., filed a lawsuit against Elior".
    `\\b${MANY}\\s+${GROUP}\\b[^.;]{0,140}\\b(?:filed|brought)\\s+(?:an?\\s+)?(?:(?:class|civil|federal)\\s+)?(?:lawsuits?|suits?|claims?|complaints?)\\b`,
  'i',
)
// Matters that aren't harm don't hide (9.1.0, decided under the owner's standing go-ahead of 2026-10-07, "make as many
// automated decisions as you can"): a `serious` legal answer whose matter the Seriousness meter calls a dispute with a
// business partner or a technical one (paperwork, notices, filings) lowers Org Health and stays on the page, as a class
// action still pending does. python/live_site.py SPARED_KINDS holds the same list.
export const SPARED_KINDS = ['business_dispute', 'technical']

/** Whether a `serious` legal answer's matter is a business dispute or a technical one, which doesn't hide (9.1.0). */
export function kindSpared(answers: ScorecardAnswers | null | undefined): boolean {
  const audit = (answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit
  return audit?.legal_severity === 'serious' && SPARED_KINDS.includes(String(audit?.allegation_gravity ?? ''))
}

/** The kept text of the cited legal item (EmployerScorecard.legalText). */
export interface LegalText { n: number; text: string }

/** The words of the item a legal answer cites (its title and its first 2,000 characters, else its excerpt), or ''. */
function citedLegalText(answers: ScorecardAnswers | null | undefined, sources: ReadonlyArray<{ n: number; title?: string; excerpt?: string }> | null | undefined, legalText?: LegalText | null): string {
  const cited = (answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit?.legal_severity_source
  const item = typeof cited === 'number' ? sources?.find((source) => source.n === cited) : undefined
  if (!item) return ''
  return `${item.title ?? ''} ${legalText && legalText.n === cited ? legalText.text : item.excerpt ?? ''}`
}

// Sites given over to class actions (9.1.5): their pages are class actions however their snippet reads (Transformco's
// refrigerator complaint on classaction.org, whose 923 characters never say "class action").
const CLASS_ACTION_SITES = ['classaction.org', 'topclassactions.com']

/** The domain of the item a legal answer cites, or ''. */
function citedLegalDomain(answers: ScorecardAnswers | null | undefined, sources: ReadonlyArray<{ n: number; domain?: string }> | null | undefined): string {
  const cited = (answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit?.legal_severity_source
  const item = typeof cited === 'number' ? sources?.find((source) => source.n === cited) : undefined
  return (item?.domain ?? '').toLowerCase().replace(/^www\./, '')
}

/** Whether a `serious` legal answer rests on a class action that doesn't hide: not settled or proven, or neither about harm to people nor $1M+. */
export function classActionSpared(answers: ScorecardAnswers | null | undefined, sources?: ReadonlyArray<{ n: number; title?: string; excerpt?: string; domain?: string }> | null, legalText?: LegalText | null): boolean {
  const audit = (answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit
  if (audit?.legal_severity !== 'serious') return false
  const text = citedLegalText(answers, sources, legalText)
  const domain = citedLegalDomain(answers, sources)
  if (!CLASS_ACTION.test(text) && !GROUP_SUIT.test(text) && !CLASS_ACTION_SITES.some((site) => domain === site || domain.endsWith(`.${site}`))) return false
  const declined = new RegExp(APPROVAL_DENIED.source, 'i').test(text) && !APPROVED.test(text.replace(APPROVAL_DENIED, ' '))
  const proven = PROVEN_STATUSES.includes(String(audit?.legal_status ?? '')) || (SETTLED_OR_PROVEN.test(text.replace(NOT_SETTLED, ' ')) && !declined)
  const harm = HARM_TO_PEOPLE.test(PRIVACY_MATTER.test(text) ? text.replace(PRIVACY_WORDS, ' ') : text)
  return !(proven && (harm || MILLION_OR_MORE.test(text)))
}

/** Why these answers would hide their employer ("lawsuit: serious", ...); empty when nothing does. `sources`: the
 * scorecard's cited sources, which a class action's test reads (without them a `serious` legal answer hides as before). */
export function redFlagReasons(answers: ScorecardAnswers | null | undefined, sources?: ReadonlyArray<{ n: number; title?: string; excerpt?: string; domain?: string }> | null, legalText?: LegalText | null): string[] {
  const reasons: string[] = []
  const big = isSized(answers)
  for (const [part, key, levels, label] of RED_FLAG_RULES) {
    if (big && !SIZED_RULES.has(key)) continue
    const answered = (answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.[part]
    const value = answered?.[key]
    if (big && key === 'harmful_business' && value === 'ties') continue
    if (part === 'audit' && key === 'legal_severity' && (classActionSpared(answers, sources, legalText) || kindSpared(answers))) continue
    if (CITED_ONLY.has(key) && typeof answered?.[`${key}_source`] !== 'number') continue
    if (typeof value === 'string' && levels.includes(value)) reasons.push(`${label}: ${value.replace(/_/g, ' ')}`)
  }
  return reasons
}

// A death tied to the employer hides it too, alleged or found (the owner's decision, 2026-10-04, on The University of
// Georgia's wrongful-death suit: "an alleged death ... should absolutely disqualify the business from appearing in my
// board"). It is read from the summaries shown on its page: a sentence naming a death beside a matter (a suit,
// settlement, citation, inspection, investigation, accident, recall, negligence, a charge...), or a wrongful-death,
// homicide, manslaughter or killing. Not a sentence saying there were none or that its work prevents them ("no
// fatalities", "reduce roadway fatalities", "mitigate overdose deaths"), nor a hospice's "after the death of a loved one".
// On 2026-10-04 it found 23 of 648 scorecards, 21 already hidden (python/experiments/2026-10-04_deaths_hide.ipynb).
const DEATH_WORD = /\bwrongful[- ]death\b|\bfatal(?:ly|ity|ities)?\b|\b(?:died|dies|killed|deaths?|homicide|manslaughter|drowned|passed away)\b|\bloss of life\b/i
const DEATH_OF_ITS_OWN = /\bwrongful[- ]death\b|\b(?:killed|homicide|manslaughter)\b/i
const MATTER_CUE = new RegExp(
  '\\b(?:lawsuits?|suits?|claims?|alleg\\w*|settle\\w*|verdict|judgment|jury|court|citations?|cited|inspection\\w*|investigat\\w*|osha|' +
    'regulators?|negligen\\w*|accidents?|incidents?|explosion|crash\\w*|collapse\\w*|recall\\w*|lapse|neglect\\w*|charged|charges|plea|' +
    'convict\\w*|fined|fines|penalt\\w*|coroner|inquest|concerns?|failures?|violations?|blamed|linked|caused|jeopardy)\\b',
  'i',
)
// 9.2.8: nor a summary's line saying what web search didn't find ("Web search found no government safety citations or fatal
// workplace incident records", Iberdrola; Natural Grocers' and Brook Street's had hidden them too), nor an animal's death (a
// dog that died at Destination Pet's boarding kennel). 9.3.4: nor what a record didn't report ("safety announcements did not
// report any consumer injuries or deaths", Miele).
const NO_DEATH = /\b(?:no|zero|without|never|nor|free of)\b[^.;]{0,50}\b(?:fatalit\w*|deaths?)\b|\b(?:did|does|do|has|have|had|was|were)\s+not\s+(?:be(?:en)?\s+)?(?:report|record|find|found|show|mention|identif|disclos|document|reveal|cite|note|list)\w*\b[^.;]{0,60}\b(?:fatalit\w*|deaths?)\b|\b(?:reduc|prevent|mitigat|avoid|lower|cut|sav|combat|fight|address)\w*\b[^.;]{0,70}\b(?:deaths?|fatalit\w*|lives)\b|\bdeath benefits?\b|\bdeath in service\b|^\s*(?:a\s+)?(?:web search|public records?(?:\s+search)?)\s+(?:also\s+)?found no\b|\b(?:a|an|the|her|his|their|its|one|two|three|\d+)\s+(?:dogs?|cats?|pets?|animals?|horses?|puppy|puppies|kittens?)\s+(?:\w+\s+){0,3}?(?:died|dies|was killed|were killed)\b/i

// Deaths that are the employer's work, not its record: a law firm representing families in wrongful-death cases, or a
// medical examiner or coroner who investigates or certifies deaths (present tense, no particular death: "investigates
// sudden and unexpected deaths", not "is investigating the deaths of two patients").
const DEATHS_AS_ITS_WORK = new RegExp(
  '\\b(?:represent\\w*|on behalf of|secured \\w+ for|recovered \\w+ for|wins? \\w+ for|for (?:its |their )?(?:clients|families|victims|plaintiffs)|' +
    'its (?:attorneys|lawyers)|practice areas?)\\b[^.;]{0,80}\\bwrongful[- ]death\\b|' +
    '\\b(?:investigates|certifies|examines|determines|reviews|records)\\s+(?:the\\s+cause\\s+of\\s+)?(?:(?:sudden|unexpected|unattended|violent|' +
    'suspicious|unexplained|reportable)\\s+(?:and\\s+)?)*deaths\\b',
  'i',
)

/** The summary sentences that tie a death to the employer, alleged or found. */
export function deathSentences(summaries: ReadonlyArray<string | null | undefined>): string[] {
  const out: string[] = []
  for (const summary of summaries) {
    for (const sentence of String(summary ?? '').split(/(?<=[.!?])\s+/)) {
      if (!DEATH_WORD.test(sentence) || NO_DEATH.test(sentence) || DEATHS_AS_ITS_WORK.test(sentence)) continue
      if (DEATH_OF_ITS_OWN.test(sentence) || MATTER_CUE.test(sentence)) out.push(sentence.trim())
    }
  }
  return out
}

/** An employer's three summaries as stored with its record (Org Health, Impact, quality of life). */
function employerSummaries(employerKey: string): string[] {
  const row = getCacheDb()
    .prepare('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?')
    .get(employerKey) as { ai_summary?: string; ai_impact_summary?: string; employee_qol_summary?: string } | undefined
  return row ? [row.ai_summary ?? '', row.ai_impact_summary ?? '', row.employee_qol_summary ?? ''] : []
}

// The live site's score floor (the owner's decision, 2026-10-06: "hide all jobs on production under 50 points in any
// category; a floor we can adjust later"): an employer whose scores are under it is hidden as one with a red flag is.
// Employers with no scorecard stay. The scores are the re-balanced ones (the median employer at 65).
// 9.13.0 (the owner's goal, 2026-10-09, to hide what the vibe grades would): the floor reads the whole. An employer is
// hidden when its three scores' mean is under LIVE_SCORE_FLOOR (50), or any one score is under LIVE_SCORE_FLOOR_ANY (25
// since 9.15.0, 30 in 9.14.0, 40 in 9.13.0; 25 hides 8 the informed vibe grades would list where 30 hid 15, for one fewer they'd
// hide, python/experiments/2026-10-09_vibe_085.ipynb): the vibe grades hide by the overall (their overall grade under ~48), 50 in any one score hid
// 473 employers of the vibe pool they'd list, and 40 hid 18 more than 30 does that they'd list, for 4 they'd hide (Merck's,
// Siemens' and Toyota's Org Health, KinderCare's quality of life; python/experiments/2026-10-09_vibe_aligned_version.ipynb). LIVE_SCORE_FLOOR_ANY=50 with
// LIVE_SCORE_FLOOR=0 is the old rule; 0 turns either off. python/live_site.under_floor keeps the same rule.
export const DEFAULT_LIVE_SCORE_FLOOR = 50
export const DEFAULT_LIVE_SCORE_FLOOR_ANY = 25
// 9.18.0: scores on the readers' scale (ScoreLayer.ts) carry their overall, and the floor reads it (LIVE_OVERALL_FLOOR) in place
// of the three scores' mean. Against the readers' hide calls the red flags alone agree best (F1 0.800 on the shown half, 0.735
// hidden, against 9.17.0's 0.783 and 0.696; 42 hides one more they'd list, 44 four more: python/experiments/
// 2026-10-10_vibe_server_port.ipynb), so the floor is 40: it hides no one in the vibe pool beyond its red flags (the lowest
// overalls, 27-32, are fossil-fuel, crypto and defence employers their flags hide) and stays under a new employer far below them.
export const DEFAULT_LIVE_OVERALL_FLOOR = 40
const SCORE_WORDS: Record<'audit' | 'qualityOfLife' | 'impact', string> = { audit: 'Org Health', qualityOfLife: 'quality of life', impact: 'Impact' }

function floorSetting(name: string, fallback: number): number {
  const value = Number(process.env[name] ?? fallback)
  return Number.isFinite(value) && value > 0 ? value : 0
}

/** The floor the three scores' mean must reach (LIVE_SCORE_FLOOR; 0: off). */
export function liveScoreFloor(): number {
  return floorSetting('LIVE_SCORE_FLOOR', DEFAULT_LIVE_SCORE_FLOOR)
}

/** The floor every one score must reach (LIVE_SCORE_FLOOR_ANY; 0: off). */
export function liveScoreFloorAny(): number {
  return floorSetting('LIVE_SCORE_FLOOR_ANY', DEFAULT_LIVE_SCORE_FLOOR_ANY)
}

/** The floor the overall must reach, for scores on the readers' scale (LIVE_OVERALL_FLOOR; 0: off). */
export function liveOverallFloor(): number {
  return floorSetting('LIVE_OVERALL_FLOOR', DEFAULT_LIVE_OVERALL_FLOOR)
}

/** Why the scores put an employer under the floor ("scores' mean under 50: 47", "score under 40: Impact 38"), or none. */
export function scoreFloorReasons(scores: Partial<ScorecardScores> | null | undefined, floor = liveScoreFloor(), floorAny = liveScoreFloorAny(),
  overallFloor = liveOverallFloor()): string[] {
  if (!scores) return []
  const keys = (['audit', 'qualityOfLife', 'impact'] as const).filter((key) => typeof scores[key] === 'number')
  const reasons: string[] = []
  if (typeof scores.overall === 'number') {
    if (overallFloor && scores.overall < overallFloor) reasons.push(`overall under ${overallFloor}: ${Math.floor(scores.overall)}`)
  } else if (floor && keys.length === 3) {
    const mean = keys.reduce((sum, key) => sum + (scores[key] as number), 0) / 3
    if (mean < floor) reasons.push(`scores' mean under ${floor}: ${Math.floor(mean)}`)
  }
  if (floorAny) {
    for (const key of keys) {
      if ((scores[key] as number) < floorAny) reasons.push(`score under ${floorAny}: ${SCORE_WORDS[key]} ${Math.floor(scores[key] as number)}`)
    }
  }
  return reasons
}

/** Whether this server hides them: on the live site only (NODE_ENV=production). */
export function hidesRedFlagEmployers(): boolean {
  return process.env.NODE_ENV === 'production'
}

function normalizeCompanyName(value: unknown): string {
  return String(value ?? '').trim().toLowerCase()
}

function flagReasonsOf(key: string): string[] {
  const scorecard = getEmployerScorecard(key)
  if (!scorecard) return []
  const reasons = [...redFlagReasons(scorecard.answers, scorecard.sources, scorecard.legalText), ...scoreFloorReasons(scorecard.scores)]
  // 9.13.0: a death in its record lowers an employer of 100+ staff's scores instead of hiding it (SIZED).
  if (!isSized(scorecard.answers) && deathSentences(employerSummaries(key)).length > 0) reasons.push('death: tied to it in its record')
  return reasons
}

// Each employer's reasons, worked out when first asked for (2026-10-17, the server optimizer): the first search after a
// start asked for one employer and got the whole list built first, all ~7,600 scorecards (~700 MB of JSON) read and parsed
// in one go, 9-12 s with the event loop blocked. Now only the asked-for employers' are read, and the rest are filled in the
// background (warmRedFlags), a few at a time. Kept per scorecard generation, as the whole list was: a saved or cleared
// scorecard drops its employer's entry (scorecardsChangedSince), and everything is read again when the changes since are
// no longer all known, so no entry outlives the scorecard it was read from.
const NO_REASONS: readonly string[] = Object.freeze([])
let reasonsByKey = new Map<string, readonly string[]>()
let scorecardKeys: Set<string> | null = null
let keysAt = -1

/** Brings the kept entries up to the current scorecard generation; the employer keys with a scorecard. */
function syncToGeneration(): Set<string> {
  const now = scorecardGeneration()
  if (scorecardKeys && keysAt === now) return scorecardKeys
  const changed = scorecardKeys ? scorecardsChangedSince(keysAt) : null
  if (scorecardKeys && changed) {
    for (const key of changed) {
      reasonsByKey.delete(key)
      // A new scorecard's employer; a cleared one's stays listed and reads as none (getEmployerScorecard: null).
      scorecardKeys.add(key)
    }
  } else {
    reasonsByKey = new Map()
    scorecardKeys = new Set(listEmployerScorecardKeys())
  }
  keysAt = now
  return scorecardKeys
}

/** One employer key's reasons (none without a scorecard, as flagReasonsOf gives then too). */
function reasonsFor(key: string): readonly string[] {
  const keys = syncToGeneration()
  if (!keys.has(key)) return NO_REASONS
  let reasons = reasonsByKey.get(key)
  if (reasons === undefined) {
    const found = flagReasonsOf(key)
    reasons = found.length > 0 ? found : NO_REASONS
    reasonsByKey.set(key, reasons)
  }
  return reasons
}

function flaggedEmployers(): Map<string, string[]> {
  const flagged = new Map<string, string[]>()
  for (const key of [...syncToGeneration()]) {
    const reasons = reasonsFor(key)
    if (reasons.length > 0) flagged.set(key, reasons as string[])
  }
  return flagged
}

let warming = false

/**
 * Works out every employer's reasons in the background, 25 at a time with the event loop free between them, so searches
 * after a start find them ready (index.ts, after the start-up re-score). Entries a search asked for meanwhile are kept.
 */
export async function warmRedFlags(): Promise<number> {
  if (warming) return 0
  warming = true
  let read = 0
  try {
    const keys = [...syncToGeneration()]
    for (let start = 0; start < keys.length; start += 25) {
      for (const key of keys.slice(start, start + 25)) {
        syncToGeneration()
        if (!reasonsByKey.has(key)) read += 1
        reasonsFor(key)
      }
      await new Promise<void>((resolve) => setImmediate(resolve))
    }
  } finally {
    warming = false
  }
  return read
}

/**
 * Scorecards saved before 9.2.4 keep no legal text: each with a `serious` or `severe` legal answer gets its cited item's
 * first 2,000 characters from that answer's prompt (the employer's latest applied batch answer), once. Run at startup
 * (index.ts), before the stored scorecards are scored again; returns how many it filled.
 */
// The scorecards fillLegalTexts must look at (2026-10-17, the server optimizer): it read and parsed all ~7,600 (~700 MB of
// JSON, 9-12 s of every start) to find the few without their legal text (1 on 2026-10-17). An index holds the three
// fields its test reads, as json_type and json_extract give them, and this query keeps every scorecard the test could
// pass: a legal answer that isn't text, or is 'serious' or 'severe'; a cited item that is a number (JSON integer or real,
// as JSON.parse makes a number); and no kept legal text with that same number. The test itself still decides.
const LEGAL = {
  severityType: "json_type(scorecard_json, '$.answers.audit.legal_severity')",
  severity: "json_extract(scorecard_json, '$.answers.audit.legal_severity')",
  citedType: "json_type(scorecard_json, '$.answers.audit.legal_severity_source')",
  cited: "json_extract(scorecard_json, '$.answers.audit.legal_severity_source')",
  keptType: "json_type(scorecard_json, '$.legalText.n')",
  kept: "json_extract(scorecard_json, '$.legalText.n')",
}

function legalTextCandidates(): string[] {
  try {
    const db = getCacheDb()
    listEmployerScorecardKeys()   // its columns exist
    db.exec(`CREATE INDEX IF NOT EXISTS scraped_employer_cache_scorecard_legal ON scraped_employer_cache (employer_key, ${LEGAL.severityType},
      ${LEGAL.severity}, ${LEGAL.citedType}, ${LEGAL.cited}, ${LEGAL.keptType}, ${LEGAL.kept}) WHERE scorecard_json != ''`)
    return (db.prepare(`SELECT employer_key FROM scraped_employer_cache INDEXED BY scraped_employer_cache_scorecard_legal
      WHERE scorecard_json != '' AND NOT (${LEGAL.severityType} IS 'text' AND ${LEGAL.severity} NOT IN ('serious', 'severe'))
        AND ${LEGAL.citedType} IN ('integer', 'real') AND NOT (${LEGAL.keptType} IN ('integer', 'real') AND ${LEGAL.kept} = ${LEGAL.cited})`)
      .all() as Array<{ employer_key: string }>).map((row) => row.employer_key)
  } catch (error) {
    console.warn('[RedFlagHiding] Narrowing the legal-text check failed (reading every scorecard):', error)
    return listEmployerScorecardKeys()
  }
}

export async function fillLegalTexts(): Promise<number> {
  const latest = getCacheDb().prepare(`SELECT prompt FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND applied_at_ms > 0
    ORDER BY answered_at_ms DESC LIMIT 1`)
  let filled = 0
  let seen = 0
  for (const key of legalTextCandidates()) {
    if (++seen % 100 === 0) await new Promise<void>((resolve) => setImmediate(resolve))
    const scorecard = getEmployerScorecard(key)
    const audit = (scorecard?.answers as Record<string, Record<string, unknown> | undefined> | null | undefined)?.audit
    const cited = audit?.legal_severity_source
    if (!scorecard || !['serious', 'severe'].includes(String(audit?.legal_severity ?? '')) || typeof cited !== 'number' || scorecard.legalText?.n === cited) continue
    const legalText = legalTextOf(scorecard.answers, (latest.get(key) as { prompt?: string } | undefined)?.prompt ?? '')
    if (!legalText) continue
    saveEmployerScorecard(key, { ...scorecard, legalText }, { keep: true })   // no score changes: its versions stay
    filled += 1
  }
  if (filled > 0) console.log(`[RedFlagHiding] Kept the cited legal item's first 2,000 characters for ${filled} scorecard(s) (9.2.4).`)
  return filled
}

/** The hide rules applied to the employer's stored scorecard now, with no cache in between: what the hiding guardrail
 * (HidingGuardrail.ts) holds the served verdict (redFlagsOf, isRedFlagHidden) to. */
export function ruleHideReasons(employerKey: string): string[] {
  return flagReasonsOf(normalizeCompanyName(employerKey))
}

/** For tests: read the scorecards again at the next question (saving or clearing one does this by itself). */
export function forgetRedFlags(): void {
  reasonsByKey = new Map()
  scorecardKeys = null
  keysAt = -1
}

/** The red flags that hide this employer on the live site (by its name), or an empty list. */
export function redFlagsOf(employerName: unknown): string[] {
  const key = normalizeCompanyName(employerName)
  if (!key) return []
  const reasons = reasonsFor(key)
  const rubricHide = rubricHidingReasons(key, employerName)
  const own = reasons.length > 0 || rubricHide.length > 0 ? [...(reasons as string[]), ...rubricHide] : []
  if (own.length > 0) return own
  // Another spelling of a graded employer is shown with that employer's summaries and scores, so it is hidden with it (the owner,
  // 2026-12-10: "Jobs & employers should be hidden together"; "Roblox Corporation" stayed visible beside the hidden "Roblox").
  const graded = rubricSpellingKeyOf(String(employerName ?? ''))
  return graded ? redFlagsOf(graded) : own
}


// The rubric-era hiding (the owner, 2026-11-07), for employers graded by the rubric whether or not they have a medal-era scorecard:
//  - the grade's own hide flag (rubricGrading.md: overall under 50, or Impact 40 or below);
//  - Org Health under 50 ("hidden for misconduct, or scored higher if it is clean": a clean employer is re-graded, a flagged one stays hidden);
//  - summaries that discuss an extreme case (python/lean/extreme_terms.json: sexual abuse, murder, rape, extreme corporate misconduct), unless the
//    employer is exempt case by case (python/lean/hide_exemptions.json, with a reason).
// `npm run green` asserts all three through isRedFlagHidden.
const extremeCache = new Map<string, string | null>()
interface ExtremeSpec { pattern: RegExp; exempt: ReadonlySet<string> }
let extremeSpec: ExtremeSpec | null = null
let extremeSpecAt = 0
function extremeCaseSpec(): ExtremeSpec {
  // Re-read every minute: exemptions are added case by case while the server is up.
  if (extremeSpec && Date.now() - extremeSpecAt < 60_000) return extremeSpec
  if (extremeSpec) { extremeCache.clear(); extremeSpecAt = Date.now() }
  try {
    const dir = path.resolve(process.cwd(), '..', 'python', 'lean')
    const terms = JSON.parse(readFileSync(path.join(dir, 'extreme_terms.json'), 'utf8')) as { pattern: string }
    const ex = JSON.parse(readFileSync(path.join(dir, 'hide_exemptions.json'), 'utf8')) as { exempt?: Record<string, string> }
    extremeSpec = { pattern: new RegExp(terms.pattern, 'i'), exempt: new Set(Object.keys(ex.exempt ?? {}).map((k) => k.trim().toLowerCase())) }
  } catch {
    extremeSpec = { pattern: /$^/, exempt: new Set() }
  }
  extremeSpecAt = Date.now()
  return extremeSpec
}
function extremeCaseTerm(key: string): string | null {
  if (extremeCache.has(key)) return extremeCache.get(key) ?? null
  const spec = extremeCaseSpec()
  let found: string | null = null
  if (!spec.exempt.has(key)) {
    const text = employerSummaries(key).join(' ').split(/(?<=[.!?])\s+/).filter((x) => !x.slice(0, 90).includes('found no ')).join(' ')
    found = spec.pattern.exec(text)?.[0] ?? null
  }
  if (extremeCache.size > 50_000) extremeCache.clear()
  extremeCache.set(key, found)
  return found
}
function rubricHidingReasons(key: string, name: unknown): string[] {
  const grade = rubricGradeOf(name as string)
  if (!grade) return []
  const out: string[] = []
  if (grade.hide === 1) out.push('rubric: hidden by the grade (hide flag)')
  if (grade.org < 50) out.push(`rubric: Org Health ${grade.org} is under 50`)
  // The extreme terms are only a candidate now (2026-11-15, the owner: hiding is not sticky, a keyword is judged per sentence): the judged `hide` ones come through judgedHideReasons below (category extreme_case).
  const death = deathHideReason(key)
  if (death) out.push(death)
  out.push(...judgedHideReasons(key))
  return out
}

// A death tied to the employer in its summaries hides it (the owner's decision, 2026-10-04) unless it is a sized employer (100 or more staff: the owner's 9.13.0 decision,
// 2026-10-09: "a death named in its record lowers its scores instead"), or is exempt case by case (python/lean/hide_exemptions.json, with a reason). The scorecard path reads the same
// summaries (deathSentences); employers graded by the rubric had no such rule until 2026-11-11 (the owner: "guard against employers being shown when their summaries mention things that
// should get them hidden"; `npm run green`: "a death tied to the employer hides it"). The size comes from the summaries' own headcount (100+ employees, staff or workers).
const SIZED_BY_SUMMARY = /\b(\d{1,3}(?:,\d{3})+|\d{3,6})\s+(?:employees|staff|workers|team members|colleagues|nurses|teachers|physicians|doctors|caregivers)\b/gi
export function sizedBySummaries(summaries: ReadonlyArray<string | null | undefined>): boolean {
  const text = summaries.join(' ')
  for (const m of text.matchAll(SIZED_BY_SUMMARY)) if (Number(m[1].replace(/,/g, '')) >= 100) return true
  return /\b(?:thousands|hundreds) of (?:employees|staff|workers)\b/i.test(text)
}
const deathCache = new Map<string, string | null>()
function deathHideReason(key: string): string | null {
  if (deathCache.has(key)) return deathCache.get(key) ?? null
  let found: string | null = null
  if (!extremeCaseSpec().exempt.has(key)) {
    const summaries = employerSummaries(key)
    const sentences = deathSentences(summaries)
    if (sentences.length > 0 && !sizedBySummaries(summaries)) found = `a death is tied to it in its summaries: "${sentences[0].slice(0, 120)}"`
  }
  if (deathCache.size > 50_000) deathCache.clear()
  deathCache.set(key, found)
  return found
}

// Judged matches of python/lean/hide_terms.json (serious legal, severe regulatory, worker protection, physical safety, scam, harmful business): a reader judged each match, the
// `hide` ones are exported by python/lean/hide_judge.py to hide_judged.json ({hide: {employerKey: [{category, why}]}}) and hide the employer here.
let judgedHide: Map<string, Array<{ category: string; why: string }>> | null = null
let judgedHideAt = 0
function judgedHideReasons(key: string): string[] {
  if (!judgedHide || Date.now() - judgedHideAt > 60_000) {
    judgedHide = new Map()
    try {
      const doc = JSON.parse(readFileSync(path.resolve(process.cwd(), '..', 'python', 'lean', 'hide_judged.json'), 'utf8')) as { hide?: Record<string, Array<{ category: string; why: string }>> }
      for (const [k, v] of Object.entries(doc.hide ?? {})) judgedHide.set(k.trim().toLowerCase(), v)
    } catch { /* no judgements yet */ }
    judgedHideAt = Date.now()
  }
  if (extremeCaseSpec().exempt.has(key)) return []
  const judged = judgedHide.get(key.trim().toLowerCase()) ?? []
  if (judged.length === 0) return []
  // The owner's 9.13.0 decision (2026-10-09): an employer of 100 or more staff is hidden for what its business is (a scam, a harmful business), not for the record its size brings (legal,
  // regulatory, worker-protection and safety matters lower its scores instead).
  const sized = sizedBySummaries(employerSummaries(key))
  return judged.filter((r) => !sized || r.category === 'scam' || r.category === 'harmful_business' || r.category === 'extreme_case').map((r) => `summaries tie it to a hide-worthy matter (${r.category}): ${r.why.slice(0, 120)}`)
}

/** Whether search leaves this employer out here: it has red flags and this is the live site; or, in override mode
 * (npm run override, OverrideMode.ts), it has no scorecard on the current pipeline version. */
export function isRedFlagHidden(employerName: unknown): boolean {
  return (hidesRedFlagEmployers() && redFlagsOf(employerName).length > 0) || isHiddenByOverride(employerName)
}

/** Every flagged employer and why, for the report (`npm run redFlags`). */
export function listRedFlagEmployers(): Array<{ employer: string; reasons: string[] }> {
  return [...flaggedEmployers()].map(([employer, reasons]) => ({ employer, reasons })).sort((a, b) => a.employer.localeCompare(b.employer))
}
