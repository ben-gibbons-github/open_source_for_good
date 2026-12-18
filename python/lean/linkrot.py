"""Dead cited links (the owner, 2026-11-07): "If a cited link goes dead, an employer should be re-searched & re-scored."

    python3 python/lean/linkrot.py        # list the rubric-graded employers whose summaries cite a dead link (summary_link_checks outcome 'broken'), refresh the queue

`linkrot_queue` (lean.sqlite): key, urls (the dead links), at, research (1 until the employer has been re-searched: needs search credit, so it waits
while Parallel is out), reviewed_at. The fact-check claim order puts open rows first and their sheets list each DEAD LINK, so a reviewer discards
the citation (or rewrites the sentence to what a live source backs) and re-scores without any new search. When credit returns, rows with research = 1 are
re-searched by the lean pipeline (`lean_db.py rewrite` order) and re-scored.
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402

DDL = 'CREATE TABLE IF NOT EXISTS linkrot_queue (key TEXT PRIMARY KEY, urls TEXT NOT NULL, at REAL NOT NULL, research INTEGER NOT NULL DEFAULT 1, reviewed_at REAL)'
CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')


def dead_by_employer():
    G = json.loads((L.ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())['grades']
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    dead = {u for (u,) in s.execute("SELECT url FROM summary_link_checks WHERE outcome = 'broken'")}
    out = {}
    for k, a, i, q, cj in s.execute('SELECT c.employer_key, c.ai_summary, c.ai_impact_summary, c.employee_qol_summary, e.sources_json FROM scraped_employer_cache c JOIN employer_citations e ON e.employer_key = c.employer_key'):
        if k not in G or not cj:
            continue
        src = {int(x['n']): x.get('url') for x in json.loads(cj)}
        nums = set()
        for t in (a, i, q):
            for g in CITE.findall(t or ''):
                nums |= {int(x) for x in re.findall(r'\d+', g)}
        urls = sorted({src[n] for n in nums if src.get(n) in dead})
        if urls:
            out[k] = urls
    s.close()
    return out


def dead_urls_of(sdb, key):
    """[(n, url)] the employer's summaries cite that are recorded dead (for the fact-check sheet)."""
    r = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
    if not r or not r[0]:
        return []
    dead = {u for (u,) in sdb.execute("SELECT url FROM summary_link_checks WHERE outcome = 'broken'")}
    return [(x['n'], x['url']) for x in json.loads(r[0]) if x.get('url') in dead]


def refresh():
    db = L.connect()
    db.execute(DDL)
    now = time.time()
    found = dead_by_employer()
    with db:
        for k, urls in found.items():
            db.execute('INSERT INTO linkrot_queue (key, urls, at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET urls = excluded.urls', (k, json.dumps(urls), now))
        db.execute('DELETE FROM linkrot_queue WHERE key NOT IN (%s)' % ','.join('?' * len(found)), list(found)) if found else db.execute('DELETE FROM linkrot_queue')
    return found


if __name__ == '__main__':
    f = refresh()
    print(json.dumps({'employersWithDeadCitedLink': len(f), 'sample': dict(list(f.items())[:3])}))
