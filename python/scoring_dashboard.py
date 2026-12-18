#!/usr/bin/env python3
"""The scoring dashboard (the owner, 2026-10-26: "create scoringDashboard.html inside the project", with everything we have been
talking up: employers, vibe grades, evidence scores, agreement, tests and guardrails, process notes, version history, the score
weights, and anything else that helps).

    python3 python/scoring_dashboard.py build            writes scoringDashboard.html at the repository root
    python3 python/scoring_dashboard.py collect NAME     (internal) one collector's JSON on stdout, run in a child process

The page is ONE self-contained file: inline CSS and JS, no network requests, no fetch, no external files, so it opens straight
from disk (file://). Every number is baked in at build time; the JS only shows and hides what is already in the page.

The dev server refuses to start unless the page's stamp (the JSON block dashboard-stamp at the top of the page) is current:
ScoringDashboard.ts (guardrails.md, "Scoring dashboard").

Vibe grades: AGGREGATES ONLY. The collector computes statistics in its own process and returns no per-employer grade; the page
is checked before it is written: no quoted employer key from the vibe database may appear in it (build_html's leak check). The
vibe database itself is never copied under server/ or client/ (python3 python/vibe/vibe_db.py guard).
"""
from __future__ import annotations

import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import ast
import collections
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SERVER = ROOT / 'server'
CONFIG = SERVER / 'prompts' / 'company_ai_v8'
CACHE = SERVER / 'cache'
CACHE_DB = CACHE / 'scraped_jobs.sqlite'
INDEX_DB = CACHE / 'search_index.sqlite'
REPORT_CACHE = CACHE / 'scoring_dashboard_report.json'
SEARCHES_DB = HERE / 'search_db' / 'searches.sqlite'
RANKS_DB = HERE / 'vibe' / 'ranks.sqlite'
QUEUE_PY = HERE / 'experiments' / 'tools' / 'score_queue.py'
TOOLS = HERE / 'experiments' / 'tools'
VERSION_ALIGN = HERE / 'experiments' / 'version_align_2026_10_24'
OWNER_QUESTIONS = ROOT / 'agent' / 'questions' / '2026-10-14-loop16.md'
OQ_GROUP_LABELS = [('subsidiaries', 'Subsidiaries, networks and units'), ('any-death', 'Any death'), ('helped', 'People helped, visits and own counts'),
                   ('enrolment', 'Enrolment'), ('accreditation', 'Accreditation and medals'), ('permissions', 'Releases refused by permissions'),
                   ('identity', 'Identity'), ('other', 'Other rulings')]
OUT = ROOT / 'scoringDashboard.html'
REPORT_MAX_AGE_S = 3600
REPORT_TIMEOUT_S = 1500   # 2026-11-04: 420 s timed out whenever the apply layer ran its pass at the same time (the report reads every scorecard)
TARGET = 0.85
CATS = ('overall', 'impact', 'org', 'qol')
CAT_LABEL = {'overall': 'Overall', 'impact': 'Impact', 'org': 'Organisation health', 'qol': 'Quality of life'}
# sizeBonus (DevGuardrails.ts): the size band of the combined vibe order, by jobs.
SIZE_BANDS = [(50, '50+ jobs', 7), (25, '25-49 jobs', 3), (3, '3-24 jobs', 0), (2, '2 jobs', -3), (0, '1 job', -7)]
# Process links: each is a repository file the page points to.
PROCESS_FILES = ['CLAUDE.md', 'guardrails.md', 'scoringPipeline.md', 'howToGradeEvidenceBased.md', 'howToVibeGrade.md',
                 'scoringGuide.md', 'PIPELINE_VERSIONS.md', 'vibeScorePipelineImprovements.md']


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=60)


def stats(values) -> dict:
    v = sorted(float(x) for x in values if x is not None and x == x)
    if not v:
        return {'n': 0}
    hist = [0] * 10
    for x in v:
        hist[min(9, max(0, int(x // 10)))] += 1
    return {'n': len(v), 'mean': round(sum(v) / len(v), 1), 'median': round(statistics.median(v), 1),
            'sd': round(statistics.pstdev(v), 1) if len(v) > 1 else 0.0, 'min': round(v[0], 1), 'max': round(v[-1], 1), 'hist': hist}


# ── Collectors (each runs in a child process; prints one JSON line) ──────────────────────────────────────────────────────

def collect_vibe() -> dict:
    sys.path.insert(0, str(HERE / 'vibe'))
    import vibe_db as V   # noqa: E402  (the vibe database's own functions; read-only here)
    site = V.scored()
    rows = V.ledger()
    live = V.active(rows)
    state = V.coverage(site, rows)
    count = {s: sum(1 for v in state.values() if v == s) for s in ('current', 'stale', 'none')}
    waiting = V.open_sheets()
    cert = V.certification_summary()
    models: collections.Counter = collections.Counter()
    for path in V.SHEETS.glob('*.json'):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        models[record.get('reader_model') or 'unrecorded'] += 1
    grades = V.grade_table()
    by_type: dict[str, list] = collections.defaultdict(list)
    for g in grades:
        by_type[site.get(g['key'], {}).get('type', 'unknown')].append(g)
    kinds = collections.Counter(r['kind'] for r in site.values())
    series = {s: sum(1 for r in live if r['series'] == s) for s in ('reading', 'name', 'aside')}
    return {
        'asOf': now_iso(),
        'employersScored': len(site),
        'kinds': {'hand': kinds.get('hand', 0), 'model': kinds.get('model', 0)},
        'graded': count['current'] + count['stale'],
        'gradedCurrent': count['current'],
        'gradedEarlier': count['stale'],
        'needing': count['none'],
        'waitingOnSheet': sum(1 for k in waiting if state.get(k) == 'none'),
        'grades': len(rows),
        'gradesActive': len(live),
        'gradesRevised': len(rows) - len(live),
        'series': series,
        'filed7': sum(1 for r in live if r['series'] == 'reading' and str(r.get('date') or '') >= (dt.date.today() - dt.timedelta(days=6)).isoformat()),
        'filed7From': (dt.date.today() - dt.timedelta(days=6)).isoformat(), 'filed7To': dt.date.today().isoformat(),
        'certification': cert,
        'readerModels': dict(models.most_common()),
        'stats': {c: stats([g[c] for g in grades]) for c in CATS},
        'byType': sorted([{'type': t, **stats([g['overall'] for g in gs])} for t, gs in by_type.items()], key=lambda r: -r['n']),
        # The leak check's input only: employer keys of graded employers (never a grade; build_html checks the page holds none).
        'gradedKeys': [g['key'] for g in grades],
    }


def collect_census() -> dict:
    sys.path.insert(0, str(VERSION_ALIGN))
    import census as C   # noqa: E402  (census.py: the version census of every live answer)
    live = C.census()
    by_writer: collections.Counter = collections.Counter()
    on_by_writer: collections.Counter = collections.Counter()
    reasons: collections.Counter = collections.Counter()
    by_version: collections.Counter = collections.Counter()
    aligned: collections.Counter = collections.Counter()
    by_type: dict[str, list] = collections.defaultdict(lambda: [0, 0])
    needs_reader = 0
    on_newest = 0
    for r in live.values():
        writer = r.get('writer') or 'unknown'
        by_writer[writer] += 1
        by_version[str(r.get('version') or 'none')] += 1
        aligned[str(r.get('aligned_to') or '')] += 1
        t = r.get('type') or 'unknown'
        by_type[t][0] += 1
        if r.get('needs_reader') in (True, 'True'):
            needs_reader += 1
        if r.get('on_newest') in (True, 'True'):
            on_newest += 1
            on_by_writer[writer] += 1
            by_type[t][1] += 1
            continue
        if r.get('stale_rules'):
            why = str(r['stale_rules'][0]).split(' (')[0]
        else:
            gaps = r.get('gaps') or {}
            why = next((f'{s[0]} gap' for s in gaps.values()), 'an older version')
        reasons[why] += 1
    return {
        'asOf': now_iso(),
        'total': len(live),
        'onNewest': on_newest,
        'notOnNewest': len(live) - on_newest,
        'byWriter': dict(by_writer),
        'onNewestByWriter': dict(on_by_writer),
        'reasons': reasons.most_common(25),
        'byVersion': by_version.most_common(40),
        'alignedTo': aligned.most_common(3),
        'needsReader': needs_reader,
        'byType': sorted([{'type': t, 'n': v[0], 'onNewest': v[1]} for t, v in by_type.items()], key=lambda r: -r['n']),
    }


def collect_agreement() -> dict:
    sys.path.insert(0, str(TOOLS))
    import agreement as A   # noqa: E402  (agreement.py: Spearman of evidence score against vibe grade)
    F = A.frame(cached=True)
    table = A.table(F)
    rows = []
    for record in table.to_dict('records'):
        clean = {}
        for k, v in record.items():
            if hasattr(v, 'item'):
                v = v.item()
            if isinstance(v, float) and v != v:
                v = None
            clean[str(k)] = v
        rows.append(clean)
    return {'asOf': now_iso(), 'rows': rows, 'graded': len(F), 'minType': int(A.MIN_TYPE), 'target': TARGET}


def collect_queue() -> dict:
    out = subprocess.run([sys.executable, str(QUEUE_PY), 'status'], capture_output=True, text=True, timeout=300, cwd=ROOT)
    text = out.stdout
    head = re.search(r'(\d+) employers evidence-scored by the workers \((\d+) not recorded\); spent \$([\d,.]+) of \$([\d,.]+)', text)
    slots = [{'slot': s, 'n': int(n)} for s, n in re.findall(r'^\s+(\S+): (\d+) in ten minutes', text, re.M)]
    median = re.search(r'median (\d+)s', text)
    db = ro(RANKS_DB)
    waiting = db.execute('SELECT COUNT(*) FROM scoring_queue').fetchone()[0]
    done = db.execute("SELECT COUNT(*) FROM claims WHERE worker LIKE 'done:%'").fetchone()[0]
    held = db.execute("SELECT COUNT(*) FROM claims WHERE worker NOT LIKE 'done:%'").fetchone()[0]
    db.close()
    money = lambda s: float(s.replace(',', ''))   # noqa: E731
    return {
        'asOf': now_iso(),
        'exitCode': out.returncode,
        'recorded': int(head.group(1)) if head else None,
        'notRecorded': int(head.group(2)) if head else None,
        'spent': money(head.group(3)) if head else None,
        'budget': money(head.group(4)) if head else None,
        'slots': slots,
        'medianSeconds': int(median.group(1)) if median else None,
        'waiting': waiting,
        'doneClaims': done,
        'heldClaims': held,
    }


def run_guardrails(fresh: bool = False) -> dict:
    """`npm run scoring-versions -- report --json` (the dev server's own checks, read-only). The run takes more than two minutes,
    so its last output is reused when it is under an hour old (the owner's rule for a slow report); `build --fresh` runs it again,
    and a failed run falls back to that output the same way."""
    if not fresh and REPORT_CACHE.exists() and time.time() - REPORT_CACHE.stat().st_mtime < REPORT_MAX_AGE_S:
        report = json.loads(REPORT_CACHE.read_text())
        report['source'] = f'the report JSON of {dt.datetime.fromtimestamp(REPORT_CACHE.stat().st_mtime).isoformat(timespec="minutes")} (under an hour old; build --fresh runs it again)'
        return report
    try:
        out = subprocess.run(['npm', 'run', '-s', 'scoring-versions', '--', 'report', '--json'], capture_output=True, text=True,
                             timeout=REPORT_TIMEOUT_S, cwd=SERVER)
        line = next((ln for ln in reversed(out.stdout.splitlines()) if ln.startswith('{')), None)
        if line is None:
            raise RuntimeError(f'no JSON on stdout (exit {out.returncode}): {out.stderr[-300:]}')
        report = json.loads(line)
        REPORT_CACHE.write_text(json.dumps(report))
        report['source'] = 'fresh run of scoring-versions report --json'
        return report
    except (subprocess.TimeoutExpired, RuntimeError, ValueError) as error:
        if REPORT_CACHE.exists() and time.time() - REPORT_CACHE.stat().st_mtime < REPORT_MAX_AGE_S:
            report = json.loads(REPORT_CACHE.read_text())
            report['source'] = f'the report JSON of {dt.datetime.fromtimestamp(REPORT_CACHE.stat().st_mtime).isoformat(timespec="minutes")} (the fresh run failed: {error})'
            return report
        raise


COLLECTORS = {'vibe': collect_vibe, 'census': collect_census, 'agreement': collect_agreement, 'queue': collect_queue}


def run_child(name: str) -> dict:
    out = subprocess.run([sys.executable, str(Path(__file__).resolve()), 'collect', name], capture_output=True, text=True,
                         timeout=900, cwd=ROOT)
    line = next((ln for ln in reversed(out.stdout.splitlines()) if ln.startswith('{')), None)
    if line is None:
        raise RuntimeError(f'collector {name} printed no JSON (exit {out.returncode}): {out.stderr[-500:]}')
    return json.loads(line)


# ── Parent-side data ─────────────────────────────────────────────────────────────────────────────────────────────────────

def employers_data() -> dict:
    idx = ro(INDEX_DB)
    total, with_jobs = idx.execute('SELECT COUNT(*), SUM(job_count > 0) FROM employers').fetchone()
    jobs_of = dict(idx.execute('SELECT employer_key, job_count FROM employers'))
    idx.close()
    db = ro(CACHE_DB)
    cols = [r[1] for r in db.execute('PRAGMA table_info(scraped_employer_cache)')]
    pipeline = 'scorecard_pipeline_version' in cols
    rows = db.execute(f"""SELECT employer_key,
        json_extract(scorecard_json, '$.scores.overall'), json_extract(scorecard_json, '$.scores.impact'),
        json_extract(scorecard_json, '$.scores.audit'), json_extract(scorecard_json, '$.scores.qualityOfLife'),
        COALESCE(json_extract(scorecard_json, '$.answers.impact.organisation_type.level'), json_extract(scorecard_json, '$.answers.impact.organisation_type'))
        {', scorecard_pipeline_version' if pipeline else ''}
        FROM scraped_employer_cache WHERE scorecard_json != ''""").fetchall()
    if pipeline:
        # The dev server leaves out every employer scored on another pipeline version (UnloadedEmployers.ts, the owner,
        # 2026-11-02): the page counts the employers the server loads.
        from pipeline_version import VERSION as _CURRENT
        rows = [r for r in rows if str(r[6] or '').split('+')[0] == _CURRENT.split('+')[0]]
    held = db.execute("SELECT COUNT(*), MIN(answered_at_ms), MAX(answered_at_ms) FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms = -1").fetchone()
    latest_hand = db.execute("SELECT MAX(applied_at_ms) FROM ai_batch_items WHERE task = 'company-ai' AND applied_at_ms > 0 AND local_id LIKE 'hand-%'").fetchone()[0] or 0
    db.close()
    by_type: collections.Counter = collections.Counter()
    by_band: collections.Counter = collections.Counter()
    by_version: collections.Counter = collections.Counter()
    scores = {c: [] for c in CATS}
    scores_by_type: dict[str, dict] = collections.defaultdict(lambda: {c: [] for c in CATS})
    for row in rows:
        key, overall, impact, audit, qol, org = row[:6]
        jobs = jobs_of.get(key, 0) or 0
        band = next(label for at, label, _ in SIZE_BANDS if jobs >= at)
        by_band[band] += 1
        t = str(org or 'unknown')
        by_type[t] += 1
        if pipeline:
            by_version[str(row[6] or 'none')] += 1
        for c, v in zip(CATS, (overall, impact, audit, qol)):
            if isinstance(v, (int, float)):
                scores[c].append(v)
                scores_by_type[t][c].append(v)
    return {
        'asOf': now_iso(),
        'employersInIndex': total,
        'employersWithJobs': with_jobs,
        'scorecards': len(rows),
        'byType': [{'type': t, 'n': n} for t, n in by_type.most_common()],
        'byBand': [{'band': label, 'bonus': bonus, 'n': by_band.get(label, 0)} for _, label, bonus in SIZE_BANDS],
        'byPipeline': dict(by_version.most_common()),
        'scores': {c: stats(scores[c]) for c in CATS},
        'scoresByType': sorted([{'type': t, **{c: stats(v[c]) for c in CATS}} for t, v in scores_by_type.items()], key=lambda r: -r['overall']['n']),
        'heldAnswers': {'count': held[0] or 0, 'oldestAnsweredAtMs': held[1], 'newestAnsweredAtMs': held[2]},
        'latestHandAnswerAtMs': int(latest_hand),
        'scorecardCount': len(rows),
    }


def versions_data() -> dict:
    db = ro(SEARCHES_DB)
    cur = db.execute('SELECT version, sort_key, date, git_commit, committed_at, subject, notes, medals, scope, weights_version, spec FROM pipeline_versions ORDER BY sort_key DESC')
    out = []
    for version, sort_key, date, commit, committed, subject, notes, medals, scope, weights, spec in cur:
        points = None
        try:
            spec_obj = json.loads(spec) if spec else None
            if isinstance(spec_obj, dict):
                points = spec_obj.get('points')
        except ValueError:
            spec_obj = None
        try:
            medals_obj = json.loads(medals) if medals else None
        except ValueError:
            medals_obj = medals
        out.append({'version': version, 'date': date, 'commit': (commit or '')[:10], 'committed': committed, 'subject': subject or '',
                    'notes': notes or '', 'scope': scope or '', 'weights': weights or '', 'medals': medals_obj, 'points': points})
    db.close()
    return {'asOf': now_iso(), 'versions': out, 'weights': collections.Counter(v['weights'] or 'none' for v in out)}


def weights_data(thresholds: list) -> dict:
    files = []
    for name in ['layer.json', 'category_balance.json', 'display_layer.json', 'scorecard.json', 'type_questions.json']:
        path = CONFIG / name
        raw = path.read_bytes()
        obj = json.loads(raw)
        version = obj.get('weightsVersion') if isinstance(obj, dict) else None
        files.append({'name': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()[:16],
                      'weightsVersion': version or ('none' if name != 'scorecard.json' else ''),
                      'scorecardVersion': obj.get('scorecardVersion') if name == 'scorecard.json' else None,
                      'asOf': dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec='minutes'),
                      'data': obj})
    rebalance = CONFIG / 'rebalance.json'
    files.append({'name': 'thresholds (server database, GuardrailThresholds.ts)', 'bytes': 0, 'sha256': '', 'weightsVersion': '',
                  'scorecardVersion': None, 'asOf': now_iso(), 'data': thresholds})
    record = None
    if rebalance.exists():
        record = json.loads(rebalance.read_text())
    return {'files': files, 'rebalance': {'present': rebalance.exists(), 'record': record, 'path': 'server/prompts/company_ai_v8/rebalance.json'}}


def owner_questions() -> dict:
    """Owner-question triage (2026-10-27, item 8): python/owner_questions.py parses the agents' notes into one list, grouped by the
    ruling each needs; the summary (counts, percent ruled, groups) is shown here, and the list is agent/questions/owner_triage.md."""
    import owner_questions as oq
    triage = oq.build()
    summary = oq.summary_for_dashboard(triage)
    summary['open'] = summary['open'] + summary['pending']
    summary['sections'] = [f'{label} ({n})' for label, n in summary['groups']]
    summary['file'] = 'agent/questions/owner_triage.md'
    summary['triage'] = triage
    return summary


def scripts_checked() -> dict:
    import pipeline_version as PV   # noqa: E402
    export = json.loads((CONFIG / 'pipeline_version.json').read_text())
    return {'python': PV.VERSION, 'weights': PV.WEIGHTS_VERSION, 'exported': export.get('version'),
            'exportedWeights': export.get('weightsVersion')}


def count_tests() -> dict:
    ts_files = [p for p in (SERVER / 'src').rglob('*.test.ts')]
    ts_cases = 0
    ts_re = re.compile(r'^\s*(?:it|test)(?:\.(?:only|each|skip|todo))?\s*[(\.]', re.M)
    for p in ts_files:
        ts_cases += len(ts_re.findall(p.read_text(errors='replace')))
    py_files = sorted((HERE / 'tests').rglob('test_*.py'))
    py_cases = sum(len(re.findall(r'^\s*def test_', p.read_text(errors='replace'), re.M)) for p in py_files)
    return {'tsFiles': len(ts_files), 'tsCases': ts_cases, 'pyFiles': len(py_files), 'pyCases': py_cases,
            'lastRun': None, 'lastRunNote': 'no test run is recorded in the repository (the suites write none)'}


def disk() -> dict:
    usage = shutil.disk_usage(ROOT)
    return {'freeGB': round(usage.free / 1e9, 1), 'totalGB': round(usage.total / 1e9, 1), 'asOf': now_iso()}


def apply_log() -> dict:
    candidates = [CACHE / 'scoring_versions_apply.log', ROOT / 'agent' / 'score_logs' / 'apply.log']
    for path in candidates:
        if path.exists():
            tail = path.read_text(errors='replace').splitlines()[-12:]
            return {'present': True, 'file': str(path.relative_to(ROOT)), 'tail': tail}
    return {'present': False, 'note': 'no apply-runner log file is written (the runner prints to its terminal)'}


# ── Rendering ────────────────────────────────────────────────────────────────────────────────────────────────────────────

E = html.escape


def fmt(n, digits=0):
    if n is None:
        return 'n/a'
    if isinstance(n, float):
        return f'{n:,.{digits}f}'
    return f'{n:,}'


def holds_data() -> dict:
    """The open checker holds (python/checker_holds.py; the table is ai_batch's, absent until the first hold)."""
    db = ro(CACHE_DB)
    try:
        rows = db.execute('SELECT id, key, employer_name, held_by, reason, held_at_ms FROM checker_holds WHERE cleared_at_ms IS NULL '
                          'ORDER BY held_at_ms, id').fetchall()
    except sqlite3.OperationalError:   # no table yet: no hold has been placed
        rows = []
    finally:
        db.close()
    return {'open': [{'id': r[0], 'key': r[1], 'name': r[2], 'heldBy': r[3], 'reason': r[4], 'heldAtMs': r[5]} for r in rows]}


def drift_data() -> dict | None:
    """The newest weekly drift report (agent/reports/drift_<YYYY-WW>.json, python/drift_report.py build): counts, flags and the type means
    only. Its employer keys (the fairness examples) stay in the report, never on this page."""
    files = sorted((ROOT / 'agent' / 'reports').glob('drift_*.json'))
    if not files:
        return None
    try:
        report = json.loads(files[-1].read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'file': files[-1].name, 'error': 'the report does not parse'}
    fair = report.get('fairness') or {}
    types = sorted(report.get('types', []), key=lambda t: -t['n'])[:40]
    return {'file': files[-1].name, 'week': report.get('week'), 'generatedAt': report.get('generatedAt'),
            'employers': report.get('employers'), 'threshold': report.get('threshold'), 'comparedWith': report.get('comparedWith'),
            'flags': [{'type': f['type'], 'category': f['category'], 'delta': f['delta'], 'lastMean': f['last_mean'], 'thisMean': f['this_mean']}
                      for f in report.get('flags', [])],
            'types': [{'type': t['type'], 'n': t['n'], 'hiddenShare': t['hidden_share'], 'overall': t['scores']['overall']['mean'],
                       'delta': (t.get('delta') or {}).get('overall')} for t in types],
            'typeCount': len(report.get('types', [])),
            'fairness': {'status': fair.get('status'), 'groups': fair.get('groups'), 'pairs': fair.get('pairs'),
                         'differingSameVersion': fair.get('differing_same_version'), 'differingVersionChange': fair.get('differing_version_change')}}


DRIFT_LABEL = {'overall': 'Overall', 'impact': 'Impact', 'audit': 'Organisation health', 'qualityOfLife': 'Quality of life'}


def drift_section(drift) -> str:
    def num(value, digits=2):
        return '-' if value is None else f'{value:.{digits}f}'
    source = ('Source: agent/reports (the newest drift_<YYYY-WW>.json, written by python/drift_report.py build; a weekly run). '
              'Employer keys are not shown here.')
    if drift is None:
        return section('drift', 'Drift and fairness (weekly)', source, '<p>No drift report yet: run python3 python/drift_report.py build.</p>')
    if 'error' in drift:
        return section('drift', 'Drift and fairness (weekly)', source, f'<p>{E(drift["file"])}: {E(drift["error"])}.</p>')
    fair = drift['fairness']
    flags_tbl = table(['type', 'category', 'last week mean', 'this week mean', 'moved'],
                      [[E(f['type']), E(DRIFT_LABEL.get(f['category'], f['category'])), num(f['lastMean']), num(f['thisMean']),
                        f"{f['delta']:+.2f}"] for f in drift['flags']]) if drift['flags'] else ''
    types_tbl = table(['type', 'scorecards', 'overall mean', 'change since last week', 'share under the live floor'],
                      [[E(t['type']), num(t['n'], 0), num(t['overall']), '-' if t['delta'] is None else f"{t['delta']:+.2f}",
                        f"{t['hiddenShare']:.0%}"] for t in drift['types']])
    compared = drift['comparedWith'] or 'nothing yet (this is the baseline)'
    body = ('<div class="tiles">'
            + tile('types moved beyond the threshold', num(len(drift['flags']), 0), f'threshold {drift["threshold"]:g} points')
            + tile('fairness (identical answers, same versions)', str(fair['status'] or 'n/a'),
                   f'{num(fair["pairs"], 0)} pairs checked; {num(fair["differingSameVersion"], 0)} differing')
            + tile('compared with', str(drift['week'] or 'n/a'), f'last comparison: {compared}')
            + '</div>'
            + (f'<h3>Types that moved</h3>{flags_tbl}' if drift['flags'] else '<p>No type moved beyond the threshold.</p>')
            + f'<h3>Types (largest first, up to 40 of {drift["typeCount"]})</h3>{types_tbl}'
            + f'<p class="muted">Report {E(drift["file"])}, made {E(str(drift["generatedAt"]))} from {num(drift["employers"], 0)} scorecards.</p>')
    return section('drift', 'Drift and fairness (weekly)', source, body)


def table(headers, rows, cls='') -> str:
    head = ''.join(f'<th>{E(str(h))}</th>' for h in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>' for r in rows)
    return f'<div class="scroll"><table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def bars(items, unit='') -> str:
    """Horizontal bars: items are (label, value). Widths are shares of the largest value."""
    top = max([v for _, v in items] or [1]) or 1
    out = []
    for label, value in items:
        pct = 100.0 * value / top
        out.append(f'<div class="bar"><span class="blab">{E(str(label))}</span><span class="btrack"><span class="bfill" style="width:{pct:.1f}%"></span></span>'
                   f'<span class="bval">{fmt(value)}{unit}</span></div>')
    return f'<div class="bars">{"".join(out)}</div>'


def histogram(hist, title) -> str:
    top = max(hist or [1]) or 1
    cols = []
    for i, n in enumerate(hist):
        h = 100.0 * n / top
        cols.append(f'<div class="col" title="{i * 10}-{i * 10 + 10}: {n}"><div class="hbar" style="height:{h:.1f}%"></div>'
                    f'<div class="hlab">{i * 10}</div><div class="hnum">{fmt(n)}</div></div>')
    return f'<figure class="hist"><figcaption>{E(title)}</figcaption><div class="cols">{"".join(cols)}</div></figure>'


def stat_line(s) -> str:
    if not s or not s.get('n'):
        return '<span class="muted">no data</span>'
    return (f'n {fmt(s["n"])} &middot; mean {s["mean"]} &middot; median {s["median"]} &middot; sd {s["sd"]} &middot; '
            f'range {s["min"]} to {s["max"]}')


def tile(label, value, note='') -> str:
    return f'<div class="tile"><div class="tv">{value}</div><div class="tl">{E(label)}</div>' + (f'<div class="tn">{note}</div>' if note else '') + '</div>'


def badge(state: str) -> str:
    return f'<span class="badge {state.lower()}">{E(state)}</span>'


def section(sid, title, source, body) -> str:
    return f'<section id="{sid}"><h2>{E(title)}</h2><p class="src">{source}</p>{body}</section>'


def guardrail_rows(report: dict):
    checks = report.get('guardrails', [])
    counts = collections.Counter()
    rows = []
    detail = []
    for c in checks:
        if c.get('ok'):
            state = 'ok'
        elif str(c.get('summary', '')).startswith('WAITING'):
            state = 'WAITING'
        else:
            state = 'FAIL'
        counts[state] += 1
        fix = E(c.get('fix') or '')
        rows.append([E(c['name']), badge(state.upper()), E(c.get('summary', '')), f'<code>{fix}</code>' if fix else ''])
        if c.get('lines'):
            detail.append(f'<details><summary>{E(c["name"])} detail ({len(c["lines"])} lines)</summary><pre>{E(chr(10).join(c["lines"]))}</pre></details>')
    yellow = [y.strip() for y in (report.get('yellow') or '').split(' | ') if y.strip()]
    for y in yellow:
        counts['YELLOW'] += 1
        rows.append([E(y.split(':', 1)[0]), badge('YELLOW'), E(y.split(':', 1)[1].strip() if ':' in y else y), 'warning only: never stops the server'])
    return rows, counts, detail


# ── Progress to a dev server that starts (the owner, 2026-10-26) ─────────────────────────────────────────────────────────
# Every start-up check belongs to exactly one section (SECTION_OF; an unmapped check is placed in e). A section's size is its
# whole work in hours (done plus remaining) at its measured rate; the page says how each figure is made.

PROGRESS_SECTIONS = [
    ('a', 'Version alignment'),
    ('b', 'Medal answers'),
    ('c', 'Accuracy checks'),
    ('d', 'Held answers reviewed'),
    ('e', 'Safety and data checks'),
    ('f', 'Vibe grades and scoring order'),
    ('g', 'Legal double check'),
    ('h', 'Medal and user-facing re-balances'),
    ('i', 'Dashboard current'),
    ('k', 'Checker holds'),
    ('j', 'Agreement (last)'),
]
SECTION_OF = {
    'categories': 'a', 'option sets': 'a', 'one technique': 'a',
    'M4 all medal questions answered': 'b', 'M5 own type questions only': 'b', 'N2 number field beside numeric medals': 'b',
    'M1 one baseline': 'b', 'M7 no accusatory language': 'b', 'M8 long descriptions': 'b', 'M12 at least two levels': 'b',
    'accuracy: every cited item exists': 'c', 'accuracy: figures match levels': 'c', 'accuracy: people helped is plausible': 'c',
    'accuracy: grave consistency': 'c', 'accuracy: clean summaries': 'c', 'accuracy: ledger facts exported': 'c',
    'M9 no orphan citations': 'c', 'M10 medals carry a citation': 'c',
    'hide rules': 'd', 'hide rules consistent': 'd', 'held-answer queue': 'd', 'release notes name checks and model': 'd',
    'evidence receipts': 'd',
    'reader grades': 'f', 'scoring order': 'f', 'formula lock': 'f', 'sorted grades': 'f',
    'R1 medal re-balance': 'h', 'R2 user-facing re-balance': 'h',
    'dashboard current': 'i', 'checker holds': 'k', 'agreement': 'j',
}
# Fixed estimates (hours) for one-shot steps; every other one-shot check is PASSING_FIXED_HOURS.
FIXED_HOURS = {
    'M1 one baseline': 1.0, 'M7 no accusatory language': 0.5, 'M8 long descriptions': 2.0, 'M12 at least two levels': 0.5,
    'accuracy: ledger facts exported': 0.25, 'hide rules': 0.5, 'uncommitted data': 0.25, 'no name clashes': 2.0,
    'no orphan scorecards': 2.0, 'no test artefacts': 0.5, 'search records complete': 0.5, 'vibe isolation': 0.5,
    'writer model recorded': 0.5, 'scores reproduce': 0.5, 'M11 numbers line up (scores)': 0.5,
    'R1 medal re-balance': 4.0, 'R2 user-facing re-balance': 4.0, 'dashboard current': 0.1, 'agreement': 0.5,
    'checker holds': 0.5,   # one reviewer's fix and clear, per open hold's employer (2026-10-26)
}
PASSING_FIXED_HOURS = 0.25
# Counts read from each failing check's summary: (pattern, mode). rem = group 1 remaining; pool = group 2 population;
# sum = groups 1 and 2 added (an upper bound when the two sets may overlap).
EMP_PARSE = {
    'categories': (r'categories: (\d+) off', 'rem'),
    'option sets': (r'(\d+) employers hold a level', 'rem'),
    'one technique': (r'(\d+) not written by the hand', 'rem'),
    'M4 all medal questions answered': (r'^(\d+) of (\d+) employers miss', 'pool'),
    'M5 own type questions only': (r'^(\d+) employers miss a question their type asks, (\d+) hold', 'sum'),
    'N2 number field beside numeric medals': (r'^(\d+) of (\d+) employers lack', 'pool'),
    'accuracy: every cited item exists': (r'stored scorecards: (\d+) fail', 'rem'),
    'accuracy: figures match levels': (r'stored scorecards: (\d+) fail', 'rem'),
    'accuracy: people helped is plausible': (r'stored scorecards: (\d+) fail', 'rem'),
    'accuracy: grave consistency': (r'stored scorecards: (\d+) fail', 'rem'),
    'accuracy: clean summaries': (r'stored scorecards: (\d+) fail', 'rem'),
    'M9 no orphan citations': (r'^(\d+) employers cite a marker.*?, (\d+) have a drawer', 'sum'),
    'M10 medals carry a citation': (r'^(\d+) of (\d+) employers hold', 'pool'),
    'held-answer queue': (r'^(\d+) held answers', 'rem'),
    'hide rules consistent': (r'(\d+) unhidden answers', 'rem'),
    'release notes name checks and model': (r'^(\d+) of (\d+) released answers', 'pool'),
    'scoring order': (r'^(\d+) gaps in the first (\d+) ranked', 'pool'),
    'reader grades': (r'(\d+) without a reader grade', 'rem'),
}
RATE_OF = {'held-answer queue': 'review', 'hide rules consistent': 'review', 'release notes name checks and model': 'review',
           'reader grades': 'vibe'}
MAX_RULE = ('a', 'b', 'c')   # sections whose employer checks touch the same employers: one pass covers them, so the largest count is used


def _parse_emp(name: str, summary: str, n_sc: int):
    pattern, mode = EMP_PARSE[name]
    m = re.search(pattern, summary)
    if not m:
        return None, None
    if mode == 'rem':
        return int(m.group(1)), n_sc
    if mode == 'sum':
        return int(m.group(1)) + int(m.group(2)), n_sc
    return int(m.group(1)), int(m.group(2))


def _short(text: str) -> str:
    """A blocker's text without example names or scores (the page never repeats per-employer detail here)."""
    text = re.split(r' \(first|examples:|: unscored', text)[0]
    return text if len(text) <= 140 else text[:137] + '...'


def review_data(now_ms: int) -> dict:
    db = ro(CACHE_DB)
    released_total, released_24 = db.execute(
        "SELECT SUM(status = 'released'), SUM(status = 'released' AND reviewed_at_ms >= ?) FROM ai_batch_review", (now_ms - 86_400_000,)).fetchone()
    db.close()
    return {'releasedTotal': int(released_total or 0), 'released24h': int(released_24 or 0)}


def progress_model(report: dict, census: dict, queue: dict, vibe: dict, review: dict, generated: str, holds: dict | None = None) -> dict:
    n_sc = int(report.get('scorecards') or 0)
    rate: dict = {}
    slots = queue.get('slots') or []
    if slots:
        done_in = sum(s['n'] for s in slots)
        rate['score'] = done_in / (10.0 * len(slots)) * 60.0
        rate['scoreNote'] = f"score_queue: {done_in:,} employers scored in {len(slots)} ten-minute slots, {slots[0]['slot']} to {slots[-1]['slot']}"
    if vibe.get('filed7'):
        rate['vibe'] = vibe['filed7'] / (7 * 24.0)
        rate['vibeNote'] = f"vibe readings dated {vibe['filed7From']} to {vibe['filed7To']} (7 days): {vibe['filed7']:,}"
    if review.get('released24h'):
        rate['review'] = review['released24h'] / 24.0
        rate['reviewNote'] = f"held answers released in the 24 hours to {generated}: {review['released24h']:,}"

    items = [{'sec': 'a', 'kind': 'emp', 'rule': 'max', 'rate': 'score', 'name': 'live answers on the newest version (census.py)',
              'ok': census['notOnNewest'] == 0, 'rem': census['notOnNewest'], 'pool': census['total'],
              'summary': f"{census['notOnNewest']:,} of {census['total']:,} live answers are on an older version",
              'fix': 'python3 python/experiments/version_align_2026_10_24/census.py --check (backfill, or re-record with hand_score.py update KEY)'}]
    for g in report.get('guardrails', []):
        if g['name'] == 'checker holds':
            continue   # read from the database below (holds_data), so a report cached before the check existed cannot hide one
        name, ok = g['name'], bool(g.get('ok'))
        summary, fix = str(g.get('summary') or ''), str(g.get('fix') or '')
        sec = SECTION_OF.get(name, 'e')
        base = {'sec': sec, 'name': name, 'ok': ok, 'summary': summary, 'fix': fix}
        if name in EMP_PARSE:
            parsed_rem, parsed_pool = _parse_emp(name, summary, n_sc)
            rem = 0 if ok else (parsed_rem if parsed_rem is not None else n_sc)
            pool = parsed_pool if parsed_pool is not None else n_sc
            rate_key = RATE_OF.get(name, 'score')
            if name == 'held-answer queue':
                pool = review.get('releasedTotal', 0) + rem
            elif name == 'hide rules consistent':
                pool = max(rem, 1)
            elif name == 'release notes name checks and model' and parsed_pool is None:
                pool = review.get('releasedTotal', 0)
            items.append({**base, 'kind': 'emp', 'rule': 'max' if sec in MAX_RULE else 'sum', 'rate': rate_key,
                          'rem': rem, 'pool': pool})
        else:
            items.append({**base, 'kind': 'fixed', 'hours': FIXED_HOURS.get(name, PASSING_FIXED_HOURS)})

    open_holds = (holds or {}).get('open') or []
    open_employers = len({h['key'] for h in open_holds})
    items.append({'sec': 'k', 'kind': 'fixed', 'name': 'checker holds', 'ok': not open_holds, 'hours': FIXED_HOURS['checker holds'],
                  'summary': (f"{len(open_holds)} open checker hold(s) on {open_employers} employer(s)" if open_holds else 'no checker hold is open'),
                  'fix': 'a reviewer fixes and releases the answer, then python3 python/checker_holds.py clear KEY --hold ID --by NAME --note "what was fixed" --session S'})

    legal = report.get('legal') or {}
    l_total, l_current = int(legal.get('total') or 0), int(legal.get('current') or 0)
    items.append({'sec': 'g', 'kind': 'legal', 'rule': 'sum', 'rate': None, 'name': 'legal double check (every employer)',
                  'ok': l_total > 0 and l_current >= l_total, 'rem': max(0, l_total - l_current), 'pool': l_total,
                  'summary': f"{l_current:,} of {l_total:,} employers have a current legal double check",
                  'fix': 'the legal double check (haiku, CLAUDE.md) for the employers the legal section lists as behind'})

    # Hours of each item (None where its rate is not measured).
    def item_hours(it):
        if it['kind'] == 'fixed':
            return it['hours'], (it['hours'] if it['ok'] else 0.0)
        if it['kind'] == 'legal':
            s = rate.get('score')   # placeholder size only: no legal rate is measured yet
            if not s or it['pool'] <= 0:
                return None, 0.0
            total = it['pool'] / s
            return total, total * (it['pool'] - it['rem']) / it['pool']
        r = rate.get(it['rate'])
        if not r:
            return None, None
        return it['pool'] / r, (it['pool'] - it['rem']) / r

    sections = {}
    for sid, title in PROGRESS_SECTIONS:
        mine = [it for it in items if it['sec'] == sid]
        maxed = [it for it in mine if it['kind'] == 'emp' and it['rule'] == 'max']
        parts = [it for it in mine if not (it['kind'] == 'emp' and it['rule'] == 'max')]
        if maxed:
            pool = max(it['pool'] for it in maxed)
            rem = max(it['rem'] for it in maxed)
            fake = {'kind': 'emp', 'rate': 'score', 'pool': pool, 'rem': rem}
            parts.append(fake)
        total_h, done_h, rem_units, unit_done, unit_total = 0.0, 0.0, 0, 0, 0
        unknown = False
        for it in parts:
            t, d = item_hours(it)
            if t is None:
                unknown = True
                continue
            total_h += t
            done_h += d
        for it in mine:
            if it['kind'] == 'emp':
                rem_units += it['rem']
            elif not it['ok']:
                rem_units += 1
        n_checks = sum(1 for it in mine if it['kind'] != 'emp')
        n_checks_ok = sum(1 for it in mine if it['kind'] != 'emp' and it['ok'])
        failing = [it for it in mine if not it['ok']]
        sections[sid] = {'title': title, 'items': mine, 'failing': failing, 'totalH': total_h, 'doneH': done_h,
                         'unknown': unknown, 'nChecks': n_checks, 'nChecksOk': n_checks_ok,
                         'remUnits': sum(it['rem'] for it in mine if it['kind'] == 'emp') if mine else 0}

    # Critical path (hours from the build).
    score_items = [it for it in items if it['kind'] in ('emp', 'legal') and it.get('rate') == 'score' and it['rem'] > 0]
    score_rem = max([it['rem'] for it in score_items] or [0])
    score_pass = (score_rem / rate['score']) if score_rem and rate.get('score') else (0.0 if not score_rem else None)
    vibe_items = [it for it in items if it.get('rate') == 'vibe' and it['rem'] > 0]
    # No vibe reading filed in the last 7 days means no measured rate (rate has no 'vibe' key): the hours are unknown, not an error.
    vibe_h = (sum(it['rem'] / rate['vibe'] for it in vibe_items) if rate.get('vibe') else None) if vibe_items else 0.0
    review_items = [it for it in items if it['sec'] == 'd' and it['kind'] == 'emp' and it['rem'] > 0]
    review_h = sum(it['rem'] / rate['review'] for it in review_items) if review_items and rate.get('review') else (None if review_items else 0.0)

    def fixed_left(sid):
        return sum(it['hours'] for it in sections[sid]['items'] if it['kind'] == 'fixed' and not it['ok'])

    fin = {}
    fin['a'] = fin['b'] = fin['c'] = score_pass if sections['a']['remUnits'] or sections['b']['remUnits'] or sections['c']['remUnits'] else 0.0
    f_score = score_pass if any(it['rem'] > 0 for it in items if it['sec'] == 'f' and it.get('rate') == 'score') else 0.0
    fin['f'] = None if (f_score is None or vibe_h is None) else max(f_score, vibe_h) + fixed_left('f')
    fin['d'] = None if review_h is None else review_h + fixed_left('d')
    fin['e'] = fixed_left('e')
    legal_left = [it for it in items if it['kind'] == 'legal' and it['rem'] > 0]
    fin['g'] = None if legal_left else 0.0
    def after(ids):
        vals = [fin[k] for k in ids]
        return None if any(v is None for v in vals) else max(vals or [0.0])
    fin['h'] = None if after(['a', 'b', 'c']) is None else after(['a', 'b', 'c']) + fixed_left('h')
    fin['i'] = None if after(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']) is None else after(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']) + fixed_left('i')
    fin['k'] = fixed_left('k')
    fin['j'] = None if after(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'k']) is None else after(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'k']) + fixed_left('j')

    now = dt.datetime.strptime(generated, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)

    def when(h):
        if h is None:
            return 'no rate measured yet'
        if h <= 0:
            return 'done'
        t = (now + dt.timedelta(hours=h)).astimezone().strftime('%a %d %b %Y, %H:%M')
        if h < 1:
            span = f'{round(h * 60)} minutes'
        elif h < 48:
            span = f'{h:.0f} hours'
        else:
            span = f'{h / 24:.0f} days'
        return f'{t} (about {span} from the build time)'

    out_secs = []
    for sid, title in PROGRESS_SECTIONS:
        s = sections[sid]
        total, done = s['totalH'], s['doneH']
        rem_left = total - done
        if not s['failing']:
            state, pct = 'done', 100.0
        else:
            pct = 100.0 * done / total if total > 0 else 0.0
            state = 'in progress' if done > 0 else 'not started'
        if sid == 'j' and s['failing']:
            state, pct = 'not started', 0.0   # waits for everything; its numbers are for information only
        rate_text = {
            'a': rate.get('scoreNote'), 'b': rate.get('scoreNote'), 'c': rate.get('scoreNote'),
            'd': rate.get('reviewNote'), 'f': ' · '.join(x for x in (rate.get('scoreNote'), rate.get('vibeNote')) if x),
            'g': 'no rate measured yet (no legal double check is on record: 0 signed)',
            'e': 'fixed estimates (listed in the note under the bar)', 'h': 'fixed estimate: 4 hours each (a fit and its check)',
            'i': 'fixed estimate: 0.1 hours', 'j': 'fixed estimate: 0.5 hours, once everything else passes',
            'k': 'fixed estimate: 0.5 hours per open hold (a reviewer fixes and clears it)',
        }.get(sid) or 'none'
        if sid in ('a', 'b', 'c', 'f') and not rate.get('scoreNote'):
            rate_text = 'no rate measured yet'
        if sid == 'h':
            wait = 'the alignment, medal and accuracy checks (a, b, c)'
        elif sid == 'j':
            wait = 'every other section'
        elif sid == 'i':
            wait = 'the sections before it'
        else:
            wait = ''
        if s['failing']:
            done_text = f"{s['nChecksOk']} of {s['nChecks']} one-shot checks pass" if s['nChecks'] else ''
            if s['remUnits']:
                emp_pool = max([it['pool'] for it in s['items'] if it['kind'] == 'emp'] or [0])
                done_text = ', '.join(x for x in (
                    f"{emp_pool - s['remUnits']:,} of {emp_pool:,} employer units done" if emp_pool else '', done_text) if x)
        else:
            done_text = 'all checks pass'
        out_secs.append({
            'sid': sid, 'title': title, 'state': state, 'pct': pct, 'totalH': total or 0.0, 'doneH': done,
            'remH': rem_left, 'finishH': fin.get(sid), 'finishText': when(fin.get(sid)) if s['failing'] else 'done',
            'rateText': rate_text, 'doneText': done_text, 'wait': wait,
            'blockers': [f"{it['name']}: {_short(it['summary'])}" for it in s['failing']],
            'fix': next((it['fix'] for it in s['failing'] if it.get('fix')), ''),
            'unknown': s['unknown'],
        })

    total_all = sum(x['totalH'] for x in out_secs)
    done_all = sum(x['doneH'] for x in out_secs)
    pct_all = 100.0 * done_all / total_all if total_all else 0.0
    eta_h = fin.get('j')
    earlier = [fin[k] for k in 'abcdefghik' if fin.get(k) is not None]
    blocked_ids = [k for k in 'abcdefghik' if fin.get(k) is None]
    partial = when(max(earlier)) if earlier else 'not known'
    return {'pct': pct_all, 'doneAll': done_all, 'totalAll': total_all, 'etaH': eta_h, 'etaText': when(eta_h),
            'partialText': partial, 'noRateSections': blocked_ids, 'sections': out_secs, 'rate': rate,
            'scorePassH': score_pass, 'vibeH': vibe_h, 'reviewH': review_h, 'scoreRem': score_rem,
            'generated': generated, 'fixedHours': FIXED_HOURS, 'passingFixed': PASSING_FIXED_HOURS}


PROGRESS_CSS = """
.progress{border:2px solid var(--accent)}
.pctline{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px}
.pct-big{font-size:clamp(44px,10vw,76px);font-weight:750;line-height:1;font-variant-numeric:tabular-nums}
.pct-label{font-size:16px;color:var(--fg)}
.eta{font-size:15px;margin:6px 0}
.pbar{height:26px;background:var(--track);border:1px solid var(--line);border-radius:13px;overflow:hidden;margin:8px 0 12px}
.pfill{height:100%;background:var(--ok)}
.segwrap{overflow-x:auto;max-width:100%;padding-bottom:4px}
.segbar{display:flex;gap:3px;min-width:100%;width:max-content;max-width:none;padding:2px 0}
.seg{position:relative;flex:0 0 auto;min-width:2.4rem;height:48px;border:1px solid var(--line);border-radius:6px;background:var(--track);color:var(--fg);font:inherit;font-weight:700;cursor:pointer;padding:0;overflow:hidden}
.seg:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.segfill{position:absolute;left:0;top:0;bottom:0;background:var(--seg-fill);opacity:.45}
.seglab{position:relative;font-size:16px}
.st-done{--seg-fill:var(--ok)}
.st-progress{--seg-fill:var(--accent)}
.st-notstarted{--seg-fill:var(--muted)}
.st-blocked{--seg-fill:var(--fail)}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--muted);margin:6px 0}
.seglist{font-size:13.5px;padding-left:22px;margin:6px 0}
.seglist li{margin:2px 0}
.how{font-size:13px;color:var(--muted);margin-top:10px}
.how li{margin:3px 0}
#segtip{position:fixed;z-index:9;max-width:min(360px,calc(100vw - 16px));background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:10px 12px;box-shadow:0 6px 24px rgba(0,0,0,.3);font-size:13px;line-height:1.4}
#segtip[hidden],[hidden]{display:none!important}
#segtip ul{margin:4px 0 6px 18px;padding:0}
#segtip code{font-size:11.5px}
"""

PROGRESS_JS = """
(function(){
  var box=document.getElementById('segtip'); if(!box) return; var current=null;
  function hide(){ box.hidden=true; current=null; }
  function show(btn){
    var t=document.getElementById(btn.getAttribute('data-tip')); if(!t) return;
    box.innerHTML=''; box.appendChild(t.content.cloneNode(true)); box.hidden=false; current=btn;
    var r=btn.getBoundingClientRect(), w=box.offsetWidth, h=box.offsetHeight;
    var left=Math.max(8, Math.min(r.left, window.innerWidth-w-8)), top=r.bottom+8;
    if(top+h>window.innerHeight){ top=Math.max(8, r.top-h-8); }
    box.style.left=left+'px'; box.style.top=top+'px';
  }
  document.querySelectorAll('.seg').forEach(function(b){
    b.addEventListener('pointerenter', function(e){ if(e.pointerType==='mouse') show(b); });
    b.addEventListener('pointerleave', function(e){ if(e.pointerType==='mouse') hide(); });
    b.addEventListener('focus', function(){ show(b); });
    b.addEventListener('blur', hide);
    b.addEventListener('click', function(e){ e.stopPropagation(); show(b); });
  });
  document.addEventListener('click', function(e){ if(current && !e.target.closest('.seg') && !e.target.closest('#segtip')) hide(); });
  document.addEventListener('keydown', function(e){ if(e.key==='Escape') hide(); });
  window.addEventListener('scroll', hide, {passive:true});
})();
"""


def _days_text(h: float) -> str:
    return f'{round(h * 60)} minutes' if h < 1 else (f'{h:.0f} hours' if h < 48 else f'{h / 24:.0f} days')


def progress_html(model: dict, agreement: dict) -> str:
    secs = model['sections']
    total_sum = sum(s['totalH'] for s in secs) or 1.0
    pct = model['pct']
    segs, tips, legend_items = [], [], []
    agr_rows = agreement.get('rows') or []
    overall = next((r.get('overall') for r in agr_rows if r.get('type') == 'ALL'), None)
    measured = [r for r in agr_rows if r.get('type') != 'ALL' and r.get('overall') is not None]
    under = sum(1 for r in measured if r['overall'] < TARGET)
    agr_line = (f'Today\'s numbers (for information; agreement is not measured until everything else passes): global agreement '
                f'{overall:.3f} against {TARGET}; {under} of {len(measured)} organisation types under {TARGET}.'
                if overall is not None else 'Today\'s numbers: none measured yet.')
    for s in secs:
        sid = s['sid']
        w = 100.0 * s['totalH'] / total_sum
        state_class = {'done': 'st-done', 'in progress': 'st-progress', 'not started': 'st-notstarted', 'blocked': 'st-blocked'}[s['state']]
        pct_s = f"{s['pct']:.0f}%"
        label = f"({sid}) {s['title']}: {s['state']}, {pct_s} done, estimated finish {s['finishText']}"
        segs.append(f'<button type="button" class="seg {state_class}" data-tip="tip-{sid}" style="width:{w:.2f}%" '
                    f'aria-label="{E(label)}"><span class="segfill" style="width:{s["pct"]:.1f}%"></span>'
                    f'<span class="seglab">{sid}</span></button>')
        blockers = ''.join(f'<li>{E(b)}</li>' for b in s['blockers']) or '<li>nothing failing</li>'
        rows = [f'<b>({sid}) {E(s["title"])}</b>', f'State: {E(s["state"])}', f'Done: {E(s["doneText"] or "n/a")}',
                f'% done: {pct_s}', f'Rate: {E(s["rateText"] or "none")}', f'Estimated finish: {E(s["finishText"])}']
        if s['wait']:
            rows.append(f'Waits for: {E(s["wait"])}')
        rows.append('Blocked by:')
        rows.append(f'<ul>{blockers}</ul>')
        if s['fix']:
            rows.append(f'To fix: <code>{E(s["fix"])}</code>')
        if sid == 'j':
            rows.append(E(agr_line))
        tips.append(f'<template id="tip-{sid}">' + '<br>'.join(rows) + '</template>')
        legend_items.append(f'<li><b>({sid}) {E(s["title"])}</b>: {E(s["state"])}, {pct_s} done, '
                            f'estimated finish {E(s["finishText"])}</li>')
    if model['etaH'] is not None:
        eta_line = (f'<p class="eta"><b>Estimated completion:</b> {E(model["etaText"])}. Critical path: the scoring pass '
                    f'({model["scoreRem"]:,} employers at the measured rate, about {_days_text(model["scorePassH"] or 0)}) feeds the re-balances, '
                    f'the dashboard and agreement; the held-answer review runs beside it.</p>')
    else:
        eta_line = (f'<p class="eta"><b>Estimated completion: no rate measured yet</b> for the legal double check, so no date is given '
                    f'(agreement waits for it). Every other section finishes by {E(model["partialText"])}.</p>')
    how = [
        f'Size of a section: its whole work in hours (done plus remaining) at its measured rate. Overall % = done hours / total hours.',
        f'Rates measured: {E(model["rate"].get("scoreNote", "no scoring rate"))}; {E(model["rate"].get("reviewNote", "no review rate"))}; '
        f'{E(model["rate"].get("vibeNote", "no vibe rate"))}. A rate that is missing shows "no rate measured yet", never a date.',
        'Employer checks in the same section touch the same employers, so a section uses its largest count (one re-record pass '
        'covers the rest; the overlap is not measured). Held answers, release notes and the unhidden list are separate queues and add up.',
        f'One-shot steps use fixed estimates: the re-balances 4 hours each, the dashboard 0.1 hour, agreement 0.5 hour, the held-answer '
        f'lock and the other single fixes 0.25 to 2 hours (FIXED_HOURS in python/scoring_dashboard.py); any other one-shot check counts '
        f'{model["passingFixed"]} hour.',
        'The review queue counts every released answer as work at the current review rate, so history already reviewed fills part '
        'of the bar; the completion date counts only what remains.',
        'The legal double check has no measured rate: its size is a placeholder at the scoring rate until one is measured.',
        'Segments are shares of the total work; the narrowest keep a minimum width so their letters show.',
        f'Built {E(model["generated"])}. The re-balances (h) wait for alignment, medals and accuracy; agreement (j) waits for everything.',
    ]
    return (
        '<section id="progress" class="progress"><h2>Progress to a dev server that starts</h2>'
        f'<p class="src">Built from the report, the score queue, the review table and the vibe readings (aggregates only). '
        f'Figures as of {E(model["generated"])}.</p>'
        f'<div class="pctline"><span class="pct-big">{pct:.1f}%</span><span class="pct-label">of the way to a dev server that starts</span></div>'
        f'<div class="pbar" role="progressbar" aria-label="Overall progress to a dev server that starts" aria-valuemin="0" aria-valuemax="100" '
        f'aria-valuenow="{pct:.1f}"><div class="pfill" style="width:{pct:.1f}%"></div></div>'
        f'{eta_line}'
        '<h3>Sections (width = share of the total work; the inner fill = % done; hover, tap or focus a section for its details)</h3>'
        f'<div class="segwrap"><div class="segbar" role="group" aria-label="Sections of the work">{"".join(segs)}</div></div>'
        '<div class="legend"><span>State colours: green done, blue in progress, grey not started, red blocked on the owner '
        '(none is blocked on the owner now)</span></div>'
        f'<ol class="seglist">{"".join(legend_items)}</ol>'
        f'<details class="how" open><summary>How this estimate is made</summary><ul>{"".join("<li>" + x + "</li>" for x in how)}</ul></details>'
        '<div id="segtip" role="tooltip" hidden></div>'
        + ''.join(tips) +
        '</section>'
    )


def audit_state() -> dict:
    """The random audits (audits.py, 2026-10-27): hold-all's state and the rolling error rate; None values when they cannot be read."""
    try:
        import audits as AU   # noqa: E402  (the audit table and hold-all's rule; read only here)
        import hand_score as HS   # noqa: E402
        return AU.hold_all_state(HS.HOLD_ALL_HAND_ANSWERS)
    except (Exception, SystemExit) as error:
        return {'on': None, 'why': f'not readable: {error}', 'rate': None, 'n': 0, 'wrong': 0, 'threshold': None}


def questions_html(qs: dict) -> str:
    """The "Owner questions (triage)" section (2026-10-27, item 8): the progress note, a bar of the questions ruled, and one row per kind."""
    qtable = table(['kind of ruling', 'questions', 'open', 'ruled', 'answer held on'],
                   [[E(label), fmt(len(qs['triage']['groups'][name])),
                     fmt(sum(1 for i in qs['triage']['groups'][name] if i['status'] == 'open')),
                     fmt(sum(1 for i in qs['triage']['groups'][name] if i['status'] == 'ruled')),
                     fmt(sum(1 for i in qs['triage']['groups'][name] if i['held_on']))]
                    for name, label in OQ_GROUP_LABELS])
    qbar = (f'<p><b>Owner questions:</b> {fmt(qs["ruled"])} of {fmt(qs["total"])} ruled ({qs["percent"]}%); {fmt(qs["pending"])} coordinator '
            f'settlement(s) pending owner confirmation; {fmt(qs["held"])} question(s) name an employer with an answer held. One ruling on a kind '
            f'clears every question of it.</p>'
            f'<div class="pbar" role="progressbar" aria-label="Owner questions ruled" aria-valuemin="0" aria-valuemax="100" '
            f'aria-valuenow="{qs["percent"]}"><div class="pfill" style="width:{qs["percent"]}%"></div></div>')
    return section('questions', 'Owner questions (triage)',
                   'Source: python/owner_questions.py (agent/questions/*.md and the journal\'s settlements), written to '
                   'agent/questions/owner_triage.md. Rebuild with python3 python/owner_questions.py.',
                   qbar + qtable)

# ── The agent stack (the owner, 2026-10-27: "add the whole agent stack to scoringDashboard.html ... so I can critique it") ──
# Everything on this part of the page is read from the files that run the stack: the workflows, the manual, the hook's rule table,
# the agent definitions, the packet builder's docstring, the checks (found by name, with their first docstring line), the sentinel,
# the guardrails note, the owner's morning file, the journal and the databases. A name that no longer exists is shown as missing.
# The code holds only the stage order and which phase or function each stage uses (STAGE_SPECS); nothing else is typed here.

AGENT_DIR = ROOT / 'agent'
MANUAL_DIR = AGENT_DIR / 'manual'
WORKFLOW_DIR = AGENT_DIR / 'workflows'
AGENT_FILE_DIR = ROOT / '.claude' / 'agents'
JOURNAL_MD = AGENT_DIR / 'journal.md'
MORNING_MD = AGENT_DIR / 'for_owner_morning.md'
EVIDENCE_DB = CACHE / 'evidence_receipts.sqlite'
SENTINEL_JSON = CACHE / 'sentinel.json'
SERVER_SCORECARD = SERVER / 'src' / 'searching' / 'scorecard'
ROLE_AGENT = {'worker': 'scoring-worker', 'checker': 'scoring-checker', 'reviewer': 'scoring-reviewer', 'vibe': 'vibe-reader'}
BATCH_TAG_LIKE = 'rr-batch%'
BATCH_TAGS_SHOWN = 3
# The modules a refusal check is looked up in, in order (a name is found in the first file that defines it).
CHECK_FILES = ['hand_score.py', 'hand_claim_checks.py', 'evidence_gateway.py', 'sentinel.py', 'audits.py', 'checker_holds.py',
               'rollback.py', 'manual.py', 'section_changes.py', 'packets.py', 'ai_batch.py']
# The checks that refuse an `add` (hand_score.build calls them, or the claim checks they run; add --dry-run runs the same ones).
ADD_CHECKS = ['schema_enums', 'parse_compact', 'parse_helped', 'type_question_gaps', 'other_type_refusal', 'intake_checks',
              'accuracy_guard.py:answer_problems', 'number_checks', 'review_number_problems', 'theme_problems', 'support_problems', 'omission_problems',
              'notme_marking_problems', 'legal_separation_problems', 'narration_problems', 'empty_cite_problems',
              'summary_problems', 'staff_problems', 'figure_scan']
# One stage per step of the batch. role = the manual's role (its hook rules); phases = the manual phases its sessions run;
# refusals = check names (file:function, or a bare name found in CHECK_FILES); line = 1 at write time, 2 after the fact.
STAGE_SPECS = [
    {'id': 'claim', 'title': 'Claim', 'node': 'Claim the batch', 'role': None, 'phases': [],
     'refusals': [(2, 'sentinel.py:check_claims_stale'), (2, 'sentinel.py:check_done_without_outcome')],
     'table': 'claims (python/vibe/ranks.sqlite)', 'next': 'the render step starts each key\'s writer'},
    {'id': 'render', 'title': 'Render', 'node': 'Render the plan', 'role': None, 'phases': ['full_rerecord'],
     'refusals': [(1, 'manual.py:render'), (1, 'manual.py:render_next')],
     'table': 'none (the render prints the NAMEs and the bootstrap line)', 'next': 'the writer, then the round-1 checkers'},
    {'id': 'writer', 'title': 'Writer', 'node': 'Writer: full re-record', 'role': 'worker', 'phases': ['full_rerecord'],
     'refusals': [(1, n) for n in ADD_CHECKS] + [(1, 'evidence_gateway.py:check_answer'), (1, 'evidence_gateway.py:authorise')],
     'table': 'add_log (dry run only: nothing is recorded)', 'next': 'the round-1 checkers read the draft'},
    {'id': 'round1', 'title': 'Round 1 checks', 'node': 'Round 1: section checks', 'role': 'checker', 'phases': ['section_check'],
     'refusals': [(1, 'evidence_gateway.py:section_check_problems')],
     'table': 'none (findings files only)', 'next': 'verify 1 applies the findings'},
    {'id': 'verify1', 'title': 'Verify 1 (dry)', 'node': 'Verify 1: dry, applies findings', 'role': 'worker', 'phases': ['verify'],
     'refusals': [(1, n) for n in ADD_CHECKS] + [(1, 'evidence_gateway.py:check_verifier'), (1, 'evidence_gateway.py:section_check_problems')],
     'table': 'none (a copy and a dry-run add)', 'next': 'round 2 checks the copy'},
    {'id': 'round2', 'title': 'Round 2 checks', 'node': 'Round 2: only sections that need it', 'role': 'checker', 'phases': ['section_check'],
     'refusals': [(1, 'evidence_gateway.py:section_check_problems')],
     'table': 'section_skips (the skips are logged)', 'next': 'verify 2 applies the round-2 findings'},
    {'id': 'verify2', 'title': 'Verify 2 (records)', 'node': 'Verify 2: records, held', 'role': 'worker', 'phases': ['verify'],
     'refusals': [(1, n) for n in ADD_CHECKS] + [(1, 'evidence_gateway.py:check_verifier'), (1, 'evidence_gateway.py:check_answer'),
                                                  (1, 'evidence_gateway.py:section_check_problems'), (1, 'evidence_gateway.py:authorise')],
     'table': 'add_log, answer_receipts, answer_verifiers', 'next': 'a reviewer releases, fixes, reasks or discards it'},
    {'id': 'review', 'title': 'Review', 'node': 'Review: release, fix, reask', 'role': 'reviewer',
     'phases': ['review_full', 'review_changed_lines', 'hold_clear'],
     'refusals': [(1, 'evidence_gateway.py:authorise'), (2, 'sentinel.py:check_large_releases'), (2, 'sentinel.py:check_hold_clears'),
                  (1, 'checker_holds.py:clear')],
     'table': 'review_receipts, ai_batch_review', 'next': 'a release publishes; a reask goes back to the writer with the findings'},
    {'id': 'audit', 'title': 'Random audit', 'node': 'Random audit (every Nth add)', 'role': 'checker', 'phases': ['audit'],
     'refusals': [(1, 'audits.py:verdict'), (1, 'audits.py:hold_all_state')],
     'table': 'audit_queue', 'next': 'a wrong verdict places a checker hold'},
    {'id': 'holds', 'title': 'Checker holds', 'node': 'Checker holds (employer level)', 'role': 'checker', 'phases': ['spot_check', 'large_check'],
     'refusals': [(1, 'checker_holds.py:hold'), (1, 'checker_holds.py:clear'), (2, 'CheckerHolds.ts:checker holds')],
     'table': 'checker_holds', 'next': 'the dev server refuses to start while one is open'},
    {'id': 'sentinel', 'title': 'Sentinel', 'node': 'Sentinel over all rows', 'role': None, 'phases': [],
     'refusals': [], 'table': 'server/cache/sentinel.json; the stop flag', 'next': 'a critical alert sets the stop flag'},
    {'id': 'rollback', 'title': 'Rollback', 'node': 'Rollback by run tag', 'role': None, 'phases': [],
     'refusals': [(1, 'rollback.py:plan'), (1, 'rollback.py:undo')], 'table': 'run_actions', 'next': 'undoes what it can; lists the rest'},
]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''


def _defs(path: Path) -> dict:
    """name -> the function, class or assignment node of a python file ({} when the file is missing)."""
    text = _read(path)
    if not text:
        return {}
    found: dict = {}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.setdefault(node.name, node)
    return found


def resolve_check(ref: str) -> dict:
    """A refusal check named FILE:FUNCTION, or a bare FUNCTION found in CHECK_FILES: its file and its first docstring line."""
    file, _, name = ref.rpartition(':') if ':' in ref else ('', '', ref)
    if file.endswith('.ts'):   # a dev start-up guardrail: named in the TypeScript file, which the dev server runs
        text = _read(SERVER_SCORECARD / file)
        found = bool(re.search(r"['\"`]" + re.escape(name) + r"['\"`]", text))
        return {'name': name, 'file': file, 'reason': 'a dev start-up guardrail, named in the TypeScript file' if found else 'not found',
                'found': found}
    files = [file] if file else CHECK_FILES
    for candidate in files:
        node = _defs(HERE / candidate).get(name)
        if node is not None:
            doc = (ast.get_docstring(node) or '').strip().split('\n')[0].strip()
            return {'name': name, 'file': candidate, 'reason': doc[:220] or '(no docstring: the function is the reference)', 'found': True}
    return {'name': name, 'file': file, 'reason': 'not found in the checked files (renamed or removed)', 'found': False}


def med(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 2) if values else None


def parse_workflow(text: str) -> dict:
    """What a re-record workflow file says: its stage comments, its phase titles and details, its agent types and models."""
    return {
        'stages': [s.strip() for s in re.findall(r'^\s*//\s*Stage \d+: (.+)$', text, re.M)],
        'phases': [{'title': t, 'detail': d} for t, d in re.findall(r"\{\s*title: '([^']+)',\s*detail: '([^']+)'", text)],
        'models': sorted(set(re.findall(r"model: '([^']+)'", text))),
        'agentTypes': sorted(set(re.findall(r"'(scoring-[a-z]+|vibe-reader)'", text))),
        'parallelChecks': 'parallel(' in text,
        'pipeline': 'pipeline(' in text,
        'packetFlag': '--packet' in text,
        'renderPrompt': (re.search(r"'(Run exactly this one command[^']*)'", text) or [None, ''])[1],
        'renderCommands': sorted(set(re.findall(r"render-(plan|next)", text))),
        'description': (re.search(r"description: '([^']+)'", text) or [None, ''])[1],
        'batchSize': int(m.group(1)) if (m := re.search(r'batch of about (\d+)', text)) else None,
    }


PHASE_LINE = re.compile(r'^(\w+): role (\w+), gated commands (.+), sha256 ([0-9a-f]+)$', re.M)


def parse_phase_list(text: str) -> list:
    """The `manual.py list` lines: phase, role, the gated commands it may run, the manual's sha256."""
    return [{'phase': m[0], 'role': m[1], 'gated': [] if m[2].strip() == 'none' else [g.strip() for g in m[2].split(',') if g.strip()],
             'sha': m[3][:12]} for m in PHASE_LINE.findall(text)]


def phase_title(text: str) -> str:
    """The description in a phase file's first heading: `# Phase x: description (role: r)`."""
    head = (text.strip().split('\n') or [''])[0]
    m = re.match(r'^# Phase \w+: (.+?)(?: \(role: \w+\))?$', head)
    return m.group(1) if m else head.lstrip('# ').strip()


def section_names(text: str) -> list:
    """The sections a section check names: its `## section X` headings, in order."""
    return re.findall(r'^## section (\w+)', text, re.M)


def parse_agent_file(text: str) -> dict:
    """A .claude/agents definition: its name, its tools, its model when it sets one, and the phases its description names."""
    front = text.split('---', 2)[1] if text.startswith('---') and text.count('---') >= 2 else ''
    field = lambda key: (re.search(rf'^{key}: (.+)$', front, re.M) or [None, ''])[1].strip()  # noqa: E731
    desc = field('description')
    phases = (re.search(r'phases: ([^)]+)\)', desc) or [None, ''])[1]
    return {'name': field('name'), 'tools': field('tools'), 'model': field('model') or None,
            'phases': [p.strip() for p in re.split(r',| or ', phases) if p.strip()], 'description': desc}


PACKET_ITEM = re.compile(r'^    (\d)\. (.+)$', re.M)


def parse_packet_items(docstring: str) -> list:
    """The numbered parts of a packet, from the packet builder's docstring (its first numbered list)."""
    return [m[1].strip()[:240] for m in PACKET_ITEM.findall(docstring)][:6]


def target_per_hour(docstring: str):
    m = re.search(r'target about (\d+) employers an hour', docstring)
    return int(m.group(1)) if m else None


JOURNAL_BATCH = re.compile(r'^- (rr-[\w.-]+) \((wf_[\w-]+)(?:, ~?([\d.]+)M tokens)?(?:, ~([\d.]+)M an employer)?\): (\d+) of (\d+) recorded', re.M)


def parse_journal_batches(text: str) -> list:
    """The batch results the journal records: tag, workflow id, tokens (millions) and tokens an employer (millions), recorded of keys."""
    rows = []
    for tag, wf, tokens, per, recorded, keys in JOURNAL_BATCH.findall(text):
        tokens_m = float(tokens) if tokens else None
        per_m = float(per) if per else (round(tokens_m / int(keys), 2) if tokens_m and int(keys) else None)
        rows.append({'tag': tag, 'workflow': wf, 'tokensM': tokens_m, 'tokensPerEmployerM': per_m, 'recorded': int(recorded), 'keys': int(keys)})
    return rows


def paragraphs_with(text: str, needles: tuple, limit: int = 700) -> list:
    """The blank-line-separated paragraphs of a document that hold one of NEEDLES, trimmed to LIMIT characters."""
    out = []
    for block in re.split(r'\n\s*\n', text):
        flat = ' '.join(block.split())
        if any(n in flat for n in needles):
            out.append(flat[:limit] + (' ...' if len(flat) > limit else ''))
    return out


def parse_guardrail_check_rows(text: str) -> list:
    """The rule checks' rows of guardrails.md's line-2 table: name, severity, what fails."""
    return [{'name': m[0], 'severity': m[1], 'fails': m[2].strip()} for m in re.findall(r'^\| `(\w+)` \| (critical|alert) \| (.+?) \|$', text, re.M)]


def parse_sentinel_doc(docstring: str) -> list:
    """The invariant lines of the sentinel's docstring: severity, name, what fails (continuation lines are joined)."""
    rows: list = []
    for line in docstring.split('\n'):
        m = re.match(r'^\s+(critical|alert)\s+(\w+)\s+(.+)$', line)
        if m:
            rows.append({'severity': m.group(1), 'name': m.group(2), 'fails': m.group(3).strip()})
        elif rows and line.strip() and line.startswith(' ' * 37):
            rows[-1]['fails'] += ' ' + line.strip()
    return rows


def parse_owner_items(text: str) -> list:
    """The owner decisions the morning file asks for: its numbered bold items and its `##` decisions."""
    items = [{'title': m[0].strip(), 'text': ' '.join(m[1].split())[:260]} for m in re.findall(r'^\d+\. \*\*(.+?)\*\*(.*?)(?=^\d+\. |^## |\Z)', text, re.M | re.S)]
    items += [{'title': h.strip(), 'text': ''} for h in re.findall(r'^## (.+)$', text, re.M)]
    return items


def parse_rollback_doc(docstring: str) -> list:
    """What an undo does, per action: the lines between `What an undo does` and `Idempotent`, as written."""
    part = docstring.split('What an undo does', 1)[-1].split('Idempotent', 1)[0]
    return [' '.join(line.split()) for line in part.split('\n') if line.strip()][1:]


def size_summary(rows: list) -> list:
    """rows (phase, bytes, pages) -> per phase: count, median, min and max bytes, median pages."""
    by: dict = {}
    for phase, size, pages in rows:
        by.setdefault(phase, []).append((size, pages))
    out = []
    for phase, values in sorted(by.items()):
        sizes = [s for s, _ in values]
        out.append({'phase': phase, 'n': len(sizes), 'medianBytes': int(statistics.median(sizes)), 'minBytes': min(sizes),
                    'maxBytes': max(sizes), 'medianPages': med([p for _, p in values])})
    return out


def timing_summary(agents: list, employers: list) -> dict:
    """run_report's timing agents and employers -> per phase: count, median tool calls, median minutes; per employer medians."""
    by: dict = {}
    for a in agents:
        by.setdefault(a['phase'], []).append(a)
    phases = {p: {'agents': len(v), 'medianToolCalls': med([x['tool_calls'] for x in v]),
                  'medianMinutes': med([x['minutes'] for x in v])} for p, v in by.items() if p}
    return {'phases': phases, 'employers': len(employers),
            'medianToolCallsPerEmployer': med([e['tool_calls'] for e in employers]),
            'medianMinutesPerEmployer': med([e['minutes'] for e in employers]),
            'medianAgentMinutesPerEmployer': med([e['agent_minutes'] for e in employers])}


def phase_medians(timings: list) -> dict:
    """The per-phase medians over several batch runs' agents (each run's agents are kept in its own list)."""
    pooled: dict = {}
    for t in timings:
        for p, rec in t.get('phases', {}).items():
            pooled.setdefault(p, {'agents': 0, 'calls': [], 'minutes': []})
            pooled[p]['agents'] += rec['agents']
            pooled[p]['calls'].append(rec['medianToolCalls'])
            pooled[p]['minutes'].append(rec['medianMinutes'])
    return {p: {'agents': v['agents'], 'medianToolCalls': med(v['calls']), 'medianMinutes': med(v['minutes'])} for p, v in pooled.items()}


def _query(db, sql: str, args=()) -> list:
    return db.execute(sql, args).fetchall()


def latest_batch_tags(db, n: int = BATCH_TAGS_SHOWN) -> list:
    """The latest batch runs (run tags like rr-batch*) by their last session start: tag, sessions, employers, first and last start."""
    rows = _query(db, "SELECT run_tag, COUNT(*), COUNT(DISTINCT subject), MIN(started_at_ms), MAX(started_at_ms) FROM sessions "
                      "WHERE run_tag LIKE ? GROUP BY run_tag ORDER BY MAX(started_at_ms) DESC LIMIT ?", (BATCH_TAG_LIKE, n))
    return [{'tag': r[0], 'sessions': r[1], 'employers': r[2], 'firstMs': r[3], 'lastMs': r[4]} for r in rows]


def packet_rows(db) -> list:
    """(phase, bytes, pages) of every packet a render wrote (packet_renders), the phase from its session."""
    out = []
    for params, phase in _query(db, "SELECT r.params, s.phase FROM packet_renders r LEFT JOIN sessions s ON s.session = r.session"):
        try:
            data = json.loads(params)
        except ValueError:
            continue
        pk = data.get('packet') or {}
        if pk.get('bytes'):
            out.append((phase or data.get('phase') or '', int(pk['bytes']), pk.get('pages')))
    return out


def batch_measures(ev, tag_rows: list) -> list:
    """Per latest batch run: run_report's timing (tool calls and minutes), the adds it recorded and refused, the span of its sessions
    (first to last session start) and the throughput that span gives (employers an hour)."""
    import run_report as RR
    out = []
    for row in tag_rows:
        timing = RR.timing(row['tag'])
        summary = timing_summary(timing['agents'], timing['employers'])
        counts = dict(_query(ev, 'SELECT a.outcome, COUNT(*) FROM add_log a JOIN sessions s ON s.session = a.session '
                                 'WHERE s.run_tag = ? AND a.dry = 0 GROUP BY a.outcome', (row['tag'],)))
        # The span runs from the first session's start to the last session's end (its start plus its agent minutes, as run_report
        # times it; a transcript's first stamp is taken as the start, so the end is an estimate of a few seconds).
        starts = dict(_query(ev, 'SELECT session, started_at_ms FROM sessions WHERE run_tag = ?', (row['tag'],)))
        ends = [starts[a['session']] + a['minutes'] * 60_000 for a in timing['agents']
                if a['session'] in starts and a['minutes'] is not None]
        first = min(starts.values()) if starts else None
        span_min = (max(ends) - first) / 60_000 if ends and first is not None else None
        out.append({**row, 'timing': summary, 'recorded': int(counts.get('held', 0)), 'refused': int(counts.get('refused', 0)),
                    'spanMinutes': round(span_min, 1) if span_min else None,
                    'perHour': round(row['employers'] / (span_min / 60), 1) if span_min and span_min > 0 else None})
    return out


def live_counts(ev, cache, queue) -> dict:
    """The live counts of the stack: hand adds (recorded and held, refused, dry runs), review receipts, the company review table,
    the audits, the holds, the suspensions, the queue and the claims."""
    adds = {(o, d): n for o, d, n in _query(ev, 'SELECT outcome, dry, COUNT(*) FROM add_log GROUP BY outcome, dry')}
    reviews = dict(_query(ev, 'SELECT kind, COUNT(*) FROM review_receipts GROUP BY kind'))
    audits = dict(_query(ev, 'SELECT status, COUNT(*) FROM audit_queue GROUP BY status'))
    company = dict(_query(cache, "SELECT status, COUNT(*) FROM ai_batch_review WHERE task = 'company-ai' GROUP BY status"))
    return {
        'recorded': adds.get(('held', 0), 0), 'refused': adds.get(('refused', 0), 0),
        'dryRuns': sum(n for (o, d), n in adds.items() if d),
        'reviews': {k: int(v) for k, v in reviews.items()},
        'audits': {k: int(v) for k, v in audits.items()},
        'company': {k: int(v) for k, v in company.items()},
        'holdsOpen': _query(cache, 'SELECT COUNT(*) FROM checker_holds WHERE cleared_at_ms IS NULL')[0][0],
        'suspensionsOpen': _query(ev, 'SELECT COUNT(*) FROM agent_suspensions WHERE cleared_at_ms IS NULL')[0][0],
        'queueRows': _query(queue, 'SELECT COUNT(*) FROM scoring_queue')[0][0],
        'claimRows': _query(queue, 'SELECT COUNT(*) FROM claims')[0][0],
        'thresholdAuditEveryN': _threshold(cache, 'audit_every_n'),
    }


def _threshold(cache, name: str):
    row = _query(cache, 'SELECT value FROM guardrail_thresholds WHERE check_name = ?', (name,))
    return row[0][0] if row else None


def _ro_or_none(path: Path):
    try:
        return ro(path)
    except sqlite3.Error:
        return None


def collect_agent_stack() -> dict:
    """The agent stack, read from its files and databases (see the block's comment). Each source that cannot be read is named in
    `problems` and its part of the page says so; nothing is typed in."""
    import rule_registry as RR_RULES
    import agent_hook
    problems: list = []
    v2 = _read(WORKFLOW_DIR / 'rerecord_batch_v2.js')
    v1 = _read(WORKFLOW_DIR / 'rerecord_batch.js')
    try:
        listed = subprocess.run([sys.executable, str(HERE / 'manual.py'), 'list'], capture_output=True, text=True, timeout=120, cwd=ROOT).stdout
    except (subprocess.SubprocessError, OSError) as error:
        listed = ''
        problems.append(f'manual.py list: {error}')
    phases = parse_phase_list(listed)
    for row in phases:
        row['title'] = phase_title(_read(MANUAL_DIR / f"{row['phase']}.md"))
    perms = json.loads(_read(MANUAL_DIR / 'permissions.json') or '{}')
    hook = {role: {script: sorted(cmds) for script, cmds in rules.items()} for role, rules in agent_hook.ROLE_RULES.items()}
    agents = {}
    for path in sorted(AGENT_FILE_DIR.glob('*.md')):
        info = parse_agent_file(_read(path))
        agents[info['name'] or path.stem] = {**info, 'file': f'.claude/agents/{path.name}'}
    manual_text = _read(HERE / 'manual.py')
    chunk = re.search(r'^CHUNK_ITEMS = (\d+)', manual_text, re.M)
    boot = re.search(r"^BOOTSTRAP = '(.+)'$", manual_text, re.M)
    sections = section_names(_read(MANUAL_DIR / 'section_check.md'))
    skip_rule = (ast.get_docstring(_defs(HERE / 'section_changes.py').get('round2_skips')) or '').split('\n')[0]
    packets_doc = ast.get_docstring(ast.parse(_read(HERE / 'packets.py'))) or ''
    sentinel_doc = ast.get_docstring(ast.parse(_read(HERE / 'sentinel.py'))) or ''
    rollback_doc = ast.get_docstring(ast.parse(_read(HERE / 'rollback.py'))) or ''
    guard_md = _read(ROOT / 'guardrails.md')
    morning = _read(MORNING_MD)
    workflow = {'v2': parse_workflow(v2), 'v1': parse_workflow(v1)}
    # Live state: the evidence database (read only), the cache, the queue, the batch runs, the sentinel's last result.
    ev, cache, queue = _ro_or_none(EVIDENCE_DB), _ro_or_none(CACHE_DB), _ro_or_none(RANKS_DB)
    live = {}
    batches: list = []
    packets: list = []
    if ev is not None and cache is not None and queue is not None:
        try:
            live = live_counts(ev, cache, queue)
        except sqlite3.Error as error:
            problems.append(f'live counts: {error}')
        try:
            batches = batch_measures(ev, latest_batch_tags(ev))
        except Exception as error:   # the timing reads transcripts; a failure is named, never hidden
            problems.append(f'run timing: {type(error).__name__}: {error}')
        packets = packet_rows(ev)
    else:
        problems.append('a database could not be opened read only (the live counts are missing)')
    journal = parse_journal_batches(_read(JOURNAL_MD))
    timing_all = [b['timing'] for b in batches]
    phase_stats = phase_medians(timing_all)
    sizes = {row['phase']: row for row in size_summary(packets)}
    try:
        sentinel_now = json.loads(_read(SENTINEL_JSON) or '{}')
    except ValueError:
        sentinel_now = {}
    rules = RR_RULES.RULES
    rule_rows = []
    for rule in rules:
        rule_rows.append({'id': rule['id'], 'rule': rule['rule'], 'source': rule.get('source', ''),
                          'l1': [{'kind': e['kind'], 'name': e['name'], 'file': e['file'], 'test': e['test'].split('::', 1)[-1]}
                                 for e in rule['enforcers'] if e['line'] == 1],
                          'l2': [{'kind': e['kind'], 'name': e['name'], 'file': e['file'], 'test': e['test'].split('::', 1)[-1]}
                                 for e in rule['enforcers'] if e['line'] == 2],
                          'second': rule.get('second_line1', '')})
    enforcers = [e for r in rules for e in r['enforcers']]
    gaps = {'rules': len(rules), 'enforcers': len(enforcers),
            'matchedByName': sum(1 for e in enforcers if e['kind'] in ('ts', 'guardrail')),
            'secondLine1Rules': sum(1 for r in rules if r.get('second_line1')),
            'problems': RR_RULES.problems()}
    limits = paragraphs_with(guard_md, ('**Limit', 'Not done (open)', 'Limits and open items', '**Limits, stated', '**Limits.**'))
    guard_checks = parse_guardrail_check_rows(guard_md)
    sentinel_checks = parse_sentinel_doc(sentinel_doc)
    owner = parse_owner_items(morning)
    packet_items = parse_packet_items(packets_doc)
    rollback_lines = parse_rollback_doc(rollback_doc)
    live_checks = {c.get('name'): c for c in sentinel_now.get('checks', []) if isinstance(c, dict)}
    stages = []
    for spec in STAGE_SPECS:
        stages.append(stage_view(spec, perms, hook, agents, phases, workflow['v2'], sizes, phase_stats, sections, chunk, boot,
                                 live, skip_rule, sentinel_checks, live_checks, sentinel_now))
    return {
        'asOf': now_iso(), 'problems': problems, 'workflow': workflow, 'manualVersion': _read(MANUAL_DIR / 'VERSION').strip(),
        'phases': phases, 'hook': hook, 'agents': agents, 'stages': stages, 'sections': sections,
        'chunkItems': int(chunk.group(1)) if chunk else None, 'bootstrap': boot.group(1) if boot else '',
        'packetItems': packet_items, 'packetSizes': list(sizes.values()), 'targetPerHour': target_per_hour(packets_doc),
        'rollback': rollback_lines, 'sentinelChecks': sentinel_checks, 'guardrailChecks': guard_checks,
        'sentinelNow': {k: sentinel_now.get(k) for k in ('time', 'critical', 'alerts', 'stopped', 'hold_all')} if sentinel_now else {},
        'live': live, 'batches': batches, 'journal': journal, 'rules': rule_rows, 'gaps': gaps,
        'limits': limits, 'owner': owner, 'phaseStats': phase_stats,
        'auditEvery': live.get('thresholdAuditEveryN'),
        'versions': {'manual': _read(MANUAL_DIR / 'VERSION').strip(), 'packets': re.search(r"PACKET_VERSION = '([\d.]+)'", _read(HERE / 'packets.py')).group(1)
                     if re.search(r"PACKET_VERSION = '([\d.]+)'", _read(HERE / 'packets.py')) else None},
    }


def stage_view(spec, perms, hook, agents, phases, wf, sizes, phase_stats, sections, chunk, boot, live, skip_rule, sentinel_checks,
               live_checks, sentinel_now) -> dict:
    """One stage of the batch, as the page shows it: its agent, its prompt or packet, its hook's commands, the checks that can refuse
    it, what it writes and what it measured. Every field is read from the stack's files (the arguments) except the stage's own
    order and wording in STAGE_SPECS."""
    role = spec['role']
    phase_rows = {p['phase']: p for p in phases}
    agent_type = ROLE_AGENT.get(role) if role else None
    agent = agents.get(agent_type) if agent_type else None
    model = ', '.join(wf['models']) or 'not set'
    if role:
        commands = [f'{script} {" ".join(cmds)}' for script, cmds in hook.get(role, {}).items()]
        allowed = 'the hook (agent_hook.ROLE_RULES, role ' + role + '): ' + '; '.join(commands) if commands else 'nothing'
    elif spec['id'] == 'render':
        allowed = 'no hook: the prompt names one command per step (manual.py render-plan or render-next)'
    else:
        coord = perms.get('roles', {}).get('coordinator', {})
        allowed = ('no hook: the coordinator\'s session (permissions.json, role coordinator: reads ' + ', '.join(coord.get('read', [])) +
                   '; writes ' + ', '.join(coord.get('write', [])) + '); bulk commands need the coordinator token') if coord else 'not recorded'
    if agent:
        agent_line = f'{agent_type} ({agent["file"]}), tools {agent["tools"]}; model {model} (set by the workflow)'
    elif spec['id'] == 'render':
        agent_line = f'a general agent the workflow starts for one command (no agent type), model {model}; prompt: "{wf["renderPrompt"]}"'
    else:
        agent_line = 'no agent: the coordinator\'s own session or a command it runs'
    phase_lines = []
    for p in spec['phases']:
        row = phase_rows.get(p, {})
        phase_lines.append(f'{p} (role {row.get("role", "?")}): {row.get("title", "")}; gated commands: '
                           + (', '.join(row.get('gated', [])) or 'none'))
    packet = None
    for p in spec['phases']:
        if p in sizes:
            packet = {'phase': p, **sizes[p]}
            break
    if packet:
        prompt_line = (f'packet ({packet["phase"]}): {packet["n"]} measured, median {packet["medianBytes"] // 1000} KB '
                       f'(range {packet["minBytes"] // 1000} to {packet["maxBytes"] // 1000} KB), median {packet["medianPages"]} pages; '
                       'the agent reads it page by page')
    elif spec['phases']:
        prompt_line = f'prompt: the bootstrap line "{boot}"; the phase text comes from manual.py show (no packet measured for this phase)'
    else:
        prompt_line = 'no prompt'
    checks = []
    for line, ref in spec['refusals']:
        info = resolve_check(ref)
        checks.append({**info, 'line': line})
    writes = []
    if role:
        writes += perms.get('roles', {}).get(role, {}).get('write', [])
    for p in spec['phases']:
        writes += perms.get('phases', {}).get(p, {}).get('write', [])
    measured = []
    for p in spec['phases']:
        if p in phase_stats:
            rec = phase_stats[p]
            measured.append(f'{p}: {rec["agents"]} agent session(s) in the latest runs; median {rec["medianToolCalls"]} tool calls and '
                            f'{rec["medianMinutes"]} min each')
    sub = {'claim': f'keys, a batch of about {wf.get("batchSize") or "?"}',
           'render': 'render-plan, then render-next for each step',
           'writer': 'full re-record, then a dry check',
           'round1': f'{len(sections)} section checkers; chunks over {chunk.group(1) if chunk else "?"} items',
           'verify1': 'dry: the findings applied to a copy',
           'round2': 'only the sections that need it',
           'verify2': 'records the draft, held for review',
           'review': 'release, fix, reask or discard',
           'audit': f'every {live.get("thresholdAuditEveryN") or "?"}th add, chosen by code',
           'holds': 'an employer-level hold; blocks the dev start',
           'sentinel': 'every invariant; a critical alert stops the batch',
           'rollback': 'undo a run by its tag'}[spec['id']]
    if spec['id'] == 'round2':
        measured.append('skip rule: ' + skip_rule)
    if spec['id'] == 'sentinel':
        measured = [f'last run {sentinel_now.get("time", "never")}; critical now: {", ".join(sentinel_now.get("critical", []) or []) or "none"}; '
                    f'stop flag {"set" if sentinel_now.get("stopped") else "clear"}']
    return {'id': spec['id'], 'title': spec['title'], 'node': spec['node'], 'sub': sub, 'agent': agent_line,
            'phases': phase_lines, 'prompt': prompt_line, 'allowed': allowed, 'checks': checks, 'writes': sorted(set(writes)),
            'table': spec['table'], 'next': spec['next'], 'measured': measured or ['not measured: this stage is not an agent session '
                                                                                   'in run_report\'s timing'],
            'tokens': 'not measured per stage (run_report --timing counts tool calls and minutes); the batch table has tokens'}


def _wrap(text: str, width: int = 27, lines: int = 2) -> list:
    words, out, cur = text.split(), [], ''
    for word in words:
        if len(cur) + len(word) + (1 if cur else 0) <= width:
            cur = f'{cur} {word}'.strip()
        else:
            out.append(cur)
            cur = word
    if cur:
        out.append(cur)
    if len(out) > lines:
        out = out[:lines - 1] + [out[lines - 1][:width - 3] + '...']
    return out


def flow_svg(stages: list, wide: bool) -> str:
    """The batch as an inline SVG: a snake of two rows of six (wide), or one column (narrow, phones). Each box links to its panel."""
    n = len(stages)
    if wide:
        w, h, gx, gy, pad, cols = 178, 92, 40, 60, 14, 6
        pos = []
        for i in range(n):
            row, col = divmod(i, cols)
            col = col if row == 0 else cols - 1 - col
            pos.append((pad + col * (w + gx), pad + row * (h + gy)))
        width = pad * 2 + cols * w + (cols - 1) * gx
        height = pad * 2 + 2 * h + gy
        marker = 'arrW'
        arrows = []
        for i in range(n - 1):
            (ax, ay), (bx, by) = pos[i], pos[i + 1]
            if ay == by:   # same row: across, in the row's direction
                x1, x2 = (ax + w, bx) if bx > ax else (ax, bx + w)
                arrows.append(f'<path class="fa" d="M{x1} {ay + h / 2} L{x2} {by + h / 2}" marker-end="url(#{marker})"/>')
            else:          # down to the second row, same column
                arrows.append(f'<path class="fa" d="M{ax + w / 2} {ay + h} L{bx + w / 2} {by}" marker-end="url(#{marker})"/>')
    else:
        w, h, gy, pad = 320, 60, 22, 20
        pos = [(pad, pad + i * (h + gy)) for i in range(n)]
        width = w + pad * 2
        height = pad * 2 + n * h + (n - 1) * gy
        marker = 'arrN'
        arrows = [f'<path class="fa" d="M{pos[i][0] + w / 2} {pos[i][1] + h} L{pos[i + 1][0] + w / 2} {pos[i + 1][1]}" '
                  f'marker-end="url(#{marker})"/>' for i in range(n - 1)]
    boxes = []
    for (x, y), stage in zip(pos, stages):
        lines = _wrap(stage['sub'], 30 if not wide else 27)
        sub_svg = ''.join(f'<text class="s" x="{x + 12}" y="{y + (44 if wide else 42) + k * 15}">{E(line)}</text>' for k, line in enumerate(lines))
        boxes.append(f'<a href="#stage-{E(stage["id"])}" aria-label="{E(stage["node"])}"><g class="fn">'
                     f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10"/>'
                     f'<text class="t" x="{x + 12}" y="{y + (24 if wide else 22)}">{E(stage["node"])}</text>{sub_svg}</g></a>')
    return (f'<svg class="flow-{"wide" if wide else "narrow"}" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="The batch: {n} stages in order">'
            f'<defs><marker id="{marker}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path class="arr" d="M0,0 L10,5 L0,10 z"/></marker></defs>'
            + ''.join(arrows) + ''.join(boxes) + '</svg>')


AGENT_CSS = """
.flowwrap{margin:8px 0 14px}
.flow-narrow{display:none;width:100%;max-width:420px;height:auto;margin:0 auto}
.flow-wide{width:100%;height:auto}
@media (max-width:640px){.flow-wide{display:none}.flow-narrow{display:block}}
.fn rect{fill:var(--card);stroke:var(--accent);stroke-width:1.4}
.fn:hover rect{stroke-width:2.6}
.fn .t{fill:var(--fg);font-size:14px;font-weight:650;font-family:inherit}
.fn .s{fill:var(--muted);font-size:11.5px;font-family:inherit}
.fa{stroke:var(--muted);stroke-width:1.6;fill:none}
.arr{fill:var(--muted)}
a:has(> .fn){cursor:pointer}
details.stage{border:1px solid var(--line);border-radius:8px;padding:6px 12px;margin:8px 0;background:var(--bg)}
details.stage>summary{cursor:pointer;font-weight:650;padding:4px 0}
details.stage>summary .muted{font-weight:400;font-size:13px}
.kv{display:grid;grid-template-columns:minmax(120px,190px) 1fr;gap:6px 14px;font-size:13.5px;margin:8px 0 6px}
.kv dt{color:var(--muted)}
.kv dd{margin:0;overflow-wrap:anywhere}
.kv ul{margin:0;padding-left:18px}
@media (max-width:560px){.kv{grid-template-columns:1fr}.kv dt{margin-top:8px;font-weight:600}}
.kv code{font-size:12.5px;overflow-wrap:anywhere}
.lineno{display:inline-block;min-width:44px;font-size:11.5px;color:var(--muted)}
.wbox{border:1px dashed var(--line);border-radius:8px;padding:6px 10px;margin:8px 0}
"""

AGENT_JS = """(function(){
  function openFromHash(){
    var id = location.hash.slice(1); if (!id) return;
    var el = document.getElementById(id);
    while (el) { if (el.tagName === 'DETAILS') el.open = true; el = el.parentElement; }
    var target = document.getElementById(id); if (target) target.scrollIntoView({block: 'start'});
  }
  window.addEventListener('hashchange', openFromHash);
  openFromHash();
})();"""


def _code(text) -> str:
    return f'<code>{E(str(text))}</code>'


def _list(items, empty: str = 'none') -> str:
    items = [i for i in items if i not in (None, '')]
    return '<ul>' + ''.join(f'<li>{i}</li>' for i in items) + '</ul>' if items else f'<span class="muted">{E(empty)}</span>'


def stage_panel(stage: dict) -> str:
    checks = []
    for c in stage['checks']:
        status = '' if c['found'] else ' <span class="muted">(not found: renamed or removed)</span>'
        checks.append(f'<span class="lineno">line {c["line"]}</span>{_code(c["name"])} <span class="muted">{E(c["file"])}</span>: '
                      f'{E(c["reason"])}{status}')
    return (f'<details class="stage" id="stage-{E(stage["id"])}"><summary>{E(stage["title"])} '
            f'<span class="muted">- {E(stage["sub"])}</span></summary><dl class="kv">'
            f'<dt>Agent</dt><dd>{E(stage["agent"])}</dd>'
            f'<dt>Phase</dt><dd>{_list([E(p) for p in stage["phases"]], "no manual phase: the coordinator runs it")}</dd>'
            f'<dt>Packet or prompt</dt><dd>{E(stage["prompt"])}</dd>'
            f'<dt>Commands its hook allows</dt><dd>{E(stage["allowed"])}</dd>'
            f'<dt>Checks that can refuse</dt><dd>{_list(checks, "none of its own (it is checked by the next stage)")}</dd>'
            f'<dt>Writes</dt><dd>{_list([_code(w) for w in stage["writes"]] + [E(stage["table"])], "nothing on disk")}</dd>'
            f'<dt>Read next by</dt><dd>{E(stage["next"])}</dd>'
            f'<dt>Measured (latest batch runs)</dt><dd>{_list([E(m) for m in stage["measured"]])}</dd>'
            f'<dt>Tokens</dt><dd class="muted">{E(stage["tokens"])}</dd>'
            '</dl></details>')


def _count(d: dict, key: str) -> int:
    return int((d or {}).get(key, 0))


def agent_stack_html(st: dict) -> str:
    title = 'Agent stack'
    if not st or st.get('error'):
        return section('agent-stack', title, 'Source: agent/workflows, agent/manual, python/agent_hook.py and the databases.',
                       f'<p>The agent stack could not be read: {E((st or {}).get("error", "not collected"))}.</p>')
    flow_nodes = st['stages']
    wf = st['workflow']['v2']
    live = st['live']
    review = live.get('reviews', {})
    company = live.get('company', {})
    audits = live.get('audits', {})
    tiles = ''.join([
        tile('recorded (held for review)', fmt(live.get('recorded', 0)), f'{fmt(live.get("refused", 0))} refused at add'),
        tile('released (hand answers)', fmt(_count(review, 'release')), f'{fmt(_count(review, "fix"))} fixed, {fmt(_count(review, "reask"))} reasked'),
        tile('company answers: held, reasked', f'{fmt(_count(company, "held"))}, {fmt(_count(company, "reasked"))}',
             f'{fmt(_count(company, "released"))} released (review table)'),
        tile('audits (open, ok, wrong)', f'{fmt(_count(audits, "open"))}, {fmt(_count(audits, "ok"))}, {fmt(_count(audits, "wrong"))}',
             f'every {st.get("auditEvery") or "?"}th add'),
        tile('checker holds open', fmt(live.get('holdsOpen', 0)), f'{fmt(live.get("suspensionsOpen", 0))} suspensions open'),
        tile('queue and claims', f'{fmt(live.get("queueRows", 0))}, {fmt(live.get("claimRows", 0))}', 'scoring queue rows, claims'),
    ])
    target = st.get('targetPerHour') or 60
    batch_rows = []
    for b in st['batches']:
        tm = b['timing']
        journal_row = next((j for j in st['journal'] if j['tag'] == b['tag']), None)
        per_emp_tokens = journal_row['tokensPerEmployerM'] if journal_row else None
        batch_rows.append([E(b['tag']), fmt(b['employers']), fmt(b['recorded']), fmt(b['refused']),
                           tm['medianMinutesPerEmployer'] if tm['medianMinutesPerEmployer'] is not None else 'not measured',
                           tm['medianToolCallsPerEmployer'] if tm['medianToolCallsPerEmployer'] is not None else 'not measured',
                           f'{per_emp_tokens} M' if per_emp_tokens else 'not in the journal',
                           b['perHour'] if (b['perHour'] is not None and b['recorded'] + b['refused']) else 'n/a (no real add)',
                           f'{round(100 * b["perHour"] / target)}%' if (b['perHour'] and b['recorded'] + b['refused']) else 'n/a'])
    batch_tbl = (table(['run tag', 'employers', 'recorded', 'refused', 'median min per employer', 'median tool calls per employer',
                        'tokens per employer', 'employers an hour (span)', f'share of the {target} an hour target'], batch_rows)
                 if batch_rows else '<p class="muted">No batch run is in the sessions table yet.</p>')
    journal_tbl = table(['run tag (journal)', 'workflow', 'tokens (millions)', 'tokens per employer (millions)', 'recorded of keys'],
                        [[E(j['tag']), E(j['workflow']), j['tokensM'] if j['tokensM'] is not None else 'not recorded',
                          j['tokensPerEmployerM'] if j['tokensPerEmployerM'] is not None else 'not recorded',
                          f'{j["recorded"]} of {j["keys"]}'] for j in st['journal']][-8:]) if st['journal'] else ''
    phase_rows = [[E(p['phase']), E(p['role']), E(p['title']), E(', '.join(p['gated']) or 'none'), _code(p['sha'])] for p in st['phases']]
    hook_rows = [[E(role), E('; '.join(f'{script} {" ".join(cmds)}' for script, cmds in rules.items()))] for role, rules in st['hook'].items()]
    rule_rows = []
    for r in st['rules']:
        l1 = '<br>'.join(f'{_code(e["name"])} <span class="muted">{E(e["file"])}</span>' for e in r['l1']) or 'none'
        l2 = '<br>'.join(f'{_code(e["name"])} <span class="muted">{E(e["file"])}</span>' for e in r['l2']) or 'none'
        rule_rows.append([E(r['id']), E(r['rule']), l1, l2 + (f'<br><span class="muted">second line-1: {E(r["second"])}</span>' if r['second'] else '')])
    gaps = st['gaps']
    registry_problems = gaps.get('problems') or []
    checks_rows = [[_code(c['name']), E(c['severity']), E(c['fails'])] for c in st['guardrailChecks']]
    sentinel_rows = [[_code(c['name']), E(c['severity']), E(c['fails'])] for c in st['sentinelChecks']]
    live_sentinel = st['sentinelNow']
    limits = ''.join(f'<li>{E(p)}</li>' for p in st['limits'])
    owner = ''.join(f'<li><strong>{E(o["title"])}</strong>{(" - " + E(o["text"])) if o["text"] else ""}</li>' for o in st['owner'])
    packet_items = ''.join(f'<li>{E(p)}</li>' for p in st['packetItems'])
    rollback = ''.join(f'<li>{E(r)}</li>' for r in st['rollback'])
    wf_phases = ''.join(f'<li><strong>{E(p["title"])}</strong>: {E(p["detail"])}</li>' for p in wf['phases'])
    problems_html = (f'<p class="muted">Some sources could not be read: {E("; ".join(st["problems"]))}.</p>' if st['problems'] else '')
    intro = ('<p>The process one batch of employers goes through, read from the files that run it (the workflow, the manual, the hook, the agent '
             'definitions, the packet builder, the checks, the sentinel, the journal and the databases). Tap a box in the diagram, or open a '
             'panel below. Each panel says which agent runs the stage, what its packet holds and how big it is, the commands its hook allows, '
             'the checks that can refuse it, what it writes and what it measured.</p>')
    flow = (f'<div class="flowwrap">{flow_svg(flow_nodes, True)}{flow_svg(flow_nodes, False)}</div>')
    wf_block = (f'<details class="stage"><summary>The workflow file <span class="muted">- {E(wf["description"])}</span></summary>'
                f'<p class="muted">Stages, from its comments: {E(" / ".join(wf["stages"]))}. Each agent is started with model '
                f'{E(", ".join(wf["models"]) or "not set")} and {"checkers run in parallel" if wf["parallelChecks"] else "one at a time"}; '
                f'keys run as a pipeline: {"yes" if wf["pipeline"] else "no"}; packets: {"yes (--packet)" if wf["packetFlag"] else "no"}.</p>'
                f'<ol>{wf_phases}</ol></details>')
    stage_html = ''.join(stage_panel(s) for s in flow_nodes)
    checks_html = (table(['check', 'severity', 'fails when'], checks_rows + sentinel_rows) if (checks_rows or sentinel_rows) else '')
    sentinel_now = (f'<p class="muted">Last sentinel run {E(str(live_sentinel.get("time")))}; critical: '
                    f'{E(", ".join(live_sentinel.get("critical") or []) or "none")}; alerts: {E(", ".join(live_sentinel.get("alerts") or []) or "none")}; '
                    f'stop flag {"set" if live_sentinel.get("stopped") else "clear"}.</p>') if live_sentinel else ''
    registry = (f'<details class="stage"><summary>Rule registry ({gaps["rules"]} rules, {gaps["enforcers"]} enforcers) '
                f'<span class="muted">- {"all sound" if not registry_problems else str(len(registry_problems)) + " problem(s)"} '
                f'(python/rule_registry.py check)</span></summary>'
                + table(['rule', 'rule text', 'line 1 (write time)', 'line 2 (after the fact)'], rule_rows, cls='rules')
                + f'<p class="muted">{gaps["matchedByName"]} enforcers are TypeScript or guardrail names matched by name in a test, not run by it. '
                  f'{gaps["secondLine1Rules"]} rules have a second line-1 reason instead of a line-2 check.</p></details>')
    journal_block = journal_tbl or '<p class="muted">None recorded.</p>'
    live_html = (f'<div class="tiles">{tiles}</div>'
                 f'<h3>Batch runs (run_report --timing for the tag; the journal for tokens)</h3>{batch_tbl}'
                 f'<h4>Journal batch results (agent/journal.md)</h4>{journal_block}'
                 f'<p class="muted">Target: {target} employers an hour (packets.py). Throughput is employers over the span from the first to the last '
                 f'session start of the run; the minutes are each employer\'s own wall clock. Tokens are the journal\'s, for the whole batch: no agent '
                 f'reports tokens per stage.</p>')
    weak = (f'<h3>Known weak spots</h3><p class="muted">Taken from guardrails.md (the limits and open items) and the rule registry.</p>'
            f'<ol>{limits}</ol>'
            f'<p class="muted">Registry: {gaps["matchedByName"]} enforcers are matched by name, not run; a rule with a second line-1 reason has no '
            'line-2 check.</p>')
    decisions = (f'<h3>Open owner decisions</h3><p class="muted">From agent/for_owner_morning.md (written overnight 2026-10-27; the file is the record).</p>'
                 f'<ol>{owner}</ol>') if owner else ''
    body = (intro + problems_html
            + f'<p class="muted">Manual {E(st["versions"]["manual"])} (packets {E(str(st["versions"]["packets"]))}); the workflow is '
              f'agent/workflows/rerecord_batch_v2.js. Read at {E(st["asOf"])}.</p>'
            + flow + '<h3>Stages</h3>' + wf_block + stage_html
            + '<h3>Phases (manual.py list)</h3>' + table(['phase', 'role', 'what it is', 'gated commands', 'manual sha256'], phase_rows)
            + '<h3>What each role may run (agent_hook.ROLE_RULES)</h3>' + table(['role', 'commands the hook allows'], hook_rows)
            + '<h3>Packet contents (packets.py)</h3>' + f'<ol>{packet_items}</ol>'
            + f'<h3>The live numbers</h3>{live_html}'
            + f'<h3>Checks that can refuse or flag (sentinel and guardrails)</h3>{sentinel_now}{checks_html}'
            + f'<h3>Rules and their enforcers</h3>{registry}'
            + f'<h3>Undo by run tag (rollback.py)</h3><ul>{rollback}</ul>'
            + weak + decisions)
    return section('agent-stack', title,
                   'Source: agent/workflows/rerecord_batch_v2.js and rerecord_batch.js, agent/manual/*.md and permissions.json, python/agent_hook.py, '
                   '.claude/agents/*.md, python/packets.py, python/hand_claim_checks.py, python/hand_score.py, python/rule_registry.py, '
                   'python/sentinel.py, python/audits.py, python/checker_holds.py, python/suspensions.py, python/rollback.py, python/run_report.py, '
                   'agent/journal.md, guardrails.md, agent/for_owner_morning.md, and the evidence, cache and queue databases (read only).',
                   body)


def spending_data() -> dict:
    """2026-10-28 (the owner: "add the spending to the .html file. Let's break down where the cost comes from"): the spending ledger
    (python/spend_ledger.py), brought up to date by an incremental scan of the transcripts, and the search database's paid searches."""
    import spend_ledger
    scan = spend_ledger.scan(verbose=False)
    out = spend_ledger.report()
    out['scan'] = scan
    return out


def _usd(v, digits=2) -> str:
    return 'n/a' if v is None else f'${v:,.{digits}f}'


def _pct(part, whole) -> str:
    return f'{100.0 * part / whole:.1f}%' if whole else 'n/a'


def per_employer_html(rows: list) -> str:
    """The per-employer spend table (the owner, 2026-10-28: "add the breakdown of per employer spend"): every employer the re-score
    lanes worked on, most expensive first, with its cost by step group, review and audit, and searches; a summary by employer size
    band (open roles are not in the ledger, so by total spend) and by whether a lane recorded it."""
    if not rows:
        return '<h3>Spend per employer</h3><p>No employer rows yet.</p>'
    rec = [r for r in rows if r['recorded']]
    unrec = [r for r in rows if not r['recorded']]
    def mean(rs, k):
        return sum(r[k] for r in rs) / len(rs) if rs else 0
    groups = ['plan', 'notes', 'write', 'checks', 'verify', 'review', 'audit', 'searches']
    summary = [[E(label), fmt(len(rs))] + [_usd(mean(rs, k), 3) for k in groups] + [_usd(mean(rs, 'total'), 3)]
               for label, rs in (('recorded', rec), ('not recorded (failed or dropped)', unrec), ('all', rows))]
    totals = sorted(r['total'] for r in rows)
    bands = [(0, 0.25), (0.25, 0.5), (0.5, 1), (1, 2), (2, 1e9)]
    band_rows = [[E(f'${lo:g} to ${hi:g}' if hi < 1e9 else f'${lo:g} and over'), fmt(sum(1 for t in totals if lo <= t < hi)),
                  _usd(sum(t for t in totals if lo <= t < hi))] for lo, hi in bands]
    body = [[E(r['employer']), 'yes' if r['recorded'] else 'no'] + [_usd(r[k], 3) for k in groups] + [_usd(r['tokens'], 3), _usd(r['total'], 3),
            fmt(r['requests'])] for r in rows]
    return ('<h3>Spend per employer (re-score lanes, with review, audit and searches)</h3>'
            '<p class="muted">plan: the plan and render agents; notes: the item-notes shard readers; write: the three section writers (and a whole '
            'draft); checks: the round-1 and round-2 section checkers; verify: the two verifiers; review and audit: passes 1 and 2 on the answer; '
            'searches: the Parallel searches linked to the employer (all of its searches, including ones from before the re-score). Failed and '
            'dropped employers\' spend is real spend the recorded ones do not show.</p>' +
            table(['employers', 'count'] + [f'mean {g}' for g in groups] + ['mean per employer'], summary) +
            '<details><summary>Every employer (' + fmt(len(rows)) + ' rows, most expensive first)</summary>' +
            table(['employer', 'recorded'] + groups + ['tokens', 'total', 'requests'], body) + '</details>')


def spending_html(sp: dict) -> str:
    """The pipeline's cost by step (the owner, 2026-10-28: "I'm a lot more interested in the current pipeline steps and per step spend
    breakdown, not total spend or daily spend"): each step of the current section-writer pipeline in order, what it does, how many agents
    it starts per employer and what it costs per employer, per agent, its prompt size and the share billed over the 100K tier; then the
    review and audit passes, the searches, and every employer's cost split by step."""
    if not sp or sp.get('error'):
        return section('spending', 'Pipeline cost by step', 'Source: python/spend_ledger.py.', f'<p>Not available: {E(str((sp or {}).get("error")))}</p>')
    pl = sp.get('pipeline') or {}
    latest, earlier = pl.get('latest') or {}, pl.get('earlier') or {}
    if not latest.get('steps'):
        return section('spending', 'Pipeline cost by step', 'Source: python/spend_ledger.py.', '<p>No run of the current pipeline yet.</p>')
    prev = {r['step']: r for r in earlier.get('steps') or []}
    per_rows = sp.get('perEmployerRows') or []
    srch = [r['searches'] for r in per_rows if r.get('recorded')]
    search_mean = sum(srch) / len(srch) if srch else 0
    passes = pl.get('passes') or []
    review = next((x for x in passes if x['title'].startswith('Review')), None)
    audit = next((x for x in passes if x['title'].startswith('Audit')), None)
    lane_rec = sum(r['perRecorded'] or 0 for r in latest['steps'])
    total_rec = lane_rec + (review['perEmployer'] if review else 0) + search_mean
    lane_cost = sum(r['cost'] for r in latest['steps'])
    over = sum(r['overTier'] for r in latest['steps'])
    top = max(latest['steps'], key=lambda r: r['cost'])
    tiles = ''.join([
        tile('per recorded employer, whole pipeline', _usd(total_rec, 3), 'lanes + review pass 1 + searches, latest runs'),
        tile('lanes per recorded employer', _usd(lane_rec, 3), f'{fmt(latest["recorded"])} recorded of {fmt(latest["employers"])} started'),
        tile('costliest step', E(top['title']), f'{_pct(top["cost"], lane_cost)} of the lanes, {_usd(top["perRecorded"] or 0, 3)} per recorded employer'),
        tile('lane cost from prompts over 100K', _pct(over, lane_cost), 'those requests are priced at 5x the short-prompt rate'),
        tile('earlier runs, lanes per recorded employer', _usd(sum(r['perRecorded'] or 0 for r in earlier.get('steps') or []), 3),
             f'{fmt(earlier.get("recorded"))} smaller employers, same steps'),
    ])
    flow = ' &rarr; '.join(E(r['title']) for r in latest['steps']) + ' &rarr; Review pass 1 &rarr; Audit pass 2 (a sample)'
    step_table = table(
        ['#', 'step', 'what it does', 'agents per employer', 'per recorded employer', 'earlier runs', 'share of lanes', 'per agent',
         'requests per agent', 'mean prompt', 'peak prompt', 'over 100K', 'output per agent'],
        [[str(k + 1), E(r['title']), E(r['what']), f'{r["agentsPerEmployer"]:.1f}', _usd(r['perRecorded'] or 0, 3),
          _usd((prev.get(r['step']) or {}).get('perRecorded') or 0, 3), _pct(r['cost'], lane_cost), _usd(r['perAgent'], 3),
          f'{r["requestsPerAgent"]:.0f}', f'{r["meanPromptK"]:.0f}K', f'{r["peakPromptK"]:.0f}K', _pct(r['overTier'], r['cost']),
          f'{r["outputKPerAgent"]:.1f}K'] for k, r in enumerate(latest['steps'])] +
        [[str(len(latest['steps']) + k + 1), E(x['title']), E(x['what']), '1 per employer read', _usd(x['perEmployer'], 3), '', '', '', '',
          f'{x["meanPromptK"]:.0f}K', f'{x["peakPromptK"]:.0f}K', _pct(x['overTier'], x['cost']), ''] for k, x in enumerate(passes)] +
        [['', 'Searches', 'the paid Parallel searches of the employer\'s evidence pack (billed per search)', '', _usd(search_mean, 3), '', '', '', '',
          '', '', '', '']])
    split_table = table(
        ['step', 'input', 'cache read', 'cache write', 'output', 'of it over 100K', 'all'],
        [[E(r['title']), _usd(r['input']), _usd(r['cacheRead']), _usd(r['cacheWrite']), _usd(r['output']), _usd(r['overTier']), _usd(r['cost'])]
         for r in latest['steps']] +
        [[E(x['title']), _usd(x['input']), _usd(x['cacheRead']), _usd(x['cacheWrite']), _usd(x['output']), _usd(x['overTier']), _usd(x['cost'])]
         for x in passes])
    runs = latest.get('runs') or []
    body = (f'<div class="tiles">{tiles}</div><p><b>The steps:</b> {flow}</p>' + step_table +
            f'<p class="muted">Latest runs: {E(runs[0] if runs else "")} to {E(runs[-1] if runs else "")} ({fmt(latest["workflows"])} lanes, the site\'s '
            f'largest employers first). Earlier runs: the same steps on {fmt(earlier.get("employers"))} smaller employers. Per recorded employer '
            'divides a step\'s cost by the employers recorded, so failed and dropped employers\' spend is carried by the recorded ones. Review and '
            'audit are per employer read. Prompt sizes are the whole prompt of one request (cached and new tokens).</p>'
            '<h3>What each step pays for (latest runs)</h3>' + split_table +
            per_employer_html(per_rows))
    return section('spending', 'Pipeline cost by step',
                   'Model tokens at the API\'s list prices, as a measure of usage: Claude Code runs on the account\'s plan, so they are not billed per '
                   'token; only the searches are. Source: python/spend_ledger.py (every request of the agents\' transcripts, priced once, with '
                   f'its step from the agent\'s label; scanned {E(sp.get("scannedAt", ""))}). {E(sp.get("priceNote", ""))}.', body)


def build_html(data: dict, stamp: dict) -> str:
    report = data['guardrails']
    v = data['vibe']
    c = data['census']
    a = data['agreement']
    q = data['queue']
    e = data['employers']
    ver = data['versions']
    w = data['weights']
    tests = data['tests']
    qs = data['questions']
    dsk = data['disk']
    legal = report.get('legal') or {}
    thresholds = report.get('thresholds') or []
    g_rows, g_counts, g_detail = guardrail_rows(report)
    n_checks = len(report.get('guardrails', []))

    # Overview tiles.
    tiles = ''.join([
        tile('employers with jobs', fmt(e['employersWithJobs']), f'of {fmt(e["employersInIndex"])} in the search index'),
        tile('evidence-scored (stored scorecards)', fmt(e['scorecards'])),
        tile('vibe-graded', fmt(v['graded']), f'{fmt(v["needing"])} still need a grade'),
        tile('agreement, overall (global)', f'{a["rows"][0]["overall"]:.3f}' if a['rows'] and a['rows'][0].get('overall') is not None else 'n/a', f'target {TARGET}'),
        tile('guardrails passing', f'{g_counts.get("ok", 0)} of {n_checks}', 'start-up checks ok (the dev server stops on any failure)'),
        tile('evidence spend', f'${q["spent"]:,.0f}' if q['spent'] is not None else 'n/a', f'of ${q["budget"]:,.0f} budget' if q['budget'] else ''),
        tile('owner questions open', fmt(qs['open'])),
    ])

    # Employers.
    emp = section('employers', 'Employers',
                  f'Source: search index (server/cache/search_index.sqlite, employers) and the stored scorecards (scraped_employer_cache, '
                  f'scorecard_json). As of {E(e["asOf"])}.',
                  '<div class="grid2">'
                  + f'<div>{table(["measure", "count"], [["employers in the search index", fmt(e["employersInIndex"])], ["with jobs", fmt(e["employersWithJobs"])], ["with a stored scorecard", fmt(e["scorecards"])]])}</div>'
                  + f'<div><h3>By size band (jobs, as the combined order reads them)</h3>{bars([(b["band"] + " (" + format(b["bonus"], "+d") + ")", b["n"]) for b in e["byBand"]])}</div>'
                  + '</div><h3>By organisation type (stored scorecards)</h3>'
                  + bars([(t["type"], t["n"]) for t in e["byType"][:40]])
                  + (f'<p class="muted">By pipeline version stamped on the rows: {E(json.dumps(e["byPipeline"]))}.</p>' if e['byPipeline'] else ''))

    # Vibe.
    vib_hist = ''.join(histogram(v['stats'][cat]['hist'], f'{CAT_LABEL[cat]} grade') for cat in CATS if v['stats'][cat].get('n'))
    vib_types = table(['organisation type', 'graded', 'overall mean', 'median', 'sd'],
                      [[E(t['type']), fmt(t['n']), t.get('mean', ''), t.get('median', ''), t.get('sd', '')] for t in v['byType'] if t['n'] > 0][:60])
    cert = v['certification']
    unsigned = ', '.join(f'{E(k)} {n}' for k, n in sorted(cert.get('unsigned', {}).items(), key=lambda kv: -kv[1])) or 'none'
    vib = section('vibe', 'Vibe grades',
                  f'Source: python/vibe/vibe_db.py (grades.jsonl; the blind readers\' grades, averaged with reader offsets taken out). '
                  f'AGGREGATES ONLY: no employer\'s grade is on this page. As of {E(v["asOf"])}.',
                  '<div class="tiles">' + tile('employers graded', fmt(v['graded']), f'{fmt(v["gradedCurrent"])} read from the answer they have now') + tile('still need a grade', fmt(v['needing']), f'{fmt(v["waitingOnSheet"])} on a sheet waiting to be read') + tile('grades in the database', fmt(v['grades']), f'{fmt(v["gradesActive"])} active, {fmt(v["gradesRevised"])} revised') + tile('readings certified', fmt(cert.get('signed', 0)), f'of {fmt(cert.get("readings", 0))} readings that count; unsigned: {unsigned}') + '</div>'
                  + '<div class="grid2"><div><h3>Reader models (sheets)</h3>' + bars(list(v['readerModels'].items())) + '</div>'
                  + f'<div><h3>Scores by kind of answer behind them</h3>{bars([("hand answers", v["kinds"]["hand"]), ("model answers", v["kinds"]["model"])])}</div></div>'
                  + '<h3>Statistics (0 to 100 grades)</h3>'
                  + table(['grade', 'statistics'], [[CAT_LABEL[cat], stat_line(v['stats'][cat])] for cat in CATS])
                  + f'<div class="hists">{vib_hist}</div><h3>By organisation type (overall grade)</h3>{vib_types}')

    # Evidence.
    wr = c['byWriter']
    reasons_tbl = table(['why it is not on the newest version (census.py reason)', 'answers'], [[E(r), fmt(n)] for r, n in c['reasons']])
    ev_stats = data['employers']['scores']
    ev_hists = ''.join(histogram(ev_stats[cat]['hist'], f'{CAT_LABEL[cat]} score') for cat in CATS if ev_stats[cat].get('n'))
    ev_types = table(['organisation type', 'scorecards', 'overall mean', 'impact mean', 'org health mean', 'quality of life mean'],
                     [[E(t['type']), fmt(t['overall']['n']), t['overall'].get('mean', ''), t['impact'].get('mean', ''), t['org'].get('mean', ''), t['qol'].get('mean', '')] for t in e['scoresByType'][:60]])
    off = c['notOnNewest']
    rate_10 = (sum(s['n'] for s in q['slots'][-6:]) / len(q['slots'][-6:])) if q['slots'] else None
    eta = f'{off / (rate_10 * 6):,.0f} hours' if rate_10 else 'n/a'
    held = e['heldAnswers']
    audit = audit_state()   # 2026-10-27: the random audits' rate and hold-all's state (audits.py)
    held_age = f'oldest {(time.time() * 1000 - held["oldestAnsweredAtMs"]) / 86_400_000:,.0f} days, newest {(time.time() * 1000 - held["newestAnsweredAtMs"]) / 86_400_000:,.1f} days' if held['oldestAnsweredAtMs'] else ''
    evid = section('evidence', 'Evidence scores',
                   f'Source: scraped_employer_cache (scorecard_json), python/experiments/version_align_2026_10_24/census.py (live answers and their versions), '
                   f'python/experiments/tools/score_queue.py status and python/vibe/ranks.sqlite (queue). As of {E(c["asOf"])}.',
                   '<div class="tiles">'
                   + tile('employers evidence-scored', fmt(c['total']), f'hand {fmt(wr.get("hand", 0))}, model {fmt(wr.get("model", 0))}')
                   + tile('on the newest version', fmt(c['onNewest']), f'{fmt(c["notOnNewest"])} not yet')
                   + tile('waiting in the score queue', fmt(q['waiting']), f'{fmt(q["doneClaims"])} done claims')
                   + tile('recorded by the workers', fmt(q['recorded']), f'{fmt(q["notRecorded"])} not recorded')
                   + tile('rate, employers per ten minutes', f'{rate_10:.1f}' if rate_10 is not None else 'n/a', f'median {q["medianSeconds"]} s an employer' if q['medianSeconds'] else '')
                   + tile('estimated time, off-version queue', eta, f'{fmt(off)} answers at that rate')
                   + tile('held answers for review', fmt(held['count']), held_age)
                   + tile('hold-all, new hand answers', 'n/a' if audit['on'] is None else ('ON' if audit['on'] else 'OFF'), audit['why'])
                   + tile('random audits: wrong, last 50', 'n/a' if audit['rate'] is None else f"{audit['rate']:.0%}",
                          f"{audit['n']} audited; hold-all at {audit['threshold']:.0%}" if audit['threshold'] is not None else f"{audit['n']} audited")
                   + '</div>'
                   + '<div class="grid2"><div><h3>By writer kind (live answers)</h3>' + bars(list(wr.items())) + '</div>'
                   + '<div><h3>Newest version against the rest, by writer</h3>' + bars([(k, c['onNewestByWriter'].get(k, 0)) for k in wr]) + '</div></div>'
                   + f'<h3>By pipeline version (census)</h3>{bars([(k, n) for k, n in c["byVersion"]])}'
                   + f'<h3>Not on the newest version, and why</h3>{reasons_tbl}'
                   + f'<h3>Score statistics (stored scorecards)</h3>{table(["score", "statistics"], [[CAT_LABEL[cat], stat_line(ev_stats[cat])] for cat in CATS])}'
                   + f'<div class="hists">{ev_hists}</div><h3>By organisation type</h3>{ev_types}'
                   + f'<h3>Score queue</h3><p>{fmt(q["recorded"])} employers evidence-scored by the workers, {fmt(q["notRecorded"])} not recorded; spent '
                   f'${q["spent"]:,.2f} of ${q["budget"]:,.0f} ({100 * q["spent"] / q["budget"]:.1f}%). Queue status exit code {q["exitCode"]}.</p>'
                   + bars([(s['slot'], s['n']) for s in q['slots']], ' in 10 min'))

    # Agreement.
    agr_rows = []
    fails = 0
    for r in a['rows']:
        o = r.get('overall')
        if r.get('type') == 'ALL':
            verdict = badge('ok') if o is not None and o >= TARGET else badge('FAIL')
            agr_rows.append([f'<b>{E(r["type"])}</b>', fmt(r['n']), f'<b>{o:.3f}</b>', f'{r["impact"]:.3f}', f'{r["org"]:.3f}', f'{r["qol"]:.3f}', verdict])
        else:
            passed = o is not None and o >= TARGET
            fails += 0 if passed else 1
            agr_rows.append([E(r['type']), fmt(r['n']), f'{o:.3f}' if o is not None else 'n/a', f'{r["impact"]:.3f}' if r.get('impact') is not None else 'n/a', f'{r["org"]:.3f}' if r.get('org') is not None else 'n/a', f'{r["qol"]:.3f}' if r.get('qol') is not None else 'n/a', badge('ok' if passed else 'FAIL')])
    server_agr = next((x for x in report.get('guardrails', []) if x.get('name') == 'agreement'), None)
    server_line = E(server_agr.get('summary', '')) if server_agr else 'not in the report'
    waiting_state = 'WAITING' if server_agr and str(server_agr.get('summary', '')).startswith('WAITING') else ('ok' if server_agr and server_agr.get('ok') else 'FAIL')
    agree = section('agreement', 'Agreement (evidence score against vibe grade)',
                    f'Source: python/experiments/tools/agreement.py (Spearman, --cached frame; {fmt(a["graded"])} graded employers) and the server\'s own AgreementGuardrail '
                    f'(via scoring-versions report --json). As of {E(a["asOf"])}.',
                    f'<p>Target <b>{TARGET}</b> globally and in every organisation type with at least {a["minType"]} graded employers. '
                    f'Types under that are listed as not measured. Types failing the target: <b>{fails}</b>.</p>'
                    + table(['type', 'n', 'overall', 'impact', 'org health', 'quality of life', 'overall vs target'], agr_rows)
                    + f'<p><b>Server check (AgreementGuardrail):</b> {badge(waiting_state)} {server_line}</p>'
                    + '<p class="muted">The server\'s agreement check is WAITING until every other start-up check passes (owner, 2026-10-26); '
                    'it still blocks the start. The table above is agreement.py\'s own figures for information.</p>')

    # Guardrails and tests.
    thr_tbl = table(['check', 'scope', 'value', 'set by', 'reason'],
                    [[E(t['check']), E(t['scope']), E(str(t['value'])), E(t['setBy']), E(t['reason'])] for t in thresholds])
    drift_sec = drift_section(data.get('drift'))
    guard = section('guardrails', 'Guardrails and tests',
                    f'Source: npm run scoring-versions -- report --json (the dev server\'s own start-up checks, read-only; {E(report.get("source", ""))}). '
                    f'Tests: counted by grep of the test files (not run). As of {E(report.get("generatedAt", ""))}.',
                    '<div class="tiles">' + tile('start-up guardrails passing', f'{g_counts.get("ok", 0)}', f'of {n_checks} checks') + tile('failing', fmt(g_counts.get('FAIL', 0))) + tile('waiting', fmt(g_counts.get('WAITING', 0))) + tile('yellow flags', fmt(g_counts.get('YELLOW', 0)), 'warnings only') + tile('vitest cases', fmt(tests['tsCases']), f'in {fmt(tests["tsFiles"])} files') + tile('python test cases', fmt(tests['pyCases']), f'in {fmt(tests["pyFiles"])} files') + '</div>'
                    + table(['check', 'state', 'what it found', 'to fix'], g_rows)
                    + ''.join(g_detail)
                    + f'<h3>Legal double check</h3><p>{fmt(legal.get("current", 0))} of {fmt(legal.get("total", 0))} evidence-scored employers double checked on or after their score date; '
                    f'{fmt(len(legal.get("behind", [])))} not yet. Negative statements attributed: {fmt(legal.get("negatives", 0))}.</p>'
                    + f'<h3>Test runs</h3><p>{E(tests["lastRunNote"])}.</p>'
                    + f'<h3>Thresholds (server database, GuardrailThresholds.ts)</h3>{thr_tbl}')

    # Process notes.
    steps = [
        ('Employer', 'Every employer with jobs is in the search index. Its evidence pack is built from its own sources (search results are read in summary, never copied).'),
        ('Hand answer', 'A Claude session or a scoring worker answers the employer\'s questions from the pack, citing every point (python/hand_score.py); Haiku only.'),
        ('Checks', 'Citations, figures, people helped, grave consistency and clean summaries are checked by code before anything is saved (add checks).'),
        ('Negative gate and holds', 'Negative findings go through the negative gate; large employers and grave findings are held for review, never released in bulk.'),
        ('Review and release', 'Every held answer is read against its evidence and released with a note of what was checked, or reasked or discarded.'),
        ('Apply', 'Released answers are applied to the employer record by the server or scoring-versions apply; the scorecard is re-scored and stamped with its versions.'),
        ('Layers and medals', 'The score layer (layer.json), category balance and display layer give the user-facing scores; medals are read from the answers, never from a model.'),
        ('Balance and curve', 'Re-balance is recorded (rebalance.json) and one curve applies to every employer; no type or category has its own.'),
        ('Vibe grades', 'Blind readers (fresh subagents, Haiku) grade the three summaries on 0 to 100 without seeing the scores; grades are averaged with reader offsets removed, certified, and never re-graded once given.'),
        ('Alignment, then re-balance', 'A new pipeline version aligns every answer in its scope at once; medals are re-fitted only on a pool of one version.'),
        ('Agreement and the curve', 'Evidence scores are checked against vibe grades (Spearman, target 0.85, global and per type); the dev server stops on a failure.'),
        ('Start-up guardrails', 'The dev server refuses to start unless the guardrails hold, the dashboard is current and the agreement is measured (ScoringDashboard.ts, DevGuardrails.ts).'),
    ]
    process_body = '<ol class="steps">' + ''.join(f'<li><b>{E(a1)}.</b> {E(b1)}</li>' for a1, b1 in steps) + '</ol>'
    process_body += '<p>Read more: ' + ' &middot; '.join(f'<a href="{E(f)}">{E(f)}</a>' for f in PROCESS_FILES if (ROOT / f).exists()) + '</p>'
    process_sec = section('process', 'Process notes', 'Summarised in plain words from CLAUDE.md, scoringPipeline.md, howToGradeEvidenceBased.md section 0, howToVibeGrade.md and guardrails.md. Static text.', process_body)

    # Version history.
    vers = ver['versions']
    vh = []
    for item in vers[:400]:
        med = item['medals']
        if isinstance(med, list) and med and all(isinstance(x, dict) for x in med):
            cols = []
            for x in med:
                for k in x:
                    if k not in cols:
                        cols.append(k)
            cols = cols[:10]
            med_html = table(cols, [[E(json.dumps(x.get(k), ensure_ascii=False)[:300]) if isinstance(x.get(k), (dict, list)) else E(str(x.get(k, ''))) for k in cols] for x in med])
        elif med is not None:
            med_html = f'<pre>{E(json.dumps(med, ensure_ascii=False, indent=1)[:4000])}</pre>'
        else:
            med_html = '<p class="muted">no medals recorded for this version</p>'
        points = f'<pre>{E(json.dumps(item["points"], ensure_ascii=False, indent=1)[:4000])}</pre>' if item['points'] is not None else '<p class="muted">no points recorded</p>'
        vh.append(f'<details class="ver"><summary><b>{E(item["version"])}</b> <span class="muted">{E(item["date"] or "")} &middot; weights {E(item["weights"] or "none")} &middot; {E(item["subject"][:90])}</span></summary>'
                  f'<h4>Notes</h4><pre class="wrap">{E(item["notes"][:3000])}</pre>'
                  f'<h4>Scope</h4><pre class="wrap">{E(item["scope"][:3000])}</pre>'
                  f'<h4>Medals</h4>{med_html}<h4>Points</h4>{points}</details>')
    weights_tbl = table(['weights version', 'pipeline versions carrying it'], [[E(k), fmt(n)] for k, n in ver['weights'].most_common()])
    vhist = section('versions', 'Version history (evidence pipeline, newest first)',
                    f'Source: python/search_db/searches.sqlite, table pipeline_versions (python/search_db/versions.py). {fmt(len(vers))} versions; showing the newest 400. As of {E(ver["asOf"])}.',
                    f'<h3>Weights versions</h3>{weights_tbl}' + ''.join(vh))

    # Weights explorer: the data is embedded, the page renders it.
    weights_sec = section('weights', 'Score weights explorer',
                          'Source: server/prompts/company_ai_v8 (layer.json, category_balance.json, display_layer.json, scorecard.json, type_questions.json) and the server\'s thresholds. '
                          'Each file: its weights version and a fingerprint (sha256, first 16 hex). Pick a file, filter by organisation type or question, open the nodes.',
                          '<div class="explore"><label>File <select id="wfile"></select></label>'
                          '<label>Filter (type, question or score name) <input id="wq" type="search" placeholder="e.g. hospital, audit, pay"></label>'
                          '<label>Jump to type <select id="wtype"></select></label></div>'
                          '<div id="wmeta" class="muted"></div><div id="wtree"></div>'
                          '<p class="muted">The rebalance record (rebalance.json, the medal and user-facing re-balance): '
                          + (E(json.dumps(w['rebalance']['record'], ensure_ascii=False)[:2000]) if w['rebalance']['present'] else 'none on record (the file is missing: the re-balance is not recorded).') + '</p>')

    # Tests.

    # Owner questions, disk, logs.
    questions_sec = questions_html(qs)
    misc = section('misc', 'Other things worth knowing',
                   f'Sources: agent/questions/2026-10-14-loop16.md (Owner questions sections), the disk of the repository volume, the apply runner log. As of {E(now_iso())}.',
                   '<div class="tiles">'
                   + tile('owner questions open', fmt(qs['open']), ', '.join(E(s) for s in qs['sections']))
                   + tile('free disk', f'{dsk["freeGB"]} GB', f'of {dsk["totalGB"]} GB; the scoring tools stop below 20 GB')
                   + tile('yellow flags (N1, N3)', fmt(g_counts.get('YELLOW', 0)), 'warnings: never stop the server')
                   + tile('python version', E(str(data['scripts']['python'])), f'exported {E(str(data["scripts"]["exported"]))}; weights {E(str(data["scripts"]["weights"]))}')
                   + '</div>'
                   + f'<p><b>Apply runner log:</b> {E(json.dumps(data["applyLog"], ensure_ascii=False)[:1500])}</p>')

    # Stamp and page.
    stamp_json = json.dumps(stamp, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    weights_json = json.dumps({'files': w['files'], 'rebalance': w['rebalance']}, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    nav = ''.join(f'<a href="#{sid}">{E(label)}</a>' for sid, label in [
        ('overview', 'Overview'), ('spending', 'Cost by step'), ('holds', 'Checker holds'), ('employers', 'Employers'), ('vibe', 'Vibe grades'), ('evidence', 'Evidence'),
        ('agreement', 'Agreement'), ('guardrails', 'Guardrails and tests'), ('drift', 'Drift and fairness'), ('process', 'Process'), ('versions', 'Versions'),
        ('weights', 'Weights'), ('questions', 'Owner questions'), ('misc', 'Other'), ('agent-stack', 'Agent stack')])
    overview = section('overview', 'Scoring dashboard',
                       f'Built {E(stamp["generatedAt"])} from the data sources named in each section. Pipeline {E(str(stamp["pipelineVersion"]))}, weights {E(str(stamp["weightsVersion"]))}. '
                       f'Rebuild: python3 python/scoring_dashboard.py build',
                       f'<div class="tiles">{tiles}</div>')
    holds_rows = [[E(str(h['id'])), E(h['key']), E(h['name']), E(h['heldBy']),
                   E(dt.datetime.fromtimestamp(h['heldAtMs'] / 1000, dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')), E(' '.join(h['reason'].split())[:300])]
                  for h in data.get('holds', {}).get('open', [])]
    holds_sec = section('holds', 'Checker holds (open)',
                        'Source: the checker_holds table of the cache database (python/checker_holds.py list --open). Open holds stop the dev server '
                        'from starting (the checker holds guardrail); a reviewer fixes and releases the answer, then clears the hold.',
                        (table(['hold', 'employer key', 'employer', 'held by', 'since', 'reason'], holds_rows) if holds_rows
                         else '<p>No checker hold is open.</p>'))
    body = (overview + spending_html(data.get('spending') or {}) + holds_sec + emp + vib + evid + agree + guard + drift_sec + process_sec + vhist + weights_sec + questions_sec + misc)
    css = CSS + PROGRESS_CSS + AGENT_CSS
    js = JS
    progress_js = PROGRESS_JS
    agent = agent_stack_html(data.get('agentStack') or {'error': 'not collected'})
    progress = progress_html(progress_model(report, c, q, v, data['review'], stamp['generatedAt'], data.get('holds')), a)
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script type="application/json" id="dashboard-stamp">{stamp_json}</script>
<title>Scoring dashboard</title>
<style>{css}</style>
</head>
<body>
<header><h1>Scoring dashboard</h1><nav>{nav}</nav></header>
<main>
{progress}
{agent}
{body}
</main>
<script type="application/json" id="weights-data">{weights_json}</script>
<script>{js}</script>
<script>{progress_js}</script>
<script>{AGENT_JS}</script>
</body>
</html>
'''


CSS = """
:root{--bg:#f6f6f3;--fg:#1c1c1e;--muted:#6a6a70;--card:#ffffff;--line:#d9d9d2;--ok:#1e7b34;--fail:#b42318;--wait:#6941c6;--yellow:#a15c07;--accent:#2d6cdf;--track:#e6e6e0}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#15161a;--fg:#e8e8ea;--muted:#9a9aa3;--card:#1f2024;--line:#33353c;--ok:#4cc37a;--fail:#ff7b72;--wait:#b69cff;--yellow:#e8b04a;--accent:#7ea8ff;--track:#2c2e35}}
:root[data-theme="dark"]{--bg:#15161a;--fg:#e8e8ea;--muted:#9a9aa3;--card:#1f2024;--line:#33353c;--ok:#4cc37a;--fail:#ff7b72;--wait:#b69cff;--yellow:#e8b04a;--accent:#7ea8ff;--track:#2c2e35}
body{background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:0;padding:0 16px}
header{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 0;z-index:2}
h1{font-size:20px;margin:6px 0}
nav{display:flex;flex-wrap:wrap;gap:6px 12px;font-size:13px}
nav a{color:var(--accent);text-decoration:none}
main{max-width:1200px;margin:0 auto;padding-bottom:64px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:16px 0}
h2{font-size:18px;margin:4px 0}
h3{font-size:15px;margin:16px 0 6px}
h4{font-size:13px;margin:12px 0 4px;color:var(--muted)}
.src{color:var(--muted);font-size:12.5px;margin:2px 0 10px}
.muted{color:var(--muted)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:8px 0}
.tile{border:1px solid var(--line);border-radius:8px;padding:10px}
.tv{font-size:20px;font-weight:650}
.tl{font-size:12.5px;color:var(--muted)}
.tn{font-size:11.5px;color:var(--muted)}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}
.scroll{overflow-x:auto;max-width:100%}
table{border-collapse:collapse;width:100%;font-size:13px;margin:6px 0}
th,td{border-bottom:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600}
code{font-size:12px;word-break:break-all}
pre{background:var(--track);padding:8px;border-radius:6px;overflow:auto;font-size:12px;max-height:360px}
pre.wrap{white-space:pre-wrap;word-break:break-word}
.badge{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:650;border:1px solid currentColor}
.badge.ok{color:var(--ok)}.badge.fail{color:var(--fail)}.badge.waiting{color:var(--wait)}.badge.yellow{color:var(--yellow)}
.bars{display:grid;gap:4px;margin:6px 0}
.bar{display:grid;grid-template-columns:minmax(90px,200px) 1fr minmax(60px,auto);gap:8px;align-items:center;font-size:12.5px}
.btrack{background:var(--track);border-radius:4px;height:12px;overflow:hidden}
.bfill{display:block;height:100%;background:var(--accent)}
.bval{text-align:right;color:var(--muted);white-space:nowrap}
.blab{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hists{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.hist{margin:6px 0}.hist figcaption{font-size:12.5px;color:var(--muted)}
.cols{display:grid;grid-template-columns:repeat(10,1fr);gap:2px;height:130px;align-items:end}
.col{display:flex;flex-direction:column;justify-content:flex-end;height:100%;text-align:center;font-size:10px;color:var(--muted)}
.hbar{background:var(--accent);border-radius:3px 3px 0 0;min-height:1px}
.hlab,.hnum{white-space:nowrap;overflow:hidden}
ol.steps li{margin:4px 0}
details{margin:6px 0}
details>summary{cursor:pointer;padding:4px 0}
details.ver{border-top:1px solid var(--line);padding:4px 0}
.explore{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin:8px 0}
.explore label{display:flex;flex-direction:column;font-size:12.5px;color:var(--muted);gap:3px}
select,input{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:5px}
#wtree{font-size:13px}
#wtree details{margin-left:14px}
#wtree .leaf{font-family:ui-monospace,Menlo,monospace;font-size:12px;word-break:break-all;margin-left:14px}
a{color:var(--accent)}
@media (max-width:600px){body{padding:0 16px}section{padding:12px}.bar{grid-template-columns:110px 1fr 70px}}
"""

JS = r"""
(function(){
  var data = JSON.parse(document.getElementById('weights-data').textContent);
  var files = data.files, fileSel = document.getElementById('wfile'), typeSel = document.getElementById('wtype');
  var q = document.getElementById('wq'), tree = document.getElementById('wtree'), meta = document.getElementById('wmeta');
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  files.forEach(function(f, i){ var o = document.createElement('option'); o.value = i; o.textContent = f.name; fileSel.appendChild(o); });
  var types = [];
  var tq = files.filter(function(f){ return f.name === 'type_questions.json'; })[0];
  if (tq && tq.data && tq.data.types) types = Object.keys(tq.data.types);
  var blank = document.createElement('option'); blank.value = ''; blank.textContent = '(all)'; typeSel.appendChild(blank);
  types.forEach(function(t){ var o = document.createElement('option'); o.value = t; o.textContent = t; typeSel.appendChild(o); });
  function show(){
    var f = files[+fileSel.value];
    meta.textContent = f.name + ' | weights ' + (f.weightsVersion || 'none') + (f.scorecardVersion ? ' | scorecard ' + f.scorecardVersion : '') +
      ' | fingerprint ' + (f.sha256 || 'n/a') + ' | ' + (f.bytes ? f.bytes.toLocaleString() + ' bytes' : '') + ' | as of ' + f.asOf;
    tree.innerHTML = '';
    tree.appendChild(node(f.data, f.name, 0));
  }
  function matches(path){ var needle = (typeSel.value || q.value || '').toLowerCase(); return !needle || path.toLowerCase().indexOf(needle) >= 0; }
  function node(value, key, depth){
    var isObj = value !== null && typeof value === 'object';
    if (!isObj) {
      var leaf = document.createElement('div'); leaf.className = 'leaf';
      leaf.innerHTML = '<b>' + esc(key) + '</b>: ' + esc(JSON.stringify(value)).slice(0, 400);
      return leaf;
    }
    var det = document.createElement('details');
    var count = Array.isArray(value) ? value.length : Object.keys(value).length;
    det.innerHTML = '<summary><b>' + esc(key) + '</b> <span class="muted">' + (Array.isArray(value) ? 'list' : 'object') + ', ' + count + ' entries</span></summary>';
    var filled = false;
    det.addEventListener('toggle', function(){
      if (!det.open || filled) return;
      filled = true;
      var keys = Object.keys(value);
      var needle = (typeSel.value || q.value || '').toLowerCase();
      keys.forEach(function(k){
        var child = value[k];
        var childPath = (key ? key + '.' : '') + k;
        var ok = !needle || childPath.toLowerCase().indexOf(needle) >= 0 || depth < 2 || (child !== null && typeof child === 'object' && JSON.stringify(child).toLowerCase().indexOf(needle) >= 0);
        if (ok) det.appendChild(node(child, k, depth + 1));
      });
      if (!det.querySelector('details,.leaf')) { var none = document.createElement('div'); none.className = 'muted'; none.textContent = 'nothing matches the filter here'; det.appendChild(none); }
    });
    return det;
  }
  fileSel.addEventListener('change', show);
  q.addEventListener('input', show);
  typeSel.addEventListener('change', show);
  if (files.length) show();
})();
"""


class _Parse(HTMLParser):
    def __init__(self):
        super().__init__()
        self.errors = 0
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in ('meta', 'link', 'br', 'img', 'input', 'hr', 'col'):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.stack.pop()
            self.stack.pop()
        else:
            self.errors += 1


def check_page(text: str, grade_keys: list[str], stamp: dict) -> None:
    """Refuses a page with a network reference, an unclosed tag or no stamp, and one that holds a quoted employer key of a graded
    employer (a per-employer vibe grade, by its key)."""
    code = ' '.join(re.findall(r'<script>([\s\S]*?)</script>', text))
    for pattern in (r'<script[^>]+src=', r'<link[^>]+href=', r'<link\b', r'https?://[^"\'\s<>]*\.(?:js|css)\b'):
        if re.search(pattern, text):
            raise SystemExit(f'the page has a reference to an external script or style ({pattern}); it must open from disk')
    for pattern in (r'\bfetch\s*\(', r'XMLHttpRequest', r'\bimport\s*\('):
        if re.search(pattern, code):
            raise SystemExit(f'the page script uses {pattern}; it must open from disk with no network request')
    parser = _Parse()
    parser.feed(text)
    if parser.errors:
        raise SystemExit(f'the page has {parser.errors} unmatched closing tags')
    block = re.search(r'<script type="application/json" id="dashboard-stamp">([\s\S]*?)</script>', text)
    if not block or json.loads(block.group(1)) != stamp:
        raise SystemExit('the stamp block does not parse back to the stamp')
    keys = set(grade_keys)
    leaked = [m for m in re.findall(r'"([^"\\]{12,})"', text) if m in keys]
    if leaked:
        raise SystemExit(f'the page holds {len(leaked)} quoted employer key(s) of graded employers (per-employer vibe grades are not allowed)')


def safe_collect(collect) -> dict:
    """A part of the page that cannot be read says why; the rest of the page is still written."""
    try:
        return collect()
    except Exception as error:   # named on the page, never a silent gap
        return {'error': f'{type(error).__name__}: {error}'}


def build(fresh: bool = False) -> int:
    started = time.time()
    names = list(COLLECTORS)
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {name: pool.submit(run_child, name) for name in names}
        guard_future = pool.submit(run_guardrails, fresh)
        parent_employers = employers_data()
        versions = versions_data()
        parent_scripts = scripts_checked()
        tests = count_tests()
        questions = owner_questions()
        dsk = disk()
        applied = apply_log()
        report = guard_future.result()
        collected = {name: f.result() for name, f in futures.items()}
    thresholds = report.get('thresholds') or []
    weights = weights_data(thresholds)
    report['generatedAt'] = report.get('generatedAt', now_iso())
    data = {
        'guardrails': report, 'vibe': collected['vibe'], 'census': collected['census'], 'agreement': collected['agreement'],
        'queue': collected['queue'], 'employers': parent_employers, 'versions': versions, 'weights': weights, 'tests': tests,
        'questions': questions, 'disk': dsk, 'applyLog': applied, 'scripts': parent_scripts,
    }
    # The census is the page's evidence count; the employers collector reads the scorecards straight from the database.
    latest = parent_employers['latestHandAnswerAtMs']
    stamp = {
        'generatedAt': now_iso(),
        'pipelineVersion': parent_scripts['exported'],
        'weightsVersion': parent_scripts['exportedWeights'],
        'guardrailsFingerprint': hashlib.sha256('\n'.join(f'{c["name"]}:{c.get("ok")}' for c in report.get('guardrails', [])).encode()).hexdigest()[:16],
        'latestAnswerAtMs': int(latest),
        'scorecards': int(parent_employers['scorecardCount']),
    }
    data['review'] = review_data(int(time.time() * 1000))
    data['holds'] = holds_data()
    data['agentStack'] = safe_collect(collect_agent_stack)
    data['drift'] = drift_data()
    data['spending'] = safe_collect(spending_data)
    page = build_html(data, stamp)
    check_page(page, collected['vibe']['gradedKeys'], stamp)
    OUT.write_text(page, encoding='utf-8')
    print(f'wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB) in {time.time() - started:.0f} s; stamp: pipeline {stamp["pipelineVersion"]}, '
          f'weights {stamp["weightsVersion"]}, {stamp["scorecards"]} scorecards, latest hand answer {stamp["latestAnswerAtMs"]}.')
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 1 and argv[0] == 'build':
        return build(fresh='--fresh' in argv)
    if len(argv) >= 2 and argv[0] == 'collect' and argv[1] in COLLECTORS:
        print(json.dumps(COLLECTORS[argv[1]]()))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
