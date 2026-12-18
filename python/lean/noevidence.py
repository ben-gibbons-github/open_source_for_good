"""Summaries that could not be written (the owner, 2026-11-14, popup): when the employer's stored sources are about other organisations, so no true summary can be written, the missing summary says
exactly "Not enough evidence was available during N searches." (N = the employer's lean searches in the search database). Go green verifies the wording and N.

    python3 python/lean/noevidence.py plan [--keys FILE]     # the published, unhidden employers with an EMPTY summary and the placeholder each would get
    python3 python/lean/noevidence.py apply [--keys FILE]    # write them into the served cache (scraped_employer_cache) and the lean answers; idempotent (a placeholder whose N is stale is refreshed)
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402
import reference_rules as RR  # noqa: E402

FIELDS = {'org': ('ai_summary', 'org_summary'), 'impact': ('ai_impact_summary', 'impact_summary'), 'qol': ('employee_qol_summary', 'qol_summary')}


def lean_search_count(key):
    db = sqlite3.connect(f'file:{HERE.parent / "search_db" / "searches.sqlite"}?mode=ro', uri=True, timeout=60)
    n = db.execute("SELECT COUNT(DISTINCT e.cache_key) FROM employer_searches e JOIN searches s ON s.cache_key = e.cache_key WHERE e.how = 'lean' AND e.employer = ?", (key,)).fetchone()[0]
    db.close()
    return int(n)


def sentence(n):
    return f'Not enough evidence was available during {n} searches.'


def plan(keys=None):
    import rubric_db as R
    ldb = sqlite3.connect(str(L.DB), timeout=60)
    rdb = R.connect()
    hidden = {k for (k,) in rdb.execute('SELECT key FROM grades g WHERE hide = 1 AND graded_at = (SELECT MAX(graded_at) FROM grades g2 WHERE g2.key = g.key)')}
    rdb.close()
    pub = {k for (k,) in ldb.execute("SELECT key FROM answers WHERE status = 'published' AND COALESCE(hide, 0) <> 1")} - hidden
    ldb.close()
    try:      # 2026-11-19: an employer graded and shown but never answered by the lean pipeline (its summaries came from an older pipeline; no lean answers row) is this tool's case too
        pub |= set(L.visible_grades())
    except Exception:
        pass
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    out = {}
    for key, a, i, q in s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in pub or (keys is not None and key not in keys):
            continue
        texts = {'org': a or '', 'impact': i or '', 'qol': q or ''}
        # (2026-11-18: an employer whose every summary is empty is this tool's case too: the pull of dead / relevant-no / uncited sentences can leave a published employer with nothing, and nothing that cites a relevant source is the no-evidence state)
        n = None      # optimizer round 32: the search count (one sqlite open + query per employer) is read only when a summary is empty or a placeholder, never for the ~30k employers with real text
        todo = {}
        for f, t in texts.items():
            if not t.strip():
                if n is None:
                    n = lean_search_count(key)
                todo[f] = sentence(n)
            elif RR.is_placeholder(t):
                if n is None:
                    n = lean_search_count(key)
                if t.strip() != sentence(n):
                    todo[f] = sentence(n)
        if todo:
            out[key] = todo
    s.close()
    return out


def apply(keys=None):
    p = plan(keys)
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    ldb = sqlite3.connect(str(L.DB), timeout=120)
    import vet as _VET
    for key, todo in p.items():
        if _VET.handled(key, dict(todo), 'noevidence', sdb):      # staged for a rescore (the owner, 2026-11-16)
            continue
        with sdb:
            for f, text in todo.items():
                sdb.execute(f'UPDATE scraped_employer_cache SET {FIELDS[f][0]} = ?, updated_at_ms = ? WHERE employer_key = ?', (text, int(time.time() * 1000), key))
        with ldb:
            for f, text in todo.items():
                ldb.execute(f'UPDATE answers SET {FIELDS[f][1]} = ? WHERE key = ?', (text, key))
    sdb.close()
    ldb.close()
    return p


if __name__ == '__main__':
    a = sys.argv[1:]
    keys = set(json.loads(Path(a[a.index('--keys') + 1]).read_text())) if '--keys' in a else None
    if a[:1] == ['plan']:
        p = plan(keys)
        print(json.dumps({'employers': len(p), 'fields': sum(len(v) for v in p.values()), 'sample': {k: v for k, v in list(p.items())[:3]}}, ensure_ascii=False)[:900])
    elif a[:1] == ['apply']:
        p = apply(keys)
        print(f'wrote the not-enough-evidence sentence into {sum(len(v) for v in p.values())} summaries of {len(p)} employers')
    else:
        print(__doc__)
