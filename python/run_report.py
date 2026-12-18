"""Run reports from the databases (the owner, 2026-10-26: "agents' prose is never the record"; guardrails.md, "Run reports").

    python3 python/run_report.py --who-prefix hk-9,hk-10 [--since MS] [--json]
    python3 python/run_report.py --session-tag RUN-2026-10-27 [--json]
    python3 python/run_report.py --who-prefix RL --session-tag RUN-X --since MS
    python3 python/run_report.py --session-tag RUN-X --timing [--json]   # 2.1.0-prep: tool calls and minutes per agent and per employer
    python3 python/run_report.py --throughput rr-batch9,rr-batch10 [--min-per-hour 90]   # the owner's fail case (2026-10-27): exit 1 below 90 an hour
    python3 python/run_report.py --cost rr-batch9,rr-batch10 [--max-per-employer 0.20]    # the owner's second fail case: exit 1 above 20 cents
    python3 python/run_report.py --quality [--max-wrong-rate 0.001]   # the owner's third: exit 1 unless shown at most 0.1% wrong after review

The names are the readers in the claims table, the add log, the sessions, the receipts, the holds and the audits; --who-prefix keeps
the names that start with each given text, and --session-tag adds the readers of the evidence sessions started with that --tag.
--since is epoch milliseconds (the default: every record). Reads only: the claims (python/vibe/ranks.sqlite, read only), the review
table and the holds (cache database), the receipts log (evidence_gateway), the search records (python/search_db/searches.sqlite).
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import datetime
import json
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai_batch as ab  # noqa: E402
import evidence_gateway as eg  # noqa: E402
import sentinel as sen  # noqa: E402

CLAIM_KINDS = eg.CLAIM_CHECKS


def ro(path: Path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=60)


def names_for(prefixes: list[str], tag: str, db) -> set[str]:
    """The reader names the prefixes select, plus the readers of the sessions started with the tag."""
    found = set()
    for (who,) in db.execute('SELECT DISTINCT who FROM sessions'):
        found.add(who)
    for sql in ('SELECT DISTINCT who FROM add_log', 'SELECT DISTINCT who FROM answer_receipts', 'SELECT DISTINCT who FROM review_receipts'):
        found.update(who for (who,) in db.execute(sql))
    try:
        found.update(who for (who,) in db.execute("SELECT DISTINCT held_by FROM checker_holds WHERE held_by NOT IN ('suspensions')"))
    except sqlite3.Error:
        pass
    for (worker,) in sen.ranks_rows("SELECT DISTINCT worker FROM claims") if (sen.RANKS_DB.exists()) else []:
        if worker.startswith('done:'):
            worker = worker.split(':')[-1]
        found.add(worker)
    wanted = set()
    lowered = [p.lower() for p in prefixes]
    for name in found:
        if name and any(name.lower().startswith(p) for p in lowered):
            wanted.add(name)
    if tag:
        wanted.update(who for (who,) in db.execute('SELECT DISTINCT who FROM sessions WHERE run_tag = ?', (tag,)))
    return wanted


def build(prefixes: list[str], since_ms: int = 0, tag: str = '') -> dict:
    db = eg.connect()
    try:
        names = names_for(prefixes, tag, db)
        ph = ','.join('?' for _ in names) or "''"
        who_list = sorted(names)
        since_s = since_ms / 1000.0
        report = {'readers': who_list, 'since_ms': since_ms, 'tag': tag or None}
        # Claims (the queue): claimed keys, outcomes, the claims still open, and the done claims without an outcome.
        claims = []
        if sen.RANKS_DB.exists():
            claims = sen.ranks_rows('SELECT key, worker, at FROM claims WHERE at >= ?', (since_s,))
        mine = []
        for key, worker, at in claims:
            if worker.startswith('done:'):
                parts = worker.split(':')
                outcome, who = parts[1], parts[-1]
            else:
                outcome, who = None, worker
            if who in names:
                mine.append({'key': key, 'who': who, 'at_s': at, 'outcome': outcome})
        report['claimed'] = [m['key'] for m in mine]
        outcomes: dict[str, int] = {}
        for m in mine:
            label = m['outcome'] or 'open'
            outcomes[label] = outcomes.get(label, 0) + 1
        report['claim_outcomes'] = outcomes
        open_claims = [m for m in mine if m['outcome'] is None]
        report['claims_open'] = [f"{m['key']} ({m['who']})" for m in open_claims]
        no_outcome = []
        for m in mine:
            if m['outcome'] not in ('recorded', 'not-recorded'):   # a queue outcome (same-name, not-preparable, held-for-review) is an outcome
                continue
            if m['outcome'] == 'not-recorded' or not sen.has_outcome(m['key'], m['who'], m['at_s']):
                no_outcome.append(f"{m['key']} ({m['who']}, {m['outcome']})")
        report['keys_with_no_outcome'] = no_outcome + [f"{m['key']} ({m['who']}, claim open)" for m in open_claims]
        # Adds: the add log (held, published, refused) and the refusals by check.
        adds = {'held': 0, 'published': 0, 'refused': 0}
        claim_refused = 0
        for outcome, checks in db.execute(f'SELECT outcome, checks FROM add_log WHERE who IN ({ph}) AND at_ms >= ?', (*who_list, since_ms)) if names else []:
            adds[outcome] = adds.get(outcome, 0) + 1
            if outcome == 'refused' and any(k in CLAIM_KINDS for k in json.loads(checks or '[]')):
                claim_refused += 1
        report['adds'] = adds
        by_check: dict[str, int] = {}
        for (kind,) in db.execute(f"SELECT check_name FROM refusals WHERE command = 'add' AND who IN ({ph}) AND at_ms >= ?",
                                  (*who_list, since_ms)) if names else []:
            by_check[kind] = by_check.get(kind, 0) + 1
        report['add_refusals_by_check'] = by_check
        report['claim_check_refusals_adds'] = claim_refused
        # Receipts present: the answers and reviews recorded with receipts by these readers.
        report['receipts'] = {
            'answers': db.execute(f'SELECT COUNT(*) FROM answer_receipts WHERE who IN ({ph}) AND recorded_at_ms >= ?', (*who_list, since_ms)).fetchone()[0] if names else 0,
            'reviews': db.execute(f'SELECT COUNT(*) FROM review_receipts WHERE who IN ({ph}) AND recorded_at_ms >= ?', (*who_list, since_ms)).fetchone()[0] if names else 0,
        }
        # Searches: the queries the sessions asked, and the cost of the claimed employers' searches (search records).
        session_ids = [s for (s,) in db.execute(f'SELECT session FROM sessions WHERE who IN ({ph})', who_list)] if names else []
        queries = 0
        if session_ids:
            sp = ','.join('?' for _ in session_ids)
            queries = db.execute(f'SELECT COALESCE(SUM(queries), 0) FROM session_searches WHERE session IN ({sp})', session_ids).fetchone()[0]
        report['searches'] = {'queries_under_sessions': queries, 'cost_of_claimed_employers': search_cost(report['claimed'])}
        # Holds placed by these readers (checker holds), and the answers held for the review.
        cache = ro(ab.CACHE_DB)
        try:
            holds = cache.execute(f"SELECT key, held_by, held_at_ms, cleared_at_ms FROM checker_holds WHERE held_by IN ({ph}) AND held_at_ms >= ?",
                                  (*who_list, since_ms)).fetchall() if names else []
            report['holds_placed'] = {'count': len(holds), 'open': sum(1 for h in holds if h[3] is None),
                                      'keys': [h[0] for h in holds]}
            report['held_answers_by_writer'] = writers_held(cache, who_list, since_ms) if names else {}
        finally:
            cache.close()
        # Audits: routed to these writers, and the verdicts these checkers gave.
        routed = db.execute(f'SELECT COUNT(*) FROM audit_queue WHERE writer IN ({ph}) AND routed_at_ms >= ?', (*who_list, since_ms)).fetchone()[0] if names else 0
        verdicts = {'ok': 0, 'wrong': 0}
        if names:
            for verdict, count in db.execute(f'SELECT verdict, COUNT(*) FROM audit_queue WHERE checker IN ({ph}) AND verdict_at_ms >= ? '
                                             'GROUP BY verdict', (*who_list, since_ms)):
                verdicts[verdict] = count
        report['audits'] = {'routed_to_writers': routed, 'verdicts_by_checkers': verdicts}
        # Releases by these reviewers.
        report['releases'] = db.execute(f"SELECT COUNT(*) FROM review_receipts WHERE kind = 'release' AND who IN ({ph}) AND recorded_at_ms >= ?",
                                        (*who_list, since_ms)).fetchone()[0] if names else 0
        return report
    finally:
        db.close()


def _stamp_ms(stamp) -> int | None:
    try:
        return int(datetime.datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp() * 1000)
    except (TypeError, ValueError):
        return None


def timing(tag: str, root: Path | None = None) -> dict:
    """2.1.0-prep (the coordinator's measure before and after a build): for the evidence sessions of run TAG, the tool calls each subagent
    transcript made and its span in minutes, per agent (session) and per employer (the session's subject). A transcript is read when it names
    one of the tag's sessions in a `--session S` command (the sentinel's transcript scan finds them the same way) and was written after the
    tag's first session started; a transcript is counted for the session it names most. An employer's minutes are the wall-clock span of its
    sessions (first start to last end); its agent_minutes are the sum of its agents' spans."""
    db = eg.connect()
    try:
        rows = db.execute('SELECT session, who, phase, subject, started_at_ms FROM sessions WHERE run_tag = ?', (tag,)).fetchall()
    finally:
        db.close()
    info = {session: {'who': who, 'phase': phase, 'employer': subject or '', 'started_ms': started}
            for session, who, phase, subject, started in rows}
    found = {session: {'tool_calls': 0, 'start_ms': None, 'end_ms': None, 'transcripts': 0} for session in info}
    root = root or sen.CLAUDE_PROJECTS
    if info and root.exists():
        cutoff = min(row['started_ms'] for row in info.values()) / 1000 - 60
        known = [session.encode() for session in info]
        for path in root.rglob('*.jsonl'):
            if 'subagents' not in path.parts or path.stat().st_mtime < cutoff:
                continue
            data = path.read_bytes()
            if not any(k in data for k in known):
                continue
            calls, stamps, mentions = 0, [], {}
            for line in data.split(b'\n'):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                stamp = _stamp_ms(entry.get('timestamp'))
                if stamp is not None:
                    stamps.append(stamp)
                content = (entry.get('message') or {}).get('content')
                for block in content if isinstance(content, list) else []:
                    if not (isinstance(block, dict) and block.get('type') == 'tool_use'):
                        continue
                    calls += 1
                    command = str((block.get('input') or {}).get('command', ''))
                    for session in sen.SESSION_FLAG.findall(command):
                        if session in info:
                            mentions[session] = mentions.get(session, 0) + 1
            if not mentions or not calls:
                continue
            session = max(mentions, key=mentions.get)
            record = found[session]
            record['tool_calls'] += calls
            record['transcripts'] += 1
            if stamps:
                record['start_ms'] = min(stamps) if record['start_ms'] is None else min(record['start_ms'], min(stamps))
                record['end_ms'] = max(stamps) if record['end_ms'] is None else max(record['end_ms'], max(stamps))
    agents = []
    for session, row in sorted(info.items(), key=lambda kv: kv[1]['started_ms']):
        rec = found[session]
        minutes = (rec['end_ms'] - rec['start_ms']) / 60000 if rec['start_ms'] is not None else None
        agents.append({'session': session, 'who': row['who'], 'phase': row['phase'], 'employer': row['employer'],
                       'tool_calls': rec['tool_calls'], 'transcripts': rec['transcripts'],
                       'minutes': round(minutes, 2) if minutes is not None else None})
    by_employer: dict[str, dict] = {}
    for agent in agents:
        if not agent['employer']:
            continue
        rec = by_employer.setdefault(agent['employer'], {'employer': agent['employer'], 'sessions': 0, 'tool_calls': 0, 'agent_minutes': 0.0,
                                                         'start_ms': None, 'end_ms': None})
        rec['sessions'] += 1
        rec['tool_calls'] += agent['tool_calls']
        rec['agent_minutes'] += agent['minutes'] or 0.0
        session_rec = found[agent['session']]
        if session_rec['start_ms'] is not None:
            rec['start_ms'] = session_rec['start_ms'] if rec['start_ms'] is None else min(rec['start_ms'], session_rec['start_ms'])
            rec['end_ms'] = session_rec['end_ms'] if rec['end_ms'] is None else max(rec['end_ms'], session_rec['end_ms'])
    employers = []
    for rec in sorted(by_employer.values(), key=lambda r: r['start_ms'] or 0):
        span = (rec['end_ms'] - rec['start_ms']) / 60000 if rec['start_ms'] is not None else None
        employers.append({'employer': rec['employer'], 'sessions': rec['sessions'], 'tool_calls': rec['tool_calls'],
                          'minutes': round(span, 2) if span is not None else None, 'agent_minutes': round(rec['agent_minutes'], 2)})
    return {'tag': tag, 'agents': agents, 'employers': employers,
            'totals': {'agents': len(agents), 'tool_calls': sum(a['tool_calls'] for a in agents),
                       'employers': len(employers),
                       'calls_per_employer': round(sum(a['tool_calls'] for a in agents) / len(employers), 1) if employers else None}}


MIN_PER_HOUR = 90   # the owner, 2026-10-27: "We must reach 90 per hour, or else it is a failure. Ideally even faster"


def throughput(tags: list[str], min_per_hour: float = MIN_PER_HOUR) -> dict:
    """The owner's fail case (2026-10-27): employers recorded an hour by the runs TAGS together. Recorded = an answer receipt (the
    gateway's record of an add, never an agent's reply) written by one of the tags' session readers. The window runs from the tags' first
    session start to their last receipt or session start, whichever is later, so a run's lost and requeued employers cost it time."""
    db = eg.connect()
    try:
        ph = ','.join('?' for _ in tags)
        first, last_start = db.execute(f'SELECT MIN(started_at_ms), MAX(started_at_ms) FROM sessions WHERE run_tag IN ({ph})', tags).fetchone()
        # 2026-10-27: a receipt counts when the session that recorded it is one of the runs' (a sections run's writer is a merge with no
        # session, so the receipt's `who`, the writer, matches none of them; its session is the final verifier's)
        recorded, last_receipt = db.execute(f'SELECT COUNT(DISTINCT key), MAX(recorded_at_ms) FROM answer_receipts WHERE session IN '
                                            f'(SELECT session FROM sessions WHERE run_tag IN ({ph})) AND recorded_at_ms >= ?',
                                            (*tags, first or 0)).fetchone()
    finally:
        db.close()
    end = max(x for x in (last_start, last_receipt) if x is not None) if first is not None else None
    hours = (end - first) / 3_600_000 if first is not None and end > first else None
    rate = round(recorded / hours, 1) if hours else None
    return {'tags': tags, 'recorded': recorded, 'hours': round(hours, 3) if hours else None, 'per_hour': rate,
            'min_per_hour': min_per_hour, 'passed': rate is not None and rate >= min_per_hour}


MAX_COST_PER_EMPLOYER = 0.45   # the owner, 2026-10-28: "yeah 25-45 is fine" (was 0.20, 2026-10-27, before the measured cost floor of accurate answers)
# Haiku 5.5 list prices, dollars per million tokens (claude-api skill, cached 2026-10-06): a prompt over 100K tokens is billed at the
# higher pair for the whole request. Cache reads are 0.1x the input price, 5-minute cache writes 1.25x, 1-hour writes 2x.
PRICES = {'claude-haiku-5-5': {'tier_tokens': 100_000, 'low': (0.10, 0.50), 'high': (0.50, 2.50)}}
# 2026-10-28 (the spending audit, python/spend_ledger.py): Opus 5.5, the coordinator's model: $4 / $20, one rate at any prompt length
# (no tier: tier_tokens None), cache reads 0.05x the input price ($0.20), cache writes 1.25x and 2x ($5 and $8; claude-api skill)
PRICES['claude-opus-5-5'] = {'tier_tokens': None, 'low': (4.0, 20.0), 'high': (4.0, 20.0), 'read_x': 0.05}
# The other models this project's sessions have used (the spending audit; claude-api skill list prices, one rate at any prompt length):
# Sonnet 5.5 $2 / $10 (reads 0.1x), Fable 5.1 $10 / $50 (reads 0.025x), Opus 4.8 $5 / $25 (reads 0.1x)
PRICES['claude-sonnet-5-5'] = {'tier_tokens': None, 'low': (2.0, 10.0), 'high': (2.0, 10.0)}
PRICES['claude-fable-5-1'] = {'tier_tokens': None, 'low': (10.0, 50.0), 'high': (10.0, 50.0), 'read_x': 0.025}
PRICES['claude-opus-4-8'] = {'tier_tokens': None, 'low': (5.0, 25.0), 'high': (5.0, 25.0)}
# 2026-10-28: '<synthetic>' is the harness's placeholder for a message it wrote itself (no request was billed; its usage is zero)
PRICES['<synthetic>'] = {'tier_tokens': 100_000, 'low': (0.0, 0.0), 'high': (0.0, 0.0)}


def request_cost(model: str, usage: dict) -> tuple[float, bool]:
    """The dollar cost of one API request from its usage block, and whether its prompt was over the model's price tier. An unknown
    model raises (a cost never guessed)."""
    parts = request_cost_parts(model, usage)
    return sum(parts[:4]), parts[4]


def request_cost_parts(model: str, usage: dict) -> tuple:
    """(input, cache read, cache write, output dollars, over the tier) of one request: request_cost split by what was billed (the spending
    audit, 2026-10-28). An unknown model raises."""
    price = PRICES.get(model)
    if price is None:
        raise ValueError(f'no price for model {model!r}: add it to run_report.PRICES')
    inp = usage.get('input_tokens') or 0
    read = usage.get('cache_read_input_tokens') or 0
    write = usage.get('cache_creation_input_tokens') or 0
    out = usage.get('output_tokens') or 0
    write_1h = ((usage.get('cache_creation') or {}).get('ephemeral_1h_input_tokens')) or 0
    over = price['tier_tokens'] is not None and inp + read + write > price['tier_tokens']
    base, output = price['high' if over else 'low']
    return (inp * base / 1e6, read * base * price.get('read_x', 0.1) / 1e6,
            ((write - write_1h) * base * 1.25 + write_1h * base * 2) / 1e6, out * output / 1e6, over)


def cost(tags: list[str], max_per_employer: float = MAX_COST_PER_EMPLOYER, root: Path | None = None) -> dict:
    """The owner's second fail case (2026-10-27): token dollars per recorded employer of the runs TAGS (searches not counted). A
    subagent transcript belongs to the runs when one of its commands names a tag (`--tag RUN`, the render steps) or one of the tags'
    sessions (`--session S`). Each request is priced once (its message id), at its own tier. Recorded = answer receipts, as throughput."""
    db = eg.connect()
    try:
        ph = ','.join('?' for _ in tags)
        sessions = {s for (s,) in db.execute(f'SELECT session FROM sessions WHERE run_tag IN ({ph})', tags)}
        first = db.execute(f'SELECT MIN(started_at_ms) FROM sessions WHERE run_tag IN ({ph})', tags).fetchone()[0]
    finally:
        db.close()
    recorded = throughput(tags, 0)['recorded']
    total, over_cost, requests, over_requests, transcripts = 0.0, 0.0, 0, 0, 0
    root = root or sen.CLAUDE_PROJECTS
    markers = [('--tag ' + t).encode() for t in tags] + [s.encode() for s in sessions]
    if first is not None and root.exists():
        cutoff = first / 1000 - 60
        for path in root.rglob('*.jsonl'):
            if 'subagents' not in path.parts or path.stat().st_mtime < cutoff:
                continue
            data = path.read_bytes()
            if not any(m in data for m in markers):
                continue
            entries, mine = [], False
            for line in data.split(b'\n'):
                try:
                    entry = json.loads(line) if line.strip() else None
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                entries.append(entry)
                content = (entry.get('message') or {}).get('content')
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get('type') == 'tool_use':
                        command = str((block.get('input') or {}).get('command', ''))
                        if any(('--tag ' + t) in command for t in tags) or any(s in sessions for s in sen.SESSION_FLAG.findall(command)):
                            mine = True
            if not mine:
                continue
            transcripts += 1
            seen = set()
            for entry in entries:
                message = entry.get('message') or {}
                if entry.get('type') != 'assistant' or not message.get('usage') or message.get('id') in seen:
                    continue
                seen.add(message.get('id'))
                dollars, over = request_cost(message.get('model', ''), message['usage'])
                total += dollars
                requests += 1
                if over:
                    over_cost += dollars
                    over_requests += 1
    per = round(total / recorded, 4) if recorded else None
    return {'tags': tags, 'recorded': recorded, 'transcripts': transcripts, 'requests': requests, 'dollars': round(total, 2),
            'over_tier_requests': over_requests, 'over_tier_dollars': round(over_cost, 2), 'per_recorded': per,
            'max_per_employer': max_per_employer, 'passed': per is not None and per <= max_per_employer}


MAX_WRONG_RATE = 0.001   # the owner, 2026-10-27: "failure rate > 0.1% at the end of the process (after the reviewers)" is a failure
Z_ONE_SIDED_95 = 1.6449


def wilson_upper(wrong: int, n: int, z: float = Z_ONE_SIDED_95) -> float:
    """The one-sided 95% Wilson upper bound of a rate of WRONG in N (1.0 when N is 0)."""
    if n <= 0:
        return 1.0
    p = wrong / n
    centre = p + z * z / (2 * n)
    spread = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return min(1.0, (centre + spread) / (1 + z * z / n))


def quality(max_wrong_rate: float = MAX_WRONG_RATE) -> dict:
    """The owner's third fail case (2026-10-27): the share of released answers found wrong after the reviewers. Released = a release
    receipt (review_receipts kind release). An audit counts when its verdict came after that release (audits.route_released queues every
    released hand answer). A checker hold placed on a released employer after its release is a failure too. It passes only when no such
    hold exists and the one-sided 95% upper bound of wrong / audited is at most MAX_WRONG_RATE: with no wrong verdict that needs about
    2,700 audits, so a small sample is reported as not shown (exit 1), never as a pass."""
    db = eg.connect()
    try:
        released = db.execute("SELECT local_id, key, MIN(recorded_at_ms) FROM review_receipts WHERE kind = 'release' GROUP BY local_id, key").fetchall()
        audits = {(l, k): (v, at) for l, k, v, at in db.execute('SELECT local_id, key, verdict, verdict_at_ms FROM audit_queue WHERE verdict IS NOT NULL')}
        queued = {(l, k) for l, k in db.execute('SELECT local_id, key FROM audit_queue')}
    finally:
        db.close()
    audited = wrong = 0
    released_at = {}
    for local_id, key, at in released:
        released_at[key] = min(at, released_at.get(key, at))
        verdict = audits.get((local_id, key))
        if verdict and verdict[1] is not None and verdict[1] >= at:
            audited += 1
            wrong += verdict[0] == 'wrong'
    holds = 0
    cache = ro(ab.CACHE_DB)
    try:
        if cache.execute("SELECT 1 FROM sqlite_master WHERE name = 'checker_holds'").fetchone():
            for key, held_at in cache.execute('SELECT key, held_at_ms FROM checker_holds'):
                if key in released_at and held_at is not None and held_at >= released_at[key]:
                    holds += 1
    finally:
        cache.close()
    upper = wilson_upper(wrong, audited)
    return {'released': len(released), 'queued_for_audit': sum(1 for l, k, _ in released if (l, k) in queued), 'audited_after_release': audited,
            'wrong': wrong, 'rate': round(wrong / audited, 5) if audited else None, 'upper_95': round(upper, 5), 'holds_after_release': holds,
            'max_wrong_rate': max_wrong_rate, 'passed': holds == 0 and audited > 0 and upper <= max_wrong_rate}


def timing_text(report: dict) -> str:
    lines = [f"timing for tag {report['tag']}: {report['totals']['agents']} agent session(s), {report['totals']['tool_calls']} tool call(s), "
             f"{report['totals']['employers']} employer(s)"
             + (f", {report['totals']['calls_per_employer']} tool call(s) per employer" if report['totals']['calls_per_employer'] is not None else '')]
    for e in report['employers']:
        lines.append(f"  employer {e['employer']}: {e['tool_calls']} tool call(s) by {e['sessions']} agent(s); "
                     f"{e['minutes'] if e['minutes'] is not None else '-'} min wall clock, {e['agent_minutes']} agent-min")
    for a in report['agents']:
        lines.append(f"  agent {a['who']} ({a['phase']}, {a['employer'] or '-'}): {a['tool_calls']} tool call(s), "
                     f"{a['minutes'] if a['minutes'] is not None else '-'} min")
    return '\n'.join(lines)


def search_cost(keys: list[str]) -> float:
    if not keys or not sen.SEARCHES_DB.exists():
        return 0.0
    db = ro(sen.SEARCHES_DB)
    try:
        sp = ','.join('?' for _ in keys)
        return float(db.execute(f'SELECT COALESCE(SUM(s.cost), 0) FROM employer_searches e JOIN searches s ON s.cache_key = e.cache_key '
                                f'WHERE e.employer IN ({sp})', keys).fetchone()[0] or 0.0)
    finally:
        db.close()


def writers_held(cache, who_list, since_ms) -> dict:
    """{writer: answers held} for the hand answers these readers wrote since SINCE (the held queue as the review table has it)."""
    ph = ','.join('?' for _ in who_list)
    rows = cache.execute(f"SELECT j.model, COUNT(*) FROM ai_batch_review r JOIN ai_batch_jobs j ON j.local_id = r.local_id "
                         f"WHERE r.status = 'held' AND r.held_at_ms >= ? AND j.model IN ({','.join('?' for _ in who_list)}) "
                         "GROUP BY j.model", (since_ms, *[f'claude-hand:{w}' for w in who_list])).fetchall()
    return {model.split(':', 1)[-1]: count for model, count in rows}


def listed(items, limit: int = 25) -> str:
    """The first LIMIT items, then the count of the rest (the --json view has them all)."""
    if not items:
        return '-'
    shown = ', '.join(items[:limit])
    return shown if len(items) <= limit else f'{shown} ... (+{len(items) - limit} more; --json lists all)'


def text(report: dict) -> str:
    lines = [f"run report for {', '.join(report['readers']) or '(no readers)'}" + (f" (tag {report['tag']})" if report['tag'] else '')
             + (f" since {report['since_ms']} ms" if report['since_ms'] else '')]
    lines.append(f"keys claimed ({len(report['claimed'])}): {listed(report['claimed'])}")
    lines.append('claim outcomes: ' + (', '.join(f'{k} {v}' for k, v in sorted(report['claim_outcomes'].items())) or '-'))
    a = report['adds']
    lines.append(f"adds: {a.get('held', 0)} added held, {a.get('published', 0)} added published, {a.get('refused', 0)} refused "
                 f"({report['claim_check_refusals_adds']} by the claim checks)")
    refusals = report['add_refusals_by_check']
    lines.append('add refusals by check: ' + (', '.join(f'{k} {v}' for k, v in sorted(refusals.items())) or '-'))
    lines.append(f"receipts present: {report['receipts']['answers']} answer(s), {report['receipts']['reviews']} review(s)")
    s = report['searches']
    lines.append(f"searches: {s['queries_under_sessions']} quer(ies) under their sessions; the claimed employers' searches cost ${s['cost_of_claimed_employers']:,.2f}")
    h = report['holds_placed']
    lines.append(f"holds placed: {h['count']} ({h['open']} open){': ' + ', '.join(h['keys']) if h['keys'] else ''}")
    au = report['audits']
    lines.append(f"audits routed to these writers: {au['routed_to_writers']}; verdicts by these checkers: {au['verdicts_by_checkers']}")
    lines.append(f"releases by these reviewers: {report['releases']}")
    lines.append(f"claims still open ({len(report['claims_open'])}): {listed(report['claims_open'])}")
    lines.append(f"keys claimed with no outcome ({len(report['keys_with_no_outcome'])}): {listed(report['keys_with_no_outcome'])}")
    return '\n'.join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--who-prefix', default='', help='comma-separated name prefixes, e.g. hk-9,hk-10')
    parser.add_argument('--session-tag', default='', help='the run tag given to evidence sessions (session start --tag)')
    parser.add_argument('--since', type=int, default=0, help='epoch milliseconds')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--timing', action='store_true', help='2.1.0-prep: tool calls and minutes per agent and per employer of --session-tag')
    parser.add_argument('--throughput', default='', help='comma-separated run tags measured together: recorded employers an hour (fails below --min-per-hour)')
    parser.add_argument('--min-per-hour', type=float, default=MIN_PER_HOUR, help='the fail line (the owner, 2026-10-27: 90)')
    parser.add_argument('--cost', default='', help='comma-separated run tags: token dollars per recorded employer (fails above --max-per-employer)')
    parser.add_argument('--max-per-employer', type=float, default=MAX_COST_PER_EMPLOYER, help='the fail line (the owner, 2026-10-28: 0.45; was 0.20)')
    parser.add_argument('--quality', action='store_true', help='the share of released answers found wrong after review (fails above --max-wrong-rate)')
    parser.add_argument('--max-wrong-rate', type=float, default=MAX_WRONG_RATE, help='the fail line (the owner, 2026-10-27: 0.001)')
    args = parser.parse_args(argv)
    if args.quality:
        result = quality(args.max_wrong_rate)
        if args.json:
            print(json.dumps(result, indent=1))
        else:
            verdict = 'PASS' if result['passed'] else ('FAIL' if (result['holds_after_release'] or (result['rate'] or 0) > args.max_wrong_rate)
                                                         else 'NOT SHOWN (too few audits to show the rate is under the line)')
            print(f"quality: {result['released']} released, {result['queued_for_audit']} queued for audit, {result['audited_after_release']} "
                  f"audited after release, {result['wrong']} wrong (rate {result['rate'] if result['rate'] is not None else '-'}, 95% upper bound "
                  f"{result['upper_95']}); {result['holds_after_release']} checker hold(s) after release; {verdict} "
                  f"(the line: {args.max_wrong_rate:.3%})")
        return 0 if result['passed'] else 1
    if args.cost.strip():
        tags = [t.strip() for t in args.cost.split(',') if t.strip()]
        result = cost(tags, args.max_per_employer)
        if args.json:
            print(json.dumps(result, indent=1))
        else:
            print(f"cost {','.join(tags)}: ${result['dollars']} over {result['requests']} request(s) in {result['transcripts']} transcript(s); "
                  f"{result['recorded']} recorded = ${result['per_recorded'] if result['per_recorded'] is not None else '-'} an employer "
                  f"(over the 100K tier: {result['over_tier_requests']} request(s), ${result['over_tier_dollars']}); "
                  f"{'PASS' if result['passed'] else 'FAIL'} (the line: ${result['max_per_employer']:.2f})")
        return 0 if result['passed'] else 1
    if args.throughput.strip():
        tags = [t.strip() for t in args.throughput.split(',') if t.strip()]
        result = throughput(tags, args.min_per_hour)
        if args.json:
            print(json.dumps(result, indent=1))
        else:
            print(f"throughput {','.join(tags)}: {result['recorded']} recorded in {result['hours'] if result['hours'] is not None else '-'} h = "
                  f"{result['per_hour'] if result['per_hour'] is not None else '-'} an hour; "
                  f"{'PASS' if result['passed'] else 'FAIL'} (the line: {result['min_per_hour']:g} an hour)")
        return 0 if result['passed'] else 1
    prefixes = [p.strip().lower() for p in args.who_prefix.split(',') if p.strip()]
    if not prefixes and not args.session_tag:
        raise SystemExit('give --who-prefix or --session-tag (a run report needs its readers)')
    if args.timing and not args.session_tag.strip():
        raise SystemExit('--timing needs --session-tag (the run tag of the sessions to time)')
    if args.timing and not prefixes:
        report = {'readers': [], 'since_ms': 0, 'tag': args.session_tag.strip()}
    else:
        report = build(prefixes, args.since, args.session_tag.strip())
    if args.timing:
        report['timing'] = timing(args.session_tag.strip())
    if args.json:
        print(json.dumps(report, indent=1, ensure_ascii=False))
    elif args.timing and not prefixes:
        print(timing_text(report['timing']))
    else:
        print(text(report) + ('\n' + timing_text(report['timing']) if args.timing else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
