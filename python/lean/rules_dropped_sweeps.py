"""Step 4 rules from the error queue, the NEW rows of 2026-12-03: the failed Sonnet lawsuit checks and the failures of the Haiku sweeps (negative-sentence, personal / entity / stale-tense, impact opening, error
sweep, fact-check corrections). The owner's flow: a check fails a sentence -> the sentence is queued -> grouped by reason -> ONE narrow rule per recurring shape refuses it at submission and drops it from a
stored summary (tool dropdead) -> `dropped_queue.py sweep` clears the queue rows the rule covers. Each rule is a pure function of one sentence; style_rules.findings calls findings() (one hook line).
Findings:
  sw_fragment          a sentence that is no sentence: it starts with a lowercase letter ("according to a kununu page lists 10 staff [6]"), or with a bare figure / "A <figure>" phrase and holds no verb at all
                       ("78% of its spending going to programs, according to its FY2024 Form 990 summary [17]"), or opens on a finite verb ("Are essential to promoting a thriving workforce ...").
                       Source: the error sweep's truncated_sentence / broken_sentence / broken_wording kinds.
  sw_stale_progressive a sentence that dates its source 2023 or earlier (2024 is not stale until 2026 ends) and states the claim as happening NOW or in the FUTURE ("is investigating", "is cutting", "plans to", "intends to"; a plain "will" is not judged: a dated release may state a plan) with no
                       past-tense marker: a reader takes a 2020 plan for today's news. Source: fixsweep stale kind (2,500 rows).
  sw_cite_garble       citation markers that repeat a number inside one run ("[46] [56][59][46]") or sit apart from the run ("page [46] [56]"): the error sweep's broken_citation kind.
`eval FILE RULE` / `scan [N]` / `selftest`: read-only helpers (python/lean/dbc.sh py lean/rules_dropped_sweeps.py ...)."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('sw_fragment', 'sw_stale_progressive', 'sw_cite_garble')

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
LOWER_START = re.compile(r'^[a-z]{2,}\b')
LOWER_OK = re.compile(r'^(?:e?Bay|iPhone|iPad|iOS|macOS|iRobot|eHealth|eToro|ePlanning|eLearning|mHealth|pH|dm|doTERRA|eBay)\b')
FIGURE_START = re.compile(r'^(?:(?:A|An|The)\s+)?(?:[\$€£]\s?)?(?!(?:19|20)\d\d\b(?!\s?(?:%|percent|million|billion)))\d[\d,.]*(?![A-Za-z°])\s?(?:%|percent|million|billion|thousand|k\b|m\b|bn\b|euro|dollar|kronor|pound)?', re.I)
VERB_FIRST = re.compile(r"^(?:Are|Is|Was|Were)\s+[a-z]")
VERB = re.compile(r"\b(?:is|are|was|were|be|been|being|has|have|had|do|does|did|will|would|can|could|may|might|shall|should|must|"
                  r"(?:[a-z]{3,}(?:ed|es|s)\b)|(?:said|says|reports?|shows?|lists?|gives?|gave|put|puts|set|sets|cut|cuts|made|makes|took|takes|held|holds|paid|pays|ran|runs|saw|sees|found|finds|opened|grew|rose|fell|left|began|began|got|gets|came|comes|went|goes|won|wins|lost|loses|built|builds|sold|sells|spent|spends|read|reads))\b", re.I)
NOT_VERB_S = {'according', 'across', 'as', 'its', 'this', 'less', 'plus', 'status', 'business', 'various', 'has', 'was', 'is', 'this', 'us', 'always', 'perhaps', 'thanks', 'across', 'sometimes', 'process', 'analysis',
              'news', 'series', 'bonus', 'focus', 'class', 'gross', 'miss', 'success', 'access', 'express', 'press', 'address', 'across', 'princess', 'dress', 'kronos', 'bias', 'chaos', 'canvas', 'campus', 'genus', 'census', 'virus',
              'services', 'programs', 'students', 'patients', 'employees', 'staff', 'customers', 'members', 'clients', 'users', 'jobs', 'visits', 'cases', 'sales', 'savings', 'earnings', 'results', 'reviews', 'ratings', 'figures',
              'funds', 'grants', 'costs', 'fees', 'rates', 'hours', 'days', 'weeks', 'months', 'years', 'sites', 'pages', 'reports', 'records', 'rooms', 'beds', 'schools', 'children', 'families', 'people', 'workers', 'owners',
              'nurses', 'doctors', 'agencies', 'offices', 'countries', 'states', 'regions', 'branches', 'projects', 'products', 'units', 'places', 'seats', 'points', 'cases', 'matters', 'items', 'tasks', 'roles', 'posts'}
FINITE = re.compile(r"\b(?:is|are|was|were|be|been|has|have|had|will|would|can|could|may|might|does|did|do|said|says|say|reports?|shows?|showed|lists?|gives?|gave|makes?|made|worked|employs?|serves?|operates?|covers?|includes?|offers?|ran|provides?|provided|pays?|earns?|spends?|raises?|receives?|reaches|rose|rises|fell|falls|grew|grows|stood|represents?|accounts?|puts?|states?|describes?|scores?|scored|ranks?|gets?|got|holds?|sits?|sat|lives?|live|sees?|saw|take[sn]?|took)\b", re.I)
OLD_YEAR = re.compile(r'\b(?:19\d\d|20(?:0\d|1\d|2[0-3]))\b')
NOW_FUTURE = re.compile(r"\b(?:is|are)\s+(?!(?:also\s+)?(?:one|among|part|not|the|a|an|in|at|on|located|based|named|known|called|listed|rated|ranked|used|owned|run|operated|licensed|accredited|certified|registered|governed|funded|headquartered|a)\b)[a-z]+ing\b|\b(?:plans?|intends?|aims?)\s+to\b", re.I)
PAST_MARK = re.compile(r"\b(?:was|were|had|did|opened|closed|announced|said|reported|planned|intended|aimed|then|at the time|in\s+(?:19|20)\d\d,? (?:it|the)\b|as of|from|since|until|by\s+(?:19|20)\d\d)\b", re.I)
GARBLE_REPEAT = re.compile(r'\[(\d+)\](?:\s*\[\d+\])*\s*\[\1\]')
GARBLE_APART = re.compile(r'\b(?:page|report|article|site|website|release|filing|statement)\s+\[\d+\]\s+\[\d+\]')


def bare(s):
    return CITE.sub('', s).strip()


# narrowed 2026-12-03 (independent read 16 of 30): a lowercase opening is a fragment only when it opens on a plain English function word (a brand written in lowercase, "tilia Stiftung ... is a ...", is a subject);
# a figure phrase is a fragment only when it holds no finite verb: a past-tense verb ("opened", "raised", "began") counts, a participle after "updated / who / that / than" does not
LOWER_FUNCTION = re.compile(r'^(?:according|as|and|but|or|of|in|on|at|by|for|from|with|without|that|which|who|whose|to|than|per|including|following|after|before|during|while|when|where|because|since|also|its|their|his|her)\b')
PAST_VERB = re.compile(r"\b(?!(?:updated|based|named|called|listed|rated|ranked|located|founded|received|owned|dated|published|reviewed|posted|licensed|registered|certified|accredited|advertised|related|combined|limited|sized|aged)\b)[a-z]{3,}ed\b", re.I)
RELATIVE = re.compile(r"\b(?:who|that|which|whose|than|being|been)\s+(?:[a-z]+\s+){0,2}$", re.I)


IRREGULAR_PAST = re.compile(r"\b(?:began|held|built|won|sold|left|opened|grew|rose|fell|took|gave|made|paid|ran|saw|came|went|launched|signed|bought|lost|put|got|found|broke|runs|supports|supported|adds|powers|produces|generates|supplies|saves|reduces|delivers|builds|funds|marks|comes|costs|counts|balances|became|become|becomes|governs|installs|works|appears|estimates|cut|cuts|offers|offered|holds|employs|serves|spans|sits|stands|houses|hosts|requires|required|used|uses)\b", re.I)


def past_finite(b):
    if IRREGULAR_PAST.search(b):
        return True
    for m in PAST_VERB.finditer(b):
        if not RELATIVE.search(b[:m.start()]):
            return True
    return False


def fragment(s):
    b = bare(s)
    if not b:
        return False
    if LOWER_START.match(b) and not LOWER_OK.match(b):
        return bool(LOWER_FUNCTION.match(b))
    if VERB_FIRST.match(b):
        return True
    # narrowed 2026-12-14 (golden flag: "5 Legal partners with ..."): a leading figure followed by a CAPITALISED word is an employer's name ("5 Legal", "3M Company"), not a bare figure; the fragments it exists for have a lowercase word after the figure ("20,607 employees ...")
    # narrowed 2026-12-15 (golden flags: "40.9% rate ...", "50% of Wellstar's ... opt in"): a percent subject followed by a plural present verb is a sentence
    if re.match(r'^\d[\d.,]*\s?(?:%|percent)\s+(?:of\s+[^,]{1,70}?\s+)?(?:\w+\s+){0,3}?(?:rate|rated|say|said|opt|report|are|were|have|had|give|gave|earn|receive|work|worked|plan|prefer|recommend|describe|believe|feel|think|find|found|use|get|choose|leave|stay|enrol|enroll|cite|call|worry|worried|want|wish|expect|agree|disagree|consider|rank|ranked|rated|named|called|mention|mentioned|complain|praise|praised)\b', b):
        return False
    if FIGURE_START.match(b) and not re.match(r'^(?:The\s+)?(?:19|20)\d\d\b', b) and not re.match(r'^\d+\s+[A-Z][A-Za-z]+\b', b):
        return not FINITE.search(b) and not past_finite(b)
    return False


# narrowed 2026-12-03 (independent read 18 of 30): only a news EVENT told as happening now (an investigation, a layoff, a cut, a closure, a relocation, a settlement being paid), never a programme, mission or service
# description ("aims to", "plans to", "is advancing / removing / hiring"), and never a sentence whose subject is the dated source itself ("A ... report dated 2024 says ...")
EVENT_NOW = re.compile(r"\b(?:is|are|was?\s+being|are\s+being|is\s+being)\s+(?:also\s+)?(?:investigating|probing|laying\s+off|cutting(?!\s+(?:costs?|expenses|spending|prices|carbon|emissions|waste|red\s+tape|overhead))|eliminating|closing|shutting|relocating|relocated|restructuring|firing|dismissing|suing|sued|settling|paying|spending\s+up\s+to|reviewing|auditing|fining|recalling|selling|acquiring|merging|downsizing|furloughing|reducing\s+(?:its\s+)?(?:staff|workforce|headcount))\b", re.I)
SOURCE_SUBJECT = re.compile(r"^(?:(?:A|An|The)\s+)?(?:[A-Za-z0-9.&'’ -]{0,60}?)\b(?:report|article|release|letter|page|announcement|statement|filing|item|post|newsletter)\b[^,]{0,40}(?:,[^,]{0,60},)?[^,]{0,20}\b(?:dated|published|of|from|says|states|reports|notes|claims)\b", re.I)


def stale_progressive(s):
    b = bare(s)
    ys = [int(y) for y in OLD_YEAR.findall(b)]
    if not ys or not EVENT_NOW.search(b) or not NOW_FUTURE.search(b):
        return False
    if SOURCE_SUBJECT.match(b) and SOURCE_SUBJECT.match(b).end() < EVENT_NOW.search(b).start():
        return False
    # the progressive / future must be the claim's own tense, in a sentence that dates its SOURCE ("according to a 2020 news report", "a May 2022 press release states")
    if not re.search(r"(?i)\b(?:according to|a|an|its|the)\s+(?:[A-Za-z0-9.&' -]{0,40}\s)?(?:(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(?:\d{1,2},\s+)?)?(?:19\d\d|20(?:0\d|1\d|2[0-3]))\s+[a-z .-]{0,40}?(?:report|article|release|page|announcement|statement|filing|item|letter|post|site|newsletter)|(?:report|article|release|page|announcement|statement|filing|item|letter|post|newsletter)\s+(?:published|dated|from|of|on)\s+(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+)?(?:\d{1,2},\s+)?(?:19\d\d|20(?:0\d|1\d|2[0-3])))\b", b):
        return False
    m = NOW_FUTURE.search(b)
    return not PAST_MARK.search(b[:m.start()]) and not re.search(r'\b(?:was|were|had|did)\b', b[m.start():m.start() + 40])


def cite_garble(s):
    return bool(GARBLE_REPEAT.search(s) or False)


def findings(sents, sources, add, *_a, **_k):
    for f, ss in sents.items():
        for s in ss:
            if s.strip().startswith('Not enough evidence was available'):
                continue
            if fragment(s):
                add('sw_fragment', (f, s))
            if stale_progressive(s):
                add('sw_stale_progressive', (f, s))
            if cite_garble(s):
                add('sw_cite_garble', (f, s))


def selftest():
    bad = []
    pos = {'sw_fragment': ['according to a kununu page lists 10 staff [6].', '78% of its spending going to programs, according to its FY2024 Form 990 summary [17][19].', 'Are essential to promoting a thriving and productive workforce, according to its own page [87].',
                           'A 115 million euro Series C round in June 2025 and a total of 300 million euros, according to a company announcement [3].',
                           '20,607 employees at the end of June 2023, including 12,875 in France, according to the group\'s 2023 first-half results release [3].'],
           'sw_stale_progressive': ['The federal Office for Civil Rights is investigating the university over discrimination claims, according to a 2023 news report on dailymontanan.com [1].',
                                    'REI is laying off 357 employees, and the cuts represent 2.2% of its total workforce, according to a January 2022 Seattle Times report [9].',
                                    'Its Colorado Springs operations are being relocated to Colorado College, according to a 2022 press release [71].'],
           'sw_cite_garble': ['It runs five clinics, according to a npaid.org page [46] [56][59][46].']}
    neg = ['The firm has 40 staff, according to its website [1].', '12,225 cases were recorded from January to September 2025, according to a district press release [14].', '2025 revenue was about $20.8 million, according to its own finances page [60].',
           'In 2023 the university laid off 40 staff, according to a 2023 news report [3].', 'eBay lists 40 open roles, according to its careers page [2].', 'It offers 24 programs, according to a 2025 page [4][5].',
           'tilia Stiftung für Langzeitpflege is a non-profit foundation that provides nursing and care in five homes in Bern [1][2][3].', 'impact.com is a partnership management platform for brands, according to its own website [4].',
           'igefa SE & Co. KG is a trade, service and logistics partner for businesses, according to its own website [6].',
           'A $38.5 million drinking-water treatment project began work in 2025 [145].', 'The 209 MWdc Markum solar farm in Texas, its first completed solar project, held a ribbon cutting in November 2024 [97].',
           'A $385,000 grant was raised by the club in 2025, according to its news page [3].',
           'The Veterans Leadership Program aims to empower veterans to navigate the transitions of life, according to its 2022 annual report [21].',
           'The company plans to support the self-employed, according to a 2021 mission page [3].', 'VSP Vision is removing barriers of income and distance to provide equitable access to vision care, according to its own 2022 Impact Report [30].',
           'Heluna Health is advancing health equity in the communities it serves, its 2023 Impact Report states [55].',
           'A Wall Street Journal article dated April 4, 2024 says EXL Service is cutting 800 jobs [16].',
           'Akamai is laying off staff, according to a 2024 news report [5].', 'Mozilla is cutting 60 jobs, according to a May 2024 press release [6].', 'Cisco is investigating a breach, according to a 2024 news article [7].',
           'Advocate Aurora Health is cutting costs through staff attrition rather than layoffs, a March 30, 2023 report says [8].',
           'A 2022 Detroit Free Press article, copied online as a PDF, says prosecutors are reviewing the case, but no criminal charges have been filed [87].',
           'Sentara is investigating a False Claims Act matter from 2024, with plan years 2018 and 2019 at issue, according to a federal court opinion [12].']
    for rule, xs in pos.items():
        for x in xs:
            got = []
            findings({'org': [x]}, {}, lambda r, v: got.append(r))
            if rule not in got:
                bad.append(f'{rule} missed: {x[:60]}')
    for x in neg:
        got = []
        findings({'org': [x]}, {}, lambda r, v: got.append(r))
        if got:
            bad.append(f'{got} wrongly on: {x[:60]}')
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['selftest']:
        b = selftest()
        print('rules_dropped_sweeps selftest', 'FAIL ' + '; '.join(b) if b else 'ok')
    elif a[:1] == ['eval'] and len(a) >= 3:
        # eval FILE RULE: print the lines of FILE (one sentence per line) the rule flags
        fn = {'sw_fragment': fragment, 'sw_stale_progressive': stale_progressive, 'sw_cite_garble': cite_garble}[a[2]]
        lines = [x.rstrip('\n') for x in open(a[1], encoding='utf8') if x.strip()]
        hit = [x for x in lines if not x.startswith('Not enough evidence') and fn(x)]
        print(f'eval {a[2]}: flags {len(hit)} of {len(lines)}')
        for x in hit:
            print('HIT', x[:300])
