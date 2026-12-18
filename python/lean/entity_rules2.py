"""Step 4 entity rule, second set (2026-12-03), from the Haiku and Sonnet lawsuit failures of kind entity that no rule caught. A pure function of the sentence; style_rules.findings calls entity_findings2; the pull
drops the sentence (style_rules.drop_list). entity_rules.py holds the first set. Tried and left out (reasons in the report): a name that EXTENDS the employer's (Bancroft Neurohealth: 0 live true hits, the rest the same
body), a parent / system-wide story told of a member (241 hits, mostly the same body), and an unsupported ranking of the matter (it fails golden summaries that honestly order several matters).
  entity_self_separate  the event sentence itself says its subject is another organisation ("a breach at another company", "a separate organisation", "a practice named separately from the health system").
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import entity_rules as ER

SEPARATE = re.compile(r"\b(?:at|of)\s+another\s+(?:company|organi[sz]ation|employer|firm|institution)\b|\ba\s+separate\s+(?:organi[sz]ation|company|entity|employer|agency|institution)\b|\bnamed\s+separately\s+from\b", re.I)


def _event(W, f, s):
    return W.is_lawsuit(s) or W.is_event(f, s) or bool(re.search(r'\bWARN\b|layoffs?\b|laid off|redundanc|data breach|cyber\s?attack|ransomware', s, re.I))


def self_separate(bare):
    m = SEPARATE.search(bare)
    return m.group(0) if m else ''


def entity_findings2(sents, sources, name, add, W, strip_cites):
    if not sources or not name:
        return
    for f, ss in sents.items():
        for s in ss:
            cited = ER._cited(s, sources, strip_cites)
            if not cited:
                continue
            bare = strip_cites(s)
            blob = ER._blob(cited)
            if _event(W, f, s):
                sp = self_separate(bare)
                if sp:
                    add('entity_self_separate', (f, s, sp))


def selftest():
    sys.path.insert(0, str(HERE))
    import lawsuits as W
    import style_rules as SR
    bad = []

    def run(name, sentence, srcs):
        out = []
        entity_findings2({'org': [sentence]}, srcs, name, lambda r, v: out.append(r), W, SR.strip_cites)
        return out
    s = {1: {'url': 'https://northwestern.edu/x', 'title': 'Message on Equifax', 'excerpt': 'A message to the community about the Equifax data breach.'}}
    if 'entity_self_separate' not in run('Northwestern University', 'Northwestern Now carried a 2017 message on the Equifax data breach at another company, according to that site [1].', s):
        bad.append('self_separate: "at another company" was not flagged')
    if run('Northwestern University', 'Northwestern Now carried a 2017 message on a data breach at the university, according to that site [1].', s):
        bad.append('self_separate: a sentence about the employer itself was flagged')
    return bad


if __name__ == '__main__' and sys.argv[1:2] == ['selftest']:
    print(json.dumps(selftest()))
    sys.stdout.flush()
    sys.exit(0)


if __name__ == '__main__':      # audit [--n N]: every employer's stored summaries run through the rules (counts and examples); read-only
    import sqlite3
    import lean_db as L
    import lawsuits as W
    import style_rules as SR
    a = sys.argv[1:]
    lim = int(a[a.index('--n') + 1]) if '--n' in a else 12
    only = a[a.index('--rule') + 1] if '--rule' in a else None
    c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    counts, ex, emp = {}, {}, {}
    for key, name, o, i, q in c.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL'):
        texts = {'org': o or '', 'impact': i or '', 'qol': q or ''}
        out = {}
        sents = {f: L.split_sentences(t) for f, t in texts.items()}
        entity_findings2(sents, SR.sources_of(key), name or '', lambda r, v: out.setdefault(r, []).append(v), W, SR.strip_cites)
        for r, v in out.items():
            counts[r] = counts.get(r, 0) + len(v)
            emp.setdefault(r, set()).add(key)
            for f, s, why in v:
                if (not only or only == r) and len(ex.setdefault(r, [])) < lim:
                    ex[r].append(f'{key} | {name} | [{why}] {s[:230]}')
    print(json.dumps({'sentences': counts, 'employers': {r: len(v) for r, v in emp.items()}}))
    for r, v in ex.items():
        print('\n' + r)
        for x in v:
            print('  ' + x)
    sys.stdout.flush()
