"""Step 4 CANDIDATE rule (2026-12-13, the owner: "make sure that no filing or lawsuit ever names anyone by name"). Pure function of one sentence; findings() is called through style_rules._plug_run (tag 'lawnames').
It is a CANDIDATE (rule_status): it counts and reports but never pulls or refuses until golden.py rule-accept.

  legal_person_named   a sentence about a lawsuit, filing, charge, settlement or other legal event (the words in FILING, or lawsuits.is_lawsuit / is_event) that names an individual IN A PERSON CONTEXT:
                       a capitalised run whose first word is a first name (people_names.person_like), not an organisation / place / outlet word (NOT_A_PERSON) and not followed by a company suffix, and that
                       sits beside a role or speech word (people_names ROLE / VERB patterns) or after a party or person word (CONTEXT: by, against, v., plaintiff, defendant, former, employee, judge, Dr ...).
                       Version 2: version 1 had no context test and two Haiku readers found 0 of 30 hits were people (Turner Construction, Sound Transit, Max Planck, Michael Garron ...).

Acceptance read: bash python/lean/dbc.sh py lean/evidence_fairness.py namehits --dump FILE (30 random live hits with the flagged names), then golden.py rule-accept."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RULES = ('legal_person_named',)

FILING = re.compile(r"\b(?:lawsuits?|sued|suing|class[- ]action|complaints?|petitions?|filed|docket|plaintiffs?|defendants?|indict\w*|charged|charges|convict\w*|pleaded|pled|sentenced|arrest\w*|settle(?:d|ment)s?|"
                    r"litigation|v\.|vs\.|appeal(?:ed|s)?|verdicts?|injunctions?)", re.I)

NOT_A_PERSON = set('''university college school schools district department dept county state city town bureau court center centre hospital health ministry brands unified conservancy point sail angeles los georgia ohio texas california florida york jersey carolina virginia washington illinois michigan nature law case page number as ab ag sa bv nv gmbh ltd inc llc corp company group agency authority board commission council association foundation institute society trust bank fund partners holdings systems services solutions technologies international national federal superior supreme circuit appeals united states america american north south east west central pacific atlantic new old great saint san santa fort mount lake river valley park hills heights beach bay island islands police sheriff patrol highway transit water power electric gas energy medical clinic care family children youth senior community church temple office officers officer division unit bureau ministry labor education general attorney district civil criminal regional metropolitan municipal public private sentinel times post journal herald tribune news press reuters gazette chronicle observer platforms meta local daily weekly review online network media magazine wire reporter high middle elementary academy preparatory prep charter construction transport correctional cave'''.split())      # words that make a capitalised run an organisation or a place, never a person

NOT_A_PERSON.update('worldwide hospitality management global group holdings holding partners companies company enterprises brewing bottling'.split())      # 2026-12-15: Hilton Worldwide (a defendant in a golden summary) is a company, not a person
ORG_SUFFIX = re.compile(r"[\s,]+(?:AS|AB|AG|SA|BV|NV|SE|OY|GmbH|Ltd|Inc|LLC|L\.L\.C|LLP|LP|L\.P|PLC|Co|Corp)\b")      # 2026-12-15: a comma and dotted forms too (Hersha Hospitality Management, L.P. was a company, a golden summary's defendant)      # a capitalised run followed by a company suffix is a company (Tre Tommer AS)

CONTEXT = re.compile(r"\b(?:by|against|v\.|vs\.|plaintiffs?|defendants?|former|employee|worker|officer|deputy|nurse|doctor|physician|teacher|driver|patient|resident|inmate|victim|sued|charged|arrested|sentenced|convicted|named|alleges?|judge|justice|dr\.?|mr\.?|ms\.?|mrs\.?|sergeant|detective|trooper)\s+(?:the\s+|a\s+|an\s+)?$", re.I)


def person_names(sentence, employer=''):
    """The individual names in one sentence (empty: none) that stand in a person context."""
    import people_names as PN
    out = []
    for m in PN.NAME.finditer(sentence or ''):
        name = re.sub(r"['’]s$", '', m.group(0))
        if not PN.person_like(name, employer):
            continue
        if any(w.lower().strip(".,'’") in NOT_A_PERSON for w in name.split()) or ORG_SUFFIX.match(sentence[m.end():m.end() + 12]):
            continue
        before = sentence[max(0, m.start() - 60):m.start()]
        after = sentence[m.end():m.end() + 80]
        if after.startswith(("'s", '’s')):
            after = after[2:]
        if CONTEXT.search(before[-34:]) or PN.ROLE_BEFORE.search(before) or PN.ROLE_AFTER.search(after) or PN.VERB_BEFORE.search(before) or PN.VERB_AFTER.search(after):
            out.append(name)
    return out


def named_in_legal(bare, employer=''):
    return person_names(bare, employer) if FILING.search(bare or '') else []


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    strip = strip_cites or (lambda s: re.sub(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]', '', s))
    for f, ss in sents.items():
        for s in ss:
            try:
                bare = strip(s)
                legal = bool(FILING.search(bare)) or bool(ev and ev(f, s))
                if legal and person_names(bare, name or ''):
                    add('legal_person_named', (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    if not named_in_legal('A federal complaint filed in 2024 against John Smith and the company claims unpaid wages', 'Acme Corp'):
        bad.append('named')
    if named_in_legal('A federal complaint was filed in 2024 against the company by two former contractors', 'Acme Corp'):
        bad.append('unnamed')
    if named_in_legal('The company was founded by John Smith in 1990 and employs 500 people', 'Acme Corp'):
        bad.append('not legal')
    if named_in_legal('In February 2018 Turner Construction filed a lawsuit against Sound Transit', 'Sound Transit'):
        bad.append('org')
    return bad


if __name__ == '__main__' and sys.argv[1:2] == ['selftest']:
    b = selftest()
    print('rules_names_legal selftest:', 'ok' if not b else b)
