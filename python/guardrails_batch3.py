"""Guardrails batch 3, the Python side (the owner, 2026-10-25: "as much data integrity as possible, with server-stopping asserts"):
the checks that need git, the search database, the ledgers and the review table, which the server never reads. guardrails.md
("Batch 3") says what each asserts and how to fix it.

    python3 python/guardrails_batch3.py                 # run every check, print them, write server/cache/guardrails_batch3.json
    python3 python/guardrails_batch3.py --only versions # one check (versions notes dates disk)

  21 versions   every pipeline version in git has its PIPELINE_VERSIONS.md line, its search_db entry (python/search_db), a scope, and
                update-matrix rows where its scope changes what an answer holds (question, model_ask, code_at_add, record_judgement, major)
  27 notes      every released held answer has a release note that names what was checked, and (from MODEL_FROM) the reviewer's model
  28 dates      no future date and no empty date on a vibe grade, a hand-answer ledger row, a worker outcome or the dev exports
  29 disk       the data volume has DISK_FLOOR_GB free (python/disk_floor.py; the server's ConfigGuardrails has the same number)

The DEV server's start reads server/cache/guardrails_batch3.json (ConfigGuardrails.batch3PythonChecks): a missing, stale (over 12 hours)
or failing file stops it. Failing keys: python/experiments/guardrails_batch3/out/<check>.tsv. Read-only on the data.
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'search_db'))
RESULT_FILE = ROOT / 'server' / 'cache' / 'guardrails_batch3.json'
OUT = HERE / 'experiments' / 'guardrails_batch3' / 'out'
CACHE_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
SEARCH_DB = HERE / 'search_db' / 'searches.sqlite'
EXAMPLES = 20

# 27: the reviewer's model is named in a release note from this day (a day after the rule was added); older notes are counted, not failed.
MODEL_FROM = datetime.datetime(2026, 10, 26, tzinfo=datetime.timezone.utc)
MODELS = re.compile(r'\b(haiku|sonnet|opus|fable|claude|gemini)\b', re.I)
CHECKED_WORDS = re.compile(r'\b(check(?:ed|s)?|read|verif\w+|confirm\w+|against|cited|reviewed?|compar\w+|screen)\b', re.I)
NOTE_MIN = 40
SCOPE_NEEDS_ROWS = ('question', 'model_ask', 'code_at_add', 'record_judgement', 'major')


def result(key, name, failing, ok_summary, fail_summary, fix, lines=()):
    ok = not failing
    shown = [f'{k} ({d})' if d else k for k, d in failing[:EXAMPLES]]
    return {'key': key, 'name': name, 'ok': ok, 'summary': ok_summary if ok else fail_summary,
            'lines': list(lines) + ([] if ok else [f'examples: {"; ".join(shown)}' + (f'; ... ({len(failing)})' if len(failing) > EXAMPLES else '')]),
            **({} if ok else {'fix': fix}), 'failing': failing}


# ── 21 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def check_versions(repo=ROOT, search_db=SEARCH_DB, git_versions=None):
    import versions as sv
    import version_matrix
    import version_scopes
    git = git_versions if git_versions is not None else [v for v, *_ in sv.version_commits(repo)]
    md = set(sv.notes_by_version(repo))
    stored = {}
    if Path(search_db).exists():
        db = sqlite3.connect(f'file:{search_db}?mode=ro', uri=True, timeout=60)
        cols = {r[1] for r in db.execute('PRAGMA table_info(pipeline_versions)')}
        have_matrix = 'update_matrix' in cols
        for row in db.execute(f'SELECT version, {"update_matrix" if have_matrix else "NULL"} FROM pipeline_versions'):
            stored[row[0]] = row[1]
    rows = {}
    for r in version_matrix.rows():
        rows.setdefault(r['version'], []).append(r)
    failing = []
    for v in git:
        problems = []
        if v not in md:
            problems.append('no PIPELINE_VERSIONS.md line')
        if v not in stored:
            problems.append('not in the search database')
        if v.startswith('9.'):
            kind = version_scopes.scope(v)['kind']
            if kind in SCOPE_NEEDS_ROWS and not rows.get(v) and not (stored.get(v) and json.loads(stored[v] or '[]')):
                problems.append(f'scope {kind} but no update-matrix rows')
        if problems:
            failing.append((v, '; '.join(problems)))
    return result('versions', '21 version history complete', failing,
                  f'{len(git)} versions in git each have their PIPELINE_VERSIONS.md line, search_db entry and (where the scope needs them) update-matrix rows.',
                  f'{len(failing)} of {len(git)} versions in git lack a PIPELINE_VERSIONS.md line, a search_db entry or update-matrix rows.',
                  'add the line to PIPELINE_VERSIONS.md (newest first) in the adopting commit; python3 python/search_db/search_db.py versions (stores every version not stored yet and the matrix); '
                  'a scope that changes answers needs a row in python/version_scopes.py / version_matrix.py')


# ── 27 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def check_notes(db_file=CACHE_DB, today=None):
    db = sqlite3.connect(f'file:{db_file}?mode=ro', uri=True, timeout=60)
    rows = db.execute("SELECT key, local_id, note, reviewed_at_ms FROM ai_batch_review WHERE status = 'released'").fetchall()
    failing, legacy = [], 0
    for key, local_id, note, at in rows:
        note = (note or '').strip()
        when = datetime.datetime.fromtimestamp((at or 0) / 1000, datetime.timezone.utc)
        problems = []
        if len(note) < NOTE_MIN:
            problems.append(f'note is {len(note)} characters')
        if not CHECKED_WORDS.search(note):
            problems.append('names no check')
        if not MODELS.search(note):
            if when >= MODEL_FROM:
                problems.append("does not name the reviewer's model")
            else:
                legacy += 1
        if problems:
            failing.append((f'{key} [{local_id}]', '; '.join(problems)))
    return result('notes', '27 release notes name checks and model', failing,
                  f'{len(rows)} released answers each have a note naming what was checked ({legacy} older ones do not name the reviewer\'s model; required from {MODEL_FROM:%Y-%m-%d}).',
                  f'{len(failing)} of {len(rows)} released answers have a release note that is too short, names no check or (from {MODEL_FROM:%Y-%m-%d}) no reviewer model.',
                  'reviewers: `release KEY --note "what you checked, against which items; reviewed by sonnet"` (CLAUDE.md); a note already released is amended in ai_batch_review.note by the coordinator',
                  [f'older notes without a model name (not failed): {legacy}'])


# ── 28 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _future(text, now):
    try:
        if len(text) == 10:
            return datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc) > now + datetime.timedelta(days=1)
        stamp = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=datetime.timezone.utc)
        return stamp > now + datetime.timedelta(days=1)
    except ValueError:
        return None


def check_dates(root=ROOT, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    failing = []
    sources = [('vibe grade', root / 'python' / 'vibe' / 'grades.jsonl', 'date', 'id'),
               ('hand answer', root / 'python' / 'experiments' / 'hand_answers' / 'pipeline_hand.jsonl', 'at', 'key'),
               ('legal check', root / 'python' / 'experiments' / 'legal_checks' / 'ledger.jsonl', 'at', 'key')]
    counted = {}
    for label, path, field, ident in sources:
        n = 0
        if path.exists():
            for line in path.open(encoding='utf-8', errors='replace'):
                if not line.strip():
                    continue
                n += 1
                try:
                    row = json.loads(line)
                except ValueError:
                    failing.append((f'{label} line {n}', 'does not parse'))
                    continue
                value = str(row.get(field) or row.get('checked_at') or '')
                if not value or value.startswith('0000') or value.startswith('1970'):
                    failing.append((f'{label} {row.get(ident)}', f'empty or zero {field}'))
                elif _future(value, now):
                    failing.append((f'{label} {row.get(ident)}', f'{field} {value} is in the future'))
        counted[label] = n
    outcomes = root / 'agent' / 'score_logs' / 'outcomes.tsv'
    if outcomes.exists():
        n = 0
        for line in outcomes.read_text().split('\n'):
            if line.strip():
                n += 1
                stamp = line.split('\t')[0]
                if _future(stamp, now):
                    failing.append((f'outcome {line.split(chr(9))[2] if line.count(chr(9)) > 1 else n}', f'{stamp} is in the future'))
        counted['worker outcome'] = n
    exports = root / 'server' / 'cache' / 'dev_reader_grades.json'
    if exports.exists():
        stamp = str(json.loads(exports.read_text()).get('exportedAt') or '')
        if not stamp or _future(stamp, now):
            failing.append(('dev_reader_grades.json', f'exportedAt "{stamp}" is empty or in the future'))
    return result('dates', '28 no future or zero dates (python)', failing,
                  'no future or zero date on ' + ', '.join(f'{n} {k}s' for k, n in counted.items()) + '.',
                  f'{len(failing)} future, zero or unreadable dates in the ledgers, grades and exports.',
                  'a future date is a clock or a typo: fix the row\'s date by a new revising row, never by editing the append-only ledger in place (guardrails.md batch 2, check 6)')


# ── 29 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def check_disk(free=None, floor=None):
    import disk_floor
    floor = floor or disk_floor.FLOOR_GB
    gb = (free or disk_floor.free_gb)()
    failing = [('data volume', f'{gb:.1f} GB free')] if gb < floor else []
    return result('disk', '29 disk floor (python)', failing, f'{gb:.1f} GB free (floor {floor} GB).',
                  f'only {gb:.1f} GB free on the data volume (floor {floor} GB): the scoring tools stop.',
                  'free space: checkpoint the -wal files from Python (sqlite-wal-disk-space), clear server/cache/http and old backups')


CHECKS = {'versions': check_versions, 'notes': check_notes, 'dates': check_dates, 'disk': check_disk}


def run(only=None):
    out = []
    for key, fn in CHECKS.items():
        if only and key not in only:
            continue
        started = time.time()
        try:
            r = fn()
        except Exception as error:   # a check that cannot run is a failure, not a pass
            r = result(key, key, [(key, f'{type(error).__name__}: {str(error)[:150]}')], '', f'the {key} check could not run.', 'see the error')
        r['seconds'] = round(time.time() - started, 1)
        out.append(r)
    if not only:
        RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = RESULT_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps({'writtenAt': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                   'checks': [{k: v for k, v in r.items() if k != 'failing'} for r in out]}, indent=1))
        tmp.replace(RESULT_FILE)
    OUT.mkdir(parents=True, exist_ok=True)
    for r in out:
        slug = re.sub(r'[^a-z0-9]+', '_', r['name'].lower()).strip('_')
        (OUT / f'{slug}.tsv').write_text('key\tdetail\n' + ''.join(f'{k}\t{d}\n' for k, d in r['failing']))
    return out


def main(argv):
    only = set(argv[argv.index('--only') + 1].split(',')) if '--only' in argv else None
    results = run(only)
    for r in results:
        print(f'{"ok  " if r["ok"] else "FAIL"} {r["name"]}: {r["summary"]} ({r["seconds"]}s)')
        for line in r['lines'][:EXAMPLES + 4]:
            print(f'       {line}')
        if not r['ok']:
            print(f'       to fix: {r["fix"]}')
    failed = [r['name'] for r in results if not r['ok']]
    print(f'\n{len(results)} checks, {len(failed)} failed' + (f' ({", ".join(failed)})' if failed else ''))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
