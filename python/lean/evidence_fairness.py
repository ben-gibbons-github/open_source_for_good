"""Two guards on how the search evidence is applied (the owner, 2026-11-11):

 1. SERIOUS MATTERS REACH THE ORG SUMMARY: "if there's a serious matter in the evidence that can be added to the summary without breaking other rules, the org health summary must include
    that serious matter". An evidence item is an ADDABLE serious matter when (a) it matches a serious-matter family below (legal, regulatory, harm, labour, fraud, data), (b) it is about THIS
    employer (the employer's distinctive name words appear in its title or excerpt), (c) its source is not a weak host (a review site, social network or blog is not a basis for a serious
    claim: the lawsuit rules' list), and (d) it carries a year (so a sentence can say when: the figure and lawsuit rules refuse an undated matter). The org summary INCLUDES it when it cites
    that source's number, or states a matter of the same family sharing at least two distinctive words (a party, a place, a year, an amount) with the item. Otherwise the matter is omitted.
    A recorded exemption (table serious_exempt in lean.sqlite: key, source n, reason) clears it: used when the matter cannot be added without breaking a rule.
 2. FAIRNESS OF THE SUMMARIES TO THE EVIDENCE: each employer gets a TILT in the evidence and in its summaries, tilt = (negative weight - positive weight) / (negative + positive), from
    weighted keyword families (serious families weigh 3, ordinary negative 1, positive recognition and growth 1). The gap |summary tilt - evidence tilt| is the unfairness score; a summary
    set is unfair when the evidence has 3+ sources, serious weight in the evidence is 6+, and the summaries carry NO serious weight at all (the evidence was applied one-sidedly), or the gap is above
    GAP (the summaries are far more positive than the evidence, or far more negative).

    python3 python/lean/evidence_fairness.py audit [--sample N] [--json]
    python3 python/lean/evidence_fairness.py report KEY
    python3 python/lean/evidence_fairness.py exempt KEY N 'reason'
"""
import json
import time
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python' / 'rubric'))

FAMILIES = {
    'legal': (3, r"\b(?:lawsuits?|sued|suing|class[- ]action|indict\w*|convict\w*|pleaded\s+guilty|pled\s+guilty|plea\s+(?:deal|agreement)|settle(?:d|ment)s?\b|consent\s+(?:decree|order)|verdicts?|injunctions?|subpoena\w*|plaintiffs?|defendants?|litigation|complaint\s+(?:filed|alleges?)|alleg(?:ed|es|ation)s?\b|jury|court\s+(?:ruled|found|ordered))"),
    'regulatory': (3, r"\b(?:fined|fines?\s+of|penalt(?:y|ies)|citations?\b|violations?\b|OSHA|EEOC|NLRB|DOL\b|attorney\s+general|FTC\b|SEC\s+(?:charges?|investigation|settlement)|CFPB|inspector\s+general|sanctions?|probation|enforcement\s+action|licen[cs]e\s+(?:revoked|suspended)|debarred|cease\s+and\s+desist|investigation\s+(?:by|into)|regulator\w*\s+(?:found|ordered|fined))"),
    'harm': (3, r"\b(?:deaths?|died|dying|killed|fatal(?:ity|ities)?|injur(?:y|ies|ed)|abuse[sd]?|assault\w*|harass\w*|neglect\w*|exploitation|trafficking|unsafe|outbreak|contaminat\w*|explosion|restraint|seclusion|wrongful\s+death|sexual\s+misconduct|misconduct)"),
    'labour': (3, r"\b(?:layoffs?|laid\s+off|mass\s+layoff|WARN\s+(?:Act|notice)|wage\s+theft|unpaid\s+wages|back\s+wages|misclassif\w*|unfair\s+labor\s+practice|union[- ]busting|strike[sd]?\b|lockout|closures?|shut\s+down|closing\s+(?:its|the))"),
    'fraud': (3, r"\b(?:fraud\w*|embezzl\w*|misappropriat\w*|bankruptcy|insolven\w*|restate(?:d|ment)s?|accounting\s+irregularit\w*|ponzi|money\s+laundering|brib\w+|corruption|kickback\w*|false\s+claims|going\s+concern|default(?:ed)?\s+on)"),
    'data': (3, r"\b(?:data\s+breach|ransomware|cyber\s*attack|leaked|exposed\s+(?:the\s+)?(?:personal|patient|customer))"),
    'discrimination': (3, r"\b(?:discriminat\w*|retaliat\w*|hostile\s+work\s+environment|toxic\s+(?:culture|workplace)|bullying)"),
}
NEGATIVE_MILD = re.compile(r"\b(?:low\s+pay|underpaid|turnover|burnout|understaffed|poor\s+management|complaints?|criticis\w+|concerns?|decline[sd]?|losses|deficit|downgrade[sd]?)\b", re.I)
POSITIVE = re.compile(r"\b(?:award\w*|recogni[sz]ed|best\s+(?:place|workplace|employer)|top\s+(?:workplace|employer)|certified|accredited|honou?red|growth|grew|expanded|expansion|new\s+(?:hospital|clinic|campus|programme|program)|record\s+(?:year|revenue|enrolment)|grant\s+of|funded|partnership|innovat\w*)\b", re.I)
SERIOUS = {k: re.compile(v[1], re.I) for k, v in FAMILIES.items()}
# The owner, 2026-11-23: the word "alleged" (and alleges / allegation) is banned from the summaries; the swap writes "claims that", "claimed", "claiming", "an unproven claim", "over claims of". These count as the legal family WHEN A SUMMARY SENTENCE IS JUDGED (included(), weights()); the evidence side keeps the plain list above, so no evidence item becomes newly required.
SUMMARY_LEGAL = re.compile(r"\b(?:claims?|claimed|claiming|asserts?|asserted|asserting|unproven)\b", re.I)
YEAR = re.compile(r'\b(?:19[89]\d|20[0-3]\d)\b')
GAP = 1.0           # unfair when the tilt gap is above this (the tilts run from -1 to 1)
STOP = set("the a an of and or to in for on at by with from as is are was were be been it its this that these those their there they he she we you not no but if so than then which who has have had do does did".split())


LAW_FIRM_HOSTS = re.compile(r'(?:^|\.)(?:ktmc|blbglaw|rgrdlaw|hbsslaw|bespc|pomlaw|faruqilaw|glancylaw|rosenlegal|zlk|bernlieb|bgandg|saxenawhite|kessler-topaz|classaction|investorsfightback|securitiesclassaction)\.(?:com|org|net)$')      # plaintiffs' securities firms' sites (the owner, 2026-11-25, "weak-evidence lawsuits are never required"): the lawsuit rules reject a sentence citing one (a firm's name may sit outside the 400-character excerpt), so the audit must not require it either


def _law_firm_notice(text, host=''):
    import lawsuit_rules as LR
    if host and LAW_FIRM_HOSTS.search(host.lower().replace('www.', '')):
        return True
    return bool(getattr(LR, 'LAW_FIRM', None) and LR.LAW_FIRM.search(text or ''))


def _weak(host):
    import lawsuit_rules as LR
    return LR.weak_host({'url': host, 'domain': host}) if hasattr(LR, 'weak_host') else False


def distinctive(text):
    return {w for w in re.findall(r"[a-z0-9']{4,}", (text or '').lower()) if w not in STOP}


def name_words(name):
    import lawsuit_haiku as LH
    return LH._tokens(name)


def _yes_map():      # {key: {n}} of the results the judge rated match YES under the latest rubric: a serious matter is required only from these (the owner, 2026-11-18)
    out = {}
    try:
        import judge_rubric as JR
        import lean_db as L
        db = L.connect()
        try:
            for k, n in db.execute('SELECT key, n FROM item_ratings WHERE match = 1 AND rhash = ?', (JR.hash12(),)):
                out.setdefault(k, set()).add(int(n))
        finally:
            db.close()
    except Exception:
        return None
    return out


def _norel_map():
    """{key: {n}} of the search results the shared judge rated "relevant: no" under the latest rubric (lean.sqlite item_ratings)."""
    out = {}
    try:
        import judge_rubric as JR
        import lean_db as L
        db = L.connect()
        try:
            for k, n in db.execute('SELECT key, n FROM item_ratings WHERE match = 0 AND rhash = ?', (JR.hash12(),)):
                out.setdefault(k, set()).add(int(n))
        finally:
            db.close()
    except Exception:
        return {}
    return out


def about_employer(name, item):
    import lawsuit_haiku as LH
    text = f"{item.get('title', '')} {item.get('excerpt') or item.get('passage') or ''}"
    nw = name_words(name)
    return bool(nw) and any(w in re.sub(r'[^a-z0-9 ]', ' ', text.lower()).split() or w in text.lower() for w in nw[:2]) or LH.name_matches(name, item.get('title', ''))


TIER_A = re.compile(r"(?:\.gov(?:\.[a-z]{2})?$|\.gov\.uk$|\.gouv\.|\.europa\.eu$|^(?:www\.)?(?:courtlistener|justia|law|pacer\.uscourts|unicourt|casetext|findlaw|leagle|casemine|bailii|canlii|charitycommission|sec|osha|dol|eeoc|nlrb|ftc|cfpb|oig|justice)\.)", re.I)
TIER_B = re.compile(r"(?:reuters|apnews|bbc\.|bloomberg|wsj\.com|nytimes|washingtonpost|theguardian|npr\.org|usatoday|cnn\.com|propublica|axios|politico|statnews|modernhealthcare|beckershospitalreview|fiercehealthcare|chronicle|tribune|gazette|herald|times|post|news|journal|inquirer|patch\.com)", re.I)
SPECIFIC = re.compile(r"(?:\$\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:million|billion|thousand)\b|\b\d:\d{2}-(?:cv|cr)-\d+|\bNo\.\s?\d|\bcase\s+(?:no|number)\b|\bv\.\s+[A-Z]|\bcitation\s+\d|\binspection\s+\d|\b\d{6,}\b)", re.I)
LOOKALIKE = re.compile(r"(?:\bcompare\b|\bvs\.?\s|\bversus\b|\bnear me\b|\bsafety\s+records\b)", re.I)
THRESHOLD = 6      # an item is a serious matter when family weight x source tier x (1 + specificity + employer in the title) reaches this


def item_score(name, it):
    """(score, family) of an evidence item as a serious matter about the employer (0 when it is not one): fancy keyword scoring, not a bare keyword hit."""
    text = f"{it.get('title', '')} {it.get('excerpt') or it.get('passage') or ''}"
    fam = [k for k, rx in SERIOUS.items() if rx.search(text)]
    if not fam or not YEAR.search(text) or LOOKALIKE.search(str(it.get('title', ''))):
        return 0, ''
    host = str(it.get('domain') or re.sub(r'^https?://([^/]+).*$', r'\1', str(it.get('url') or ''))).lower()
    try:      # 2026-11-25 (asleep decision, logged): the negative-article rule (negative_articles.flag_sentence) rejects any sentence whose cited source has no establishable year, so an item with no source year is not an addable matter: requiring it would be an unfillable gap (BioMarin: undated docket / violation-tracker pages)
        import negative_articles as _NAy
        if _NAy.source_year(it) is None:
            return 0, ''
    except Exception:
        pass
    if _weak(host) or not about_employer(name, it) or _law_firm_notice(text, host):      # a law-firm investor notice / 'investigation' press release is not a basis for a serious matter either (the owner, 2026-11-25: lawsuits with only weak evidence are never required): the lawsuit rules reject a sentence that cites one, so requiring it would be an unfillable gap
        return 0, ''
    tier = 3 if TIER_A.search(host) else 2 if TIER_B.search(host) else 1
    hits = sum(len(SERIOUS[k].findall(text)) for k in fam)
    spec = (0.5 if SPECIFIC.search(text) else 0) + (0.5 if about_employer_title(name, it) else 0) + (0.25 if hits >= 3 else 0)
    return round(FAMILIES[fam[0]][0] * tier * (1 + spec), 2), fam[0]


def about_employer_title(name, it):
    import lawsuit_haiku as LH
    return LH.name_matches(name, str(it.get('title', ''))) or any(w in str(it.get('title', '')).lower() for w in name_words(name)[:1] if len(w) >= 5)


def serious_items(name, items, summaries=(), key=None):
    """The evidence items that are addable serious matters about the employer: [(n, family, item)] (score at the threshold or above)."""
    from listing_pages import listing_page
    out = []
    for it in items:
        if listing_page(it.get('url')):      # a claim from a page listing many stories is unverified (2026-12-02): such a matter cannot be added without breaking a rule
            continue
        sc, fam = item_score(name, it)
        if sc >= THRESHOLD:
            out.append((int(it.get('n') or 0), fam, it))
    try:      # the owner, 2026-12-13: a bare court filing against the employer is a serious matter too. A CANDIDATE coverage rule (rule_status id cov_court_filing): measured by `filings`, required only once accepted
        import rule_status as _RS
        if _RS.accepted('cov_court_filing'):
            seen = {x[0] for x in out}
            out += [x for x in filing_items(name, items, summaries, key) if x[0] not in seen]
    except Exception:
        pass
    return out


def _summary_words(sent):
    '''The distinctive words of a SUMMARY sentence. The banned word family (alleged, alleges, allegation: the owner, 2026-11-23) is written as claim / claimed / asserts, while the evidence still says "allegations": a summary sentence that says claims stands for those words too, so the swap never lowers an overlap.'''
    w = distinctive(sent)
    if SUMMARY_LEGAL.search(sent):
        w |= {'allegations', 'alleged', 'alleges', 'alleging', 'allegation', 'allegedly'}
    return w


_COURT_LABEL = re.compile(r'\b(?:justia|pacermonitor|courtlistener|trellis|unicourt|docketbird|docketalarm|docketnexus|govinfo|casetext|vlex|casemine|leagle|pacer)\b', re.I)
_LEGAL_SENT = re.compile(r'\b(?:suit|lawsuit|sued|complaint|petition|court|case|class action|docket|filed|order|plaintiff|defendant|appeal|injunction|dismissed|settled)\b', re.I)


def filing_covered(org, item):
    """The org summary already states this court filing without citing it (a CANDIDATE coverage rule's own test): a sentence with a legal word that (a) names a party of the case caption, or (b) names the docket site, or (c) states the item's year."""
    title = str(item.get('title', ''))
    txt = f"{title} {item.get('excerpt') or item.get('passage') or ''}"
    ym = YEAR.search(str(item.get('date') or '')) or YEAR.search(title) or YEAR.search(txt[:400])
    year = ym.group(0) if ym else ''
    cap = _CAPTION.search(title) or _CAPTION.search(txt)
    parties = set()
    if cap:
        parties = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", cap.group(1)) if w.lower() not in STOP}
    for sent in re.split(r'(?<=[.!?])\s+', org or ''):
        if not _LEGAL_SENT.search(sent):
            continue
        low = sent.lower()
        if any(p in low for p in parties) or _COURT_LABEL.search(sent) or (year and year in sent):
            return True
    return False


def included(org, n, family, item):
    """The org summary cites the item's source, or states a same-family matter sharing 2+ distinctive words with it."""
    if re.search(r'\[(?:[^\]]*\b)?%d\b[^\]]*\]' % n, org or ''):
        return True
    if _DOCKET.search(str(item.get('domain') or '') + ' ' + str(item.get('url') or '')) and filing_covered(org, item):
        return True
    iw = distinctive(f"{item.get('title', '')} {item.get('excerpt') or item.get('passage') or ''}")
    for sent in re.split(r'(?<=[.!?])\s+', org or ''):
        if (SERIOUS[family].search(sent) or (family == 'legal' and SUMMARY_LEGAL.search(sent))) and len(_summary_words(sent) & iw) >= 3:
            return True
    return False


_DOCKET = re.compile(r"(?:trellis\.law|pacermonitor|unicourt|docketbird|docketalarm|docketnexus|courtlistener|dockets\.justia|justia\.com/dockets|casetext|govinfo\.gov|uscourts\.gov|pacer\.|casemine|leagle|anylaw|vlex)", re.I)
_FILING_WORDS = re.compile(r"\b(?:complaints?|petitions?|motions?|filed|docket|plaintiffs?|defendants?|v\.\s|vs\.\s)", re.I)
_PARTY_INDEX = re.compile(r'docketnexus\.com/party/', re.I)      # a Docket Nexus page grouping every case of one NAME ("Johnston"), not one case record (blind round 15: Gila County)
_LISTING_TITLE = re.compile(r"(?:dockets?\s*(?:&|and)\s*filings|case name not on file|cases?,\s*dockets|docket search|search results|court cases in|all cases|recent cases|\bcases?\s+(?:filed|search)\b)", re.I)
_CAPTION = re.compile(r"([^|:;\n(]{3,90}?)\s+(?:v\.|vs\.|versus)\s+([^|:;\n(]{3,120})", re.I)      # the right side stops at a parenthesis: a title repeats its own caption in brackets (2026-12-13)


def filing_role(name, text, title=''):
    """'defendant' (the employer is on the right of a case caption), 'plaintiff' (only on the left: it is the one suing) or 'party' (no caption to tell)."""
    w = list(name_words(name))
    if not w:
        return 'party'
    if title and _CAPTION.search(title):      # the title holds the canonical case name: when it has a caption it decides the role alone (a docket page repeats the employer on both sides)
        text = title
    best_l = best_r = 0.0
    jl = jr = 0.0
    for m in _CAPTION.finditer(text or ''):      # the share of the employer's name words on each side of a caption: a shared word ("Kentucky Waterways Alliance v. Kentucky Utilities") must not make the plaintiff a defendant
        l, r = m.group(1).lower(), m.group(2).lower()
        best_l = max(best_l, sum(1 for x in w if x in l) / len(w))
        best_r = max(best_r, sum(1 for x in w if x in r) / len(w))
        _lt, _rt = set(re.findall(r'[a-z0-9]+', l)), set(re.findall(r'[a-z0-9]+', r))
        jl = max(jl, sum(1 for x in w if x in _lt) / max(1, len(_lt)))      # the name's share of each side: a tie in matched words goes to the side the name fills more (LV Petroleum v. Tyson Petroleum Contractors)
        jr = max(jr, sum(1 for x in w if x in _rt) / max(1, len(_rt)))
    if best_r == best_l and jl != jr:
        return 'defendant' if jr > jl and best_r >= DEFENDANT_MIN else 'plaintiff' if best_l >= 0.5 else 'party'
    if best_r >= DEFENDANT_MIN and best_r >= best_l:
        return 'defendant'
    if best_l >= 0.5 and best_l > best_r:
        return 'plaintiff'
    return 'party'


_CASE_NO = re.compile(r'(?:\b\d{1,2}:\d{2}-?(?:cv|cr|mc|md|bk|ap)-?\d+|\bcase\s*(?:no\.?|number|#)|\bcivil action\b|\bdocket\s*(?:no\.?|number|#)|\bno\.\s*\d{2}-\d+|\b\d{2}-cv-\d+|\b\d{4}-cv-\d+)', re.I)


def _plaintiff_in_text(name, text):
    """The employer is the one filing: its first name word is followed within 80 characters by Plaintiff / Petitioner / Appellant, and it is never followed by Defendant / Respondent / Appellee in the same way (Valsoft, Irvington, Cohesity)."""
    w = name_words(name)
    if not w:
        return False
    first = re.escape(w[0])
    plaintiff = re.search(first + r'[^.;]{0,80}\b(?:plaintiffs?|petitioners?|appellants?|appellants?)\b', text or '', re.I)
    defendant = re.search(first + r'[^.;]{0,80}(?<!counter-)(?<!counter )(?<!counter)\b(?:defendants?|respondents?|appellees?)\b', text or '', re.I)      # a counter-defendant is still the one who sued first
    return bool(plaintiff and not defendant)


_NOT_SUED = re.compile(r'\b(?:chapter\s+(?:7|11|13)|debtors?|bankruptcy|NLRB|National Labor Relations Board|FERC|Federal Energy Regulatory|Federal Register|petition for review|applicants?|appellants?)\b', re.I)


def _party_marked(name, text):
    """The text marks the employer as the party being sued: its first name word within 80 characters before Defendant / Respondent / Appellee, or 'against' / 'v.' within 40 characters before it."""
    w = name_words(name)
    if not w:
        return False
    first = re.escape(w[0])
    return bool(re.search(first + r'[^.;]{0,80}\b(?:defendants?|respondents?|appellees?)\b', text or '', re.I) or re.search(r'\b(?:against|v\.|vs\.)\s+[^.;]{0,40}' + first, text or '', re.I))


DEFENDANT_MIN = 0.5      # the share of the employer's name words that must stand on the defendant side of a caption (--full measures 0.99)
STATE_TEST = False      # the namesake test (a court in a state the employer never mentions) is OFF: measured 2026-12-13 on 198 hand-labelled hits it removed 8 bad hits but lost 17 good ones (precision 86.7% to 89.9%, recall of good filings -11%); a coverage rule must not lose real filings for it
_STATES = ('alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada ohio oklahoma oregon pennsylvania tennessee texas utah vermont virginia washington wisconsin wyoming').split() + ['new hampshire', 'new jersey', 'new mexico', 'new york', 'north carolina', 'north dakota', 'rhode island', 'south carolina', 'south dakota', 'west virginia', 'district of columbia']
_STATE_RX = re.compile(r'\b(' + '|'.join(sorted(_STATES, key=len, reverse=True)) + r')\b', re.I)


def _states_in(text):
    """The US state names in a text, lower case ('west virginia' counts once and never as 'virginia')."""
    return {m.group(1).lower() for m in _STATE_RX.finditer(text or '')}


def _court_states(it):
    """The state(s) of the court an item is from: its url path (dockets.justia.com/docket/louisiana/...) or the court named in its title and first lines."""
    u = str(it.get('url') or '').lower().replace('-', ' ').replace('/', ' ').replace('_', ' ')
    return _states_in(u) or _states_in(str(it.get("title", "")) + " " + str(it.get("excerpt") or it.get("passage") or "")[:500])


_FJ = {}      # (key, n) -> 1 / 0: the same-company judgement of a court filing (table filing_judge in lean.sqlite), loaded once per process


def _filing_judged():
    if _FJ:
        return _FJ
    try:
        import lean_db as L
        c = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        try:
            c.execute('SELECT stated FROM filing_judge LIMIT 1')
        except Exception:
            pass
        for k, n, s, st in c.execute('SELECT key, n, same, stated FROM filing_judge'):
            _FJ[(k, int(n))] = (int(s), None if st is None else int(st))
        c.close()
    except Exception:
        pass
    return _FJ


def x_stage_is_stated(x):
    return x.get('stage') == 'stated'


REQUIRE_JUDGED = True      # the owner's goal, 2026-12-13: a court filing is required only when a Haiku reader judged it to be about THIS organisation (filing_judge.same = 1); unjudged ones are not required yet (namesake cases a text rule cannot tell apart)


def filing_items(name, items, summaries=(), key=None):
    """CANDIDATE coverage rule (2026-12-13, the owner: "it should flag missing filings"): the evidence items that are a COURT FILING against the employer that the keyword audit (item_score) scores 0: on a court-docket host, about the
    employer, with a year, saying a complaint / petition / motion was filed (or a case caption), not a listing page, not a lookalike, and the employer not the plaintiff. [(n, 'legal', item)]."""
    from listing_pages import listing_page
    out = []
    for it in items:
        title = str(it.get('title', ''))
        txt = f"{title} {it.get('excerpt') or it.get('passage') or ''}"
        host = str(it.get('domain') or '') + ' ' + str(it.get('url') or '')
        if not _DOCKET.search(host) or not _FILING_WORDS.search(txt) or not YEAR.search(txt) or LOOKALIKE.search(title) or _LISTING_TITLE.search(title) or listing_page(it.get('url')) or _PARTY_INDEX.search(str(it.get('url') or '')):
            continue
        if not about_employer(name, it) or item_score(name, it)[0] >= THRESHOLD:
            continue
        try:      # the same rule as item_score (2026-11-25): a sentence needs a source year (negative_articles rejects one without), so an item with no establishable year is not addable and is never asked for
            import negative_articles as _NAf
            if _NAf.source_year(it) is None:
                continue
        except Exception:
            pass
        nw = name_words(name)
        if nw and sum(1 for x in nw if x in txt.lower()) / len(nw) < 0.6:      # the employer is not really named (Commonwealth of Kentucky matched on 'Kentucky' alone)
            continue
        if len({m.group(1).strip().lower()[:30] for m in _CAPTION.finditer(txt)}) >= 3 and not _CAPTION.search(title):      # a calendar or index of many cases, not one case record
            continue
        _emp = _states_in(' '.join(summaries) + ' ' + name)
        _crt = _court_states(it)
        if STATE_TEST and summaries and _emp and _crt and not (_emp & _crt):      # a court in a state the employer's own summaries never mention while they name others: likely a namesake (Tri-State Enterprises of Arkansas vs a Louisiana case)
            continue
        role = filing_role(name, txt, title)
        if role == 'plaintiff' or _plaintiff_in_text(name, txt):
            continue
        if role != 'defendant' and _NOT_SUED.search(txt):      # a bankruptcy debtor, an agency applicant or an NLRB / FERC party is not a defendant in a lawsuit
            continue
        if len({m.group(1).strip().lower()[:30] + '|' + m.group(2).strip().lower()[:30] for m in _CAPTION.finditer(txt)}) >= 4:      # four or more distinct case captions in one item: an index of many cases whatever its title says (Gila County, Northern Illinois University, HopeLink)
            continue
        if len({m.group(0).lower() for m in _CASE_NO.finditer(txt)}) >= 3 and not _CAPTION.search(title):      # an index lists many case numbers: three or more distinct ones and no caption in the title is a browse page, not one case record (Lawndale, HopeLink, Technosylva)
            continue
        if role == 'party' and not _CASE_NO.search(txt):      # no caption and no case number: a browse or index page of many cases, not one case record (State of Oregon, Lawndale Christian Health Center)
            continue
        if role == 'party' and not _party_marked(name, txt):      # no caption to tell and the text never marks the employer as the one sued (a CBA exhibit, a case against its owner or the United States)
            continue
        if REQUIRE_JUDGED and key is not None:
            _j = _filing_judged().get((key, int(it.get('n') or 0)))
            if not _j or _j[0] != 1 or _j[1] == 1:      # required only when judged the SAME company and not judged ALREADY STATED in the org summary (stated NULL = not judged yet: still required)
                continue
        out.append((int(it.get('n') or 0), 'legal', it))
    return out


def weights(text):
    ser = sum(FAMILIES[k][0] * len(SERIOUS[k].findall(text)) for k in FAMILIES) + FAMILIES['legal'][0] * len(SUMMARY_LEGAL.findall(text))
    neg = ser + len(NEGATIVE_MILD.findall(text))
    pos = len(POSITIVE.findall(text))
    return neg, pos, ser


def tilt(neg, pos):
    return (neg - pos) / (neg + pos) if (neg + pos) else 0.0


class _AllItems:
    """A container that says every (key, n) is exempt."""
    def __contains__(self, _x):
        return True


_NONMATTER = set()      # (key, n) exempted as wrong_entity / not_a_finding: loaded by _exempt()


def _blocked_keys():
    """Employers with an exempted (blocked) sentence slot: blocked.py, the owner 2026-12-09 (popup): such an employer can no longer be flagged for missing something else (an opening, a floor, evidence)."""
    if _BLK['at'] < time.time() - 300:
        try:
            _BLK['keys'] = set(json.loads((HERE / 'blocked_exempt.json').read_text()).get('keys', []))
        except Exception:
            _BLK['keys'] = set()
        _BLK['at'] = time.time()
    return _BLK['keys']


_BLK = {'at': 0, 'keys': set()}


def report(key, name, summaries, items, exempt=()):
    org, impact, qol = summaries
    omitted = []
    if key in _blocked_keys():      # the strike rule: an employer with a blocked sentence is not asked for more evidence
        exempt = _AllItems()
    for n, fam, it in serious_items(name, items, summaries, key):
        if (key, n) in exempt:
            continue
        if not included(org, n, fam, it):
            omitted.append({'n': n, 'family': fam, 'title': str(it.get('title', ''))[:90]})
    ev_text = ' '.join(f"{it.get('title', '')} {it.get('excerpt') or it.get('passage') or ''}" for it in items)
    en, ep, es = weights(ev_text)
    es = sum(1 for _n, _f, _i in serious_items(name, items, summaries, key) if (key, _n) not in _NONMATTER) * 6      # the evidence's serious weight counts only items that scored as serious matters about the employer
    sn, sp, ss = weights(' '.join(summaries))
    gap = abs(tilt(sn, sp) - tilt(en, ep))
    one_sided = len(items) >= 3 and es >= 12 and ss == 0      # two or more strong serious items and none of that weight in the summaries
    if key in _blocked_keys():      # the strike rule (the owner, 2026-12-09): not flagged one-sided either
        one_sided = False
    return {'omitted': omitted, 'gap': round(gap, 2), 'evidenceTilt': round(tilt(en, ep), 2), 'summaryTilt': round(tilt(sn, sp), 2), 'evidenceSerious': es, 'summarySerious': ss,
            'oneSided': one_sided, 'unfair': bool(one_sided)}


_NF_NONMATTER = set()      # (key, n) a writer recorded as source_not_employer: not evidence against the employer


def _exempt():
    import lean_db as L
    c = sqlite3.connect(str(L.DB), timeout=60)
    c.execute('CREATE TABLE IF NOT EXISTS serious_exempt (key TEXT, n INTEGER, reason TEXT, at REAL, PRIMARY KEY (key, n))')
    rows = {(k, n) for k, n in c.execute('SELECT key, n FROM serious_exempt')}
    _NF_NONMATTER.clear()
    try:      # the owner, 2026-12-13: the filing rule follows the exemption rules of the other 'must include this' checks: a coverage fact a writer tried and could not honestly file (addfacts.py notfileable, table not_fileable: rule_rejected, source_not_employer, no_source_date, no_scale, other) is exempt here too
        _nf = list(c.execute("SELECT key, n, reason FROM not_fileable WHERE reason LIKE 'source_not_employer%'"))      # only this reason carries across fact kinds: the source is not about the employer. The other reasons are per kind (a rating, a finding, a floor fact); a serious matter has its own table, serious_exempt
        rows |= {(k, int(n)) for k, n, _r in _nf}
        _NF_NONMATTER.update((k, int(n)) for k, n, _r in _nf)
    except Exception:
        pass
    # Items a writer judged NOT to be a matter about this employer (wrong_entity: about another organisation; not_a_finding: a routine record) are not evidence against it, so the fairness
    # check does not count them (the owner was told, 2026-11-13: the two checks must agree); cannot_state items count no more either (the owner, 2026-12-09, popup: "Honour the exemptions"): a writer read the item and recorded why it cannot be stated, so the fairness check honours that like the omission check does.
    _NONMATTER.clear()
    _NONMATTER.update((k, n) for k, n, why in c.execute('SELECT key, n, reason FROM serious_exempt') if str(why).startswith(('wrong_entity', 'not_a_finding', 'cannot_state')))
    _NONMATTER.update(_NF_NONMATTER)
    c.close()
    return rows


CACHE_DB = HERE / 'audit_cache.sqlite'   # git- and docker-ignored: per-employer audit results (the owner, 2026-11-14: "audit only summaries that have changed since the last audit")


def _deep_sig():
    """Speed only (optimize go green, 2026-12-03): the digest of the statements the per-employer audit path reaches across modules (codesig.deep: evidence.py, lawsuit_rules.py, lawsuit_haiku.py, listing_pages.py ... each cut to what is reached), or None (then the whole files are hashed as before)."""
    import hashlib
    import codesig as _CS
    p = _CS.deep(__file__, ['_employer_record', '_audit_chunk', '_raw_fingerprint', '_employer_fingerprint', '_by_key', '_load_shared'], 'evidence_fairness')
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if p else None


def _code_fingerprint():
    """The audit's result depends on this module and on the two it calls (weak_host, name matching); a change to any of them invalidates every cached result."""
    import hashlib
    try:      # the status of the coverage rules the audit reads (2026-12-13): accepting cov_court_filing changes what serious_items returns, so every cached employer result is stale
        import rule_status as _RSF
        _rs = _RSF.status('cov_court_filing')
        import lean_db as _LF
        _fc = sqlite3.connect(f'file:{_LF.DB}?mode=ro', uri=True, timeout=60)
        _rs = f"{_rs}|fj={_fc.execute('SELECT count(*), sum(same), sum(stated), count(stated) FROM filing_judge').fetchone()}"
        _fc.close()
    except Exception:
        _rs = '?'
    d = _deep_sig()
    if d:
        return hashlib.sha256((d + '|cov_court_filing=' + str(_rs)).encode()).hexdigest()
    h = hashlib.sha256()
    for name in ('evidence_fairness.py', 'lawsuit_rules.py', 'lawsuit_haiku.py', 'listing_pages.py'):
        h.update((HERE / name).read_bytes())
    return h.hexdigest()


def _employer_fingerprint(code, key, name, summaries, items, ex, ex_ns=None, nm_ns=None):
    """Everything report() reads for one employer: its name, its three summaries, its evidence items, and its exemption and non-matter rows."""
    import hashlib
    payload = json.dumps([code, key, name, list(summaries), items, ex_ns if ex_ns is not None else sorted(n for (k, n) in ex if k == key), nm_ns if nm_ns is not None else sorted(n for (k, n) in _NONMATTER if k == key)], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _by_key(pairs):
    """{key: sorted numbers} of (key, n) pairs. Grouped once: scanning 30,000 exemption rows twice for each of 29,000 employers was 1.8 billion comparisons a run."""
    out = {}
    for k, n in pairs:
        out.setdefault(k, []).append(n)
    return {k: sorted(v) for k, v in out.items()}


def _raw_fingerprint(base, ldb, sdb, key, name, summaries, bad_items, yes_set, norel_set, ex_ns, nonmatter_ns):
    """The same question as _employer_fingerprint, answered from the STORED TEXT the evidence is built from, so an unchanged employer needs no parsing at all (optimize go green, 2026-12-02: the audit took 36 s with
    every employer a cache hit, nearly all of it loading and parsing 1.9 million stored results to build the key). Everything evidence.items() reads is in it: the lean answer's sources, the lean results, the older
    pipelines' rows when both are empty (the same fallback as evidence.raw_items), the thrown-out numbers of this employer and, in `base`, the thrown-out urls and the loader's code."""
    import hashlib
    h = hashlib.sha256(base)
    a = ldb.execute('SELECT sources FROM answers WHERE key = ?', (key,)).fetchone()
    r = ldb.execute('SELECT results FROM sources WHERE key = ?', (key,)).fetchone()
    parts = [a[0] if a else None, r[0] if r else None]
    if all(x in (None, '', '[]') for x in parts):
        c = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
        j = sdb.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        parts += [c[0] if c else None, j[0] if j else None]
    for p in parts:
        h.update(b'\x01' if p is None else str(p).encode('utf-8', 'replace'))
        h.update(b'\x00')
    h.update(json.dumps([key, name, list(summaries), sorted(bad_items), sorted(yes_set) if yes_set is not None else None, sorted(norel_set),
                         ex_ns, nonmatter_ns], default=str).encode())      # this employer's exemption and non-matter numbers, grouped once (_by_key)
    return h.hexdigest()


def _employer_record(key, name, summaries, items, ex):
    """One employer's contribution to the audit, as plain JSON (so it can be cached)."""
    rep = report(key, name, summaries, items, ex)
    rec = {'serious': bool(serious_items(name, items)), 'omittedItems': len(rep['omitted']), 'unfair': bool(rep['unfair']), 'oneSided': bool(rep['oneSided']), 'why': [], 'omittedWhy': None}
    if rep['omitted']:
        rec['omittedWhy'] = f"serious matter omitted from the org summary: [{rep['omitted'][0]['n']}] {rep['omitted'][0]['family']}: {rep['omitted'][0]['title']}"
        rec['why'].append(rec['omittedWhy'])
    if rep['unfair']:
        rec['why'].append(f"summaries unfair to the evidence: tilt {rep['summaryTilt']} vs {rep['evidenceTilt']} (gap {rep['gap']}, serious weight {rep['summarySerious']} vs {rep['evidenceSerious']})")
    return rec


class _LazyRatings(dict):
    """{key: {n}} of the judge's results of one kind (match = 1 or 0) under the latest rubric, read PER EMPLOYER on first use (speed only, 2026-12-03): the audit used to load all ~1.5 million rows of both maps
    (about 1 s) in every run even when every employer is a cache hit; .get(key, default) answers the same sets from the (rhash, match, key) index, one employer at a time."""

    def __init__(self, match, rhash):
        super().__init__()
        self.match, self.rhash, self._c, self._pid, self._memo = match, rhash, None, None, {}

    def get(self, key, default=None):
        import os
        if key in self._memo:
            return self._memo[key] or default
        if self._c is None or self._pid != os.getpid():      # a connection is never shared with a forked worker
            import lean_db as L
            self._c, self._pid = L.connect(), os.getpid()
        s = {int(n) for (n,) in self._c.execute('SELECT n FROM item_ratings WHERE key = ? AND match = ? AND rhash = ?', (key, self.match, self.rhash))}
        self._memo[key] = s
        return s or default


def _rating_sigs():
    """({key: 'count.max rowid'} for match = 1, the same for match = 0) under the latest rubric from the covering index: every item_ratings write is an INSERT OR REPLACE (a new rowid) or a DELETE, so a changed set always changes its (count, max rowid)."""
    import judge_rubric as JR
    import lean_db as L
    y, z = {}, {}
    db = L.connect()
    try:
        for k, m, c, r in db.execute('SELECT key, match, count(*), max(rowid) FROM item_ratings WHERE rhash = ? AND match IN (0, 1) GROUP BY match, key', (JR.hash12(),)):
            (y if m == 1 else z)[k] = f'{c}.{r}'
    finally:
        db.close()
    return JR.hash12(), y, z


_SHARED = None      # what every chunk needs, loaded ONCE and inherited by the forked workers (optimize go green, 2026-12-02: each of the 40 chunks loaded 1.5 million judge rows and the whole cache again)


def _load_shared():
    import os
    import lean_db as L
    import evidence as EV
    ex = _exempt()
    use_cache = os.environ.get('AUDIT_CACHE', '1') != '0'
    sigs = None
    try:      # the judge's maps are read per employer, on a cache miss only (_LazyRatings); a failure falls back to the whole loads as before
        import judge_rubric as JR
        rh, ysig, nsig = _rating_sigs()
        yes, norel = _LazyRatings(1, rh), _LazyRatings(0, rh)      # the owner, 2026-11-18: a finding the judge rated relevant: no (about another employer, or a dead link) is not a matter the summary must state: no sentence may cite it
        sigs = (rh, ysig, nsig)
    except Exception:
        yes = _yes_map()
        norel = _norel_map()
    code = _code_fingerprint()
    cached = {}
    if use_cache:
        try:
            cc = sqlite3.connect(str(CACHE_DB), timeout=120)
            cc.execute('CREATE TABLE IF NOT EXISTS ef (key TEXT PRIMARY KEY, fp TEXT NOT NULL, rec TEXT NOT NULL)')
            if 'pre' not in {r[1] for r in cc.execute('PRAGMA table_info(ef)')}:
                cc.execute("ALTER TABLE ef ADD COLUMN pre TEXT NOT NULL DEFAULT ''")
                cc.commit()
            if 'pre2' not in {r[1] for r in cc.execute('PRAGMA table_info(ef)')}:
                cc.execute("ALTER TABLE ef ADD COLUMN pre2 TEXT NOT NULL DEFAULT ''")
                cc.commit()
            cached = {k: (fp, rec, pre, pre2) for k, fp, rec, pre, pre2 in cc.execute('SELECT key, fp, rec, pre, pre2 FROM ef')}
            cc.close()
        except sqlite3.Error:
            cached = {}
    import hashlib
    from pathlib import Path as _P
    from collections import defaultdict
    ldb = L.connect()
    bad_by_key = defaultdict(set)
    try:
        for k, n in ldb.execute('SELECT key, n FROM invalid_items'):
            bad_by_key[k].add(n)
    except sqlite3.Error:
        use_cache = False
    ldb.close()
    base = hashlib.sha256(json.dumps([code, ('deep' if _deep_sig() else hashlib.sha256(_P(EV.__file__).read_bytes()).hexdigest()), sorted(EV.invalid_urls())]).encode()).digest()      # hashed ONCE: the url list is megabytes
    return {'ex_by': _by_key(ex), 'nm_by': _by_key(_NONMATTER), 'ex': ex, 'use_cache': use_cache, 'yes': yes, 'norel': norel, 'code': code, 'cached': cached, 'bad_by_key': bad_by_key, 'base': base, 'sigs': sigs}


def _audit_chunk(keys):
    import lean_db as L
    import evidence as EV
    g = _SHARED or _load_shared()
    ex, use_cache, yes, norel, code, cached, bad_by_key, base = (g[x] for x in ('ex', 'use_cache', 'yes', 'norel', 'code', 'cached', 'bad_by_key', 'base'))
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    ldb = L.connect()
    fresh = []
    res = {'employers': 0, 'withSerious': 0, 'omitting': 0, 'omittedItems': 0, 'unfair': 0, 'oneSided': 0, 'failing': {}, 'examples': [], 'omittedKeys': {}, 'unfairKeys': {}, 'cacheHits': 0}
    for key in keys:
        r = s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r:
            continue
        name, summaries = r[0] or key, (r[1] or '', r[2] or '', r[3] or '')
        hit = cached.get(key)
        sigs = g.get('sigs')
        pre2 = ''
        pre = None
        if sigs is not None:      # the cheap key first: the judge's sets as (count, max rowid) from one index scan, no per-employer rating reads (speed only, 2026-12-03)
            try:
                pre2 = _raw_fingerprint(base, ldb, s, key, name, summaries, bad_by_key.get(key, ()), [f'{sigs[0]}|{sigs[1].get(key, "")}'], [sigs[2].get(key, '')], g['ex_by'].get(key, []), g['nm_by'].get(key, []))
            except (sqlite3.Error, AttributeError, TypeError):
                pre2 = ''
        if use_cache and hit and pre2 and hit[3] == pre2:
            rec = json.loads(hit[1])
            res['cacheHits'] += 1
            continue_hit = True
        else:
            continue_hit = False
        if not continue_hit:
            try:
                pre = _raw_fingerprint(base, ldb, s, key, name, summaries, bad_by_key.get(key, ()), yes.get(key, set()) if yes is not None else None, norel.get(key, ()) if isinstance(norel, dict) else (), g['ex_by'].get(key, []), g['nm_by'].get(key, []))
            except (sqlite3.Error, AttributeError, TypeError):
                pre = ''
        if continue_hit:
            pass
        elif use_cache and hit and pre and hit[2] == pre:
            rec = json.loads(hit[1])
            res['cacheHits'] += 1
            if pre2:
                fresh.append((key, hit[0], hit[1], pre, pre2))      # the same record, now also keyed by the cheap signature
        else:
            items = EV.items(key)
            if yes is not None:
                items = [x for x in items if int(x.get('n') or 0) in yes.get(key, set())]
            fp = _employer_fingerprint(code, key, name, summaries, items, ex, g['ex_by'].get(key, []), g['nm_by'].get(key, []))
            if use_cache and hit and hit[0] == fp:
                rec = json.loads(hit[1])
                res['cacheHits'] += 1
            else:
                rec = _employer_record(key, name, summaries, items, ex)
            fresh.append((key, fp, json.dumps(rec), pre, pre2))
        res['employers'] += 1
        res['withSerious'] += 1 if rec['serious'] else 0
        if rec['omittedWhy']:
            res['omitting'] += 1
            res['omittedItems'] += rec['omittedItems']
            res['omittedKeys'][key] = rec['omittedWhy']
        if rec['unfair']:
            res['unfair'] += 1
            res['oneSided'] += 1 if rec['oneSided'] else 0
            res['unfairKeys'][key] = 'x'
        if rec['why']:
            res['failing'][key] = rec['why']
            if len(res['examples']) < 8:
                res['examples'].append(f"{key}: {rec['why'][0]}")
    if use_cache and fresh:
        try:
            cc = sqlite3.connect(str(CACHE_DB), timeout=120)
            with cc:
                cc.executemany('INSERT OR REPLACE INTO ef (key, fp, rec, pre, pre2) VALUES (?,?,?,?,?)', fresh)
            cc.close()
        except sqlite3.Error:
            pass      # the cache is only a speed-up: a busy or unwritable cache never changes the audit's answer
    return res


def audit(sample=None, workers=None):
    """Employers are independent: the keys are split over worker processes (2026-11-13, the owner: make green faster; 167 s serial) and the partial results merged."""
    import lean_db as L
    G = L.visible_grades()
    keys = sorted(G)
    if sample:
        import random
        random.Random(5).shuffle(keys)
        keys = keys[:sample]
    import os
    workers = workers or max(1, min(10, (os.cpu_count() or 4) - 2))
    chunks = [keys[i::workers * 4] for i in range(workers * 4)]       # interleaved: every chunk has a similar mix
    global _SHARED
    _SHARED = _load_shared()
    if workers == 1:
        parts = [_audit_chunk(keys)]
    else:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(workers) as pool:
            parts = pool.map(_audit_chunk, [c for c in chunks if c])
    _SHARED = None
    res = {'employers': 0, 'withSerious': 0, 'omitting': 0, 'omittedItems': 0, 'unfair': 0, 'oneSided': 0, 'failing': {}, 'examples': [], 'omittedKeys': {}, 'unfairKeys': {}, 'cacheHits': 0}
    for p in parts:
        for k in ('employers', 'withSerious', 'omitting', 'omittedItems', 'unfair', 'oneSided', 'cacheHits'):
            res[k] += p[k]
        for k in ('failing', 'omittedKeys', 'unfairKeys'):
            res[k].update(p[k])
        res['examples'].extend(p['examples'])
    res['examples'] = res['examples'][:8]
    return res


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        n = int(a[a.index('--sample') + 1]) if '--sample' in a else None
        r = audit(n)
        if '--json' in a:
            print(json.dumps(r))
        else:
            print({k: v for k, v in r.items() if k not in ('failing', 'examples', 'omittedKeys', 'unfairKeys')})
            for e in r['examples']:
                print(' ', e)
    elif a[:1] == ['report']:
        import lean_db as L
        import evidence as EV
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        a[1] = a[1].replace('~', ' ')      # 2026-11-30: dbc.sh splits its arguments on spaces, so a key with spaces is written with tildes
        r = s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (a[1],)).fetchone()
        print(json.dumps(report(a[1], r[0], (r[1], r[2], r[3]), EV.items(a[1])), indent=1))
    elif a[:1] == ['filings']:      # filings [--sample N] [--json]: CANDIDATE measurement (2026-12-13, the owner: "it should flag missing filings: X employers have a filing missing from their org health summary"). READ-ONLY: it never
        # feeds the go green check. A FILING is an evidence item on a court-docket host, about the employer, with a year, that says a complaint / petition / motion was filed (or names plaintiffs and defendants) and that
        # item_score scores 0 (no keyword family), so the serious-matter audit above never asks for it. It is MISSING when the org summary neither cites it nor states a same-matter sentence (included()).
        import lean_db as L
        import evidence as EV
        if '--register' in a:
            import rule_status as _RS0
            print('registered cov_court_filing as a candidate:', _RS0.register('cov_court_filing', 'evidence_fairness.py', 'candidate', 'main session', 'coverage rule: a court filing against the employer on a docket host that no keyword family scores; measured by evidence_fairness.py filings'))
        _N = int(a[a.index('--sample') + 1]) if '--sample' in a else 3000
        _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _total = _s.execute("SELECT COUNT(*) FROM scraped_employer_cache WHERE ai_summary IS NOT NULL AND ai_summary != ''").fetchone()[0]
        _rows = _s.execute("SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL AND ai_summary != '' ORDER BY random() LIMIT ?", (_N,)).fetchall()
        if '--full' in a:
            DEFENDANT_MIN = 0.99
        if '--state' in a:
            STATE_TEST = True      # measure the namesake test (off by default)
        _dump = []
        _with = _miss = 0
        _ex = []
        for _k, _nm, _org, _imp, _qol in _rows:
            _hit = [_i for _n_, _f_, _i in filing_items(_nm, EV.relevant_items(_k), (_org or '', _imp or '', _qol or ''))]
            if not _hit:
                continue
            _with += 1
            _gone = [_i for _i in _hit if not included(_org or '', int(_i.get('n') or 0), 'legal', _i)]
            if _gone and '--dump' in a and len(_dump) < (int(a[a.index('--cap') + 1]) if '--cap' in a else 60):
                _g0 = _gone[0]
                _dump.append({'key': _k, 'name': _nm, 'n': _g0.get('n'), 'title': str(_g0.get('title', ''))[:200], 'url': str(_g0.get('url') or ''), 'date': str(_g0.get('date') or ''), 'role': filing_role(_nm, str(_g0.get('title', '')) + ' ' + str(_g0.get('excerpt') or ''), str(_g0.get('title', ''))), 'excerpt': re.sub(r'\s+', ' ', str(_g0.get('excerpt') or _g0.get('passage') or ''))[:700], 'orgSummary': (_org or '')[:500]})
            if _gone:
                _miss += 1
                if len(_ex) < (40 if '--show' in a else 12):
                    _g = _gone[0]
                    _ex.append(f"{_k}: [{_g.get('n')}] {str(_g.get('title', ''))[:90]}" + ((' || ' + str(_g.get('domain') or '')[:24] + ' | ' + filing_role(_nm, str(_g.get('title', '')) + ' ' + str(_g.get('excerpt') or ''), str(_g.get('title', '')))[:9] + ' | ' + re.sub(r'\s+', ' ', str(_g.get('excerpt') or ''))[:230]) if '--show' in a else ''))
        if '--dump' in a:
            Path(a[a.index('--dump') + 1]).write_text(json.dumps(_dump, indent=1))
        print(json.dumps({'sampled': len(_rows), 'ofEmployers': _total, 'withDocketFiling': _with, 'filingMissingFromOrg': _miss, 'estimatedMissingEmployers': round(_miss * _total / max(1, len(_rows))), 'examples': _ex}))
    elif a[:1] == ['namehits'] and '--dump' in a:      # namehits --dump FILE (2026-12-13): up to 30 random live hits of the candidate rule legal_person_named, for the acceptance read
        import random
        import style_rules as SR
        _aud = SR.audit(sample_n=8000, seed=11)
        _keys = list(_aud['rules'].get('legal_person_named', {}).get('keys', []))
        random.Random(11).shuffle(_keys)
        _sdb = sqlite3.connect(f'file:{SR.L.SERVER_DB}?mode=ro', uri=True)
        _out = []
        for _k in _keys:
            if len(_out) >= 30:
                break
            _f = SR.findings(SR._texts(_sdb, _k), 'us', SR.sources_of(_k), _k, _k)
            for _it in _f.get('legal_person_named', [])[:1]:
                import rules_names_legal as _RNL
                _bare = re.sub(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]', '', _it[1])
                _out.append({'key': _k, 'field': _it[0], 'flagged_names': _RNL.person_names(_bare, _k), 'sentence': _it[1]})
        Path(a[a.index('--dump') + 1]).write_text(json.dumps(_out, indent=1))
        print(len(_keys), 'employers hit;', len(_out), 'dumped')
    elif a[:1] == ['filing-plan']:      # filing-plan: the court filings that no summary covers yet and that no reader has judged to be about THIS organisation, written to python/lean/filing_todo.json (the owner's goal, 2026-12-13: a same-company check before a filing is required)
        import lean_db as L
        import evidence as EV
        REQUIRE_JUDGED = False
        _jc = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
        _done = {(k, int(n)) for k, n in _jc.execute('SELECT key, n FROM filing_judge')}
        _same_nostated = {(k, int(n)) for k, n in _jc.execute('SELECT key, n FROM filing_judge WHERE same = 1 AND stated IS NULL')}
        _sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _todo = []
        for _k, _nm, _org, _imp, _qol in _sdb.execute("SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL AND ai_summary != ''"):
            try:
                _hit = filing_items(_nm, EV.relevant_items(_k), (_org or '', _imp or '', _qol or ''))
            except Exception:
                continue
            for _n_, _f_, _i in _hit:
                if included(_org or '', _n_, 'legal', _i):
                    continue
                _stage = 'same' if (_k, _n_) not in _done else ('stated' if (_k, _n_) in _same_nostated else None)
                if _stage is None:
                    continue
                _todo.append({'stage': _stage, 'org': re.sub(r'\\s+', ' ', _org or '')[:3000], 'key': _k, 'n': _n_, 'name': _nm, 'title': str(_i.get('title', ''))[:200], 'url': str(_i.get('url') or ''), 'date': str(_i.get('date') or ''),
                              'excerpt': re.sub(r'\s+', ' ', str(_i.get('excerpt') or _i.get('passage') or ''))[:600], 'does': re.sub(r'\s+', ' ', _imp or '')[:380], 'run': re.sub(r'\s+', ' ', _org or '')[:380]})
        (HERE / 'filing_todo.json').write_text(json.dumps(_todo))
        print(json.dumps({'toJudge': len(_todo), 'alreadyJudged': len(_done)}))
    elif a[:1] == ['filing-claim'] and len(a) > 1:      # filing-claim WORKER [--n 8]: a sheet of filings to judge (leases last 60 minutes)
        import lean_db as L
        import time as _t
        _n = int(a[a.index('--n') + 1]) if '--n' in a else 8
        _todo = json.loads((HERE / 'filing_todo.json').read_text()) if (HERE / 'filing_todo.json').exists() else []
        _c = sqlite3.connect(str(L.DB), timeout=60)
        _done = {(k, int(n)) for k, n in _c.execute('SELECT key, n FROM filing_judge')}
        _held = {(k, int(n)) for k, n in _c.execute('SELECT key, n FROM filing_claims WHERE at > ?', (_t.time() - 3600,))}
        _same_nostated = {(k, int(n)) for k, n in _c.execute('SELECT key, n FROM filing_judge WHERE same = 1 AND stated IS NULL')}
        _pick = [x for x in _todo if (x['key'], x['n']) not in _held and (((x.get('stage') or 'same') == 'same' and (x['key'], x['n']) not in _done) or (x.get('stage') == 'stated' and (x['key'], x['n']) in _same_nostated))][:_n]
        if not _pick:
            print('NO MORE WORK')
        else:
            _sid = f"fj{int(_t.time())}-{a[1]}"
            (HERE / 'work').mkdir(exist_ok=True)
            _lines = []
            for _i, _x in enumerate(_pick, 1):
                if x_stage_is_stated(_x):
                    _lines.append(f"## [{_i}] TASK stated   employer: {_x['name']}\nCOURT ITEM: {_x['title']}\n  url: {_x['url']}  date: {_x['date']}\n  text: {_x['excerpt']}\nTHE EMPLOYER'S ORG HEALTH SUMMARY (the whole text to check):\n{_x.get('org') or '(none)'}\n")
                else:
                    _lines.append(f"## [{_i}] TASK same   employer: {_x['name']}\nWHAT IT DOES (summary): {_x['does'] or '(none)'}\nHOW IT IS RUN (summary): {_x['run'] or '(none)'}\nCOURT ITEM: {_x['title']}\n  url: {_x['url']}  date: {_x['date']}\n  text: {_x['excerpt']}\n")
                _c.execute('INSERT OR REPLACE INTO filing_claims (key, n, worker, sheet, at) VALUES (?,?,?,?,?)', (_x['key'], _x['n'], a[1], _sid, _t.time()))
            _c.commit()
            _sf = HERE / 'work' / f'{_sid}.md'
            _sf.write_text('\n'.join(_lines))
            (HERE / 'work' / f'{_sid}.keys.json').write_text(json.dumps([[x['key'], x['n'], x.get('stage') or 'same'] for x in _pick]))
            print(json.dumps({'sheet': _sid, 'sheet_file': str(_sf), 'out_file': str(HERE / 'work' / f'{_sid}.out.json'), 'count': len(_pick)}))
        _c.close()
    elif a[:1] == ['filing-file'] and len(a) > 3:      # filing-file SHEET OUT_FILE WORKER: [{"i": 1, "same": 1|0, "why": "..."}, ...] one per numbered entry
        import lean_db as L
        import time as _t
        _keys = json.loads((HERE / 'work' / f'{a[1]}.keys.json').read_text())
        _rows = json.loads(Path(a[2]).read_text())
        _rows = _rows.get('labels', _rows) if isinstance(_rows, dict) else _rows
        _c = sqlite3.connect(str(L.DB), timeout=60)
        _ok = 0
        _bad = []
        for _r in _rows:
            try:
                _i = int(_r['i'])
                _stage = _keys[_i - 1][2] if len(_keys[_i - 1]) > 2 else 'same'
                _same = int(_r['stated'] if _stage == 'stated' else _r['same'])
                _why = str(_r.get('why', '')).strip()
                assert 1 <= _i <= len(_keys) and _same in (0, 1) and len(_why) >= 15
            except Exception:
                _bad.append(_r)
                continue
            if _stage == 'stated':
                _c.execute('UPDATE filing_judge SET stated = ? WHERE key = ? AND n = ?', (_same, _keys[_i - 1][0], int(_keys[_i - 1][1])))
            else:
                _c.execute('INSERT OR REPLACE INTO filing_judge (key, n, same, why, worker, at) VALUES (?,?,?,?,?,?)', (_keys[_i - 1][0], int(_keys[_i - 1][1]), _same, _why[:300], a[3], _t.time()))
            _c.execute('DELETE FROM filing_claims WHERE key = ? AND n = ?', (_keys[_i - 1][0], int(_keys[_i - 1][1])))
            _ok += 1
        _c.commit()
        _c.close()
        print(json.dumps({'filed': _ok, 'of': len(_keys), 'rejected': _bad[:3]}))
    elif a[:1] == ['explain'] and len(a) > 2:      # explain KEY~WITH~TILDES N (read-only debugging aid, 2026-12-13): which filter of item_score keeps one evidence item from counting as a serious matter
        import lean_db as L
        import evidence as EV
        from listing_pages import listing_page
        _k, _n = a[1].replace('~', ' '), int(a[2])
        _s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _name = _s.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (_k,)).fetchone()[0]
        _it = next(x for x in EV.items(_k) if int(x.get('n') or 0) == _n)
        _text = f"{_it.get('title', '')} {_it.get('excerpt') or _it.get('passage') or ''}"
        _host = str(_it.get('domain') or re.sub(r'^https?://([^/]+).*$', r'\1', str(_it.get('url') or ''))).lower()
        _out = {'host': _host, 'families': [f for f, rx in SERIOUS.items() if rx.search(_text)], 'year_in_text': bool(YEAR.search(_text)), 'lookalike_title': bool(LOOKALIKE.search(str(_it.get('title', '')))),
                'weak_host': bool(_weak(_host)), 'about_employer': bool(about_employer(_name, _it)), 'law_firm_notice': bool(_law_firm_notice(_text, _host)),
                'listing_page': bool(listing_page(_it.get('url'))), 'in_relevant_items': any(int(x.get('n') or 0) == _n for x in EV.relevant_items(_k)), 'score': item_score(_name, _it)}
        try:
            import negative_articles as _NAe
            _out['source_year'] = _NAe.source_year(_it)
        except Exception as _e:
            _out['source_year'] = 'error ' + str(_e)[:60]
        print(json.dumps(_out))
    elif a[:1] == ['exempt-file']:      # exempt-file FILE.json [{key, n, reason}] (2026-11-30: dbc.sh splits its arguments on spaces, so a key or a reason with spaces cannot be passed on the command line)
        import lean_db as L
        _rows = json.loads(Path(a[1]).read_text())
        c = sqlite3.connect(str(L.DB), timeout=60)
        c.execute('CREATE TABLE IF NOT EXISTS serious_exempt (key TEXT, n INTEGER, reason TEXT, at REAL, PRIMARY KEY (key, n))')
        for _r in _rows:
            assert len(str(_r['reason'])) >= 20, 'a reason of at least 20 characters is required'
            c.execute('INSERT OR REPLACE INTO serious_exempt (key, n, reason, at) VALUES (?,?,?,strftime("%s","now"))', (_r['key'], int(_r['n']), _r['reason']))
        c.commit()
        print(json.dumps({'exempted': len(_rows)}))
    elif a[:1] == ['exempt']:
        import lean_db as L
        c = sqlite3.connect(str(L.DB), timeout=60)
        c.execute('CREATE TABLE IF NOT EXISTS serious_exempt (key TEXT, n INTEGER, reason TEXT, at REAL, PRIMARY KEY (key, n))')
        c.execute('INSERT OR REPLACE INTO serious_exempt (key, n, reason, at) VALUES (?,?,?,strftime("%s","now"))', (a[1].replace('~', ' '), int(a[2]), a[3].replace('~', ' ')))      # tildes stand for spaces in a key and the reason (every other tool does this; 2026-12-16 fix: a key typed with tildes was stored with them and exempted nothing)
        c.commit()
        print('exempted')
    else:
        print(__doc__)
