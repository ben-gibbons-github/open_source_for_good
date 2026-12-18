"""The file broker for scoring agents (safeguards F2, the owner's approval 2026-10-27). Agents have one tool (Bash) and no file
tools, so every file a subagent reads or writes goes through here, under its role's permissions (agent/manual/permissions.json).

    python3 python/files.py read PATH --session S                 # prints the file (permitted for the session's role)
    python3 python/files.py read PATH --session S --page N        # prints one page: "page N of M", then the page (2.2.0-prep)
    python3 python/files.py write PATH --session S --from SOURCE  # copies SOURCE to PATH (both must be permitted)

2.2.0-prep: a work packet (/tmp/jsfg-hand-answers/NAME_packet.txt) is read page by page: pages of PAGE_SIZE characters (20,000), cut on
a line boundary; a whole-file read of a packet is refused. The page rule is code (PAGE_SIZE, pages), not the permission table.

Every request is logged in the receipts database (file_requests: session, reader, role, operation, path, granted or refused, why).
A refused request exits 1 with the rule. python/vibe/ is closed to every role except the vibe reader's own sheet, read only.
The coordinator's shell (no session) is refused: the coordinator's own files are not agents' files.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import evidence_gateway as eg  # noqa: E402

PERMISSIONS = ROOT / 'agent' / 'manual' / 'permissions.json'
VIBE_SHEETS = 'python/vibe/sheets/'
SCRATCH = '/tmp/jsfg-hand-answers/'
PAGE_SIZE = 20000   # 2.2.0-prep: characters per page of a work packet (cut on a line boundary)
PACKET_SUFFIX = '_packet.txt'


def pages(text: str, size: int = PAGE_SIZE) -> list:
    """TEXT cut into pages of at most SIZE characters, on line boundaries (a line longer than SIZE is cut at SIZE). The pages joined are
    the text. An empty text is one empty page."""
    if size < 1:
        raise ValueError('a page holds at least one character')
    out, current = [], ''
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            if current:
                out.append(current)
                current = ''
            out.append(line[:size])
            line = line[size:]
        if current and len(current) + len(line) > size:
            out.append(current)
            current = ''
        current += line
    if current or not out:
        out.append(current)
    return out


def is_packet(path: str) -> bool:
    """True for a work packet file: a NAME_packet.txt in the scratch folder."""
    full = os.path.normpath(path)
    return full.startswith(SCRATCH) and os.path.basename(full).endswith(PACKET_SUFFIX)


def permissions() -> dict:
    """The role table (the file is versioned with the manual; a missing or bad file refuses every request)."""
    try:
        return json.loads(PERMISSIONS.read_text())['roles']
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f'files.py: the permission table {PERMISSIONS} cannot be read ({error}); every request is refused')


def permissions_phases() -> dict:
    """The phase entries of the permission table (manual 1.6.0); a missing entry is an empty table, so every phase falls back to its role."""
    try:
        return json.loads(PERMISSIONS.read_text()).get('phases', {})
    except (OSError, ValueError, AttributeError):
        return {}


def normal(path: str) -> str:
    """The request's path as the permission patterns see it: absolute and normalised (no '..'), relative to the repository when it lies
    inside it."""
    full = os.path.normpath(os.path.join(ROOT, path) if not os.path.isabs(path) else path)
    if full.startswith(str(ROOT) + os.sep):
        return full[len(str(ROOT)) + 1:]
    return full


def within(pattern: str, path: str) -> bool:
    """True when PATH matches PATTERN, where '*' stays inside one path segment (fnmatch would let it cross a '/': a worker's
    "/tmp/jsfg-hand-answers/hk-1_*" matched "/tmp/jsfg-hand-answers/hk-1_../hk-2_x"). Other characters match themselves."""
    import re
    regex = '^' + '[^/]*'.join(re.escape(part) for part in pattern.split('*')) + '$'
    return re.match(regex, path) is not None


def _patterns(role_rules: dict, kind: str, who: str, subject: str, section: str = '', review_round: str = '') -> list[str]:
    """The role's patterns for KIND with the session's NAME, subject, section and round filled in (1.7.0: a section check's own file)."""
    fill = lambda p: (p.replace('{WHO}', who).replace('{SUBJECT}', subject)  # noqa: E731
                      .replace('{SECTION}', section or '{SECTION}').replace('{ROUND}', review_round or '{ROUND}'))
    return [fill(p) for p in role_rules.get(kind, [])]


def decide(role: str, who: str, subject: str, op: str, path: str, phase: str = '', section: str = '', review_round: str = '') -> tuple[bool, str]:
    """(granted, reason) for one request. python/vibe/ is refused unless the request is the vibe reader's own sheet (read only).
    A manual session with a phase that has its own entry under "phases" (manual 1.6.0: the verify phase reads the draft of another
    worker) is decided by that entry; every other session by its role."""
    rel = normal(path)
    if rel.startswith('python/vibe/') or rel == 'python/vibe':
        if role == 'vibe' and op == 'read' and rel.startswith(VIBE_SHEETS) and rel == f'{VIBE_SHEETS}{subject}.md' and subject:
            return True, 'the vibe reader\'s own sheet'
        return False, 'python/vibe/ is closed to agents (except the vibe reader\'s own sheet, read only)'
    if phase == 'verify' and op == 'write' and '_findings_' in rel:
        # 1.7.1 (the pilot: a verifier ran a missing section check itself): a verify session never writes a findings file.
        return False, 'a verify session never writes a findings file (manual 1.7.1: a verifier is never a section checker)'
    rules = permissions_phases().get(phase) or permissions().get(role)
    if rules is None:
        return False, f'no permissions for role {role}'
    if op not in ('read', 'write'):
        return False, f'unknown operation {op}'
    for pattern in _patterns(rules, op, who, subject, section, review_round):
        # 2.3.0 (9.128.4): a repository file named by its absolute path matches the same relative pattern as the relative spelling (normal()
        # strips the repository root); a worker's absolute read of agent/hand_score_brief.md was refused before this.
        if within(pattern, rel):
            return True, f'{op} matches {pattern}'
    return False, f'the {role} role may not {op} {rel} (agent/manual/permissions.json)'


def log(session, who, role, op, path, granted, reason) -> None:
    db = eg.connect()
    try:
        with db:
            db.execute('INSERT INTO file_requests (at_ms, session, who, role, op, path, decision, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       (eg.now_ms(), session, who, role, op, str(path), 'granted' if granted else 'refused', reason))
    finally:
        db.close()


def check(session: str | None, op: str, path: str, page: int | None = None) -> tuple[str, str, str]:
    """Checks one request for SESSION (the role, NAME and subject come from the gateway). Logs it. Returns (who, role, subject) or exits.
    2.2.0-prep: a packet is granted only as a page (PAGE given); a whole-file read of one is refused and logged."""
    if not session:
        raise SystemExit(f'files.py {op} refused: it needs --session S (the agents\' file requests are under their role)')
    db = eg.connect()
    try:
        row = db.execute('SELECT who, role, subject, phase, section, review_round FROM sessions WHERE session = ?', (session,)).fetchone()
    finally:
        db.close()
    if row is None:
        raise SystemExit(f'files.py {op} refused: {session} is no session (evidence_gateway.py session start, or manual.py render)')
    who, role, subject, phase = row[0], row[1] or '', row[2] or '', row[3] or ''
    section, review_round = (row[4] or ''), ('' if row[5] is None else str(row[5]))
    granted, reason = decide(role, who, subject, op, path, phase, section, review_round)
    if granted and op == 'read' and page is None and is_packet(path):
        granted, reason = False, 'a work packet is read page by page: add --page N (manual.py show prints the page count)'
    log(session, who, role, op, path, granted, reason)
    if not granted:
        raise SystemExit(f'files.py {op} refused for {role} {who}: {reason}')
    return who, role, subject


def read_text(session: str, path: str, page: int | None = None, page_size: int = PAGE_SIZE) -> str:
    """The file's text (PAGE None), or page PAGE of it: "page N of M" on its first line, then the page's text (2.2.0-prep)."""
    check(session, 'read', path, page=page)
    text = Path(path if os.path.isabs(path) else ROOT / path).read_text(encoding='utf-8')
    if page is None:
        return text
    if page_size < 1:
        raise SystemExit('files.py read: --page-size needs at least one character')
    parts = pages(text, page_size)
    if not 1 <= page <= len(parts):
        raise SystemExit(f'files.py read: page {page} is out of range (the file has {len(parts)} pages of {page_size} characters)')
    # 2026-10-27 (the owner's fail line, 20 cents an employer): a page printed to this session is not printed to it again while the file is
    # unchanged; it is already in the agent's context, and a repeat is billed on every later turn (lane 2: a writer read its packet twice).
    sha = hashlib.sha256(parts[page - 1].encode('utf-8')).hexdigest()
    db = eg.connect()
    try:
        seen = db.execute('SELECT 1 FROM pages_printed WHERE session = ? AND path = ? AND page = ? AND text_sha = ?',
                          (session, normal(path), page, sha)).fetchone()
        if seen:
            return (f'page {page} of {len(parts)}: printed to this session already, and the file is unchanged: it is above in your context '
                    f'(not printed again)\n')
        with db:
            db.execute('INSERT OR IGNORE INTO pages_printed (session, path, page, text_sha) VALUES (?, ?, ?, ?)', (session, normal(path), page, sha))
    finally:
        db.close()
    return f'page {page} of {len(parts)}\n' + parts[page - 1]


def grep_text(session: str, path: str, pattern: str, context: int = 2, max_matches: int = 40, ignore_case: bool = True) -> str:
    """2026-10-29 (the owner: "remove as many of the slowdown gates between agents as possible"): matching lines of PATH (with
    CONTEXT lines before and after), for a session permitted to read it, read whole or a packet page at a time (the same gate as
    `read`, but never forced into pages: a guide like scoringGuide.md is 26 pages, and a reviewer hunting one term had to page
    through all of them to find it). Logged as op 'grep'. Refused the same way `read` is when the path isn't permitted."""
    import re
    if not session:
        raise SystemExit('files.py grep refused: it needs --session S (the agents\' file requests are under their role)')
    db = eg.connect()
    try:
        row = db.execute('SELECT who, role, subject, phase, section, review_round FROM sessions WHERE session = ?', (session,)).fetchone()
    finally:
        db.close()
    if row is None:
        raise SystemExit(f'files.py grep refused: {session} is no session (evidence_gateway.py session start, or manual.py render)')
    who, role, subject, phase = row[0], row[1] or '', row[2] or '', row[3] or ''
    section, review_round = (row[4] or ''), ('' if row[5] is None else str(row[5]))
    granted, reason = decide(role, who, subject, 'read', path, phase, section, review_round)
    log(session, who, role, 'grep', path, granted, reason)
    if not granted:
        raise SystemExit(f'files.py grep refused for {role} {who}: {reason}')
    text = Path(path if os.path.isabs(path) else ROOT / path).read_text(encoding='utf-8')
    try:
        rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as error:
        raise SystemExit(f'files.py grep: {pattern!r} is not a valid pattern ({error})')
    lines = text.splitlines()
    hits = [i for i, line in enumerate(lines) if rx.search(line)]
    if not hits:
        return f'no match for {pattern!r} in {path} ({len(lines)} lines)\n'
    shown, out, last_end = hits[:max_matches], [], -1
    for i in shown:
        start, end = max(0, i - context), min(len(lines), i + context + 1)
        if start > last_end + 1:
            out.append('...' if out else '')
        for j in range(max(start, last_end + 1), end):
            out.append(f'{j + 1}: {lines[j]}')
        last_end = max(last_end, end - 1)
    more = f' ({len(hits) - max_matches} more match(es) not shown; narrow the pattern)' if len(hits) > max_matches else ''
    return f'{len(hits)} match(es) for {pattern!r} in {path}{more}:\n' + '\n'.join(filter(None, out)) + '\n'


def write_text(session: str, path: str, text: str) -> None:
    """Writes TEXT to PATH when the session's role may write it (the gateway's view --out uses this)."""
    check(session, 'write', path)
    target = Path(path if os.path.isabs(path) else ROOT / path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def replace_text(session: str, path: str, old: str, new: str) -> str:
    """2026-10-27 (the owner's goal, "simplify tool calls"): replaces the one occurrence of OLD in PATH by NEW, when the session's role may
    read and write PATH; refused when OLD is missing or occurs more than once. A verifier changes a line instead of writing the whole
    answer again for each fix (rr-lane18: three rewrites of about 11K characters)."""
    check(session, 'read', path)
    # 2026-10-28 (rr-lane91..95: eight verifiers could not add a support line: the hook refuses a line break in a command, and a "\n"
    # in --new was written literally): a backslash-n in --old or --new is a line break, so `--old "support: S3 ..." --new "support: S3
    # ...\nsupport: S4 [12] ..."` adds a line after an existing one
    old, new = old.replace('\\n', '\n'), new.replace('\\n', '\n')
    target = Path(path if os.path.isabs(path) else ROOT / path)
    text = target.read_text()
    count = text.count(old) if old else 0
    if count != 1:
        raise SystemExit(f'files.py replace: the old text occurs {count} times in {path} (it must occur exactly once): copy it exactly, '
                         f'with enough of the line to be unique')
    write_text(session, path, text.replace(old, new, 1))
    return f'replaced 1 occurrence in {path} ({len(old)} characters by {len(new)})'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    r = sub.add_parser('read')
    r.add_argument('path')
    r.add_argument('--session', required=True)
    r.add_argument('--page', type=int, default=None, help='2.2.0-prep: print only this page (1 to M); a packet is read this way')
    r.add_argument('--page-size', type=int, default=PAGE_SIZE, help=f'2.2.0-prep: characters per page (default {PAGE_SIZE})')
    g = sub.add_parser('grep', help='2026-10-29: matching lines of PATH with context, instead of paging through it to find a term')
    g.add_argument('pattern')
    g.add_argument('path')
    g.add_argument('--session', required=True)
    g.add_argument('--context', type=int, default=2, help='lines of context before and after each match (default 2)')
    g.add_argument('--max-matches', type=int, default=40, help='matches shown before the rest are counted, not printed (default 40)')
    g.add_argument('--case-sensitive', action='store_true')
    w = sub.add_parser('write')
    w.add_argument('path')
    w.add_argument('--session', required=True)
    w.add_argument('--from', dest='source', required=True, help='the file whose text is written to PATH (both must be permitted)')
    rp = sub.add_parser('replace', help='2026-10-27: replace the one occurrence of --old by --new in PATH (a line edit)')
    rp.add_argument('path')
    rp.add_argument('--session', required=True)
    rp.add_argument('--old', required=True)
    rp.add_argument('--new', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'replace':
            print(replace_text(args.session, args.path, args.old, args.new))
            return 0
        if args.command == 'read':
            sys.stdout.write(read_text(args.session, args.path, page=args.page, page_size=args.page_size))
        elif args.command == 'grep':
            sys.stdout.write(grep_text(args.session, args.path, args.pattern, context=args.context, max_matches=args.max_matches,
                                       ignore_case=not args.case_sensitive))
        else:
            check(args.session, 'read', args.source)   # the source must be readable by the same session
            text = (Path(args.source if os.path.isabs(args.source) else ROOT / args.source)).read_text()
            write_text(args.session, args.path, text)
            print(f'wrote {len(text)} characters to {args.path}')
    except FileNotFoundError as missing:
        print(f'files.py: no such file: {missing.filename}', file=sys.stderr)
        return 1
    except SystemExit as refused:
        if refused.code not in (None, 0):
            print(refused.code, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
