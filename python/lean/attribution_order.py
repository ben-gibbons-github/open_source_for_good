"""The statement comes first and the attribution second (the owner, 2026-11-11: "if a sentence says 'X according to Y', then it should never say 'According to Y, X is true'.
It should always have the attribution part of the sentence second, and the statement about what it found first").

  wrong:  According to the Molar Report [4], the company is a Florida-based dental group with about 800 employees.
  right:  The company is a Florida-based dental group with about 800 employees, according to the Molar Report [4].

The rules (python/lean/rule_book.json, ids order_*) flag a sentence that opens with "According to Y,", "Per Y,", "As per / As reported by / As stated by Y," or "In Y's view,", or that
puts "according to Y," in front of a later clause; the cleanup pass rewrites what the mover cannot. `run` moves the sentence-initial "According to / Per Y, X." (nothing else changes
but the first letter of X, lowercased when it is a common word) in the served summaries and the lean answers, keeping the old text in lean.sqlite `attribution_order_log`.

    python3 python/lean/attribution_order.py test "According to Y [4], the firm has 40 staff."
    python3 python/lean/attribution_order.py audit
    python3 python/lean/attribution_order.py run
"""
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
START = re.compile(r'^(?:According to|Per)\s+(?P<y>[^,]{3,140}?),\s+(?P<x>\S.*)$', re.S)
NOT_ATTRIBUTION = re.compile(r'^Per\s+(?:employee|capita|head|year|month|hour|week|day|cent|share|student|pupil|patient|person|child|client|resident|\d)', re.I)
COMMON = {'the', 'a', 'an', 'it', 'its', 'their', 'this', 'that', 'these', 'those', 'there', 'some', 'most', 'many', 'several', 'employees', 'reviewers', 'staff', 'roughly',
          'about', 'approximately', 'over', 'more', 'under', 'between', 'nearly', 'almost', 'only', 'both', 'each', 'all', 'one', 'two', 'three', 'four', 'five', 'six', 'seven',
          'eight', 'nine', 'ten', 'around', 'at', 'in', 'on', 'for', 'with', 'while', 'although', 'when', 'since', 'most', 'half', 'fewer', 'less', 'no', 'not', 'his', 'her',
          'organisation', 'organization', 'employer', 'company', 'school', 'hospital', 'charity', 'university', 'college', 'firm', 'ratings', 'rating', 'salaries', 'pay', 'job',
          'jobs', 'reviews', 'review', 'workers', 'nurses', 'teachers', 'patients', 'pupils', 'students', 'clients', 'residents', 'revenue', 'income', 'turnover', 'founded'}


def fix(sentence):
    """The sentence with the attribution moved after the statement ('According to Y, X.' -> 'X, according to Y.'); unchanged when it does not start that way or cannot be moved safely."""
    s = sentence.strip()
    if NOT_ATTRIBUTION.match(s):
        return sentence
    m = START.match(s)
    if not m:
        return sentence
    y, x = m.group('y').strip(), m.group('x').strip()
    if len(x) < 15 or x[0] in '"“(':
        return sentence
    # the statement's closing punctuation (and its citation markers) stay at the end of the new sentence
    end = re.search(r'((?:\s*\[[\d,;–\s-]+\])*)([.!?"”’\')\s]*)$', x)
    tail_marks, punct = (end.group(1), end.group(2)) if end else ('', '')
    x_body = x[:end.start()] if end else x
    word = re.match(r"[A-Za-z']+", x_body)
    if word and word.group(0).lower() in COMMON and word.group(0)[0].isupper() is False:
        pass
    if word and word.group(0).lower() in COMMON:
        x_body = x_body[0].lower() + x_body[1:]
    elif word and word.group(0)[0].isupper() and not re.match(r'^[A-Z][A-Z0-9]{1,}\b', x_body):
        x_body = x_body        # a capitalised word that is not a common word is left alone (a name)
    out = f'{x_body}{tail_marks}, according to {y}{punct if punct.strip() else "."}'
    return out[0].upper() + out[1:]


def violates(sentence):
    s = sentence.strip()
    return bool(START.match(s)) and not NOT_ATTRIBUTION.match(s)


def move_text(text):
    import lean_db as L
    out = text
    for x in L.split_sentences(text):
        if violates(x):
            f = fix(x)
            if f != x:
                out = out.replace(x, f, 1)
    return out


def audit():
    import lean_db as L
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    n, emp, ex = 0, set(), []
    for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G:
            continue
        for t in (a, i, q):
            for x in L.split_sentences(t or ''):
                if violates(x):
                    n += 1
                    emp.add(key)
                    if len(ex) < 4:
                        ex.append((x[:150], fix(x)[:150]))
    return n, len(emp), ex


def run():
    import lean_db as L
    db = sqlite3.connect(str(L.DB), timeout=120)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db.execute('CREATE TABLE IF NOT EXISTS attribution_order_log (key TEXT, field TEXT, old TEXT, new TEXT, at REAL)')
    F = {'ai_summary': ('org', 'org_summary'), 'ai_impact_summary': ('impact', 'impact_summary'), 'employee_qol_summary': ('qol', 'qol_summary')}
    changed = 0
    for key, a, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache').fetchall():
        new = {}
        for col, text in zip(F, (a, i, q)):
            if text and any(violates(x) for x in L.split_sentences(text)):
                moved = move_text(text)
                if moved != text:
                    new[col] = (text, moved)
        if not new:
            continue
        import vet as _VET
        if _VET.handled(key, {c: v[1] for c, v in new.items()}, 'attribution_order', sdb):      # staged for a rescore (the owner, 2026-11-16)
            continue
        with sdb:
            sdb.execute('UPDATE scraped_employer_cache SET ' + ', '.join(f'{c} = ?' for c in new) + ', updated_at_ms = ? WHERE employer_key = ?', [*[v[1] for v in new.values()], int(time.time() * 1000), key])
        with db:
            for col, (old, moved) in new.items():
                db.execute('INSERT INTO attribution_order_log (key, field, old, new, at) VALUES (?,?,?,?,?)', (key, F[col][0], old, moved, time.time()))
                db.execute(f'UPDATE answers SET {F[col][1]} = ? WHERE key = ?', (moved, key))
        changed += 1
    return changed


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['test']:
        print(violates(a[1]), '|', fix(a[1]))
    elif a[:1] == ['audit']:
        n, e, ex = audit()
        print(f'{n} sentences in {e} employers start with the attribution')
        for x in ex:
            print(' ', x)
    elif a[:1] == ['run']:
        print(f'reordered the sentences of {run()} employers')
    else:
        print(__doc__)
