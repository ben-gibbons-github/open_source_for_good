"""What the answer left out (the user's call, 2026-10-03: "if the evidence holds an OSHA penalty, an EEOC or attorney-general
settlement, or a Violation Tracker entry, the matching answer can't be 'none found'"; and nationwide opioid suits or
settlements are systemic harm to the people served). The claim checks test what an answer says, never what it leaves out:
on 45 hand-scored employers the model missed Walgreens' opioid coverage, Aerotek's EEOC systemic case and Intermarché's
ministry court case.

Each rule reads one kind of record in the evidence and names the employer as the party that paid, settled, was cited or
was sued, by the same strict name matching the public records use (an insurer called Alan beside "Attorney General Alan
Wilson", ICON plc beside "Icon Health & Fitness": neither counts). When the matching answer says nothing was found, it's
raised to the least level the record shows, citing it ("minor": the record proves a matter, not its seriousness), and the
legal record's status and count follow. Answers that already report a finding are never changed. python/ai_batch.py
applies it to every new answer (logged to claim_checks/completeness.jsonl); a large employer's review report lists what
it set.
"""
from __future__ import annotations

import json
import re

import search_first

MONEY = r'\$\s?\d[\d,.]*\s*(?:k|thousand|m|million|bn|b|billion)?'
OSHA_ESTABLISHMENT = re.compile(r'Inspection(?: Nr)?:\s*[\d.]+\s*-\s*([^\n]+?)\s+(?:Inspection Information|Site Address|Office:)', re.I)
# An inspection opened on a complaint, a referral or an accident (OSHA's "Unprog"), or after a death or catastrophe ("Fat/Cat"),
# or a violation it was cited for: a safety concern at work (scorecard v7's `some_concerns`, 2026-10-03). A planned
# inspection that found nothing isn't one.
# 9.3.6: the injury table's fatality row may be the item's last ("Degree of Injury | Fatality", with no closing bar: Eaton
# Corporation's inspection 314225285).
FATALITY_ROW = r'\|\s*Fatality\s*(?:\||$)|Degree of Injury\s*\|\s*Fatality\b'
OSHA_CONCERN = re.compile(r'Inspection Type\s*:\s*(?:Unprog|Fat|Complaint|Referral|Accident)|\bType\s*:\s*(?:Serious|Willful|Wilful|Repeat|Other)\b|' + FATALITY_ROW, re.I)
OSHA_TITLE = re.compile(r'^\s*([^|]+?)\s*\|\s*Occupational Safety', re.I)
# An inspection opened after a fatality or catastrophe ("Fat/Cat") is `serious_concerns` (8.25.12; the guide: a worker's death
# is `serious_concerns`): Broadridge's 2020 fatality inspection had been published at `some_concerns`.
# 9.2.7: so is one whose injury table records a death ("| Fatality |" in its Degree of Injury column) though it has no type
# line: Washington DOSH's 2021 investigation of two Novolex Shields employees' COVID-19 deaths (the guide's Air Products line:
# an accident inspection whose narrative records the worker's death is one too).
OSHA_FATALITY = re.compile(r'Inspection Type\s*:\s*Fat|' + FATALITY_ROW, re.I)
# A fatality inspection whose every investigation summary says the death was of natural causes isn't a death the work caused
# (9.2.0, the weekly file's question 9b, decided under the owner's standing go-ahead of 2026-10-07): it raises nothing by
# itself, and its citations count as any inspection's. Whataburger's 2022 inspection: "Employee dies of natural causes", a
# heart problem while delivering food, one "Other" citation. A COVID-19 death still counts: it can be caught at work.
# OSHA's finding that a death wasn't work-related reads the same way (9.2.7: DaVita's 2013 "Employee Dies, Not Work Related").
NATURAL_CAUSES = re.compile(r'\bnatural causes?\b|\bdied of natural\b|\bnatural death\b|\bnot work[- ]related\b', re.I)
OSHA_CONCERN_BESIDE_DEATH = re.compile(r'Inspection Type\s*:\s*(?:Unprog|Complaint|Referral|Accident)|\bType\s*:\s*(?:Serious|Willful|Wilful|Repeat|Other)\b'
                                       r'|Current Violations\s*\|\s*[1-9]', re.I)


def natural_causes_only(text):
    """Whether every investigation summary on an OSHA page says the death was of natural causes (a page with none: False)."""
    summaries = re.split(r'Investigation Nr\s*:', text)[1:]
    return bool(summaries) and all(NATURAL_CAUSES.search(summary) for summary in summaries)
# Wilful or repeat violations are `serious_concerns` (the guide, section 6.7; 8.41.0): an inspection whose penalty row has a
# wilful or repeat penalty (the columns are Serious | Willful | Repeat | Other | Unclass | Total), or OSHA's or the Labor
# Department's own news release naming the employer in its title and stating wilful or repeat violations (Dollar General's
# "blocked emergency exit again": one wilful and two repeat violations, published at some_concerns).
OSHA_PENALTY_ROW = re.compile(r'(?:Initial|Current) Penalty\s*\|\s*\$\s?([\d,]+)\s*\|\s*\$\s?([\d,]+)\s*\|\s*\$\s?([\d,]+)', re.I)
# 9.108.2 (review lead 5, RL71's UL Lafayette catch): a promise not to repeat ("agrees not to repeat the above violations",
# an OFCCP conciliation agreement's wording) is not a repeat violation.
WILFUL_OR_REPEAT = re.compile(r'\bwil(?:l)?ful\b[^.|]{0,60}\bviolations?\b|(?<!\bnot to )(?<!\bnot )\brepeat(?:ed)?\b[^.|]{0,40}\bviolations?\b|\bwil(?:l)?ful and repeat\b', re.I)


OSHA_CURRENT_PENALTY_ROW = re.compile(r'Current Penalty\s*\|\s*\$\s?([\d,]+)\s*\|\s*\$\s?([\d,]+)\s*\|\s*\$\s?([\d,]+)', re.I)


# A violation detail page states one citation's type (8.42.11: LG Electronics U.S.A.'s "Citation Type: Repeat", $14,875,
# had raised safety only to `some_concerns`).
OSHA_CITATION_TYPE = re.compile(r'Citation Type\s*:\s*(?:Willful|Wilful|Repeat)\b', re.I)
OSHA_DETAIL_PENALTY = re.compile(r'(Current|Initial) Penalty\s*:\s*\$\s?([\d,]+)', re.I)


def wilful_or_repeat_penalty(text):
    """Whether an OSHA inspection page shows a wilful or repeat penalty that stands: its current penalty row when it has
    one (a citation withdrawn or vacated in a settlement shows $0 there: PetSmart's), else its initial one. A violation
    detail page shows it by its citation's type, with its current penalty (else its initial one) above $0."""
    rows = OSHA_CURRENT_PENALTY_ROW.findall(text) or OSHA_PENALTY_ROW.findall(text)
    if any(int(wilful.replace(',', '')) > 0 or int(repeat.replace(',', '')) > 0 for _, wilful, repeat in rows):
        return True
    if OSHA_CITATION_TYPE.search(text):
        penalties = {kind.lower(): float(amount.replace(',', '')) for kind, amount in OSHA_DETAIL_PENALTY.findall(text)}
        return penalties.get('current', penalties.get('initial', 0)) > 0
    return False


NAME_TAIL = re.compile(r"(?:inc|incorporated|corp|corporation|co|company|llc|ltd|plc|usa|u\.s\.a?|stores?|holdings?)\b", re.I)


def whole_name(name):
    """A name as whole words: `\\b` fails beside a name's own punctuation ("Guess?" before a space), lookarounds don't."""
    return r'(?<!\w)' + re.escape(name) + r'(?!\w)'


def release_names(title, company):
    """Whether a news release's title names the employer itself, not a longer name beginning with it ("Sonic Creations
    Inc." isn't Sonic): the word after the name isn't a capitalised one other than a company suffix ("Home Depot USA")."""
    for name in names(company):
        for match in re.finditer(whole_name(name), search_first.fold(title)):
            following = re.match(r"(?:[’']s)?[,:;]?\s+([A-Za-z][\w.]*)", title[match.end():])
            if not following or not following.group(1)[0].isupper() or NAME_TAIL.match(following.group(1)):
                return True
    return False


# A Labor Department release names the employer on its own line ("Employer name: Groundworks Colorado LLC") when its title
# gives only a description ("Grand Junction foundation repair company", 9.2.5); a US state after the name, then a company
# suffix, is the employer's unit there, not another company.
RELEASE_EMPLOYER = re.compile(r'\bEmployer name\s*:\s*(.{1,120}?)(?=\s+\d|\s+(?:Citations?|Investigation|Inspection)\b|$)', re.I)
US_STATE = ('alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|'
            'kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|'
            'new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|'
            'south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming')


def release_employer(text, company):
    """Whether a release's "Employer name:" line names the employer (as release_names reads a title), or its unit in a US
    state ("Groundworks Colorado LLC" is GroundWorks')."""
    line = RELEASE_EMPLOYER.search(text or '')
    if not line:
        return False
    named = line.group(1)
    folded = search_first.fold(named)
    return any(re.search(whole_name(name) + rf'\s+(?:{US_STATE})\s+' + NAME_TAIL.pattern, folded) for name in names(company)) or release_names(named, company)


# A fatality or catastrophe report OSHA didn't inspect ("Scope : No Insp") shows no death at work and no finding (the
# guide, Sage Hospitality's precedent; 8.39.1: Mauser Packaging's 2024 one had raised its safety to serious_concerns).
OSHA_NOT_INSPECTED = re.compile(r'Scope\s*:\s*No Insp', re.I)
# A citation item's own page that says OSHA deleted it ("This violation item has been deleted": dismissed, vacated or settled
# away) with no current penalty left is no record against the employer, whatever penalty it first carried (9.116.1, review
# lead 6's catch: Appalachian Regional Healthcare's 2011 general-duty item, deleted after "D: Govt Dismissed", had raised its
# safety to some_concerns at every re-add). A deleted item whose current penalty stands (Kone's 2009 one, $1,875) keeps its
# rule, and so does an inspection's page whose table marks one of its citations deleted.
OSHA_ITEM_DELETED = re.compile(r'This violation item has been deleted', re.I)
SAFETY_ORDER = ['exceptional_safety', 'strong_safety', 'low_risk', 'some_concerns', 'serious_concerns']   # best first (8.33.0's tiers)
OSHA_PENALTY = re.compile(r'(?:Current|Initial|Total)\s+Penalty\s*:?\s*\$\s?([\d,]+)|Penalty\s*:\s*\$\s?([\d,]+)', re.I)
SETTLED = (r'(?:to pay|will pay|agrees? to pay|agreed to pay|pays|paid|settles?|settled|reach(?:es|ed)? (?:a |an )?(?:\$[\d,.]+\s*\w*\s+)?settlement|'
           r'ordered to pay|finali[sz]e[sd]? (?:\w+\s+){0,3}?settlement)')
# Words that can stand between the employer's name and its verb ("Walgreens has agreed to pay"); any other word makes it
# another party ("Philips Entertainment Lighting settles" is a subsidiary's matter).
AUXILIARY = r'(?:\s+(?:has|have|had|will|would|also|is|was|agreed|has agreed|today))*'
EEOC_HOST = re.compile(r'(?:^|\.)eeoc\.gov$', re.I)
AG_HOST = re.compile(r'(?:^|\.)(?:oag|ag|attorneygeneral|atg|doj)\.[a-z.]*gov$|(?:^|\.)(?:oag|ag)\.state\.[a-z]{2}\.us$|attorneygeneral\.gov$|naag\.org$', re.I)
VIOLATION_TRACKER = re.compile(r'(?:^|\.)violationtracker\.goodjobsfirst\.org$', re.I)
OPIOID = re.compile(r'\bopioid', re.I)
OPIOID_MATTER = re.compile(r'\b(?:settle\w*|lawsuits?|sued|sues|suing|charges?|charged|complaint|verdict|indict\w*)\b', re.I)
# 9.116.1 (review lead 6): "opioid" naming the patients or the care, not the drugs' supply ("opioid use disorder", "opioid
# therapy patients", "opioid treatment centers"), isn't an opioid matter; and a billing matter (the False Claims Act, claims to
# Medicare or Medicaid, medically unnecessary tests) is one only when it is about the drugs' supply (dispensing, distribution,
# marketing, diversion, pill mills). The rule had raised harm to systemic on Bethany Medical's NC AG settlement over urine tests
# for opioid-therapy patients, Eagleville Hospital's and CleanSlate's billing settlements and the Massachusetts Trial Court's
# DOJ ADA agreement over drug-court participants taking medication for opioid use disorder.
OPIOID_CARE = re.compile(r'\bopioids?[- ](?:use[- ]disorders?|therapy|treatment|addiction|dependen\w*|detox\w*|recovery|agonist\w*|'
                         r'replacement|maintenance|patients?|programs?|OTPs?|clinics?|centers?|centres?|services?)\b|'
                         r'\b(?:prescribed|taking|on) (?:an? )?opioids?(?: \w+){0,2} (?:to treat|for)\b', re.I)
OPIOID_SUPPLY = re.compile(r'\b(?:distribut\w*|dispens\w*|marketing|marketed|manufactur\w*|over-?prescri\w*|pill mills?|divert\w*|diversion|'
                           r'suspicious orders?|opioid (?:crisis|epidemic))\b', re.I)
BILLING = re.compile(r'\bFalse Claims Act\b|\bbill(?:ed|ing)\b|\bmedically unnecessary\b|\bclaims? (?:to|for) (?:\w+ ){0,3}(?:Medicare|Medicaid)\b', re.I)


def opioid_matter(text):
    """Whether an item's text is an opioid suit or settlement about the drugs (their making, marketing, dispensing or
    diversion), not a matter that only names opioid patients or treatment."""
    rest = OPIOID_CARE.sub(' ', text or '')
    if not (OPIOID.search(rest) and OPIOID_MATTER.search(text) and NATIONWIDE.search(text)):
        return False
    return not BILLING.search(text) or bool(OPIOID_SUPPLY.search(rest))


NATIONWIDE = re.compile(r'\b(?:nationwide|national|global|multistate|multi-state|all 50 states|states and territories|attorneys general|justice department|'
                        r'department of justice|doj|federal)\b', re.I)
LEGAL_FORM = r'(?:,?\s+(?:inc|incorporated|corp|corporation|co|company|llc|ltd|limited|plc|holdings?|group|stores|n\.?a\.?)\.?)*'
# An overstated answer, the other way (2026-10-04, the improvement agent's cycle 2, adopted in the owner's /goal session):
# v7's `major` controversy is "alleged misconduct reported by two or more national general-news outlets (AP, Reuters' news
# desk, CNN, NPR, the BBC, a national paper's news desk)". The model answered major 21 times on the benchmark, 18 of them
# from an attorney general's page, the FTC, a law firm's notice, a security blog, business press or one Reuters story.
# So `major` stands only when its cited item is a national general-news outlet's and the evidence holds two or more such
# outlets; else it's `minor`. Business, trade, legal and local press and tabloids aren't on the list.
NATIONAL_NEWS = (
    # International wires and broadcasters
    'apnews.com', 'reuters.com', 'afp.com', 'bbc.com', 'bbc.co.uk', 'aljazeera.com', 'dw.com', 'france24.com', 'euronews.com',
    # US
    'cnn.com', 'npr.org', 'nytimes.com', 'washingtonpost.com', 'wsj.com', 'usatoday.com', 'nbcnews.com', 'cbsnews.com',
    'abcnews.go.com', 'abcnews.com', 'pbs.org', 'propublica.org', 'latimes.com', 'foxnews.com', 'msnbc.com', 'politico.com',
    'axios.com', 'time.com',
    # UK and Ireland
    'theguardian.com', 'ft.com', 'independent.co.uk', 'telegraph.co.uk', 'thetimes.co.uk', 'thetimes.com', 'news.sky.com', 'itv.com',
    'channel4.com', 'inews.co.uk', 'rte.ie', 'irishtimes.com', 'independent.ie',
    # Canada, Australia, New Zealand
    'cbc.ca', 'theglobeandmail.com', 'thestar.com', 'nationalpost.com', 'globalnews.ca', 'ctvnews.ca', 'abc.net.au',
    'smh.com.au', 'theage.com.au', 'theaustralian.com.au', 'sbs.com.au', 'rnz.co.nz', 'nzherald.co.nz', 'stuff.co.nz',
    # Europe
    'lemonde.fr', 'lefigaro.fr', 'liberation.fr', 'francetvinfo.fr', 'rfi.fr', 'spiegel.de', 'zeit.de', 'sueddeutsche.de',
    'faz.net', 'tagesschau.de', 'zdf.de', 'nos.nl', 'nrc.nl', 'volkskrant.nl', 'trouw.nl', 'vrt.be', 'rtbf.be', 'lesoir.be',
    'standaard.be', 'elpais.com', 'elmundo.es', 'rtve.es', 'corriere.it', 'repubblica.it', 'rai.it', 'ansa.it', 'srf.ch',
    'nzz.ch', 'rts.ch', 'svt.se', 'dn.se', 'nrk.no', 'aftenposten.no', 'dr.dk', 'yle.fi',
    # Asia and Africa
    'timesofindia.indiatimes.com', 'thehindu.com', 'hindustantimes.com', 'indianexpress.com', 'ndtv.com', 'nhk.or.jp',
    'asahi.com', 'japantimes.co.jp', 'straitstimes.com', 'channelnewsasia.com', 'thestar.com.my', 'nst.com.my', 'scmp.com',
    'news24.com', 'sabcnews.com',
)


# Understated worker protection (2026-10-04, owner's /goal session; the owner's "1m no matter what", 2026-10-03): the
# item the answer cites for worker_protection stating $1 million or more in its title is `serious`, $100,000 or more at
# least `notable` (the guide's lines). The model answered `minor` for Target's "$2.2M Washington Pay Transparency
# Settlement" in 3 of 3 benchmark runs, citing it. Raise only; aggregate pages (Violation Tracker) don't count, their
# totals mix every kind of matter.
WORKER_LEVELS = ('none_found', 'minor', 'notable', 'serious')


# A sum the employer pays, not one it faces or escaped (8.39.1, the large employers' review of 2026-10-06): "contractor
# sues NSW Government for $4 million" and "Deutsche Bank and former banker settle $176 million lawsuit for undisclosed sum"
# state a claim, "Carter's Escapes $12M Wage Theft Class Action" a dismissal; each had raised an answer to `serious`. The
# owner's lines are on what it pays: settlements, verdicts, penalties, citations.
PAID = re.compile(r'\b(?:pay|pays|paid|paying|settle\w*|verdict|judgm?ents?|fined|fines?|penali[sz]\w*|penalt\w*|awards?|awarded|ordered|'
                  r'restitution|back pay|cited|agree[sd]? to)\b', re.I)
NOT_PAID = re.compile(r'\bescap\w*|\bdodg\w*|\bseek\w*|\bsought\b|\bsues?\b|\bsuing\b|\bundisclosed (?:sum|amount)\b|'
                      r'\bconfidential (?:sum|amount)\b|\bdismiss\w*|\btoss(?:ed|es)?\b|\bthrown out\b', re.I)
# A title about a suit's filing states what it seeks, unless it also says what was paid ("to pay $2M to settle a suit filed
# by the EEOC"): 8.42.12, "Sanford Heisler Files $100m+ Discrimination Suit Against ... Merck", whose body's "pay"
# discrimination read as paid, had raised Merck's worker protection to `serious`.
FILED = re.compile(r'\bfil(?:e|es|ed|ing)\b', re.I)
# A sum naming the size of the suit, not a payment, unless the title also says what was paid (9.19.2, 0ceac3's catch):
# "Greenberg Traurig settles $200 million proposed class action" (settled on undisclosed terms) had raised its worker
# protection to `serious`; "SpaceX settles $3.9m shift pattern class action lawsuit" (the settlement) and "$2.45M class
# action settlement" still count, so only a "proposed" class action's sum is read as its size.
SUIT_SIZE = re.compile(r'\$\s?\d[\d,.]*\s*(?:k|thousand|m|million|bn|b|billion)?\+?\s+(?:[\w()&][\w()&-]*\s+){0,3}?proposed\s+'
                       r'(?:class|collective)\s+(?:action|suit|lawsuit)s?\b(?!\s+settlement)', re.I)
PAY_VERB = re.compile(r'\b(?:pay|pays|paid|paying|fined|penalt\w*|awards?|awarded|verdict|judgm?ents?|ordered|restitution|'
                      r'gets?|receives?|wins?|won)\b', re.I)


def paid_sum(text):
    """The largest sum a cited item's title states when the item says it was paid (its title or opening: settled, paid,
    fined, cited, ordered), not claimed or escaped; else 0."""
    title = text.split(' — ')[0]
    if NOT_PAID.search(title) or (FILED.search(title) and not PAID.search(title)) or not PAID.search(text[:600]):
        return 0.0
    if SUIT_SIZE.search(title) and not PAY_VERB.search(title):
        return 0.0
    return money_of(title)


def understated_worker_protection(audit, evidence):
    """The level the cited item's stated sum sets when it's above the answer's, else None."""
    given, source = audit.get('worker_protection'), audit.get('worker_protection_source')
    cited = evidence.get(source) if isinstance(source, int) else None
    if given not in ('minor', 'notable') or not cited or VIOLATION_TRACKER.search((cited.get('domain') or '').lower()):
        return None
    amount = paid_sum(cited['text'])
    level = 'serious' if amount >= 1e6 else 'notable' if amount >= 1e5 else None
    return level if level and WORKER_LEVELS.index(level) > WORKER_LEVELS.index(given) else None


# Violation Tracker pages (a parent company's penalties, one row each: company | offence type | year | agency | amount): its
# worker offences set worker_protection at the owner's dollar lines, as a cited sum does (2026-10-04,
# experiments/2026-10-04_gap_after_evening_rules: the model read them unevenly; Advance Auto Parts' $1.7M benefit-plan
# settlement came out notable, Trinity Health's $107M one minor in two of three runs). Only raises.
VT_ROW = re.compile(r'\*\s*([^|*]+?)\s*\|\s*([^|*]+?)\s*\|\s*((?:19|20)\d{2})\s*\|\s*([^|*]+?)\s*\|\s*\$\s*([\d,]+)')
WORKER_OFFENCES = re.compile(r'wage and hour|benefit plan|workplace safety|employment discrimination|labou?r relations|family and medical leave|'
                             r'child labou?r|whistleblower|prevailing wage|davis-bacon|service contract', re.I)
# 2026-10-27 (the coordinator, PayPal): "employment discrimination" alone is a worker offence only when the item itself names employees,
# workers, staff or an employment matter. PayPal's DOJ fair-lending settlement over a small-business program (items 20 and 38) carried
# that row type without any employee in it.
EMPLOYMENT_DISCRIMINATION = re.compile(r'employment discrimination', re.I)
EMPLOYMENT_NAMED = re.compile(r'\b(employees?|workers?|staff|employment|job applicants?|hiring|hired)\b', re.I)
OTHER_WORKER_OFFENCES = re.compile(r'wage and hour|benefit plan|workplace safety|labou?r relations|family and medical leave|'
                                   r'child labou?r|whistleblower|prevailing wage|davis-bacon|service contract', re.I)


def worker_offence(offence: str, item: dict) -> bool:
    """Whether a Violation Tracker row's offence type is a worker offence (WORKER_OFFENCES). A row whose only worker term is
    "employment discrimination" counts only when the item it is in names employees, workers, staff or an employment matter."""
    if not WORKER_OFFENCES.search(offence):
        return False
    if EMPLOYMENT_DISCRIMINATION.search(offence) and not OTHER_WORKER_OFFENCES.search(offence):
        # the row's own words do not count: "employment discrimination" is the offence being judged
        return bool(EMPLOYMENT_NAMED.search(EMPLOYMENT_DISCRIMINATION.sub(' ', str((item or {}).get('text') or ''))))
    return True


# Whose rows they are (2026-10-04 night, experiments/2026-10-04_customer_offences_on_violation_tracker). A parent page names
# its parent in its address (/parent/kohls, ?parent=h-and-r-block) without the name's punctuation, so the title's words
# missed Kohl's and H&R Block; and agency, industry and search pages, or another parent's page (BP's in TravelCenters of
# America's evidence), list other companies' rows. Every row of the employer's own page counts, its subsidiaries' too
# (Advance Stores Company on Advance Auto Parts'); elsewhere only rows naming the employer.
VT_NAME_TAIL = frozenset('holding holdings company companies corporation corp inc incorporated llc ltd limited plc lp llp oyj ag sa nv se '
                         'group worldwide co and'.split())
# Parent pages whose name reads as an employer's but is another business, found by reading (slug -> the employer it isn't).
VT_OTHER_BUSINESS = {'heico-companies': 'heico',   # Heico Companies LLC, a Chicago holding company, isn't HEICO Corporation
                     # UF Health (Shands), the university's affiliated health system, isn't the University of Florida
                     # (scoringGuide 1.2: Stanford Health Care isn't Stanford University; 0ceac3's catch, 2026-10-10)
                     'university-of-florida-health': 'universityofflorida'}
# Rows a parent's page files that are another business's, found by reading (slug -> the row companies that aren't its;
# 9.2.3). Time Warner Entertainment-Advance/Newhouse Partnership, the cable partnership of Time Warner Cable (spun off from
# Time Warner in 2009) and Bright House Networks, both Charter's since 2016, sits on Warner Bros. Discovery's page with a
# 2013 $1.6M wage-and-hour suit: a business it demerged takes its later matters (scoringGuide.md, Sime Darby).
VT_OTHER_BUSINESS_ROWS = {'warner-bros-discovery-inc': re.compile(r'^time warner entertainment-advance/newhouse\b', re.I)}


def name_words(name):
    """A name's words, folded, "&" as "and", without trailing legal-form words ("Levi Strauss & Co." -> levi strauss)."""
    words = [word for word in re.split(r'[^a-z0-9]+', search_first.fold(str(name or '')).replace('&', ' and ')) if word]
    while len(words) > 1 and words[-1] in VT_NAME_TAIL:
        words.pop()
    return words


def vt_slug(item):
    """The parent a Violation Tracker item's address names (/parent/kohls, ?parent=h-and-r-block), or ''."""
    slug = re.search(r'/parent/([a-z0-9-]+)|[?&]parent=([a-z0-9-]+)', item.get('url') or '', re.I)
    return (slug.group(1) or slug.group(2)).lower() if slug else ''


def vt_own_page(item, company):
    """Whether a Violation Tracker item is the employer's own page: the parent its address names starts with the
    employer's name (thermo-fisher-scientific is Thermo Fisher's; a lone generic word must be the whole name), else its
    parent company or title names it."""
    slug = vt_slug(item)
    if slug:
        page, employer = name_words(slug.replace('-', ' ')), name_words(company)
        if not employer or len(''.join(employer)) < 3 or VT_OTHER_BUSINESS.get(slug) == ''.join(employer):
            return False
        if len(employer) == 1 and employer[0] in search_first.GENERIC_NAME_WORDS:
            return page == employer
        return any(''.join(page[:k]) == ''.join(employer) for k in range(1, len(page) + 1))
    import public_records as pr
    text, employer = item.get('text') or '', pr.norm(company)
    parent = re.search(r'Current Parent Company Name\s*:\s*(.+?)\s+(?:Ownership Structure|Headquartered)', text)
    page = re.match(r'\s*([^|]+?)\s*(?:\||-\s*Violation Tracker)', text.split(' — ')[0])
    return (pr.name_matches(parent.group(1), employer) if parent else False) or bool(page and pr.name_matches(page.group(1).replace('-', ' '), employer))


def vt_rows(evidence, company):
    """[(n, company, offence, agency, dollars)]: the Violation Tracker rows that are the employer's."""
    import public_records as pr
    employer = pr.norm(company)
    out = []
    for n, item in sorted(evidence.items()):
        if not VIOLATION_TRACKER.search((item.get('domain') or '').lower()):
            continue
        own, other = vt_own_page(item, company), VT_OTHER_BUSINESS_ROWS.get(vt_slug(item))
        for who, offence, _year, agency, amount in VT_ROW.findall(item.get('text') or ''):
            if other and other.search(who.strip()):
                continue
            if own or pr.name_matches(who.strip(), employer):
                out.append((n, who.strip(), offence.strip(), agency.strip(), int(amount.replace(',', ''))))
    return out


def violation_tracker_worker_level(audit, evidence, company):
    """(level, evidence number) the employer's worker offences on Violation Tracker set, when above the answer's level;
    else None."""
    best = None
    for n, _who, offence, _agency, dollars in vt_rows(evidence, company):
        if worker_offence(offence, evidence.get(n)):
            level = 'serious' if dollars >= 1_000_000 else 'notable' if dollars >= 100_000 else 'minor'
            if best is None or WORKER_LEVELS.index(level) > WORKER_LEVELS.index(best[0]):
                best = (level, n)
    given = audit.get('worker_protection')
    current = given if given in WORKER_LEVELS else 'none_found'
    return best if best and WORKER_LEVELS.index(best[0]) > WORKER_LEVELS.index(current) else None


# A government's consumer-protection penalty sets product_service_health (2026-10-04 night, same notebook): the prompt's
# `serious_problems` includes "a regulator's or attorney general's action over deceiving or harming its customers (an
# order, a suit, or a penalty or settlement of $100,000 or more)". The sheets say so wherever such a row is the employer's
# (Advance Auto Parts' NY attorney general $101,000, H&R Block's, Kohl's FTC $2.5M), and a private lawsuit's row alone
# leaves `some_problems` (Macy's); the model missed it at Advance Auto Parts in 3 of 3 runs. Raise only. False Claims Act
# rows stay out: the sheets differ on whether the government is a customer (Lockheed Martin's say so, Northrop Grumman's not).
CUSTOMER_LEVELS = ('strong_reputation', 'normal', 'some_problems', 'serious_problems')


def violation_tracker_customer_level(audit, evidence, company):
    """('serious_problems', evidence number) when a government agency's consumer-protection penalty of $100,000 or more
    is the employer's on Violation Tracker and the answer is milder; else None."""
    given = audit.get('product_service_health')
    if given == 'serious_problems':
        return None
    for n, _who, offence, agency, dollars in vt_rows(evidence, company):
        if re.search(r'consumer protection', offence, re.I) and not agency.lower().startswith('private') and dollars >= 100_000:
            return 'serious_problems', n
    return None


# A cited class action or $1 million sum, graded below `serious` (2026-10-04 night, experiments/2026-10-04_class_actions_in_
# evidence): the prompt's `serious` is "a class, collective or representative action (California PAGA claims included),
# filed, certified or settled; a settlement, judgment or penalty of $1 million or more" (the owner's decisions, 2026-10-03).
# 48 published answers, most written before that line, cite one lower: Hannaford's "agrees to settle class action lawsuit
# for nearly $9 million" at `moderate`, Randstad's "$1.25 Million To Resolve Unpaid Overtime Class Action" at `none_found`.
# Raise only, from the item the answer cites (the model has tied it to the employer), when it names the employer (not after
# "&": Waddell & Reed isn't Reed); not a law firm's investigation advert, a dismissal or an aggregate penalty page.
LEGAL_LEVELS = ('none_found', 'minor', 'moderate', 'serious', 'severe')
CLASS_ACTION = re.compile(r'\bclass[- ]actions?\b|\bcollective actions?\b|\brepresentative actions?\b|\bPAGA\b|\bprivate attorneys general act\b|'
                          r'\ball others similarly situated\b', re.I)
NOT_FILED = re.compile(r'\binvestigat\w*|\bpotential class action|\blawsuit possible\b|\b(?:want|need)s? to hear from\b|\bif filed\b|'
                       r'\bcould (?:file|bring|join|start)\b|\bstart a class action\b', re.I)
DISMISSED = re.compile(r'\bdismiss\w*|\btoss(?:ed|es)?\b|\bthrown out\b|\bthrows out\b|\baxed\b', re.I)


def named_in(text, company):
    """Whether a text names the employer (its cleaned name, or its research name), not as the tail of another name."""
    body = search_first.fold(text)
    for name in set(names(company)) | {search_first.fold(search_first.search_name(company)).strip()}:
        if len(name.replace(' ', '')) >= 4 and re.search(r'(?<![&+]\s)(?<!\band\s)' + whole_name(name), body):
            return True
    return False


def understated_legal_severity(audit, evidence, company):
    """What the item cited for legal_severity shows ('class action' or '$1M+ sum') when it sets `serious` above the
    answer's level, else None."""
    given, source = audit.get('legal_severity'), audit.get('legal_severity_source')
    cited = evidence.get(source) if isinstance(source, int) else None
    if given not in (None, 'unknown', 'none_found', 'minor', 'moderate') or not cited or VIOLATION_TRACKER.search((cited.get('domain') or '').lower()):
        return None
    text = cited.get('text') or ''
    title, head = text.split(' — ')[0], text[:600]
    if roundup_page(text) or NOT_FILED.search(head) or DISMISSED.search(head) or not named_in(head, company):
        return None
    if CLASS_ACTION.search(head):
        return 'class action'
    if paid_sum(text) >= 1e6 and as_party(title, company):
        return '$1M+ sum'
    return None


# CBS's own local stations publish on cbsnews.com/<market>/ (CBS Pittsburgh, Colorado, Minnesota, Detroit): local press,
# not its national desk at cbsnews.com/news/ (8.25.4: US Steel's and Xcel's `major` rested on them). So do Axios's city
# editions, on axios.com/local/<city>/ (9.2.5: "Axios Richmond" on VCU Health).
CBS_LOCAL = re.compile(r'//(?:www\.)?cbsnews\.com/(?!news/)[a-z-]+/(?:news|video|live-updates)/|//(?:www\.)?axios\.com/local/', re.I)
# 9.3.5: nor is a press release on an outlet's site (a company's release on The Globe and Mail's investing pages beside AP had
# kept Xcel Energy's `major`; AP hosts wire releases at apnews.com/press-release/).
PRESS_RELEASE_PAGE = re.compile(r'/press-?releases?/|/pressreleases/', re.I)


# One outlet under two domains is one outlet (9.3.3: Spire Healthcare's `major` rested on the BBC alone, at bbc.com and
# bbc.co.uk); a subdomain is its outlet's (amp.theguardian.com, newsapp.abc.net.au).
SAME_OUTLET = {'bbc.co.uk': 'bbc.com', 'thetimes.co.uk': 'thetimes.com', 'abcnews.go.com': 'abcnews.com'}


def national_outlet(domain, url=''):
    """The NATIONAL_NEWS outlet a domain belongs to, else None."""
    domain = (domain or '').lower().removeprefix('www.')
    if CBS_LOCAL.search(url or '') or PRESS_RELEASE_PAGE.search(url or ''):
        return None
    outlet = next((outlet for outlet in NATIONAL_NEWS if domain == outlet or domain.endswith('.' + outlet)), None)
    return SAME_OUTLET.get(outlet, outlet)


def national_news(domain, url=''):
    return national_outlet(domain, url) is not None


def overstated_controversy(audit, evidence):
    """`minor` when a `major` public_controversies answer lacks v7's two national general-news outlets, else None."""
    if audit.get('public_controversies') != 'major':
        return None
    cited = evidence.get(audit.get('public_controversies_source'))
    outlets = {national_outlet(item['domain'], item.get('url')) for item in evidence.values()} - {None}
    return None if cited and national_news(cited['domain'], cited.get('url')) and len(outlets) >= 2 else 'minor'


# Third-party auditing (8.25.7, the level's own line: "two or more independent checks (audited accounts plus an ISO, LEED, B
# Corp or accreditation), or a top charity-evaluator rating"): `strong` stands only when an item in the evidence names such a
# certification, accreditation or rating. 73 of 170 published `strong` answers had none anywhere: SEC filing counts, CSR
# reports, a credit-rating upgrade (Pernod Ricard), its own pages. Else it's `some`, audited accounts' one check.
# An EcoVadis assessment is one too, like a B Corp rating (8.42.12; the guide's Johnson Electric and Ingredion precedents).
SECOND_CHECK = re.compile(r'\bISO[ /-]?\d{4,5}|\bLEED\b|\bB[ -]?Corp|accredit|Charity Navigator|GuideStar|\bcertif(?:ied|ication)\b|'
                          r'\bAAAHC\b|Joint Commission|\bJCI\b|\bMagnet\b|\bEcoVadis\b', re.I)


def overstated_auditing(audit, evidence):
    """`some` when a `strong` third_party_auditing answer has no certification, accreditation or rating named in the evidence."""
    if audit.get('third_party_auditing') != 'strong':
        return None
    return None if any(SECOND_CHECK.search(item.get('text') or '') for item in evidence.values()) else 'some'


def names(company):
    """The employer's name as records give it, folded: its cleaned name (and nothing shorter than 4 letters)."""
    name = search_first.fold(search_first.clean_name(company)).strip()
    return [name] if len(name.replace(' ', '')) >= 4 else []


def as_party(text, company):
    """Whether a text names the employer as the party paying, settling or sued: "<employer> to pay / settles / agreed to
    pay", "settlement with / against / lawsuit against <employer>", "EEOC sues <employer>"."""
    body = search_first.fold(text)
    for name in names(company):
        who = r'(?<!\w)' + re.escape(name) + LEGAL_FORM + r'(?!\w)'
        if re.search(who + AUXILIARY + r'\s+' + SETTLED + r'\b', body) or \
                re.search(r'\b(?:settlement|settlements|agreement|consent decree|judgment|lawsuit|suit|complaint|action|charges)\s+(?:with|against)\s+(?:the\s+)?' + who, body) or \
                re.search(r'\b(?:sues|sued|charges|charged|cites|cited|fines|fined|penali[sz]es|penali[sz]ed)\s+(?:the\s+)?' + who, body):
            return True
    return False


def money_of(text):
    """The largest sum a text states, in dollars (0 when none)."""
    best = 0.0
    for match in re.finditer(r'\$\s?(\d[\d,.]*)\s*(k|thousand|m|million|bn|b|billion)?\b', text or '', re.I):
        try:
            value = float(match.group(1).replace(',', '').rstrip('.'))
        except ValueError:
            continue
        unit = (match.group(2) or '').lower()
        value *= 1e3 if unit in ('k', 'thousand') else 1e6 if unit in ('m', 'million') else 1e9 if unit in ('b', 'bn', 'billion') else 1
        best = max(best, value)
    return best


# A list or roundup page that names many organisations (an inspector general's "Enforcement Actions" feed, a newsroom's
# archive, a weekly roundup) never sets a level by itself (9.107.1, review lead 4's DFCI catch): HHS-OIG's list carried one
# Dana-Farber headline beside another party's "Charged with Diverting Opioids ... Federal" one, and the opioid rule read the
# whole page as Dana-Farber's nationwide opioid matter (harm raised to systemic). The page is a pointer: the matter's own
# item (its release, its news story) sets the level. Signs: three or more dated headline entries ("Dec. 16, 2025 *"), or
# four or more headline-case action verbs ("Agrees to Pay", "Sentenced", "Indicted"). OSHA and Violation Tracker pages are
# records of one establishment or one company and keep their own rules.
ROUNDUP_DATE = re.compile(r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},\s+\d{4}\s*\*')
ROUNDUP_VERB = re.compile(r'\b(?:Agrees? to Pay|Agreed to Pay|To Pay|Settles?|Settled|Sentenced|Charged|Indicted|Pleads? Guilty|Pleaded Guilty|'
                          r'Convicted|Fined|Sued|Sues|Ordered to Pay)\b')


def roundup_page(text):
    """Whether an item's text is a list of many organisations' matters rather than one matter's page."""
    text = text or ''
    return len(ROUNDUP_DATE.findall(text)) >= 3 or len(ROUNDUP_VERB.findall(text)) >= 4


# 9.116.5 (the review follow-ups agent, re-recording the Department of Labor's answer): the agency that publishes a release
# isn't its party. "US Department of Labor cites Midwest commercial bakery for repeat ... violations" names the Labor
# Department as the one citing, and the release rules had raised the Department of Labor's own safety to serious_concerns
# and worker protection to serious from nine releases about other employers. The enforcers' own releases (the Labor
# Department, OSHA, the Wage and Hour Division, the EEOC) set no level for the enforcer; an OSHA inspection of one of its own
# establishments still does.
ENFORCER = re.compile(r'^(?:the\s+)?(?:u\.?\s?s\.?\s+|united states\s+)?(?:department of labor|labor department|dol|occupational safety '
                      r'(?:and|&) health administration|osha|wage and hour division|equal employment opportunity commission|eeoc)$', re.I)


def records(evidence, company):
    """[{'kind', 'n', 'raises': {question: least level}, 'status'}]: the records in the evidence that name the employer as
    the party. evidence: claim_check.evidence_items(prompt)."""
    import public_records as pr
    employer = pr.norm(company)
    enforcer = bool(ENFORCER.match((company or '').strip()))
    out = []
    for n, item in sorted(evidence.items()):
        domain, text = (item.get('domain') or '').lower().removeprefix('www.'), item.get('text') or ''
        title = text.split(' — ')[0]
        if not domain.endswith('osha.gov') and not VIOLATION_TRACKER.search(domain) and roundup_page(text):
            continue
        if domain.endswith('osha.gov'):
            establishment = OSHA_ESTABLISHMENT.search(text) or OSHA_TITLE.search(title)
            penalties = [float((a or b).replace(',', '')) for a, b in OSHA_PENALTY.findall(text)]
            if establishment and pr.name_matches(establishment.group(1), employer):
                if OSHA_NOT_INSPECTED.search(text) and not any(p > 0 for p in penalties):
                    continue
                if OSHA_ITEM_DELETED.search(text) and not any(kind.lower() == 'current' and float(v.replace(',', '')) > 0
                                                               for kind, v in OSHA_DETAIL_PENALTY.findall(text)):
                    continue
                natural = bool(OSHA_FATALITY.search(text)) and natural_causes_only(text)
                grave = bool((OSHA_FATALITY.search(text) and not natural) or wilful_or_repeat_penalty(text))
                safety = 'serious_concerns' if grave else 'some_concerns'
                if any(p > 0 for p in penalties):
                    # Wilful or repeat violations, or a worker's death, are `serious` worker protection too (guide 3; 8.42.7).
                    out.append({'kind': 'OSHA penalty', 'n': n, 'status': 'ruled_against_or_penalised',
                                'raises': {'worker_protection': 'serious' if grave else 'minor', 'regulatory_enforcement': 'minor',
                                           'physical_safety': safety}})
                elif (OSHA_CONCERN_BESIDE_DEATH if natural else OSHA_CONCERN).search(text):
                    out.append({'kind': 'OSHA inspection', 'n': n, 'status': None,
                                'raises': {'physical_safety': safety, **({'worker_protection': 'serious'} if grave else {})}})
            elif not establishment and not enforcer and (release_names(title, company) or release_employer(text, company)) and WILFUL_OR_REPEAT.search(text):
                out.append({'kind': 'OSHA release: wilful or repeat violations', 'n': n, 'status': 'ruled_against_or_penalised',
                            'raises': {'physical_safety': 'serious_concerns', 'worker_protection': 'serious'}})
        elif domain.endswith('dol.gov') and not enforcer and (release_names(title, company) or release_employer(text, company)) and WILFUL_OR_REPEAT.search(text):
            out.append({'kind': 'OSHA release: wilful or repeat violations', 'n': n, 'status': 'ruled_against_or_penalised',
                        'raises': {'physical_safety': 'serious_concerns', 'worker_protection': 'serious'}})
        elif EEOC_HOST.search(domain) or re.search(r'\bEEOC\b', title):
            if not enforcer and re.search(r'\b(?:settle\w*|consent decree|to pay|ordered to pay|jury verdict|verdict)\b', title, re.I) and as_party(title, company):
                out.append({'kind': 'EEOC settlement', 'n': n, 'status': 'settled',
                            'raises': {'worker_protection': 'minor', 'legal_severity': 'minor', 'regulatory_enforcement': 'minor'}})
        elif AG_HOST.search(domain) or re.search(r'\battorneys? general\b', title, re.I):
            if re.search(r'\bsettle', text, re.I) and as_party(title, company):
                out.append({'kind': 'attorney-general settlement', 'n': n, 'status': 'settled',
                            'raises': {'legal_severity': 'minor', 'regulatory_enforcement': 'minor'}})
        elif VIOLATION_TRACKER.search(domain):
            # The employer's own page with a penalty, or a row naming it elsewhere: a row on another company's page
            # (Danaher on Fastenal's) doesn't count (vt_own_page, vt_rows).
            own = vt_own_page(item, company) and money_of(text) > 0
            if own or any(dollars > 0 for _n, _who, _offence, _agency, dollars in vt_rows({n: item}, company)):
                out.append({'kind': 'Violation Tracker entry', 'n': n, 'status': 'ruled_against_or_penalised',
                            'raises': {'regulatory_enforcement': 'minor', 'legal_severity': 'minor'}})
        if opioid_matter(text) and as_party(text, company):
            out.append({'kind': 'nationwide opioid suit or settlement', 'n': n, 'status': None, 'raises': {'harm_to_people_served': 'systemic'}})
    return out


NOTHING = {'legal_severity': 'none_found', 'regulatory_enforcement': 'none_found', 'worker_protection': 'none_found', 'physical_safety': 'low_risk'}
# v9's new top levels say nothing was found as well (scorecard.TOP_TIERS): a record lowers them as it does `none_found`.
ABOVE_NOTHING = {'regulatory_enforcement': {'exemplary_compliance'}, 'worker_protection': {'exemplary_practices'}}
OWNER = {'harm_to_people_served': 'impact', 'physical_safety': 'qualityOfLife'}
HARM_ORDER = ['exceptional_care', 'precautionary', 'none_found', 'isolated', 'serious', 'systemic']
# Worker protection is raised in order like safety (8.42.7): a model's `notable` beside OSHA's release of repeat violations
# (Alfa Laval's three in 2016) had stood, as only an answer that found nothing was raised.
WORKER_ORDER = ['exemplary_practices', 'none_found', 'minor', 'notable', 'serious']


def apply(answer_text, prompt, company):
    """The answer with what its records show and it left out: (answer text, [{'question', 'from', 'to', 'n', 'kind'}])."""
    import claim_check
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, []
    rubric = answer.get('rubric')
    if not isinstance(rubric, dict):
        return answer_text, []
    changes = []
    # Review sub-ratings their cited review page doesn't state are cleared first (review_numbers.py, 2026-10-07).
    import review_numbers
    answer_text, cleared = review_numbers.apply(answer_text, prompt)
    if cleared:
        answer, changes = json.loads(answer_text), list(cleared)
        rubric = answer['rubric']
    evidence = claim_check.evidence_items(prompt)
    # The item cited for legal_severity is read before the records below can stand in for it: Randstad's $50,000 EEOC
    # record would replace its cited $1.25M class action.
    model_audit = rubric.get('audit') or {}
    shown = understated_legal_severity(model_audit, evidence, company)
    model_legal = (model_audit.get('legal_severity'), model_audit.get('legal_severity_source'))
    for record in records(evidence, company):
        for question, level in record['raises'].items():
            part = rubric.setdefault(OWNER.get(question, 'audit'), {})
            given = part.get(question)
            if question == 'harm_to_people_served':
                if given in HARM_ORDER and HARM_ORDER.index(given) >= HARM_ORDER.index(level):
                    continue
            elif question == 'physical_safety' and given in SAFETY_ORDER:
                if SAFETY_ORDER.index(given) >= SAFETY_ORDER.index(level):
                    continue
            elif question == 'worker_protection' and given in WORKER_ORDER:
                if WORKER_ORDER.index(given) >= WORKER_ORDER.index(level):
                    continue
            elif given not in (None, 'unknown', NOTHING[question]) and given not in ABOVE_NOTHING.get(question, ()):
                continue
            part[question], part[f'{question}_source'] = level, record['n']
            changes.append({'question': question, 'from': given, 'to': level, 'n': record['n'], 'kind': record['kind']})
            if question == 'legal_severity':
                part['legal_status'] = record['status'] or part.get('legal_status')
                if part.get('legal_pattern') in (None, 'unknown', 'none'):
                    part['legal_pattern'] = 'isolated'
    if not isinstance(rubric.get('audit'), dict):
        rubric['audit'] = {}
    audit = rubric['audit']
    if shown:
        level, n = model_legal
        by_record = any(change['question'] == 'legal_severity' for change in changes)
        changes.append({'question': 'legal_severity', 'from': level, 'to': 'serious', 'n': n, 'kind': f'{shown} in the cited item'})
        audit['legal_severity'], audit['legal_severity_source'] = 'serious', n
        if by_record or audit.get('legal_status') in (None, 'unknown', 'no_issue'):
            head = (evidence[n].get('text') or '')[:600]
            audit['legal_status'] = 'settled' if re.search(r'\bsettle\w*|\bto pay\b|\bpays\b|\bpaid\b', head, re.I) else 'alleged_or_pending'
        if audit.get('legal_pattern') in (None, 'unknown', 'none'):
            audit['legal_pattern'] = 'isolated'
    raised = understated_worker_protection(audit, evidence)
    if raised:
        changes.append({'question': 'worker_protection', 'from': audit['worker_protection'], 'to': raised, 'n': audit['worker_protection_source'],
                        'kind': 'sum in the cited title'})
        audit['worker_protection'] = raised
    tracked = violation_tracker_worker_level(audit, evidence, company)
    if tracked:
        changes.append({'question': 'worker_protection', 'from': audit.get('worker_protection'), 'to': tracked[0], 'n': tracked[1],
                        'kind': 'worker offences on a Violation Tracker page'})
        audit['worker_protection'], audit['worker_protection_source'] = tracked
    customer = violation_tracker_customer_level(audit, evidence, company)
    if customer:
        changes.append({'question': 'product_service_health', 'from': audit.get('product_service_health'), 'to': customer[0], 'n': customer[1],
                        'kind': "a government's consumer-protection penalty on Violation Tracker"})
        audit['product_service_health'], audit['product_service_health_source'] = customer
    lowered = overstated_controversy(audit, evidence)
    if lowered:
        changes.append({'question': 'public_controversies', 'from': 'major', 'to': lowered, 'n': audit.get('public_controversies_source'),
                        'kind': 'fewer than two national news outlets'})
        audit['public_controversies'] = lowered
    lowered = overstated_auditing(audit, evidence)
    if lowered:
        changes.append({'question': 'third_party_auditing', 'from': 'strong', 'to': lowered, 'n': audit.get('third_party_auditing_source'),
                        'kind': 'no certification, accreditation or rating in the evidence'})
        audit['third_party_auditing'] = lowered
    qol = rubric.get('qualityOfLife') if isinstance(rubric.get('qualityOfLife'), dict) else {}
    lowered = overstated_tuition(qol, evidence)
    if lowered:
        changes.append({'question': 'career_growth', 'from': 'exceptional_investment', 'to': lowered, 'n': qol.get('career_growth_source'),
                        'kind': f'tuition support under ${TUITION_FLOOR:,} a year'})
        qol['career_growth'] = lowered
    return (json.dumps(answer, ensure_ascii=False) if changes else answer_text), changes


# Career Growth's Platinum (`exceptional_investment`) for tuition (the owner's decision, 2026-10-07: "capped reimbursement
# should absolutely count, but the amount is what should matter. If it's just like 5000, then that's not quite enough, but
# 10k maybe?"): tuition support counts from $10,000 a year, or full tuition. An answer resting on an item that states only
# smaller tuition sums (the usual $5,250, the US tax-free limit) is Gold (`very_strong`). An item stating no tuition sum
# (a named leadership programme with paid certifications) is left as it is.
TUITION_FLOOR = 10_000
FULL_TUITION = re.compile(r'\b100\s?%\s+(?:of\s+)?(?:\w+\s+){0,2}tuition|\bfull[- ]tuition\b|\btuition[- ]free\b|\bfree tuition\b|\btuition waiver|'
                          r'\bwaives? tuition|\bno[- ]cost (?:education|degrees?|college|tuition)|\bdebt[- ]free (?:degrees?|college|education)|'
                          r'\b(?:cover|pay)s? (?:the )?(?:full|entire|whole) (?:cost|tuition)|\bfully (?:paid|funded|covered) (?:degrees?|tuition|college)', re.I)
TUITION_WORDS = re.compile(r'\btuition\b|\beducation(?:al)? (?:assistance|benefits?|reimbursement)|\breimburse\w*|\bcollege\b|\bdegree\b', re.I)
SUM = re.compile(r'\$\s?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand)?\b', re.I)


def tuition_sums(text):
    """The dollar sums stated in sentences about tuition or education assistance."""
    out = []
    for sentence in re.split(r'(?<=[.!?;])\s+', text or ''):
        if not TUITION_WORDS.search(sentence):
            continue
        for number, unit in SUM.findall(sentence):
            value = float(number.replace(',', ''))
            out.append(value * 1000 if unit else value)
    return out


def overstated_tuition(qol, evidence):
    """'very_strong' when a Career Growth Platinum rests on an item stating only tuition sums under TUITION_FLOOR, else None."""
    if qol.get('career_growth') != 'exceptional_investment':
        return None
    item = evidence.get(qol.get('career_growth_source'))
    text = (item or {}).get('text') or ''
    if FULL_TUITION.search(text):
        return None
    sums = tuition_sums(text)
    return 'very_strong' if sums and max(sums) < TUITION_FLOOR else None


# ── Large employers: every matter in the evidence, listed by the cheap model ─────────────────────────────────────────────
MATTER_KINDS = ['lawsuit', 'class_action', 'regulator_action', 'settlement', 'criminal_case', 'safety_citation', 'investigation', 'other']
MATTER_STATUS = ['alleged_or_pending', 'settled', 'ruled_against_or_penalised', 'criminal_conviction', 'dismissed', 'unknown']
MATTER_PROMPT = """List every legal or regulatory matter the evidence below reports about the employer "{name}": lawsuits, class
actions, regulator actions, fines, settlements, safety citations, investigations and criminal cases. One entry per distinct
matter: a case several items report is one matter, with all their numbers. For each: the evidence numbers that report it;
whether the employer is the one accused (sued, charged, cited, investigated or penalised), not the one suing or a victim; what
kind of matter it is; what it's about, in a few words; the year it was filed or happened (null if no item says); and where it
stands. Leave out matters about other organisations with similar names, and regulators' reviews of mergers. An empty list
when there are none.

{evidence}"""
MATTER_SCHEMA = {'type': 'OBJECT', 'properties': {'matters': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'properties': {
        'items': {'type': 'ARRAY', 'items': {'type': 'INTEGER'}}, 'accused': {'type': 'BOOLEAN'},
        'kind': {'type': 'STRING', 'enum': MATTER_KINDS}, 'what': {'type': 'STRING'},
        'year': {'type': 'INTEGER', 'nullable': True}, 'status': {'type': 'STRING', 'enum': MATTER_STATUS}},
    'required': ['items', 'accused', 'kind', 'what', 'year', 'status'],
    'propertyOrdering': ['items', 'accused', 'kind', 'what', 'year', 'status']}}},
    'required': ['matters']}
# The answers that grade the legal record: a matter none of them cites is one the answer may have left out.
LEGAL_QUESTIONS = ('legal_severity', 'regulatory_enforcement', 'worker_protection', 'public_controversies', 'data_breaches', 'harm_to_people_served')


def matter_request(name, prompt):
    """A Batch API request body listing the matters in a prompt's evidence."""
    start = prompt.find('## Research evidence')
    evidence = prompt[start:] if start >= 0 else ''
    return {'contents': [{'role': 'user', 'parts': [{'text': MATTER_PROMPT.format(name=name, evidence=evidence)}]}],
            'generationConfig': {'responseMimeType': 'application/json', 'responseSchema': MATTER_SCHEMA, 'temperature': 0}}


def uncited_matters(matters, answer_text):
    """The matters (accused ones) none of whose items the answer's legal answers cite."""
    try:
        rubric = json.loads(answer_text).get('rubric') or {}
    except (TypeError, ValueError):
        return []
    cited = {part.get(f'{key}_source') for part in (rubric.get('audit') or {}, rubric.get('impact') or {}) for key in LEGAL_QUESTIONS}
    return [m for m in matters or [] if m.get('accused') is not False and not set(m.get('items') or []) & cited]
