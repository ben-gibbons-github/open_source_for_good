"""No personal names in the summaries (the owner, 2026-11-19: "No personal names are ever used in summaries. This is a drop test, so if the test finds any personal names of individuals, it drops all matching sentences, and then runs again. This should only catch names that belong to humans, not company names").

A sentence names a person when it holds a PERSON-LIKE name that stands in a PERSON CONTEXT:
  * person-like: two to four capitalised words (initials and particles such as van / de allowed) whose first word is a first name of the Names Corpus (server/data/people/first-names.txt, the list the
    server's read-time redaction uses), with no organisation word in it (Inc, Group, Foundation, University, Hospital, ...), no job-title word of its own, not part of the employer's own name and not
    an employer-like name ("Johnson & Johnson", "Wells Fargo" have no person context);
  * person context: a role right beside the name ("CEO Jane Doe", "Jane Doe, its founder", "the plaintiff Jane Doe"), "named / founded by / led by / headed by / run by Jane Doe", or a speech verb
    ("Jane Doe said / says / told / wrote / stated"), or "according to Jane Doe".
A bare "Mary Kay" or "Jack Daniel's" with no such context is a company name until proven otherwise and is never flagged.

    bash python/lean/dbc.sh py lean/people_names.py audit [--json]     # counts (and examples) over the visible employers' summaries
    bash python/lean/dbc.sh py lean/vet.py pull-names                  # drops every sentence that names a person (tool dropdead), then the check runs again
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parents[1]
NAMES_FILE = ROOT / 'server' / 'data' / 'people' / 'first-names.txt'

_UP = 'A-ZÀ-ÖØ-Þ'
_LO = 'a-zß-öø-ÿ'
TOKEN = rf"[{_UP}](?:[{_LO}'’-]|[{_UP}](?=[{_LO}]))+(?![{_UP}{_LO}])"
NAME = re.compile(rf"{TOKEN}(?:\s+(?:[{_UP}]\.|(?:de|van|von|der|den|da|del|della|di|la|le|bin|al|du|dos|das|ter|ten)(?=\s)|{TOKEN})){{1,3}}")

ORG_WORDS = set('''inc llc ltd plc lp llp group partners capital holdings ventures company co corporation corp foundation bank fund
  funds equity management associates university college school academy hospital hospitals health healthcare clinic systems services
  solutions technologies technology tech international global brands industries investments trust board council department agency
  authority network labs lab ag sa nv bv gmbh se institute center centre church society association club media energy motors pharma
  therapeutics sciences logistics consulting financial insurance realty properties hotels hotel resorts airlines communications studios
  entertainment america americas usa county city state national federal court commission union museum library press news times post
  journal magazine review reviews glassdoor indeed reddit linkedin google amazon microsoft apple street avenue road park valley river
  lake mountain north south east west island bay coast parish district region province republic kingdom village town township
  advisers advisors scheme sensors advantage rent owners traditional sachs kreme stanley schwab service course courses balance
  one two three four five six seven eight nine ten school schools program programs project projects center centers society fund
  department division office offices team teams staff employees workers jobs job careers career benefits pay salary salaries
  work working life culture management leadership policy policies report reports data
  award awards prize prizes point cross treatment addiction red recovery rehab care center centers medical dental family children kids youth women men community neighborhood'''.split())
NOT_FIRST = {'The', 'This', 'That', 'These', 'Its', 'Their', 'Our', 'His', 'Her', 'And', 'But', 'For', 'With', 'From', 'Chief', 'Executive', 'Officer', 'President', 'Vice', 'Founder', 'Owner', 'Chair', 'Director', 'Managing', 'General', 'Manager', 'Senior', 'Junior', 'Lead', 'Head', 'Former', 'Current', 'New', 'Interim', 'Acting'}

ROLE = (r"(?:chief\s+(?:[a-z]+\s+){1,2}officer|chief\s+executive|ceo|cto|cfo|coo|cio|cmo|chro|co-?founders?|founders?|co-?owners?|owners?|"
        r"(?:executive\s+)?vice[\s-]+presidents?|presidents?|chair(?:man|woman|person)?|directors?|executive\s+directors?|managing\s+directors?|"
        r"principal|superintendent|head\s+of\s+\w+|spokes(?:man|woman|person)|attorney|lawyer|judge|plaintiff|defendant|manager|supervisor|"
        r"administrator|chancellor|dean|pastor|partner|employee|former\s+employee|reviewer|teacher|nurse|doctor|dr\.?|mr\.?|mrs\.?|ms\.?)")
ROLE_BEFORE = re.compile(rf"(?:^|[\s(,]){ROLE}\s*,?\s+$", re.I)
ROLE_AFTER = re.compile(rf"^\s*,\s*(?:its|the|a|an|their|our|former|then-|new|interim|acting|longtime|current|founding)?\s*{ROLE}\b", re.I)
VERB_BEFORE = re.compile(r"\b(?:named|called|founded\s+by|co-?founded\s+by|led\s+by|headed\s+by|run\s+by|owned\s+by|chaired\s+by|said|told|wrote|stated|explained)\s+$", re.I)
VERB_AFTER = re.compile(r"^\s*(?:\(\w+\)\s*)?(?:said|told|wrote|stated|explained|described|noted|argued|founded|co-?founded|joined|became|was\s+named|is\s+the|was\s+the)\b", re.I)

_FIRST = None


def first_names():
    global _FIRST
    if _FIRST is None:
        try:
            _FIRST = {_fold(x.strip()) for x in NAMES_FILE.read_text().splitlines() if x.strip()}
        except OSError:
            _FIRST = set()
    return _FIRST


def _fold(s):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c)).lower()


def person_like(name, employer=''):
    words = [re.sub(r"['’]s$", '', w).lower() for w in name.split()]
    parts = [p for w in words for p in (w, *w.split('-'))]
    if any(p in ORG_WORDS for p in parts):
        return False
    first = name.split()[0]
    if first in NOT_FIRST:
        return False
    f = _fold(re.sub(r"['’]s$", '', first))
    if not all(p in first_names() for p in f.split('-')):      # a hyphenated first word counts only when every part is a first name ("Dallas-Fort Worth" is a place)
        return False
    e = (employer or '').strip().lower()
    if e and re.split(r'[^a-z0-9]+', e)[0] == _fold(re.sub(r"['’]s$", '', first)).split('-')[0]:      # an employer named after a first name ("Ashley Addiction Treatment" of Ashley, Inc.): its own name, not a person
        return False
    n = name.lower()
    return not (e and (n in e or e in n))


def names_in(sentence, employer=''):
    """The person names in one sentence (empty: none)."""
    out = []
    for m in NAME.finditer(sentence or ''):
        name = re.sub(r"['’]s$", '', m.group(0))
        if not person_like(name, employer):
            continue
        before = sentence[max(0, m.start() - 60):m.start()]
        after = sentence[m.end():m.end() + 80]
        if after.startswith("'s") or after.startswith('’s'):
            after = after[2:]
        if ROLE_BEFORE.search(before) or ROLE_AFTER.search(after) or VERB_BEFORE.search(before) or VERB_AFTER.search(after):
            out.append(name)
    return out


REPEATED = 3      # a name that appears in the summaries of this many different employers is an organisation or a place ("Charity Navigator", "Davis Polk"), not a person


def scan():
    """[(employer key, field, sentence, [names])] for every visible employer's sentence that names a person (a name repeated across REPEATED or more employers is an organisation, not a person)."""
    import lean_db as L
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    hits = []
    seen = {}
    import rowmemo as RM
    names_in('', '')      # loads the first-names list, so the version below covers what the matching reads
    version = RM.version_of(Path(__file__), NAMES_FILE, L.split_sentences, L.ABBREV)

    def one(row):      # one employer's sentences that name a person (remembered while its name and summaries are unchanged)
        key, name, a, i, q = row
        return [(field, x, n) for field, text in (('org', a), ('impact', i), ('qol', q)) for x in L.split_sentences(text or '') for n in [names_in(x, name or key)] if n]
    rows = [r for r in s.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache') if r[0] in G]
    for row, found in zip(rows, RM.run('people_names', rows, version, lambda r: '\x00'.join(str(x) for x in r[1:]), one)):
        for field, x, n in found:
            hits.append((row[0], field, x, n))
            for nm in set(n):
                seen.setdefault(nm, set()).add(row[0])
    s.close()
    out = []
    for key, field, x, n in hits:
        n2 = [nm for nm in n if len(seen.get(nm, ())) < REPEATED]
        if n2:
            out.append((key, field, x, n2))
    return out


def audit(limit_examples=8):
    import lean_db as L
    hits = scan()
    return {'sentences': len(hits), 'employers': len({h[0] for h in hits}), 'examples': [f'{k}: [{", ".join(n)}] {x[:150]}' for k, _f, x, n in hits[:limit_examples]], 'visible': len(L.visible_grades())}


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        print(json.dumps(audit()))
    elif a[:1] == ['test']:
        for t in a[1:]:
            print(names_in(t))
    else:
        print(__doc__)
