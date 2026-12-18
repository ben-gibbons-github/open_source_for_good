"""The rules a summary sentence must not break: no reference to our own search, results, excerpt, stored text, sheet, or to what "the sources"/"the evidence" do not hold
(the owner, 2026-11-10). The rules are python/lean/reference_rules.json, shared with `npm run green` ("no search-result references").

    python3 python/lean/reference_rules.py audit [--json]      # counts per rule over every visible employer's three summaries
    python3 python/lean/reference_rules.py test "a sentence"   # which rules it breaks
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SPEC = json.loads((HERE / 'reference_rules.json').read_text())
RULES = {name: re.compile(p, re.I) for name, p in SPEC['rules'].items()}


# The owner, 2026-11-14 (popup): where no summary could be written, the summary says exactly "Not enough evidence was available during N searches." (N = the employer's lean searches); it is the one
# sentence allowed to mention the searches. Go green verifies the wording and the number (python/lean/noevidence.py writes it).
import re as _re
PLACEHOLDER = _re.compile(r'^Not enough evidence was available during (\d+) searches\.$')


def is_placeholder(text):
    return bool(PLACEHOLDER.match((text or '').strip()))


def meta_hits(sentence):
    """The names of the rules this sentence breaks (empty: it is fine)."""
    if is_placeholder(sentence):
        return []
    return [n for n, rx in RULES.items() if rx.search(sentence or '')]


def audit():
    import lean_db as L
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    per, ex, emp, bad = {}, {}, set(), 0
    for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G:
            continue
        for t in (a, i, q):
            for x in L.split_sentences(t or ''):
                h = meta_hits(x)
                if h:
                    bad += 1
                    emp.add(key)
                    for n in h:
                        per[n] = per.get(n, 0) + 1
                        ex.setdefault(n, []).append((key, x[:140]))
    return bad, len(emp), per, ex


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['test']:
        print(meta_hits(a[1]))
    elif a[:1] == ['audit']:
        bad, emp, per, ex = audit()
        if '--json' in a:
            print(json.dumps({'sentences': bad, 'employers': emp, 'byRule': per, 'examples': {n: [{'key': k, 'sentence': x} for k, x in v[:3]] for n, v in ex.items()}}))
        else:
            print(f'{bad} sentences in {emp} employers: {per}')
    else:
        print(__doc__)
