"""Dev popover numbers (the owner, 2026-11-07): how many employers and jobs have a rubric grade, and what share of all.

Reads the search index's small `employers` table (employer_key, job_count) and the exported grades, and writes
server/cache/scored_coverage.json, which the dev-only GET /api/dev/scored-coverage serves to the client's popover
(ScoredCoveragePopover.tsx). A separate process on purpose: the server never scans its own index for this.

    python3 python/rubric/scored_coverage.py        # rewrites the file (the re-balance loop does it every 10 minutes)
"""
import json
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'server' / 'cache'


def build():
    graded = set(json.loads((CACHE / 'rubric_grades.json').read_text())['grades'])
    db = sqlite3.connect(f'file:{CACHE / "search_index.sqlite"}?mode=ro', uri=True, timeout=30)
    employers = jobs = scored_employers = scored_jobs = 0
    for key, count in db.execute('SELECT employer_key, job_count FROM employers WHERE job_count > 0'):
        employers += 1
        jobs += count
        if (key or '').strip().lower() in graded:
            scored_employers += 1
            scored_jobs += count
    db.close()
    pct = lambda a, b: round(100.0 * a / b, 2) if b else 0.0
    return {'employers': employers, 'scoredEmployers': scored_employers, 'employersPct': pct(scored_employers, employers),
            'jobs': jobs, 'scoredJobs': scored_jobs, 'jobsPct': pct(scored_jobs, jobs), 'graded': len(graded), 'at': int(time.time())}


if __name__ == '__main__':
    out = build()
    tmp = CACHE / 'scored_coverage.json.tmp'
    tmp.write_text(json.dumps(out))
    tmp.replace(CACHE / 'scored_coverage.json')
    print(json.dumps(out))
