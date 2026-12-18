// Builds ruleSuggestions500.html: 500+ deterministic Impact / Org Health scoring-rule suggestions as checkboxes,
// grouped in categories (check or uncheck a category, or everything), with a copy button for the chosen rules.
// Run from the repo root:  node scripts/buildRuleSuggestions500.mjs
// Every rule is "X scores at least Y" (FLOOR) or "X scores no more than Y unless Z" (CAP), or a METHOD rule.
// No rule uses an age window (the owner's standing rule: legal and enforcement matters count at any age).
import { writeFileSync } from 'node:fs'

const cats = []                    // { id, title, blurb, rules: [{id, kind, text}] }
function cat(id, title, blurb) { const c = { id, title, blurb, rules: [] }; cats.push(c); return c }
let n = 0
function add(c, kind, text) { n += 1; c.rules.push({ id: `${c.id}${String(c.rules.length + 1).padStart(2, '0')}`, kind, text }) }
const cap = (v, hi) => Math.min(v, hi)
const unl = (u) => (/^there is no exception/.test(u) ? ', and nothing lifts the cap' : `, unless ${u}`)

// ---------------------------------------------------------------- A. Impact floors by sector
const A = cat('A', 'Impact floors: proof of good work, by sector', 'A sector-specific proof sets a minimum Impact score, so the proof alone decides the rung.')
const sectors = [
  ['hospital or clinic', 68, 'a Leapfrog A grade or 4-5 CMS stars (or the national equivalent)', 'Joint Commission or DNV accreditation in good standing', 'a stated survival, readmission or infection-rate outcome from an audited or regulator source', 'a named Medicare, Medicaid or national-health-service contract of record'],
  ['school or college', 66, 'an Ofsted Outstanding or the state or national top-tier rating', 'a recognised regional or national accreditor in good standing', 'a graduation, progression or value-added outcome published in a government dataset', 'a named state or local education authority partnership of record'],
  ['charity or nonprofit', 64, '4 of 4 stars (or 90% or more) from Charity Navigator, CharityWatch A or an equivalent evaluator', 'Standards for Excellence or an equivalent sector accreditation', 'a stated count of people served that an audit or independent evaluator verified', 'a named government grant or contract programme of record'],
  ['water, grid or transit utility', 64, 'a regulator performance rating of satisfactory or better in its latest published review', 'ISO 55001 asset-management certification', 'published reliability or water-quality compliance figures from the regulator', 'a regulator-published compliance record with no uncorrected finding'],
  ['climate-solutions business', 76, 'a top-tier independent climate rating (CDP A list or validated science-based targets)', 'third-party carbon verification (Verra, Gold Standard or ISO 14064)', 'operating tonnes removed, MW built or MWh stored, verified by an independent body', 'a named public offtake agreement or grant award'],
  ['nonprofit newsroom', 64, 'a Pulitzer Prize or an equivalent journalism award', 'membership of an independent nonprofit-news network with audited financials', 'audited reach or readership figures', 'disclosed funders with named grants and a published editorial-independence policy'],
  ['library, museum or heritage body', 64, 'a national museum or library accreditation at its top tier', 'accreditation by a recognised museum or archives body', 'a stated visitor, lending or free-access count verified by a funder or auditor', 'a named public funding agreement of record'],
  ['housing or homelessness provider', 64, 'a top performance rating from the national housing regulator', 'CARF or an equivalent quality accreditation', 'a stated count of people housed with a retention rate that an evaluator verified', 'a named HUD, local authority or equivalent contract of record'],
  ['legal-aid or advocacy nonprofit', 64, 'a court, bar association or funder award for the work itself', 'recognition as an accredited legal-services provider', 'a stated count of clients served or cases won that an auditor or funder verified', 'a named public legal-aid contract of record'],
  ['food bank or relief agency', 64, 'a 4-star or equivalent rating from an independent charity evaluator', 'membership of a national network that audits its members', 'a stated count of meals, households or people reached that was verified by an audit', 'a named government commodity or relief programme of record'],
  ['mental-health or addiction provider', 68, 'a top state or national quality rating for treatment programmes', 'CARF or Joint Commission behavioural-health accreditation', 'a stated remission, retention or recovery outcome from a registry or independent study', 'a named public behavioural-health contract of record'],
  ['disability or elder-care provider', 68, 'a 4-5 star rating from the care regulator (CMS, CQC Outstanding or the equivalent)', 'an accreditation specific to the care setting', 'a stated resident outcome or inspection result published by the regulator', 'a named public care contract of record'],
  ['child-welfare or childcare provider', 66, 'a top inspection rating from the child-welfare or childcare regulator', 'accreditation by a recognised child-welfare or early-years body', 'a stated count of children placed, reunified or protected that an evaluator verified', 'a named public child-welfare contract of record'],
  ['conservation or animal-welfare body', 64, 'a top rating from an independent charity evaluator or a recognised sanctuary accreditor', 'accreditation by a recognised conservation or sanctuary standard', 'hectares protected or animals rehomed, verified by an independent audit', 'a named government or multilateral conservation agreement of record'],
]
const proofs = [
  [6, 'a top independent rating', (s) => s[2], 'the rating has been withdrawn or suspended'],
  [10, 'an independent evaluation or randomised trial of its core programme', () => 'an independent evaluation or randomised trial of its core programme that found a positive effect', 'a later independent evaluation found no effect'],
  [8, 'a verified scale figure', (s) => s[4], 'the figure is stated only by the employer (the gain then halves)'],
  [4, 'a recognised accreditation', (s) => s[3], 'the accreditation has been revoked or placed on probation'],
  [4, 'a named public partner of record', (s) => s[5], 'the contract or agreement has ended because of a finding against the employer'],
  [7, 'peer-reviewed publication of its outcomes', () => 'peer-reviewed publication of its own programme outcomes', 'the publication was retracted or corrected on the key result'],
]
for (const s of sectors) for (const [delta, , phrase, unless] of proofs) add(A, 'floor', `A ${s[0]} with ${phrase(s)} scores Impact at least ${cap(s[1] + delta, 90)}, unless ${unless}.`)

// ---------------------------------------------------------------- B. Impact floors from certifications (ordinary businesses)
const B = cat('B', 'Impact floors: certifications and recognition for ordinary businesses', 'A checkable third-party credential lifts an ordinary (55) business a fixed amount.')
const certs = [
  ['B Corp certification', 60, 'its certification has lapsed or been revoked'], ['Fair Trade certification of its core product line', 60, 'the certified lines are under a third of revenue'],
  ['Rainforest Alliance certification of its core supply chain', 59, 'a deforestation finding is on record'], ['FSC chain-of-custody certification of its core products', 58, 'a finding of illegal sourcing is on record'],
  ['MSC certification of its core seafood lines', 58, 'a finding of illegal fishing is on record'], ['USDA Organic or an equivalent certification of its core lines', 57, 'a labelling violation is on record'],
  ['validated science-based emissions targets with a verified inventory', 58, 'a greenwashing finding is on record'], ['a CDP score of A or A-', 59, 'a greenwashing finding is on record'],
  ['ISO 14001 certification with third-party-verified emissions figures', 57, 'an environmental-harm finding is on record'], ['ISO 45001 certification plus a published injury rate below its industry average', 57, 'a safety finding for the workplace as a whole is on record'],
  ['Cradle to Cradle certification of its core product', 58, 'the certification covers less than a third of products'], ['Leaping Bunny or an equivalent cruelty-free certification of all products', 57, 'an animal-testing finding is on record'],
  ['GOTS or an equivalent textile certification of its core lines', 57, 'a forced-labour finding is on record'], ['LEED or an equivalent green-building certification of most of its premises', 56, 'the employer is a property developer building mainly fossil-heated stock'],
  ['membership of 1% for the Planet with verified contributions', 57, 'contributions are not verified'], ['Climate Neutral certification with a published verification report', 57, 'the offsets are not independently verified'],
  ['a published, independently assured sustainability report (GRI or equivalent)', 57, 'the assurance covers less than the key impact claims'], ['an independently verified living-wage employer accreditation', 56, 'a wage-and-hour finding is on record'],
  ['a verified disability-employer accreditation with named outcomes', 56, 'the outcomes are employer-stated only'], ['a public benefit corporation charter with a published annual benefit report', 57, 'the report has no figures'],
  ['an independently audited human-rights due-diligence report covering its supply chain', 58, 'the audit found a major unremedied violation'], ['ENERGY STAR or an equivalent efficiency recognition for its core products', 56, 'the recognition covers a minor product line'],
  ['a verified take-back or refurbishment programme covering its core products', 57, 'the programme is a pledge with no volumes'], ['participation in a regulator-run safety or quality excellence programme (for example OSHA VPP)', 57, 'a willful or repeat violation is on record'],
]
for (const [what, v, unless] of certs) add(B, 'floor', `An ordinary-sector employer (not in a hide category) with ${what} scores Impact at least ${v}, unless ${unless}.`)

// ---------------------------------------------------------------- C. Impact caps from found harm
const C = cat('C', 'Impact caps: harm found by a regulator, court or the employer itself', 'A found harm limits Impact at a fixed value, with a named exception that follows the evidence.')
const harms = [
  ['a found environmental spill or emissions breach', 58, 50, 'the breach was remediated and the regulator closed the matter'],
  ['a found pattern of pollution-permit violations', 52, 46, 'the violations stopped and the regulator confirmed compliance'],
  ['a product recall that names injury, illness or death', 58, 50, 'the recall was completed and the regulator closed it'],
  ['an FDA or equivalent warning letter on product safety', 58, 52, 'the warning letter was closed out by the regulator'],
  ['a found harm to patients (for example a CMS immediate-jeopardy finding)', 58, 48, 'the finding was lifted after a verified plan of correction'],
  ['a found safeguarding failure at a school or care setting', 56, 46, 'the regulator reinspected and lifted the finding'],
  ['found misuse or diversion of charitable funds', 50, 40, 'the funds were restored and the regulator closed the inquiry'],
  ['a found misleading health or safety claim', 55, 48, 'the claim was withdrawn and the regulator closed the matter'],
  ['a found misuse of user data for a purpose users were not told of', 56, 50, 'the practice stopped and the regulator closed the matter'],
  ['a found deceptive marketing practice aimed at consumers', 55, 48, 'refunds were paid and the regulator closed the matter'],
  ['a found child-safety failure in a product aimed at children', 52, 44, 'the product was fixed and the regulator closed the matter'],
  ['a found failure to protect residents in a care home', 56, 46, 'the regulator lifted the finding after reinspection'],
  ['a found pattern of billing for care that was not provided', 52, 44, 'the matter was settled with a corporate integrity agreement being met'],
  ['a found denial of covered care by a health plan', 52, 46, 'the denials were reversed and the regulator closed the matter'],
  ['a found unsafe-medicine or contaminated-product incident', 52, 44, 'the cause was corrected and the regulator closed the matter'],
  ['a found failure to inspect or maintain safety-critical infrastructure', 56, 48, 'the work was completed and certified by the regulator'],
  ['a found toxic-exposure incident affecting the public', 52, 44, 'the exposure ended and the regulator closed the matter'],
  ['a found waste-dumping or illegal disposal violation', 54, 46, 'the site was cleaned and the regulator closed the matter'],
  ['a found misrepresentation of the employer\'s own impact figures', 55, 48, 'the figures were corrected and republished'],
  ['a found discriminatory service practice toward the people it serves', 56, 48, 'the practice ended and the regulator closed the matter'],
  ['a found failure to report abuse or neglect it knew of', 50, 42, 'the report was made and the regulator closed the matter'],
  ['a found restraint or seclusion violation against clients', 52, 44, 'the practice ended and the regulator closed the matter'],
  ['a found violation of fair-lending or fair-housing law against the people it serves', 55, 48, 'the remedy was completed and the regulator closed the matter'],
  ['a found failure to provide the services it was paid to deliver', 52, 44, 'the funds were repaid and the funder closed the matter'],
  ['a found falsification of outcome data', 48, 40, 'the data were restated by an independent party'],
  ['a found breach of a child-labour or forced-labour standard in its own operations', 50, 42, 'the practice ended and an independent audit confirmed it'],
  ['a found unsafe-product injury case settled by the employer', 58, 52, 'the product was withdrawn or corrected'],
  ['a found price gouging of an essential good during an emergency', 55, 48, 'refunds were paid and the regulator closed the matter'],
  ['a found falsification of safety or emissions test results', 48, 40, 'the test results were redone by an independent lab'],
  ['a found advertising-authority ruling that an impact claim is misleading', 55, 48, 'the advertisement was withdrawn and the claim corrected'],
]
for (const [h, single, repeat, unless] of harms) {
  add(C, 'cap', `An employer with ${h} scores Impact no more than ${single}, unless ${unless}.`)
  add(C, 'cap', `An employer with two or more separate findings of the same kind as ${h} scores Impact no more than ${repeat}, unless every one of them was remedied and closed by the regulator.`)
}

// ---------------------------------------------------------------- D. Impact caps from thin evidence
const D = cat('D', 'Impact caps: claims without proof', 'An impact claim with no checkable figure or programme cannot score above the ordinary rung.')
const thin = [
  ['rests only on pledges, targets or plans with no stated results', 55, 'a stated figure with a source number exists'],
  ['rests only on adjectives (caring, innovative, world-class) with no figure or programme', 52, 'a named programme with a stated result exists'],
  ['rests only on figures that the employer states about itself and nothing independent supports', 66, 'one figure is verified by an audit or regulator'],
  ['rests only on a third-party estimate site (for example a revenue or headcount aggregator)', 55, 'the estimate is confirmed by a primary filing'],
  ['rests only on a marketing page or press release', 58, 'an independent source repeats the figure'],
  ['rests only on a single anecdote or case study', 60, 'a count or rate across cases is stated'],
  ['claims impact in an area the employer\'s own filings show is under a tenth of its spending', 58, 'the filing shows the share rising to a tenth or more'],
  ['claims an environmental benefit with no baseline or measurement method stated', 56, 'a baseline and a method are published'],
  ['claims a social benefit measured only by outputs (events held, leaflets given) and no outcome', 62, 'an outcome measure is stated'],
  ['has a foundation, charity day or donation programme but no stated results', 55, 'the donations are a verified share of revenue of one percent or more'],
  ['reports impact only for a pilot or a single site, with no wider result', 64, 'a second site or a scaled result is stated'],
  ['shows a mission statement but no evidence the core product or service delivers it', 55, 'the core product has independent evidence of benefit'],
  ['is a large platform that says it empowers others but states no outcome for them', 52, 'a measured outcome for users is published'],
  ['has an impact figure whose source page cannot be found or no longer says it', 55, 'the figure is confirmed by another stored source'],
  ['shows impact figures that conflict with each other across its own pages', 58, 'the employer states which figure is current and why'],
  ['has an award that is paid-for or self-nominated rather than independently judged', 58, 'the award body is independent and has public criteria'],
]
for (const [what, v, unless] of thin) add(D, 'cap', `An employer whose Impact case ${what} scores Impact no more than ${v}, unless ${unless}.`)

// ---------------------------------------------------------------- E. Impact caps for hide-category businesses
const E = cat('E', 'Impact caps: hide-category products', 'A harmful core product sets a ceiling that other programmes cannot lift.')
const hides = [
  ['fossil-fuel extraction or refining', 'a verified majority of revenue now comes from a clean-energy business'], ['a pipeline or fossil terminal operator', 'a verified majority of throughput is renewable fuels or hydrogen'],
  ['a coal-fired power generator', 'a verified retirement date for the coal units is set in a regulator filing'], ['a weapons or munitions maker', 'the employer\'s weapons revenue is under a tenth of the total'],
  ['a military-systems contractor', 'defence revenue is under a tenth of the total'], ['a mass-surveillance or spyware vendor', 'the product is limited to consented enterprise security use, verified by an audit'],
  ['a casino or gambling operator', 'gambling is under a tenth of revenue'], ['a payday, title or other high-cost lender', 'the employer is a community-development lender with capped rates'],
  ['a crypto exchange or trading venue', 'the employer is an infrastructure or custody provider with no trading business'], ['a tobacco or vaping manufacturer', 'tobacco and vaping are under a tenth of revenue'],
  ['a private prison or detention operator', 'the contracts are for rehabilitation or reentry services only'], ['a predatory for-profit education provider with a regulator finding against it', 'the finding was lifted and outcomes are verified'],
  ['a thermal-coal or tar-sands miner', 'a verified exit from the business is under way'], ['a firearms retailer or distributor', 'firearms are under a tenth of revenue'],
  ['a gambling-software or betting-data supplier', 'gambling clients are under a tenth of revenue'], ['an alcohol producer with a found marketing-to-minors violation', 'the violation was remedied and closed'],
  ['a business whose core product is a found scam or ghost listing', 'there is no exception: the cap stands'],
]
for (const [h, unless] of hides) {
  add(E, 'cap', `${h[0].toUpperCase()}${h.slice(1)} at scale (500 or more staff or several sites) scores Impact no more than 25${unl(unless)}.`)
  add(E, 'cap', `${h[0].toUpperCase()}${h.slice(1)} at small scale scores Impact no more than 40${unl(unless)}.`)
}

// ---------------------------------------------------------------- F. Cross-score consistency
const F = cat('F', 'Cross-score consistency between Impact, Org Health and the overall', 'Scores that contradict each other are pulled together by a fixed step.')
for (const [o, i] of [[25, 55], [30, 60], [35, 66], [45, 74], [50, 80], [55, 86]]) add(F, 'cap', `An employer with Org under ${o} scores Impact no more than ${i}, unless it is on the owner's exceptional list with no cappedBecause note.`)
for (const [i, o] of [[80, 40], [85, 45], [90, 50], [95, 55]]) add(F, 'cap', `Impact of ${i} or more requires Org of ${o} or more; otherwise Impact is set to ${i - 1}.`)
for (const [o, ov] of [[30, 55], [40, 62], [50, 70], [60, 78]]) add(F, 'cap', `An employer with Org under ${o} has an overall of at most ${ov}, whatever its Impact, unless the exceptional-work floor applies.`)
for (const [lab, ov] of [['a grave finding', 55], ['a criminal conviction of the employer', 50], ['a deferred-prosecution agreement', 55], ['a found death of a non-staff person', 55], ['a found systemic harm', 55]]) add(F, 'cap', `An employer with ${lab} has an overall of at most ${ov}, whatever its Impact and QoL, unless the matter was overturned.`)
add(F, 'floor', 'An employer with Impact of 80 or more and no found matter in Org scores overall at least its Impact minus 5.')
add(F, 'floor', 'An employer on the exceptional list with no cappedBecause note never scores overall below its listed minimum, even after a re-balance.')
add(F, 'cap', 'An employer in a hide category has an overall of at most 49 so that the hide rule always fires, unless the category is cleared by the hide judge.')
add(F, 'cap', 'An employer whose summaries state no evidence at all is graded at the baselines and never above 61 overall.')
add(F, 'floor', 'An employer with a verified Impact of 90 or more and an Org of at least 60 scores overall at least 90.')
add(F, 'cap', 'Impact, QoL and Org never differ by more than 59 points between any two of them unless the employer is on the exceptional list.')
add(F, 'cap', 'An employer whose three scores are all within 3 points of each other and none rests on a stated fact is flagged for a facts re-check before it can be published.')

// ---------------------------------------------------------------- G. Org floors: single governance proofs
const G = cat('G', 'Org Health floors: single proofs of good governance', 'One checkable governance fact sets a minimum Org score when no found matter contradicts it.')
const govs = [
  ['published audited financials with an unqualified opinion', 66], ['an independent audit committee named in its filings', 64], ['B Corp certification', 66], ['employee ownership of a majority of shares (ESOP or co-op)', 68],
  ['a member-owned co-operative structure with published governance rules', 66], ['ISO 37001 anti-bribery certification', 64], ['ISO 27001 certification with a named scope covering the whole organisation', 62], ['a SOC 2 Type II report with no exceptions', 62],
  ['an independently assured sustainability or governance report', 63], ['an independent whistleblower hotline operated by a third party', 62], ['a board with a majority of independent directors', 64], ['a separate non-executive chair and CEO', 62],
  ['a published executive-pay ratio and pay policy', 61], ['a published tax-transparency report', 61], ['an investment-grade credit rating from a major agency', 64], ['a clean regulator inspection rating at its top tier', 66],
  ['a 4 of 4 star rating from a charity evaluator for accountability and transparency', 68], ['a clean annual return to the charity or company registrar for every year on file', 62], ['a clean state or national auditor report on its use of public funds', 66], ['an independent ombudsman or complaints-panel process with published outcomes', 62],
  ['published conflict-of-interest and related-party-transaction policies with disclosures', 61], ['a public statement of beneficial ownership', 61], ['membership of a professional body that audits its members\' conduct', 60], ['an external quality-management certification (ISO 9001) for the whole organisation', 60],
  ['a published modern-slavery or human-rights statement signed by the board', 60], ['participation in a regulator-run voluntary compliance programme with published results', 62], ['an independent ethics or compliance monitor with published reports', 64], ['an accreditation of its governance by a recognised sector body', 63],
  ['a published annual impact or integrity report with figures and a named auditor', 64], ['a clean external review of its safeguarding or data-protection practice, published', 62], ['clean annual regulator filings for every year since it was founded', 62], ['a published and independently audited supplier code of conduct', 61],
  ['a long-standing public listing with audited accounts and no restatement', 64], ['independent oversight of its algorithms or data use with published findings', 61], ['a government or regulator licence in good standing with annual compliance reports', 62], ['a published policy that staff may report concerns to the regulator directly', 60],
  ['elected member or worker representation on its board', 64], ['a public register of lobbying and political spending with no omissions', 61], ['a financial-statement audit by an auditor that is not also a major consultant to the employer', 62], ['a community or beneficiary advisory board with published minutes', 60],
]
for (const [what, v] of govs) add(G, 'floor', `An employer with ${what} and no regulator-found matter scores Org at least ${v}.`)

// ---------------------------------------------------------------- H. Org floors: combinations
const H = cat('H', 'Org Health floors: two independent proofs together', 'Two different proofs of good governance raise the floor above either one alone.')
const strong = ['audited financials with an unqualified opinion', 'a majority-independent board', 'B Corp certification', 'employee or member ownership', 'ISO 37001 anti-bribery certification', 'an independent whistleblower hotline', 'an investment-grade credit rating', 'a top-tier regulator inspection rating', 'an independently assured governance or sustainability report', 'a 4 of 4 star charity-evaluator accountability rating']
for (let a = 0; a < strong.length; a += 1) for (let b = a + 1; b < strong.length; b += 1) add(H, 'floor', `An employer with both ${strong[a]} and ${strong[b]}, and no regulator-found matter, scores Org at least ${68 + ((a + b) % 5)}.`)

// ---------------------------------------------------------------- I. Org floors by employer type
const I = cat('I', 'Org Health floors: clean records by employer type', 'A clean record in the checks that apply to the type of employer sets a minimum.')
const types = [
  ['public body or ministry', 'an unqualified audit by the national or state auditor for the latest year on file', 66], ['school or college', 'an unqualified financial audit and a top-tier or satisfactory inspection', 66], ['hospital', 'accreditation in good standing and no open regulator finding', 66],
  ['nursing or care home', 'a 4-5 star or Good-or-better regulator rating and no open enforcement', 64], ['charity', 'a clean registrar record and an independent audit', 66], ['credit union or co-operative bank', 'a clean regulator exam and published member-governance rules', 66],
  ['listed company', 'no restatement, no late filing and an unqualified audit', 66], ['private company filing accounts', 'filed audited accounts for every year on file with no qualified opinion', 62], ['utility', 'no uncorrected regulator compliance finding in its rate or safety reviews', 64],
  ['transit agency', 'a clean national audit and no open safety-regulator order', 64], ['university', 'an unqualified audit and accreditation in good standing', 66], ['nonprofit hospital system', 'a clean charity-care audit and tax-exempt status in good standing', 66],
  ['housing association', 'a top governance and viability rating from the regulator', 68], ['insurer', 'a clean solvency review and no open market-conduct order', 64], ['bank', 'a clean examination rating and no open consent order', 64],
  ['staffing agency', 'no wage-and-hour finding and a clean licensing record', 60], ['construction firm', 'a clean safety-record and licensing history with no debarment', 60], ['software or technology firm', 'a clean security audit and no regulator privacy finding', 62],
  ['manufacturer', 'no regulator-found safety, environmental or labour matter', 63], ['retailer', 'no regulator-found consumer, labour or safety matter', 62], ['airline or carrier', 'no open safety-regulator order and an unqualified audit', 62],
  ['media organisation', 'a published ownership and funding statement and no regulator ruling against it', 62], ['consultancy or professional-services firm', 'no regulator discipline and independent audit of its quality systems', 62], ['pharmaceutical or biotech firm', 'no open regulator order and clean inspection reports', 62], ['food producer', 'a clean inspection and recall record with no open order', 62],
]
for (const [t, rec, v] of types) add(I, 'floor', `A ${t} with ${rec} scores Org at least ${v}.`)

// ---------------------------------------------------------------- J. Org caps by finding type
const J = cat('J', 'Org Health caps: a single found matter, by type', 'Each kind of found matter sets its own ceiling, with the one exception that matters.')
const finds = [
  ['a criminal conviction or guilty plea of the employer itself', 35, 'the conviction was set aside on appeal'], ['a deferred-prosecution or non-prosecution agreement', 40, 'the agreement ended with the charges dismissed and no further finding'],
  ['a qualified or adverse audit opinion', 45, 'the next audit is unqualified and the cause is closed'], ['a going-concern doubt in the audit report', 48, 'a rescue, sale or refinancing has closed since'],
  ['insolvency, administration or Chapter 11', 45, 'a confirmed plan or sale has closed'], ['an SEC or equivalent securities-regulator enforcement settlement', 52, 'the order was vacated'],
  ['a False Claims Act or equivalent government-fraud settlement of $10 million or more', 48, 'the settlement had a finding that the employer was not at fault'], ['a regulator fine of $1 million or more', 54, 'the fine was cancelled on appeal'],
  ['an active consent order with a federal or state regulator', 50, 'the order has terminated'], ['an FTC or CFPB order against the employer', 50, 'the order has terminated'],
  ['a found antitrust or price-fixing violation', 45, 'the finding was overturned'], ['a found bribery or corruption violation (FCPA or equivalent)', 40, 'the finding was overturned'],
  ['a sanctions, export-control or anti-money-laundering penalty', 45, 'the penalty was reversed'], ['a found tax-evasion or tax-fraud finding', 42, 'the finding was overturned'],
  ['an accounting restatement for misstatement', 48, 'the restatement was a non-material reclassification confirmed by the auditor'], ['a stock-exchange delisting for a compliance failure', 45, 'the listing was restored'],
  ['a whistleblower-retaliation finding', 50, 'the matter was settled with a published remedy and the regulator closed it'], ['an EEOC or equivalent discrimination finding', 50, 'the matter was settled with a published remedy and the regulator closed it'],
  ['a wage-theft finding by a labour regulator', 52, 'back wages were paid in full and the regulator closed the matter'], ['a found child-labour or forced-labour violation', 40, 'an independent audit confirmed the practice ended'],
  ['a found willful or repeat workplace-safety violation', 52, 'the citations were abated and closed'], ['an EPA or equivalent environmental enforcement finding', 52, 'the order was completed and closed'],
  ['a healthcare billing-fraud finding', 42, 'the finding was overturned'], ['a loss of a professional or operating licence', 40, 'the licence was restored'],
  ['an accreditation revoked by its accreditor', 48, 'the accreditation was restored'], ['debarment from public contracting', 42, 'the debarment ended'],
  ['a conviction of a senior leader for conduct at the employer', 45, 'the conviction was in a personal capacity unrelated to the employer'], ['a leader named in found misconduct', 50, 'the leader has left and the board published an independent review'],
  ['embezzlement or theft by an officer', 45, 'the loss was fully recovered and the officer removed'], ['a charity-regulator statutory inquiry that made findings', 48, 'the findings were closed with no further action'],
  ['a regulator closure order for a school, care home or clinic', 40, 'the order was lifted'], ['a found failure to report abuse', 42, 'the report was made and the regulator closed the matter'],
  ['a found abuse of a non-staff person tied to the employer', 30, 'the cause was remedied and the regulator closed the matter'], ['a found death of a non-staff person tied to the employer', 30, 'the cause was remedied and the regulator closed the matter'],
  ['a found systemic harm by a court or regulator', 35, 'the finding was overturned'], ['a found ghost listing, scam or claims that do not match what it does', 20, 'there is no exception: the cap stands'],
  ['a found data-protection violation with a regulator fine', 55, 'the regulator closed the matter after remediation'], ['a found fraud or deceptive practice', 45, 'the finding was overturned'],
  ['a found conflict-of-interest violation by the employer\'s board', 52, 'the board member left and the regulator closed the matter'], ['a found misuse of public funds', 42, 'the funds were repaid and the auditor closed the matter'],
  ['a found falsification of records submitted to a regulator', 40, 'the records were corrected and the regulator closed the matter'], ['a found obstruction of a regulator or court', 42, 'the finding was overturned'],
  ['a found breach of a court order', 48, 'the breach was purged and the court closed the matter'], ['a found failure to maintain required insurance or bonding', 54, 'cover was restored'],
]
for (const [what, v, unless] of finds) add(J, 'cap', `An employer with ${what} scores Org no more than ${v}${unl(unless)}.`)

// ---------------------------------------------------------------- K. Accumulation and repetition
const K = cat('K', 'Org Health caps: accumulation and repetition of found matters', 'More findings, or the same one twice, lower the ceiling by a fixed step.')
for (const [cnt, v] of [[2, 56], [3, 50], [4, 44], [5, 38]]) {
  add(K, 'cap', `An employer with ${cnt} or more settled or regulator-found matters of different kinds scores Org no more than ${v}, unless they all arise from one case.`)
  add(K, 'cap', `An employer with ${cnt} or more settled or regulator-found matters of the same kind scores Org no more than ${v - 4}, unless every one was closed by the regulator after remediation.`)
}
for (const [amt, v] of [['$1 million', 56], ['$10 million', 50], ['$100 million', 44], ['$1 billion', 38]]) {
  add(K, 'cap', `An employer whose found fines and settlements total ${amt} or more scores Org no more than ${v}, unless the total was spread over more than ten separate matters in a business of 100,000 or more staff.`)
  add(K, 'cap', `An employer whose found fines and settlements total ${amt} or more and include admitted wrongdoing scores Org no more than ${v - 6}, unless the admission was reversed.`)
}
for (const [what, v] of [['the same regulator finds the same violation twice', 48], ['two different regulators find violations about the same conduct', 46], ['a regulator finds a violation of an order it already issued against the employer', 42], ['a settled matter is followed by a new finding of the same kind', 46], ['a matter that was closed with a corrective plan is found again', 46], ['a monitor or compliance officer reports a repeat failure', 48]]) add(K, 'cap', `An employer where ${what} scores Org no more than ${v}, unless the second finding concerns a different site that the employer did not control at the time.`)
for (const t of ['Attribution rule: a found matter involving a subsidiary the employer wholly owns counts against the employer exactly as its own matter would.', 'Attribution rule: a found matter involving a franchisee or loose affiliate has no effect unless the sources say the employer controlled the conduct.', 'Attribution rule: a found matter involving a former owner before the acquisition has no effect unless the conduct continued after the acquisition.']) add(K, 'method', t)

// ---------------------------------------------------------------- L. Leadership and ownership
const L = cat('L', 'Org Health caps: leadership, ownership and board failures', 'Failures at the top set a ceiling until the board acts in a checkable way.')
const lead = [
  ['a CEO or chair is under a regulator order barring them from office', 38, 'the order has ended'], ['a CEO or chair was removed after a found misconduct finding', 52, 'the board published an independent review and the successor is in place'],
  ['more than half the board resigned in one quarter citing governance concerns', 48, 'the resignations were for a merger or planned succession'], ['the auditor resigned citing a disagreement or lack of information', 42, 'a successor auditor issued an unqualified opinion'],
  ['the chief financial officer was found to have falsified accounts', 38, 'the figures were restated and audited'], ['a controlling owner is under a sanctions designation', 30, 'the designation was lifted or ownership was divested and verified'],
  ['the employer has no independent director and a regulator has criticised its governance', 54, 'a majority-independent board was appointed'], ['the same person is CEO, chair and controlling shareholder and a regulator has found a governance failure', 50, 'the roles were separated'],
  ['related-party transactions above 10 percent of revenue are undisclosed or found improper', 46, 'the transactions were disclosed and approved by independent directors'], ['a regulator found executive pay or loans improper', 50, 'the amounts were repaid'],
  ['a founder or owner is convicted of a crime that touches the business', 42, 'the conviction was set aside'], ['a leader was found to have retaliated against staff who reported concerns', 48, 'the leader left and the retaliation was remedied'],
  ['the employer was found to have misled its regulator about its ownership', 40, 'ownership was corrected and the regulator closed the matter'], ['a trustee or director of a charity was disqualified', 48, 'the person left and the regulator closed the matter'],
  ['the employer has been placed under a regulator-appointed administrator or manager', 40, 'the appointment has ended'], ['a controlling shareholder was found to have abused minority investors', 46, 'the finding was overturned'],
  ['the employer\'s board minutes or filings show a known unresolved legal risk the auditor flagged as significant', 54, 'the matter was resolved'], ['a regulator removed or suspended a senior manager for a compliance failure', 52, 'the person was reinstated by the regulator'],
  ['the employer failed to hold a required annual meeting or file required returns', 54, 'the filings were made and accepted'], ['the employer was struck off or restored to a register after a compliance failure', 48, 'the restoration included a clean regulator review'],
  ['an investigation into the employer by a legislature or a public inquiry made adverse findings', 50, 'the findings were rejected by a court'], ['the employer is founder-led, discloses no succession plan or key-person risk and has a going-concern doubt', 52, 'the doubt was lifted'],
]
for (const [what, v, unless] of lead) add(L, 'cap', `An employer where ${what} scores Org no more than ${v}, unless ${unless}.`)

// ---------------------------------------------------------------- M. Financial reporting and distress
const M = cat('M', 'Org Health caps and floors: financial reporting and distress', 'Reporting quality and distress signals set fixed limits.')
const fin = [
  ['has not filed accounts that were legally due', 'cap', 52, 'the accounts were filed and accepted'], ['files only abbreviated accounts although it is above the size threshold for full accounts', 'cap', 56, 'the registrar accepted the filing as compliant'],
  ['has missed payroll or been found to withhold wages because of cash shortage', 'cap', 40, 'the wages were paid and a regulator closed the matter'], ['has a lender default or covenant breach disclosed in its latest filings', 'cap', 52, 'the lender waived or the facility was refinanced'],
  ['has had its credit rating cut to junk by a major agency', 'cap', 56, 'the rating was restored to investment grade'], ['has negative equity and no stated plan to restore it', 'cap', 56, 'a capital injection is confirmed in a filing'],
  ['has a pension deficit the regulator has flagged as a risk to members', 'cap', 54, 'a regulator-approved recovery plan is in place'], ['has failed a bank or insurer solvency test', 'cap', 40, 'a regulator-approved recapitalisation is complete'],
  ['is a charity whose expenses exceeded income for more than a year and whose reserves are under three months', 'cap', 56, 'a funded recovery plan is published'], ['restated its accounts for an error in two or more years', 'cap', 46, 'the auditor confirmed the controls were fixed'],
  ['has published audited accounts with an unqualified opinion for every year on file and positive equity', 'floor', 66, 'a regulator-found matter exists'], ['is profitable in every year on file and has audited accounts', 'floor', 64, 'a regulator-found matter exists'],
  ['has published a clear annual report with named auditors and a board list', 'floor', 60, 'a regulator-found matter exists'], ['has an investment-grade rating and published audited accounts', 'floor', 68, 'a regulator-found matter exists'],
  ['is a charity with reserves of three to twelve months and an unqualified audit', 'floor', 64, 'a regulator-found matter exists'], ['is a public body with a balanced budget and an unqualified audit', 'floor', 64, 'a regulator-found matter exists'],
  ['has a clean going-concern statement and no covenant breach', 'floor', 60, 'a regulator-found matter exists'], ['has no overdue filing with any registrar on record', 'floor', 60, 'a regulator-found matter exists'],
  ['is an employee-owned or member-owned firm with published audited accounts', 'floor', 68, 'a regulator-found matter exists'], ['reports its financial statements to members or the public annually with an independent audit', 'floor', 62, 'a regulator-found matter exists'],
]
for (const [what, kind, v, unless] of fin) add(M, kind, kind === 'cap' ? `An employer that ${what} scores Org no more than ${v}, unless ${unless}.` : `An employer that ${what} scores Org at least ${v}, unless ${unless}.`)

// ---------------------------------------------------------------- N. Data, privacy and security
const N = cat('N', 'Org Health caps: data, privacy and security matters', 'Breaches are graded by size, by whether a regulator acted, and by what the employer did.')
for (const [rec, label] of [['10,000', 'at least 10,000 people'], ['100,000', 'at least 100,000 people'], ['1 million', 'at least 1 million people'], ['10 million', 'at least 10 million people']]) {
  const base = { '10,000': 58, '100,000': 54, '1 million': 50, '10 million': 46 }[rec]
  add(N, 'cap', `An employer with a breach affecting ${label} and a regulator finding of negligence scores Org no more than ${base - 4}, unless the regulator closed the matter after remediation.`)
  add(N, 'cap', `An employer with a breach affecting ${label} and a regulator fine scores Org no more than ${base - 2}, unless the fine was cancelled.`)
  add(N, 'cap', `An employer with a breach affecting ${label} that it failed to notify within the legal deadline scores Org no more than ${base - 6}, unless the regulator found the delay justified.`)
  add(N, 'cap', `An employer with a breach affecting ${label} with no negligence found and prompt notification scores Org no more than ${base + 8}, unless a second breach is on record.`)
}
for (const [what, v, unless] of [['a regulator found it sold or shared personal data without a lawful basis', 48, 'the practice stopped and the regulator closed the matter'], ['a regulator found it failed to honour deletion or access requests', 54, 'the backlog was cleared and verified'], ['a regulator found it collected children\'s data unlawfully', 44, 'the data were deleted and verified'], ['a regulator found its security controls inadequate before any breach', 54, 'the controls were fixed and verified'], ['ransomware or an extortion group claimed an attack and the employer confirmed a breach', 60, 'the matter was a claim only and the employer found no data taken'], ['its biometric or health data practices were found unlawful', 46, 'the practice ended and the regulator closed the matter'], ['it lost a third-party security certification after a failed audit', 56, 'the certification was regained'], ['a breach occurred inside the scope of its SOC 2 or ISO 27001 certification', 58, 'the regulator found no failure of the certified controls']]) add(N, 'cap', `An employer where ${what} scores Org no more than ${v}, unless ${unless}.`)

// ---------------------------------------------------------------- O. Stacking and arithmetic
const O = cat('O', 'Org Health: stacking, counting and arithmetic', 'Rules that stop findings being counted twice or without limit.')
const arith = [
  'All citations from one inspection, and all fines from one case, count as one matter.', 'A matter counts once in the whole scoring, in the category where the rubric charges it first (non-staff harm in Org, user harm in Impact, staff harm in QoL).',
  'A settled matter counts as found, whether or not the employer admitted wrongdoing, but at no more than three-quarters of the points of an admitted one.', 'A pending matter counts at a quarter of a found one and never more than 3 points in a category.',
  'A matter that was dismissed, withdrawn or won by the employer counts for nothing in any category.', 'A matter older than the first record on file for the employer counts once and never grows with later coverage of the same event.',
  'Org penalties from found matters never reduce Org below 25, and below 10 only for a found scam or ghost listing.', 'The total of all death and abuse rows is at most 20 points of Org.',
  'The total of lawsuit and regulatory rows is at most 16 points of Org.', 'The total of fraud, discrimination, leader and data-breach rows is at most 12 points of Org.',
  'A matter that a source describes only as an allegation never counts as found, even if the source is a regulator press release.', 'A matter found against a parent counts for a subsidiary only if the sources say the subsidiary was involved.',
  'A matter found against a subsidiary counts for the parent only if the sources say the parent controlled it or paid it.', 'A matter found against a former owner counts for the employer only for conduct that continued after the acquisition.',
  'A fine stated in a foreign currency is converted at the rate on the date of the finding, and the size thresholds use the converted value.', 'A settlement figure that includes legal fees counts at the figure the source states, not an estimate.',
  'A figure stated as "up to" counts at its minimum for a cap and at its maximum for a floor.', 'A range counts at its midpoint unless a rule names the lower or higher end.',
  'Two sources reporting the same matter count as one matter; a third report of it adds nothing.', 'A matter reported only by a law-firm advertisement, a class-action lead page or a social-media post counts at a quarter.',
]
for (const t of arith) add(O, 'method', t)

// ---------------------------------------------------------------- P. Size normalisation
const P = cat('P', 'Size and sector normalisation', 'The same finding should not weigh differently just because the employer is large or small.')
const sizes = [['under 50 staff', 1], ['50 to 499 staff', 2], ['500 to 4,999 staff', 3], ['5,000 to 49,999 staff', 4], ['50,000 or more staff', 5]]
for (const [label, k] of sizes) {
  add(P, 'cap', `An employer with ${label} and found fines totalling more than ${['$100,000', '$500,000', '$2 million', '$10 million', '$50 million'][k - 1]} scores Org no more than ${60 - 2 * k} for that reason, unless the fines were spread over ${k * 3} or more separate matters.`)
  add(P, 'floor', `An employer with ${label} and no found matter on record scores Org at least ${[66, 64, 62, 60, 60][k - 1]}.`)
}
for (const t of ['A single found incident is never scaled up or down by the employer\'s size.', 'A pattern is measured by the number of separate found incidents, never by incidents per employee.', 'A small employer with little said is graded at the baselines and never below them for being unknown.', 'A large employer is not penalised for having more on record: the Org penalty caps (16, 20, 12) apply at every size.']) add(P, 'method', t)

// ---------------------------------------------------------------- Q. Evidence quality weights
const Q = cat('Q', 'Evidence-quality weights', 'The kind of source decides how much a statement moves a score.')
const srcs = [
  ['a court judgment, regulator order or consent decree', 'full'], ['a regulator or government press release naming the employer as a party', 'full'], ['an audited financial statement or Form 990 with an auditor\'s opinion', 'full'],
  ['an unaudited statement by the employer in its own filing', 'half'], ['an employer statement on its own website or in a press release', 'half'], ['a reputable news report that cites a court or regulator document', 'full'],
  ['a news report that cites only unnamed sources', 'quarter'], ['a charity-evaluator or ratings-agency score', 'full'], ['a third-party estimate site (revenue, headcount, salary)', 'quarter'],
  ['a review-site comment about management or governance', 'quarter'], ['a union or advocacy group statement with no document', 'quarter'], ['a Wikipedia article with a citation to a primary source', 'half'],
  ['a Wikipedia article without a primary citation', 'none'], ['an aggregator page that repeats a regulator record', 'half'], ['a law-firm advertisement or class-action lead page', 'quarter'],
  ['a leaked document or dataset not confirmed by any party', 'quarter'], ['a social-media post by an official account of the regulator or court', 'full'], ['a peer-reviewed study of the employer\'s outcomes', 'full'],
  ['a government database record (inspection, licence, registry)', 'full'], ['a domain that is a look-alike or mirror of the employer\'s own site', 'none'],
]
for (const [src, w] of srcs) add(Q, 'method', `A statement resting only on ${src} counts at ${w} weight in Impact and Org.`)
for (const t of ['A figure confirmed by two independent sources counts at the higher of their weights.', 'A figure that two sources state differently counts at the lower figure for a floor and the higher for a cap, and is flagged for a facts re-check.', 'A source that names a different organisation with a similar name never counts, whatever it says.', 'A source whose page no longer says what the summary cites never counts.', 'A matter found only in a source that is itself under a regulator or court finding of unreliability counts for nothing.', 'A rating counts only if the source states its number and its sample size.', 'A certification counts only if the certifier\'s public register lists the employer.', 'An award counts only if the awarding body is independent of the employer and publishes its criteria.']) add(Q, 'method', t)

// ---------------------------------------------------------------- R. Method and determinism
const R = cat('R', 'Method: how scores are produced and checked', 'Process rules that make two graders (or one grader twice) land on the same number.')
const meth = [
  'Graders extract facts into a fixed list of yes/no answers with a source number each; a script computes every Impact and Org number from the list.', 'No grader writes a number for Impact or Org; the reason line is generated from the facts that fired.',
  'Every floor and cap that changes a score is logged with the rule id, the value before and the value after.', 'A grade stores the list of facts it used, and the facts are part of its evidence receipt.',
  'Two gradings of the same summaries must agree within 2 points on Impact and Org or the employer is queued for a third reading.', 'The third reading is made by a grader that has not seen the first two.',
  'Every rule ships with a golden example (one employer it must hold for) and a counter-example (one it must not touch).', 'A new rule is run over all stored grades in dry mode before it is switched on, and the number of grades it would move is recorded.',
  'A rule that would move more than 5 percent of grades must be approved by the owner before it is switched on.', 'A go green check fails when any stored grade breaks an active rule.',
  'A rule is switched on or off only by a rubric version bump that names the rule ids.', 'Facts are re-extracted whenever the employer\'s evidence changes, and grades are recomputed from the new facts without a regrade.',
  'The facts list is versioned; a change to the list bumps the rubric version.', 'The reason line names the rule ids that applied, in the order they were applied.',
  'Rules are applied in a fixed order: anchors, adjustments, floors, caps, cross-score rules, then the grave cap.', 'When a floor and a cap both apply, the cap wins.',
  'When two caps apply, the lower wins; when two floors apply, the higher wins.', 'A floor never lifts a grade above any cap that applies.',
  'No rule uses the age of a matter; findings count at any age.', 'No rule uses the employer\'s size except the size-normalised rules listed in category P.',
  'A rule that depends on a fact the evidence does not state is not applied; the grade falls back to its anchor.', 'A missing fact is never treated as a negative fact.',
  'A fact is extracted only from the stored sources the employer\'s grader saw, with their receipts.', 'A grader that is unsure about a fact answers "unknown", and unknown counts as not present for floors and as not present for caps.',
  'The exceptional-employers list is applied after all floors and caps and can only raise a grade.', 'A weekly report lists the number of grades each rule moved and the number of employers on each rule\'s golden list.',
]
for (const t of meth) add(R, 'method', t)

// ---------------------------------------------------------------- checks
const total = cats.reduce((s, c) => s + c.rules.length, 0)
const texts = new Set()
for (const c of cats) for (const r of c.rules) { if (texts.has(r.text)) throw new Error('duplicate text: ' + r.text); texts.add(r.text) }
if (total < 500) throw new Error(`only ${total} rules`)
console.log(`${cats.length} categories, ${total} rules:`, cats.map((c) => `${c.id}=${c.rules.length}`).join(' '))

const data = JSON.stringify(cats)
const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>500+ rule suggestions: more deterministic Impact and Org Health scores</title>
<style>
:root{--bg:#f6f6f3;--fg:#1c1c1e;--muted:#6a6a70;--card:#fff;--line:#d9d9d2;--accent:#2d6cdf;--floor:#1e7b34;--cap:#b42318;--meta:#6941c6;--track:#eeeee8}
@media (prefers-color-scheme: dark){:root{--bg:#15161a;--fg:#e8e8ea;--muted:#9a9aa3;--card:#1f2024;--line:#33353c;--accent:#7ea8ff;--floor:#4cc37a;--cap:#ff7b72;--meta:#b69cff;--track:#2c2e35}}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:0 auto;padding:24px 16px 150px;max-width:980px}
h1{font-size:22px;margin:0 0 6px}
p.lead{color:var(--muted);margin:4px 0 12px}
.top{position:sticky;top:0;background:var(--bg);padding:8px 0;z-index:4;display:flex;gap:8px;flex-wrap:wrap;align-items:center;border-bottom:1px solid var(--line)}
.top input[type=search]{flex:1;min-width:180px;font:inherit;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:7px 10px}
details.cat{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:12px 0}
details.cat>summary{list-style:none;cursor:pointer;display:flex;gap:10px;align-items:center;padding:10px 12px;font-weight:600}
details.cat>summary::-webkit-details-marker{display:none}
details.cat>summary .arrow{color:var(--muted);transition:transform .15s}
details[open].cat>summary .arrow{transform:rotate(90deg)}
.cat-title{flex:1}
.cat-blurb{display:block;font-weight:400;font-size:13px;color:var(--muted)}
.cat-count{font-weight:400;font-size:13px;color:var(--muted);white-space:nowrap}
.cat-body{padding:2px 12px 10px;border-top:1px solid var(--line)}
.catbtns{display:flex;gap:6px;margin:8px 0}
label.rule{display:flex;gap:10px;align-items:flex-start;border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:6px 0;cursor:pointer;background:var(--bg)}
label.rule:hover{border-color:var(--accent)}
label.rule.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
label.rule.hide{display:none}
input[type=checkbox]{width:17px;height:17px;flex:none;accent-color:var(--accent);margin-top:3px}
.tag{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.04em;padding:1px 7px;border-radius:99px;border:1px solid currentColor;margin-right:6px;vertical-align:1px}
.tag.floor{color:var(--floor)}.tag.cap{color:var(--cap)}.tag.method{color:var(--meta)}
.rid{font:12px ui-monospace,Menlo,monospace;color:var(--muted);margin-right:6px}
button{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:8px;padding:6px 12px;cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
button.small{padding:3px 9px;font-size:13px}
.bar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);padding:10px 16px;z-index:5}
.bar .inner{max-width:980px;margin:0 auto;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.count{color:var(--muted);flex:1;min-width:150px}
textarea{width:100%;min-height:70px;font:inherit;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:8px;margin-top:6px}
.toast{position:fixed;left:50%;bottom:84px;transform:translateX(-50%);background:var(--fg);color:var(--bg);padding:8px 16px;border-radius:99px;font-size:14px;opacity:0;transition:opacity .2s;pointer-events:none;z-index:6}
.toast.show{opacity:1}
</style>
</head>
<body>
<h1>${total} rule suggestions: more deterministic Impact and Org Health scores</h1>
<p class="lead">Each rule is a fixed floor ("employers who have done X score at least Y") or cap ("score no more than Y unless Z") or a method rule that a script can apply from checkable facts. Tick single rules, tick or clear a whole category with its box, or use Select all / Clear for everything. The <b>Copy my choices</b> button at the bottom copies what you ticked, grouped by category. None of these rules uses an age window.</p>
<div class="top">
  <input type="search" id="q" placeholder="Filter rules by words (hides the rest; ticks stay)">
  <button class="small" id="expand" type="button">Expand all</button>
  <button class="small" id="collapse" type="button">Collapse all</button>
  <button class="small" id="topall" type="button">Select all</button>
  <button class="small" id="topnone" type="button">Clear</button>
</div>
<div id="root"></div>
<h2 style="font-size:17px;margin-top:28px">Notes</h2>
<textarea id="notes" placeholder="Changes to thresholds, rules I want removed, rules I did not think of..."></textarea>
<div class="bar"><div class="inner">
  <span class="count" id="count">0 rules selected</span>
  <button id="all" type="button">Select all</button>
  <button id="none" type="button">Clear</button>
  <button id="copy" class="primary" type="button">Copy my choices</button>
</div></div>
<div class="toast" id="toast">Copied to clipboard</div>
<script>
var DATA = ${data};
var TAGS = { floor: 'FLOOR', cap: 'CAP', method: 'METHOD' };
var root = document.getElementById('root');
var store = {};
try { store = JSON.parse(localStorage.getItem('ruleSuggestions500') || '{}'); } catch (e) { store = {}; }
var notes = document.getElementById('notes');
try { notes.value = localStorage.getItem('ruleSuggestions500Notes') || ''; } catch (e) {}
var rows = {};      // rule id -> { cb, lab, text, cat }
var catUi = {};     // cat id -> { box, countEl, ids }
var allIds = [];

DATA.forEach(function (c) {
  var det = document.createElement('details'); det.className = 'cat';
  var sum = document.createElement('summary');
  var arrow = document.createElement('span'); arrow.className = 'arrow'; arrow.textContent = '\\u25B6';
  var box = document.createElement('input'); box.type = 'checkbox'; box.title = 'Tick or clear the whole category';
  box.addEventListener('click', function (e) { e.stopPropagation(); });
  var title = document.createElement('span'); title.className = 'cat-title';
  title.appendChild(document.createTextNode(c.id + '. ' + c.title));
  var bl = document.createElement('span'); bl.className = 'cat-blurb'; bl.textContent = c.blurb; title.appendChild(bl);
  var countEl = document.createElement('span'); countEl.className = 'cat-count';
  sum.appendChild(arrow); sum.appendChild(box); sum.appendChild(title); sum.appendChild(countEl);
  det.appendChild(sum);
  var body = document.createElement('div'); body.className = 'cat-body';
  var btns = document.createElement('div'); btns.className = 'catbtns';
  var bAll = document.createElement('button'); bAll.type = 'button'; bAll.className = 'small'; bAll.textContent = 'Select category';
  var bNone = document.createElement('button'); bNone.type = 'button'; bNone.className = 'small'; bNone.textContent = 'Clear category';
  btns.appendChild(bAll); btns.appendChild(bNone); body.appendChild(btns);
  var ids = [];
  c.rules.forEach(function (r) {
    ids.push(r.id); allIds.push(r.id);
    var lab = document.createElement('label'); lab.className = 'rule';
    var cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = !!store[r.id];
    var span = document.createElement('span');
    var tag = document.createElement('span'); tag.className = 'tag ' + r.kind; tag.textContent = TAGS[r.kind];
    var rid = document.createElement('span'); rid.className = 'rid'; rid.textContent = r.id;
    span.appendChild(tag); span.appendChild(rid); span.appendChild(document.createTextNode(r.text));
    lab.appendChild(cb); lab.appendChild(span); lab.classList.toggle('on', cb.checked);
    cb.addEventListener('change', function () { setRule(r.id, cb.checked); refresh(); });
    body.appendChild(lab);
    rows[r.id] = { cb: cb, lab: lab, text: (r.id + ' ' + r.text + ' ' + c.title).toLowerCase(), cat: c, rule: r };
  });
  det.appendChild(body);
  catUi[c.id] = { box: box, countEl: countEl, ids: ids, det: det };
  box.addEventListener('change', function () { ids.forEach(function (id) { setRule(id, box.checked); }); refresh(); });
  bAll.addEventListener('click', function () { ids.forEach(function (id) { setRule(id, true); }); refresh(); });
  bNone.addEventListener('click', function () { ids.forEach(function (id) { setRule(id, false); }); refresh(); });
  root.appendChild(det);
});

function setRule(id, v) { store[id] = !!v; var r = rows[id]; r.cb.checked = !!v; r.lab.classList.toggle('on', !!v); }
function chosen() { return allIds.filter(function (id) { return store[id]; }); }
function refresh() {
  DATA.forEach(function (c) {
    var u = catUi[c.id], k = 0;
    u.ids.forEach(function (id) { if (store[id]) k += 1; });
    u.box.checked = k === u.ids.length; u.box.indeterminate = k > 0 && k < u.ids.length;
    u.countEl.textContent = k + ' / ' + u.ids.length;
  });
  document.getElementById('count').textContent = chosen().length + ' of ' + allIds.length + ' rules selected';
  try { localStorage.setItem('ruleSuggestions500', JSON.stringify(store)); localStorage.setItem('ruleSuggestions500Notes', notes.value); } catch (e) {}
}
function setAll(v) { allIds.forEach(function (id) { setRule(id, v); }); refresh(); }
document.getElementById('all').addEventListener('click', function () { setAll(true); });
document.getElementById('none').addEventListener('click', function () { setAll(false); });
document.getElementById('topall').addEventListener('click', function () { setAll(true); });
document.getElementById('topnone').addEventListener('click', function () { setAll(false); });
document.getElementById('expand').addEventListener('click', function () { DATA.forEach(function (c) { catUi[c.id].det.open = true; }); });
document.getElementById('collapse').addEventListener('click', function () { DATA.forEach(function (c) { catUi[c.id].det.open = false; }); });
notes.addEventListener('input', refresh);
document.getElementById('q').addEventListener('input', function (e) {
  var q = e.target.value.trim().toLowerCase();
  allIds.forEach(function (id) { rows[id].lab.classList.toggle('hide', !!q && rows[id].text.indexOf(q) === -1); });
  if (q) DATA.forEach(function (c) { catUi[c.id].det.open = true; });
});

function buildText() {
  var ids = chosen();
  var out = ['Rule suggestions I chose (' + ids.length + ' of ' + allIds.length + '):', ''];
  DATA.forEach(function (c) {
    var mine = c.rules.filter(function (r) { return store[r.id]; });
    if (!mine.length) return;
    out.push(c.id + '. ' + c.title + ' (' + mine.length + ' of ' + c.rules.length + ')');
    mine.forEach(function (r) { out.push('- [' + r.id + '] ' + TAGS[r.kind] + ': ' + r.text); });
    out.push('');
  });
  var cleared = DATA.filter(function (c) { return !c.rules.some(function (r) { return store[r.id]; }); }).map(function (c) { return c.id; });
  if (cleared.length) out.push('Categories with nothing chosen: ' + cleared.join(', '));
  var nt = notes.value.trim();
  if (nt) { out.push('', 'My notes:', nt); }
  return out.join('\\n');
}
function toast(msg) { var t = document.getElementById('toast'); t.textContent = msg; t.classList.add('show'); setTimeout(function () { t.classList.remove('show'); }, 1800); }
document.getElementById('copy').addEventListener('click', function () {
  var text = buildText();
  function fallback() {
    var ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    var ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta); toast(ok ? 'Copied to clipboard' : 'Copy failed: select the text manually');
  }
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { toast('Copied to clipboard'); }, fallback);
  else fallback();
});
refresh();
</script>
</body>
</html>
`
writeFileSync('ruleSuggestions500.html', html)
console.log('wrote ruleSuggestions500.html', html.length, 'bytes')
