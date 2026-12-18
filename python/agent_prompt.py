"""Versioned prompt templates for subagents (2026-10-26, the owner's approval: "versioned prompt templates").

    python3 python/agent_prompt.py list
    python3 python/agent_prompt.py render TEMPLATE --who NAME [--key KEY] [--dry-run] [--search-budget N]

Templates live in agent/prompts/: worker_full.md, worker_update.md, reviewer.md, checker.md. Their placeholders are {WHO}, {KEY}
and {SESSION}. `render` starts the session for the template's role (evidence_gateway.session_start records the template's name
and its sha256 with the session) and prints the filled prompt. Launch every subagent with exactly the text it prints: a session
whose template hash no longer matches the file (an abridged or hand-edited prompt, or an edited template) is refused by `add`,
`release` and the other gated commands (evidence_gateway.authorise).
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evidence_gateway as eg  # noqa: E402

PLACEHOLDER = re.compile(r'\{(WHO|KEY|SESSION)\}')


def placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(text))


def fill(text: str, who: str, key: str, session: str) -> str:
    """The template with its placeholders filled. Each placeholder is replaced once everywhere it occurs; nothing else is touched."""
    return PLACEHOLDER.sub(lambda m: {'WHO': who, 'KEY': key, 'SESSION': session}[m.group(1)], text)


def check_key(key: str) -> str:
    """A key goes into the prompt inside double quotes, so it may not hold a quote or a line break."""
    if '"' in key or '\n' in key or '\r' in key or not key.strip():
        raise SystemExit('--key must be the employer key as `next` printed it: no double quote, no line break, not empty')
    return key


def render(name: str, who: str, key: str = '', dry_run: bool = False, search_budget: int | None = None, tag: str | None = None) -> str:
    """Starts the session for template NAME and returns the prompt it was started with (the session id is in the text)."""
    if name not in eg.TEMPLATE_ROLE:
        raise SystemExit(f'no template {name!r}: one of {", ".join(sorted(eg.TEMPLATE_ROLE))} (agent_prompt.py list)')
    text = eg.template_path(name).read_text()
    # 2026-10-27 (O1): the generated templates carry a header line for the reader of the file; a prompt does not
    if text.startswith('GENERATED FROM agent/manual'):
        text = text.split('\n\n', 1)[1] if '\n\n' in text else text
    if 'KEY' in placeholders(text):
        if not key:
            raise SystemExit(f'template {name} needs --key KEY (the employer key, as `next` printed it)')
        key = check_key(key)
    role = eg.TEMPLATE_ROLE[name]
    session = eg.session_start(who, role, dry_run=dry_run, search_budget=search_budget, template=name, tag=tag)
    return fill(text, who, key, session)


def listing() -> str:
    lines = []
    for name, role in sorted(eg.TEMPLATE_ROLE.items()):
        path = eg.template_path(name)
        needs = ', needs --key' if 'KEY' in placeholders(path.read_text()) else ''
        lines.append(f'{name}: role {role}{needs}, sha256 {eg.template_sha(name)[:16]} ({path.name})')
    return '\n'.join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list')
    r = sub.add_parser('render', help='start the session and print the filled prompt')
    r.add_argument('template')
    r.add_argument('--who', required=True, help='the reader name (e.g. hk-9, RL12)')
    r.add_argument('--key', default='', help='the employer key (worker templates)')
    r.add_argument('--dry-run', action='store_true', help='a dry-run session: no paid search, add only with --dry-run')
    r.add_argument('--search-budget', type=int, default=None, help='paid searches the session may ask (default: worker 15, reviewer and checker 0)')
    r.add_argument('--tag', default=None, help='the run tag of the session (run_report.py --session-tag selects it)')
    args = parser.parse_args(argv)
    if args.command == 'list':
        print(listing())
    elif args.command == 'render':
        sys.stdout.write(render(args.template, args.who, args.key, args.dry_run, args.search_budget, tag=args.tag))
    return 0


if __name__ == '__main__':
    sys.exit(main())
