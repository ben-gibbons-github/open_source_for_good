"""Detectors for the error kinds the owner picked after the double Haiku sweep (2026-11-26): personal details (16), stale facts in the present tense (9), conflicting figures from one source (7, the red part).
Each detector takes one sentence (or a list) and answers precisely; python/lean/rulecheck.py scores them against the sweep (recall on the employers both readers flagged, and catches no reader flagged).
No module state, no database: style_rules.py, vet.py and rulecheck.py import them."""
import datetime
import re

CITE = re.compile(r'\[[\d,;\s–-]+\]')


def strip_cites(s):
    return re.sub(r'\s+', ' ', CITE.sub(' ', s or '')).strip()


# ------------------------------------------------------------------ 16 personal details
_KIN = r'(?:son|daughter|wife|husband|spouse|mother|father|mom|dad|brother|sister|grand(?:mother|father|son|daughter|parent)\w*|fianc\w+|girlfriend|boyfriend|child|children|kids?|niece|nephew|stepson|stepdaughter|partner)'
PERSONAL = [
    ('kin_possessive', re.compile(r"\b(?:his|her|their)\s+(?:(?:own|young|elderly|adult|teenage|newborn|late|ex-|former|\d+-year-old|\w+-year-old)\s+)*" + _KIN + r"\b(?!\s+(?:care|services|programs?|programmes|centers?|centres?))", re.I)),
    ('widow', re.compile(r"\b(?:widow|widower)s?\b", re.I)),
    ('age_of_person', re.compile(r"\b\d{1,2}-year-old\b|\ba \d{1,2}[- ]year[- ]old\b", re.I)),      # an exact age of one person; "aged 3 to 21" describes who a service is for, not a person
    ('family_of_named', re.compile(r"\b(?:mother|father|parents?|family|relatives?|survivors?)\s+of\s+(?:a|an|the|one)\s+(?:\w+\s+){0,3}(?:patient|resident|student|worker|employee|nurse|driver|victim|child|man|woman|boy|girl|veteran|client)\b", re.I)),
    ('person_story', re.compile(r"\b(?:a|an|one)\s+(?:former\s+|retired\s+|disabled\s+|elderly\s+|young\s+)?(?:woman|man|boy|girl|veteran|patient|resident|mother|father|teenager|toddler|infant)\b[^.;]{0,50}\b(?:died|was killed|was injured|suffered|was raped|was assaulted|was abused|was diagnosed|sued|filed a lawsuit|alleges|alleged)\b", re.I)),
]


def personal_hits(sentence):
    """[rule names] of the personal-detail patterns the sentence matches (individual people described by family tie, age, bereavement or their own story)."""
    t = strip_cites(sentence)
    return [n for n, rx in PERSONAL if rx.search(t)]


# ------------------------------------------------------------------ 9 stale facts in the present tense
_PRESENT = re.compile(r"\b(?:is|are|has|have|does|do|can|will|plans to|planning to|intends? to|aims? to|offers|provides|employs|operates|serves|runs|lists|reports|says|states|describes|shows|gives|includes|holds|makes|sells|owns|manages|supports|helps|delivers|builds|develops|produces|publishes|maintains|uses|requires|pays|receives|carries|covers|connects|treats|educates|teaches|invites|encourages|focuses|collects|distributes|generates|invests|lends|insures|repairs|recycles|installs|stands|remains|continues|appears|appear|lack|lacks|face|faces|spends|earns|charges|ships|trades|expects|wants|needs)\b", re.I)
_DET = frozenset('the a an its their his her our this that these those annual news year yearly financial audit survey review press study latest new inspection enforcement quarterly monthly weekly incident final interim draft sustainability impact progress board public police court agency company employer'.split())
_PAST_ANCHOR = re.compile(r"\b(?:founded|established|incorporated|formed|opened|launched|created|started|began|since|registered|acquired|merged|built|constructed|dating (?:back )?to|history of|years? (?:of|since)|anniversary|first|originally|then)\b", re.I)
_YEAR = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
_FY = re.compile(r"\bFY\s?(\d{2,4})\b", re.I)


def stale_cutoff(today=None):
    return (today or datetime.date.today()).year - 2


def stale_present(sentence, today=None):
    """True when a sentence states a fact tied to a year two or more years old in the PRESENT (or future) tense, so a reader takes it as true today (the owner, 2026-11-26: "stale information should use past tense").
    Ignored: a year that only dates a founding, a start or a history ("founded in 1998", "since 2005"), a sentence that already reads in the past tense, and sentences with a recent year."""
    t = strip_cites(sentence)
    years = [int(y) for y in _YEAR.findall(t)]
    for m in _FY.findall(t):
        y = int(m)
        years.append(2000 + y if y < 100 else y)
    if not years:
        return False
    cut = stale_cutoff(today)
    newest = max(years)
    if newest > cut:
        return False
    # every old year of the sentence sits in a founding / history clause, or the sentence is a plain "is a X founded in Y" definition
    anchored = True
    for m in _YEAR.finditer(t):
        window = t[max(0, m.start() - 40):m.start()]
        if not _PAST_ANCHOR.search(window):
            anchored = False
    if anchored and not _FY.search(t):
        return False
    for m in _PRESENT.finditer(t):      # a verb, not a noun: "its annual report" and "a news report" are not present-tense verbs
        before = re.findall(r"[A-Za-z']+", t[max(0, m.start() - 24):m.start()])
        if m.group(0).lower() in ('reports', 'lists', 'shows', 'holds', 'runs', 'builds', 'trades', 'ships', 'charges', 'faces', 'lack', 'face', 'appears', 'appear', 'stands', 'earns', 'spends', 'needs', 'wants', 'expects', 'covers', 'uses', 'pays', 'gives', 'makes', 'helps', 'supports', 'requires') and before and before[-1].lower() in _DET:
            continue
        return True
    return False


# ------------------------------------------------------------------ 7 conflicting figures from one source (the red part of rule 7)
_NUMNOUN = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(?:-|\s)?(units?|staff|employees|workers|members|students|patients|clients|beds|branches|offices|locations|stores|sites|schools|campuses|classrooms|vehicles|jobs|reviews|ratings|seats|rooms|homes|acres|trucks|farms|customers|users)\b", re.I)


def figure_slots(sentence):
    """{noun stem: set of numbers} for 'N <countable noun>' figures in a sentence (years and ratings excluded)."""
    out = {}
    for num, noun in _NUMNOUN.findall(strip_cites(sentence)):
        v = num.replace(',', '')
        if re.fullmatch(r'(?:19|20)\d\d', v):
            continue
        out.setdefault(noun.lower().rstrip('s'), set()).add(v)
    return out


def same_source_conflicts(sentences):
    """[(i, j, noun, vi, vj)] where two sentences cite a common source number and give different counts of the same kind of thing ('125 units' / '126 units'). Different sources disagreeing is NOT reported here (yellow flag only)."""
    cites = [set(n for g in re.findall(r'\[([\d,;\s–-]+)\]', s) for n in re.findall(r'\d+', g)) for s in sentences]
    slots = [figure_slots(s) for s in sentences]
    out = []
    for i in range(len(sentences)):
        for j in range(i + 1, len(sentences)):
            if not (cites[i] & cites[j]):
                continue
            for noun in set(slots[i]) & set(slots[j]):
                if not (slots[i][noun] & slots[j][noun]):
                    out.append((i, j, noun, sorted(slots[i][noun])[0], sorted(slots[j][noun])[0]))
    return out


# ------------------------------------------------------------------ 14 implausible numbers (yellow flag): a cut "100 staff, roughly 3 percent of its workforce" implies a workforce the same summary contradicts
_PCT_OF_WORKFORCE = re.compile(r"(?<![\w.])(\d[\d,]*)\s+(?:staff|employees|workers|jobs|people|positions)\b[^.;]{0,60}?(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)\s+of\s+(?:its|the|their)\s+(?:global\s+|total\s+|current\s+)?(?:workforce|staff|employees|headcount|employee base)", re.I)
_HEADCOUNT = re.compile(r"(?<![\w.])(\d[\d,]{2,})\s+(?:employees|staff|workers|people)\b", re.I)


def implied_workforce_conflicts(sentences):
    """[(sentence, implied, stated)] where 'N staff, P% of its workforce' implies a workforce more than 1.6x away from a headcount stated elsewhere in the same summary."""
    out = []
    stated = [int(m.replace(',', '')) for s in sentences for m in _HEADCOUNT.findall(strip_cites(s))]
    for s in sentences:
        m = _PCT_OF_WORKFORCE.search(strip_cites(s))
        if not m or not stated:
            continue
        n, p = int(m.group(1).replace(',', '')), float(m.group(2))
        if p <= 0:
            continue
        d = 0.5 if p == int(p) else 0.05      # a whole-number percent is rounded: 3 percent is 2.5 to 3.5
        lo, hi = n / ((p + d) / 100.0) * 0.85, n / (max(p - d, 0.01) / 100.0) * 1.15
        implied = n / (p / 100.0)
        close = min(stated, key=lambda h: abs(h - implied))
        if close and not (lo <= close <= hi):
            out.append((s, int(implied), close))
    return out
