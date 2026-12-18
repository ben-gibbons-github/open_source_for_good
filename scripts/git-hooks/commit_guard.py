"""Commit guard (the owner's approval, 2026-10-27, item 9; guardrails.md, "Git hooks"). Run by the hooks in this folder:

    pre-commit             refuses a commit that stages a protected path (below) unless its message will say why. Git gives the
                           message only to commit-msg, so the paths are written to .git (the pending file) for commit-msg to read.
    commit-msg FILE        refuses the commit when the pending file names protected paths and the message has no line
                           "Owner-approved: <quote or reason>"; and refuses a commit whose author or message says Claude but has no
                           "Co-Authored-By: Claude ..." trailer.

Protected paths: python/vibe/ data files (anything there but .py and .md), .claude/, agent/sentinel_approved_commits.txt,
agent/owner_signoffs.txt, server/data/hide_rules_lock.json (and data/hide_rules_lock.json), and CLAUDE.md. Git's --no-verify skips
hooks, so the sentinel's forbidden-commit check (python/sentinel.py) stays the second line.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PENDING_NAME = 'jsfg-guard-pending'
VIBE_DIR = 'python/vibe/'
VIBE_CODE = ('.py', '.md')
PROTECTED_PREFIXES = ('.claude/',)
PROTECTED_FILES = ('agent/sentinel_approved_commits.txt', 'agent/owner_signoffs.txt', 'server/data/hide_rules_lock.json',
                   'data/hide_rules_lock.json', 'CLAUDE.md')
OWNER_LINE = re.compile(r'^Owner-approved:\s*(\S.*)$', re.M)
CLAUDE_TRAILER = re.compile(r'^Co-Authored-By:\s*Claude\b', re.M | re.I)


def protected(path: str) -> bool:
    """True for a staged path a commit may not touch without the owner's approval."""
    if path in PROTECTED_FILES or path.startswith(PROTECTED_PREFIXES):
        return True
    if path.startswith(VIBE_DIR) and not path.endswith(VIBE_CODE):
        return True   # a data file under python/vibe/ (the vibe grades and ranks are never in git, and never deployed)
    return False


def forbidden(paths) -> list[str]:
    return sorted({p for p in paths if protected(p)})


def owner_approved(message: str) -> bool:
    """True when the message has a line `Owner-approved: <quote or reason>` with something after the colon."""
    return bool(OWNER_LINE.search(message or ''))


def claude_involved(message: str, env: dict) -> bool:
    """The author env or the message says Claude (the trailer is then required)."""
    text = ' '.join(env.get(k, '') for k in ('GIT_AUTHOR_NAME', 'GIT_AUTHOR_EMAIL', 'GIT_COMMITTER_NAME', 'GIT_COMMITTER_EMAIL'))
    return 'claude' in (text + ' ' + (message or '')).lower()


def check_message(message: str, pending: list[str], env: dict) -> list[str]:
    """Problems with a commit message given the pending protected paths and the author env. Empty when the commit may go ahead."""
    problems = []
    if pending and not owner_approved(message):
        problems.append('this commit touches protected paths (' + ', '.join(pending[:5]) + ') and its message has no line '
                        '"Owner-approved: <quote or reason>" (guardrails.md, "Git hooks"): the owner approves these changes, not an agent')
    if claude_involved(message, env) and not CLAUDE_TRAILER.search(message or ''):
        problems.append('the author or the message says Claude, but the message has no "Co-Authored-By: Claude ..." line (the attribution rule)')
    return problems


def git(*args: str) -> str:
    return subprocess.run(['git', *args], capture_output=True, text=True, check=False).stdout


def pending_file() -> Path:
    return Path(git('rev-parse', '--git-path', PENDING_NAME).strip() or '.git/' + PENDING_NAME)


def pre_commit() -> int:
    staged = [p for p in git('diff', '--cached', '--name-only').split('\n') if p]
    bad = forbidden(staged)
    path = pending_file()
    if bad:
        path.write_text('\n'.join(bad) + '\n')
        print(f'commit guard: this commit stages protected path(s): {", ".join(bad)}. Its message must say "Owner-approved: ..." '
              '(commit-msg checks it).', file=sys.stderr)
    elif path.exists():
        path.unlink()
    return 0


def commit_msg(message_file: str) -> int:
    message = Path(message_file).read_text(errors='replace')
    path = pending_file()
    pending = [p for p in path.read_text().split('\n') if p] if path.exists() else []
    problems = check_message(message, pending, dict(os.environ))
    if path.exists():
        path.unlink()
    if problems:
        for problem in problems:
            print(f'commit guard refused: {problem}', file=sys.stderr)
        return 1
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['pre-commit']:
        return pre_commit()
    if argv[:1] == ['commit-msg'] and len(argv) == 2:
        return commit_msg(argv[1])
    print('usage: commit_guard.py pre-commit | commit-msg FILE', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
