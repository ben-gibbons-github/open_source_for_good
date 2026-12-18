"""The PreToolUse hook of the scoring agents (safeguards F1, the owner's approval 2026-10-27; the coordinator's decisions of 2026-10-27).

The agent types in .claude/agents/ run this hook before each call of their tools:

    python3 python/agent_hook.py worker|reviewer|checker|vibe

Bash calls: the command must be one plain `python3 python/<script> <command> ...` from the role's list (ROLE_RULES). Shell operators
are refused only OUTSIDE quoted arguments (quote-aware, decision 3): ; | & ` < > a backslash, $( and ( ) unquoted, and a new line
unquoted. A quoted note may hold parentheses. Inside double quotes $( and a backtick are still refused (they expand).

Write and Edit calls (decision 2): a worker writes only /tmp/jsfg-hand-answers/<WHO>_*; a checker writes only its own log
agent/questions/*-check-<WHO>.md; a vibe reader writes only /tmp/jsfg-hand-answers/<WHO>_grades.txt (its own reading file, named in
its phase). WHO is the NAME of the agent's evidence session (agent_runs). A reviewer has no Write tool.

Anything else exits 2 with the reason on stderr (the model sees it). On the first call of each agent_id the hook records the agent in
agent_runs (agent_id, type, transcript path, the Claude session, and the gateway session once a command names one). Every refusal is
logged in refusals (check 'hook'). The hook fails closed. Tests: python/tests/test_agent_hook_2026_10_27.py.
"""
from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

# script -> the subcommands the role may run. Decision 4 (2026-10-27): the extra commands are kept and listed in guardrails.md.
DAEMON_ROLES = {'worker', 'reviewer', 'checker'}
ROLE_RULES = {
    'worker': {
        'daemon.py': {'call'},
        'evidence_gateway.py': {'view', 'items', 'update', 'receipts'},
        'files.py': {'read', 'write', 'replace', 'grep'},   # 2026-10-27: replace; 2026-10-29: grep (find a term without paging through it)
        'hand_score.py': {'add', 'update-check', 'search', 'kinds', 'support-sync'},   # 2026-10-27: support-sync moves support lines (no excerpt)
        'manual.py': {'seal', 'show', 'notes-check', 'begin'},   # 2.4.0: notes-check; 2026-10-27: begin (an agent starts its own session)
        'rubric/rubric_db.py': {'grade-new'},   # 2026-11-05 (the owner): the writer also grades the employer by the rubric, from the evidence it used (full_rerecord step 3b)
    },
    'reviewer': {
        'daemon.py': {'call'},
        'evidence_gateway.py': {'view', 'items', 'receipts'},
        'files.py': {'read', 'write', 'grep'},
        'ai_batch.py': {'release', 'fix', 'reask', 'discard', 'review'},
        'hand_score.py': {'view'},   # 2.0.0: the pack for context (no codes); the reviewer reads a held answer with review KEY
        'checker_holds.py': {'clear', 'list', 'show'},
        'manual.py': {'seal', 'show', 'begin'},
    },
    'checker': {
        'daemon.py': {'call'},
        'evidence_gateway.py': {'view', 'items'},
        'files.py': {'read', 'grep'},
        'checker_holds.py': {'hold', 'list', 'show'},
        'audits.py': {'next', 'verdict'},
        'ai_batch.py': {'review'},
        'manual.py': {'seal', 'show', 'begin'},
    },
    'vibe': {
        'files.py': {'read', 'write', 'grep'},
        'vibe/vibe_db.py': {'add'},
        'manual.py': {'seal', 'show'},
    },
}
SESSION_FREE = {('vibe/vibe_db.py', 'add')}   # the reader's filing names its reader, not a gateway session
WRITE_TOOLS = ('Write', 'Edit')
SECTION_FINDINGS = '/tmp/jsfg-hand-answers/{WHO}_findings_{SECTION}_r{ROUND}.jsonl'   # 1.7.0: a section check's only file
# 2.0.0: a chunk of a LARGE considered check writes its own file, {SECTION} being considered_cI (the chunk's section label)
WRITE_ROLES = ('worker', 'checker', 'vibe')   # decision 2: the reviewer has no file tool
WRITE_PATTERNS = {
    'worker': '/tmp/jsfg-hand-answers/{WHO}_*',
    'checker': str(ROOT / 'agent' / 'questions') + '/*-check-{WHO}.md',
    'vibe': '/tmp/jsfg-hand-answers/{WHO}_grades.txt',
}


class Refused(Exception):
    pass


def operator_problem(command: str) -> str | None:
    """The first shell operator OUTSIDE quoted arguments (decision 3), or None. Inside single quotes nothing is refused; inside double
    quotes only $( and a backtick are (they expand). Outside quotes: ; | & ` < > ( ) $( a backslash and a new line are refused."""
    state = None   # None, "'" or '"'
    i = 0
    n = len(command)
    while i < n:
        c = command[i]
        if state == "'":
            if c == "'":
                state = None
        elif state == '"':
            if c == '"':
                state = None
            elif c == '\\':
                i += 1   # the escaped character is part of the quoted text
            elif c == '`' or command.startswith('$(', i):
                return 'a command substitution (`...` or $(...)) is not allowed, even in double quotes: it runs a command'
        else:
            if c in ("'", '"'):
                state = c
            elif c == '\\':
                return 'a backslash outside quotes is not allowed'
            elif c in ';|&`<>()':
                return f'the command contains {c!r} outside quotes: a shell operator is not allowed (one plain command)'
            elif c == '$' and command.startswith('$(', i):
                return 'the command contains $( outside quotes: command substitution is not allowed'
            elif c in '\r\n':
                return 'a new line outside quotes is not allowed (one plain command)'
        i += 1
    return None


def parse(command: str) -> list[str]:
    problem = operator_problem(command)
    if problem:
        raise Refused(problem)
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError as error:
        raise Refused(f'the command does not parse ({error})')
    if len(tokens) < 3 or tokens[0] != 'python3' or not tokens[1].startswith('python/'):
        raise Refused('only `python3 python/<script> <command> ...` is allowed (no other interpreter, no -c, no other program)')
    return tokens


def decide(role: str, command: str, reader_of_agent, via_daemon: bool = False) -> str:
    """'' when COMMAND is allowed for ROLE, else the reason it is refused. READER_OF_AGENT() gives the NAME of the calling agent (its
    evidence session's who), used only for the vibe reader's filing (vibe_db.py add --reader must be its own NAME)."""
    tokens = parse(command)
    script = tokens[1][len('python/'):]
    subcommand = tokens[2]
    rules = ROLE_RULES.get(role)
    if rules is None:
        raise Refused(f'no such agent role {role!r}')
    if role in DAEMON_ROLES and not via_daemon and script != 'daemon.py' and '--session' in tokens:
        # 2026-10-30 (owner): agents call the pipeline through the daemon, never a Python process of their own
        raise Refused(
            f'REFUSED: do not run python3 yourself. You must not start a Python process. Call the pipeline only through the daemon: '
            f'python3 python/daemon.py call YOUR_SESSION -- python3 python/{script} <command> ... (the command you tried was: {command}). '
            'Every python3 command goes through the daemon, with your own session id.')
    if script == 'daemon.py':
        # 2026-10-30 (owner): the pipeline daemon runs a command for an agent. The command after `--` is checked here with the same
        # rules as a direct call, and the daemon checks it again for the session's role.
        if subcommand != 'call' or '--' not in tokens:
            raise Refused('daemon.py: only `daemon.py call TOKEN -- python3 python/<script> <command> ...` is allowed to an agent')
        inner = tokens[tokens.index('--') + 1:]
        return decide(role, shlex.join(inner), reader_of_agent, via_daemon=True)
    if 'vibe/' in script:
        # python/vibe/vibe_db.py add is the one vibe command a reader runs: its --reader is the reader's own NAME
        if role != 'vibe' or (script, subcommand) not in SESSION_FREE:
            raise Refused('python/vibe/ is closed to this agent (only a vibe reader files its own grades, vibe_db.py add)')
        if '--reader' not in tokens or tokens.index('--reader') + 1 >= len(tokens):
            raise Refused('vibe_db.py add needs --reader NAME (the reader\'s own name)')
        reader = tokens[tokens.index('--reader') + 1]
        if reader != reader_of_agent():
            raise Refused(f'vibe_db.py add --reader {reader!r}: a reader files only its own grades')
        return ''
    if script not in rules:
        raise Refused(f'{script} is not in the {role} allowlist')
    if subcommand not in rules[script]:
        raise Refused(f'{script} {subcommand}: the {role} role may run {script} {", ".join(sorted(rules[script]))} only')
    if script == 'manual.py' and subcommand not in ('seal', 'show', 'notes-check', 'begin'):
        raise Refused('manual.py: only `show`, `seal`, `notes-check` and `begin` are allowed to an agent (render is the coordinator\'s)')
    for token in tokens[3:]:
        if 'python/vibe' in token or 'vibe/' in token:
            sheet = token.startswith('python/vibe/sheets/') and token.endswith('.md') and '..' not in token
            if role == 'vibe' and script == 'files.py' and subcommand == 'read' and sheet:
                continue
            raise Refused(f'{token}: python/vibe/ is closed to this agent (a vibe reader reads its own sheet through files.py read)')
    if '--session' not in tokens and (script, subcommand) != ('manual.py', 'begin'):   # begin starts the session it would name
        raise Refused(f'{script} {subcommand} needs --session S (the agent\'s evidence session)')
    return ''


def decide_write(role: str, tool: str, file_path: str, reader_of_agent, facts=None) -> str:
    """'' when a Write or Edit of FILE_PATH is allowed for ROLE (decision 2), else the reason. The path must match the role's pattern
    for the calling agent's NAME, one path segment for the wildcard; a reviewer has no file tool. 1.7.0: a section_check session (its
    phase, read from the agent's session through FACTS) writes only its own findings file for its section and round."""
    from files import within
    if role not in WRITE_ROLES:
        raise Refused(f'the {role} role has no {tool} tool (its files are read through files.py)')
    who = reader_of_agent()
    if not who:
        raise Refused(f'{tool} refused: the agent has no evidence session yet (its first gated command names one)')
    if not file_path:
        raise Refused(f'{tool} needs a file_path')
    path = os.path.normpath(file_path if os.path.isabs(file_path) else os.path.join(ROOT, file_path))
    row = facts() if facts else None
    if row and row[1] == 'section_check':
        if role != 'checker' or not row[2] or row[3] is None:
            raise Refused(f'{tool} refused: a section_check session has no section or round on record')
        label = row[2] + (f'_c{row[4]}' if len(row) > 4 and row[4] else '')   # 2.0.0: a chunk's file is considered_cI
        pattern = SECTION_FINDINGS.replace('{WHO}', who).replace('{SECTION}', label).replace('{ROUND}', str(row[3]))
        if not within(pattern, path) or path != pattern:
            raise Refused(f'{tool} of {file_path} refused: a section check writes only {pattern} (manual 1.7.0)')
        return ''
    pattern = WRITE_PATTERNS[role].replace('{WHO}', who)
    if not within(pattern, path):
        raise Refused(f'{tool} of {file_path} refused: the {role} role may write only {pattern.replace(str(ROOT) + "/", "")}')
    return ''


def session_arg(tokens: list[str]) -> str | None:
    if '--session' in tokens:
        i = tokens.index('--session')
        if i + 1 < len(tokens):
            return tokens[i + 1]
    return None


def record(payload: dict, role: str, session: str | None) -> None:
    """The first call of each agent_id records it (agent_runs); later calls only keep its last time and fill a missing session."""
    import evidence_gateway as eg
    agent_id = str(payload.get('agent_id') or '')
    db = eg.connect()
    try:
        now = eg.now_ms()
        with db:
            row = db.execute('SELECT session FROM agent_runs WHERE agent_id = ?', (agent_id,)).fetchone()
            if row is None:
                db.execute('INSERT INTO agent_runs (agent_id, agent_type, role, transcript_path, claude_session, session, first_at_ms, last_at_ms) '
                           'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                           (agent_id, str(payload.get('agent_type') or ''), role, str(payload.get('transcript_path') or ''),
                            str(payload.get('session_id') or ''), session, now, now))
            else:
                db.execute('UPDATE agent_runs SET last_at_ms = ?, session = COALESCE(session, ?) WHERE agent_id = ?', (now, session, agent_id))
    finally:
        db.close()


def facts_of_agent(agent_id: str):
    """(who, phase, section, review_round, chunk) of the agent's evidence session (agent_runs.session, then sessions), or None (1.7.0;
    2.0.0 adds the chunk of a chunked considered check)."""
    def lookup():
        import evidence_gateway as eg
        db = eg.connect()
        try:
            row = db.execute('SELECT s.who, s.phase, s.section, s.review_round, s.chunk FROM agent_runs a JOIN sessions s ON s.session = a.session '
                             'WHERE a.agent_id = ?', (agent_id,)).fetchone()
        finally:
            db.close()
        return tuple(row) if row else None
    return lookup


def reader_of_agent(agent_id: str):
    """The NAME of the agent's evidence session (agent_runs.session, then sessions.who), or None when it has none yet."""
    def lookup() -> str | None:
        import evidence_gateway as eg
        db = eg.connect()
        try:
            row = db.execute('SELECT s.who FROM agent_runs a JOIN sessions s ON s.session = a.session WHERE a.agent_id = ?', (agent_id,)).fetchone()
        finally:
            db.close()
        return row[0] if row else None
    return lookup


def main(argv=None, stdin=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    role = (argv[0] if argv else '').strip()
    if role == 'vibe-reader':
        role = 'vibe'
    raw = (stdin or sys.stdin).read()
    try:
        payload = json.loads(raw or '{}')
    except ValueError:
        print('agent_hook refused: the hook input is not JSON', file=sys.stderr)
        return 2
    tool_input = payload.get('tool_input') or {}
    command = str(tool_input.get('command') or '')
    tool = payload.get('tool_name') or ''
    session = None
    try:
        if not payload.get('agent_id'):
            raise Refused('the call carries no agent_id: the hook runs for subagents only')
        try:
            tokens = shlex.split(command, posix=True) if command.strip() and tool == 'Bash' else []
        except ValueError:
            tokens = []
        session = session_arg(tokens) if tokens and tokens[0] == 'python3' else None
        try:
            record(payload, role, session)
        except Exception as error:   # the record is required: an unrecorded agent is refused
            raise Refused(f'the agent could not be recorded in the receipts database ({error})')
        lookup = reader_of_agent(str(payload.get('agent_id') or ''))
        if tool == 'Bash':
            reason = decide(role, command, lookup)
        elif tool in WRITE_TOOLS:
            reason = decide_write(role, tool, str(tool_input.get('file_path') or ''), lookup, facts_of_agent(str(payload.get('agent_id') or '')))
        else:
            raise Refused(f'the {role or "scoring"} agent has no {tool or "such"} tool here (Bash, or Write and Edit where its type allows them)')
        if reason:
            raise Refused(reason)
    except Refused as refused:
        message = f'agent_hook refused ({role}): {refused}'
        print(message, file=sys.stderr)
        log_refusal(session, command or str(tool_input.get('file_path') or tool), str(refused))
        return 2
    except Exception as error:   # an unexpected error refuses: the hook fails closed
        print(f'agent_hook refused ({role}): the hook failed ({error})', file=sys.stderr)
        return 2
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow',
                                             'permissionDecisionReason': 'an allowed ' + tool + ' call of the ' + role + ' role'}}))
    return 0


def log_refusal(session, command: str, reason: str) -> None:
    try:
        import evidence_gateway as eg
        eg.log_refusal(session, 'hook', '', '', f'{reason}: {command[:200]}')
    except Exception:   # the refusal itself is already printed; logging must not turn it into a pass
        pass


if __name__ == '__main__':
    sys.exit(main())
