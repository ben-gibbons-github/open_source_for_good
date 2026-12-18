"""The evidence gateway (the owner, 2026-10-26, "per-item codes"): the only way scoring and reviewing agents read evidence and
record answers, so that every item an answer cites was opened whole first. Spot checks found about 40% of answers had claims
their cited items don't state, because agents cited items they never opened whole.

    python3 python/evidence_gateway.py session start --who NAME --role worker|reviewer|checker|coordinator [--dry-run] [--search-budget N]
                                                                         # prints a new session id (keep it for the answer)

Roles (2026-10-26, the owner's approval; guardrails.md "Roles, budgets and templates"): every session has one role, and
`authorise` enforces it for each command that takes --session. A worker adds and searches (within its budget); a reviewer
releases, fixes, reasks, discards and clears holds (never an answer its own NAME wrote); a checker holds and reopens; the
coordinator does everything. Worker, reviewer and checker sessions start from a prompt template (python/agent_prompt.py render),
whose sha256 is kept with the session and checked again at each command. Without --session, only a coordinator's shell that
carries this hour's token (JSFG_COORDINATOR_TOKEN, from `coordinator token`) is let through (commands that have no receipts to
prove). Coordinator actions are logged with their --why (coordinator_auth.py; guardrails.md, "Coordinator authentication").
    python3 python/evidence_gateway.py coordinator init          # once: the coordinator key (~/.config/jsfg/coordinator.key)
    python3 python/evidence_gateway.py coordinator token          # this hour's token, for JSFG_COORDINATOR_TOKEN
    python3 python/evidence_gateway.py view KEY --session S [--local-id ID] [--chars N]   # every item WHOLE, each with a code
    python3 python/evidence_gateway.py items KEY 3,14 --session S [--local-id ID]         # the named items whole, with codes
    python3 python/evidence_gateway.py update KEY --session S            # an update task (hand_score update), items coded
    python3 python/evidence_gateway.py receipts KEY FILE --session S [--update]   # the `receipts:` line for FILE's cited items
    python3 python/evidence_gateway.py check KEY FILE --session S --who NAME [--update]   # dry: what `add` would check

How a code works: code = the first 6 base32 characters of HMAC-SHA256(secret, "S|KEY|N|sha") where sha is the SHA-256 of the
item's text. The secret is 32 random bytes in ~/.config/jsfg/gateway.key (mode 0600), made on first use, never printed and never
in the repository. Every printed item is logged (session, who, key, item, text hash, code, time) in
server/cache/evidence_receipts.sqlite (git-ignored). A code verifies only for the session and key it was printed in.

A preview (`view --chars N`) prints no codes and logs nothing: a preview never proves an item was read. Agents run as the same OS
user as this tool, so file permissions don't stop a direct read; the codes are the enforcement (guardrails.md, Evidence receipts).

Environment (tests and dry runs only): JSFG_GATEWAY_KEY and JSFG_RECEIPTS_DB point at other files.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import contextlib
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

ALPHABET = 'abcdefghijklmnopqrstuvwxyz234567'   # RFC 4648 base32, lower case
CODE_CHARS = 6
SESSION_RE = re.compile(r'^[A-Za-z0-9_-]{8,64}$')
WHO_RE = re.compile(r'^[A-Za-z0-9_-]{2,32}$')
RECEIPT_PAIR = re.compile(r'\b(\d+):([a-z2-7]{6})\b')
CITE = re.compile(r'@(\d+)|\[(\d+)\]')
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (session TEXT PRIMARY KEY, who TEXT NOT NULL, started_at_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS printed_items (session TEXT NOT NULL, who TEXT NOT NULL, key TEXT NOT NULL, item INTEGER NOT NULL,
  text_sha TEXT NOT NULL, code TEXT NOT NULL, printed_at_ms INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS printed_items_by_session ON printed_items (session, key, item);
CREATE TABLE IF NOT EXISTS whole_prints (session TEXT NOT NULL, key TEXT NOT NULL, item INTEGER NOT NULL, text_sha TEXT NOT NULL,
  PRIMARY KEY (session, key, item, text_sha));
CREATE TABLE IF NOT EXISTS pages_printed (session TEXT NOT NULL, path TEXT NOT NULL, page INTEGER NOT NULL, text_sha TEXT NOT NULL,
  PRIMARY KEY (session, path, page, text_sha));
CREATE TABLE IF NOT EXISTS answer_receipts (local_id TEXT NOT NULL, key TEXT NOT NULL, session TEXT NOT NULL, who TEXT NOT NULL,
  cited TEXT NOT NULL, codes TEXT NOT NULL, recorded_at_ms INTEGER NOT NULL, PRIMARY KEY (local_id, key));
CREATE TABLE IF NOT EXISTS review_receipts (local_id TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL, session TEXT NOT NULL,
  who TEXT NOT NULL, required TEXT NOT NULL, codes TEXT NOT NULL, recorded_at_ms INTEGER NOT NULL, PRIMARY KEY (local_id, key, kind));
CREATE TABLE IF NOT EXISTS session_searches (session TEXT NOT NULL, key TEXT NOT NULL, queries INTEGER NOT NULL, at_ms INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS session_searches_by_session ON session_searches (session);
-- 2026-10-27 (the owner: "I really like all of your ideas"): the refusals of every gated command (each check that refused it), every
-- add attempt (recorded or refused, with the checks that refused it), the random audits of recorded hand answers, and the suspensions.
CREATE TABLE IF NOT EXISTS refusals (at_ms INTEGER NOT NULL, session TEXT, who TEXT, command TEXT NOT NULL, key TEXT, local_id TEXT,
  check_name TEXT NOT NULL, message TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS refusals_by_at ON refusals (at_ms);
CREATE TABLE IF NOT EXISTS add_log (at_ms INTEGER NOT NULL, session TEXT, who TEXT NOT NULL, key TEXT NOT NULL, local_id TEXT,
  outcome TEXT NOT NULL, checks TEXT NOT NULL DEFAULT '[]', dry INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS add_log_by_who ON add_log (who, at_ms);
CREATE TABLE IF NOT EXISTS audit_queue (local_id TEXT NOT NULL, key TEXT NOT NULL, writer TEXT, cited TEXT NOT NULL,
  routed_at_ms INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open', verdict TEXT, checker TEXT, session TEXT, claimed_at_ms INTEGER,
  verdict_at_ms INTEGER, note TEXT, PRIMARY KEY (local_id, key));
CREATE INDEX IF NOT EXISTS audit_queue_open ON audit_queue (status, routed_at_ms);
CREATE TABLE IF NOT EXISTS agent_suspensions (id INTEGER PRIMARY KEY AUTOINCREMENT, who TEXT NOT NULL, role TEXT NOT NULL, reason TEXT NOT NULL,
  since_ms INTEGER NOT NULL, cleared_at_ms INTEGER, cleared_by TEXT, clear_note TEXT);
CREATE INDEX IF NOT EXISTS agent_suspensions_open ON agent_suspensions (who) WHERE cleared_at_ms IS NULL;
-- 2026-10-27 (item 1): every coordinator action (who, command, args, the --why that says why, time). A row with no why is an alert.
CREATE TABLE IF NOT EXISTS coordinator_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at_ms INTEGER NOT NULL, command TEXT NOT NULL,
  args TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', session TEXT);
CREATE INDEX IF NOT EXISTS coordinator_log_by_at ON coordinator_log (at_ms);
-- 2026-10-27 (safeguards O1, O3): the render log of every manual prompt (manual.py render: the session, phase, manual version and the
-- sha256 of the exact printed text), the per-agent records the hook writes (agent_pretool hook: agent_id, type, transcript), and every
-- file request of a subagent (files.py: granted or refused).
CREATE TABLE IF NOT EXISTS prompt_renders (session TEXT PRIMARY KEY, who TEXT NOT NULL, phase TEXT NOT NULL, manual_version TEXT NOT NULL,
  text_sha TEXT NOT NULL, subject TEXT, at_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS agent_runs (agent_id TEXT PRIMARY KEY, agent_type TEXT, role TEXT, transcript_path TEXT, claude_session TEXT,
  session TEXT, first_at_ms INTEGER NOT NULL, last_at_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS file_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, at_ms INTEGER NOT NULL, session TEXT, who TEXT, role TEXT,
  op TEXT NOT NULL, path TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS file_requests_by_session ON file_requests (session, at_ms);
-- 2026-10-27 (manual 1.3.0, the bootstrap): the full text a manual session was rendered with (its seal included), kept whole, and
-- its bootstrap line (the one line an agent is handed). `manual.py show` prints the full text and logs each show (prompt_shows); a
-- gated command of a bootstrap session is refused until its session was shown.
CREATE TABLE IF NOT EXISTS prompt_texts (session TEXT PRIMARY KEY, bootstrap TEXT NOT NULL, full_text TEXT NOT NULL, at_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS prompt_shows (id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, at_ms INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS prompt_shows_by_session ON prompt_shows (session);
-- 2026-10-27 (9.127.3): every notme or other_party marking of a serious-matter item that `add` accepted (the reviewer's list).
CREATE TABLE IF NOT EXISTS notme_markings (local_id TEXT NOT NULL, key TEXT NOT NULL, n INTEGER NOT NULL, who TEXT, session TEXT,
  line TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY (local_id, key, n));
-- 2026-10-27 (manual 1.6.0, the verify phase): who verified a full re-record draft before it was recorded (the verifier's NAME is the
-- session's NAME; the writer is the answer's writer in answer_receipts).
CREATE TABLE IF NOT EXISTS answer_verifiers (local_id TEXT NOT NULL, key TEXT NOT NULL, writer TEXT NOT NULL, verified_by TEXT NOT NULL,
  session TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY (local_id, key));
-- 2026-10-27 (safeguards J): every write of a run with its run tag (run_log.py): claims, adds (held, published or refused), holds,
-- clears, audit verdicts, releases, fixes, discards, reopens and reasks. rollback.py plans and undoes one run from these rows.
CREATE TABLE IF NOT EXISTS run_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, at_ms INTEGER NOT NULL, run_tag TEXT, session TEXT,
  who TEXT, action TEXT NOT NULL, key TEXT, local_id TEXT, ref TEXT, outcome TEXT, undone_at_ms INTEGER, undo_note TEXT);
CREATE INDEX IF NOT EXISTS run_actions_by_tag ON run_actions (run_tag, id);
CREATE INDEX IF NOT EXISTS run_actions_by_at ON run_actions (at_ms);
-- 2026-10-27 (manual 1.7.0): the section checks and verify rounds of each render, kept beside the render log (prompt_renders keeps its
-- own columns): the section, round, final flag, the draft's writer and the run tag. `add` reads these for a final verify.
CREATE TABLE IF NOT EXISTS render_rounds (session TEXT PRIMARY KEY, who TEXT NOT NULL, phase TEXT NOT NULL, subject TEXT, writer TEXT,
  section TEXT, review_round INTEGER, final INTEGER NOT NULL DEFAULT 0, run_tag TEXT, at_ms INTEGER NOT NULL);
-- 2026-10-27 (manual 1.9.0, the round-2 skip): a section whose round-2 check was not run, because round 1 found nothing in it and the
-- round-1 verify changed no line in it (section_changes.py). Written when round 2 is rendered; `add` of the final verify accepts it and
-- sets accepted_session (the log of the skip).
CREATE TABLE IF NOT EXISTS section_skips (key TEXT NOT NULL, writer TEXT NOT NULL, run_tag TEXT NOT NULL, section TEXT NOT NULL,
  verifier TEXT NOT NULL, reason TEXT NOT NULL, at_ms INTEGER NOT NULL, accepted_session TEXT, accepted_at_ms INTEGER,
  PRIMARY KEY (key, writer, run_tag, section));
"""
# 2026-10-26: the role columns of `sessions` (added to a table made before roles existed; a session without a role is refused).
ROLE_COLUMNS = (('role', 'TEXT'), ('dry_run', 'INTEGER NOT NULL DEFAULT 0'), ('search_budget', 'INTEGER'),
                ('template', 'TEXT'), ('template_sha', 'TEXT'), ('run_tag', 'TEXT'),
                # 2026-10-27 (O1, O2): a manual session carries its phase, the manual version and fingerprint it was rendered from, its
                # subject (the employer key, or the vibe sheet's tag) and whether its seal (the first gated command) was verified.
                ('phase', 'TEXT'), ('manual_version', 'TEXT'), ('manual_sha', 'TEXT'), ('subject', 'TEXT'),
                ('sealed', 'INTEGER NOT NULL DEFAULT 0'),
                # 2026-10-27 (manual 1.7.0, the section checks): a section_check session names its section, its review round and its
                # draft's writer; a verify session names its round and whether it is the final round (its add records the draft).
                ('section', 'TEXT'), ('review_round', 'INTEGER'), ('final', 'INTEGER NOT NULL DEFAULT 0'), ('writer', 'TEXT'),
                # 2.0.0 (manual 2.0.0, the large drafts): a considered check of a draft with more than 30 serious items is one chunk check
                # per 30 items; its session names its chunk (1-based) and the chunk count.
                ('chunk', 'INTEGER'), ('chunks', 'INTEGER'))
ROLES = ('worker', 'reviewer', 'checker', 'coordinator', 'vibe')
# 2026-10-27 (safeguards F1, O2): the phases of the shared manual (agent/manual/, manual.py). A phase names its role and the gated
# commands it may run. A manual session is refused for any command its phase does not list, and its first gated command must carry
# the seal line its prompt printed (`--seal`, see seal_for). The vibe reader's phase runs no gated command: it files through vibe_db.
PHASE_ACTIONS = {
    'full_rerecord': ('worker', ('add', 'search', 'prepare')),   # 1.6.0: its add is --dry-run only (_check_phase)
    'verify': ('worker', ('add',)),   # 1.6.0: an independent check of a full_rerecord draft; the only phase whose add records it
    'second_worker': ('worker', ('add', 'search', 'prepare')),
    'update': ('worker', ('add', 'search', 'prepare')),
    'review_full': ('reviewer', ('release', 'fix', 'reask', 'discard')),
    'review_changed_lines': ('reviewer', ('release', 'fix')),
    'hold_clear': ('reviewer', ('clear',)),
    'spot_check': ('checker', ('hold', 'reopen')),
    'large_check': ('checker', ('hold', 'reopen')),
    'audit': ('checker', ('audit',)),
    'vibe_read': ('vibe', ()),
    # 2026-10-27 (manual 1.7.0): one focused checker of one section of a draft; it writes its findings file and gives no verdict
    'section_check': ('checker', ()),
    # 2026-10-27 (manual 2.4.0, item notes): a shard reader of a large employer's pack writes one note per item of its shard. It runs no
    # gated command: its commands are show, seal, notes-check (manual.py), files.py read|write and items (evidence_gateway.py).
    'item_notes': ('worker', ()),
    # 2.5.0 (manual 2.5.0, section writers): one writer of one section of a large employer's draft. Its add is --dry-run only (_check_phase);
    # the writer's partial is merged into the draft by manual.py render-next --step round1, which records no session of its own.
    'section_draft': ('worker', ('add', 'search')),   # 2026-10-27 (rr-lane7): a section writer makes its third of the searches
}
SEALED_ACTIONS = ('add', 'release', 'fix', 'reask', 'discard', 'reopen', 'hold', 'clear', 'audit')
REQUEST_SEAL = None   # set by a command's --seal (set_request_seal); one process is one command
# The commands each role may run (the owner's roles, 2026-10-26). `search` and `prepare` are paid: the budget decides how many.
ROLE_ACTIONS = {
    'vibe': (),   # the blind vibe reader runs no gated command (its phase: vibe_read)
    'worker': ('add', 'search', 'prepare'),
    'reviewer': ('release', 'fix', 'reask', 'discard', 'clear', 'search', 'prepare'),
    'checker': ('hold', 'reopen', 'audit', 'search', 'prepare'),
    'coordinator': None,   # everything
}
DEFAULT_BUDGET = {'worker': 15, 'reviewer': 0, 'checker': 0, 'coordinator': None, 'vibe': 0}   # None: no limit
ROLE_RULE = {
    'worker': 'a worker may add a hand answer, and search or prepare within its budget; it never releases, fixes, discards, reopens or clears a hold',
    'reviewer': 'a reviewer releases, fixes, reasks, discards or clears a hold, never an answer its own NAME wrote, and never adds',
    'checker': 'a checker places holds and reopens, and gives the verdict of an audit it is given (audits.py); it never releases, never adds, never clears',
    'coordinator': 'the coordinator does everything',
    'vibe': 'a blind vibe reader reads its sheet and files its own grades (vibe_db add); it runs no gated command',
}
TEMPLATE_ROLE = {'worker_full': 'worker', 'worker_update': 'worker', 'reviewer': 'reviewer', 'checker': 'checker'}
WRITER_ACTIONS = ('release', 'fix', 'reask', 'discard')   # a reviewer may not act on an answer its own NAME wrote
# 2026-10-27 (the owner's safeguards): the stop flag (stop_flag.py, sentinel.py) refuses these whatever the session; a suspended NAME
# (suspensions.py) may not add or release; the refusal kinds below are authorisation refusals (the sentinel counts them as permission
# refusals); the claim checks are the hand_claim_checks refusals (a worker suspended for 3 of its last 5 adds refused by them).
STOP_ACTIONS = ('add', 'release', 'fix', 'reask', 'hold')
SUSPENDED_ACTIONS = ('add', 'release', 'fix', 'reask')
CLAIM_CHECKS = ('figure', 'quote', 'staff', 'copy', 'cite')
AUTHORISATION_KINDS = ('role', 'template', 'writer', 'suspension', 'dry_run', 'seal')
import stop_flag  # noqa: E402  (python/stop_flag.py: the agents' stop flag)
import coordinator_auth  # noqa: E402  (python/coordinator_auth.py: the coordinator's key, token and log, 2026-10-27)
import sqlite_retry  # noqa: E402  (python/sqlite_retry.py: the writers' lock wait, 2026-10-27 item 10)
RULES_DOC = 'guardrails.md, "Roles, budgets and templates"'



def now_ms() -> int:
    return int(time.time() * 1000)


def key_path() -> Path:
    return Path(os.environ.get('JSFG_GATEWAY_KEY') or Path.home() / '.config' / 'jsfg' / 'gateway.key')


def db_path() -> Path:
    return Path(os.environ.get('JSFG_RECEIPTS_DB') or ROOT / 'server' / 'cache' / 'evidence_receipts.sqlite')


def load_secret(create: bool = False) -> bytes:
    """The gateway secret. Created (32 random bytes, mode 0600) only when `create`; never printed."""
    path = key_path()
    if not path.exists():
        if not create:
            raise SystemExit('no gateway key yet: start a session first (evidence_gateway.py session start --who NAME)')
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return load_secret(False)
        with os.fdopen(fd, 'wb') as f:
            f.write(secrets.token_bytes(32))
        os.chmod(path, 0o600)
    data = path.read_bytes()
    if len(data) != 32:
        raise SystemExit('the gateway key file is not 32 bytes: it was changed; the receipts made with it no longer verify')
    return data


def item_text(item: dict) -> str:
    return ' '.join(f"{item.get('domain', '')} {item.get('date', '')} {item.get('text', '')}".split())


def item_sha(item: dict) -> str:
    return hashlib.sha256(item_text(item).encode('utf-8')).hexdigest()


def code_for(secret: bytes, session: str, key: str, n: int, sha: str) -> str:
    """The receipt code of item N printed in SESSION for KEY with text hash SHA: the first six base32 characters of the MAC
    (the first 30 bits). The server's TypeScript twin (EvidenceReceipts.ts) must agree; the golden test checks it."""
    mac = hmac.new(secret, f'{session}|{key}|{n}|{sha}'.encode('utf-8'), hashlib.sha256).digest()
    bits = int.from_bytes(mac[:4], 'big') >> 2
    return ''.join(ALPHABET[(bits >> (5 * (5 - i))) & 31] for i in range(CODE_CHARS))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_retry.connect(path)   # 2026-10-27 (item 10): the writers' connection waits out a lock (retry on write)
    # 2026-10-26: the first version keyed the receipts by local_id alone, and a local id is shared by many employers (hand-DATE-WHO),
    # so one employer's receipts overwrote another's. A table with that key is dropped (its rows are rebuilt by `rebuild`, from the
    # tracked answers, the release notes and the log).
    for table, want in (('answer_receipts', {'local_id', 'key'}), ('review_receipts', {'local_id', 'key', 'kind'})):
        pk = {row[1] for row in db.execute(f'PRAGMA table_info({table})') if row[5]}
        if pk and pk != want:
            db.execute(f'DROP TABLE {table}')
            db.commit()
    db.executescript(SCHEMA)
    have = {row[1] for row in db.execute('PRAGMA table_info(sessions)')}
    for name, kind in ROLE_COLUMNS:
        if name not in have:
            db.execute(f'ALTER TABLE sessions ADD COLUMN {name} {kind}')
    # 1.7.1 (the pilot's suspensions): an add log row says whether its add was a dry run. A dry run is never a refused add and never counts
    # toward a suspension (suspensions.evaluate_claim_refusals reads dry = 0 only).
    have_log = {row[1] for row in db.execute('PRAGMA table_info(add_log)')}
    if 'dry' not in have_log:
        db.execute('ALTER TABLE add_log ADD COLUMN dry INTEGER NOT NULL DEFAULT 0')
    # 2.0.0: a chunked considered check's render row names its chunk and the chunk count (render_rounds keeps the render log's section).
    have_rounds = {row[1] for row in db.execute('PRAGMA table_info(render_rounds)')}
    for column in ('chunk', 'chunks'):
        if column not in have_rounds:
            db.execute(f'ALTER TABLE render_rounds ADD COLUMN {column} INTEGER')
    # 2026-10-31: existing_line (sessions, 103,000 rows) and the section-check lookups (render_rounds, 55,000 rows) scanned the whole table on
    # every call, dozens of times in one `manual.py begin` (11 ms and 19 ms each)
    db.execute('CREATE INDEX IF NOT EXISTS sessions_by_subject ON sessions (subject, phase, who, run_tag)')
    db.execute('CREATE INDEX IF NOT EXISTS render_rounds_by_subject ON render_rounds (subject, phase, writer, review_round, section)')
    db.commit()
    return db


def session_who(db: sqlite3.Connection, session: str) -> str:
    if not SESSION_RE.match(session or ''):
        raise SystemExit(f'{session!r} is not a session id (evidence_gateway.py session start --who NAME)')
    row = db.execute('SELECT who FROM sessions WHERE session = ?', (session,)).fetchone()
    if row is None:
        raise SystemExit(f'{session}: no such session (evidence_gateway.py session start --who NAME)')
    return row[0]


def template_path(name: str) -> Path:
    return ROOT / 'agent' / 'prompts' / f'{name}.md'


def template_sha(name: str) -> str:
    """sha256 of the current prompt template file (agent/prompts/NAME.md); refused when it is missing."""
    try:
        return hashlib.sha256(template_path(name).read_bytes()).hexdigest()
    except OSError:
        raise SystemExit(f'no prompt template {name} ({template_path(name)}): the templates are in agent/prompts/')


MANUAL_DIR = ROOT / 'agent' / 'manual'


def manual_version() -> str:
    """The shared manual's version (agent/manual/VERSION, MAJOR.MINOR.PATCH)."""
    try:
        return (MANUAL_DIR / 'VERSION').read_text().strip()
    except OSError:
        raise SystemExit(f'no manual version file ({MANUAL_DIR / "VERSION"}): the shared manual is in agent/manual/')


def manual_sha(phase: str) -> str:
    """sha256 of the manual as one phase's prompt is built from it: VERSION, shared.md and the phase's own file. A manual session
    is refused for any command once any of the three changes (the session was started from the old text)."""
    try:
        parts = [(MANUAL_DIR / name).read_bytes() for name in ('VERSION', 'shared.md', f'{phase}.md')]
    except OSError:
        raise SystemExit(f'the manual for phase {phase} is missing ({MANUAL_DIR / (phase + ".md")}): agent/manual/ holds it')
    digest = hashlib.sha256()
    for part in parts:
        digest.update(len(part).to_bytes(8, 'big') + part)
    return digest.hexdigest()


def set_request_seal(seal: str | None) -> None:
    """The --seal of this command (a gated CLI calls it before it acts); tests set it directly."""
    global REQUEST_SEAL
    REQUEST_SEAL = (seal or '').strip() or None


def seal_for(session: str, phase: str, version: str) -> str:
    """The seal line of a manual prompt: an HMAC of the gateway secret over the session, phase and manual version (32 hex characters).
    The prompt prints it; the session's first gated command must pass it back with --seal (guardrails.md, "Shared manual and seals")."""
    return hmac.new(load_secret(), f'SEAL|{session}|{phase}|{version}'.encode(), hashlib.sha256).hexdigest()[:32]


def verify_seal(session: str, seal: str | None) -> bool:
    """True when SEAL is the seal of manual session SESSION (its phase and version as started). Refuses a session with no phase."""
    db = connect()
    try:
        row = db.execute('SELECT phase, manual_version FROM sessions WHERE session = ?', (session,)).fetchone()
    finally:
        db.close()
    if not row or not row[0]:
        raise SystemExit(f'{session} is not a manual session (manual.py render starts one)')
    return bool(seal) and hmac.compare_digest(seal, seal_for(session, row[0], row[1]))


def record_render(session: str, who: str, phase: str, version: str, text_sha: str, subject: str | None, section: str | None = None,
                  review_round: int | None = None, final: bool = False, writer: str | None = None, chunk: int | None = None,
                  chunks: int | None = None) -> None:
    """The render log: the sha256 of the exact text a manual session printed (manual.py render). The sentinel compares the transcript
    of each subagent with it (O3, the prompt_transcripts check). 1.7.0: a section check or verify render also logs its section, round,
    final flag and draft writer, so `add` can see which section checks ran for a key and round."""
    db = connect()
    with db:
        db.execute('INSERT INTO prompt_renders (session, who, phase, manual_version, text_sha, subject, at_ms) VALUES (?, ?, ?, ?, ?, ?, ?)',
                   (session, who, phase, version, text_sha, subject, now_ms()))
        if phase in ('section_check', 'verify'):
            tag = db.execute('SELECT run_tag FROM sessions WHERE session = ?', (session,)).fetchone()
            db.execute('INSERT OR REPLACE INTO render_rounds (session, who, phase, subject, writer, section, review_round, final, run_tag, at_ms, '
                       'chunk, chunks) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                       (session, who, phase, subject, writer, section, review_round, int(bool(final)), tag[0] if tag else None, now_ms(),
                        chunk, chunks))
    db.close()


def record_prompt(session: str, bootstrap: str, full_text: str) -> None:
    """The full text a manual session was rendered with, and the bootstrap line its agent is handed (manual.py render, 1.3.0)."""
    db = connect()
    with db:
        db.execute('INSERT INTO prompt_texts (session, bootstrap, full_text, at_ms) VALUES (?, ?, ?, ?)',
                   (session, bootstrap, full_text, now_ms()))
    db.close()


def prompt_text(db: sqlite3.Connection, session: str):
    """(bootstrap, full_text) of a bootstrap manual session, or None (a session rendered before 1.3.0 has no text kept)."""
    return db.execute('SELECT bootstrap, full_text FROM prompt_texts WHERE session = ?', (session,)).fetchone()


def shown(db: sqlite3.Connection, session: str) -> bool:
    return db.execute('SELECT 1 FROM prompt_shows WHERE session = ? LIMIT 1', (session,)).fetchone() is not None


def log_show(session: str) -> None:
    db = connect()
    with db:
        db.execute('INSERT INTO prompt_shows (session, at_ms) VALUES (?, ?)', (session, now_ms()))
    db.close()


def record_markings(local_id: str, key: str, who: str, session: str | None, lines) -> None:
    """The accepted notme / other_party markings of a serious-matter item of one answer (9.127.3): the reviewer's list."""
    db = connect()
    with db:
        for line in lines:
            m = re.match(r'notme marking: \[(\d+)\]', line)
            if m:
                db.execute('INSERT OR REPLACE INTO notme_markings (local_id, key, n, who, session, line, at_ms) VALUES (?, ?, ?, ?, ?, ?, ?)',
                           (local_id, key, int(m.group(1)), who, session, line, now_ms()))
    db.close()


def marking_lines(local_id: str, key: str) -> list[str]:
    """The accepted markings the review report lists for one answer."""
    db = connect()
    try:
        return [row[0] for row in db.execute('SELECT line FROM notme_markings WHERE local_id = ? AND key = ? ORDER BY n', (local_id, key))]
    finally:
        db.close()


def session_start(who: str, role: str | None = None, dry_run: bool = False, search_budget: int | None = None,
                  template: str | None = None, tag: str | None = None, why: str = '', phase: str | None = None,
                  subject: str | None = None, section: str | None = None, review_round: int | None = None, final: bool = False,
                  writer: str | None = None, chunk: int | None = None, chunks: int | None = None) -> str:
    """A new session for WHO in ROLE (2026-10-26). search_budget None takes the role's default (DEFAULT_BUDGET); a template
    name (agent/prompts) is recorded with its current sha256 and must belong to the role. Use agent_prompt.py render for a
    subagent: it starts the session and prints the prompt the session was started from. A coordinator session needs this hour's
    token, and its start is logged with WHY (coordinator_auth.py)."""
    if not WHO_RE.match(who or ''):
        raise SystemExit('--who needs a reader name of 2 to 32 letters, digits, _ or -')
    if role not in ROLES:
        raise SystemExit(f'--role is required: one of {", ".join(ROLES)} (the role decides what the session may do; {RULES_DOC})')
    if template and TEMPLATE_ROLE.get(template) != role:
        raise SystemExit(f'template {template} is not a {role} template (agent_prompt.py list)')
    if phase and PHASE_ACTIONS.get(phase, (None,))[0] != role:
        raise SystemExit(f'phase {phase!r} is not a {role} phase (manual.py list)')
    if phase and template:
        raise SystemExit('a session is started from a manual phase or a template, not both')
    if phase == 'section_check' and (section not in SECTIONS or review_round not in (1, 2)):
        raise SystemExit('a section_check session needs --section (audit, impact, qol, counts or considered) and --round 1 or 2 (manual 1.7.0)')
    if role == 'coordinator':
        coordinator_auth.require('session start --role coordinator')
    sha = template_sha(template) if template else None
    phase_sha = manual_sha(phase) if phase else None
    phase_version = manual_version() if phase else None
    budget = DEFAULT_BUDGET[role] if search_budget is None else search_budget
    if budget is not None and budget < 0:
        raise SystemExit('--search-budget takes 0 or more')
    load_secret(create=True)
    session = 'S' + secrets.token_hex(10)   # hex: a session id must not start with '-' (argparse would read it as a flag)
    db = connect()
    with db:
        db.execute('INSERT INTO sessions (session, who, started_at_ms, role, dry_run, search_budget, template, template_sha, run_tag, '
                   'phase, manual_version, manual_sha, subject, section, review_round, final, writer, chunk, chunks) '
                   'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                   (session, who, now_ms(), role, int(bool(dry_run)), budget, template, sha, (tag or '').strip() or None,
                    phase, phase_version, phase_sha, (subject or '').strip() or None, section, review_round, int(bool(final)),
                    (writer or '').strip() or None, chunk, chunks))
    db.close()
    if role == 'coordinator':
        coordinator_auth.log_action('session start', args=f'role coordinator, {who}', why=why, session=session)
    return session


def session_row(db: sqlite3.Connection, session: str):
    """(who, role, dry_run, search_budget, template, template_sha) of SESSION, or None."""
    return db.execute('SELECT who, role, dry_run, search_budget, template, template_sha FROM sessions WHERE session = ?',
                      (session,)).fetchone()


def answer_writer(db: sqlite3.Connection, key: str, local_id: str) -> str | None:
    """Who wrote the answer (its add's NAME, kept with its receipts), or None when none is on record."""
    row = db.execute('SELECT who FROM answer_receipts WHERE local_id = ? AND key = ?', (local_id, key)).fetchone()
    return row[0] if row else None


def authorise(session: str | None, action: str, *, key: str = '', local_id: str = '', dry: bool = False, why: str = '') -> str:
    """authorise (2026-10-27): _authorise, and every refusal it raises is written to the refusals log first (log_refusal). WHY is the
    --why of a coordinator action (logged; a coordinator action with no why is an alert, sentinel.py)."""
    try:
        return _authorise(session, action, key=key, local_id=local_id, dry=dry, why=why or coordinator_auth.current_why())
    except SystemExit as refused:
        log_refusal(session, action, key, local_id, str(refused.code or refused))
        raise


def _authorise(session: str | None, action: str, *, key: str = '', local_id: str = '', dry: bool = False, why: str = '') -> str:
    """Enforces the role of SESSION for ACTION (2026-10-26): returns the role, or exits with the rule it breaks. A session of None or
    '' is allowed only from a coordinator's shell that carries this hour's token (coordinator_auth). Checks, in order: the session exists and has a role; the
    role may run ACTION; a dry-run session runs no paid search or prepare, and adds only with --dry-run; a worker, reviewer or
    checker session's template is the current file; a reviewer does not act on an answer its own NAME wrote."""
    if action in STOP_ACTIONS:
        stop_flag.check(action)   # 2026-10-27: while the agents are stopped (sentinel.py), nothing is added, released, fixed, reasked or held
    if not session:
        if coordinator_auth.is_coordinator():
            coordinator_auth.log_action(action, args=f'{key} {local_id}'.strip(), why=why)
            return 'coordinator'
        raise SystemExit(f'{action} needs --session S (python3 python/evidence_gateway.py session start --who NAME --role ROLE); without '
                         f'a session only a coordinator with {coordinator_auth.TOKEN_ENV} (evidence_gateway.py coordinator token) may '
                         f'{action} ({RULES_DOC})')
    db = connect()
    try:
        row = session_row(db, session)
        if row is None:
            raise SystemExit(f'{session}: no such session (evidence_gateway.py session start --who NAME --role ROLE)')
        who, role, dry_run, budget, template, sha = row
        if role is None:
            raise SystemExit(f'{session} was started before roles existed: start a new one with --role (agent_prompt.py render for a subagent)')
        allowed = ROLE_ACTIONS[role]
        if allowed is not None and action not in allowed:
            raise SystemExit(f'{action} refused: the {role} role may not {action} ({ROLE_RULE[role]}; {RULES_DOC})')
        phase, phase_sha, phase_version, sealed = db.execute('SELECT phase, manual_sha, manual_version, sealed FROM sessions WHERE session = ?',
                                                             (session,)).fetchone()
        if phase:
            _check_phase(db, session, who, role, phase, phase_sha, phase_version, sealed, action, local_id, dry=dry)
        if action in SUSPENDED_ACTIONS:
            suspended = db.execute("SELECT role, reason FROM agent_suspensions WHERE lower(who) = lower(?) AND cleared_at_ms IS NULL "
                                   "ORDER BY id DESC LIMIT 1", (who,)).fetchone()
            if suspended:
                raise SystemExit(f'{action} refused: {who} is suspended as a {suspended[0]} ({suspended[1]}); the coordinator clears it '
                                 f'with suspensions.py clear ({RULES_DOC})')
        if dry_run and action in ('search', 'prepare'):
            raise SystemExit(f'{action} refused: session {session} is a dry run, and a dry run makes no paid search ({RULES_DOC})')
        if dry_run and action == 'add' and not dry:
            raise SystemExit(f'add refused: session {session} is a dry run; add it with --dry-run only ({RULES_DOC})')
        if role != 'coordinator' and not phase:
            if not template or TEMPLATE_ROLE.get(template) != role:
                raise SystemExit(f'{action} refused: session {session} was not started from a {role} prompt template; start it with '
                                 f'python3 python/agent_prompt.py render (the prompt it prints) ({RULES_DOC})')
            try:
                current = template_sha(template)
            except SystemExit:
                current = None
            if current != sha:
                raise SystemExit(f'{action} refused: the {template} template changed (or is gone) since session {session} started; '
                                 f'start a new session with agent_prompt.py render ({RULES_DOC})')
        if action == 'audit' and local_id:
            # 2026-10-27: a checker never gives the verdict on an answer its own NAME wrote (audits.py)
            writer = answer_writer(db, key, local_id) or ''
            if writer and writer.casefold() == who.casefold():
                raise SystemExit(f'audit refused: {local_id} ({key}) was written by {writer}, the same NAME as this checker: a checker never '
                                 f'audits its own writer\'s answer ({RULES_DOC})')
        if role == 'reviewer' and action in WRITER_ACTIONS and local_id:
            writer = answer_writer(db, key, local_id)
            if writer is None and local_id.startswith('hand-'):
                raise SystemExit(f'{action} refused: the writer of {local_id} ({key}) is not on record, so a reviewer may not act on it: '
                                 f'the coordinator does ({RULES_DOC})')
            if writer and writer.casefold() == who.casefold():
                raise SystemExit(f'{action} refused: {local_id} ({key}) was written by {writer}, the same NAME as this reviewer: a reviewer '
                                 f'never acts on its own writer\'s answer ({RULES_DOC})')
        if role == 'coordinator':
            coordinator_auth.log_action(action, args=f'session of {who} {key} {local_id}'.strip(), why=why, session=session)
        return role
    finally:
        db.close()


def _check_phase(db, session: str, who: str, role: str, phase: str, phase_sha: str, phase_version: str, sealed: int, action: str,
                 local_id: str, dry: bool = False) -> None:
    """The checks of a manual session (2026-10-27, O2): its phase lists the action; its manual is unchanged since the render; and the
    first gated command carries the session's seal (`--seal`, from the prompt). Once a gated command has verified the seal, later
    commands need none. A refusal names the rule (guardrails.md, "Shared manual and seals")."""
    if phase not in PHASE_ACTIONS:
        raise SystemExit(f'{action} refused: session {session} has phase {phase!r}, which this manual does not know ({RULES_DOC})')
    _, actions = PHASE_ACTIONS[phase]
    if action not in actions:
        raise SystemExit(f'{action} refused: phase {phase} may not {action} (it may: {", ".join(actions) or "nothing"}; {RULES_DOC})')
    if action == 'add' and phase in ('full_rerecord', 'section_draft') and not dry:
        # 1.6.0 (the coordinator's decision 1, 2026-10-27): a full re-record draft is checked with add --dry-run only; the verify phase
        # (an independent agent that never wrote the draft) is the one that records it.
        raise SystemExit(f'add refused: phase full_rerecord may only add --dry-run (manual 1.6.0): report the draft path and stop; a verify '
                         f'session records it ({RULES_DOC})')
    if phase == 'verify':
        # 1.7.0: a verify round that is not final checks its copy with a dry add only; the final round (round 2) records the draft
        final = bool(db.execute('SELECT final FROM sessions WHERE session = ?', (session,)).fetchone()[0])
        if action == 'add' and not final and not dry:
            raise SystemExit(f'add refused: a verify round that is not final may only add --dry-run (manual 1.7.0; {RULES_DOC})')
        # 1.7.1 (the pilot: the final round's dry check was refused, so the verifier went straight to real adds): a final round may run
        # `add --dry-run` as many times as it needs; its one real add (without --dry-run) records the draft.
    # 2026-10-27 (the owner's goal: "remove hash requirements from the database if that would improve things"): a session is no longer
    # refused when its phase's manual changed after it started (the pin stopped every manual fix while a lane ran), and its gated
    # commands no longer need the prompt's seal (the seal sat at the end of a long text; hook-enforced reviewers could not reach it,
    # rv-batch7, and released nothing). The phase's own rules above (who may record, dry runs only) and the show gate stay.
    if prompt_text(db, session) and not shown(db, session):
        # 2026-10-27 (manual 1.3.0): the agent is handed one bootstrap line; its instructions are the text `show` prints.
        raise SystemExit(f'{action} refused: session {session} has not been shown its manual: run python3 python/manual.py show --session '
                         f'{session} first, and follow what it prints ({RULES_DOC})')
    if action in SEALED_ACTIONS and REQUEST_SEAL and not sealed and verify_seal(session, REQUEST_SEAL):
        db.execute('UPDATE sessions SET sealed = 1 WHERE session = ?', (session,))   # a seal given is still recorded; none is required
        db.commit()


def classify_lines(message: str) -> list[str]:
    """The check each problem line of a refusal comes from (2026-10-27): stop, suspension, dry_run, budget, template, role, writer,
    receipts, copy, quote, staff, cite, figure, or other. A refusal may give several problems, one kind each."""
    kinds = []
    for line in (message or '').split('\n'):
        text = line.strip()
        if not text:
            continue
        low = text.lower()
        if 'agents are stopped' in low:
            kind = 'stop'
        elif 'has not been sealed' in low:
            kind = 'seal'
        elif 'is suspended as' in low:
            kind = 'suspension'
        elif 'dry run' in low:
            kind = 'dry_run'
        elif 'search budget' in low:
            kind = 'budget'
        elif ('template' in low or 'manual for phase' in low) and ('refused' in low or 'not started' in low or 'changed' in low):
            kind = 'template'
        elif 'may not' in low or 'before roles existed' in low or 'needs --session' in low:
            kind = 'role'
        elif 'writer' in low or 'written by' in low:
            kind = 'writer'
        elif 'receipt' in low or 'printed in session' in low or 'not one printed' in low:
            kind = 'receipts'
        elif 'copies' in low:
            kind = 'copy'
        elif 'quotes' in low:
            kind = 'quote'
        elif '--staff' in low:
            kind = 'staff'
        elif 'gives' in low:
            kind = 'figure'   # before 'cite': the figure refusal says "the items it cites"
        elif 'cite' in low or 'states' in low or 'stub' in low:
            kind = 'cite'
        else:
            kind = 'other'
        if kind not in kinds:
            kinds.append(kind)
    return kinds


def log_refusal(session, action: str, key: str = '', local_id: str = '', message: str = '') -> None:
    """Writes a refusal to the refusals log, one row per kind of problem (2026-10-27). Never raises: a log that cannot be written
    must not hide the refusal itself."""
    try:
        db = connect()
        try:
            who = None
            if session:
                row = db.execute('SELECT who FROM sessions WHERE session = ?', (session,)).fetchone()
                who = row[0] if row else None
            with db:
                for kind in classify_lines(message) or ['other']:
                    db.execute('INSERT INTO refusals (at_ms, session, who, command, key, local_id, check_name, message) '
                               'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                               (now_ms(), session or None, who, action, key or None, local_id or None, kind, (message or '')[:500]))
        finally:
            db.close()
    except Exception:
        pass


def log_add(session: str, who: str, key: str, local_id: str, outcome: str, checks=(), dry: bool = False) -> None:
    """One add attempt in the add log (2026-10-27): outcome `held`, `published` or `refused`, and the checks that refused it.
    1.7.1: DRY is True for an add --dry-run; hand_score logs a dry run's refusals with dry=True, and they never count toward a suspension.
    2026-10-27 (safeguards J): the attempt is also a run action carrying its session's run tag (run_log.py)."""
    try:
        db = connect()
        try:
            with db:
                db.execute('INSERT INTO add_log (at_ms, session, who, key, local_id, outcome, checks, dry) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                           (now_ms(), session or None, who, key, local_id or None, outcome, json.dumps(sorted(set(checks))), int(bool(dry))))
        finally:
            db.close()
    except Exception:
        pass
    import run_log
    run_log.record('add', session=session or None, who=who, key=key, local_id=local_id, outcome=outcome)   # raises when it cannot


def charge_search(session: str, key: str, n: int) -> None:
    """Counts N searches against SESSION's budget before they are asked (2026-10-26): refused past it, and refused for a dry run.
    The search hook of search_first calls this for every query a session's paid search asks, cached or not."""
    role = authorise(session, 'search', key=key)
    db = connect()
    try:
        budget = session_row(db, session)[3]
        used = db.execute('SELECT COALESCE(SUM(queries), 0) FROM session_searches WHERE session = ?', (session,)).fetchone()[0]
        if budget is not None and used + n > budget:
            raise SystemExit(f'search budget: session {session} ({role}) has used {used} of {budget} searches and asked for {n} more; '
                             f'{RULES_DOC}. Nothing searched.')
        with db:
            db.execute('INSERT INTO session_searches (session, key, queries, at_ms) VALUES (?, ?, ?, ?)', (session, key, n, now_ms()))
    finally:
        db.close()


@contextlib.contextmanager
def charged_searches(session: str, key: str):
    """Inside it, every paid search of search_first is charged to SESSION (none when SESSION is empty)."""
    if not session:
        yield
        return
    import search_first as sf
    # 2026-10-30: THIS THREAD's hook only (sf._search_hook_local) -- a bare sf.SEARCH_HOOK assignment would let one
    # session's concurrent search on another daemon thread see (or overwrite) this session's hook, billing its search to
    # the wrong key (found while auditing hand_score.py for the same daemon safety work that fixed manual.py's CHUNK_ITEMS)
    had_override = hasattr(sf._search_hook_local, 'value')
    previous = getattr(sf._search_hook_local, 'value', None)
    sf._search_hook_local.value = lambda n: charge_search(session, key, n)
    try:
        yield
    finally:
        if had_override:
            sf._search_hook_local.value = previous
        else:
            del sf._search_hook_local.value


# ── Printing items (the only place a code is made) ──────────────────────────────────────────────────────────────────────────
def _pack(key: str, local_id: str = ''):
    import hand_score as hs
    import claim_check
    prompt, header = hs.view_prompt(key, local_id)
    return prompt, header, claim_check.evidence_items(prompt)


def _coded(db, secret, session, who, key, items, n) -> str:
    sha = item_sha(items[n])
    code = code_for(secret, session, key, n, sha)
    with db:
        db.execute('INSERT INTO printed_items (session, who, key, item, text_sha, code, printed_at_ms) VALUES (?, ?, ?, ?, ?, ?, ?)',
                   (session, who, key, n, sha, code, now_ms()))
    return code


def packet_session(db, session: str) -> bool:
    """Whether SESSION was rendered with a work packet (packets.py records its parameters in packet_renders)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'packet_renders'").fetchone():
        return False
    return db.execute('SELECT 1 FROM packet_renders WHERE session = ?', (session,)).fetchone() is not None


def view_text(key: str, session: str, local_id: str = '', chars: int | None = None, only_new: bool = False) -> str:
    """Every item whole with its code. ONLY_NEW (the `view` command in a packet session, 2026-10-27): the items already printed to the
    session (its packet's, whole or as a head under its note) are left out, so a writer's view after its own searches prints only the new
    items (lane 2: a notes-mode writer's view printed all 270 items whole again, 173K characters)."""
    import hand_score as hs
    prompt, header, items = _pack(key, local_id)
    if chars is not None:
        return '\n'.join([hs.VIEW_HEADER, header, hs.compact_view(prompt, chars),
                          '(preview: no receipt codes; an item is opened whole with view or items, without --chars)'])
    db = connect()
    who = session_who(db, session)
    secret = load_secret(create=False)
    out, in_facts = [hs.VIEW_HEADER, header], False
    shown = {n for (n,) in db.execute('SELECT DISTINCT item FROM printed_items WHERE session = ? AND key = ?', (session, key))} if only_new else set()
    left_out = 0
    to_mark = []
    for line in hs.whole_view(prompt).split('\n'):
        if line.startswith('## '):
            in_facts = line.startswith('## Facts')
        m = re.match(r'^\[(\d+)\] ', line)
        if m and not in_facts and int(m.group(1)) in items:
            n = int(m.group(1))
            if n in shown:
                left_out += 1
                continue
            code = _coded(db, secret, session, who, key, items, n)
            out.append(f'[{n} code {code}] ' + line[m.end():])
            to_mark.append((n, item_sha(items[n])))   # the view prints every item whole (marked if the output fits the display)
        else:
            out.append(line)
    if only_new:
        out.insert(2, f'({left_out} items already printed to this session, in your packet, are left out: they are above in your context. '
                      'The items below are the ones not printed to you yet, such as your own searches\' new items.)')
    text = '\n'.join(out)
    if len(text) <= DISPLAY_LIMIT:
        for n, sha in to_mark:
            mark_whole(db, session, key, n, sha)
    db.close()
    return text


# 2026-10-27 (the owner's fail line, 20 cents an employer): an item printed WHOLE to a session is not printed whole to it again. Its text
# is already in the agent's context, and a repeat is billed on every later turn (batch lane 2: a writer opened the same 50 items twice).
# A repeat prints one line naming it; the item's code is unchanged (the same session, key, item and text give the same code).
ALREADY_WHOLE = '[{n}] printed whole to this session already: it is above in your context (not printed again)'
# An item counts as shown only when the output that printed it fits the agent's display: a longer tool output is saved to a file and
# only its start is shown (rv-batch8: a reviewer's whole `view` was saved to a file its role cannot read, and every later `items` call
# answered "already printed", so it could see no item's code). DISPLAY_LIMIT is the page size the writers read without loss (files.PAGE_SIZE).
DISPLAY_LIMIT = 20000


def printed_whole(db, session: str, key: str, n: int, sha: str) -> bool:
    return db.execute('SELECT 1 FROM whole_prints WHERE session = ? AND key = ? AND item = ? AND text_sha = ?',
                      (session, key, n, sha)).fetchone() is not None


def mark_whole(db, session: str, key: str, n: int, sha: str) -> None:
    with db:
        db.execute('INSERT OR IGNORE INTO whole_prints (session, key, item, text_sha) VALUES (?, ?, ?, ?)', (session, key, n, sha))


SEARCH_DB = Path(__file__).resolve().parent / 'search_db' / 'searches.sqlite'


def _norm_url(url: str) -> str:
    return re.sub(r'^https?://(www\.)?', '', (url or '').split('#')[0]).rstrip('/').lower()


def fuller_text(key: str, item: dict) -> str:
    """2026-10-31 (the owner: dig into the search results for a cut-off item): the longest text the paid search provider returned
    for this item's page in the employer's cached searches (search_db/searches.sqlite, read only; no page is fetched), or '' when it
    holds nothing longer than the stored item. The stored item is cut at max_chars (search_first.py); the cache keeps the provider's
    whole excerpt. READ ONLY: claims and receipts are still checked against the stored item."""
    import zlib
    if not SEARCH_DB.exists():
        return ''
    url, stored = _norm_url(item.get('url') or ''), str(item.get('text') or '')
    head = stored.split(' \u2014 ', 1)
    title, body = (head[0], head[1]) if len(head) == 2 else ('', stored)
    probe = ' '.join(body.split())[:60]
    best = ''
    db = sqlite3.connect(f'file:{SEARCH_DB}?mode=ro', uri=True)
    try:
        for (blob,) in db.execute('SELECT s.results FROM employer_searches e JOIN searches s ON s.cache_key = e.cache_key '
                                  'WHERE e.employer = ? AND s.purged = 0 AND s.result_count > 0', (key,)):
            try:
                results = json.loads(zlib.decompress(blob))
            except Exception:
                continue
            for r in results:
                text = ' '.join(str(r.get('text') or '').split())
                same = (url and _norm_url(r.get('url') or '') == url) or (not url and probe and probe in text)
                if same and len(text) > len(best):
                    best = text
    finally:
        db.close()
    return best if len(best) > len(' '.join(body.split())) + 20 else ''


def items_text(key: str, session: str, numbers: list[int], local_id: str = '', full: bool = False) -> str:
    prompt, header, items = _pack(key, local_id)
    db = connect()
    who = session_who(db, session)
    secret = load_secret(create=False)
    shown = []   # marked as printed whole only if the whole output fits the display (DISPLAY_LIMIT)
    out = [header]
    for n in numbers:
        if n not in items:
            out.append(f'[{n}] not in the evidence')
            continue
        x = items[n]
        sha = item_sha(x)
        if printed_whole(db, session, key, n, sha):
            out.append(ALREADY_WHOLE.format(n=n))
            continue
        code = _coded(db, secret, session, who, key, items, n)
        out.append(f"[{n} code {code}] {x.get('domain', '')} {x.get('date', '')}: {' '.join(str(x.get('text') or '').split())}")
        shown.append((n, sha))
        if full:
            more = fuller_text(key, x)
            out.append(f'    [{n} longer excerpt from the search cache, read only, NOT citable (claims are checked against the item above): {more}]'
                       if more else f'    [{n}: the search cache holds nothing longer for this item]')
    text = '\n'.join(out)
    if len(text) <= DISPLAY_LIMIT:
        for n, sha in shown:
            mark_whole(db, session, key, n, sha)
    db.close()
    return text


def update_text(key: str, session: str) -> str:
    import hand_score as hs
    import claim_check
    from experiments.version_align_2026_10_24 import update as version_update
    db = connect()
    who = session_who(db, session)
    secret = load_secret(create=False)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        version_update.update_task(key)
    items = claim_check.evidence_items(hs.load_work(key)['prompt'])
    out = []
    for line in buf.getvalue().split('\n'):
        m = re.match(r'^(\s*)\[(\d+)\] ', line)
        if m and int(m.group(2)) in items:
            n = int(m.group(2))
            code = _coded(db, secret, session, who, key, items, n)
            out.append(f'{m.group(1)}[{n} code {code}] ' + line[m.end():])
        else:
            out.append(line)
    db.close()
    return '\n'.join(out)


# ── Receipts: what an answer cites, what it proves ──────────────────────────────────────────────────────────────────────────
def cited_numbers(text: str) -> list[int]:
    return sorted({int(a or b) for a, b in CITE.findall(text)} - {0})


def receipt_codes(text: str) -> dict[int, str]:
    """{N: code} from every `receipts:` in a compact or a note, to the end of its line (a duplicate N keeps its first code)."""
    codes: dict[int, str] = {}
    for rest in re.findall(r'receipts:([^\n]*)', text or '', re.IGNORECASE):
        for n, code in RECEIPT_PAIR.findall(rest):
            codes.setdefault(int(n), code)
    return codes


def receipt_clashes(text: str) -> list[str]:
    """Refuses a text with two `receipts:` lines, or one item given two different codes: the receipts of an answer are one line."""
    lines = [line for line in (text or '').split('\n') if re.match(r'\s*receipts:', line, re.IGNORECASE)]
    problems = []
    if len(lines) > 1:
        problems.append(f'{len(lines)} receipts: lines: keep one line with every item\'s code')
    seen: dict[int, str] = {}
    for line in lines:
        for n, code in RECEIPT_PAIR.findall(line.split(':', 1)[1]):
            if seen.setdefault(int(n), code) != code:
                problems.append(f'item {int(n)} has two different receipts: keep the one printed in this session')
    return problems


def _units(compact: str) -> dict:
    """The compact's lines and summary blocks, keyed so an update can see which ones changed."""
    head, _, body = compact.partition('\n## ')
    out = {}
    for line in head.split('\n'):
        if ':' in line and not line.lower().lstrip().startswith('receipts:'):
            out[('head', line.strip())] = line
    for block in ('## ' + body).split('\n## ') if body else []:
        name, _, rest = block.lstrip('# ').partition('\n')
        out[('sec', name.strip())] = rest.strip()
    return out


def cited_in_units(units: dict) -> list[int]:
    return sorted({n for text in units.values() for n in cited_numbers(text)})


def changed_units(compact: str, baseline: str) -> dict:
    old = _units(baseline) if baseline else {}
    return {k: v for k, v in _units(compact).items() if old.get(k) != v}


def tracked_compact(key: str) -> str:
    import hand_score as hs
    rows = hs.ledger_rows(key, last_only=True, need_compact=True)
    return rows[0]['compact'] if rows else ''


def required_for_add(key: str, compact: str, update: bool) -> list[int]:
    """The items `add` must have receipts for: every item the compact cites, or for an update task only the items its changed
    lines cite (the lines that differ from the stored answer's compact)."""
    if not update:
        return cited_numbers(compact)
    return cited_in_units(changed_units(compact, tracked_compact(key)))


SECTIONS = ('audit', 'impact', 'qol', 'counts', 'considered')   # 1.7.0: the five focused section checks of a draft
FINDINGS_DIR = '/tmp/jsfg-hand-answers/'


def findings_path(who: str, section: str, review_round: int, chunk: int | None = None) -> str:
    """Where a section check writes its findings (one JSON object per line; manual 1.7.0). 2.0.0: a chunk of a large considered check
    writes its own file, _findings_considered_cI_rR.jsonl (the verify reads every chunk's file)."""
    part = f'_c{chunk}' if chunk else ''
    return f'{FINDINGS_DIR}{who}_findings_{section}{part}_r{review_round}.jsonl'


def latest_section_checkers(key: str, writer: str, tag: str | None, review_round: int) -> dict:
    """1.7.0: {section: NAME} of the latest section_check render of KEY's draft by WRITER in run TAG for ROUND (the render log). 2.0.0: the
    unchunked renders only; a chunk of a large considered check is in latest_chunk_checkers."""
    db = connect()
    try:
        found = {}
        for section in SECTIONS:
            row = db.execute('SELECT who FROM render_rounds '
                             "WHERE phase = 'section_check' AND subject = ? AND writer = ? AND review_round = ? AND section = ? "
                             'AND run_tag IS ? AND chunk IS NULL ORDER BY at_ms DESC LIMIT 1',
                             (key, writer, review_round, section, (tag or '').strip() or None)).fetchone()
            if row is not None:
                found[section] = row[0]
        return found
    finally:
        db.close()


def latest_chunk_checkers(key: str, writer: str, tag: str | None, review_round: int) -> tuple:
    """2.0.0: (chunks, {chunk: NAME}) of the latest chunked considered renders of KEY's draft by WRITER in run TAG for ROUND. chunks is the
    chunk count the latest render named (None when the considered check was not chunked); each chunk takes its latest render's NAME."""
    db = connect()
    try:
        rows = db.execute('SELECT chunk, chunks, who FROM render_rounds '
                          "WHERE phase = 'section_check' AND subject = ? AND writer = ? AND review_round = ? AND section = 'considered' "
                          'AND run_tag IS ? AND chunk IS NOT NULL ORDER BY at_ms DESC',
                          (key, writer, review_round, (tag or '').strip() or None)).fetchall()
    finally:
        db.close()
    found, chunks = {}, None
    for chunk, total, who in rows:
        if chunks is None:
            chunks = total
        found.setdefault(chunk, who)
    return chunks, found


def units_of(key: str, writer: str, tag: str | None, review_round: int) -> dict:
    """2.0.0: {section: [(label, NAME or None, chunk or None)]} of KEY's draft by WRITER in run TAG for ROUND. An unchunked section has one
    unit (its label is the section); a chunked considered check has one unit per chunk, labelled considered_cI (NAME None when that chunk
    was not rendered). A section never rendered has one unit with NAME None."""
    checkers = latest_section_checkers(key, writer, tag, review_round)
    total, chunk_checkers = latest_chunk_checkers(key, writer, tag, review_round)
    units = {}
    for section in SECTIONS:
        if section == 'considered' and total:
            units[section] = [(f'considered_c{i}', chunk_checkers.get(i), i) for i in range(1, total + 1)]
        else:
            units[section] = [(section, checkers.get(section), None)]
    return units


def rendered_checks(key: str, writer: str, tag: str | None, review_round: int) -> bool:
    """2.0.0: whether any section check of KEY's draft by WRITER in run TAG is rendered for ROUND (a render that is refused when repeated)."""
    return any(who for unit_list in units_of(key, writer, tag, review_round).values() for _, who, _ in unit_list)


def section_check_problems(key: str, writer: str, tag: str | None, rounds=(1, 2)) -> list[str]:
    """The problems with the section checks of KEY's draft by WRITER for ROUNDS in run TAG (1.7.0): each of the five sections must have
    a section_check render in the render log (its session, subject KEY, writer WRITER, round, same run tag) whose findings file exists
    and holds only JSON objects, one per line. An empty file is refused: a checker with no finding writes one `{"none": true}` line.
    2.0.0: a chunked considered check counts complete only when every chunk's findings file exists (manual 2.0.0)."""
    problems = []
    for review_round in rounds:
        units = units_of(key, writer, tag, review_round)
        skipped = skipped_sections(key, writer, tag) if review_round == 2 else {}
        for section in SECTIONS:
            if section in skipped:   # 1.9.0: a skipped round-2 check is accepted while round 1 still says none for it
                # 2026-10-27: round 2 never checks considered (manual.render_next), whatever round 1 found there
                if section == 'considered' and str(skipped[section]).startswith('round 2 never checks considered'):
                    continue
                if not round1_says_none(key, writer, tag, section):
                    problems.append(f'round {review_round} {section}: skipped, but round 1 no longer says none for it (manual 1.9.0)')
                continue
            for label, who, chunk in units[section]:
                if who is None:
                    problems.append(f'round {review_round}: no {label} section check of {writer}\'s draft in this run (manual 1.7.0)')
                    continue
                path = findings_path(who, section, review_round, chunk)
                if not os.path.exists(path):
                    problems.append(f'round {review_round} {label}: findings file {path} is missing')
                    continue
                with open(path) as handle:
                    lines = [line for line in handle.read().splitlines() if line.strip()]
                if not lines:
                    problems.append(f'round {review_round} {label}: findings file {path} is empty (write {{"none": true}} when nothing is wrong)')
                for number, line in enumerate(lines, 1):
                    try:
                        value = json.loads(line)
                    except ValueError:
                        problems.append(f'round {review_round} {label}: line {number} of {path} is not JSON')
                        break
                    if not isinstance(value, dict):
                        problems.append(f'round {review_round} {label}: line {number} of {path} is not a JSON object')
                        break
    return problems


def section_checker_role_problems(key: str, writer: str, tag, verifier: str) -> list[str]:
    """1.7.1: the section checkers of KEY's draft by WRITER in run TAG, for both rounds, must not be the writer or the verifier (NAME),
    and each round's checkers must be rendered before that round's verify (section_checks_gate refuses the late ones at render)."""
    problems = []
    for review_round in (1, 2):
        for section, unit_list in units_of(key, writer, tag, review_round).items():
            for label, checker, _chunk in unit_list:
                if checker and checker.casefold() in (writer.casefold(), verifier.casefold()):
                    problems.append(f'round {review_round} {label}: its checker {checker} is the draft\'s writer or its verifier: a checker is '
                                    f'another NAME (manual 1.7.1)')
    return problems


def section_check_gate(key: str, who: str, writer: str, tag, review_round: int) -> None:
    """1.7.1 (role separation), at render: a section_check for KEY's draft by WRITER in run TAG, round REVIEW_ROUND, refuses (exits with the
    rule) when WHO is the writer, when WHO is a verifier of this key and run already, or when a verify round REVIEW_ROUND has been rendered
    for it (the checks of a round come before that round's verify; a verifier never runs a check of its own draft)."""
    db = connect()
    try:
        if who.casefold() == writer.casefold():
            raise SystemExit(f'section_check refused: {who} is the draft\'s writer; a checker is another NAME (manual 1.7.1)')
        verifiers = {row[0].casefold() for row in db.execute(
            "SELECT who FROM render_rounds WHERE phase = 'verify' AND subject = ? AND run_tag IS ?", (key, (tag or '').strip() or None))}
        if who.casefold() in verifiers:
            raise SystemExit(f'section_check refused: {who} is a verifier of {key} in this run: a verifier never checks a section (manual 1.7.1)')
        late = db.execute("SELECT who FROM render_rounds WHERE phase = 'verify' AND subject = ? AND run_tag IS ? AND review_round = ? "
                          'ORDER BY at_ms LIMIT 1', (key, (tag or '').strip() or None, review_round)).fetchone()
        if late:
            raise SystemExit(f'section_check refused: the round {review_round} verify of {key} was rendered already (by {late[0]}): the '
                             f'round {review_round} checks come before it, and a missing one is re-rendered before the verify (manual 1.7.1)')
    finally:
        db.close()


def check_final_sections(session: str, key: str, writer: str, record: bool = False) -> None:
    """1.7.0: a final verify's real add needs both rounds of the five section checks (section_check_problems); refuses otherwise.
    1.7.1 (role separation): no section checker of the draft may be its writer or its verifier (the session's own NAME).
    1.9.0: a round-2 check skipped by the round-2 rule is accepted (section_check_problems), and a real add (RECORD) logs that
    acceptance on the skip row (accepted_session)."""
    db = connect()
    try:
        row = db.execute('SELECT phase, final, run_tag, who FROM sessions WHERE session = ?', (session,)).fetchone()
    finally:
        db.close()
    if row is None or row[0] != 'verify' or not row[1]:
        return
    problems = section_check_problems(key, writer, row[2], rounds=(1, 2))
    problems += section_checker_role_problems(key, writer, row[2], row[3])
    if problems:
        raise SystemExit('add refused: the final verify needs both rounds of the five section checks (manual 1.7.0):\n  ' + '\n  '.join(problems))
    if record:
        accept_skips(session, key, writer, row[2])


def findings_none(path: str) -> bool:
    """1.9.0: a findings file that says none: exactly one line, `{"none": true}`."""
    try:
        with open(path) as handle:
            lines = [line for line in handle.read().splitlines() if line.strip()]
    except OSError:
        return False
    if len(lines) != 1:
        return False
    try:
        return json.loads(lines[0]) == {'none': True}
    except ValueError:
        return False


def round1_says_none(key: str, writer: str, tag, section: str) -> bool:
    """1.9.0: round 1's latest section check of SECTION in run TAG found nothing (its findings file says none). 2.0.0: a chunked considered
    check says none only when every chunk's file says none."""
    units = units_of(key, writer, tag, 1).get(section, [])
    return bool(units) and all(who is not None and findings_none(findings_path(who, section, 1, chunk)) for _, who, chunk in units)


def record_skips(key: str, writer: str, tag, verifier: str, skips: dict) -> None:
    """1.9.0: logs the round-2 sections SKIPS names (section -> reason) for KEY's draft by WRITER in run TAG."""
    db = connect()
    with db:
        for section, reason in skips.items():
            db.execute('INSERT OR REPLACE INTO section_skips (key, writer, run_tag, section, verifier, reason, at_ms) '
                       'VALUES (?, ?, ?, ?, ?, ?, ?)', (key, writer, (tag or '').strip(), section, verifier, reason, now_ms()))
    db.close()


def skipped_sections(key: str, writer: str, tag) -> dict:
    """1.9.0: {section: reason} of the round-2 checks skipped for KEY's draft by WRITER in run TAG."""
    db = connect()
    try:
        rows = db.execute('SELECT section, reason FROM section_skips WHERE key = ? AND writer = ? AND run_tag = ?',
                          (key, writer, (tag or '').strip())).fetchall()
    finally:
        db.close()
    return {section: reason for section, reason in rows}


def accept_skips(session: str, key: str, writer: str, tag) -> None:
    """1.9.0: a real final add accepted the skips of KEY's draft by WRITER in run TAG; the log keeps the session that accepted them."""
    db = connect()
    with db:
        db.execute('UPDATE section_skips SET accepted_session = ?, accepted_at_ms = ? WHERE key = ? AND writer = ? AND run_tag = ? '
                   'AND accepted_session IS NULL', (session, now_ms(), key, writer, (tag or '').strip()))
    db.close()


def section_missing(key: str, writer: str, tag, review_round: int) -> list:
    """1.9.0: the sections of KEY's draft by WRITER whose check of ROUND in run TAG is not on record (no render, or a findings file
    that is missing or empty). A skipped round-2 check is not missing while round 1 still says none. The verify render waits for these.
    2.0.0: a chunk of a chunked considered check is named on its own (considered_cI), so a retry re-renders only that chunk."""
    units = units_of(key, writer, tag, review_round)
    skipped = skipped_sections(key, writer, tag) if review_round == 2 else {}
    missing = []
    for section in SECTIONS:
        if section in skipped and round1_says_none(key, writer, tag, section):
            continue
        if section == 'considered' and str(skipped.get(section, '')).startswith('round 2 never checks considered'):
            continue   # 2026-10-27: round 2 never checks considered (render_next records it as a skip)
        for label, who, chunk in units[section]:
            if who is None:
                missing.append(label)
                continue
            try:
                with open(findings_path(who, section, review_round, chunk)) as handle:
                    present = any(line.strip() for line in handle)
            except OSError:
                present = False
            if not present:
                missing.append(label)
    return missing


def check_verifier(session: str, writer: str, verified_by: str) -> None:
    """2026-10-27 (manual 1.6.0): the verify phase's checks on who verifies whom. A verify session records a draft with --verified-by
    NAME, where NAME is the session's own NAME (it is the verifier) and the draft's WRITER (add's --who) is another reader: a verifier
    never checks its own draft, and --verified-by is for the verify phase only. Refuses with the rule it breaks."""
    db = connect()
    try:
        row = db.execute('SELECT who, phase FROM sessions WHERE session = ?', (session,)).fetchone()
    finally:
        db.close()
    phase = row[1] if row else None
    if phase == 'verify' and not verified_by:
        raise SystemExit(f'add refused: a verify session records a draft with --verified-by {row[0]} (its own NAME; manual 1.6.0)')
    if not verified_by:
        return
    if phase != 'verify':
        raise SystemExit(f'add refused: --verified-by is for the verify phase (manual 1.6.0); session {session} has phase {phase or "none"}')
    if verified_by.casefold() != row[0].casefold():
        raise SystemExit(f'add refused: --verified-by {verified_by} must be the verify session\'s own NAME ({row[0]})')
    if writer.casefold() == verified_by.casefold():
        raise SystemExit(f'add refused: {verified_by} wrote this draft (--who {writer}): a verifier never verifies its own draft (manual 1.6.0)')


def record_verifier(local_id: str, key: str, writer: str, verified_by: str, session: str) -> None:
    """The verifier of a recorded answer (--verified-by), kept with the answer (answer_verifiers)."""
    db = connect()
    with db:
        db.execute('INSERT OR REPLACE INTO answer_verifiers (local_id, key, writer, verified_by, session, at_ms) VALUES (?, ?, ?, ?, ?, ?)',
                   (local_id, key, writer, verified_by, session, now_ms()))
    db.close()


def check_answer(key: str, compact: str, session: str, who: str, update: bool = False, verified_by: str = ''):
    """(problems, required, codes): what `add` refuses for lack of receipts. Nothing is written here. A verify session's add names the
    draft's WRITER (who) while the session belongs to its VERIFIER (verified_by, manual 1.6.0): the session's owner must be the verifier."""
    db = connect()
    problems = []
    try:
        owner = session_who(db, session)
        expected = verified_by or who
        if owner != expected:
            problems.append(f'session {session} belongs to {owner}, not {expected}: add with the reader name the session was started for')
        secret = load_secret(create=False)
        codes = receipt_codes(compact)
        required = required_for_add(key, compact, update)
        codes = {**logged_codes(db, secret, session, key, [n for n in required if n not in codes]), **codes}   # the log fills what the line lacks
        problems += receipt_clashes(compact) + _receipt_problems(db, secret, session, key, required, codes, 'add')
        return problems, required, codes
    finally:
        db.close()


def _receipt_problems(db, secret, session, key, required, codes, what) -> list[str]:
    problems = []
    missing = [n for n in required if n not in codes]
    if missing:
        problems.extend(f'no receipt for item {n}: open item {n} whole with python3 python/evidence_gateway.py items "{key}" {n} --session {session}'
                        for n in missing)
    for n in required:
        if n not in codes:
            continue
        if not _opened(db, secret, session, key, n, codes[n]):
            problems.append(f'item {n}: its receipt {codes[n]} does not match an item printed in session {session} for this key '
                            f'(not opened here, a forged code, or another session\'s): open it whole again and copy its code')
    for n, code in codes.items():
        if n not in required and not _opened(db, secret, session, key, n, code):
            problems.append(f'receipt {n}:{code} is not one printed in session {session} for this key')
    return problems


def logged_codes(db, secret, session: str, key: str, numbers) -> dict:
    """2026-10-27 (the owner's goal: "simplify tool calls"): the receipt code of each of NUMBERS printed to SESSION for KEY, taken from
    the print log (printed_items), so an agent no longer copies codes into a `receipts:` line: an item never printed to the session has
    no code here and is still refused. Same proof (the citing session printed the item), no agent work."""
    out = {}
    for n in numbers:
        row = db.execute('SELECT text_sha FROM printed_items WHERE session = ? AND key = ? AND item = ? ORDER BY printed_at_ms DESC LIMIT 1',
                         (session, key, n)).fetchone()
        if row:
            out[n] = code_for(secret, session, key, n, row[0])
    return out


def _opened(db, secret, session, key, n, code) -> bool:
    rows = db.execute('SELECT text_sha FROM printed_items WHERE session = ? AND key = ? AND item = ?', (session, key, n)).fetchall()
    return any(hmac.compare_digest(code_for(secret, session, key, n, sha), code) for (sha,) in rows)


def store_answer(local_id: str, key: str, session: str, who: str, required: list[int], codes: dict[int, str]) -> None:
    db = connect()
    with db:
        db.execute('INSERT OR REPLACE INTO answer_receipts (local_id, key, session, who, cited, codes, recorded_at_ms) '
                   'VALUES (?, ?, ?, ?, ?, ?, ?)',
                   (local_id, key, session, who, json.dumps(required), json.dumps({str(n): codes[n] for n in required}), now_ms()))
    db.close()


def check_review(kind: str, key: str, session: str, note: str, cited: list[int]) -> tuple[list[str], dict[int, str]]:
    """(problems, codes) for a release or fix. `cited` are the items the reviewer must have opened (the answer's items, or the
    changed lines' items); the note's `receipts:` line gives the codes of the items it says it opened."""
    db = connect()
    try:
        session_who(db, session)
        secret = load_secret(create=False)
        codes = receipt_codes(note)
        clashes = receipt_clashes(note)
        if clashes:
            return clashes, codes
        codes = {**logged_codes(db, secret, session, key, [n for n in cited if n not in codes]), **codes}   # 2026-10-27: from the log
        problems = _receipt_problems(db, secret, session, key, cited, codes, kind)
        return problems, codes
    finally:
        db.close()


def store_review(kind: str, local_id: str, key: str, session: str, who: str, required: list[int], codes: dict[int, str]) -> None:
    db = connect()
    with db:
        db.execute('INSERT OR REPLACE INTO review_receipts (local_id, kind, key, session, who, required, codes, recorded_at_ms) '
                   'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   (local_id, kind, key, session, who, json.dumps(sorted(required)),
                    json.dumps({str(n): codes[n] for n in required if n in codes}), now_ms()))
    db.close()


def cited_in_lines(text: str, names) -> list[int]:
    """The items cited by the head lines tagged with NAMES and the summary blocks named NAMES (a changed-lines review)."""
    names = set(names)
    picked = {k: v for k, v in _units(text).items() if (k[0] == 'head' and k[1].split(':')[0].strip() in names)
              or (k[0] == 'sec' and k[1] in names)}
    return cited_in_units(picked)


def receipts_line(key: str, file: str, session: str, update: bool) -> tuple[str, list[str]]:
    db = connect()
    try:
        session_who(db, session)
        compact = Path(file).read_text()
        required = required_for_add(key, compact, update)
        found, missing = [], []
        for n in required:
            row = db.execute('SELECT code FROM printed_items WHERE session = ? AND key = ? AND item = ? ORDER BY printed_at_ms DESC LIMIT 1',
                             (session, key, n)).fetchone()
            (found.append(f'{n}:{row[0]}') if row else missing.append(n))
        return ('receipts: ' + ' '.join(found)) if found else 'receipts:', missing
    finally:
        db.close()


def recover_session(db, secret: bytes, key: str, codes: dict[int, str]):
    """The session whose printed items verify EVERY code given for KEY, or None (a code is never taken on trust: it must match the
    log and the secret)."""
    if not codes:
        return None
    sessions = [row[0] for row in db.execute('SELECT DISTINCT session FROM printed_items WHERE key = ?', (key,)).fetchall()]
    for session in sessions:
        if all(_opened(db, secret, session, key, n, code) for n, code in codes.items()):
            return session
    return None


def cutover_ms() -> int:
    """evidence_receipts_cutover_ms, read from the server's guardrail_thresholds table (read only)."""
    import ai_batch as ab
    db = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    try:
        row = db.execute("SELECT value FROM guardrail_thresholds WHERE check_name = 'evidence_receipts_cutover_ms' AND scope = 'global'").fetchone()
    finally:
        db.close()
    if row is None:
        raise SystemExit('no evidence_receipts_cutover_ms row: start the dev server once, or set it')
    return int(row[0])


def rebuild_text(cut: int | None = None) -> str:
    """Restores the receipts of the hand answers and releases from the cutover: each one's codes come from its tracked compact (an
    answer) or its release note, and its session is the one whose log verifies every code. Nothing is stored that the log does not
    verify. Only the receipts log is written (the answers are not touched). A row lost to the old one-key-per-local-id table is
    rebuilt this way."""
    import ai_batch as ab
    import hand_score as hs
    cut = cut if cut is not None else cutover_ms()
    secret = load_secret(create=False)
    cache = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    try:
        answers = cache.execute("SELECT local_id, key FROM ai_batch_items WHERE task = 'company-ai' AND local_id LIKE 'hand-%' "
                                "AND answer IS NOT NULL AND answered_at_ms >= ?", (cut,)).fetchall()
        releases = cache.execute("SELECT local_id, key, note FROM ai_batch_review WHERE status = 'released' AND local_id LIKE 'hand-%' "
                                 "AND reviewed_at_ms >= ?", (cut,)).fetchall()
    finally:
        cache.close()
    tracked: dict[tuple[str, str], str] = {}
    for line in open(hs.TRACKED):
        row = json.loads(line)
        if row.get('compact') and row.get('local_id'):
            tracked[(row['local_id'], row['key'])] = row['compact']
    db = connect()
    report = {'answers': [0, 0], 'releases': [0, 0]}
    lines = []
    for local_id, key in answers:
        compact = tracked.get((local_id, key), '')
        codes = receipt_codes(compact)
        session = recover_session(db, secret, key, codes)
        if not compact or not codes or session is None:
            lines.append(f'answer {local_id} ({key}): no tracked receipts that the log verifies')
            report['answers'][1] += 1
            continue
        cited = cited_numbers(compact)
        required = cited if all(n in codes for n in cited) else sorted(codes)   # an update's answer: the items its changed lines cite
        who = session_who(db, session)
        with db:
            db.execute('INSERT OR REPLACE INTO answer_receipts (local_id, key, session, who, cited, codes, recorded_at_ms) VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (local_id, key, session, who, json.dumps(required), json.dumps({str(n): codes[n] for n in required}), now_ms()))
        report['answers'][0] += 1
    for local_id, key, note in releases:
        codes = receipt_codes(note or '')
        session = recover_session(db, secret, key, codes)
        if session is None:
            lines.append(f'release {local_id} ({key}): no receipts line in its note that the log verifies')
            report['releases'][1] += 1
            continue
        compact = tracked.get((local_id, key), '')
        cited = cited_numbers(compact) if compact else sorted(codes)
        required = cited if all(n in codes for n in cited) else sorted(codes)
        who = session_who(db, session)
        with db:
            db.execute('INSERT OR REPLACE INTO review_receipts (local_id, kind, key, session, who, required, codes, recorded_at_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       (local_id, 'release', key, session, who, json.dumps(required), json.dumps({str(n): codes[n] for n in required}), now_ms()))
        report['releases'][0] += 1
    db.close()
    return '\n'.join([f"answers from the cutover: {report['answers'][0]} rebuilt, {report['answers'][1]} with no verifying receipts",
                       f"releases from the cutover: {report['releases'][0]} rebuilt, {report['releases'][1]} with no verifying receipts"] + lines)


def status_text() -> str:
    db = connect()
    sessions = db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]
    prints = db.execute('SELECT COUNT(*) FROM printed_items').fetchone()[0]
    answers = db.execute('SELECT COUNT(*) FROM answer_receipts').fetchone()[0]
    reviews = db.execute('SELECT COUNT(*) FROM review_receipts').fetchone()[0]
    db.close()
    return f'sessions {sessions}, items printed {prints}, answers with receipts {answers}, reviews with receipts {reviews}'


def _out_checked(args) -> str:
    """The text for --out, after the files broker has granted the write (before anything is printed or logged for it)."""
    import files as broker
    broker.check(args.session, 'write', args.out)
    return (view_text(args.key, args.session, args.local_id, args.chars, only_new=_in_packet(args.session)) if args.command == 'view'
            else update_text(args.key, args.session))


def _in_packet(session) -> bool:
    if not session:
        return False
    db = connect()
    try:
        return packet_session(db, session)
    finally:
        db.close()


def _write_out(args, text: str) -> None:
    """Writes TEXT to --out (permitted by files.py for the session's role) and says how much was written."""
    import files as broker
    broker.write_text(args.session, args.out, text)
    print(f'wrote {len(text)} characters to {args.out}')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    s = sub.add_parser('session')
    s.add_argument('action', choices=['start'])
    s.add_argument('--who', required=True)
    s.add_argument('--role', choices=ROLES, default=None, help='required: what the session may do (guardrails.md, Roles, budgets and templates)')
    s.add_argument('--dry-run', action='store_true', help='no paid search or prepare; add only with --dry-run')
    s.add_argument('--search-budget', type=int, default=None, help='paid searches the session may ask (default: worker 15, reviewer and checker 0)')
    s.add_argument('--tag', default=None, help='a run tag (e.g. RUN-2026-10-27): run_report.py --session-tag selects the sessions with it')
    s.add_argument('--why', default='', help='a coordinator session: why it is started (logged; required for attribution)')
    co = sub.add_parser('coordinator', help='the coordinator key and this hour\'s token (coordinator_auth.py)')
    co.add_argument('action', choices=['init', 'token'])
    v = sub.add_parser('view')
    v.add_argument('key')
    v.add_argument('--session', required=True)
    v.add_argument('--local-id', default='')
    v.add_argument('--chars', type=int, default=None, help='a preview only: no codes, nothing logged')
    v.add_argument('--out', default='', help='write the output to this file instead of printing it (files.py: the session role may write it)')
    it = sub.add_parser('items')
    it.add_argument('key')
    it.add_argument('numbers', help='comma-separated item numbers, e.g. 3,14')
    it.add_argument('--session', required=True)
    it.add_argument('--local-id', default='')
    it.add_argument('--full', action='store_true', help='also print the longer excerpt the search cache holds for each cut-off item (read only, not citable)')
    up = sub.add_parser('update')
    up.add_argument('key')
    up.add_argument('--session', required=True)
    up.add_argument('--out', default='', help='write the output to this file instead of printing it (files.py: the session role may write it)')
    rc = sub.add_parser('receipts')
    rc.add_argument('key')
    rc.add_argument('file')
    rc.add_argument('--session', required=True)
    rc.add_argument('--update', action='store_true')
    ck = sub.add_parser('check')
    ck.add_argument('key')
    ck.add_argument('file')
    ck.add_argument('--session', required=True)
    ck.add_argument('--who', required=True)
    ck.add_argument('--update', action='store_true')
    sub.add_parser('status')
    rb = sub.add_parser('rebuild', help='restore the receipts of the hand answers and releases from the cutover (verified against the log)')
    rb.add_argument('--cutover-ms', type=int, default=None, help='the cutover (default: the guardrail_thresholds row, once the dev server seeds it)')
    args = parser.parse_args(argv)
    if args.command == 'session':
        if args.role is None:
            raise SystemExit(f'session start needs --role {"|".join(ROLES)} ({RULES_DOC})')
        print(session_start(args.who, args.role, args.dry_run, args.search_budget, tag=args.tag, why=args.why))
    elif args.command == 'coordinator':
        if args.action == 'init':
            print(f'coordinator key made: {coordinator_auth.init()} (never printed; mode 0600)')
        else:
            print(coordinator_auth.token())
    elif args.command == 'view':
        text = view_text(args.key, args.session, args.local_id, args.chars, only_new=_in_packet(args.session)) if not args.out else _out_checked(args)
        if args.out:
            _write_out(args, text)
        else:
            print(text)
    elif args.command == 'items':
        print(items_text(args.key, args.session, [int(x) for x in args.numbers.split(',') if x.strip()], args.local_id, args.full))
    elif args.command == 'update':
        # 2026-10-27 (the dry run wf-dry1): --out used to write the printed TASK, so an update worker's file held no answer (two of six
        # drafts were task text). --out now writes the stored answer the task names (the file the worker edits), and the task, with its
        # coded items, is printed for the worker to read.
        if args.out:
            import files as broker
            from experiments.version_align_2026_10_24 import update as version_update
            broker.check(args.session, 'write', args.out)   # refused before anything is written or logged for it
            text = update_text(args.key, args.session)
            _write_out(args, Path(version_update.task_file(args.key)).read_text())
            print(text)
        else:
            print(update_text(args.key, args.session))
    elif args.command == 'receipts':
        line, missing = receipts_line(args.key, args.file, args.session, args.update)
        print(line)
        if missing:
            print('no receipt for item ' + ', '.join(map(str, missing)) + f'; open with: python3 python/evidence_gateway.py items "{args.key}" '
                  + ','.join(map(str, missing)) + f' --session {args.session}', file=sys.stderr)
            return 1
    elif args.command == 'check':
        problems, required, codes = check_answer(args.key, Path(args.file).read_text(), args.session, args.who, args.update)
        if problems:
            print('receipts refused:\n  ' + '\n  '.join(problems))
            return 1
        print(f'receipts ok: {len(required)} cited item(s) verified in session {args.session}')
    elif args.command == 'status':
        print(status_text())
    elif args.command == 'rebuild':
        print(rebuild_text(args.cutover_ms))
    return 0


if __name__ == '__main__':
    sys.exit(main())
