"""Guardrails batch 2 (the owner, 2026-10-25: "Add as many server stopping asserts as you can"): the data-safety and process
checks that live on the Python side of the repository (ledgers, git, backups, the queue, the review table, budgets, isolation).
guardrails.md (section "Batch 2") says what each one asserts and how to fix it.

    python3 python/guardrails_check.py                  # run every check, print them, write server/cache/guardrails_check.json
    python3 python/guardrails_check.py --only ledgers   # one check (by key: ledgers uncommitted backups workers held hide
                                                          models isolation searches budget image)
    python3 python/guardrails_check.py build-chains [--history N]   # (re)build the hash chains from the current files, scan N git commits
    python3 python/guardrails_check.py lock-hide-rules  # after `ai_batch.py unhidden` is empty: lock the hide rules' fingerprint

The DEV server's start reads server/cache/guardrails_check.json (SafetyGuardrails.ts): a missing, stale (over 12 hours) or failing
file stops it. Every check is read-only on the data, except that a passing ledger check appends the new rows to the chain files
(python/guardrails/chains/*.chain, committed beside the ledgers) and the uncommitted check keeps python/guardrails/state.json.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RESULT_FILE = ROOT / 'server' / 'cache' / 'guardrails_check.json'
CHAIN_DIR = HERE / 'guardrails' / 'chains'
STATE_FILE = HERE / 'guardrails' / 'state.json'
CACHE_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
HIDE_LOCK = ROOT / 'server' / 'data' / 'hide_rules_lock.json'
BACKUP_ROOT = Path(os.environ.get('GUARDRAIL_BACKUP_ROOT', str(Path.home() / 'job_finder_super_backups')))

EXAMPLES = 20
# 6: the append-only ledgers (the owner, 2026-10-25). Name -> path from the repository root.
LEDGERS = {
    'pipeline_hand': 'python/experiments/hand_answers/pipeline_hand.jsonl',
    'vibe_grades': 'python/vibe/grades.jsonl',
    'legal_checks': 'python/experiments/legal_checks/ledger.jsonl',
}
# 7: tracked data whose uncommitted rows are at risk (the 2026-10-17 loss of 1,015 hand rows)
DATA_PATHS = ['python/experiments/hand_answers', 'python/vibe', 'python/experiments/legal_checks', 'server/data/legal_checks.json',
              'agent/score_logs/outcomes.tsv']
UNCOMMITTED_MINUTES = 60
# 8
BACKUP_KINDS = ('ranks', 'searches', 'scorecards', 'receipts', 'review', 'checker_holds', 'audit_queue', 'agent_suspensions')   # 2026-10-27 (item 6)
BACKUP_MAX_HOURS = 26
# 11
# 9: released rows whose answer item is gone and that were reviewed before this check existed (renames purged old batch items): counted, not failed
RELEASED_LEGACY_BEFORE_MS = int(datetime.datetime(2026, 10, 25, tzinfo=datetime.timezone.utc).timestamp() * 1000)
HELD_MAX = 500
HELD_MAX_DAYS = 7
# 13: the models an answer's writer may be. Hand answers record theirs from MODEL_FROM (before: "unrecorded", as history shows).
HAND_MODELS = {'haiku', 'sonnet', 'fable'}
GEMINI_MODELS = {'gemini-3.8-flash', 'gemini-3.5-flash', 'gemini-3.5-flash-lite'}
MODEL_FROM = datetime.datetime(2026, 10, 27, tzinfo=datetime.timezone.utc)   # a day after the rule, for the workers' brief to carry --model
VIBE_MODELS = {'haiku', 'sonnet', 'fable'}
VIBE_MODEL_FROM = '2026-10-25'
# 16
BUDGET_STOP = 0.95


def check(key, name, ok, summary, lines=(), fix=''):
    return {'key': key, 'name': name, 'ok': bool(ok), 'summary': summary, 'lines': list(lines), **({'fix': fix} if fix and not ok else {})}


def git(*args, cwd=ROOT, check_ok=False):
    out = subprocess.run(['git', *args], cwd=cwd, capture_output=True)
    return out.stdout.decode('utf-8', 'replace') if out.returncode == 0 or not check_ok else ''


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── 6: append-only ledgers ──────────────────────────────────────────────────────────────────────────────────────────────
def complete_lines(data: bytes) -> list:
    """The ledger's whole lines (a last line still being written, with no newline yet, is not one)."""
    end = data.rfind(b'\n')
    if end < 0:
        return []
    return [line for line in data[:end].split(b'\n')]


def chain_of(lines) -> list:
    """['<line hash> <chain hash>', ...]: the chain hash covers every earlier line, so any removed or changed line shows."""
    out, prev = [], ''
    for line in lines:
        h = sha(line)[:16]
        prev = sha((prev + h).encode())[:16]
        out.append(f'{h} {prev}')
    return out


def read_chain(path: Path) -> list:
    return path.read_text().split('\n')[:-1] if path.exists() and path.stat().st_size else []


def compare_chain(stored: list, lines: list) -> dict:
    """What happened to the ledger's earlier rows since the chain was stored."""
    now = chain_of(lines)
    first = next((i for i, (a, b) in enumerate(zip(stored, now)) if a != b), None)
    if first is None and len(now) < len(stored):
        first = len(now)
    have = Counter(entry.split()[0] for entry in now)
    lost = Counter(entry.split()[0] for entry in stored)
    lost.subtract(have)
    missing = sum(n for n in lost.values() if n > 0)
    return {'now': now, 'first_bad': first, 'missing': missing, 'removed': max(0, len(stored) - len(now))}


def head_lines(rel: str):
    out = subprocess.run(['git', 'show', f'HEAD:{rel}'], cwd=ROOT, capture_output=True)
    return complete_lines(out.stdout) if out.returncode == 0 else None


def ledger_check(ledgers=None, chain_dir=CHAIN_DIR, root=ROOT, extend=True, use_git=True):
    ledgers = ledgers or LEDGERS
    problems, lines_out, total_rows = [], [], 0
    for name, rel in ledgers.items():
        path = root / rel
        if not path.exists():
            problems.append(f'{name}: the ledger {rel} is missing')
            continue
        lines = complete_lines(path.read_bytes())
        total_rows += len(lines)
        chain_file = chain_dir / f'{name}.chain'
        stored = read_chain(chain_file)
        if not chain_file.exists():
            problems.append(f'{name}: no chain file ({chain_file.relative_to(root) if root in chain_file.parents else chain_file}): run build-chains')
            continue
        cmp = compare_chain(stored, lines)
        bad = []
        if cmp['first_bad'] is not None:
            bad.append(f'first row changed or removed: line {cmp["first_bad"] + 1} of {len(stored)} chained')
        if cmp['missing']:
            bad.append(f'{cmp["missing"]} earlier rows no longer in the file ({cmp["removed"]} fewer lines)')
        # The committed copy of the file and of its chain (git history): nothing in HEAD may be missing now.
        if use_git and not bad:
            head = head_lines(rel)
            if head:
                now_set = Counter(sha(line)[:16] for line in lines)
                lost = Counter(sha(line)[:16] for line in head)
                lost.subtract(now_set)
                gone = sum(n for n in lost.values() if n > 0)
                if gone:
                    bad.append(f'{gone} rows of the committed (HEAD) file are gone or changed in the working file')
            head_chain = git('show', f'HEAD:{chain_file.relative_to(root)}').split('\n')[:-1] if root == ROOT else []
            if head_chain and cmp['first_bad'] is None and stored[:len(head_chain)] != head_chain:
                bad.append('the chain file no longer starts with its committed copy')
        if bad:
            problems.append(f'{name} ({rel}): ' + '; '.join(bad))
        else:
            lines_out.append(f'ok   {name}: {len(lines):,} rows chained ({len(stored):,} before this run, {len(lines) - len(stored):,} new)')
            if extend and len(lines) > len(stored):
                chain_file.write_text('\n'.join(cmp['now']) + '\n')
    return check('ledgers', 'ledgers append-only', not problems,
                 f'{len(ledgers)} ledgers, {total_rows:,} rows: ' + (f'{len(problems)} changed or lost rows.' if problems else 'no earlier row removed or changed.'),
                 lines_out + [f'FAIL {p}' for p in problems[:EXAMPLES]],
                 'restore the ledger from git (git show HEAD:PATH > PATH after saving the new rows; never checkout a directory) or, for a deliberate '
                 'correction the owner approved, rebuild the chain: python3 python/guardrails_check.py build-chains')


def build_chains(history=0, ledgers=None, chain_dir=CHAIN_DIR, root=ROOT):
    chain_dir.mkdir(parents=True, exist_ok=True)
    for name, rel in (ledgers or LEDGERS).items():
        path = root / rel
        lines = complete_lines(path.read_bytes())
        (chain_dir / f'{name}.chain').write_text('\n'.join(chain_of(lines)) + ('\n' if lines else ''))
        print(f'{name}: chained {len(lines):,} rows')
        if history:
            commits = [c for c in git('log', '--format=%H', '--', rel).split() if c]
            if not commits:
                continue
            step = max(1, len(commits) // history)
            picked = commits[::step][:history] + [commits[-1]]
            now_set = Counter(sha(line)[:16] for line in lines)
            worst = (0, '')
            for commit in dict.fromkeys(picked):
                out = subprocess.run(['git', 'show', f'{commit}:{rel}'], cwd=ROOT, capture_output=True)
                if out.returncode:
                    continue
                old = complete_lines(out.stdout)
                lost = Counter(sha(line)[:16] for line in old)
                lost.subtract(now_set)
                gone = sum(n for n in lost.values() if n > 0)
                if gone > worst[0]:
                    worst = (gone, commit[:10])
            print(f'  history: {len(set(picked))} of {len(commits)} commits compared; most rows of an old version gone or changed now: '
                  f'{worst[0]:,}' + (f' (commit {worst[1]})' if worst[0] else ''))


# ── 7: uncommitted data ─────────────────────────────────────────────────────────────────────────────────────────────────
def parse_at(text):
    try:
        return datetime.datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


def uncommitted_check(paths=None, state_file=STATE_FILE, now=None, cwd=ROOT):
    now = now or time.time()
    paths = paths or DATA_PATHS
    status = subprocess.run(['git', 'status', '--porcelain', '-uall', '--', *paths], cwd=cwd, capture_output=True).stdout.decode('utf-8', 'replace')
    dirty = {}
    for line in status.splitlines():
        if len(line) > 3:
            dirty[line[3:].strip().strip('"')] = line[:2]
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    seen = {p: state.get(p, now) for p in dirty}   # first seen dirty
    old, lines = [], []
    for p, code in sorted(dirty.items()):
        first = seen[p]
        # The oldest uncommitted row's own time, when the rows say it (`at`): a worker's rows are written when they are made.
        if p.endswith('.jsonl') and code.strip() == 'M':
            diff = subprocess.run(['git', 'diff', 'HEAD', '-U0', '--', p], cwd=cwd, capture_output=True).stdout.decode('utf-8', 'replace')
            times = []
            for row in diff.splitlines():
                if row.startswith('+{') and '"at"' in row[:2000]:
                    m = re.search(r'"at": "([^"]+)"', row)
                    t = parse_at(m.group(1)) if m else None
                    if t:
                        times.append(t)
            if times:
                first = min(first, min(times))
        age = (now - first) / 60
        if age > UNCOMMITTED_MINUTES:
            old.append(f'{p} ({code.strip()}): uncommitted for {age / 60:.1f} hours')
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(seen))
    except OSError:
        pass
    lines.append(f'{len(dirty)} data paths with uncommitted changes; {len(old)} older than {UNCOMMITTED_MINUTES} minutes')
    return check('uncommitted', 'uncommitted data', not old, f'{len(dirty)} data paths have uncommitted changes; {len(old)} for over {UNCOMMITTED_MINUTES} minutes.',
                 lines + [f'FAIL {o}' for o in old[:EXAMPLES]],
                 'commit them now: git commit --only PATH ... -m "..." (never checkout, restore, reset or stash a directory: workers\' rows live there)')


# ── 8: backups ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def newest_backup(kind, root=None):
    folder = (root or BACKUP_ROOT) / kind
    done = [p for p in folder.glob('*') if p.is_file() and not p.name.endswith('.partial')] if folder.exists() else []
    return max(done, key=lambda p: p.stat().st_mtime, default=None)


def backups_check(root=None, now=None):
    now = now or time.time()
    root = root or BACKUP_ROOT
    lines, stale = [], []
    for kind in BACKUP_KINDS:
        newest = newest_backup(kind, root)
        if newest is None:
            stale.append(f'{kind}: no backup in {root / kind}')
            continue
        age = (now - newest.stat().st_mtime) / 3600
        lines.append(f'{"ok  " if age <= BACKUP_MAX_HOURS else "FAIL"} {kind}: {newest.name} ({newest.stat().st_size / 1e6:,.0f} MB, {age:.1f} hours old)')
        if age > BACKUP_MAX_HOURS:
            stale.append(f'{kind}: newest backup is {age:.1f} hours old (over {BACKUP_MAX_HOURS})')
    return check('backups', 'daily backups', not stale, f'{len(BACKUP_KINDS)} backup kinds in {root}: ' + (f'{len(stale)} missing or over {BACKUP_MAX_HOURS} hours old.' if stale else f'all under {BACKUP_MAX_HOURS} hours old.'),
                 lines + [f'FAIL {s}' for s in stale], f'python3 python/backup_data.py (daily; to {root})')


# ── 9: one worker per key, no released row replaced ─────────────────────────────────────────────────────────────────────
def ro(path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=60)


def workers_check(ranks_db=None, cache_db=None, plain_name=None):
    problems = []
    live = []
    ranks_path = ranks_db or (HERE / 'vibe' / 'ranks.sqlite')
    if Path(ranks_path).exists():
        r = ro(ranks_path)
        live = r.execute("SELECT worker, key FROM claims WHERE worker NOT LIKE 'done:%'").fetchall()
        r.close()
    by_worker = {}
    for worker, key in live:
        by_worker.setdefault(worker, []).append(key)
    for worker, keys in sorted(by_worker.items()):
        if len(keys) > 1:
            problems.append(f'worker {worker} holds {len(keys)} live claims: {", ".join(sorted(keys)[:4])}')
    if plain_name is None:
        sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE / 'vibe')); sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
        from score_queue import plain_name  # noqa: PLC0415
    names = {}
    for worker, key in live:
        names.setdefault(plain_name(key), []).append((worker, key))
    for name, claims in sorted(names.items()):
        if len({w for w, _ in claims}) > 1:
            problems.append(f'one employer claimed by two live workers: ' + ', '.join(f'{k} ({w})' for w, k in claims))
    released = replaced = legacy = 0
    c = ro(cache_db or CACHE_DB)
    try:
        rows = c.execute("""SELECT r.local_id, r.key, r.reviewed_at_ms, i.answered_at_ms, i.local_id FROM ai_batch_review r
                            LEFT JOIN ai_batch_items i ON i.local_id = r.local_id AND i.task = r.task AND i.key = r.key
                            WHERE r.status = 'released'""").fetchall()
    finally:
        c.close()
    for local_id, key, reviewed, answered, item_local in rows:
        released += 1
        if item_local is None and (reviewed or 0) < RELEASED_LEGACY_BEFORE_MS:
            legacy += 1
        elif item_local is None:
            replaced += 1
            problems.append(f'released row {local_id} / {key} has no answer item any more')
        elif reviewed and answered and answered > reviewed + 5000:
            replaced += 1
            problems.append(f'released row {local_id} / {key}: its answer was rewritten {(answered - reviewed) / 3600000:.1f} hours after release')
    return check('workers', 'one worker per key', not problems,
                 f'{len(live)} live claims by {len(by_worker)} workers; {released:,} released rows, {replaced} replaced: {len(problems)} problems.',
                 [f'{legacy} released rows reviewed before 2026-10-25 have lost their answer item (old batch items; counted, not failed)'] + [f'FAIL {p}' for p in problems[:EXAMPLES]],
                 'release the duplicate claim (rank_db.finish) and re-read the replaced answer: ai_batch.py reask KEY --note "..." (a released answer is only replaced by a new review)')


# ── 11: held-queue limits ───────────────────────────────────────────────────────────────────────────────────────────────
def held_check(cache_db=None, now_ms=None, limit=HELD_MAX, max_days=HELD_MAX_DAYS):
    now_ms = now_ms or int(time.time() * 1000)
    c = ro(cache_db or CACHE_DB)
    try:
        rows = c.execute("SELECT key, held_at_ms FROM ai_batch_review WHERE status = 'held'").fetchall()
    finally:
        c.close()
    old = sorted([(now_ms - at) / 86400000, key] for key, at in rows if (now_ms - at) / 86400000 > max_days)[::-1]
    problems = []
    if len(rows) > limit:
        problems.append(f'{len(rows)} answers are held (limit {limit})')
    if old:
        problems.append(f'{len(old)} held over {max_days} days (oldest {old[0][1]}: {old[0][0]:.1f} days)')
    return check('held', 'held-answer queue', not problems, f'{len(rows)} held answers (limit {limit}); {len(old)} held over {max_days} days.',
                 [f'FAIL {p}' for p in problems] + [f'  {k}: {d:.1f} days' for d, k in old[:EXAMPLES]],
                 'python3 python/ai_batch.py review, then read, release/reask/discard each (CLAUDE.md; never in bulk)')


# ── 12: hide rules ──────────────────────────────────────────────────────────────────────────────────────────────────────
def hide_fingerprint(live_site=None):
    """The hide rules, canonical: the same JSON the server builds from RedFlagHiding.ts (allegation_gravity, set by the claim checks, is left out)."""
    if live_site is None:
        sys.path.insert(0, str(HERE))
        import live_site  # noqa: PLC0415
    text = json.dumps({'floors': [live_site.MEAN_FLOOR, live_site.ANY_FLOOR, live_site.OVERALL_FLOOR],
                       'rules': sorted([part, key, sorted(levels)] for part, key, levels in live_site.HIDE_RULES),
                       'sized': sorted(live_site.SIZED), 'sizedRules': sorted(live_site.SIZED_RULES)}, sort_keys=True, separators=(',', ':'))
    return sha(text.encode()), text


def hide_check(lock_file=HIDE_LOCK, unhidden=None):
    fingerprint, _ = hide_fingerprint()
    problems = []
    try:
        lock = json.loads(lock_file.read_text())
    except (OSError, ValueError):
        lock = {}
    if lock.get('fingerprint') != fingerprint:
        problems.append(f'the hide rules (live_site.py) fingerprint {fingerprint[:12]} is not the locked one ({str(lock.get("fingerprint"))[:12] or "no lock"}): '
                        'the rules changed (or never were locked) since `unhidden` was last read to empty')
    if unhidden is None:
        sys.path.insert(0, str(HERE))
        import ai_batch  # noqa: PLC0415
        unhidden = ai_batch.unhidden()
    for key, name, skipped in unhidden[:EXAMPLES]:
        problems.append(f'unhidden, skipped claims never checked: {name} ({key}), {skipped} claims')
    if len(unhidden) > EXAMPLES:
        problems.append(f'... and {len(unhidden) - EXAMPLES} more unhidden answers')
    return check('hide', 'hide rules consistent', not problems, f'hide rules fingerprint {fingerprint[:12]} ({"locked" if lock.get("fingerprint") == fingerprint else "NOT locked"}); {len(unhidden)} unhidden answers with unchecked claims.',
                 [f'FAIL {p}' for p in problems],
                 'python3 python/ai_batch.py unhidden: reopen and read each in full (CLAUDE.md), release; then python3 python/guardrails_check.py lock-hide-rules')


def lock_hide_rules():
    sys.path.insert(0, str(HERE))
    import ai_batch  # noqa: PLC0415
    found = ai_batch.unhidden()
    if found:
        raise SystemExit(f'{len(found)} unhidden answers still need a full read ({", ".join(k for k, _, _ in found[:5])}): read them first. Not locked.')
    fingerprint, text = hide_fingerprint()
    HIDE_LOCK.write_text(json.dumps({'fingerprint': fingerprint, 'rules': json.loads(text), 'lockedAt': datetime.datetime.now().isoformat(timespec='seconds'),
                                     'note': 'written by python/guardrails_check.py lock-hide-rules once `ai_batch.py unhidden` was empty'}, indent=1) + '\n')
    print('locked', fingerprint)


# ── 13: every answer records its model ──────────────────────────────────────────────────────────────────────────────────
def models_check(cache_db=None, ledger=None, grades=None, model_from=MODEL_FROM, vibe_from=VIBE_MODEL_FROM):
    ledger = ledger or ROOT / LEDGERS['pipeline_hand']
    grades = grades or ROOT / LEDGERS['vibe_grades']
    hand_model = {}
    with Path(ledger).open('rb') as f:
        for line in f:
            if b'writer_model' in line:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                hand_model[(r.get('local_id'), r.get('key'))] = str(r.get('writer_model') or '').lower()
    c = ro(cache_db or CACHE_DB)
    try:
        keys = {k for (k,) in c.execute("SELECT employer_key FROM scraped_employer_cache WHERE scorecard_json != ''")}
        latest = {}
        for key, local_id, model, answered in c.execute("""SELECT i.key, i.local_id, j.model, i.answered_at_ms FROM ai_batch_items i
              LEFT JOIN ai_batch_jobs j ON j.local_id = i.local_id WHERE i.task = 'company-ai' AND i.applied_at_ms > 0 ORDER BY i.applied_at_ms"""):
            if (model or '') in ('reapply', 'recheck'):
                continue
            latest[key] = (local_id, model or '', answered or 0)
    finally:
        c.close()
    counts, problems = Counter(), []
    cutoff_ms = model_from.timestamp() * 1000
    for key in sorted(keys):
        item = latest.get(key)
        if item is None:
            counts['no applied batch item (older answer)'] += 1
            continue
        local_id, model, answered = item
        if model.startswith('claude-hand'):
            written = hand_model.get((local_id, key), '')
            if written in HAND_MODELS:
                counts[f'hand, {written}'] += 1
            elif written:
                counts['hand, model not allowed'] += 1
                problems.append(f'{key}: hand answer by model "{written}" (allowed: {", ".join(sorted(HAND_MODELS))})')
            elif answered >= cutoff_ms:
                counts['hand, model missing (written after the cutoff)'] += 1
                problems.append(f'{key}: hand answer {local_id} written {datetime.datetime.fromtimestamp(answered / 1000).date()} records no model')
            else:
                counts[f'hand, unrecorded (before {model_from.date()}, as history shows)'] += 1
        elif model in GEMINI_MODELS:
            counts[f'model answer, {model}'] += 1
        else:
            counts['model answer, model not allowed'] += 1
            problems.append(f'{key}: writer model "{model or "none recorded"}" is not in the allowed set')
    vibe = Counter()
    with Path(grades).open('rb') as f:
        for line in f:
            r = json.loads(line)
            if (r.get('date') or '') >= vibe_from:
                m = str(r.get('model') or '').lower()
                if m in VIBE_MODELS:
                    vibe['recorded'] += 1
                else:
                    vibe['missing'] += 1
                    problems.append(f'vibe reading {r.get("id")} ({r.get("key")}, {r.get("date")}) records no allowed model ("{m}")')
    lines = [f'{n:>7,}  {kind}' for kind, n in counts.most_common()] + [f'{vibe["recorded"]:>7,}  vibe readings from {vibe_from} with a model; {vibe["missing"]} without']
    return check('models', 'writer model recorded', not problems,
                 f'{len(keys):,} live answers: {len(problems)} with a missing or disallowed writer model.',
                 lines + [f'FAIL {p}' for p in problems[:EXAMPLES]],
                 'hand_score.py add ... --model haiku|sonnet|fable (or HAND_SCORER_MODEL); vibe_db.py sheet --model haiku; model answers: only the Gemini models in GEMINI_MODELS')


# ── 14: vibe isolation ──────────────────────────────────────────────────────────────────────────────────────────────────
VIBE_PATTERN = re.compile(r'python[/\\\'", ]+(?:vibe|search_db)\b|\b(?:vibe_db|rank_db)\b|ranks\.sqlite|vibe_grades\.sqlite|searches\.sqlite|grades\.jsonl|certifications\.jsonl')
# Documentation of the export path and fix text: these server files may name the databases in text, never open them (the isolation
# test checks they hold no fs access to them); every other server/ or client/ file may not mention them at all.
ISOLATION_TEXT_ONLY = ('DevGuardrails.ts', 'DevGuardrails.test.ts', 'SafetyGuardrails.ts', 'SafetyGuardrails.test.ts',
                       'AccuracyGuardrails.ts', 'AccuracyGuardrails.test.ts', 'DevReaderGrades.ts')


def isolation_problems(root=ROOT):
    """Scoring python that reads the vibe database. (Server and client code may read vibe grades since 2026-11-04: the owner,
    "I want to undo the rule about vibe grades never reaching the server". The scoring pipeline still may not: its scores stay
    independent of the yardstick they are checked against.)"""
    problems = []
    # Scoring python: the top-level modules (the pipeline) and the hand-scoring tools; the vibe and search databases belong to
    # python/vibe/, python/search_db/ and the Claude-session tools of python/experiments/ (queue, export, certification).
    scoring = [p for p in (root / 'python').glob('*.py') if p.name not in ('guardrails_check.py', 'backup_data.py')]
    for path in scoring:
        for n, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith('#') or not re.search(r'\b(?:import|from)\s+(?:vibe_db|rank_db)\b|python/vibe|\'vibe\'|ranks\.sqlite|vibe_grades|grades\.jsonl', stripped):
                continue
            problems.append(f'{path.relative_to(root)}:{n}: {stripped[:100]}')
    return problems


def isolation_check(root=ROOT):
    problems = isolation_problems(root)
    return check('isolation', 'vibe isolation', not problems, f'no scoring python reads python/vibe or the search database (server and client code may, since 2026-11-04): {len(problems)} references.',
                 [f'FAIL {p}' for p in problems[:EXAMPLES]],
                 'scoring python must not read the vibe or search databases: the yardstick stays independent of the scores (CLAUDE.md, howToVibeGrade.md rule 4)')


# ── 15: search records complete ─────────────────────────────────────────────────────────────────────────────────────────
def searches_check(db_path=None, cache_dir=None, sample_work=True):
    sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE / 'search_db'))
    import search_db  # noqa: PLC0415
    db = ro(db_path or search_db.DB_PATH)
    have = {k for (k,) in db.execute('SELECT cache_key FROM searches')}
    missing, lines, examples = 0, [], []
    for path in sorted((cache_dir or search_db.CACHE_DIR).glob('*.jsonl')):
        n = lost = 0
        with path.open('rb') as f:
            for line in f:
                if not line.strip():
                    continue
                head = line[:60].decode('utf-8', 'ignore')
                key = head.split('"key": "', 1)[1].split('"', 1)[0] if '"key": "' in head else None
                if key is None:
                    try:
                        key = json.loads(line).get('key')
                    except ValueError:
                        continue
                n += 1
                if key not in have:
                    lost += 1
                    if len(examples) < EXAMPLES:
                        examples.append(f'{path.name}: {key}')
        missing += lost
        lines.append(f'{"ok  " if not lost else "FAIL"} {path.name}: {n:,} lines, {lost} not in the search database')
    untied = []
    own = 0
    if sample_work:
        sys.path.insert(0, str(HERE))
        import search_first as sf  # noqa: PLC0415
        import hand_score as hs  # noqa: PLC0415
        linked = {}
        for employer, cache_key in db.execute("SELECT employer, cache_key FROM employer_searches WHERE how = 'own'"):
            linked.setdefault(employer, set()).add(cache_key)
        for folder in (hs.PROMPTS, hs.DROPPED):
            for path in folder.glob('*.json') if folder.exists() else []:
                try:
                    work = json.loads(path.read_text())
                except ValueError:
                    continue
                key = (work.get('key') or work.get('name') or path.stem).lower()
                name = work.get('name') or key
                for entry in work.get('own_searches') or []:
                    for query in entry.get('queries') or []:
                        k = sf.cache_key(entry.get('provider') or 'parallel-fast', [query], hs.own_search_objective(name), 500)
                        own += 1
                        if k not in have:
                            untied.append(f'{key}: own search "{query[:60]}" is in no search record')
                        elif k not in linked.get(key, ()):
                            untied.append(f'{key}: own search "{query[:60]}" is stored but not tied to this employer')
    db.close()
    ok = missing == 0 and not untied
    return check('searches', 'search records complete', ok, f'{missing} cache lines missing from the search database; {len(untied)} of {own} own searches not traced to their employer.',
                 lines + [f'FAIL {e}' for e in examples] + [f'FAIL {u}' for u in untied[:EXAMPLES]],
                 'python3 python/search_db/search_db.py sync, then python3 python/search_db/search_db.py link')


# ── 16: budget ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def budget_check(spent=None, budget=None):
    if spent is None:
        sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE / 'vibe')); sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
        import score_queue  # noqa: PLC0415
        spent, budget = score_queue.spent(), score_queue.BUDGET
    share = spent / budget
    return check('budget', 'hand-scoring budget', share < BUDGET_STOP, f'${spent:,.2f} of ${budget:,.0f} spent ({share:.1%}); stops at {BUDGET_STOP:.0%}.',
                 [], 'the owner raises BUDGET in python/experiments/tools/score_queue.py (or the scoring stops: score_queue next refuses at 100%)')


# ── 17 (the python side): the build context ─────────────────────────────────────────────────────────────────────────────
def dockerignore_matches(patterns, rel: str) -> bool:
    """Docker's .dockerignore semantics: patterns in order, the last match wins, `!` re-includes; `**` spans folders, `*` does not;
    a pattern matching a parent folder matches everything in it."""
    def to_regex(pattern):
        pattern = pattern.lstrip('/').rstrip('/')
        out, i = '', 0
        while i < len(pattern):
            if pattern.startswith('**/', i):
                out += '(?:.*/)?'
                i += 3
            elif pattern.startswith('**', i):
                out += '.*'
                i += 2
            elif pattern[i] == '*':
                out += '[^/]*'
                i += 1
            elif pattern[i] == '?':
                out += '[^/]'
                i += 1
            else:
                out += re.escape(pattern[i])
                i += 1
        return re.compile('^' + out + '(?:/.*)?$')
    ignored = False
    for raw in patterns:
        raw = raw.strip()
        if not raw or raw.startswith('#'):
            continue
        negate = raw.startswith('!')
        if to_regex(raw[1:] if negate else raw).match(rel):
            ignored = not negate
    return ignored


NEVER_IN_IMAGE = ['python/vibe/ranks.sqlite', 'python/vibe/grades.jsonl', 'python/vibe/vibe_grades.sqlite', 'python/vibe/vibe_db.py',
                  'python/search_db/searches.sqlite', 'python/search_db/search_db.py', 'server/cache/dev_reader_grades.json',
                  'server/cache/dev_rank_order.json', 'server/cache/guardrails_check.json', 'server/cache/scraped_jobs.sqlite',
                  'server/cache/dev_anything.json', 'server/cache/ai_batch.sqlite']


def image_problems(root=ROOT):
    dockerfile = (root / 'Dockerfile').read_text() if (root / 'Dockerfile').exists() else ''
    patterns = (root / '.dockerignore').read_text().splitlines() if (root / '.dockerignore').exists() else []
    problems = [f'{p} is not ignored by .dockerignore' for p in NEVER_IN_IMAGE if not dockerignore_matches(patterns, p)]
    for line in dockerfile.splitlines():
        parts = line.split()
        if parts and parts[0] in ('COPY', 'ADD') and not any(x.startswith('--from=') for x in parts):
            sources = [x for x in parts[1:-1] if not x.startswith('--')]
            for s in sources:
                if s.startswith(('python', '.')) and s not in ('.',) or s in ('.', './'):
                    problems.append(f'Dockerfile copies {s}: only server/ and client/ may be copied')
    return problems


def image_check(root=ROOT):
    problems = image_problems(root)
    return check('image', 'clean production image', not problems, f'the Docker build context keeps {len(NEVER_IN_IMAGE)} dev-only paths out: {len(problems)} leak.',
                 [f'FAIL {p}' for p in problems], 'add the path to .dockerignore (python/vibe/, python/search_db/, server/cache/*) and never COPY python/ in the Dockerfile')


# ── 12: agent logs cleared (the owner, 2026-11-04) ──────────────────────────────────────────────────────────────────────
AGENT_LOG_MAX_MINUTES = 60
PRUNE_LOG = CACHE_DB.parent / 'prune.log'


def agent_logs_check(log=None, now=None, due=None):
    """The agent logs are cleared out: the janitor (daemon.py _janitor, python/prune_agent_logs.py) ran in the last hour without
    failing, and nothing is left that the script would delete now. The owner, 2026-11-04: "add a server warning check that checks
    if we've cleared out the old agent logs & run the 'clear the agent logs' script within the last hour" (agent transcripts
    filled the disk on 2026-10-31, and the scoring tools stop under 20 GB free)."""
    now = now or time.time()
    path = Path(log) if log else PRUNE_LOG
    problems, lines = [], []
    last = None
    if path.exists():
        for line in path.read_text(errors='replace').splitlines()[-200:]:
            m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (cleared|prune failed)', line)
            if m:
                last = (time.mktime(time.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')), m.group(2), line)
    if last is None:
        problems.append(f'the clear-agent-logs script has no entry in {path}')
    else:
        age = (now - last[0]) / 60
        lines.append(f'{"ok  " if age <= AGENT_LOG_MAX_MINUTES and last[1] == "cleared" else "FAIL"} last run {age:.0f} minutes ago: {last[2][:160]}')
        if last[1] != 'cleared':
            problems.append('the last run of the clear-agent-logs script failed')
        if age > AGENT_LOG_MAX_MINUTES:
            problems.append(f'the clear-agent-logs script has not run for {age:.0f} minutes (over {AGENT_LOG_MAX_MINUTES})')
    if due is None:
        sys.path.insert(0, str(HERE))
        import prune_agent_logs  # noqa: PLC0415
        due = prune_agent_logs.prune(dry_run=True, now=now)
    if due.get('files'):
        problems.append(f"{due['files']} old agent log files ({due['bytes'] / 1e9:.2f} GB) are due to be cleared and still there")
    return check('agent_logs', 'agent logs cleared', not problems,
                 'the clear-agent-logs script ran in the last hour and nothing old is left.' if not problems else f'{len(problems)} problem(s) with the agent logs.',
                 lines + [f'FAIL {p}' for p in problems], 'python3 python/prune_agent_logs.py (the daemon runs it hourly: python3 python/daemon.py serve)')


# ── 13-16: the vibe grades (the owner, 2026-11-04) ─────────────────────────────────────────────────────────────────────
RANKS_DB = HERE / 'vibe' / 'ranks.sqlite'
SEARCH_INDEX_DB = ROOT / 'server' / 'cache' / 'search_index.sqlite'
DEV_GRADES = ROOT / 'server' / 'cache' / 'dev_reader_grades.json'
GRADE_SERIES = ('reading', 'superseded')   # a vibe grade has no version: a reading of an earlier answer is still the employer's grade
VERSION_FIELDS = ('pipeline_version', 'pipelineVersion', 'version', 'weights_version', 'weightsVersion', 'prompt_version')
HAIKU_MAX_SECONDS = 10.0   # per employer, from cutting a sheet to filing it (my choice: a 66-employer sheet took about 2 s each)


def _grade_rows(rows=None):
    if rows is not None:
        return rows
    sys.path.insert(0, str(HERE / 'vibe'))
    import vibe_db  # noqa: PLC0415
    return [r for r in vibe_db.active() if r.get('series') in GRADE_SERIES]


def vibe_grades_check(ranks_db=None, rows=None):
    """Every employer in the rank database has a vibe grade in all three categories (Impact, Quality of Life, Org Health), "not
    some employers, every single one" (the owner, 2026-11-04). A rank alone (one overall grade, made before any scoring) does not
    count; a yardstick reading with all three categories does, and so does a reading of an earlier answer (vibe grades are versionless,
    they never go stale). Counts and keys only, never a grade."""
    r = ro(ranks_db or RANKS_DB)
    keys = {k for (k,) in r.execute('SELECT DISTINCT key FROM ranks')}
    r.close()
    full = {x['key'] for x in _grade_rows(rows) if all(isinstance(x.get(c), (int, float)) for c in ('impact', 'org', 'qol'))}
    have = keys & full
    missing = sorted(keys - full)
    lines = [f'{len(have):,} of {len(keys):,} employers in the rank database have an Impact, Quality of Life and Org Health grade; {len(missing):,} do not']
    lines += [f'FAIL e.g. {k}' for k in missing[:EXAMPLES]]
    return check('vibe_grades', 'every employer has 3 vibe grades', not missing,
                 f'{len(have):,} of {len(keys):,} employers have all three grades ({len(missing):,} missing).' if missing else f'all {len(keys):,} employers have all three grades.',
                 lines, 'python3 python/vibe/vibe_db.py todo / sheet: every employer needs a blind reading of its Impact, Quality of Life and Org Health')


def unscored_order_check(ranks_db=None, cache_db=None, index_db=None, version=None, sample=4000, seed=7):
    """The user-facing database sorts employers with no official score by their vibe grade alone, no size modifier (the owner,
    2026-11-04; the scoring queue is the one that adds a size bonus). The search index positions an employer's jobs by `level`; for a
    sample of employers with no scorecard on the current pipeline version this checks that the level follows the vibe grade
    (`adjusted`, the vibe rank): employers with the same grade share a level whatever their job count, and a higher grade never has
    a lower level. Counts and keys only."""
    import random
    if version is None:
        sys.path.insert(0, str(HERE))
        import pipeline_version  # noqa: PLC0415
        version = pipeline_version.VERSION
    c = ro(cache_db or CACHE_DB)
    official = {k for (k,) in c.execute('SELECT employer_key FROM scraped_employer_cache WHERE scorecard_pipeline_version = ?', (version,))}
    c.close()
    r = ro(ranks_db or RANKS_DB)
    grade = {k: (adj, jobs) for k, adj, jobs in r.execute('SELECT key, adjusted, jobs FROM priority')}
    r.close()
    keys = sorted(k for k in grade if k not in official)
    picked = random.Random(seed).sample(keys, min(sample, len(keys)))
    idx = ro(index_db or SEARCH_INDEX_DB)
    level = {}
    for k in picked:
        row = idx.execute('SELECT MAX(level) FROM jobs WHERE employer_key = ? AND dup = 0', (k,)).fetchone()
        if row and row[0] is not None:
            level[k] = row[0]
    idx.close()
    seen = sorted(level, key=lambda k: grade[k][0])
    flat = sum(1 for k in seen if level[k] == 0)
    inversions = sum(1 for a, b in zip(seen, seen[1:]) if grade[b][0] > grade[a][0] + 1e-9 and level[b] < level[a])
    by_grade = {}
    for k in seen:
        by_grade.setdefault(round(grade[k][0]), set()).add(level[k])
    size_split = [g for g, ls in by_grade.items() if len(ls) > 1]
    problems = []
    if seen and flat > 0.5 * len(seen):
        problems.append(f'{flat:,} of {len(seen):,} sampled employers with no official score sit at level 0, not at a level from their vibe grade')
    if inversions:
        problems.append(f'{inversions:,} places in the sample where a higher vibe grade has a lower level')
    if size_split:
        problems.append(f'{len(size_split):,} vibe grades have employers at different levels (size or something else is a factor)')
    lines = [f'{len(seen):,} sampled employers with no official score (of {len(keys):,}) are in the search index'] + [f'FAIL {x}' for x in problems]
    return check('unscored_order', 'unscored employers sorted by vibe grade alone', not problems,
                 f'the search index sorts the sampled employers with no official score by vibe grade alone.' if not problems else f'{len(problems)} problem(s) in how the search index sorts employers with no official score.',
                 lines, 'set the index level of an employer with no official score from its vibe grade (no size modifier): searchIndex reindexEmployerScores / rescoreEmployer; the owner lifted the server rule on 2026-11-04 so it may read the grades')


def vibe_versionless_check(rows=None, export=None, ledger_rows=None):
    """Vibe grades are versionless and every one counts, always (the owner, 2026-11-04): no grade row carries a pipeline, prompt or
    weights version, and every employer with any reading (current or of an earlier answer) is in the grade export the server
    reads. Counts and keys only."""
    sys.path.insert(0, str(HERE / 'vibe'))
    import vibe_db  # noqa: PLC0415
    ledger = vibe_db.ledger() if ledger_rows is None else ledger_rows
    versioned = [x for x in ledger if any(x.get(f) for f in VERSION_FIELDS)]
    # Employers deliberately left ungraded (python/vibe/excluded.json: the readers run on Anthropic's models) are not counted.
    graded = {x['key'] for x in _grade_rows(rows)} - set(vibe_db.excluded())
    if export is None:
        try:
            export = set(json.loads(DEV_GRADES.read_text()).get('grades', {}) or json.loads(DEV_GRADES.read_text()))
        except (OSError, ValueError):
            export = set()
    left_out = sorted(graded - set(export))
    problems = []
    if versioned:
        problems.append(f'{len(versioned):,} vibe grade rows carry a version field (e.g. id {versioned[0].get("id")})')
    if left_out:
        problems.append(f'{len(left_out):,} of {len(graded):,} graded employers are not in the grade export the server reads (e.g. {left_out[0]})')
    lines = [f'{len(graded):,} employers have a vibe grade (current or earlier); {len(graded) - len(left_out):,} are in the server export'] + [f'FAIL {x}' for x in problems]
    return check('vibe_versionless', 'vibe grades versionless and all counted', not problems,
                 f'no vibe grade has a version, and all {len(graded):,} graded employers are in the export.' if not problems else f'{len(problems)} problem(s): vibe grades must be versionless and always counted.',
                 lines, 'python3 python/vibe/vibe_db.py export-dev (writes every graded employer, current or earlier); never add a version to a grade')


def vibe_haiku_check(rows=None):
    """Every vibe grade was made by a Haiku agent working as fast as possible (the owner, 2026-11-04): its row names the model
    ('haiku') and records the seconds per employer from cutting the sheet to filing it, at most HAIKU_MAX_SECONDS. Grades filed before
    the model was recorded (2026-10-25) or the speed was (2026-11-04) fail until they are read again. Counts only."""
    rows = _grade_rows(rows)
    no_model = [x for x in rows if (x.get('model') or '').lower() != 'haiku']
    no_speed = [x for x in rows if (x.get('model') or '').lower() == 'haiku' and x.get('seconds') is None]
    slow = [x for x in rows if isinstance(x.get('seconds'), (int, float)) and x['seconds'] > HAIKU_MAX_SECONDS]
    problems = []
    if no_model:
        problems.append(f'{len(no_model):,} of {len(rows):,} vibe grades were not recorded as made by Haiku')
    if no_speed:
        problems.append(f'{len(no_speed):,} Haiku grades have no recorded speed')
    if slow:
        problems.append(f'{len(slow):,} grades took over {HAIKU_MAX_SECONDS:g} seconds an employer')
    lines = [f'{len(rows):,} vibe grades (current and earlier)'] + [f'FAIL {x}' for x in problems]
    return check('vibe_haiku', 'vibe grades made by Haiku as fast as possible', not problems,
                 f'all {len(rows):,} vibe grades were made by Haiku within {HAIKU_MAX_SECONDS:g} s an employer.' if not problems else f'{len(problems)} problem(s) with how the vibe grades were made.',
                 lines, 'sheet --model haiku, one fresh Haiku reader per sheet, filed straight away (file_grades records the seconds an employer); older grades need a new reading')


# ── run ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
CHECKS = {
    'ledgers': ledger_check, 'uncommitted': uncommitted_check, 'backups': backups_check, 'workers': workers_check, 'held': held_check,
    'agent_logs': agent_logs_check, 'vibe_grades': vibe_grades_check, 'unscored_order': unscored_order_check, 'vibe_versionless': vibe_versionless_check, 'vibe_haiku': vibe_haiku_check, 'hide': hide_check, 'models': models_check, 'isolation': isolation_check, 'searches': searches_check, 'budget': budget_check, 'image': image_check,
}


def run(only=None, write=True):
    results = []
    for key, fn in CHECKS.items():
        if only and key not in only:
            continue
        t = time.time()
        try:
            results.append(fn())
        except Exception as error:  # noqa: BLE001
            results.append(check(key, key, False, f'the check itself failed: {type(error).__name__}: {error}', [], 'fix the error above, then python3 python/guardrails_check.py'))
        results[-1]['seconds'] = round(time.time() - t, 1)
    if write and not only:
        RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = RESULT_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps({'writtenAt': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'checks': results}, indent=1))
        tmp.replace(RESULT_FILE)
    return results


def main(argv):
    if argv[:1] == ['build-chains']:
        build_chains(int(argv[argv.index('--history') + 1]) if '--history' in argv else 0)
        return 0
    if argv[:1] == ['lock-hide-rules']:
        lock_hide_rules()
        return 0
    only = set(argv[argv.index('--only') + 1].split(',')) if '--only' in argv else None
    results = run(only)
    for r in results:
        print(f'{"ok  " if r["ok"] else "FAIL"} {r["name"]}: {r["summary"]} ({r.get("seconds", 0)}s)')
        for line in r['lines'][:EXAMPLES + 6]:
            print(f'       {line}')
        if not r['ok'] and r.get('fix'):
            print(f'       to fix: {r["fix"]}')
    failed = [r['name'] for r in results if not r['ok']]
    print(f'\n{len(results)} checks, {len(failed)} failed' + (f' ({", ".join(failed)})' if failed else ''))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
