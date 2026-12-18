"""Salary scan of every employer's jobs (the owner, 2026-11-15, go green step 8 "salaries"; popup: the daemon scans the whole list of employers and caches the ones already scanned, so only new employers are scanned again):

    python3 python/lean/salary_scan.py run [--limit N]     # scan the employers that are not cached yet (a visible, graded employer with jobs in the search index); writes server/cache/salary_scan.json
    python3 python/lean/salary_scan.py audit [--json]      # the summary for the go green check (fast: reads the cache)
    python3 python/lean/salary_scan.py reset               # forget the cache (every employer is scanned again)

Per employer, from server/cache/search_index.sqlite (jobs: pay_min, pay_max, pay_currency, pay_period, pay_source) and scraped_jobs.sqlite (the source posting's own salary_min/salary_max):
  (a) POSTED: a job whose source posting has a salary (payload salary_min or salary_max) but whose website record has none -> violation (checked on up to SAMPLE jobs without a website salary per employer);
  (c) LABELLED: a job that posts a salary on the website must say where it came from: pay_source posted, description or estimated -> an empty or unknown pay_source with a salary is a violation.
Rule (b), every job has a posted or an estimated salary, needs the server's estimator (src/salary/SalaryEstimates.ts) and is checked by the go green test on a random sample.
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
INDEX = ROOT / 'server' / 'cache' / 'search_index.sqlite'
JOBS = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
CACHE = HERE / 'salary_scan.sqlite'
OUT = ROOT / 'server' / 'cache' / 'salary_scan.json'
SAMPLE = 20
SOURCES = ('posted', 'description', 'estimated')


def _cache():
    c = sqlite3.connect(str(CACHE), timeout=120)
    c.execute('CREATE TABLE IF NOT EXISTS salary_employers (key TEXT PRIMARY KEY, jobs INTEGER, with_pay INTEGER, unlabeled INTEGER, checked INTEGER, source_pay_missing INTEGER, example TEXT, at REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS salary_missing (key TEXT, cn TEXT, jk TEXT, implausible INTEGER, PRIMARY KEY (key, cn, jk))')      # the flagged jobs; implausible = 1 when the owner's below-minimum-pay rule drops the posted figure on purpose (2026-11-25 popup: the scan skips those)
    return c


def scan_employer(idx, jobs_db, key):
    jobs, with_pay, unlabeled = idx.execute(
        "SELECT COUNT(*), SUM(pay_min IS NOT NULL OR pay_max IS NOT NULL), SUM((pay_min IS NOT NULL OR pay_max IS NOT NULL) AND (pay_source IS NULL OR pay_source NOT IN ('posted','description','estimated'))) FROM jobs WHERE employer_key = ?", (key,)).fetchone()
    rows = idx.execute(
        "SELECT j.job_key, c.name FROM jobs j JOIN components c ON c.id = j.component_id WHERE j.employer_key = ? AND j.pay_min IS NULL AND j.pay_max IS NULL LIMIT ?", (key, SAMPLE)).fetchall()
    checked, missing, example = 0, 0, ''
    refs = []
    for jk, cn in rows:
        r = jobs_db.execute('SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?', (cn, jk)).fetchone()
        if not r:
            continue
        checked += 1
        try:
            d = json.loads(r[0])
        except Exception:
            continue
        if d.get('salary_min') not in (None, '', 0) or d.get('salary_max') not in (None, '', 0):
            missing += 1
            example = example or f'{cn}:{jk}'
            refs.append((cn, jk))
    return int(jobs or 0), int(with_pay or 0), int(unlabeled or 0), checked, missing, example, refs


def run(limit=None):
    import lean_db as L
    G = list(L.visible_grades())
    c = _cache()
    done = {k for (k,) in c.execute('SELECT key FROM salary_employers')}
    idx = sqlite3.connect(f'file:{INDEX}?mode=ro', uri=True, timeout=120)
    idx.execute('PRAGMA busy_timeout=120000')
    jobs_db = sqlite3.connect(f'file:{JOBS}?mode=ro', uri=True, timeout=120)
    jobs_db.execute('PRAGMA busy_timeout=120000')
    todo = [k for k in G if k not in done]
    if limit:
        todo = todo[:limit]
    n = 0
    t0 = time.time()
    for key in todo:
        j, w, u, ch, m, ex, refs = scan_employer(idx, jobs_db, key)
        c.executemany('INSERT OR REPLACE INTO salary_missing (key, cn, jk, implausible) VALUES (?,?,?,NULL)', [(key, cn, jk) for cn, jk in refs])
        c.execute('INSERT OR REPLACE INTO salary_employers VALUES (?,?,?,?,?,?,?,?)', (key, j, w, u, ch, m, ex, time.time()))
        n += 1
        if n % 500 == 0:
            c.commit()
            summarize(c, len(G))
            print(f'{n}/{len(todo)} employers, {time.time() - t0:.0f}s', flush=True)
    c.commit()
    settle(c)
    summarize(c, len(G))
    print(f'scanned {n} new employers')


def settle(c):
    """The owner, 2026-11-25 (popup): a source salary the below-minimum-pay rule drops on purpose is not missing on the site. server/scripts/implausible_pay.ts runs the server's own implausiblePay over the flagged jobs
    (salary_missing.implausible), then each employer's missing count and example are recomputed from the jobs the rule does NOT drop."""
    import subprocess
    c.commit()
    if c.execute('SELECT COUNT(*) FROM salary_missing WHERE implausible IS NULL').fetchone()[0]:
        r = subprocess.run(['npx', 'tsx', 'scripts/implausible_pay.ts'], cwd=str(ROOT / 'server'), capture_output=True, text=True, timeout=1500)
        print((r.stdout or r.stderr or '')[-300:].strip(), flush=True)
    for key, m, ex in c.execute("SELECT key, COUNT(*), MIN(cn || ':' || jk) FROM salary_missing WHERE COALESCE(implausible, 0) = 0 GROUP BY key").fetchall():
        c.execute('UPDATE salary_employers SET source_pay_missing = ?, example = ? WHERE key = ?', (m, ex, key))
    c.execute("UPDATE salary_employers SET source_pay_missing = 0, example = '' WHERE source_pay_missing > 0 AND key NOT IN (SELECT key FROM salary_missing WHERE COALESCE(implausible, 0) = 0)")
    c.commit()


def summarize(c, total_visible=None):
    jobs, with_pay, unl, chk, miss, emp = c.execute('SELECT COALESCE(SUM(jobs),0), COALESCE(SUM(with_pay),0), COALESCE(SUM(unlabeled),0), COALESCE(SUM(checked),0), COALESCE(SUM(source_pay_missing),0), COUNT(*) FROM salary_employers').fetchone()
    ex_a = [{'key': k, 'job': e} for k, e in c.execute("SELECT key, example FROM salary_employers WHERE source_pay_missing > 0 AND example != '' LIMIT 12")]
    ex_c = [k for (k,) in c.execute('SELECT key FROM salary_employers WHERE unlabeled > 0 LIMIT 12')]
    if total_visible is None:
        import lean_db as L
        total_visible = len(L.visible_grades())
    out = {'employersScanned': emp, 'employersTotal': total_visible, 'jobs': jobs, 'jobsWithWebsiteSalary': with_pay, 'unlabeledSalaries': unl, 'sourceJobsChecked': chk, 'sourceSalaryMissingOnSite': miss,
           'employersWithMissing': c.execute('SELECT COUNT(*) FROM salary_employers WHERE source_pay_missing > 0').fetchone()[0], 'employersWithUnlabeled': c.execute('SELECT COUNT(*) FROM salary_employers WHERE unlabeled > 0').fetchone()[0],
           'examplesMissing': ex_a, 'examplesUnlabeled': ex_c, 'at': time.strftime('%Y-%m-%d %H:%M:%S')}
    OUT.write_text(json.dumps(out, indent=1))
    return out


def audit():
    c = _cache()
    return summarize(c)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['run']:
        run(int(a[a.index('--limit') + 1]) if '--limit' in a else None)
    elif a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r))
    elif a[:1] == ['reset']:
        c = _cache(); c.execute('DELETE FROM salary_employers'); c.execute('DELETE FROM salary_missing'); c.commit(); print('cache cleared')
    else:
        print(__doc__)
