"""DROPPED FOR A FAULT section of every writer's claim sheet (owner permission 2026-12-02 "close the gap that let it through"; 2026-12-04 hand reviewer: force-dropped sentences were re-added,
reworded, minutes later). One indexed query per employer on lean.sqlite dropped_sentences (read only); mechanical drops (duplicates, tidy, respell, redate, repeat / wording / placement
rules, a missing date, a dead link whose fact was fine) are left out. Not part of any rule or of the resubmit signature."""
import re
import sqlite3
import time

import lean_db as L

_MECH_TOOLS = ('dedupe', 'tidy', 'respell', 'redate', 'restyle', 'dead_source', 'uncited')
_MECH_KIND = re.compile(r'(^|[+])(rs_|sw_|errsweep:(repeat|repetit|unhelpful|marketing|wrong_summary_placement|awkward|unclear|confus|broken|badly|truncated|stat_without|unexplained|missing_context)|negsweep:no_(date|source)($|[+])|typography|duplicate|dedupe|dead|uncited)')
_FACT_NOTE = re.compile(r'\bwrong(?!ful)|incorrect|not state|does not|doesn.t|different|parent|opinion|union|closing|not the same|another', re.I)


def _suit_note(key):
    try:
        db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=10)
        r = db.execute("SELECT note FROM suit_checks WHERE key = ? AND verdict = 'wrong' ORDER BY at DESC LIMIT 1", (key,)).fetchone()
        db.close()
        n = (r[0] if r else '') or ''
        n = n.split('=>', 1)[-1].strip()
        return f' (its finding: {n[:280]})' if n else ''
    except Exception:
        return ''


def hint_block(key, days=14, cap=8):
    """The section text (empty string when nothing qualifies)."""
    try:
        db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=10)
        rows = db.execute('SELECT sentence, dropped_by, failure_kind, failure_note FROM dropped_sentences WHERE key = ? AND dropped_at > ? ORDER BY dropped_at DESC LIMIT 80',
                          (key, time.time() - days * 86400)).fetchall()
        db.close()
    except Exception:
        return ''
    out, seen = [], set()
    for s, by, kind, note in rows:
        s = re.sub(r'\s+', ' ', s or '').strip()
        kind, note, by = kind or '', (note or '').strip(), by or ''
        if not s or s in seen:
            continue
        if (by in _MECH_TOOLS or _MECH_KIND.search(kind) or (by == 'dropdead' and not _FACT_NOTE.search(note))) and not (note and _FACT_NOTE.search(note) and by not in _MECH_TOOLS and not kind.startswith('rs_')):
            continue
        seen.add(s)
        why = note[:200] if note else kind
        if by == 'dropsent':      # 2026-12-05 (flaw): a suit-check drop said only 'dropsent', so a writer could re-add the matter that was just removed; the checker's own finding is shown
            why = 'a suit-risk checker removed it' + _suit_note(key) + ' Re-add it only if a stored source also gives how it ended and the date; otherwise leave it out (a serious matter you cannot state safely is exempted, not rewritten).'
        if kind and note.startswith("[" + kind) is False and note:
            why = kind + ": " + why
        out.append(f'  - {s[:300]}\n      why: {why} (dropped by {by})')
        if len(out) >= cap:
            break
    if not out:
        return ''
    return 'DROPPED FOR A FAULT: DO NOT WRITE THESE AGAIN (or any sentence stating the same fact the same way):\n' + '\n'.join(out)


if __name__ == '__main__':
    import sys
    for _k in sys.argv[1:]:
        print(hint_block(_k) or '(nothing to show for ' + _k + ')')
