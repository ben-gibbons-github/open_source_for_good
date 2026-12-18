"""The spending ledger (the owner, 2026-10-28: "I want to audit the spending ... add the spending to the .html file. Let's break down where
the cost comes from").

Every model request of this project's Claude transcripts (~/.claude/projects/<this repo>/), priced once by its message id at the list
price of its model (run_report.request_cost_parts: input, cache read, cache write, output, and whether the prompt was over the long-prompt
tier), with what it was for: the coordinator session (a top-level transcript), a workflow agent (its step and employer from the agent's
label, e.g. section:audit:<key>) or a plain subagent (its agent type), and the run tag its commands name (`--tag RUN`, or a `--session`
whose run tag the evidence gateway knows). The searches are read from the search database (python/search_db/searches.sqlite), which
holds every paid search with its cost and the employers it was used for.

The scan is incremental: a transcript whose size and mtime are unchanged since the last scan is skipped, so the first scan reads every
transcript (tens of GB) and later ones only what changed.

    python3 python/spend_ledger.py scan        # update the ledger (agent/score_logs/spend.sqlite, git-ignored)
    python3 python/spend_ledger.py scan --reprice   # read every transcript again (after a price is added)
    python3 python/spend_ledger.py report      # the totals, as the dashboard shows them (JSON)
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'python'))

import run_report   # noqa: E402

PROJECTS = Path.home() / '.claude' / 'projects' / '-Users-8s-Documents-code-web-job-finder-super'
DB = ROOT / 'agent' / 'score_logs' / 'spend.sqlite'
SEARCH_DB = ROOT / 'python' / 'search_db' / 'searches.sqlite'
TAG = re.compile(rb'--tag[ =]([A-Za-z0-9_.-]+)')
SESSION = re.compile(rb'--session[ =](S[0-9a-f]{20})')

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    msg_id TEXT PRIMARY KEY,
    at TEXT,                 -- the request's timestamp (UTC ISO)
    session TEXT,            -- the top-level Claude session the transcript belongs to
    kind TEXT,               -- coordinator | workflow | subagent
    workflow TEXT,           -- the workflow run directory (wf_...), workflow agents only
    agent TEXT,              -- the agent id (agent-...), subagents only
    agent_type TEXT,
    step TEXT,               -- the label's first part (plan, notes, section, check1, verify1, ...), the agent type, or coordinator
    employer TEXT,           -- the label's last part, when the label names one
    run_tag TEXT,            -- the run its commands name
    model TEXT,
    input_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, output_tokens INTEGER,
    over_tier INTEGER,
    cost_input REAL, cost_read REAL, cost_write REAL, cost_output REAL, cost REAL   -- NULL for a model with no price
);
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, size INTEGER, mtime REAL);
CREATE INDEX IF NOT EXISTS requests_run ON requests (run_tag);
"""


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB)
    db.executescript(SCHEMA)
    return db


def session_tags() -> dict:
    """{session: run tag} from the evidence gateway's sessions table ({} when it cannot be read)."""
    try:
        import evidence_gateway as eg
        db = eg.connect()
        try:
            return {s: t for s, t in db.execute('SELECT session, run_tag FROM sessions WHERE run_tag IS NOT NULL')}
        finally:
            db.close()
    except Exception:
        return {}


def describe(path: Path) -> dict:
    """What a transcript is for, from where it sits and its .meta.json."""
    rel = path.relative_to(PROJECTS).parts
    info = {'session': rel[0].removesuffix('.jsonl'), 'kind': 'coordinator', 'workflow': None, 'agent': None, 'agent_type': None,
            'step': 'coordinator', 'employer': None}
    if 'subagents' not in rel:
        return info
    info['agent'] = path.stem
    info['kind'] = 'workflow' if 'workflows' in rel else 'subagent'
    if info['kind'] == 'workflow':
        info['workflow'] = rel[rel.index('workflows') + 1]
    meta = {}
    try:
        meta = json.loads(path.with_suffix('.meta.json').read_text())
    except (OSError, ValueError):
        pass
    info['agent_type'] = meta.get('agentType')
    label = str(meta.get('description') or '')
    if info['kind'] == 'workflow' and ':' in label:
        info['step'] = label.split(':', 1)[0]
        info['employer'] = label.rsplit(':', 1)[1].strip() or None
        if info['employer'] and re.fullmatch(r'r\d+[a-z]?', info['employer']):   # the older lanes' checkers named their round (check:audit:r1), no employer
            info['employer'] = None
    else:
        info['step'] = info['agent_type'] or (label.split(':', 1)[0] if label else 'subagent')
    return info


def requests_of(data: bytes) -> dict:
    """{message id: (timestamp, model, usage)} of a transcript's assistant messages: one per id (a message's content blocks repeat its
    usage; the largest output count is kept)."""
    out = {}
    for line in data.split(b'\n'):
        if b'"usage"' not in line or b'"assistant"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get('message') if isinstance(entry, dict) else None
        if not isinstance(message, dict) or message.get('role') != 'assistant' or not message.get('id') or not message.get('usage'):
            continue
        usage = message['usage']
        seen = out.get(message['id'])
        if seen is None or (usage.get('output_tokens') or 0) > (seen[2].get('output_tokens') or 0):
            out[message['id']] = (entry.get('timestamp'), message.get('model'), usage)
    return out


def scan(verbose: bool = True) -> dict:
    db = connect()
    known = {p: (s, m) for p, s, m in db.execute('SELECT path, size, mtime FROM files')}
    tags = session_tags()
    started, files, added = time.time(), 0, 0
    unpriced = {}
    for path in PROJECTS.rglob('*.jsonl'):
        if path.name == 'journal.jsonl':
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if known.get(str(path)) == (stat.st_size, stat.st_mtime):
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        info = describe(path)
        run_tag = None
        if info['kind'] != 'coordinator':
            # a placeholder in a quoted manual line (--tag TAG, --tag RUN-...) is not a run
            run_tag = next((m.decode() for m in TAG.findall(data) if not re.match(rb'^(?:[A-Z]|RUN|TAG|t\.)', m)), None)
            if run_tag is None:
                for s in SESSION.findall(data):
                    run_tag = tags.get(s.decode())
                    if run_tag:
                        break
        rows = []
        for msg_id, (at, model, usage) in requests_of(data).items():
            try:
                ci, cr, cw, co, over = run_report.request_cost_parts(model, usage)
                total = ci + cr + cw + co
            except ValueError:
                ci = cr = cw = co = total = None
                over = False
                unpriced[model] = unpriced.get(model, 0) + 1
            rows.append((msg_id, at, info['session'], info['kind'], info['workflow'], info['agent'], info['agent_type'], info['step'],
                         info['employer'], run_tag, model, usage.get('input_tokens') or 0, usage.get('cache_read_input_tokens') or 0,
                         usage.get('cache_creation_input_tokens') or 0, usage.get('output_tokens') or 0, int(bool(over)),
                         ci, cr, cw, co, total))
        with db:
            db.executemany('INSERT OR REPLACE INTO requests VALUES (' + ','.join('?' * 21) + ')', rows)
            db.execute('INSERT OR REPLACE INTO files VALUES (?, ?, ?)', (str(path), stat.st_size, stat.st_mtime))
        files += 1
        added += len(rows)
        if verbose and files % 2000 == 0:
            print(f'  {files} transcripts read, {added} requests ({time.time() - started:.0f} s)', flush=True)
    # A workflow agent whose commands name no run tag (a plan agent's render does; some checkers' do not) takes its workflow's.
    with db:
        db.execute("""UPDATE requests SET run_tag = (SELECT r.run_tag FROM requests r WHERE r.workflow = requests.workflow AND r.run_tag IS NOT NULL
                      GROUP BY r.run_tag ORDER BY COUNT(*) DESC LIMIT 1) WHERE run_tag IS NULL AND workflow IS NOT NULL""")
    db.close()
    out = {'transcripts_read': files, 'requests': added, 'seconds': round(time.time() - started), 'unpriced_models': unpriced}
    if verbose:
        print(json.dumps(out))
    return out


def family(tag: str | None) -> str:
    """A run tag's family: rr-lane131 -> rr-lane, rv-batch22 -> rv-batch, None -> untagged."""
    if not tag:
        return 'untagged'
    return re.sub(r'\d+[a-z]?$', '', tag) or tag


def report() -> dict:
    """The ledger's totals for the dashboard."""
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    q = lambda sql, args=(): db.execute(sql, args).fetchall()   # noqa: E731
    parts = 'ROUND(SUM(cost),2), ROUND(SUM(cost_input),2), ROUND(SUM(cost_read),2), ROUND(SUM(cost_write),2), ROUND(SUM(cost_output),2), ' \
            'ROUND(SUM(CASE WHEN over_tier THEN cost ELSE 0 END),2), COUNT(*)'
    out = {'scannedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'priceNote': 'list prices: Haiku 5.5 $0.10/$0.50 per M tokens '
           '($0.50/$2.50 for a prompt over 100K tokens), Opus 5.5 $4/$20; cache reads 0.1x (Opus 0.05x), cache writes 1.25x (5 min) or 2x (1 h)'}
    cols = ['cost', 'input', 'cacheRead', 'cacheWrite', 'output', 'overTier', 'requests']
    rowd = lambda r, lead: dict(zip(lead + cols, r))   # noqa: E731
    out['total'] = rowd(q(f'SELECT {parts} FROM requests')[0], [])
    out['unpriced'] = [{'model': m, 'requests': n} for m, n in q('SELECT model, COUNT(*) FROM requests WHERE cost IS NULL GROUP BY model')]
    out['byModel'] = [rowd(r, ['model']) for r in q(f'SELECT model, {parts} FROM requests GROUP BY model ORDER BY 2 DESC')]
    out['byKind'] = [rowd(r, ['kind']) for r in q(f'SELECT kind, {parts} FROM requests GROUP BY kind ORDER BY 2 DESC')]
    out['byDay'] = [rowd(r, ['day']) for r in q(f'SELECT substr(at,1,10), {parts} FROM requests WHERE at IS NOT NULL GROUP BY 1 ORDER BY 1')]
    fam = {}
    for tag, *vals in q(f'SELECT run_tag, {parts} FROM requests WHERE kind != "coordinator" GROUP BY run_tag'):
        f = fam.setdefault(family(tag), {'family': family(tag), 'runs': 0, **{c: 0.0 for c in cols}})
        f['runs'] += 1
        for c, v in zip(cols, vals):
            f[c] += v or 0
    out['byFamily'] = sorted(({k: (round(v, 2) if isinstance(v, float) else v) for k, v in f.items()} for f in fam.values()),
                             key=lambda f: -f['cost'])
    # The re-score's steps (the section-writer lanes, rerecord_batch_v5: plan, notes, section, check1, verify1, check2, verify2).
    lanes = "run_tag LIKE 'rr-lane%'"
    out['laneSteps'] = [rowd(r, ['step', 'agents']) for r in q(
        f'SELECT step, COUNT(DISTINCT agent), {parts} FROM requests WHERE {lanes} GROUP BY step ORDER BY 3 DESC')]
    out['laneEmployers'] = q(f"SELECT COUNT(DISTINCT employer) FROM requests WHERE {lanes} AND employer IS NOT NULL")[0][0]
    out['topEmployers'] = [{'employer': e, 'cost': c, 'requests': n} for e, c, n in q(
        f'SELECT employer, ROUND(SUM(cost),2), COUNT(*) FROM requests WHERE {lanes} AND employer IS NOT NULL GROUP BY employer ORDER BY 2 DESC LIMIT 15')]
    dist = [c for (c,) in q(f'SELECT SUM(cost) FROM requests WHERE {lanes} AND employer IS NOT NULL GROUP BY employer ORDER BY 1')]
    out['laneEmployerCost'] = ({'employers': len(dist), 'median': round(dist[len(dist) // 2], 3), 'p90': round(dist[int(len(dist) * 0.9)], 3),
                                'max': round(dist[-1], 2), 'mean': round(sum(dist) / len(dist), 3)} if dist else None)
    out['reviewSteps'] = [rowd(r, ['family', 'agents']) for r in q(
        f"""SELECT CASE WHEN run_tag LIKE 'rv-%' THEN 'review (rv-)' WHEN run_tag LIKE 'au-%' THEN 'audit (au-)' END, COUNT(DISTINCT agent), {parts}
            FROM requests WHERE run_tag LIKE 'rv-%' OR run_tag LIKE 'au-%' GROUP BY 1 ORDER BY 3 DESC""")]
    db.close()
    out['searches'] = search_spend()
    # Recorded by the re-score's lanes: answers of a section-writer run (by claude-hand:rw...) since 9.129.0's lanes began (2026-10-27 18:00 UTC)
    recorded = set()
    tracked = ROOT / 'python/experiments/hand_answers/pipeline_hand.jsonl'
    for line in tracked.open() if tracked.exists() else []:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if str(row.get('by', '')).startswith('claude-hand:rw') and str(row.get('at') or '') >= '2026-10-27T18':
            recorded.add(row.get('key'))
    out['laneRecorded'] = len(recorded)
    out['perEmployerRows'] = per_employer(recorded)
    out['pipeline'] = pipeline_steps(recorded)
    return out


# The current pipeline's steps in order (rerecord_batch_v5: the section-writer lanes, manual 2.x), then the two review passes. What
# each does, in plain words, for the dashboard.
PIPELINE_STEPS = [
    ('plan', 'Plan', 'renders the employer\'s plan and opens one session per later step (code only, one short agent)'),
    ('notes', 'Item notes', 'shard readers, 100 evidence items each: one line per item (use with spans, a set-aside reason, or skip)'),
    ('section', 'Section writers', 'three writers (audit, impact, quality of life), each drafting its section from the notes and items'),
    ('check1', 'Round-1 checks', 'one checker per section (and counts, considered) reading the draft against the cited items'),
    ('verify1', 'Verify', 'one agent reads the merged draft, the findings and the dry check, rewrites the answer and passes the checks'),
    ('check2', 'Round-2 checks', 'the section checkers again, on the verified answer'),
    ('verify2', 'Final verify', 'applies the round-2 findings and records the answer (held for review)'),
]


def current_workflows(db) -> list:
    """The workflows of the current pipeline shape (section writers and round-2 checks, no whole-draft writer), oldest first, with the
    time of their first request."""
    return db.execute("""SELECT workflow, MIN(at) FROM requests WHERE workflow IS NOT NULL GROUP BY workflow
                         HAVING SUM(step = 'check2') > 0 AND SUM(step = 'section') > 0 AND SUM(step = 'draft') = 0 ORDER BY 2""").fetchall()


def step_rows(db, workflows: list, recorded: set) -> dict:
    """Per step of PIPELINE_STEPS over WORKFLOWS: agents, agents per employer, requests, cost per employer started and per recorded
    employer, per agent, mean and peak prompt size, the share over the 100K tier, and the input / cache read / cache write / output
    dollars."""
    if not workflows:
        return {'employers': 0, 'recorded': 0, 'steps': []}
    ph = ','.join('?' * len(workflows))
    employers = {e for (e,) in db.execute(f'SELECT DISTINCT employer FROM requests WHERE workflow IN ({ph}) AND employer IS NOT NULL', workflows)}
    rec = len(employers & recorded)
    tags = sorted({t for (t,) in db.execute(f'SELECT DISTINCT run_tag FROM requests WHERE workflow IN ({ph}) AND run_tag IS NOT NULL', workflows)})
    rows = []
    for step, title, what in PIPELINE_STEPS:
        r = db.execute(f"""SELECT COUNT(DISTINCT agent), COUNT(*), SUM(cost), SUM(cost_input), SUM(cost_read), SUM(cost_write), SUM(cost_output),
                              SUM(CASE WHEN over_tier THEN cost ELSE 0 END), AVG(input_tokens + cache_read_tokens + cache_write_tokens),
                              MAX(input_tokens + cache_read_tokens + cache_write_tokens), SUM(output_tokens)
                              FROM requests WHERE workflow IN ({ph}) AND step = ?""", workflows + [step]).fetchone()
        agents, reqs, cost = r[0] or 0, r[1] or 0, r[2] or 0.0
        rows.append({'step': step, 'title': title, 'what': what, 'agents': agents, 'agentsPerEmployer': agents / len(employers) if employers else 0,
                     'requests': reqs, 'requestsPerAgent': reqs / agents if agents else 0, 'cost': cost,
                     'perEmployer': cost / len(employers) if employers else 0, 'perRecorded': cost / rec if rec else None,
                     'perAgent': cost / agents if agents else 0, 'input': r[3] or 0, 'cacheRead': r[4] or 0, 'cacheWrite': r[5] or 0,
                     'output': r[6] or 0, 'overTier': r[7] or 0, 'meanPromptK': (r[8] or 0) / 1000, 'peakPromptK': (r[9] or 0) / 1000,
                     'outputKPerAgent': (r[10] or 0) / agents / 1000 if agents else 0})
    return {'employers': len(employers), 'recorded': rec, 'runs': tags, 'workflows': len(workflows), 'steps': rows}


def pipeline_steps(recorded: set) -> dict:
    """The current pipeline's cost by step: the latest tranche (the current-shape workflows started within 30 minutes of the newest, launched together), the
    earlier runs of the same shape, the review and audit passes per employer read, and the searches per employer."""
    import datetime as _dt
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    try:
        wfs = current_workflows(db)
        if not wfs:
            return {}
        when = lambda at: _dt.datetime.fromisoformat(at.replace('Z', '+00:00'))   # noqa: E731
        newest = when(wfs[-1][1])
        latest = [w for w, at in wfs if (newest - when(at)).total_seconds() <= 1800]
        earlier = [w for w, at in wfs if w not in latest]
        since = min(at for _w, at in wfs)
        passes = []
        for prefix, title, what in (('rv-', 'Review pass 1', 'a reviewer reads the held answer in full against its items, then fixes, '
                                     'releases, reasks or leaves it held'),
                                    ('au-', 'Audit pass 2', 'a checker gives one verdict on a released answer (a sample)')):
            r = db.execute("""SELECT COUNT(DISTINCT employer), COUNT(DISTINCT agent), COUNT(*), SUM(cost), SUM(cost_input), SUM(cost_read),
                                 SUM(cost_write), SUM(cost_output), SUM(CASE WHEN over_tier THEN cost ELSE 0 END),
                                 AVG(input_tokens + cache_read_tokens + cache_write_tokens), MAX(input_tokens + cache_read_tokens + cache_write_tokens)
                                 FROM requests WHERE run_tag LIKE ? AND at >= ? AND employer IS NOT NULL""", (prefix + '%', since)).fetchone()
            n = r[0] or 0
            passes.append({'title': title, 'what': what, 'employers': n, 'agents': r[1] or 0, 'requests': r[2] or 0, 'cost': r[3] or 0,
                           'perEmployer': (r[3] or 0) / n if n else 0, 'input': r[4] or 0, 'cacheRead': r[5] or 0, 'cacheWrite': r[6] or 0,
                           'output': r[7] or 0, 'overTier': r[8] or 0, 'meanPromptK': (r[9] or 0) / 1000, 'peakPromptK': (r[10] or 0) / 1000})
        return {'latest': step_rows(db, latest, recorded), 'earlier': step_rows(db, earlier, recorded), 'passes': passes}
    finally:
        db.close()


STEP_GROUPS = {'notes': 'notes', 'plan': 'plan', 'render': 'plan', 'section': 'write', 'draft': 'write', 'check': 'checks', 'check1': 'checks',
               'check2': 'checks', 'verify1': 'verify', 'verify2': 'verify'}


def per_employer(recorded: set) -> list:
    """One row per employer the re-score lanes worked on: its lane token cost by step group (plan, notes, write, checks, verify), its
    review and audit agents' cost (rv- and au- runs), its paid searches (employer_searches), the total, and whether a lane recorded it.
    Agents started one at a time (before the lanes) name no employer reliably and are not split by employer."""
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    rows = {}
    try:
        for employer, tag, step, cost, n in db.execute(
                """SELECT employer, run_tag, step, SUM(cost), COUNT(*) FROM requests WHERE employer IS NOT NULL AND
                   (run_tag LIKE 'rr-lane%' OR run_tag LIKE 'rv-%' OR run_tag LIKE 'au-%') GROUP BY employer, run_tag LIKE 'rr-lane%', run_tag LIKE 'rv-%', step"""):
            r = rows.setdefault(employer, {'employer': employer, 'plan': 0.0, 'notes': 0.0, 'write': 0.0, 'checks': 0.0, 'verify': 0.0,
                                           'review': 0.0, 'audit': 0.0, 'searches': 0.0, 'requests': 0})
            if tag.startswith('rr-lane'):
                r[STEP_GROUPS.get(step, 'checks')] += cost or 0
            else:
                r['review' if tag.startswith('rv-') else 'audit'] += cost or 0
            r['requests'] += n
    finally:
        db.close()
    rows = {k: v for k, v in rows.items() if v['plan'] + v['notes'] + v['write'] + v['checks'] + v['verify'] > 0}
    if SEARCH_DB.exists() and rows:
        sdb = sqlite3.connect(f'file:{SEARCH_DB}?mode=ro', uri=True)
        try:
            keys = list(rows)
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                for employer, cost in sdb.execute(
                        f'SELECT e.employer, SUM(s.cost) FROM employer_searches e JOIN searches s ON s.cache_key = e.cache_key '
                        f'WHERE e.employer IN ({",".join("?" * len(chunk))}) GROUP BY e.employer', chunk):
                    rows[employer]['searches'] = cost or 0
        finally:
            sdb.close()
    out = []
    for r in rows.values():
        r['tokens'] = r['plan'] + r['notes'] + r['write'] + r['checks'] + r['verify'] + r['review'] + r['audit']
        r['total'] = r['tokens'] + r['searches']
        r['recorded'] = r['employer'] in recorded
        out.append({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    return sorted(out, key=lambda r: -r['total'])


def search_spend() -> dict:
    """The paid searches: by provider and day, and per employer (an employer's searches are the ones linked to it in employer_searches;
    a search used for two employers counts for each)."""
    if not SEARCH_DB.exists():
        return {'error': 'no search database'}
    db = sqlite3.connect(f'file:{SEARCH_DB}?mode=ro', uri=True)
    try:
        prov = [{'provider': p, 'searches': n, 'cost': round(c or 0, 2)} for p, n, c in
                db.execute('SELECT provider, COUNT(*), SUM(cost) FROM searches GROUP BY provider ORDER BY 3 DESC')]
        days = [{'day': d, 'searches': n, 'cost': round(c or 0, 2)} for d, n, c in
                db.execute('SELECT substr(asked_at,1,10), COUNT(*), SUM(cost) FROM searches WHERE asked_at IS NOT NULL GROUP BY 1 ORDER BY 1')]
        per = [c for (c,) in db.execute('SELECT SUM(s.cost) FROM employer_searches e JOIN searches s ON s.cache_key = e.cache_key '
                                        'GROUP BY e.employer ORDER BY 1')]
        how = [{'how': h, 'searches': n, 'cost': round(c or 0, 2)} for h, n, c in db.execute(
            'SELECT e.how, COUNT(*), SUM(s.cost) FROM employer_searches e JOIN searches s ON s.cache_key = e.cache_key GROUP BY e.how ORDER BY 3 DESC')]
        per = [p or 0 for p in per]
        return {'byProvider': prov, 'byDay': days, 'byHow': how, 'total': round(sum(p['cost'] for p in prov), 2),
                'perEmployer': ({'employers': len(per), 'median': round(per[len(per) // 2], 3), 'p90': round(per[int(len(per) * 0.9)], 3),
                                 'mean': round(sum(per) / len(per), 3), 'max': round(per[-1], 2)} if per else None)}
    finally:
        db.close()


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'scan':
        if '--reprice' in sys.argv:   # every transcript read again (a price added to run_report.PRICES)
            with connect() as db:
                db.execute('DELETE FROM files')
        scan()
    elif command == 'report':
        print(json.dumps(report(), indent=1))
    else:
        print(__doc__)
        sys.exit(2)
