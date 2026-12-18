"""The improvement agent's measures (agent/PROGRAM.md): what it reads before and after every change, and appends to
agent/metrics.jsonl so a run's progress is on record.

    python3 python/agent_metrics.py jobs                  open jobs in the search index, by source; boards listed; free disk
    python3 python/agent_metrics.py accuracy [--bench-arm v7c] [--held-arm v7L] [--scorecard v7] [--label baseline]
        the scoring pipeline against the hand-scored sheets, scored by today's code (a code-only change is measured by
        running this again: the answers are cached). The 45 benchmark employers (the development set) in full; the 18
        held-out ones (the sealed set) only as overall numbers, never employer by employer.
    python3 python/agent_metrics.py salaries [--per-source 150] [--examples path.jsonl] [--label baseline]
        the owner's Goal 3: per source, on a stable sample of its stored jobs (the jobs whose key hashes lowest), the
        share with pay stored, pay its description states that the job doesn't store (missed: before pay enrichment
        existed, 2026-09-27, `job-enrichment -- backfill` fixes it; after, the parser has learned since), stored pay
        the description contradicts (misread candidates), and pay-looking text the parser reads nothing from (its own
        misses, to read by hand: --examples writes them out).

Accuracy reads cached answers only (split_calls' cache); a new prompt is asked with experiments/tools/split_calls.py
first (within the agent's budget, agent_budget.py).
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
METRICS = REPO / 'agent' / 'metrics.jsonl'
INDEX_DB = REPO / 'server' / 'cache' / 'search_index.sqlite'
BOARDS = REPO / 'server' / 'data' / 'ats-discovery'
FLAG_CLOSED = 128


def record(kind, label, values):
    METRICS.parent.mkdir(parents=True, exist_ok=True)
    import pipeline_version
    row = {'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'kind': kind, 'label': label,
           'pipeline': pipeline_version.FULL, **values}
    with METRICS.open('a') as handle:
        handle.write(json.dumps(row) + '\n')
    return row


def jobs(label):
    db = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
    total, open_jobs = db.execute(f'SELECT COUNT(*), SUM((flags & {FLAG_CLOSED}) = 0) FROM jobs WHERE dup = 0').fetchone()
    employers = db.execute('SELECT COUNT(*) FROM employers').fetchone()[0]
    by_source = dict(db.execute(f'SELECT c.name, COUNT(*) FROM jobs j JOIN components c ON c.id = j.component_id '
                                f'WHERE j.dup = 0 AND (j.flags & {FLAG_CLOSED}) = 0 GROUP BY c.name ORDER BY 2 DESC').fetchall())
    boards = {path.stem: sum(1 for line in path.read_text().splitlines() if line.strip() and not line.startswith('#'))
              for path in sorted(BOARDS.glob('*.txt'))}
    free_gb = shutil.disk_usage(REPO).free / 1e9
    values = {'open_jobs': int(open_jobs or 0), 'jobs': int(total), 'employers': int(employers), 'boards': boards,
              'boards_total': sum(boards.values()), 'free_disk_gb': round(free_gb, 1), 'top_sources': dict(Counter(by_source).most_common(25))}
    return record('jobs', label, values)


def accuracy(label, bench_arm, held_arm, scorecard_version='v7'):
    import accuracy_test as at
    import gap_causes as gc
    import split_analysis as sa
    import split_calls as sp
    # v7 by default (the baselines'); --scorecard v9 scores the same cached answers with today's exported scorecard.
    sc, scorer = sa.scorer_for(scorecard_version)
    results = sp.cached()
    sets = at.sets()
    out = {}
    for name, arm, items in (('development', bench_arm, sa.benchmark() if bench_arm in ('v7c', 'single', 'v7a', 'v7b') else sets['benchmark']),
                             ('sealed', held_arm, sets['held-out'])):
        rows = gc.pipelined(sc, scorer, at.rows_for(arm, items, sc, scorer, results), log=lambda *_: None)
        if not rows:
            out[name] = {'arm': arm, 'error': 'no cached answers for this arm'}
            continue
        summary = gc.summary(sc, rows)
        noise = gc.noise(sc, scorer, rows)
        legal = at.legal_and_hiding(rows)
        out[name] = {'arm': arm, 'scorecard': scorecard_version, 'employers': len(rows),
                     **{f'{score} mean |gap|': summary[score]['mean |gap|'] for score in gc.sa.NAMES.values()},
                     'mean |gap| (three scores)': round(sum(summary[s]['mean |gap|'] for s in gc.sa.NAMES.values()) / 3, 3),
                     **{f'{gc.sa.NAMES[s]} run to run': round(noise[s]['run to run'], 2) for s in gc.SCORES},
                     'answers agreeing': summary['answers agreeing with the sheet'],
                     "sheet's findings reported": summary["sheet's findings the model also reports"],
                     'hide: model only (wrong)': legal['hide: model only (wrong)'], 'hide: sheet only (missed)': legal['hide: sheet only (missed)']}
    return record('accuracy', label, out)



JOBS_DB = REPO / 'server' / 'cache' / 'scraped_jobs.sqlite'
ENRICHMENT_FROM_MS = int(datetime.datetime(2026, 9, 27, tzinfo=datetime.timezone.utc).timestamp() * 1000)
PER_YEAR = {'hour': 2080, 'day': 260, 'week': 52, 'month': 12, 'year': 1}
# Text that looks like pay: an amount with a currency next to a pay word. A crude net for the parser's misses, read by hand.
PAY_LIKE = re.compile(r'(?:[$£€]|\b(?:USD|EUR|GBP|CAD|AUD)\s?)\d[\d,.]*\s*(?:k\b|K\b)?(?:[^.\n]{0,60})'
                      r'\b(?:per|an?|/)\s*(?:hour|hr|year|yr|annum|month|week|day)\b|\b(?:salary|pay|wage|compensation|rate)\b[^.\n]{0,40}?(?:[$£€]|\b(?:USD|EUR|GBP)\s?)\d',
                      re.I)


def salaries(label, per_source=150, examples=None, server=None):
    """server: the server folder whose parser reads the descriptions (a worktree's, to measure the committed parser)."""
    import hashlib
    import subprocess
    db = sqlite3.connect(f'file:{JOBS_DB}?mode=ro', uri=True, timeout=60)
    counts = dict(db.execute('SELECT component_name, COUNT(*) FROM scraped_jobs GROUP BY component_name').fetchall())
    sample = {}
    for component in counts:
        keys = [key for (key,) in db.execute('SELECT job_key FROM scraped_jobs WHERE component_name = ?', (component,))]
        chosen = sorted(keys, key=lambda key: hashlib.md5(key.encode()).hexdigest())[:per_source]
        for key in chosen:
            payload, updated = db.execute('SELECT payload_json, updated_at_ms FROM scraped_jobs WHERE component_name = ? AND job_key = ?',
                                          (component, key)).fetchone()
            sample[(component, key)] = (json.loads(payload), updated)
    feed = ''.join(json.dumps({'id': f'{c}\t{k}', 'name': job.get('name') or '', 'description': job.get('description') or '',
                               'location': job.get('location') or ''}) + '\n' for (c, k), (job, _) in sample.items())
    out = subprocess.run(['npx', 'tsx', 'src/scraping/core/salaryReadCli.ts'], cwd=server or REPO / 'server', input=feed, capture_output=True,
                         text=True, check=True).stdout
    read = {row['id']: row for row in map(json.loads, out.splitlines()) if row.get('id')}
    annual = lambda value, period: float(value) * PER_YEAR.get(period or 'year', 1) if value else None
    by_source, kept = {}, []
    for (component, key), (job, updated) in sample.items():
        row = by_source.setdefault(component, Counter())
        row['sampled'] += 1
        description = job.get('description') or ''
        row['described'] += len(description) >= 200
        stored = bool(job.get('salary_min') or job.get('salary_max'))
        source = job.get('salary_source') or ('estimated' if job.get('salary_is_estimated') else 'posted' if stored else None)
        row['pay stored'] += stored
        row['estimated'] += source in ('estimated', 'ai_estimate')
        found = read.get(f'{component}\t{key}') or {}
        era = 'old' if (updated or 0) < ENRICHMENT_FROM_MS else 'new'
        if found.get('min') or found.get('max'):
            if not stored:
                row[f'missed ({era})'] += 1
                kept.append({'source': component, 'key': key, 'kind': f'missed ({era})', 'title': job.get('name'), 'read': found})
            elif source == 'posted':
                ours = annual(job.get('salary_min') or job.get('salary_max'), job.get('salary_period'))
                theirs = annual(found.get('min') or found.get('max'), found.get('period'))
                if ours and theirs and (max(ours, theirs) / min(ours, theirs) > 1.3 or (job.get('salary_currency') or found.get('currency')) != (found.get('currency') or job.get('salary_currency'))):
                    row['misread?'] += 1
                    kept.append({'source': component, 'key': key, 'kind': 'misread?', 'title': job.get('name'),
                                 'stored': {k: job.get(f'salary_{k}') for k in ('min', 'max', 'currency', 'period')}, 'read': found})
        elif not stored and PAY_LIKE.search(description):
            row['pay-like, none read'] += 1
            match = PAY_LIKE.search(description)
            kept.append({'source': component, 'key': key, 'kind': 'pay-like, none read', 'title': job.get('name'),
                         'text': description[max(0, match.start() - 80):match.end() + 80]})
    rows = {}
    for component, row in by_source.items():
        n = row['sampled']
        missed = row['missed (old)'] + row['missed (new)']
        rows[component] = {'stored jobs': counts[component], 'sampled': n, 'described': round(row['described'] / n, 3),
                           'pay stored': round(row['pay stored'] / n, 3), 'estimated': round(row['estimated'] / n, 3),
                           'missed (old)': row['missed (old)'], 'missed (new)': row['missed (new)'], 'misread?': row['misread?'],
                           'pay-like, none read': row['pay-like, none read'],
                           'jobs missing pay (est.)': int(counts[component] * (missed + row['pay-like, none read']) / n)}
    ranked = dict(sorted(rows.items(), key=lambda kv: -kv[1]['jobs missing pay (est.)']))
    if examples:
        Path(examples).write_text(''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in kept))
    total = lambda field: sum(row[field] for row in rows.values())
    return record('salaries', label, {'per_source': per_source, 'sampled': total('sampled'), 'missed (old)': total('missed (old)'),
                                      'missed (new)': total('missed (new)'), 'misread?': total('misread?'),
                                      'pay-like, none read': total('pay-like, none read'), 'sources': ranked})

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('what', choices=['jobs', 'accuracy', 'salaries'])
    parser.add_argument('--label', default='')
    parser.add_argument('--bench-arm', default='v7c')
    parser.add_argument('--held-arm', default='v7L')
    parser.add_argument('--scorecard', default='v7', help="the scorecard that scores the cached answers (v7: the baselines'; v9: today's)")
    parser.add_argument('--per-source', type=int, default=150, help='salaries: jobs sampled per source')
    parser.add_argument('--examples', help="salaries: where to write the missed, misread and unread jobs (JSON lines)")
    args = parser.parse_args()
    if args.what == 'salaries':
        row = salaries(args.label, args.per_source, args.examples)
    else:
        row = jobs(args.label) if args.what == 'jobs' else accuracy(args.label, args.bench_arm, args.held_arm, args.scorecard)
    print(json.dumps(row, indent=1))
