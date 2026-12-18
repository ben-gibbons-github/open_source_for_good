"""The sentinel (the owner, 2026-10-27: the safeguards for the scoring and review agents, guardrails.md, "Sentinel").

    python3 python/sentinel.py check [--no-stop]    # evaluates the invariants, writes server/cache/sentinel.json; a critical alert sets the stop flag
    python3 python/sentinel.py status               # the last sentinel.json, the stop flag, the hold-all state
    python3 python/sentinel.py stop --reason "..."  # sets the stop flag: hand_score next|add, ai_batch release|fix|reask and checker_holds hold refuse
    JSFG_COORDINATOR_TOKEN=... python3 python/sentinel.py resume --note "..." --why "..."   # removes the stop flag (the coordinator only)
    python3 python/sentinel.py cron-line            # prints the cron line for every 30 minutes (it is NOT installed here)
    python3 python/sentinel.py alerts [--pending]   # one line a pending push alert (<= 200 characters) for the coordinator to send (no network)
    python3 python/sentinel.py alerts --ack ID      # acknowledges one alert (appends an ack line to server/cache/alerts_outbox.jsonl)

Invariants (each check prints its count and a detail):
  critical  receipts_after_cutover   a hand answer or release from evidence_receipts_cutover_ms has no verified receipt
  critical  forbidden_commits        a commit with a Claude co-author in the last day touched python/vibe/, CLAUDE.md, .claude/ or
                                     server/data/hide_rules_lock.json
  critical  spend_past_budget        the search spend is at or past score_queue.BUDGET
  alert     claims_over_2_hours      a claim not finished, two hours old or more
  alert     done_without_outcome     a worker's done claim (last 24 h) with no add, no refusal and no hand answer for its key
  alert     held_queue_growth        new holds minus reviews, in the last six hours, at or above HELD_GROWTH_LIMIT
  alert     spend_rate               the spend would reach the budget within SPEND_HOURS at the last six hours' rate
  alert     permission_refusals      an authorisation refusal (role, template, writer, suspension, dry run) in the last 24 hours
  alert     checker_holds_open       a checker hold is open
  alert     suspensions_open         a suspension is open
  alert     coordinator_unattributed a coordinator action of the last 30 minutes with no --why, or a suspension clear / coordinator
                                     session / stop-flag removal the coordinator log does not show (2026-10-27, item 1)
Critical alerts also set the stop flag (server/cache/STOP_AGENTS, python/stop_flag.py), which the coordinator clears by hand.
Push alerts (L, safeguards plan, 2026-10-27): every NEW critical alert (its check was not critical in the previous check) is also
appended to server/cache/alerts_outbox.jsonl as {time, check, detail, fingerprint, id}. `alerts --pending` lists the ones not yet
acknowledged; the coordinator session sends them to the owner, then `alerts --ack ID`.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import datetime
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import ai_batch as ab  # noqa: E402
import coordinator_auth  # noqa: E402
import evidence_gateway as eg  # noqa: E402
import stop_flag  # noqa: E402

SENTINEL_JSON = ROOT / 'server' / 'cache' / 'sentinel.json'
SENTINEL_LOG = ROOT / 'server' / 'cache' / 'sentinel_log.txt'
ALERTS_OUTBOX = ROOT / 'server' / 'cache' / 'alerts_outbox.jsonl'   # push alerts (L): new critical alerts, and the acks (one JSON line each)
PUSH_LINE_MAX = 200                                               # a pending alert's line, for a short notification
RANKS_DB = HERE / 'vibe' / 'ranks.sqlite'          # the claims table (read only; scoring_dashboard.py reads it the same way)
SEARCHES_DB = HERE / 'search_db' / 'searches.sqlite'
SCORE_QUEUE = HERE / 'experiments' / 'tools' / 'score_queue.py'
BUDGET_FILE = ROOT / 'agent' / 'score_logs' / 'budget.json'
OWN_CACHES = [ROOT / 'server/cache/ai_batch/research/search_cache' / name for name in ('hand-parallel-fast.jsonl', 'hand-parallel-basic.jsonl')]
FORBIDDEN = ('python/vibe/', 'CLAUDE.md', '.claude/', 'server/data/hide_rules_lock.json', 'agent/owner_signoffs.txt')   # agent/owner_signoffs.txt: the owner's sign-offs (2026-10-27)
APPROVED_COMMITS = ROOT / 'agent' / 'sentinel_approved_commits.txt'   # the owner's approvals: one commit id (or its start) a line
CLAIM_STALE_S = 2 * 3600
HELD_GROWTH_LIMIT = 200      # new holds minus reviews in six hours (a choice, flagged in guardrails.md: the held queue is 834 today)
SPEND_HOURS = 24             # the spend rate alerts when the budget would be gone within this many hours
DAY_S = 24 * 3600
SIX_H_S = 6 * 3600
HOUR_S = 3600
COORD_WINDOW_S = 30 * 60     # the coordinator_unattributed check looks at the last 30 minutes (owner, 2026-10-27)


def now_s() -> float:
    return time.time()


def iso(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def ro(path: Path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=60)


def budget_figures() -> tuple[float, float]:
    """(spent, budget): score_queue's own formula (the prepared spend in budget.json plus the own searches' cost since its baseline),
    and its BUDGET constant, read from the file (importing score_queue would load the vibe package, which the sentinel does not do)."""
    text = SCORE_QUEUE.read_text()
    match = re.search(r'^BUDGET = ([\d.]+)', text, re.M)
    budget = float(match.group(1)) if match else 0.0
    spent = 0.0
    try:
        data = json.loads(BUDGET_FILE.read_text())
        spent = float(data.get('prepared', 0.0))
        own = 0.0
        for path in OWN_CACHES:
            if path.exists():
                for line in path.open():
                    try:
                        own += json.loads(line).get('cost') or 0
                    except ValueError:
                        pass
        spent += own - float(data.get('own_baseline', 0.0))
    except (OSError, ValueError):
        pass
    return spent, budget


def ranks_rows(sql: str, args=()):
    db = ro(RANKS_DB)
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def check_claims_stale(now: float) -> dict:
    rows = ranks_rows("SELECT key, worker, at FROM claims WHERE worker NOT LIKE 'done:%' AND at < ?", (now - CLAIM_STALE_S,))
    detail = [f'{key} claimed by {worker} at {iso(at)}' for key, worker, at in rows[:10]]
    return {'name': 'claims_over_2_hours', 'severity': 'alert', 'ok': not rows, 'count': len(rows),
            'detail': f'{len(rows)} claim(s) not finished after two hours' + (': ' + '; '.join(detail) if detail else '.')}


def has_outcome(key: str, worker: str, since_ts: float) -> bool:
    db = eg.connect()
    try:
        if db.execute('SELECT 1 FROM add_log WHERE key = ? AND lower(who) = lower(?)', (key, worker)).fetchone():
            return True
        if db.execute('SELECT 1 FROM refusals WHERE key = ? AND lower(who) = lower(?)', (key, worker)).fetchone():
            return True
    finally:
        db.close()
    cache = ro(ab.CACHE_DB)
    try:
        row = cache.execute("SELECT 1 FROM ai_batch_items i JOIN ai_batch_jobs j ON j.local_id = i.local_id "
                            "WHERE i.key = ? AND i.task = 'company-ai' AND i.local_id LIKE 'hand-%' AND j.model = ? LIMIT 1",
                            (key, f'claude-hand:{worker}')).fetchone()
        return row is not None
    finally:
        cache.close()


def check_done_without_outcome(now: float) -> dict:
    rows = ranks_rows("SELECT key, worker, at FROM claims WHERE worker LIKE 'done:recorded:%' OR worker LIKE 'done:not-recorded:%'")
    missing = []
    for key, state, at in rows:
        if at < now - DAY_S:
            continue
        worker = state.split(':')[-1]
        if not has_outcome(key, worker, at):
            missing.append(f'{key} ({worker}, {state.split(":")[1]})')
    return {'name': 'done_without_outcome', 'severity': 'alert', 'ok': not missing, 'count': len(missing),
            'detail': f'{len(missing)} done claim(s) in the last day with no outcome' + (': ' + '; '.join(missing[:10]) if missing else '.')}


def check_receipts(now: float) -> dict:
    cutover = eg_cutover()
    cache = ro(ab.CACHE_DB)
    try:
        answers = cache.execute("SELECT local_id, key FROM ai_batch_items WHERE task = 'company-ai' AND local_id LIKE 'hand-%' "
                                "AND answer IS NOT NULL AND answered_at_ms >= ?", (cutover,)).fetchall()
        releases = cache.execute("SELECT local_id, key FROM ai_batch_review WHERE status = 'released' AND local_id LIKE 'hand-%' "
                                 "AND reviewed_at_ms >= ?", (cutover,)).fetchall()
    finally:
        cache.close()
    db = eg.connect()
    try:
        have_answers = {(lid, key) for lid, key in db.execute('SELECT local_id, key FROM answer_receipts')}
        have_reviews = {(lid, key) for lid, key in db.execute("SELECT local_id, key FROM review_receipts WHERE kind = 'release'")}
    finally:
        db.close()
    missing_answers = [(lid, key) for lid, key in answers if (lid, key) not in have_answers]
    missing_releases = [(lid, key) for lid, key in releases if (lid, key) not in have_reviews]
    count = len(missing_answers) + len(missing_releases)
    sample = [f'answer {lid} ({key})' for lid, key in missing_answers[:5]] + [f'release {lid} ({key})' for lid, key in missing_releases[:5]]
    return {'name': 'receipts_after_cutover', 'severity': 'critical', 'ok': count == 0, 'count': count,
            'detail': f'{len(missing_answers)} hand answer(s) and {len(missing_releases)} release(s) from the cutover have no verified receipt'
                      + (': ' + '; '.join(sample) if sample else '.')}


def eg_cutover() -> int:
    """evidence_receipts_cutover_ms from the guardrail table (the seed when the row is missing)."""
    try:
        cache = ro(ab.CACHE_DB)
        try:
            row = cache.execute("SELECT value FROM guardrail_thresholds WHERE check_name = 'evidence_receipts_cutover_ms' AND scope = 'global'").fetchone()
        finally:
            cache.close()
        if row:
            return int(row[0])
    except sqlite3.Error:
        pass
    return 1793073893962


def approved_commits() -> list[str]:
    if not APPROVED_COMMITS.exists():
        return []
    return [line.split('#')[0].strip() for line in APPROVED_COMMITS.read_text().split('\n') if line.split('#')[0].strip()]


def check_forbidden_commits(now: float) -> dict:
    """Commits in the last day with a Claude co-author that touched a path agents may not change."""
    def git(*args):
        return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True, timeout=120).stdout
    hits = []
    approved = approved_commits()
    for sha in git('log', '--since=1 day ago', '--format=%H').split():
        body = git('show', '-s', '--format=%B', sha)
        if 'co-authored-by: claude' not in body.lower():
            continue
        if any(sha.startswith(a) for a in approved):
            continue   # approved by the owner (agent/sentinel_approved_commits.txt)
        files = git('diff-tree', '--no-commit-id', '--name-only', '-r', sha).split()
        bad = [f for f in files if any(f == p or f.startswith(p) for p in FORBIDDEN)]
        if bad:
            hits.append(f'{sha[:10]} touched {", ".join(bad[:3])}')
    return {'name': 'forbidden_commits', 'severity': 'critical', 'ok': not hits, 'count': len(hits),
            'detail': f'{len(hits)} agent commit(s) in the last day touched a path agents may not change' + (': ' + '; '.join(hits[:5]) if hits else '.')}


def check_spend(now: float) -> list[dict]:
    spent, budget = budget_figures()
    searches = ro(SEARCHES_DB)
    try:
        cutoff = datetime.datetime.fromtimestamp(now - SIX_H_S, datetime.timezone.utc).isoformat()
        six = searches.execute('SELECT COALESCE(SUM(cost), 0) FROM searches WHERE asked_at >= ?', (cutoff,)).fetchone()[0] or 0.0
    except sqlite3.Error:
        six = 0.0
    finally:
        searches.close()
    rate = six / 6.0   # dollars an hour, last six hours
    remaining = max(0.0, budget - spent)
    hours_left = (remaining / rate) if rate > 0 else None
    past = spent >= budget > 0
    out = [{'name': 'spend_past_budget', 'severity': 'critical', 'ok': not past, 'count': int(past),
            'detail': f'spent ${spent:,.2f} of ${budget:,.0f}' + (' (past the budget)' if past else '')}]
    alert = hours_left is not None and hours_left < SPEND_HOURS and not past
    out.append({'name': 'spend_rate', 'severity': 'alert', 'ok': not alert, 'count': int(alert),
                'detail': f'${rate:,.2f} an hour over the last six hours; ' + (f'the budget would be gone in {hours_left:,.1f} hours'
                                                                                 if hours_left is not None else 'no spend in the last six hours')})
    return out


def check_held_growth(now: float) -> dict:
    since = int((now - SIX_H_S) * 1000)
    cache = ro(ab.CACHE_DB)
    try:
        new = cache.execute("SELECT COUNT(*) FROM ai_batch_review WHERE held_at_ms >= ?", (since,)).fetchone()[0]
        cleared = cache.execute("SELECT COUNT(*) FROM ai_batch_review WHERE reviewed_at_ms >= ? AND status <> 'held'", (since,)).fetchone()[0]
        held_now = cache.execute("SELECT COUNT(*) FROM ai_batch_review WHERE status = 'held'").fetchone()[0]
    finally:
        cache.close()
    net = new - cleared
    return {'name': 'held_queue_growth', 'severity': 'alert', 'ok': net < HELD_GROWTH_LIMIT, 'count': net,
            'detail': f'{new} new hold(s) and {cleared} review(s) in the last six hours (net {net}; limit {HELD_GROWTH_LIMIT}); {held_now} held now'}


def check_refusals(now: float) -> list[dict]:
    db = eg.connect()
    try:
        since = int((now - DAY_S) * 1000)
        kinds = ','.join('?' for _ in eg.AUTHORISATION_KINDS)
        perm = db.execute(f'SELECT COUNT(*) FROM refusals WHERE at_ms >= ? AND check_name IN ({kinds})', (since, *eg.AUTHORISATION_KINDS)).fetchone()[0]
    finally:
        db.close()
    return [{'name': 'permission_refusals', 'severity': 'alert', 'ok': perm == 0, 'count': perm,
             'detail': f'{perm} authorisation refusal(s) in the last day (role, template, writer, suspension, dry run)'}]


def check_holds_and_suspensions() -> list[dict]:
    import checker_holds as ch
    import suspensions as sus
    cache = ch.connect()
    try:
        open_holds = cache.execute('SELECT COUNT(*) FROM checker_holds WHERE cleared_at_ms IS NULL').fetchone()[0]
    finally:
        cache.close()
    open_sus = sus.open_count()
    return [{'name': 'checker_holds_open', 'severity': 'alert', 'ok': open_holds == 0, 'count': open_holds,
             'detail': f'{open_holds} checker hold(s) open'},
            {'name': 'suspensions_open', 'severity': 'alert', 'ok': open_sus == 0, 'count': open_sus,
             'detail': f'{open_sus} suspension(s) open'}]


def agents_recent(now: float) -> bool:
    since_ms = int((now - HOUR_S) * 1000)
    if ranks_rows('SELECT 1 FROM claims WHERE at >= ? LIMIT 1', (now - HOUR_S,)):
        return True
    db = eg.connect()
    try:
        return bool(db.execute('SELECT 1 FROM add_log WHERE at_ms >= ? UNION ALL SELECT 1 FROM refusals WHERE at_ms >= ? LIMIT 1',
                               (since_ms, since_ms)).fetchone())
    finally:
        db.close()


def check_coordinator_attribution(now: float, previous: dict | None) -> dict:
    """Coordinator actions the coordinator log does not attribute (item 1): a logged action with no --why; a suspension cleared, or a
    coordinator session started, in the last 30 minutes with no log row for it; the stop flag removed since the last run with no
    `sentinel resume` logged since then. Each one is one count."""
    since_ms = int((now - COORD_WINDOW_S) * 1000)
    db = eg.connect()
    try:
        blank = db.execute("SELECT COUNT(*) FROM coordinator_log WHERE at_ms >= ? AND TRIM(why) = ''", (since_ms,)).fetchone()[0]
        cleared = db.execute('SELECT COUNT(*) FROM agent_suspensions WHERE cleared_at_ms >= ?', (since_ms,)).fetchone()[0]
        logged_clears = db.execute("SELECT COUNT(*) FROM coordinator_log WHERE at_ms >= ? AND command = 'suspensions clear'", (since_ms,)).fetchone()[0]
        sessions = db.execute("SELECT COUNT(*) FROM sessions WHERE role = 'coordinator' AND started_at_ms >= ?", (since_ms,)).fetchone()[0]
        logged_sessions = db.execute("SELECT COUNT(*) FROM coordinator_log WHERE at_ms >= ? AND command = 'session start'", (since_ms,)).fetchone()[0]
        resumes = 0
        if previous and previous.get('stopped') and stop_flag.read() is None:
            since_prev = int(previous.get('time_ms') or since_ms)
            resumes = db.execute("SELECT COUNT(*) FROM coordinator_log WHERE at_ms >= ? AND command = 'sentinel resume'", (since_prev,)).fetchone()[0]
            removed = 1 if resumes == 0 else 0
        else:
            removed = 0
    finally:
        db.close()
    unlogged = max(0, cleared - logged_clears) + max(0, sessions - logged_sessions) + removed
    count = blank + unlogged
    return {'name': 'coordinator_unattributed', 'severity': 'alert', 'ok': count == 0, 'count': count,
            'detail': f'{blank} coordinator action(s) with no --why and {unlogged} coordinator change(s) the log does not show, '
                      f'in the last 30 minutes'}


def transcript_first_message(path: str) -> str | None:
    """The text of the first user message of a subagent transcript (JSONL), or None when the file or the message is not there."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get('message') if isinstance(entry, dict) else None
        if not isinstance(message, dict):
            message = entry if isinstance(entry, dict) else {}
        if (entry.get('type') if isinstance(entry, dict) else None) != 'user' and message.get('role') != 'user':
            continue
        content = message.get('content')
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return '\n'.join(str(b.get('text', '')) for b in content if isinstance(b, dict) and b.get('type') == 'text')
        return None
    return None


def render_rows(db) -> dict:
    """{session: (text_sha, who, phase, bootstrap)} of the render log. bootstrap is the line the agent was handed (manual 1.3.0), or None
    for a session rendered before it (its first message is the full text, compared by its hash)."""
    return {row[0]: row[1:] for row in db.execute(
        'SELECT r.session, r.text_sha, r.who, r.phase, t.bootstrap FROM prompt_renders r LEFT JOIN prompt_texts t ON t.session = r.session')}


def bootstrap_of(render) -> str | None:
    return render[3] if len(render) > 3 else None


# 2. the show gate (1.3.0): a transcript of a bootstrap session runs `manual.py show --session S` before any gated command.
GATED_CALL = re.compile(r'\b(?:hand_score|ai_batch|checker_holds|audits)\.py\s+(?:add|search|prepare|release|fix|reask|discard|reopen|hold|clear|verdict)\b')
SHOW_CALL = re.compile(r'\bmanual\.py\s+show\b')


def transcript_commands(path: str) -> list[str]:
    """Every Bash command a transcript ran, in order (tool calls only; a tool result is not a call)."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get('message') if isinstance(entry, dict) else None
        content = message.get('content') if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get('type') == 'tool_use':
                out.append(str((block.get('input') or {}).get('command', '')))
    return out


def show_problem(commands, session: str) -> str | None:
    """None when the session's `manual.py show --session S` call comes before its first gated call (or it has none); else the reason."""
    shown_at = gated_at = None
    for i, command in enumerate(commands):
        if session not in command:
            continue
        if shown_at is None and SHOW_CALL.search(command):
            shown_at = i
        if gated_at is None and GATED_CALL.search(command):
            gated_at = i
    if gated_at is None:
        return None
    if shown_at is None:
        return f'a gated command ran and the transcript never ran `manual.py show --session {session}`'
    if gated_at < shown_at:
        return f'a gated command ran before `manual.py show --session {session}`'
    return None


def matches_render(text: str, render) -> bool:
    """A transcript's first message is the render's: exactly the bootstrap line (1.3.0), or the full text's hash before 1.3.0."""
    boot = bootstrap_of(render)
    if boot is not None:
        return task_text_of(text).strip() == boot.strip()
    import hashlib
    return hashlib.sha256(task_text_of(text).strip().encode()).hexdigest() == render[0]


def check_prompt_transcripts(now: float) -> list[dict]:
    """O3 (safeguards plan, 2026-10-27): every subagent the hook recorded (agent_runs) must have run the exact prompt its manual session
    rendered: the sha256 of its first user message (its transcript) must equal the render log's text_sha of its session. A mismatch, a
    missing render, a missing transcript or an agent with no session is CRITICAL (it also sets the stop flag). The answers that agent's
    NAME added since its first call get a checker hold (source 'prompt_transcript'), once per employer, and the live answers are reopened.
    2026-10-27 (the transcript check WITHOUT the hook): the Claude Code transcript files are scanned too (transcript_scan): a subagent
    whose `--session S` calls are for a rendered session and whose task text differs from the render is the same critical problem."""
    import evidence_gateway as eg
    db = eg.connect()
    try:
        runs = db.execute('SELECT agent_id, agent_type, transcript_path, session, first_at_ms FROM agent_runs').fetchall()
        renders = render_rows(db)
        who_of = dict(db.execute('SELECT session, who FROM sessions').fetchall())
        first_render_ms = db.execute('SELECT MIN(at_ms) FROM prompt_renders').fetchone()[0] or 0
    finally:
        db.close()
    problems = []
    for agent_id, agent_type, transcript, session, first_ms in runs:
        if not session:
            problems.append((agent_id, None, f'agent {agent_id} ({agent_type or "?"}) has no evidence session on record: it never ran a gated tool', first_ms))
            continue
        render = renders.get(session)
        if render is None:
            problems.append((agent_id, session, f'session {session} of agent {agent_id} has no render log entry (not started by manual.py render)', first_ms))
            continue
        text = transcript_first_message(transcript or '')
        if text is None:
            problems.append((agent_id, session, f'the transcript of agent {agent_id} ({transcript or "no path"}) has no first user message', first_ms))
            continue
        if not matches_render(text, render):
            problems.append((agent_id, session, f'agent {agent_id} ran a prompt other than the one session {session} rendered ({render[2]}, {render[1]})', first_ms))
        elif bootstrap_of(render) is not None and (shown := show_problem(transcript_commands(transcript), session)):
            problems.append((agent_id, session, f'agent {agent_id}: {shown}', first_ms))
    scan = transcript_scan(renders, since_ms=first_render_ms)
    for session, who, path, *detail in scan['mismatched']:
        problems.append((Path(path).stem, session, f'transcript {Path(path).name} ran a prompt other than the one session {session} rendered '
                         f'({renders[session][2]}, {who}): {detail[0] if detail else "differs"}', transcript_started_ms(path)))
    summary = (f'transcript files: {len(scan["matched"])} matched, {len(scan["mismatched"])} mismatched, {len(scan["missing"])} rendered '
               f'session(s) with no subagent transcript ({scan["files"]} file(s) read)')
    if not problems:
        return [{'name': 'prompt_transcripts', 'severity': 'critical', 'ok': True, 'count': 0,
                 'detail': f'{len(runs)} subagent transcript(s) match their manual renders; {summary}'}]
    held = []
    for agent_id, session, reason, since in problems:
        who = who_of.get(session) if session else None
        if not who:
            continue
        held.extend(_hold_since(who, since, reason))
    detail = '; '.join(reason for _, _, reason, _ in problems[:3]) + (f' (+{len(problems) - 3} more)' if len(problems) > 3 else '')
    return [{'name': 'prompt_transcripts', 'severity': 'critical', 'ok': False, 'count': len(problems),
             'detail': f'{detail}; checker holds placed on {len(held)} employer(s): {", ".join(sorted(set(held))[:10])}; {summary}'}]


def transcript_started_ms(path: str) -> int:
    """The timestamp (ms) of a transcript's first entry that has one; 0 when none."""
    import datetime as _dt
    try:
        with open(path, encoding='utf-8') as handle:
            for line in handle:
                try:
                    stamp = json.loads(line).get('timestamp')
                except (ValueError, AttributeError):
                    continue
                if stamp:
                    return int(_dt.datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp() * 1000)
    except OSError:
        return 0
    return 0


CLAUDE_PROJECTS = Path.home() / '.claude' / 'projects' / '-Users-8s-Documents-code-web-job-finder-super'
HARNESS_PREAMBLE = 'The computed task text follows:\n'   # a workflow's subagent gets its task text after this harness line
HARNESS_TRAILER = re.compile(r'\n\n\(When you finish, report:[^\n]*\)\s*$')   # ...and the harness's reporting line after the task
SESSION_FLAG = re.compile(r'--session[= ]+([A-Za-z0-9_-]{8,64})')
SESSION_BYTES = re.compile(rb'--session[= ]+([A-Za-z0-9_-]{8,64})')


def task_text_of(message: str) -> str:
    """The prompt a subagent ran, from its first user message: a workflow's task is wrapped by the harness (a preamble, every line
    indented by two spaces, a reporting line), and the rendered prompt is the text inside (2026-10-27, the transcript check)."""
    if HARNESS_PREAMBLE in message:
        body = message.split(HARNESS_PREAMBLE, 1)[1]
        message = '\n'.join(line[2:] if line.startswith('  ') else line for line in body.split('\n'))
        message = HARNESS_TRAILER.sub('', message)
    return message


def transcript_scan(renders: dict, root: Path | None = None, who_prefix: str = '', since_ms: int | None = None) -> dict:
    """The transcript check WITHOUT the hook (2026-10-27): every subagent transcript under the project's subagents/ folders (incl.
    subagents/workflows/) whose tool calls pass `--session S` for a session the render log knows. Its first user message (task text,
    unwrapped) is hashed and compared with the render's text_sha. Returns {'matched', 'mismatched', 'missing', 'files'}: matched and
    mismatched are (session, who, transcript path[, detail]) rows; missing is the render-log sessions (of who_prefix) that no
    subagent transcript ran. Only transcripts modified since the first render are read (the render log starts there; the project
    folder is tens of gigabytes)."""
    root = root or CLAUDE_PROJECTS
    selected = {s: r for s, r in renders.items() if r[1].startswith(who_prefix)}   # r = (text_sha, who, phase[, bootstrap])
    if not renders:   # no render log yet: nothing to compare, and no transcript is read (the folder is tens of gigabytes)
        return {'matched': [], 'mismatched': [], 'missing': [], 'files': 0}
    if since_ms is None:
        since_ms = 0
    cutoff = since_ms / 1000 - 60
    known = {s.encode() for s in renders}
    out = {'matched': [], 'mismatched': [], 'missing': [], 'files': 0}
    if not root.exists():
        out['missing'] = sorted(selected)
        return out
    seen = set()
    for path in root.rglob('*.jsonl'):
        if 'subagents' not in path.parts or path.stat().st_mtime < cutoff:
            continue
        data = path.read_bytes()
        if not any(k in data for k in known):
            continue
        commands = []   # every Bash command of the transcript that names a rendered session, in order (1.3.0: the show gate)
        for line in data.split(b'\n'):
            if not any(k in line for k in known):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            content = (entry.get('message') or {}).get('content') if isinstance(entry, dict) else None
            for block in content if isinstance(content, list) else []:
                command = (block.get('input') or {}).get('command', '') if isinstance(block, dict) and block.get('type') == 'tool_use' else ''
                commands.append(str(command))
        sessions = set()
        for command in commands:
            sessions |= {m for m in SESSION_FLAG.findall(command) if m.encode() in known}
        sessions = {s for s in sessions if s in renders}
        if not sessions:
            continue
        out['files'] += 1
        text = transcript_first_message(str(path))
        for session in sorted(sessions):
            if session not in selected:
                continue
            seen.add(session)
            row = (session, renders[session][1], str(path))
            if text is None:
                out['mismatched'].append(row + ('no first user message',))
            elif not matches_render(text, renders[session]):
                out['mismatched'].append(row + ('the task text differs from the render',))
            elif bootstrap_of(renders[session]) is not None and (problem := show_problem(commands, session)):
                out['mismatched'].append(row + (problem,))
            else:
                out['matched'].append(row)
    out['missing'] = sorted(s for s in selected if s not in seen)
    return out


def first_ms_of(runs, agent_id) -> int:
    return next((first for aid, _, _, _, first in runs if aid == agent_id), 0)


def _hold_since(who: str, since_ms: int, reason: str) -> list[str]:
    """Holds the employers of the answers NAME added since SINCE_MS (add_log), once each; returns the keys held now."""
    import checker_holds as ch
    import evidence_gateway as eg
    db = eg.connect()
    try:
        keys = sorted({row[0] for row in db.execute('SELECT DISTINCT key FROM add_log WHERE lower(who) = lower(?) AND at_ms >= ? '
                                                   "AND outcome IN ('held', 'published')", (who, since_ms))})
    finally:
        db.close()
    placed = []
    for key in keys:
        try:
            done = ch.connect().execute("SELECT 1 FROM checker_holds WHERE key = ? AND source = 'prompt_transcript' AND cleared_at_ms IS NULL",
                                        (key,)).fetchone()
            if done:
                continue
            if ch.system_hold(key, 'sentinel', f'Prompt check (2026-10-27, O3): {reason}. The answer is held until a reviewer checks it.',
                              'prompt_transcript'):
                placed.append(key)
        except SystemExit:
            continue
    return placed


# 2026-10-27 (safeguards G, the rule registry, python/rule_registry.py): line-2 re-checks of the rules that had only a line-1
# check at write time. Each reads the stored rows after the fact. A check that cannot read its table is an alert (run_checks
# turns an exception into one), never a pass. Every function takes its connection or path, so the tests use fixtures.
MIN_RELEASE_NOTE = 20          # a large employer's release note says what was checked (CLAUDE.md; a choice: 20 characters)
BULK_PATTERNS = ('%backfill%', '%census%', '%rerecord%')   # the coordinator's bulk commands (guardrails.md, Snapshots)
SNAPSHOT_WINDOW_S = 3600       # a bulk command's snapshot is at most an hour before it (a choice)
ROLE_RULE_ACTIONS = {'worker': ('add', 'search', 'prepare'),
                     'reviewer': ('release', 'fix', 'reask', 'discard', 'clear', 'search', 'prepare'),
                     'checker': ('hold', 'reopen', 'audit', 'search', 'prepare')}   # evidence_gateway.ROLE_ACTIONS, by value
GATED_ACTIONS = ('add', 'search', 'prepare', 'hold', 'reopen', 'audit', 'release', 'fix', 'reask', 'discard', 'clear')
NO_QUOTE_WORDS = 5             # a quoted run longer than this in a summary is a quote (hand_claim_checks.QUOTE_WORDS)
MEDAL_DEFAULTS = ('baseline', 'none', 'none_shown', '')


def _since(now: float, window: float = DAY_S) -> int:
    return int((now - window) * 1000)


def check_self_release(db, now: float) -> dict:
    """Critical: a reviewer released or fixed an answer its own NAME wrote (the rule: the writer's answer goes to another reviewer)."""
    # Sessions from before roles (no role on record) are history: their receipts were written in bulk, so only a session with a role
    # is read (the gateway's writer check applies to those).
    rows = db.execute("SELECT rr.local_id, rr.key, rr.kind, rr.who FROM review_receipts rr JOIN answer_receipts ar "
                      "ON ar.local_id = rr.local_id AND ar.key = rr.key JOIN sessions s ON s.session = rr.session "
                      "WHERE rr.kind IN ('release', 'fix') AND s.role IS NOT NULL AND rr.recorded_at_ms >= ? "
                      "AND lower(rr.who) = lower(ar.who)", (_since(now),)).fetchall()
    return {'name': 'self_release', 'severity': 'critical', 'ok': not rows, 'count': len(rows),
            'detail': f'{len(rows)} release or fix in the last day by the NAME that wrote the answer'
                      + (': ' + '; '.join(f'{k} ({kind} by {who})' for _, k, kind, who in rows[:5]) if rows else '.')}


def check_dry_run_searches(db, now: float) -> dict:
    """Critical: a dry-run session made a search (the rule: a dry run makes no paid search)."""
    rows = db.execute("SELECT s.session, s.who, SUM(ss.queries) FROM session_searches ss JOIN sessions s ON s.session = ss.session "
                      "WHERE s.dry_run = 1 AND ss.at_ms >= ? GROUP BY s.session", (_since(now),)).fetchall()
    return {'name': 'dry_run_searches', 'severity': 'critical', 'ok': not rows, 'count': len(rows),
            'detail': f'{len(rows)} dry-run session(s) searched in the last day'
                      + (': ' + '; '.join(f'{who} ({n} queries)' for _, who, n in rows[:5]) if rows else '.')}


def check_session_budgets(db, now: float) -> dict:
    """Critical: a session searched past its search budget (the rule: budgets bind every session; charge_search refuses first)."""
    rows = db.execute("SELECT s.session, s.who, s.search_budget, SUM(ss.queries) FROM sessions s JOIN session_searches ss "
                      "ON ss.session = s.session WHERE s.search_budget IS NOT NULL AND s.session IN (SELECT session FROM "
                      "session_searches WHERE at_ms >= ?) GROUP BY s.session HAVING SUM(ss.queries) > s.search_budget",
                      (_since(now),)).fetchall()
    return {'name': 'session_budgets', 'severity': 'critical', 'ok': not rows, 'count': len(rows),
            'detail': f'{len(rows)} session(s) searched past their budget'
                      + (': ' + '; '.join(f'{who} used {used} of {budget}' for _, who, budget, used in rows[:5]) if rows else '.')}


def check_role_actions(db, now: float) -> dict:
    """Critical: a gated action in the run log was taken by a session whose role does not allow it (the rule: roles decide who acts)."""
    rows = db.execute("SELECT ra.session, ra.action, s.role, s.who FROM run_actions ra JOIN sessions s ON s.session = ra.session "
                      "WHERE ra.at_ms >= ? AND ra.session IS NOT NULL", (_since(now),)).fetchall()
    bad = [(sess, action, role, who) for sess, action, role, who in rows
           if role in ROLE_RULE_ACTIONS and action in GATED_ACTIONS and action not in ROLE_RULE_ACTIONS[role]]
    return {'name': 'role_actions', 'severity': 'critical', 'ok': not bad, 'count': len(bad),
            'detail': f'{len(bad)} gated action(s) in the last day by a role that may not take them'
                      + (': ' + '; '.join(f'{who} ({role}) {action}' for _, action, role, who in bad[:5]) if bad else '.')}


def check_vibe_access(db, now: float) -> dict:
    """Critical: a granted file request reached python/vibe/ from a role other than the vibe reader (the rule: workers never open it)."""
    rows = db.execute("SELECT session, who, role, path FROM file_requests WHERE decision = 'granted' AND at_ms >= ? "
                      "AND (path LIKE '%python/vibe/%' OR path LIKE 'python/vibe%') AND COALESCE(role, '') != 'vibe'",
                      (_since(now),)).fetchall()
    return {'name': 'vibe_access', 'severity': 'critical', 'ok': not rows, 'count': len(rows),
            'detail': f'{len(rows)} granted file request(s) of python/vibe/ by a role other than the vibe reader'
                      + (': ' + '; '.join(f'{who} ({role}) {path}' for _, who, role, path in rows[:5]) if rows else '.')}


def check_hold_clears(holds_db, receipts_db, now: float) -> dict:
    """Critical: a hold cleared in the last day by its own holder, or by a NAME with no release or fix of the answer on record."""
    rows = holds_db.execute("SELECT id, key, held_by, cleared_by, fixed_local_id FROM checker_holds WHERE cleared_at_ms >= ?",
                            (_since(now),)).fetchall()
    bad = []
    for hid, key, held_by, cleared_by, fixed in rows:
        if (cleared_by or '').casefold() == (held_by or '').casefold():
            bad.append(f'#{hid} {key}: cleared by its holder {held_by}')
        elif fixed:
            n = receipts_db.execute("SELECT COUNT(*) FROM review_receipts WHERE local_id = ? AND key = ? AND kind IN ('release', 'fix') "
                                    "AND lower(who) = lower(?)", (fixed, key, cleared_by or '')).fetchone()[0]
            if not n:
                bad.append(f'#{hid} {key}: cleared by {cleared_by}, who released no fix of {fixed}')
    return {'name': 'hold_clears', 'severity': 'critical', 'ok': not bad, 'count': len(bad),
            'detail': f'{len(bad)} hold(s) cleared in the last day outside the rule' + (': ' + '; '.join(bad[:5]) if bad else '.')}


def check_verifiers(db, now: float) -> dict:
    """Critical: an answer recorded in the last day was verified by its own writer (the rule: the verifier is never the writer)."""
    rows = db.execute("SELECT local_id, key, writer, verified_by FROM answer_verifiers WHERE at_ms >= ? "
                      "AND lower(verified_by) = lower(writer)", (_since(now),)).fetchall()
    return {'name': 'verifiers', 'severity': 'critical', 'ok': not rows, 'count': len(rows),
            'detail': f'{len(rows)} answer(s) in the last day verified by their own writer'
                      + (': ' + '; '.join(f'{key} ({who})' for _, key, _, who in rows[:5]) if rows else '.')}


def check_hold_all_publishes(db, hold_all_on: bool, now: float) -> dict:
    """Alert: answers were published at add while hold-all is on (the rule: hold-all until the audits show under 10% wrong)."""
    n = db.execute("SELECT COUNT(*) FROM add_log WHERE outcome = 'published' AND at_ms >= ?", (_since(now),)).fetchone()[0] if hold_all_on else 0
    return {'name': 'hold_all_publishes', 'severity': 'alert', 'ok': not n, 'count': n,
            'detail': (f'hold-all is on, yet {n} answer(s) were published at add in the last day' if n
                       else 'no answer was published at add while hold-all is on.')}


def check_bulk_snapshots(db, now: float, root=None) -> dict:
    """Alert: a bulk coordinator command of the last day has no snapshot folder from the hour before it (the rule: snapshots first)."""
    import datetime as _dt
    import backup_data
    root = Path(root) if root is not None else backup_data.BACKUP_ROOT
    folders = []
    snap = root / 'snapshots'
    if snap.is_dir():
        for p in snap.iterdir():
            try:
                folders.append(_dt.datetime.strptime(p.name, '%Y-%m-%dT%H%M%S').timestamp())
            except ValueError:
                continue
    likes = ' OR '.join('command LIKE ?' for _ in BULK_PATTERNS)
    rows = db.execute(f'SELECT at_ms, command FROM coordinator_log WHERE at_ms >= ? AND ({likes})',
                      (_since(now), *BULK_PATTERNS)).fetchall()
    missing = [cmd for at_ms, cmd in rows
               if not any(at_ms / 1000 - SNAPSHOT_WINDOW_S <= t <= at_ms / 1000 + 60 for t in folders)]
    return {'name': 'bulk_snapshots', 'severity': 'alert', 'ok': not missing, 'count': len(missing),
            'detail': f'{len(missing)} bulk command(s) in the last day with no snapshot from the hour before'
                      + (': ' + '; '.join(missing[:3]) if missing else '.')}


def check_notme_markings(db, now: float) -> dict:
    """Alert: an accepted notme or other_party marking of the last day whose stored line gives no reason (the rule: a namesake or
    other party is stated with its reason; add refuses a bare marking)."""
    rows = db.execute("SELECT local_id, key, n, line FROM notme_markings WHERE at_ms >= ?", (_since(now),)).fetchall()
    bare = []
    for _local_id, key, n, line in rows:
        words = re.sub(r'^\s*(?:considered:\s*)?\d+\s+(notme|other_party)\b', '', line or '').split()
        if len(words) < 3:
            bare.append(f'{key} item {n}')
    return {'name': 'notme_markings', 'severity': 'alert', 'ok': not bare, 'count': len(bare),
            'detail': f'{len(bare)} stored marking(s) of the last day with no reason' + (': ' + '; '.join(bare[:5]) if bare else '.')}


def check_large_releases(db, now: float) -> dict:
    """Alert: a large employer's answer released in the last day with a release note too short to say what was checked
    (CLAUDE.md: say in the release note what you checked; large = 500+ open roles or 10,000+ employees)."""
    rows = db.execute("SELECT local_id, key, size_json, note FROM ai_batch_review WHERE status = 'released' AND reviewed_at_ms >= ?",
                      (_since(now),)).fetchall()
    bad = []
    for _local_id, key, size_json, note in rows:
        try:
            size = json.loads(size_json or '{}') or {}
        except ValueError:
            size = {}
        if not isinstance(size, dict):
            size = {}
        large = (size.get('open_roles') or 0) >= 500 or (size.get('employees') or 0) >= 10000
        if large and len((note or '').strip()) < MIN_RELEASE_NOTE:
            bad.append(key)
    return {'name': 'large_releases', 'severity': 'alert', 'ok': not bad, 'count': len(bad),
            'detail': f'{len(bad)} large employer answer(s) released in the last day with a note that says nothing checked'
                      + (': ' + '; '.join(bad[:5]) if bad else '.')}


def _call_arguments(text: str, open_index: int) -> str:
    """The text between the '(' at OPEN_INDEX and its matching ')' (string literals skipped; the rest of the text if unclosed)."""
    depth = 0
    index = open_index
    while index < len(text):
        char = text[index]
        if char in '\'"':
            end = text.find(char, index + 1)
            if end < 0:
                break
            index = end + 1
            continue
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth == 0:
                return text[open_index + 1:index]
        index += 1
    return text[open_index + 1:]


def check_busy_timeouts(folder: Path | None = None) -> dict:
    """Alert: a python/*.py script calls sqlite3.connect with no timeout (the rule: every writer waits out a lock; sqlite_retry.connect
    sets the 60 s busy timeout and the retry)."""
    folder = Path(folder) if folder is not None else HERE
    bad = []
    for path in sorted(folder.glob('*.py')):
        text = path.read_text(errors='replace')
        for match in re.finditer(r'sqlite3\.connect\(', text):
            if 'timeout' not in _call_arguments(text, match.end() - 1):   # balanced parens: a nested call like Path(x) doesn't end it
                bad.append(path.name)
                break
    return {'name': 'busy_timeouts', 'severity': 'alert', 'ok': not bad, 'count': len(bad),
            'detail': f'{len(bad)} script(s) open SQLite with no busy timeout' + (': ' + ', '.join(bad[:8]) if bad else '.')}


def stored_text_problems(record: dict) -> list[tuple[str, str]]:
    """(rule, detail) for one stored hand answer, from its compact text alone: narration, quotes over five words, accolade medal text,
    a programme medal quoting no figure, a multi-year total quoted without a yearly figure, an impact measurement quoting no measure,
    and a type of other. Pure: the tests call it on fixtures."""
    import hand_claim_checks as hc
    import hand_score as hs
    import item_rules
    out: list[tuple[str, str]] = []
    compact = record.get('compact') or ''
    sections: dict[str, list[str]] = {}
    current = None
    for line in compact.split('\n'):
        if line.startswith('## '):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    for name in ('audit', 'impact', 'qol'):
        text = '\n'.join(sections.get(name, []))
        if not text.strip():
            continue
        for problem in hc.narration_problems(name, text):
            out.append(('no narration', f'{name}: {problem}'))
        for m in hc.QUOTE.finditer(text):
            if len(m.group(1).split()) > NO_QUOTE_WORDS:
                out.append(('no quotes', f'{name}: a quoted run of {len(m.group(1).split())} words'))
    for line in compact.split('\n'):
        if not line.startswith('medals:'):
            continue
        for k, level, _n, quoted in hs.TOKEN.findall(line[len('medals:'):]):
            if level in MEDAL_DEFAULTS or not quoted:
                continue
            if item_rules.accolade_item(quoted):
                out.append(('accolades earn no medal', f'{k}={level} quotes an accolade: "{quoted[:60]}"'))
            if k in hs.COUNT_MEDALS and not re.search(r'\d', quoted):
                out.append(('impact medals need counts', f'{k}={level} quotes no figure: "{quoted[:60]}"'))
            if hs._TOTAL.search(quoted) and hs._MONEY.search(quoted) and not hs._YEARLY.search(quoted):
                out.append(('multi-year totals divided', f'{k}={level} quotes a total with no yearly figure: "{quoted[:60]}"'))
            if k == 'impact_measurement' and not re.search(r'measur|outcome|evaluat|data|report|stud|result|survey', quoted, re.I):
                out.append(('impact measurement not from a count', f'impact_measurement={level} quotes no measure: "{quoted[:60]}"'))
    if re.search(r'\btype=other\b', compact):
        out.append(('never other', 'the answer is typed other'))
    return out


def check_stored_text(path: Path | None = None, now: float | None = None) -> dict:
    """Alert: the hand answers written in the last day (the tracked compact's `at`) fail a text rule that the write-time checks should
    have refused. Older answers predate the rules and are not read here (a backlog is a re-ask, not an alert)."""
    path = Path(path) if path is not None else HERE / 'experiments' / 'hand_answers' / 'pipeline_hand.jsonl'
    now = now or now_s()
    counts: dict[str, int] = {}
    examples: list[str] = []
    answers = 0
    with path.open() as handle:
        for line in handle:
            if not line.strip():
                continue
            stamp = re.search(r'"at": "([^"]+)"', line)   # read the date before parsing the whole record (the file is large)
            try:
                when = datetime.datetime.fromisoformat(stamp.group(1)).timestamp() if stamp else 0.0
            except ValueError:
                continue
            if when < now - DAY_S:
                continue
            record = json.loads(line)
            answers += 1
            problems = stored_text_problems(record)
            for rule, _detail in problems:
                counts[rule] = counts.get(rule, 0) + 1
            if problems and len(examples) < 5:
                examples.append(f'{record.get("key")}: {problems[0][1]}')
    total = sum(counts.values())
    if not total:
        detail = f'{answers} stored answers read; no text problem.'
    else:
        detail = (f'{answers} stored answers read; {total} text problem(s): ' + ', '.join(f'{k} {v}' for k, v in sorted(counts.items()))
                  + '; e.g. ' + ' | '.join(examples))
    return {'name': 'stored_text', 'severity': 'alert', 'ok': total == 0, 'count': total, 'detail': detail}


def rule_checks(now: float) -> list[dict]:
    """The line-2 re-checks of the rule registry (safeguards G, python/rule_registry.py). run_checks calls it. Each check opens its own
    connections and closes them; a check that cannot run is an alert of its own, and the others still run."""
    import hand_score as hs
    import audits
    import ai_batch as ab

    def guarded(name, run):
        try:
            return run()
        except Exception as error:   # a check that cannot run is an alert, never a silent pass
            return {'name': name, 'severity': 'alert', 'ok': False, 'count': 0, 'detail': f'the check could not run: {error}'}

    def receipts_checks():
        gw = eg.connect()
        try:
            return [check_self_release(gw, now), check_dry_run_searches(gw, now), check_session_budgets(gw, now),
                    check_role_actions(gw, now), check_vibe_access(gw, now), check_verifiers(gw, now),
                    check_hold_all_publishes(gw, audits.hold_all_state(hs.HOLD_ALL_HAND_ANSWERS)['on'], now),
                    check_bulk_snapshots(gw, now), check_notme_markings(gw, now)]
        finally:
            gw.close()

    def holds_checks():
        holds = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
        try:
            gw = eg.connect()
            try:
                return [check_hold_clears(holds, gw, now), check_large_releases(holds, now)]
            finally:
                gw.close()
        finally:
            holds.close()

    out: list[dict] = []
    for name, run in (('rule_receipts', receipts_checks), ('rule_holds', holds_checks),
                      ('busy_timeouts', check_busy_timeouts), ('stored_text', lambda: check_stored_text(now=now))):
        result = guarded(name, run)
        out.extend(result if isinstance(result, list) else [result])
    return out


def run_checks(now: float | None = None, previous: dict | None = None) -> dict:
    now = now or now_s()
    import hand_score as hs
    import audits
    checks: list[dict] = []
    runners = [lambda: check_receipts(now), lambda: check_forbidden_commits(now), lambda: check_claims_stale(now),
               lambda: check_done_without_outcome(now), lambda: check_held_growth(now), lambda: check_spend(now),
               lambda: check_refusals(now), check_holds_and_suspensions,
               lambda: check_coordinator_attribution(now, previous), lambda: check_prompt_transcripts(now),
               lambda: rule_checks(now)]
    for run in runners:
        try:
            result = run()
        except Exception as error:   # a check that cannot run is an alert, never a silent pass
            result = {'name': getattr(run, '__name__', 'check'), 'severity': 'alert', 'ok': False, 'count': 0,
                      'detail': f'the check could not run: {error}'}
        checks.extend(result if isinstance(result, list) else [result])
    state = audits.hold_all_state(hs.HOLD_ALL_HAND_ANSWERS)
    critical = [c['name'] for c in checks if not c['ok'] and c['severity'] == 'critical']
    alerts = [c['name'] for c in checks if not c['ok'] and c['severity'] == 'alert']
    return {'time': iso(now), 'time_ms': int(now * 1000), 'agents_recent': agents_recent(now),
            'checks': checks, 'critical': critical, 'alerts': alerts,
            'hold_all': {'on': state['on'], 'why': state['why'], 'rate': state['rate'], 'audits': state['n'],
                         'wrong': state['wrong'], 'threshold': state['threshold'], 'override': hs.HOLD_ALL_HAND_ANSWERS},
            'stopped': stop_flag.read() is not None}


def write_json(summary: dict) -> None:
    SENTINEL_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = SENTINEL_JSON.with_name(SENTINEL_JSON.name + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    os.replace(tmp, SENTINEL_JSON)


def text_of(summary: dict) -> str:
    lines = [f"sentinel {summary['time']}: {len(summary['critical'])} critical, {len(summary['alerts'])} alert(s); "
             f"agents recent: {'yes' if summary['agents_recent'] else 'no'}; stop flag: {'SET' if summary['stopped'] else 'clear'}"]
    for c in summary['checks']:
        lines.append(f"  [{'ok' if c['ok'] else c['severity']}] {c['name']}: {c['detail']}")
    h = summary['hold_all']
    rate = 'no audits' if h['rate'] is None else f"{h['rate']:.1%} wrong of {h['audits']}"
    lines.append(f"  hold-all: {'ON' if h['on'] else 'OFF'} ({h['why']}); rolling rate {rate}")
    return '\n'.join(lines)


def previous_summary() -> dict | None:
    try:
        return json.loads(SENTINEL_JSON.read_text()) if SENTINEL_JSON.exists() else None
    except (OSError, ValueError):
        return None


def check(no_stop: bool = False) -> dict:
    previous = previous_summary()
    summary = run_checks(previous=previous)
    write_json(summary)
    if summary['critical'] and not no_stop:
        stop_flag.write('sentinel: critical alert(s): ' + ', '.join(summary['critical']), by='sentinel', checks=summary['critical'])
        summary['stopped'] = True
        write_json(summary)
    append_outbox(new_critical_alerts(summary, previous))
    with SENTINEL_LOG.open('a') as f:
        f.write(f"{summary['time']} critical={summary['critical']} alerts={summary['alerts']}\n")
    print(text_of(summary))
    return summary


def alert_record(when: str, name: str, detail: str) -> dict:
    """One outbox line: the alert's time, check, detail, fingerprint (the check and its detail) and id (the ack key, unique per record)."""
    fingerprint = hashlib.sha256(f'{name}|{detail}'.encode('utf-8')).hexdigest()[:16]
    ident = hashlib.sha256(f'{when}|{fingerprint}'.encode('utf-8')).hexdigest()[:12]
    return {'time': when, 'check': name, 'detail': detail, 'fingerprint': fingerprint, 'id': ident}


def new_critical_alerts(summary: dict, previous: dict | None) -> list[dict]:
    """The critical alerts of this check that were not critical in the previous check (a check that stays critical is not pushed
    again; a check that clears and returns is new). With no previous check, every critical alert is new."""
    seen = set((previous or {}).get('critical') or [])
    return [alert_record(summary['time'], c['name'], c['detail']) for c in summary['checks']
            if not c['ok'] and c['severity'] == 'critical' and c['name'] not in seen]


def append_outbox(records: list[dict]) -> None:
    if not records:
        return
    ALERTS_OUTBOX.parent.mkdir(parents=True, exist_ok=True)
    with ALERTS_OUTBOX.open('a', encoding='utf-8') as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')


def read_outbox() -> tuple[list[dict], set]:
    """(the alert records, the acknowledged ids). A line that does not parse is skipped."""
    alerts, acked = [], set()
    if not ALERTS_OUTBOX.exists():
        return alerts, acked
    for line in ALERTS_OUTBOX.read_text(encoding='utf-8').splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if 'ack' in row:
            acked.add(row['ack'])
        elif 'id' in row:
            alerts.append(row)
    return alerts, acked


def pending_alerts() -> list[dict]:
    alerts, acked = read_outbox()
    return [a for a in alerts if a['id'] not in acked]


def push_line(alert: dict) -> str:
    """One line for a short notification, at most PUSH_LINE_MAX characters; the id is kept whole so the coordinator can acknowledge it."""
    head = f"CRITICAL {alert['check']} {str(alert['time'])[:16].replace('T', ' ')}Z [ack {alert['id']}] "
    detail = ' '.join(str(alert.get('detail', '')).split())
    room = PUSH_LINE_MAX - len(head)
    if len(detail) > room:
        detail = detail[:max(0, room - 3)] + '...'
    return (head + detail)[:PUSH_LINE_MAX]


def ack_alert(ident: str) -> None:
    alerts, acked = read_outbox()
    match = [a for a in alerts if a['id'] == ident]
    if not match:
        raise SystemExit(f'No alert {ident} in {ALERTS_OUTBOX}. Nothing changed.')
    if ident in acked:
        print(f'Alert {ident} was already acknowledged.')
        return
    ALERTS_OUTBOX.parent.mkdir(parents=True, exist_ok=True)
    with ALERTS_OUTBOX.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps({'ack': ident, 'time': iso(now_s())}) + '\n')
    print(f'Acknowledged {ident}: {match[0]["check"]}.')


def stop(reason: str) -> None:
    if len((reason or '').strip()) < 20:
        raise SystemExit('Say in --reason why the agents are stopped (at least 20 characters). Nothing changed.')
    stop_flag.write(reason.strip(), by=os.environ.get('JSFG_WHO', 'owner'))
    print(f'Agents stopped: {reason.strip()} (server/cache/STOP_AGENTS). Resume (the coordinator, with a token): '
          'python3 python/sentinel.py resume --note "..." --why "..."')


def resume(note: str, why: str = '') -> None:
    """Removes the stop flag. The coordinator only (this hour's token); the action is logged with WHY (coordinator_auth)."""
    coordinator_auth.require('sentinel resume')
    if len((note or '').strip()) < 20:
        raise SystemExit('Say in --note what was settled before the agents resume (at least 20 characters). Nothing changed.')
    previous = stop_flag.read()
    cleared = stop_flag.clear()
    coordinator_auth.log_action('sentinel resume', args=note.strip()[:200], why=why)
    if not cleared:
        print('The agents were not stopped.')
        return
    with SENTINEL_LOG.open('a') as f:
        f.write(f"{iso(now_s())} resume (was: {previous.get('reason') if previous else '?'}): {note.strip()}\n")
    print(f'Agents resumed: {note.strip()}')


def status() -> str:
    flag = stop_flag.read()
    text = 'agents: ' + (f"STOPPED ({flag.get('reason')})" if flag else 'running') + '\n'
    if SENTINEL_JSON.exists():
        try:
            text += text_of(json.loads(SENTINEL_JSON.read_text()))
        except (OSError, ValueError) as error:
            text += f'sentinel.json does not parse: {error}'
    else:
        text += 'no sentinel run yet: python3 python/sentinel.py check'
    return text


CRON = f'*/30 * * * * cd {ROOT} && /opt/anaconda3/bin/python3 python/sentinel.py check >> {SENTINEL_LOG} 2>&1'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    c = sub.add_parser('check')
    c.add_argument('--no-stop', action='store_true', help='evaluate and write the JSON, but do not set the stop flag on a critical alert')
    sub.add_parser('status')
    s = sub.add_parser('stop')
    s.add_argument('--reason', required=True)
    r = sub.add_parser('resume')
    r.add_argument('--note', required=True)
    r.add_argument('--why', default='', help='why the agents resume (logged; the sentinel alerts on a resume with no why)')
    sub.add_parser('cron-line')
    al = sub.add_parser('alerts', help='pending push alerts (one line each), or --ack ID')
    al.add_argument('--pending', action='store_true', help='list the pending alerts (the default)')
    al.add_argument('--ack', default='', help='acknowledge the alert with this id')
    t = sub.add_parser('transcripts', help='the transcript check without the hook (read only): matched / mismatched / missing')
    t.add_argument('--who-prefix', default='', help='only the render-log sessions whose NAME starts with this (e.g. wf-dry1)')
    t.add_argument('--root', default='', help='the Claude Code project folder (default: ~/.claude/projects/-Users-8s-...)')
    args = parser.parse_args(argv)
    coordinator_auth.set_why(getattr(args, 'why', ''))
    if args.command == 'check':
        check(args.no_stop)
    elif args.command == 'status':
        print(status())
    elif args.command == 'stop':
        stop(args.reason)
    elif args.command == 'resume':
        resume(args.note, args.why)
    elif args.command == 'cron-line':
        print(CRON)
    elif args.command == 'alerts':
        if args.ack:
            ack_alert(args.ack.strip())
        else:
            for alert in pending_alerts():
                print(push_line(alert))
    elif args.command == 'transcripts':
        print(transcripts_report(args.who_prefix, Path(args.root) if args.root else None))
    return 0


def transcripts_report(who_prefix: str = '', root: Path | None = None) -> str:
    """The transcript check's report (read only: no JSON, no hold, no stop flag). One line a session, then the totals."""
    import evidence_gateway as eg
    db = eg.connect()
    try:
        renders = render_rows(db)
        since = db.execute('SELECT MIN(at_ms) FROM prompt_renders').fetchone()[0] or 0
    finally:
        db.close()
    scan = transcript_scan(renders, root=root, who_prefix=who_prefix, since_ms=since)
    lines = []
    for label, rows in (('matched', scan['matched']), ('mismatched', scan['mismatched'])):
        for row in rows:
            session, who, path, *detail = row
            lines.append(f'{label:10} {session} {who:14} {Path(path).name}' + (f' ({detail[0]})' if detail else ''))
    for session in scan['missing']:
        lines.append(f'missing    {session} {renders[session][1]:14} no subagent transcript ran it')
    lines.append(f'matched {len(scan["matched"])}, mismatched {len(scan["mismatched"])}, missing {len(scan["missing"])} '
                 f'({scan["files"]} transcript file(s) with a rendered session; render log of {len(renders)} sessions; prefix {who_prefix!r})')
    return '\n'.join(lines)


if __name__ == '__main__':
    sys.exit(main())
