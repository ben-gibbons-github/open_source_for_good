"""Step 4 rules private_relative (accepted 2026-12-05) and own_claim_reviewsite (REJECTED, keep it out of RULES)
CANDIDATE history of own_claim_reviewsite (2026-12-04, the step 5 fleet): a corporate OWNERSHIP / PARENTAGE / ACQUISITION claim ("is part of X", "is owned by X", "is a subsidiary of X", "was acquired by X",
"is listed as part of X") whose cited stored sources are ALL review-site or job-board pages (Glassdoor, Indeed, kununu, Comparably, AmbitionBox, Built In, ZipRecruiter ...). Those pages list a name-matched company, so a
namesake parent is a false ownership claim (Mears Group listed as part of Quanta Services, a different Mears Group Inc). Pure function of one sentence and its stored sources; CANDIDATES never pull or refuse.
Owned by ONE rule-building agent; findings() is called through style_rules._plug_run('fhost'). add(rule_id, (field, sentence)) per hit.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('private_relative',)      # ACCEPTED rule ids of this module (go green pulls their sentences)
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
OWN = re.compile(r"\b(?:(?:is|are|was|were)\s+(?:now\s+|currently\s+)?(?:listed\s+as\s+)?(?:a\s+(?:wholly[- ]owned\s+|majority[- ]owned\s+)?(?:subsidiary|division|unit|brand|business|arm)\s+of|part\s+of|owned\s+by|(?:wholly[- ])?acquired\s+by|bought\s+by)|(?:has|have)\s+been\s+(?:acquired|bought)\s+by|parent\s+company\s+is)\b", re.I)
REVIEW = ('glassdoor', 'indeed.', 'kununu', 'comparably', 'ambitionbox', 'builtin', 'ziprecruiter', 'jobted', 'simplyhired', 'careerbliss', 'monster.', 'payscale', 'jobstreet', 'naukri', 'reed.co.uk', 'totaljobs', 'cv-library', 'jooble', 'talent.com', 'teamblind', 'trustpilot', 'zippia', 'jobrapido', 'adzuna', 'salary.com', 'vault.com', 'ratemyemployer', 'seek.com', 'jora.')


def _host(c):
    return (str(c.get('domain') or '') + ' ' + str(c.get('url') or '')).lower()


OBJ = re.compile(r"^\s*(?:the\s+|an?\s+)?((?:[A-Z][\w&'.-]*)(?:\s+(?:of\s+|&\s+)?[A-Z][\w&'.-]*){0,3})")


def own_claim_reviewsite(bare, cited):
    m = OWN.search(bare)
    if not m or not cited:
        return False
    if not all(any(r in _host(c) for r in REVIEW) for c in cited):
        return False
    o = OBJ.match(bare[m.end():])
    if not o:
        return False      # "part of the work", "part of a job listing": not a parent company
    words = [w for w in re.findall(r"[A-Za-z0-9&]+", o.group(1)) if w.lower() not in ('group', 'the', 'of', 'inc', 'ltd', 'llc', 'plc')]
    if not words:
        return False
    key = ' '.join(words).lower()
    for c in cited:
        text = ' '.join(str(c.get(k) or '') for k in ('excerpt', 'passage', 'title', 'snippet', 'text')).lower()
        text = re.sub(r'[^a-z0-9& ]', ' ', text)
        if key in re.sub(r'\s+', ' ', text):
            return False      # a cited page does name that parent: namesake risk is lower, leave it
    return True      # the cited review-site pages never name that parent (or hold no text)


# private_relative (2026-12-05): a PRIVATE person's relative (a victim's, plaintiff's, employee's or official's spouse, child or parent) told in a legal or conduct matter. Family businesses, founding stories
# (public history), benefits, charities serving families, fund and product names and the generic "a family" / "a family member" / "a parent" are left alone.
_KIN = r"(?:wife|husband|spouse|daughter|son|baby|child|mother|father|brother|sister|grandson|granddaughter|grandchild|grandchildren|fianc\w+|widow|widower)(?![\w-])"
_ADJ = r"(?:(?:late|estranged|then|former|ex|minor|infant|adult|disabled|young|teenage|unborn|newborn|elderly|deceased|surviving|\d+[- ](?:year|month|week|day)[- ]old|[a-z]+[- ](?:year|month)[- ]old)[- ]+){0,3}"
KIN = re.compile(r"(?:\b(?:his|her|their|whose)\s+" + _ADJ + _KIN
                 + r"|\b(?:man|woman|patient|resident|student|employee|worker|officer|detective|veteran|physician|doctor|nurse|superintendent|president|chief|chair|director|manager|owner|plaintiff|decedent)(?:'|’)s\s+" + _ADJ + _KIN
                 + r"|\b(?:widow|widower)\s+of\s+an?\b|\b(?:surviving|estranged)\s+(?:wife|husband|spouse|daughter|son)\b)", re.I)
MATTER = re.compile(r"\b(?:sued|sues|suing|suit|suits|lawsuit|complaint|settle[ds]?|settlement|jury|court|ruled|ruling|wrongful|estate of|charged|arrest\w*|accus\w+|claim(?:s|ed|ing)?|ethics|audit\w*|harass\w+|assault\w*)\b", re.I)
NOTKIN = re.compile(r"\b(?:found(?:ed|er|ers|ing)|established|family[- ](?:owned|run|business)|owned (?:and (?:operated|run) )?by|(?:run|operated|led) by|benefits?|tuition|eligible|dependents|scholarship|insurance polic\w+|Fund for)\b", re.I)


def private_relative(bare):
    t = re.sub(r'"[^"]*"|“[^”]*”', ' ', bare)
    return bool(KIN.search(t) and MATTER.search(t) and not NOTKIN.search(t))


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    if not strip_cites:
        return
    for f, ss in sents.items():
        for s in ss:
            if private_relative(strip_cites(s)):
                add('private_relative', (f, s))
    if not sources or not cites:
        return
    for f, ss in sents.items():
        for s in ss:
            try:
                nums = cites(s)
                if not nums or any(n not in sources for n in nums):
                    continue
                cited = [sources[n] for n in dict.fromkeys(nums)]
                if own_claim_reviewsite(strip_cites(s), cited):
                    add('own_claim_reviewsite', (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    g = [{'domain': 'glassdoor.com'}]
    if not own_claim_reviewsite('Mears Group is listed as part of Quanta Services, according to its Glassdoor company page', g):
        bad.append('hit')
    if own_claim_reviewsite('Mears Group is listed as part of Quanta Services', [{'domain': 'quanta.com'}]):
        bad.append('own host')
    if own_claim_reviewsite('Mears employs 4,000 staff', g):
        bad.append('no claim')
    for s in ('A woman whose husband died after surgery sued the clinic', 'A mother sued, claiming negligence after her infant daughter died', "A lawsuit by a student's father reached the court"):
        if not private_relative(s):
            bad.append('relative: ' + s)
    for s in ('The business is run by a husband and wife', 'A family sued the district', 'Benefits cover employees and their spouse under a court settlement', 'The charity helps a mother feed her child', 'The Crane Fund for Widows and Children gave $5 million'):
        if private_relative(s):
            bad.append('not a relative: ' + s)
    return bad


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_fleet_host selftest:', 'ok' if not b else b)
