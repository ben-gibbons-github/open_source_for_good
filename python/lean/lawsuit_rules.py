"""Rules every summary sentence about a lawsuit must pass (the owner, 2026-11-09: "scan for other issues that come up with lawsuits, then add server go green
checks to make sure those don't happen"). Found by scanning the 11,534 lawsuit sentences and the 58,911 failing Haiku reviews: most failures were a court, year,
amount or outcome the cited source does not support, a source that is not reputable, a person named, or a case that names a different organisation. The checks that
code can decide are here; the judgement ones stay with the Haiku reviews (lawsuit_haiku.py) and the case log (parties, employer among them).

    python3 python/lean/lawsuit_rules.py audit [--json]     # re-scans the lawsuit sentences and applies every rule (what `npm run green` runs)
    python3 python/lean/lawsuit_rules.py failing            # the shas that fail a rule (cleanup.py's lawsuit kind rewrites them)

RULES (code: what it says)
  no_citation        the sentence cites no stored source of its employer
  year_unsupported   a year in the sentence is not in the text of the sources it cites
  amount_unsupported a dollar amount in the sentence is not in the text of the sources it cites
  weak_source        a cited source is a social, listing, directory or aggregator page, not a reputable one for a legal claim
  outcome_unsupported the sentence states an outcome (settled, verdict, awarded, found liable, convicted, pleaded guilty, ruled, ordered to pay) and none of the cited
                     sources' text has any outcome wording: an allegation or filing presented as an outcome
  court_unsupported  a named court (Ninth Circuit, Superior Court, ...) is not in the text of the sources it cites
  individual_caption the sentence gives a case by a caption that names a private individual ("Butler v Stagecoach", "Black v. Bronson Health"): the people
                     redaction does not catch a caption; say "a former employee's suit", never the name ("Doe" and organisations, tribes and governments are fine)
  duplicate_case     the same case (by the case log's caption) is already told in another sentence of the same employer's summaries: keep one
  withdrawn_as_decided the sentence says a claim was decided, ruled on or found, but the cited record is titled a withdrawal (a withdrawn or struck-out claim is not a decision on the merits)
  undated_claim_wrong the sentence calls its source undated ("in an undated source", "on an undated page") but a cited source carries a date: state the date
  source_mislabelled the sentence calls its source a court docket / record / opinion but it is an aggregator page (PacerMonitor, Casemine, Quimbee, Midpage)
  law_firm_notice    a cited source is a plaintiffs' law firm's solicitation or investor notice (Hagens Berman, Robbins Geller, Bragar Eagel ... "investors who purchased", lead plaintiff deadline): an advertisement, not a court record or a neutral outlet
  outlet_mismatch    the sentence says "according to a <Outlet> report/article/page" but no cited source is that outlet (the fact sits in another source)
  filing_year_unsupported the sentence dates a case by its year ("a 2005 lawsuit", "a 2013 suit") and no cited source shows a filing, complaint or suit in that year (a decision date is not a filing date)
  defendant_differs  the sentence names the defendant ("against X", "sued X", "names X") by a name that is not the employer's own (a subsidiary, a division, a state agency for the state, a hospital for its health system): say what the source names only when it is the employer
  month_unsupported  a month named in the sentence is not in the text of the sources it cites (found 2026-11-25 in the Haiku double checks: the date failures)
  ranking_unsupported a superlative ranking of the matter (its gravest / largest / most serious matter) that no cited source states (Haiku failures, 2026-11-25)
  law_unsupported    a named statute or law (Fair Labor Standards Act, Title VII, "Wisconsin wage laws") that the cited sources' text does not name (Haiku failures: detail beyond the source)
  fact_wording       wrongdoing is worded as established fact (violated, committed, illegally, retaliated, defrauded ...) with no allegation wording (alleges, claims,
                     accuses, complaint, filed, sued, plaintiff) and no cited source that reports an outcome
"""
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402
import factcheck as F  # noqa: E402
import lawsuits as W  # noqa: E402
import codesig as _CS  # noqa: E402

YEAR = re.compile(r'\b(19[89]\d|20[0-2]\d)\b')
AMOUNT = re.compile(r'\$\s?[\d][\d,]*(?:\.\d+)?(?:\s?(?:million|billion|thousand|[MKB]\b))?')
WEAK_HOSTS = set('blogspot.com wordpress.com medium.com reddit.com glassdoor.com glassdoor.co.uk indeed.com facebook.com twitter.com x.com linkedin.com quora.com yelp.com trustpilot.com pinterest.com youtube.com tiktok.com instagram.com ziprecruiter.com comparably.com zoominfo.com rocketreach.co dnb.com opencorporates.com bizapedia.com mapquest.com yellowpages.com crunchbase.com owler.com cbinsights.com buzzfile.com manta.com chamberofcommerce.com birdeye.com sitejabber.com'.split())


WEAK_HOSTS |= set('apexclassaction.com simpluris.com angeion.com mapy.com'.split())      # settlement-administrator notice sites and map listings are never reputable for a legal claim
AGGREGATOR_HOSTS = set('pacermonitor.com casemine.com quimbee.com midpage.ai'.split())      # docket and case-summary aggregators: fine as what they are, but not the court itself (rule source_mislabelled)
COURT_LABEL = re.compile(r'\b(?:court(?:\'s)? (?:docket|record|filing|document|opinion|order)s?|federal docket|court-?records?)\b', re.I)      # docket and case-summary aggregators, settlement-administrator notice sites and map listings are not the court or a recognised outlet (Haiku failures, 2026-11-25)
SETTLEMENT_HOST = re.compile(r'settlement|classaction|class-action|refundlawsuit|lawsuitinfo|claimsadmin|claimform', re.I)
LAW_FIRM = re.compile(r"law (?:firm|group|offices?)[^.]{0,140}(?:announc|investigation|encourag|reminds|urges|on behalf of)|(?:announces|reminds|urges|encourages)[^.]{0,80}investors|hagens berman|robbins geller|bragar eagel|rosen law firm|pomerantz|levi\s*&\s*korsinsky|faruqi|glancy prongay|bronstein, gewirtz|kessler topaz|block & leviton|schall law|gross law firm|johnson fistel|investors who (?:purchased|bought)|deadline to (?:apply|move|file) (?:for|as) lead plaintiff|lead plaintiff deadline", re.I)
OUTLET = re.compile(r"according to (?:an?|the|its|their)?\s*([A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,3}?)\s+(?:report|article|story|page|release|opinion|docket|notice|filing|news|piece)")
FILING_YEAR = re.compile(r'\ba\s+((?:19[89]|20[0-2])\d)\s+(?:federal\s+|state\s+|class action\s+)?(?:lawsuit|suit|case|class action|complaint)\b', re.I)
WEAK_HOSTS |= set('classaction.org topclassactions.com classactionlawsuitnews.com lawsuit-information-center.com consumerfraudreporting.org claimdepot.com legalmatch.com lawyers.com'.split())      # class-action lead-generation and lawyer-directory sites are not reputable for a legal claim (Haiku failures, 2026-11-25)
MONTH = re.compile(r'\b(January|February|March|April|June|July|August|September|October|November|December)\b')      # "May" is also a verb: not checked
RANKING = re.compile(r'\b(?:its|the|their)\s+(gravest|largest|biggest|most\s+serious|most\s+significant|most\s+notable|worst|costliest|highest[- ]profile)\b(?:\s+\w+){0,2}?\s+(?:matter|case|lawsuit|suit|settlement|penalty|fine|dispute|issue|legal)', re.I)
LAW = re.compile(r"\b(Fair Labor Standards Act|Title VII|Americans with Disabilities Act|Family and Medical Leave Act|FMLA|ERISA|False Claims Act|WARN Act|Equal Pay Act|Age Discrimination in Employment Act|Sherman Act|Clayton Act|RICO|Telephone Consumer Protection Act|Fair Credit Reporting Act|Affordable Care Act|HIPAA|Sarbanes-Oxley|Clean Water Act|Clean Air Act|(?:[A-Z][a-z]+ )+(?:wage|labor|labour|employment|consumer protection|privacy|antitrust) (?:laws?|act|code|statutes?))\b")


def weak_host(src):
    from urllib.parse import urlparse
    host = (urlparse(str(src.get('url') or '')).hostname or str(src.get('domain') or '')).lower()
    if SETTLEMENT_HOST.search(host) and not re.search(r'\.gov$|\.gov\.|uscourts|courts?\.|court\.', host):
        return True      # a claims-administration or class-action information domain (Haiku failures: goodwillnynjsettlement.com, classactionpulse.com): not the court or a recognised outlet
    return any(host == h or host.endswith('.' + h) for h in WEAK_HOSTS)


_ENGLISH = re.compile(r'\b(?:the|and|of|to|in|a|that|was|for)\b')


def english(text):      # speed only (optimize go green, 2026-12-03): the same test as len(findall) >= 3, stopping at the third match (rules_for and its helpers call it 13 times per sentence on the sources' whole text)
    n = 0
    for _m in _ENGLISH.finditer(text):
        n += 1
        if n >= 3:
            return True
    return False
OUTCOME_BLOB = re.compile(r'\b(settle[ds]?|settlement|jury|verdict|awarded|found|finds|affirmed|upheld|dismissed|decided|determined|held|rejected|granted|denied|convicted|pleaded|pled|ruled|ruling|judgment|judgement|opinion|order(?:ed)?|liable|guilty|appeal(?:s|ed)?|reversed|remanded)\b', re.I)
OUTCOME = re.compile(r'\b(settle[ds]?|settlement|jury|verdict|awarded|found liable|convicted|pleaded guilty|pled guilty|ruled|ordered to pay|judgment|judgement)\b', re.I)
COURT = re.compile(r'\b((?:(?:First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth|Eleventh|D\.C\.|Federal) Circuit)|(?:U\.S\. |United States )?Supreme Court|Court of Appeals?|(?:[A-Z][a-z]+ ){1,3}(?:Superior|District|Circuit|County|Chancery|Appeals|Supreme) Court|Superior Court|Tax Tribunal|Employment Tribunal)\b')
ORGWORD = re.compile(r'\b(inc|llc|ltd|corp|co|company|group|district|hospital|city|county|state|university|college|department|agency|health|bank|school|association|union|systems?|center|centre|foundation|church|board|commission|services|authority|council|office|united states|u\.s\.|attorney|commonwealth|people|class|employees|residents|workers|parents|students|patients|(?:the )?[a-z]+ of)\b', re.I)


MESSAGES = {
    'individual_caption': 'the sentence names a private individual through a case caption: describe the party by role (a former employee, a patient, a customer) and give the case without the name',
    'duplicate_case': 'the same case is already told in another sentence of this employer\'s summaries: delete this duplicate (or merge any new fact into the other sentence)',
    'fact_wording': 'wrongdoing is stated as fact but no cited source reports an outcome: say who alleges it (a complaint, a filing, a news report) and that it is an allegation, or delete it',
    'no_citation': 'the sentence cites no stored source: cite one that says it, or delete the sentence',
    'year_unsupported': 'a year in the sentence is not in the text of the sources it cites: state only years the cited source shows, or drop the year',
    'amount_unsupported': 'a dollar amount is not in the cited sources\' text: state only amounts the cited source shows, or drop it',
    'weak_source': 'a cited source is a social, listing or directory page: cite a court record, regulator, securities filing or recognised news outlet, or delete the sentence',
    'outcome_unsupported': 'the sentence states an outcome (settled, verdict, awarded, found liable, ruled) but no cited source says one: say it is an allegation or filing, or delete it',
    'defendant_differs': 'the sentence names the defendant by a name that is not the employer\'s own (subsidiary, division, agency, a hospital of the system): name the employer only when the cited source does, or delete the sentence',
    'withdrawn_as_decided': 'the cited record is titled a withdrawal: say the claim was withdrawn, not decided or ruled on',
    'undated_claim_wrong': 'the sentence calls its source undated but a cited source carries a date: state the date the source gives',
    'source_mislabelled': 'the sentence calls the source a court docket, record or opinion but the cited page is an aggregator (PacerMonitor, Casemine, Quimbee ...): say "a docket listing on PacerMonitor" (name what it is) or cite the court\'s own record',
    'law_firm_notice': 'a cited source is a plaintiffs\' law firm\'s solicitation or investor notice: cite the court record or a neutral outlet, or delete the sentence',
    'outlet_mismatch': 'the sentence names an outlet (according to a ... report) that is not among the cited sources: name the outlet that holds the fact, or cite it',
    'filing_year_unsupported': 'the sentence dates the case by a year but no cited source shows the filing in that year: give the year the source states for the event (a ruling or decision year), not as the filing year',
    'month_unsupported': 'a month named in the sentence is not in the cited sources\' text: state only the dates the cited source shows (a year alone, or none), or delete the sentence',
    'ranking_unsupported': 'the sentence ranks the matter (its gravest / largest / most serious ...) and no cited source says so: describe the case without the ranking',
    'law_unsupported': 'a named law or statute is not in the cited sources\' text: name only the law the source names, or describe the claim without it',
    'court_unsupported': 'a court named in the sentence is not in the cited sources\' text: name only the court the source names, or drop it',
    'stage_exceeds_source': 'the sentence reports a later stage or a firmer result than the cited sources show (an allegation or pending case written as settled, ruled or found): state the stage the source states',
    'outcome_type_differs': 'the sentence states a kind of outcome (settlement, dismissal, liability finding, conviction, penalty) the cited sources do not show: state the outcome the source states',
    'allegation_differs': 'the sentence names a kind of wrongdoing (theft, fraud, abuse, death, discrimination ...) the cited sources do not name: use the source\'s own wording of the allegation',
    'allegation_stated_as_fact': 'the cited sources only report an allegation or filing but the sentence states the wrongdoing as fact: say who alleges it',
    'party_unsupported': 'the sentence names a party (a class, shareholders, employees, customers, patients, an agency such as the EEOC) the cited sources do not: name only the parties the source names',
    'party_role_differs': 'the sentence has the employer as plaintiff or defendant the other way round from the cited sources: state the employer\'s role as the source does',
    'admission_unsupported': 'the sentence says a party admitted, acknowledged, conceded or pleaded guilty but no cited source reports an admission: say who alleges or reports it, not that the party admitted it',
}


ORGWORDS = set('healthcare hospice clinic clinics pharmacy labs laboratories bros brothers motors airlines airways stores foods resorts casino hotel hotels capital financial energy power electric gas water media entertainment communications telecom specialty senior living care homes housing realty properties development construction contractors management consulting solutions products international global worldwide inc llc ltd corp corporation company co district hospital city county state states university college department health bank school association union system center centre foundation board commission services authority council office group court agency america american united national people commonwealth government federal secretary attorney trust church institute society hospitals schools township village town public regional community medical education partners holdings enterprises industries systems technologies insurance mutual fund network tribe pueblo nation band indian reservation ministry republic kingdom province municipality authority corporation plc gmbh sa ag'.split())
CAPTION = re.compile(r"(?<![\w'])((?:[A-Z][a-zA-Z'’-]+)(?: (?:[A-Z]\.|[A-Z][a-zA-Z'’-]+)){0,2}) (?:v\.|vs\.?|v) ([A-Z][\w.&'’-]*(?: [A-Z\w.&'’-]+){0,3})")
FACT = re.compile(r'\b(violated|committed|illegally|unlawfully|retaliated against|discriminated against|defrauded|misappropriated|embezzled|stole|bribed|falsified|concealed)\b', re.I)
HEDGE = re.compile(r'\b(alleg\w*|claims?|claimed|claiming|unproven|reportedly|accus\w*|complaint|filed|sued|suit|lawsuit|plaintiffs?|charges?|charged|petition|seeks?|sought|says|said|reports?|reported)\b', re.I)


def individual_caption(bare):
    for m in CAPTION.finditer(bare):
        left = m.group(1)
        before = bare[max(0, m.start() - 12):m.start()].lower()
        if before.rstrip().endswith(('of', 'the', 'and')):
            continue
        words = [w.strip('.,').lower() for w in left.split()]
        if any(w in ORGWORDS for w in words) or left.upper() == left or left in ('Doe', 'Roe', 'Jane Doe', 'John Doe', 'Does', 'Smith' if False else ''):
            continue
        if words[0] in ('doe', 'roe', 'united', 'state', 'people'):
            continue
        if len(words) >= 3 or len(words) == 1 or (len(words) == 2 and not any(w in ORGWORDS for w in words)):
            return True
    return False


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage', 'url', 'domain', 'date', 'published')).lower()


def _norm(x):
    return re.sub(r'[^a-z0-9]+', ' ', x.lower()).strip()


DEFENDANT = re.compile(r"(?:against|sued|sues|names|suing)\s+(?:the\s+)?((?:[A-Z][\w.&'’-]*)(?:\s+(?:of|for|and|the|&|de|la)?\s*[A-Z][\w.&'’-]*){0,5})")


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
# FIDELITY (the owner, 2026-12-01: "add some new tests to step 5 that make sure that lawsuits haven't subtly modified the claims of the lawsuit. An example: 'sued for alleged wage violations' into
# 'found guilty of wage theft'. Lawsuits should be broken down into: parties involved, allegations, date, and stage / result & compared. Any mismatches should be flagged.")
# decompose(text) breaks a lawsuit passage into {parties, allegations, dates, stage, outcomes}; compare(sentence_facts, source_facts) lists the mismatches. The sentence side uses NARROW wording (what the
# sentence asserts), the source side BROAD wording (everything the cited sources could be saying), so a flag means the sentence says something the sources do not. Dates are compared by the existing
# year_unsupported / month_unsupported / filing_year_unsupported rules; the parties' identity by the case log and defendant_differs.
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
FIDELITY_RULES = ('stage_exceeds_source', 'outcome_type_differs', 'allegation_differs', 'allegation_stated_as_fact', 'party_unsupported', 'admission_unsupported')      # enforced; party_role_differs is advisory (compare(advisory=True))
# The owner, 2026-12-01 (second ask): the same comparison for EVERY negative claim, not only lawsuits ("accused of alleged wage violations" -> "admitted they were guilty of wage theft"): the sentences of the
# summaries that state an admission, allegation, breach, fine, recall, investigation, injury ... (style_rules.SERIOUS_TRIGGER) and are not lawsuit sentences are decomposed and compared with their cited sources
# the same way (negative_audit / negative_drop; step 5 check "negative claims keep the claims of their sources"). An ADMISSION is a stage of its own: the sentence may say a party admitted, acknowledged,
# conceded, confessed or pleaded guilty only when a cited source says so (rule admission_unsupported).
ADMISSION_NARROW = r"\b(?:admit(?:s|ted)? (?:to|that|it|they|he|she|guilt|wrongdoing|responsibility|liability|fault|having|the (?:error|mistake|breach|failure))|acknowledg(?:ed|es) (?:that|the (?:breach|error|mistake|failure|attack|incident)|its (?:role|fault|failure|mistakes?)|wrongdoing|responsibility|failures?)|conceded|concedes|confess(?:ed|es)|accepted (?:responsibility|blame|liability)|pleaded guilty|pled guilty|apologi[sz]ed)\b"
ADMISSION_BROAD = r"\b(?:admit\w*|admission\w*|acknowledg\w+|conced\w+|confess\w*|accept\w* (?:responsib\w+|blame|liab\w+)|pleaded guilty|pled guilty|guilty plea|apologi[sz]\w+|no contest|nolo contendere|did not contest|does not contest|took responsib\w+|owned up)\b"
STAGE_NAMES = ['allegation or filing', 'pending or on appeal', 'settled or dismissed', 'judgment or finding']

STAGE_NARROW = [      # (stage, regex): what the SENTENCE asserts; the highest wins
    (3, r"\b(?:found (?:liable|guilty|responsible)|held liable|guilty|convicted|conviction|verdict|jury (?:awarded|found)|awarded|judgment (?:against|for|in favor)|ruled (?:against|in favor|that)|ordered to pay|sentenced|fined|upheld|affirmed)\b"),
    (2, r"\b(?:settled|agreed to (?:pay|settle)|reached a settlement|settlement agreement|was settled|consent decree|(?:case|suit|claim|claims|lawsuit|action|complaint|charges?|petition|appeal|proceedings?) (?:was|were|is|are|had been|have been|being) dismissed|dismissed (?:the|a|an|its|their) (?:case|suit|claim|claims|lawsuit|action|complaint|charges?|petition|appeal)|dismissed with|dismissal (?:of|with) (?:the |a )?(?:case|suit|claim|action|complaint|lawsuit|prejudice)|was withdrawn|withdrew (?:the|its|their|a)|struck out|vacated)\b"),
    (1, r"\b(?:appealed|appeal|pending|ongoing|preliminary approval|tentative(?:ly)?|proposed settlement|trial|hearing|remanded|certified|investigat\w+|probe[ds]?|inquiry|under review)\b"),
    (0, r"\b(?:alleg\w*|claims?|claimed|complaint|filed|sued|suing|suit|lawsuit|plaintiffs?|accus\w*|charged|seeks?|sought|petition|class action)\b"),
]
STAGE_BROAD = [
    (3, r"\b(?:found|finds|liable|guilty|convicted|conviction|verdict|jury|awarded|judg(?:e)?ment|ruled|ruling|decided|decision|held|ordered|sentenced|fined|fines|fine|penalt\w+|upheld|affirmed|reversed|granted|denied|rejected|opinion|determined|concluded)\b"),
    (2, r"\b(?:settle\w*|agree[sd]? to (?:pay|settle|resolve)|to resolve|will pay|consent decree|dismiss\w*|withdr\w+|struck|vacat\w+|discontinu\w+|conciliation|resolved)\b"),
    (1, r"\b(?:appeal\w*|pending|ongoing|preliminary|tentative\w*|proposed|trial|hearing|remand\w*|certif\w+|motion|oral argument|briefing|investigat\w+|probe[ds]?|inquir\w+|looking into|under review)\b"),
    (0, r"\b(?:alleg\w*|claims?|claimed|complaint|filed|sued|suing|suit|lawsuit|plaintiffs?|accus\w*|charged|seeks?|sought|petition|class action|defendants?|v\.|vs\.?)\b"),
]
OUTCOME_TYPES_NARROW = {      # the outcome TYPE the sentence states -> sentence wording
    'settlement': r"\b(?:settled|agreed to (?:pay|settle)|reached a settlement|settlement agreement|was settled|consent decree)\b",
    'dismissal': r"\b(?:(?:case|suit|claim|claims|lawsuit|action|complaint|charges?|petition|appeal|proceedings?) (?:was|were|is|are|had been|have been|being) dismissed|dismissed (?:the|a|an|its|their) (?:case|suit|claim|claims|lawsuit|action|complaint|charges?|petition|appeal)|dismissed with|dismissal (?:of|with) (?:the |a )?(?:case|suit|claim|action|complaint|lawsuit|prejudice)|was withdrawn|withdrew (?:the|its|their|a)|struck out|thrown out)\b",
    'liability': r"\b(?:found (?:liable|responsible)|held liable|verdict|jury (?:awarded|found)|judgment (?:against|for|in favor)|ruled (?:against|in favor))\b",
    'conviction': r"\b(?:convicted|conviction|found guilty|pleaded guilty|pled guilty|sentenced)\b",
    'penalty': r"\b(?:fined|ordered to pay|civil penalty|penalized|penalised)\b",
    'recall': r"\b(?:recalled (?:its|the|a|an|\d|all|more|over|about|nearly)|(?:voluntary|product|vehicle|safety|batch) recalls?|recall notice|issued a recall|recall of)\b",
}
OUTCOME_TYPES_BROAD = {
    'settlement': r"\b(?:settle\w*|agree[sd]? to (?:pay|settle|resolve)|to resolve|will pay|consent decree|conciliation|resolved)\b",
    'dismissal': r"\b(?:dismiss\w*|withdr\w+|struck out|thrown out|discontinu\w+|nolle|quash\w*)\b",
    'liability': r"\b(?:liab\w+|verdict|jury|judg(?:e)?ment|ruled|ruling|found|held|awarded|decision|opinion|determined)\b",
    'conviction': r"\b(?:convict\w+|guilty|plea\w*|pleaded|pled|sentenc\w+|indict\w+)\b",
    'penalty': r"\b(?:fine[ds]?|penalt\w+|ordered to pay|pay(?:ment)? of|civil penalty|forfeit\w*|sanction\w*|cit(?:ed|ation)s?)\b",
    'recall': r"\b(?:recall\w*|withdraw\w+|safety notice|market withdrawal|field correction)\b",
    'investigation': r"\b(?:investigat\w+|probe[ds]?|inquir\w+|audit\w*|examin\w+|review\w*|inspect\w+|looking into|scrutin\w+)\b",
}
ALLEGATION_FAMILIES = {      # strong allegation terms: (the sentence's wording, the wording the sources must hold for the same claim)
    'theft': (r"\b(?:theft|stole|stolen|steal\w*|larceny)\b", r"\b(?:theft|stole|stolen|steal\w*|larceny|taking money|took money)\b"),
    'fraud': (r"\b(?:fraud\w*|defraud\w*|deceptive|scheme to)\b", r"\b(?:fraud\w*|defraud\w*|false claims|deceptive|deceit\w*|misrepresent\w*|scheme|false statements?)\b"),
    'embezzlement': (r"\b(?:embezzl\w+|misappropriat\w+)\b", r"\b(?:embezzl\w+|misappropriat\w+|diverted)\b"),
    'bribery': (r"\b(?:brib\w+|kickbacks?|corrupt\w*)\b", r"\b(?:brib\w+|kickbacks?|corrupt\w*|illegal payments?)\b"),
    'racketeering': (r"\b(?:racketeer\w*|RICO|criminal conspiracy)\b", r"\b(?:racketeer\w*|RICO|conspir\w+)\b"),
    'price-fixing': (r"\b(?:price[- ]fixing|antitrust|monopol\w+|collu\w+)\b", r"\b(?:price[- ]fixing|antitrust|monopol\w+|collu\w+|anticompetitive|Sherman Act|restraint of trade)\b"),
    'assault': (r"\b(?:assault\w*|battery|rape|molest\w+|sexual(?:ly)? abus\w+|sexual assault)\b", r"\b(?:assault\w*|battery|rape|molest\w+|sexual(?:ly)? abus\w+|sexual misconduct|sexual contact)\b"),
    'death': (r"\b(?:wrongful death|manslaughter|homicide|killed|killing|died|death of)\b", r"\b(?:death|died|dying|killed|killing|fatal\w*|homicide|manslaughter|deceased|decedent)\b"),
    'trafficking': (r"\b(?:trafficking|forced labor|forced labour|slavery)\b", r"\b(?:traffick\w+|forced labo\w+|slavery|peonage)\b"),
}
AGENCIES = r"\b(?:EEOC|Equal Employment Opportunity Commission|Department of Justice|DOJ|Department of Labor|DOL|Attorney General|FTC|Federal Trade Commission|SEC|Securities and Exchange Commission|OSHA|NLRB|National Labor Relations Board|CFPB|EPA|Environmental Protection Agency|Department of Education|HHS|Department of Health)\b"
AGENCY_ALIAS = {'equal employment opportunity commission': 'EEOC', 'department of justice': 'DOJ', 'federal trade commission': 'FTC', 'securities and exchange commission': 'SEC', 'national labor relations board': 'NLRB',
                'environmental protection agency': 'EPA', 'department of health': 'HHS', 'department of labor': 'DOL'}
PLAINTIFF_ROLES = {      # a plaintiff-type word in the sentence must have its family in the sources
    'shareholder': (r"\b(?:shareholders?|stockholders?)\b", r"\b(?:shareholders?|investors?|stockholders?|securities)\b"),
}      # (only the roles whose absence from a source is a reliable signal: the sources' excerpts are short, so employee / customer / patient words are too often just cut off)
_FID_RX = {}


def _rx(p):
    r = _FID_RX.get(p)
    if r is None:
        r = _FID_RX[p] = re.compile(p, re.I)
    return r


def _stage(text, table):
    best = -1
    for st, p in table:
        if _rx(p).search(text):
            best = max(best, st)
    return best


_DECOMPOSED = {}


def decompose(text, narrow=True, employer_name=None):      # speed only (optimize go green, 2026-12-03): remembered per process by (text, side, employer name); a pure function of those, and the callers only read the result (the same sources are decomposed again for each of an employer's sentences that cites them)
    k = (text, narrow, employer_name)
    r = _DECOMPOSED.get(k)
    if r is None:
        if len(_DECOMPOSED) > 3000:
            _DECOMPOSED.clear()
        r = _DECOMPOSED[k] = _decompose(text, narrow, employer_name)
    return r


def _decompose(text, narrow=True, employer_name=None):
    """A lawsuit passage broken down: {parties: {plaintiff_types, agencies, employer_role}, allegations: [...], dates: {years, months}, stage: 0-3 (-1: none), outcomes: [...]}.
    narrow=True reads a SUMMARY sentence (what it asserts), narrow=False the cited SOURCES' text (everything they could be saying)."""
    ot = OUTCOME_TYPES_NARROW if narrow else OUTCOME_TYPES_BROAD
    parties = {'plaintiff_types': sorted(k for k, (n_, b_) in PLAINTIFF_ROLES.items() if _rx(n_ if narrow else b_).search(text)),
               'agencies': sorted({AGENCY_ALIAS.get(m.group(0).lower(), m.group(0).upper()) for m in _rx(AGENCIES).finditer(text)})}
    if employer_name:
        import lawsuit_haiku as _LH
        toks = [t for t in _LH._tokens(employer_name) if len(t) >= 3]
        low = text.lower()
        if toks:
            esc = '|'.join(re.escape(t) for t in toks)
            if narrow:
                parties['employer_role'] = ('plaintiff' if re.search(r"^(?:(?:in|on|since|by)\s+[\w ,]{0,24}?\d{4},?\s+)?(?:the\s+)?[\w'’&.-]{0,18}\s?(?:" + esc + r")[\w'’&. -]{0,22}?\s(?:sued|sues|filed (?:a )?(?:lawsuit|suit|complaint|claim)|brought (?:a )?(?:lawsuit|suit)|is suing)\b", low) else
                                            'defendant' if re.search(r"\b(?:against|sued|sues|suing)\b[\w'’ .&,-]{0,40}?(?:" + esc + r")|(?:" + esc + r")[\w'’ .&,-]{0,30}?\b(?:was sued|is sued|faces|faced|settled|agreed to pay|was fined|was ordered)\b", low) else None)
            else:
                parties['employer_role'] = ('defendant' if re.search(r"\b(?:against|defendants?|v\.|vs\.?|respondents?)\b[\w'’ .&,/-]{0,60}?(?:" + esc + r")|(?:" + esc + r")[\w'’ .&,/-]{0,40}?\b(?:defendants?|respondents?|appellees?)\b", low) else
                                            'plaintiff' if re.search(r"(?:" + esc + r")[\w'’ .&,/-]{0,40}?\b(?:plaintiffs?|petitioners?|appellants?)\b", low) else None)
    return {'parties': parties,
            'allegations': sorted(k for k, (n_, b_) in ALLEGATION_FAMILIES.items() if _rx(n_ if narrow else b_).search(text)),
            'dates': {'years': sorted(set(YEAR.findall(text))), 'months': sorted({m.group(1).lower() for m in MONTH.finditer(text)})},
            'stage': _stage(text, STAGE_NARROW if narrow else STAGE_BROAD),
            'admission': bool(_rx(ADMISSION_NARROW if narrow else ADMISSION_BROAD).search(text)),
            'outcomes': sorted(k for k, p in ot.items() if _rx(p).search(text))}


def compare(sent, src, bare='', advisory=False, neg=False):
    """The mismatches between a sentence's decomposition and its cited sources' as [(code, reason)], codes from FIDELITY_RULES (advisory=True adds the employer's plaintiff / defendant role).
    neg=True is the NEGATIVE-CLAIM mode (sentences that are not lawsuit sentences): only the comparisons that mean something for a claim of wrongdoing and its source are kept: the admission, the stage, the kind of
    outcome, and an allegation worded more gravely than the allegation the source reports (a source at the allegation / pending stage; killings and other plain events stated as fact are not allegations)."""
    out = []
    s_st, c_st = sent['stage'], src['stage']
    if s_st >= 2 and c_st >= 0 and c_st < s_st:
        out.append(('stage_exceeds_source', f'the sentence reports stage {s_st} ({STAGE_NAMES[s_st]}) but the cited sources only reach stage {c_st} ({STAGE_NAMES[c_st]})'))
    for o in sent['outcomes']:
        if o not in src['outcomes'] and c_st >= 0:
            out.append(('outcome_type_differs', f'the sentence states a {o} but the cited sources show none ({", ".join(src["outcomes"]) or "no outcome"})'))
            break
    for a in sent['allegations']:
        if a not in src['allegations'] and (not neg or (a != 'death' and 0 <= c_st <= 1)):
            out.append(('allegation_differs', f'the sentence names {a} but the cited sources do not'))
            break
    if neg:
        if sent.get('admission') and not src.get('admission'):
            out.append(('admission_unsupported', 'the sentence says a party admitted, acknowledged, conceded or pleaded guilty but the cited sources contain no admission'))
        return [x for x in out if x[0] in ('stage_exceeds_source', 'outcome_type_differs', 'allegation_differs', 'admission_unsupported')]
    if s_st <= 0 and c_st <= 0 and FACT.search(bare) and not HEDGE.search(bare) and not re.search(r'\b(?:case|court|defendants?|docket|suing|named|names|lists?)\b', bare, re.I):
        out.append(('allegation_stated_as_fact', 'the cited sources only report an allegation or filing; the sentence states the wrongdoing as fact'))
    if sent.get('admission') and not src.get('admission'):
        out.append(('admission_unsupported', 'the sentence says a party admitted, acknowledged, conceded or pleaded guilty but the cited sources contain no admission'))
    for r in sent['parties']['plaintiff_types']:
        if r not in src['parties']['plaintiff_types']:
            out.append(('party_unsupported', f'the sentence names a {r} party the cited sources do not'))
            break
    else:
        for ag in sent['parties']['agencies']:
            if not any(ag in x or x in ag for x in src['parties']['agencies']):
                out.append(('party_unsupported', f'the sentence names {ag}, which the cited sources do not'))
                break
    sr, cr = sent['parties'].get('employer_role'), src['parties'].get('employer_role')
    if advisory and sr and cr and sr != cr:      # advisory only (the fidelity / decompose output): a plaintiff / defendant role read from a short excerpt's caption is too unreliable to drop a sentence on
        out.append(('party_role_differs', f'the sentence has the employer as {sr} but the cited sources have it as {cr}'))
    return out


def fidelity_for(sentence, cited, employer_name=None):
    """The fidelity codes (compare) for a sentence against the text of the sources it cites (sources with English text only); used by rules_for."""
    bare = L.CITATION.sub('', sentence)
    blob = ' '.join(_text(s) for s in cited)
    if not english(blob):
        return []
    return [code for code, _why in compare(decompose(bare, True, employer_name), decompose(blob, False, employer_name), bare)]


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
# DETAIL RULES (the owner, 2026-12-02: make step 4 rules for the errors the Haiku / Sonnet reviewers catch; kind "detail": the sentence misstates a figure or a stage of its cited source).
# Verified by hand against the stored sources: a head-count / percentage with no match in the cited text (761 staff, 2%, 9,000 cases), a figure that sits only in a cited source other than the one the
# sentence names ("according to a X page [1][2]" with the number only in [2]), and a planned layoff written as done (the source: "is laying off 104 staff"). Each is decided by code and the sentence is DROPPED.
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
COUNT_NOUNS = r'(?:employees?|staff(?: members?)?|workers?|teachers?|nurses?|people|persons?|patients?|students?|positions?|jobs?|members|victims|children|residents|customers|cases|individuals|firefighters|officers|inmates|drivers|pedestrians|physicians|doctors|faculty|personnel|households|users|accounts|records|deaths|injuries|lawsuits|complaints|plaintiffs|claims|contracts|campuses|schools|stores|plants|facilities)'
FIGURE = re.compile(r'(?<![\w$.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(\s?(?:million|thousand))?(\s?(?:%|per ?cent))?\s+(?:[a-z-]+\s+){0,2}?' + COUNT_NOUNS + r'\b', re.I)
PERCENT = re.compile(r'(?<![\w$.,])(\d+(?:\.\d+)?)\s?(?:%|per ?cent)', re.I)
ATTRIB = re.compile(r"according to (?:an?|the|its|their)?\s*([A-Za-z0-9][\w.&'’-]*(?:\s+[A-Za-z0-9][\w.&'’-]*){0,3}?)\s+(?:report|article|story|page|release|notice|filing|news|piece|statement)\b")
PAST_CUT = re.compile(r'\b(?:laid off|let go|were cut|was cut|eliminated|terminated|fired|dismissed|dismissals|redundan|job cuts|cut \d)', re.I)
PLAN_CUT = re.compile(r'\b(?:proposed|proposes|proposing|voted to|votes to|vote to|considering|could|may)\s+(?:lay off|cut|eliminate|reduce|slash)\b', re.I)      # future / intent only: the news idiom "is laying off 48" reports a layoff that was announced and carried out
DONE_CUT = re.compile(r'\b(?:laid off|let go|cut|eliminated|fired)\s+(?:(?:about|around|nearly|over|more than|approximately|roughly|at least|some)\s+)?\d|\d[\d,]*\s+(?:[a-z-]+\s+){0,3}(?:were |was )?(?:laid off|let go|cut|eliminated)\b', re.I)
PLAN_WORDS = re.compile(r'\b(?:plans?|planned|planning|proposed|proposal|will|would|expects?|expected|could|may|might|considering|intends?|set to|to be|voted to|notices?)\b', re.I)


NUMWORDS = dict(zip(range(1, 21), 'one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split()))
NUMWORDS.update({30: 'thirty', 40: 'forty', 50: 'fifty', 60: 'sixty', 70: 'seventy', 80: 'eighty', 90: 'ninety', 100: 'hundred'})


def _num_in(blob_digits, raw):
    d = raw.replace(',', '')
    if d.isdigit() and int(d) in NUMWORDS and re.search(r'\b' + NUMWORDS[int(d)] + r'\b', blob_digits):
        return True      # "Twenty employees" in the source, "20 of its employees" in the sentence
    return bool(d) and re.search(r'(?<![\d.])' + re.escape(d) + r'(?![\d])', blob_digits) is not None


def detail_rules(bare, cited, blob):
    """The detail codes a sentence breaks against the sources it cites: figure_unsupported, figure_other_source, planned_as_done."""
    out = []
    if not english(blob) or len(blob) < 300:      # a stub or foreign page: nothing is compared
        return out
    bd = blob.replace(',', '')
    figs = []
    for m in FIGURE.finditer(bare):
        raw = m.group(1)
        if YEAR.fullmatch(raw) and not m.group(2) and not m.group(3):
            continue      # a year before a noun ("2026 cases") is a date, not a count
        figs.append(raw)
    for m in PERCENT.finditer(bare):
        figs.append(m.group(1))
    missing = [f for f in figs if not _num_in(bd, f)]
    # an excerpt cut off (the stored text is trimmed to a few hundred characters) cannot show the figure: only sentences whose every cited source is long enough to be a real excerpt are judged
    if missing and all(len(_text(c)) >= 350 for c in cited):
        out.append('figure_unsupported')
    elif figs and len(cited) >= 2:
        am = ATTRIB.search(bare)
        if am:
            toks = [t for t in _norm(am.group(1)).split() if len(t) >= 3 and t not in ('the', 'and', 'news', 'times', 'post', 'local', 'report', 'com', 'org', 'net', 'www', 'gov', 'edu')]
            named = [c for c in cited if toks and any(t in _norm(' '.join(str(c.get(f) or '') for f in ('domain', 'url', 'title'))) for t in toks)]
            others = [c for c in cited if c not in named]
            if named and others:
                nb = ' '.join(_text(c) for c in named).replace(',', '')
                ob = ' '.join(_text(c) for c in others).replace(',', '')
                if any(not _num_in(nb, f) and _num_in(ob, f) for f in figs) and all(len(_text(c)) >= 350 for c in named):
                    out.append('figure_other_source')
    if DONE_CUT.search(bare) and re.search(r'\d', bare) and not PLAN_WORDS.search(bare) and PLAN_CUT.search(blob) and not PAST_CUT.search(blob):
        out.append('planned_as_done')
    return out


MESSAGES.update({
    'figure_unsupported': 'a number of people, jobs, cases or a percentage in the sentence is not in the cited sources\' text: state only the figures the cited source shows (a figure you computed yourself is not the source\'s), or drop it',
    'figure_other_source': 'a figure in the sentence sits only in a cited source other than the one the sentence names ("according to a X page"): name the source that holds each figure, or split the sentence',
    'planned_as_done': 'the cited sources report only a proposal or a vote to cut (proposed, voted to lay off, could cut) but the sentence says the cut happened: say it was proposed or voted, as the source does',
})


def rules_for(sentence, sources_by_n, employer_name=None):
    """The rule codes this sentence fails (empty: passes)."""
    out = []
    nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
    cited = [sources_by_n[n] for n in nums if n in sources_by_n]
    if not cited:
        return ['no_citation']
    blob = ' '.join(_text(s) for s in cited)
    nblob = _norm(blob)
    bare = L.CITATION.sub('', sentence)
    for y in set(YEAR.findall(bare)):
        if y not in blob:
            out.append('year_unsupported')
            break
    for a in set(AMOUNT.findall(bare)):
        digits = re.sub(r'[^\d.]', '', a.split()[0].replace('$', ''))
        if digits and digits not in blob.replace(',', ''):
            out.append('amount_unsupported')
            break
    if W.STRONG.search(bare) and any(weak_host(s) for s in cited):
        out.append('weak_source')
    if OUTCOME.search(bare) and english(blob) and not OUTCOME_BLOB.search(blob):
        out.append('outcome_unsupported')
    for m in COURT.finditer(bare):
        if english(blob) and _norm(m.group(1)) not in nblob:
            out.append('court_unsupported')
            break
    if employer_name:
        import lawsuit_haiku as _LH
        dm = DEFENDANT.search(bare)
        pre = bare[:dm.start()].lower() if dm else ''
        own_first = bool(dm) and any(t in pre for t in _LH._tokens(employer_name))      # the employer is named BEFORE "against ...": it is the plaintiff (or the subject), not the defendant
        if dm and not own_first and len(dm.group(1).split()) <= 6 and not re.match(r'(?:the )?(?:company|employer|district|university|hospital|school|city|county|state|department|agency|organi[sz]ation)\b', dm.group(1), re.I) and not _LH.name_matches(employer_name, dm.group(1)):
            out.append('defendant_differs')
    if re.search(r'\b(?:decided|decision|ruled|ruling|found|held)\b', bare, re.I) and any(re.search(r'\bwithdr(?:awal|awn)\b|\bstruck out\b', str(c.get('title') or ''), re.I) for c in cited):
        out.append('withdrawn_as_decided')
    if COURT_LABEL.search(bare) and any(any(h in (str(c.get('url') or '') + ' ' + str(c.get('domain') or '')).lower() for h in AGGREGATOR_HOSTS) for c in cited):
        out.append('source_mislabelled')
    if LAW_FIRM.search(blob) and W.STRONG.search(bare):
        out.append('law_firm_notice')
    om = OUTLET.search(bare)
    if om and english(blob):
        toks = [t for t in _norm(om.group(1)).split() if len(t) >= 3 and t not in ('the', 'and', 'court', 'news', 'times', 'post', 'local')]
        hay = _norm(' '.join(str(c.get('domain') or '') + ' ' + str(c.get('url') or '') + ' ' + str(c.get('title') or '') for c in cited))
        if toks and not any(t in hay for t in toks):
            out.append('outlet_mismatch')
    fy = FILING_YEAR.search(bare)
    if fy and english(blob):
        yr = fy.group(1)
        if not re.search(r'(?:filed|filing|commenced|brought|sued|complaint)[^.]{0,80}\b' + yr + r'\b|\b' + yr + r'\b[^.]{0,60}(?:filed|filing|complaint|sued)', blob):
            out.append('filing_year_unsupported')
    if english(blob):
        _months = ' '.join(['january february march april may june july august september october november december'.split()[int(d_[5:7]) - 1] for d_ in (str(c.get('date') or '')[:10] for c in cited) if re.match(r'\d{4}-(0[1-9]|1[0-2])', d_)])
        for m in set(x.group(1).lower() for x in MONTH.finditer(bare)):
            if m not in blob and m not in _months:
                out.append('month_unsupported')
                break
        rk = RANKING.search(bare)
        if rk and rk.group(1).lower().split()[0] not in blob:
            out.append('ranking_unsupported')
        for lw in set(x.group(1) for x in LAW.finditer(bare)):
            if _norm(lw) not in nblob:
                out.append('law_unsupported')
                break
    if individual_caption(bare):
        out.append('individual_caption')
    if FACT.search(bare) and not HEDGE.search(bare) and english(blob) and not OUTCOME_BLOB.search(blob):
        out.append('fact_wording')
    out.extend(detail_rules(bare, cited, blob))
    out.extend(fidelity_for(sentence, cited, employer_name))      # parties, allegations, dates and stage / result against the cited sources' (FIDELITY_RULES, 2026-12-01)
    return out


_SRC = {}


def _lr_one(row):
    """The rules one lawsuit sentence breaks (a worker process; each worker keeps the sources it has loaded)."""
    sha, key, field, sentence = row
    if 'sdb' not in _SRC or _SRC.get('pid') != os.getpid():
        _SRC.clear()
        _SRC['pid'] = os.getpid()
        _SRC['sdb'] = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    if key not in _SRC:
        s, _ = F.sources_of(_SRC['sdb'], key)
        _SRC[key] = {int(a.get('n', 0)): a for a in s}
        _r = _SRC['sdb'].execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        _SRC[key + '|name'] = (_r[0] if _r and _r[0] else key)
    return rules_for(sentence, _SRC[key], _SRC.get(key + '|name'))


def audit(scan_first=True):
    """Optimised 2026-11-16 (owner: go green as fast as possible): the sentences are checked in chunks of 100 in worker processes; a chunk with no finding is remembered for 30 minutes (chunkmemo.py)."""
    import chunkmemo as CM
    if scan_first:
        W.scan()
    db = W.conn()
    cases = {sha: json.loads(p) for sha, p in db.execute('SELECT sha, parties FROM lawsuit_cases')}
    srows = sorted(db.execute('SELECT sha, key, field, sentence FROM lawsuit_sentences').fetchall(), key=lambda r: (r[1], r[0]))
    res, examples = {}, {}
    n = len(srows)
    out, _st = CM.run('lawsuit_rules', srows, _lr_one, lambda r: f'{r[0]}|{r[1]}', lambda bad: not bad, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], epoch_skip=('item_ratings', 'not_fileable'), per_key=True, key_of=lambda r: r[1], stable=True, reach=(__file__, ['_lr_one'], 'lawsuit_rules'))      # reads the stored sources and the sentence, never the judge ratings or the not-fileable marks
    for (sha, key, field, sentence), bad in zip(srows, out):
        if bad:
            res[sha] = bad
            for r in bad:
                examples.setdefault(r, []).append((key, field, sentence[:110]))
    # the same case told twice inside one employer's summaries (the case log's caption): every later sentence fails, the first stands
    seen, order = {}, {'org': 0, 'impact': 1, 'qol': 2}
    rows = sorted(db.execute('SELECT s.sha, s.key, s.field, s.sentence, c.caption FROM lawsuit_sentences s JOIN lawsuit_cases c USING(sha)').fetchall(), key=lambda r: (r[1], order.get(r[2], 3), r[0]))
    for sha, key, field, sentence, caption in rows:
        ck = re.sub(r'[^a-z0-9]', '', (caption or '').lower())[:50]
        if len(ck) < 24 or caption.startswith('No lawsuit'):
            continue
        if (key, ck) in seen:
            res.setdefault(sha, []).append('duplicate_case')
            examples.setdefault('duplicate_case', []).append((key, field, sentence[:110]))
        else:
            seen[(key, ck)] = sha
    return n, res, examples


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
# NEGATIVE CLAIMS (the owner, 2026-12-01, second ask): the fidelity comparison for every negative claim that is not a lawsuit sentence.
# ---------------------------------------------------------------------------------------------------------------------------------------------------------------
NEG_CODES = {'stage_exceeds_source', 'outcome_type_differs', 'allegation_differs', 'admission_unsupported', 'year_unsupported', 'month_unsupported', 'planned_as_done'}      # the comparison kept for negative claims, plus the date the sentence states


def _neg_scan_row(row):
    """The negative-claim sentences of one employer's three summaries (a cited sentence with serious / negative wording that is not a lawsuit sentence and not a review-site line)."""
    import style_rules as SR
    key, o, i, q = row
    out = []
    for field, text in zip(W.FIELDS, (o, i, q)):
        for s in W.ts_split(text):
            if s and L.CITATION.search(s) and SR.SERIOUS_TRIGGER.search(s) and not SR.REVIEWISH.search(s) and not W.is_lawsuit(s):
                out.append((key, field, s))
    return out


def _nf_one(row):
    """The fidelity (and date / amount) codes one negative-claim sentence breaks against its cited sources (a worker process)."""
    key, field, sentence = row
    if 'sdb' not in _SRC or _SRC.get('pid') != os.getpid():
        _SRC.clear()
        _SRC['pid'] = os.getpid()
        _SRC['sdb'] = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    if key not in _SRC:
        s, _ = F.sources_of(_SRC['sdb'], key)
        _SRC[key] = {int(a.get('n', 0)): a for a in s}
        _r = _SRC['sdb'].execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        _SRC[key + '|name'] = (_r[0] if _r and _r[0] else key)
    srcs = _SRC[key]
    bare = L.CITATION.sub('', sentence)
    nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
    cited = [srcs[i] for i in nums if i in srcs]
    if not cited:
        return []
    blob = ' '.join(_text(s) for s in cited)
    out = []
    if english(blob):
        name = _SRC.get(key + '|name')
        out = [code for code, _w in compare(decompose(bare, True, name), decompose(blob, False, name), bare, neg=True)]
    # the date the sentence states (the amount is not compared: negative-claim sentences carry ordinary financial figures): a year LATER than every year the sources contain cannot be the sources' event; a month the sources do not show is
    # auto-corrected by negative_fix (removed, the year stays) as for lawsuits
    yrs, byrs = YEAR.findall(bare), YEAR.findall(blob)
    if yrs and byrs and max(yrs) > max(byrs):
        out.append('year_unsupported')
    if 'month_unsupported' in rules_for(sentence, srcs, _SRC.get(key + '|name')):
        out.append('month_unsupported')
    out.extend(c for c in detail_rules(bare, cited, blob) if c == 'planned_as_done')      # detail rules (2026-12-02): a planned cut (voted to / proposed to) written as done. figure_other_source is NOT applied here: 94 live negative-claim sentences hit it, mostly true facts with a loose attribution, better re-attributed than dropped
    return out


def _neg_scan_signature():
    """Speed only (2026-12-03): the negative-claim scan reads exactly two things of style_rules.py, the SERIOUS_TRIGGER and REVIEWISH patterns, so its chunk memo is keyed on their pattern text (written to work/neg_scan_signature.txt, rewritten only when it changes) instead of the whole file: an edit to any other rule of style_rules.py no longer re-scans every employer. Same decisions: the scan is a function of the row and of these two patterns."""
    import style_rules as SR
    p = HERE / 'work' / 'neg_scan_signature.txt'
    text = f'{SR.SERIOUS_TRIGGER.pattern}\n{SR.SERIOUS_TRIGGER.flags}\n{SR.REVIEWISH.pattern}\n{SR.REVIEWISH.flags}\n'
    try:
        if p.read_text() != text:
            p.write_text(text)
    except OSError:
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
    return str(p)


def negative_rows():
    """[(key, field, sentence)] of every negative-claim sentence of the visible employers (chunks of 100 employers in worker processes, remembered by the summaries' hash)."""
    import chunkmemo as CM
    G = L.visible_grades()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows_in = [(k, o, i, q) for k, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache') if k in G]
    sdb.close()
    res, _st = CM.run('negative_scan', rows_in, _neg_scan_row, lambda r: f'{r[0]}|{r[1]}|{r[2]}|{r[3]}', lambda x: True, max(1, min(6, (os.cpu_count() or 4) - 2)), [_neg_scan_signature(), str(HERE / 'lawsuit_terms.json')], ttl=24 * 3600, use_epoch=False, reach=(__file__, ['_neg_scan_row'], 'negative_scan'))      # speed only (2026-12-03): the code key is what _neg_scan_row reaches in this file, lawsuits.py, lean_db.py and style_rules.py (codesig.deep), not those whole files;      # pure function of the text: not invalidated by the shared inputs that change all day (optimize go green, 2026-12-03)
    return sorted((tuple(r) for part in res for r in part), key=lambda r: (r[0], r[1], r[2]))      # tuples: a remembered chunk comes back from JSON as lists


def negative_audit():
    """(n, res, examples): res = {(key, field, sentence): [codes]} for the negative-claim sentences that change a claim of their sources; examples by code."""
    import chunkmemo as CM
    rows = negative_rows()
    out, _st = CM.run('negative_fidelity', rows, _nf_one, lambda r: f'{r[0]}|{r[1]}|' + hashlib.blake2b(r[2].encode(), digest_size=8).hexdigest(), lambda bad: not bad, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], epoch_skip=('item_ratings', 'not_fileable'), per_key=True, stable=True, reach=(__file__, ['_nf_one'], 'negative_fidelity'))
    res, examples = {}, {}
    for row, bad in zip(rows, out):
        if bad:
            res[row] = bad
            for c in bad:
                examples.setdefault(c, []).append((row[0], row[1], row[2][:110]))
    return len(rows), res, examples


def negative_fix(budget_s=300):
    """The SAFE correction for negative claims (as fix() for lawsuits): a month (and day) the cited sources do not show is removed and the supported year stays; only a sentence the removal makes pass is changed (tool restyle:
    content-preserving, vetted). Returns how many sentences were corrected."""
    import time
    import vet
    import style_rules as SR
    t0 = time.time()
    _n, res, _ex = negative_audit()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    d = sqlite3.connect(str(L.DB), timeout=120)
    by_key = {}
    for (key, field, sentence), bad in res.items():
        if 'month_unsupported' in bad:
            by_key.setdefault(key, []).append((field, sentence))
    n = 0
    for key, items in by_key.items():
        if time.time() - t0 > budget_s:
            break
        sl, _k = F.sources_of(sdb, key)
        srcs = {int(a.get('n', 0)): a for a in sl}
        r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        name = (r_[0] if r_ and r_[0] else key)
        cur = SR._texts(sdb, key)
        if not cur:
            continue
        ups = {}
        for field, sentence in items:
            nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
            blob = ' '.join(_text(srcs[i]) for i in nums if i in srcs)
            def _m(m):
                if m.group(2).lower() in blob or m.group(3) not in blob:
                    return m.group(0)
                return ('in ' if (m.group(1) or '').lower() in ('on', 'in', 'by', 'since', 'from', 'during') else '') + m.group(3)
            fx = re.sub(r'\s{2,}', ' ', MONTH_PHRASE.sub(_m, sentence)).replace(' ,', ',')
            if fx != sentence and sentence in cur.get(field, '') and 'month_unsupported' not in rules_for(fx, srcs, name):
                ups[field] = (ups.get(field) or cur[field]).replace(sentence, fx)
                n += 1
        if ups and not vet.handled(key, dict(ups), 'restyle', sdb):
            for fld, t in ups.items():
                SR._write(sdb, d, key, fld, t)
    return n


def negative_drop(budget_s=600):
    """A negative-claim sentence that still changes a claim of its sources is DROPPED (tool dropdead, as the lawsuit pull: the gap is the writers' work, who add the matter back in the source's own words). Returns how many were dropped."""
    import time
    import vet
    t0 = time.time()
    negative_fix(max(60, budget_s // 2))      # the safe month correction first: a sentence it makes pass stays
    _n, res, _ex = negative_audit()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    by_key = {}
    for (key, field, sentence) in res:
        by_key.setdefault(key, []).append((field, sentence))
    n = 0
    for key, items in by_key.items():
        if time.time() - t0 > budget_s:
            break
        r_ = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r_:
            continue
        cur = {'impact': r_[0] or '', 'org': r_[1] or '', 'qol': r_[2] or ''}
        gone = {}
        for field, sentence in items:
            if field in cur and sentence in cur[field]:
                gone.setdefault(field, []).append(sentence)
        new = {}
        for field, bad in gone.items():
            parts = L.split_sentences(cur[field])
            keep = [x for x in parts if x not in set(bad)]
            if len(keep) < len(parts):
                new[field] = ' '.join(keep)
                n += len(parts) - len(keep)
        if new:
            vet.drop_direct(key, new, sdb, "lawsuit_rules.negative_drop", {(f_, s_): ("negative_claim_changed", "") for f_, ss_ in gone.items() for s_ in ss_})
    return n


def negative_restore(hours=3.0, budget_s=900, dry=False):
    """Puts back negative-claim sentences the first version of the negative-claim pull dropped (the owner, 2026-12-01: "you should restore the sentences you dropped"): that pull compared every amount, month and year
    with the cited source's short excerpt and dropped about 1,270 sentences before the rules were narrowed. The dropped text was not saved, so it is rebuilt from the writers' own logs: the last full field text a cleanup
    stored (cleanup_log.new) and the sentences the writers filed since (addfacts_log, serious_log, whatitdoes_log). A sentence is put back only when it (1) is a negative-claim sentence missing from an employer whose summaries
    changed in the last `hours`, (2) fails the date / amount rules that pull used, (3) passes today's negative-claim rules (a month the sources do not show is removed first, as negative_fix does), and (4) is admitted by the
    normal vetting (tool handfix: dead sources, duplicates, caps and every sentence rule still refuse). Returns (restored, considered, report)."""
    import time
    import vet
    import style_rules as SR
    t0 = time.time()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    d = sqlite3.connect(str(L.DB), timeout=120)
    d.execute('PRAGMA busy_timeout=120000')
    since_ms = int((time.time() - hours * 3600) * 1000)
    keys = [r[0] for r in sdb.execute('SELECT employer_key FROM scraped_employer_cache WHERE updated_at_ms > ?', (since_ms,)).fetchall()]
    kind_field = {'qolrating': 'qol', 'qolfinding': 'qol', 'financial': 'org', 'impactverified': 'impact', 'impactdoeswell': 'impact'}
    restored, considered, report = 0, 0, []
    for key in keys:
        if time.time() - t0 > budget_s:
            break
        cur = SR._texts(sdb, key)
        if not cur:
            continue
        pool = {}      # field -> [sentence] (last cleanup text first, then what the writers filed)
        seen_f = set()
        for fld, text in d.execute('SELECT field, new FROM cleanup_log WHERE key = ? ORDER BY id DESC', (key,)).fetchall():
            if fld in cur and fld not in seen_f:
                seen_f.add(fld)
                pool.setdefault(fld, []).extend(L.split_sentences(text or ''))
        for kind, sent in d.execute('SELECT kind, sentence FROM addfacts_log WHERE key = ?', (key,)).fetchall():
            if kind_field.get(kind):
                pool.setdefault(kind_field[kind], []).append(sent)
        for (sent,) in d.execute('SELECT sentence FROM serious_log WHERE key = ?', (key,)).fetchall():
            pool.setdefault('org', []).append(sent)
        for (sent,) in d.execute('SELECT sentence FROM whatitdoes_log WHERE key = ?', (key,)).fetchall():
            pool.setdefault('impact', []).append(sent)
        if not pool:
            continue
        sl, _k = F.sources_of(sdb, key)
        srcs = {int(a.get('n', 0)): a for a in sl}
        r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        name = (r_[0] if r_ and r_[0] else key)
        import style_rules as _SR
        ups, addmap = {}, {}
        for fld, sents in pool.items():
            have = [re.sub(r'\s+', ' ', x).strip() for x in L.split_sentences(cur[fld])]
            heads = {x[:60] for x in have}
            adds = []
            for s in sents:
                s = re.sub(r'\s+', ' ', s or '').strip()
                if len(s) < 40 or not L.CITATION.search(s) or s in have or s[:60] in heads or s in adds:
                    continue
                if not _SR.SERIOUS_TRIGGER.search(s) or _SR.REVIEWISH.search(s) or W.is_lawsuit(s):
                    continue      # a negative-claim sentence (as _neg_scan_row defines it); lawsuit sentences were dropped on purpose by the lawsuit rules
                considered += 1
                codes = rules_for(s, srcs, name)
                if not ({'year_unsupported', 'month_unsupported', 'amount_unsupported'} & set(codes)):
                    continue      # the first pull would not have flagged it: something else removed it
                s2 = s
                if 'month_unsupported' in codes:
                    nums = sorted({int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)})
                    blob = ' '.join(_text(srcs[i]) for i in nums if i in srcs)
                    def _m(m):
                        if m.group(2).lower() in blob or m.group(3) not in blob:
                            return m.group(0)
                        return ('in ' if (m.group(1) or '').lower() in ('on', 'in', 'by', 'since', 'from', 'during') else '') + m.group(3)
                    s2 = re.sub(r'\s{2,}', ' ', MONTH_PHRASE.sub(_m, s)).replace(' ,', ',')
                row = (key, fld, s2)
                bad = _nf_one_row(row, srcs, name)
                if bad or 'month_unsupported' in rules_for(s2, srcs, name):
                    continue      # still changes a claim of its sources under today's rules (or its month cannot be removed): stays out
                adds.append(s2)
            if adds:
                ups[fld] = (cur[fld].rstrip() + ' ' + ' '.join(adds)).strip()
                report.append({'key': key, 'field': fld, 'sentences': adds})
                addmap[fld] = adds
        if ups and not dry:
            if not vet.handled(key, dict(ups), 'handfix', sdb):
                for fld, t in ups.items():
                    SR._write(sdb, d, key, fld, t)
                restored += sum(len(v) for v in addmap.values())
            else:      # the vetting refuses a whole edit when one sentence fails it: put the sentences back one at a time, each vetted on its own
                for fld, adds_ in addmap.items():
                    text_now = SR._texts(sdb, key)[fld]
                    for s2 in adds_:
                        t = (text_now.rstrip() + ' ' + s2).strip()
                        if not vet.handled(key, {fld: t}, 'handfix', sdb):
                            SR._write(sdb, d, key, fld, t)
                            text_now = t
                            restored += 1
    return restored, considered, report


def _nf_one_row(row, srcs, name):
    """The negative-claim codes of one (key, field, sentence) against the given sources (negative mode, no month: the caller has removed an unsupported month)."""
    key, field, sentence = row
    bare = L.CITATION.sub('', sentence)
    nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
    cited = [srcs[i] for i in nums if i in srcs]
    if not cited:
        return ['no_citation']
    blob = ' '.join(_text(s) for s in cited)
    out = []
    if english(blob):
        out = [code for code, _w in compare(decompose(bare, True, name), decompose(blob, False, name), bare, neg=True)]
    yrs, byrs = YEAR.findall(bare), YEAR.findall(blob)
    if yrs and byrs and max(yrs) > max(byrs):
        out.append('year_unsupported')
    return out


def fidelity_report(rows, lim=4, advisory=True, neg=False):
    """(compared, counts, examples) of the fidelity comparison for rows [(key, field, sentence)] with the reason of each mismatch (read-only; the fidelity and negative-fidelity commands)."""
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    cache, counts, ex, n = {}, {}, {}, 0
    for key, field, sentence in rows:
        if key not in cache:
            sl, _k = F.sources_of(sdb, key)
            r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            cache[key] = ({int(x.get('n', 0)): x for x in sl}, (r_[0] if r_ and r_[0] else key))
        srcs, name = cache[key]
        nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
        cited = [srcs[i] for i in nums if i in srcs]
        blob = ' '.join(_text(s) for s in cited)
        if not cited or not english(blob):
            continue
        n += 1
        bare = L.CITATION.sub('', sentence)
        for code, why in compare(decompose(bare, True, name), decompose(blob, False, name), bare, advisory=advisory and not neg, neg=neg):
            counts[code] = counts.get(code, 0) + 1
            if len(ex.setdefault(code, [])) < lim:
                ex[code].append({'key': key, 'field': field, 'sentence': sentence[:200], 'why': why})
    return n, counts, ex


MONTH_PHRASE = re.compile(r'\b(?:(on|in|by|since|from|during)\s+)?(January|February|March|April|June|July|August|September|October|November|December)(?:\s+\d{1,2}(?:st|nd|rd|th)?)?,?\s+((?:19|20)\d\d)\b')
RANK_PHRASE = re.compile(r'\b(?:its|the|their)\s+(?:gravest|largest|biggest|most\s+serious|most\s+significant|most\s+notable|worst|costliest|highest[- ]profile)\b', re.I)
FILING_PHRASE = re.compile(r'\ba\s+((?:19[89]|20[0-2])\d)\s+(federal\s+|state\s+|class action\s+)?(lawsuit|suit|case|class action|complaint)\b', re.I)


def autofix(sentence, sources_by_n, employer_name=None):
    """The sentence with the SAFE corrections applied (the owner, 2026-11-25: "more auto rewrite rules, only if they correct issues without corrupting the original summaries"): each only REMOVES a claim the
    cited sources do not support and keeps every supported fact, and is kept only when the sentence then passes the rule it fixed: (1) a month (and day) the cited text does not show is dropped and the supported
    year stays ("In March 2024" -> "In 2024", "on March 5, 2024" -> "in 2024"); (2) a ranking word with no source ("its gravest matter") becomes the plain noun ("a matter"); (3) "a 2005 lawsuit" with no filing in
    that year becomes "a lawsuit". Returns the sentence unchanged when no safe fix exists."""
    before = set(rules_for(sentence, sources_by_n, employer_name))
    SAFE = {'month_unsupported', 'ranking_unsupported', 'filing_year_unsupported', 'source_mislabelled'}
    if not before & SAFE:
        return sentence
    nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
    blob = ' '.join(_text(sources_by_n[n]) for n in nums if n in sources_by_n)
    out = sentence
    if 'month_unsupported' in before:
        def _m(m):
            if m.group(2).lower() in blob or m.group(3) not in blob:
                return m.group(0)      # the month is shown, or the year is not (the year rule catches that): untouched
            prep = (m.group(1) or '')
            return ('in ' if prep.lower() in ('on', 'in', 'by', 'since', 'from', 'during') else '') + m.group(3)
        out = MONTH_PHRASE.sub(_m, out)
    if 'ranking_unsupported' in before:
        out = RANK_PHRASE.sub('a', out)
    if 'filing_year_unsupported' in before:
        out = FILING_PHRASE.sub(lambda m: 'a ' + (m.group(2) or '') + m.group(3), out)
    if 'source_mislabelled' in before:      # an aggregator page called a court docket / record / filing: drop the word 'court' so it is not presented as the court's own record, keep every fact
        out = re.sub(r"\b(?:federal\s+)?court(?:'s)?\s+(?=(?:docket|record|filing)s?\b)", '', out, flags=re.I)      # remove-only (the restyle tool may only remove words): 'a federal court docket' -> 'a docket'
        out = re.sub(r'\bfederal\s+(?=dockets?\b)', '', out, flags=re.I)
    out = re.sub(r'\s{2,}', ' ', out).replace(' ,', ',')
    after = set(rules_for(out, sources_by_n, employer_name))
    fixed = (before - after) & SAFE
    return out if fixed and not (after - before) else sentence


def fix(budget_s=600):
    """Applies autofix to every stored lawsuit sentence it can safely correct (tool restyle: content-preserving, vetted, nothing else changes); returns how many sentences were corrected."""
    import time
    import vet
    import style_rules as SR
    t0 = time.time()
    db = W.conn()
    rows = db.execute('SELECT key, field, sentence FROM lawsuit_sentences ORDER BY key').fetchall()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    d = sqlite3.connect(str(L.DB), timeout=120)
    by_key = {}
    for key, field, sentence in rows:
        by_key.setdefault(key, []).append((field, sentence))
    n = 0
    # speed only (optimize go green, 2026-12-04): autofix returns a sentence unchanged unless rules_for emits one of the four SAFE codes, and each needs its trigger pattern in the sentence's own text (the inline checks of rules_for);
    # a sentence with none of the four patterns is never changed. For the rest, an employer whose sentences, stored sources and name are byte-identical to a run in which NONE of its sentences changed is skipped (only a
    # "nothing changed" result is remembered, so a correction is always recomputed; the memo is valid only under the same rule code). Same corrections as before.
    memo_path = HERE / 'work' / 'lawsuit_fix_memo.json'
    code = hashlib.sha256((HERE / 'lawsuit_rules.py').read_bytes())
    try:
        _sig = _CS.deep(__file__, ['autofix'], 'lawsuit_fix')
        code.update(Path(_sig).read_bytes() if _sig else b'')
        if not _sig:
            for _f in ('lawsuits.py', 'lean_db.py', 'lawsuit_haiku.py', 'detail_rules2.py', 'matter_rules.py', 'factcheck.py', 'lawsuit_terms.json'):
                code.update((HERE / _f).read_bytes())
    except Exception:
        code.update(os.urandom(8))      # no usable code signature: nothing is remembered
    code = code.hexdigest()[:20]
    try:
        _m = json.loads(memo_path.read_text())
        memo = _m['h'] if _m.get('code') == code else {}
    except (OSError, ValueError, AttributeError, KeyError):
        memo = {}
    newmemo = {}
    for key, items in by_key.items():
        if time.time() - t0 > budget_s:
            break
        items = [(f_, s_) for f_, s_ in items if any(p_.search(L.CITATION.sub('', s_)) for p_ in (MONTH, RANKING, FILING_YEAR, COURT_LABEL))]
        if not items:
            continue
        try:
            _c = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone() if F._has(sdb, 'employer_citations') else None
            _blob = _c[0] if _c and _c[0] else (sdb.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or (None,))[0]
            _nm = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            hh = hashlib.sha256('\x00'.join([str(_blob), str(_nm), key] + [f'{f_}\x01{s_}' for f_, s_ in items]).encode('utf-8', 'replace')).hexdigest()[:20]
        except Exception:
            hh = None
        if hh and memo.get(key) == hh:
            newmemo[key] = hh
            continue
        sl, _k = F.sources_of(sdb, key)
        srcs = {int(a.get('n', 0)): a for a in sl}
        r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        name = (r_[0] if r_ and r_[0] else key)
        cur = SR._texts(sdb, key)
        if not cur:
            continue
        changed = False
        ups = {}
        for field, sentence in items:
            fx = autofix(sentence, srcs, name)
            if fx != sentence:
                changed = True
            if fx != sentence and sentence in cur.get(field, ''):
                ups[field] = (ups.get(field) or cur[field]).replace(sentence, fx)
                n += 1
        if ups and not vet.handled(key, dict(ups), 'restyle', sdb):
            for fld, t in ups.items():
                SR._write(sdb, d, key, fld, t)
        if hh and not changed:
            newmemo[key] = hh
    try:
        _tmp = memo_path.with_name(memo_path.name + f'.{os.getpid()}.tmp')
        _tmp.write_text(json.dumps({'code': code, 'h': newmemo}))
        os.replace(_tmp, memo_path)
    except Exception:
        pass
    return n


def drop(budget_s=600):
    """The owner, 2026-11-25 ("modify the lawsuit rules to just drop any that can't be auto-corrected; then they can get added back in if they have evidence to back them up"): a lawsuit sentence that still
    breaks a code-decidable lawsuit rule after the safe auto-corrections is DROPPED. The drop goes in as tool 'dropdead' (vet.admit skips every other rule for it: the word floors and the step 6 coverage guard never
    refuse it, as for a dead-link sentence); the gaps it leaves are the next steps' work (the writers add the matter back from a reputable, dated, stored source, which the normal vetting then checks). Returns how
    many sentences were dropped."""
    import time
    import vet
    t0 = time.time()
    fix(max(60, budget_s // 2))      # the safe auto-corrections first: a sentence they make pass stays
    _n, res, _ex = audit(scan_first=True)      # every rule the audit knows (the code-decidable ones and the duplicate case), on the corrected text
    db = W.conn()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    by_key = {}
    try:      # the Haiku double-checks and the case log (the owner, 2026-11-25, chat: "yes drop them & bypass the coverage gap ... writers will come in & fill it again with a better sentence that matches the rules"): a lawsuit sentence a Haiku check failed (applies / attributed / reputable = no, or the employer is not among the case's parties) is dropped too; the gap it opens is the writers' work (serious matters, flagged lawsuit)
        import cleanup as _CL
        for sha in _CL.failing_lawsuit_shas():
            res.setdefault(sha, ['haiku'])
    except Exception:
        pass
    try:      # the rule book's own lawsuit rules (rule_book.json kind 'lawsuit': a lawsuit, class action or ruling with no year, court or case) are 'our rules' too (the owner, 2026-11-25): a lawsuit sentence they flag goes the same way
        import rule_book as RB
        kind_of = {i: k for i, k, _rx in RB.RULES}
        for sha, key_, field_, sent_ in db.execute('SELECT sha, key, field, sentence FROM lawsuit_sentences').fetchall():
            if sha not in res and any(kind_of.get(n) == 'lawsuit' for _x, ids in RB.summary_flags(sent_) for n in ids):
                res[sha] = ['rulebook']
    except Exception:
        pass
    _rs = {}
    for sha in res:
        r = db.execute('SELECT key, field, sentence FROM lawsuit_sentences WHERE sha = ?', (sha,)).fetchone()
        if r:
            by_key.setdefault(r[0], []).append((r[1], r[2]))
            _rs[(r[0], r[1], r[2])] = ("lawsuit_" + "+".join(sorted(str(x) for x in res[sha])))[:80]
    n = 0
    for key, items in by_key.items():
        if time.time() - t0 > budget_s:
            break
        r_ = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r_:
            continue
        cur = {'impact': r_[0] or '', 'org': r_[1] or '', 'qol': r_[2] or ''}
        gone = {}
        for field, sentence in items:
            if field in cur and sentence in cur[field]:
                gone.setdefault(field, []).append(sentence)
        new = {}
        for field, bad in gone.items():
            parts = L.split_sentences(cur[field])
            keep = [x for x in parts if x not in set(bad)]
            if len(keep) < len(parts):
                new[field] = ' '.join(keep)
                n += len(parts) - len(keep)
        if new:
            vet.drop_direct(key, new, sdb, "lawsuit_rules.drop", {(f_, s_): (_rs.get((key, f_, s_), "lawsuit_rules"), "") for f_, ss_ in gone.items() for s_ in ss_})
    return n


def failing():
    return set(audit(scan_first=False)[1])


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        n, res, ex = audit()
        counts = {}
        for bad in res.values():
            for r in bad:
                counts[r] = counts.get(r, 0) + 1
        if '--json' in a:
            print(json.dumps({'sentences': n, 'failing': len(res), 'failingFidelity': sum(1 for bad in res.values() if any(r in FIDELITY_RULES for r in bad)), 'failingOther': sum(1 for bad in res.values() if any(r not in FIDELITY_RULES for r in bad)),
                              'fidelityRules': list(FIDELITY_RULES), 'byRule': counts, 'examples': {r: [{'key': k, 'field': f, 'sentence': s} for k, f, s in v[:5]] for r, v in ex.items()}}))
        else:
            print(f'{n} lawsuit sentences, {len(res)} fail a rule: {counts}')
            for r, v in ex.items():
                print(f'\n{r}')
                for k, f, s in v[:3]:
                    print(f'  - {k} [{f}] {s}')
    elif a[:1] == ['fix']:
        print('lawsuit sentences auto-corrected:', fix(int(a[a.index('--budget') + 1]) if '--budget' in a else 600))
    elif a[:1] == ['drop']:
        print('lawsuit sentences dropped:', drop(int(a[a.index('--budget') + 1]) if '--budget' in a else 600))
    elif a[:1] == ['failing']:
        print(len(failing()))
    elif a[:1] == ['fidelity']:      # read-only: every stored lawsuit sentence decomposed and compared with its cited sources; counts and examples (with the reason) per fidelity rule
        db = W.conn()
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        cache = {}
        counts, ex, n = {}, {}, 0
        lim = int(a[a.index('--examples') + 1]) if '--examples' in a else 4
        for sha, key, field, sentence in db.execute('SELECT sha, key, field, sentence FROM lawsuit_sentences ORDER BY key').fetchall():
            if key not in cache:
                sl, _k = F.sources_of(sdb, key)
                r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
                cache[key] = ({int(x.get('n', 0)): x for x in sl}, (r_[0] if r_ and r_[0] else key))
            srcs, name = cache[key]
            nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
            cited = [srcs[i] for i in nums if i in srcs]
            blob = ' '.join(_text(s) for s in cited)
            if not cited or not english(blob):
                continue
            n += 1
            bare = L.CITATION.sub('', sentence)
            for code, why in compare(decompose(bare, True, name), decompose(blob, False, name), bare, advisory=True):
                counts[code] = counts.get(code, 0) + 1
                if len(ex.setdefault(code, [])) < lim:
                    ex[code].append({'key': key, 'field': field, 'sentence': sentence[:200], 'why': why})
        if '--json' in a:
            print(json.dumps({'compared': n, 'counts': counts, 'examples': ex}))
        else:
            print(f'{n} lawsuit sentences compared with their sources; mismatches by rule: {counts}')
            for code, v in ex.items():
                print(f'\n{code}')
                for e in v:
                    print(f"  - {e['key']} [{e['field']}] {e['sentence']}\n      -> {e['why']}")
    elif a[:1] == ['negative']:      # every negative claim (not a lawsuit sentence) that changes a claim of its cited sources
        n_, res_, ex_ = negative_audit()
        cnt = {}
        for bad in res_.values():
            for c_ in bad:
                cnt[c_] = cnt.get(c_, 0) + 1
        if '--json' in a:
            print(json.dumps({'sentences': n_, 'failing': len(res_), 'fidelityRules': sorted(NEG_CODES), 'byRule': cnt, 'examples': {r: [{'key': k, 'field': f, 'sentence': s} for k, f, s in v[:5]] for r, v in ex_.items()}}))
        else:
            print(f'{n_} negative-claim sentences, {len(res_)} change a claim of their sources: {cnt}')
            for r, v in ex_.items():
                print(f'\n{r}')
                for k, f, s in v[:3]:
                    print(f'  - {k} [{f}] {s}')
    elif a[:1] == ['negative-fidelity']:      # read-only: the same comparison with the reason of each mismatch
        lim_ = int(a[a.index('--examples') + 1]) if '--examples' in a else 4
        n_, cnt, ex_ = fidelity_report(negative_rows(), lim_, neg=True)
        print(f'{n_} negative-claim sentences compared with their sources; mismatches by rule: {cnt}')
        for code, v in ex_.items():
            print(f'\n{code}')
            for e in v:
                print(f"  - {e['key']} [{e['field']}] {e['sentence']}\n      -> {e['why']}")
    elif a[:1] == ['negative-restore']:      # put back what the first negative-claim pull dropped (dry run with --dry; --hours N: employers whose summaries changed in the last N hours)
        hrs = float(a[a.index('--hours') + 1]) if '--hours' in a else 3.0
        rest_, cons_, rep_ = negative_restore(hrs, int(a[a.index('--budget') + 1]) if '--budget' in a else 900, '--dry' in a)
        (HERE / 'work' / 'negative_restore_report.json').write_text(json.dumps(rep_))
        print(f'negative-claim sentences {"that would be restored" if "--dry" in a else "restored"}: {sum(len(x["sentences"]) for x in rep_) if "--dry" in a else rest_} ({cons_} considered, {len(rep_)} employer fields; report: python/lean/work/negative_restore_report.json)')
    elif a[:1] == ['negative-drop']:
        print('negative-claim sentences dropped:', negative_drop(int(a[a.index('--budget') + 1]) if '--budget' in a else 600))
    elif a[:1] == ['detail-report']:      # read-only: every stored lawsuit / event sentence the detail rules flag, in full, with the cited sources' text (to verify by hand)
        db_ = W.conn()
        sdb_ = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        for sha_, key_, field_, sent_ in (sorted(db_.execute('SELECT sha, key, field, sentence FROM lawsuit_sentences').fetchall(), key=lambda r: r[1]) if '--negative' not in a else [(None, k_, f_, s_) for k_, f_, s_ in negative_rows()]):
            s_, _k = F.sources_of(sdb_, key_)
            by_ = {int(x.get('n', 0)): x for x in s_}
            codes_ = [c_ for c_ in rules_for(sent_, by_, key_) if c_ in ('figure_unsupported', 'figure_other_source', 'planned_as_done')]
            if codes_:
                print(f'\n{codes_} {key_} [{field_}] {sent_}')
                for n_ in sorted({int(x) for g in L.CITATION.findall(sent_) for x in re.findall(r'\d+', g)}):
                    if n_ in by_:
                        print(f"    [{n_}] {by_[n_].get('domain')} {by_[n_].get('date')} | {str(by_[n_].get('title') or '')[:80]} | {str(by_[n_].get('excerpt') or '')[:420]}")
    elif a[:1] == ['selftest']:      # the fidelity rules on the owner's own example and a few more: each must flag (or not) as stated
        def _codes(sentence, source, name='Acme Corp'):
            return [c for c, _w in compare(decompose(sentence, True, name), decompose(source, False, name), sentence, advisory=True)]
        cases = [
            ('Acme Corp was found guilty of wage theft in 2019.', 'A worker sued Acme Corp in 2019 over alleged wage violations; the complaint seeks unpaid overtime.', {'stage_exceeds_source', 'allegation_differs'}),
            ('A former employee sued Acme Corp over alleged wage violations in 2019.', 'A worker sued Acme Corp in 2019 over alleged wage violations; the complaint seeks unpaid overtime.', set()),
            ('Acme Corp settled a class action over wage violations.', 'The court dismissed the class action against Acme Corp over wage violations.', {'outcome_type_differs', 'party_unsupported'} - {'party_unsupported'}),
            ('Acme Corp agreed to pay $2 million to settle a lawsuit over wage violations.', 'Acme Corp agreed to settle the wage violations lawsuit for $2 million, the company said.', set()),
            ('The EEOC sued Acme Corp for discrimination.', 'A former employee filed a complaint against Acme Corp alleging discrimination.', {'party_unsupported'}),
            ('Acme Corp committed fraud against customers.', 'Customers filed a complaint alleging that Acme Corp committed fraud.', {'allegation_stated_as_fact'}),
            ('Acme Corp sued a former employee for breach of contract.', 'Jane Roe v. Acme Corp: the plaintiff alleges Acme Corp breached her contract; defendant Acme Corp denies it.', {'party_role_differs'}),
            ('Acme Corp admitted it was guilty of wage theft.', 'The Labor Department accused Acme Corp of alleged wage violations, which the company denies.', {'admission_unsupported', 'allegation_differs'}),
            ('Acme Corp acknowledged the breach in a statement.', 'Acme Corp said in a statement that it had acknowledged a security incident affecting customer records.', set()),
            ('Acme Corp was fined $1 million by the regulator.', 'The regulator opened an investigation into Acme Corp over its safety practices.', {'stage_exceeds_source', 'outcome_type_differs'}),
            ('A jury found Acme Corp liable for negligence in the death of a patient.', 'The estate of a patient sued Acme Corp, alleging negligence; the case is pending.', {'stage_exceeds_source', 'outcome_type_differs'}),
        ]
        bad = 0
        for sentence, source, want in cases:
            got = set(_codes(sentence, source))
            ok = want <= got and (want or not got)
            if want and not ok or (not want and got):
                bad += 1
            print(('ok   ' if (want <= got and (bool(want) or not got)) else 'FAIL ') + f'{sorted(got)}  <- {sentence}')
        print('selftest: ' + ('all cases behave as stated' if bad == 0 else f'{bad} case(s) differ'))
        sys.exit(1 if bad else 0)
    else:
        print(__doc__)
