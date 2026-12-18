"""Gives every server-visible employer a lean `answers` row (the owner, 2026-11-23: "make absolutely sure that every test inside server go green covers every server visible employer ... about 30k").

The lean pipeline's tables hold 15.6k published answers, but the server shows about 29k employers: the rest were written by older pipelines and live only in the server cache (scraped_employer_cache) with a rubric grade.
Every check that walks the lean `answers` therefore skipped them. This copies each such employer's summaries, rubric grade (latest version, not hidden) and name into one `answers` row (status 'published', worker
'migrated-<date>'); its search results are already in the lean `sources` table (migrate_old_sources.py). Nothing is rewritten: the checks then see the summaries as they are, and the writers fix what they flag.

    bash python/lean/dbc.sh py lean/migrate_answers.py status
    bash python/lean/dbc.sh py lean/migrate_answers.py run [--limit N]
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))


def _targets(limit=None):
    import lean_db as L
    r = sqlite3.connect(str(HERE.parent / 'rubric' / 'rubric_grades.sqlite'), timeout=120)
    import rubric_version as RV
    ver = RV.RUBRIC_VERSION
    have = {k for (k,) in L.connect().execute('SELECT key FROM answers')}
    rows = r.execute('SELECT g.key, g.impact, g.qol, g.org, g.overall, g.hide, g.why, json_array(c.c1, c.c2, c.c3) FROM grades g LEFT JOIN categories c ON c.key = g.key WHERE g.version = ? AND COALESCE(g.hide, 0) = 0', (ver,)).fetchall()
    out = [x for x in rows if x[0] not in have]
    return ver, out[:limit] if limit else out, len(rows), len(have)


def status():
    ver, todo, graded, have = _targets()
    print(json.dumps({'rubricVersion': ver, 'gradedNotHidden': graded, 'leanAnswers': have, 'withoutALeanAnswer': len(todo)}))


def run(limit=None):
    import lean_db as L
    ver, todo, graded, have = _targets(limit)
    s = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    d = sqlite3.connect(str(L.DB), timeout=120)
    d.execute('PRAGMA busy_timeout=120000')
    now = time.time()
    worker = 'migrated-' + time.strftime('%Y%m%d')
    n = skipped = 0
    for key, impact, qol, org, overall, hide, why, cats in todo:
        row = s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not row or not any((row[1], row[2], row[3])):
            skipped += 1
            continue
        d.execute('INSERT OR IGNORE INTO answers (key, name, status, impact_summary, org_summary, qol_summary, impact, qol, org, overall, hide, why, categories, flags, sources, worker, at, published_at) '
                  'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (key, row[0] or key, 'published', row[2] or '', row[1] or '', row[3] or '', impact, qol, org, overall, 0, why or '', cats if isinstance(cats, str) else json.dumps(cats or []),
                   '{"negative": false, "grave": false, "large": false}', '', worker, now, now))
        n += 1
        if n % 500 == 0:
            d.commit()
    d.commit()
    print(json.dumps({'rubricVersion': ver, 'migrated': n, 'skippedNoSummary': skipped, 'leanAnswersBefore': have}))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['status']:
        status()
    elif a[:1] == ['run']:
        run(int(a[a.index('--limit') + 1]) if '--limit' in a else None)
    else:
        print(__doc__)
