"""The scoring and summary pipeline's version, in Semantic Versioning 2.0.0 (the owner's ask, 2026-10-04). Its history,
one line per version, is PIPELINE_VERSIONS.md at the repository's root.

    MAJOR.MINOR.PATCH[-pre-release identifiers][+sub-identifiers]      e.g. 8.24.1+prompt8.scorecard7.research5

- MAJOR: the question set, the schema the model answers. Answers from different majors aren't comparable, and moving
  to a new major means asking every employer again (QUESTION_SETS). 8 was prompt 8.0 with scorecards v7-v10, each of which
  could read the last one's answers; 9 is scorecard v11's medals (2026-10-07), which can't read v10's. Answers keep prompt
  8.0's format and version (the server stores and gates on it); the scorecard sub-identifier names the question set.
- MINOR: an adopted change that can change an answer, a score, a summary or what the board shows for the same employer
  and evidence: a rule in code, a check, a scorecard refit, the research profile, the prompt's wording, a hiding rule.
- PATCH: a fix that makes the pipeline do what an existing rule already says (wrong matches, crashes, wording a rule
  missed).
- Pre-release identifiers mark a candidate under test that nothing publishes: 8.25.0-exp.1 for a notebook's or the
  yardstick's label, 8.25.0-rc.1 for a release candidate. SemVer orders them before 8.25.0.
- The sub-identifiers (SemVer build metadata) name the generations of the parts the version is made of: the prompt
  (server/prompts/company_ai_v8), the scorecard (python/scorecard.py's v7, exported for the server) and the research
  profiles (search_first's review_rich_v5). They don't order versions; tests/test_pipeline_version.py keeps them in step
  with the code.

Every answer python/ai_batch.py writes carries the version that wrote it (ai_batch_items.pipeline_version), and the
yardstick's records carry it too (agent/metrics.jsonl). Bump VERSION with every adopted change, in the same commit, and
add its line to PIPELINE_VERSIONS.md.

WEIGHTS_VERSION (the owner, 2026-10-24: "per employer post scoring weights version. Aka, which post scoring medal weights
did we apply after the fact?") versions the weights applied after the scorecard's own scoring: the score layer with its
typed rows (layer.json), the category balance (category_balance.json) and the display layer (display_layer.json), each
carrying it as `weightsVersion`. SemVer of its own: MAJOR a change in the files' shape the server reads differently, MINOR a
fit or edit that can move a score (every automatic bump), PATCH a change that moves none (wording, notes). Every fit tool
behind fit_guard bumps it when it has changed a live weight file (fit_guard.require_aligned registers the check at exit);
after a hand edit run `python3 python/pipeline_version.py bump-weights --what "..."`; tests/test_weights_version.py fails
when a weight file's hash moved and its weightsVersion did not. Both versions go to the server in
server/prompts/company_ai_v8/pipeline_version.json (`export`; written by every bump), which the server's dev-mode startup
check compares every stored scorecard's versions with (server/src/searching/scorecard/ScoringVersions.ts).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
from pathlib import Path

VERSION = '9.130.0'
WEIGHTS_VERSION = '1.9.0'
COMPONENTS = {'prompt': 8, 'scorecard': 11, 'research': 5}
# Each major's question sets (scorecard generations): a new major is a question set the last one's answers can't be read by.
QUESTION_SETS = {8: (7, 8, 9, 10), 9: (11,)}
FULL = VERSION + '+' + '.'.join(f'{name}{generation}' for name, generation in COMPONENTS.items())

SEMVER = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
                    r'(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?'
                    r'(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$')


def parse(version):
    """(major, minor, patch, pre-release identifiers, sub-identifiers) of a SemVer string; ValueError when it isn't one."""
    match = SEMVER.match(str(version or ''))
    if not match:
        raise ValueError(f'not a Semantic Version: {version!r}')
    major, minor, patch, pre, build = match.groups()
    return int(major), int(minor), int(patch), tuple((pre or '').split('.')) if pre else (), tuple((build or '').split('.')) if build else ()


def precedence(version):
    """A sort key in SemVer's order: sub-identifiers ignored, a pre-release before its release, numeric identifiers
    below alphanumeric ones."""
    major, minor, patch, pre, _ = parse(version)
    identifiers = tuple((0, int(part), '') if part.isdigit() else (1, 0, part) for part in pre)
    return major, minor, patch, 0 if pre else 1, identifiers


# ── The weights version: the post-scoring weight files, their stamp, the export the server reads ──────────────────────────
ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = Path('server') / 'prompts' / 'company_ai_v8'
WEIGHT_FILES = ('layer.json', 'category_balance.json', 'display_layer.json')
EXPORT_NAME = 'pipeline_version.json'
_FIELD = re.compile(r'"weightsVersion"\s*:\s*"([^"]*)"')
_LINE = re.compile(r"^WEIGHTS_VERSION = '([^']+)'$", re.M)


def config_dir(root=None):
    return Path(root or ROOT) / CONFIG_DIR


def file_weights_version(path):
    """The `weightsVersion` a weight file carries ('' without one): its first occurrence, which the stamp puts at the top."""
    found = _FIELD.search(Path(path).read_text(encoding='utf-8'))
    return found.group(1) if found else ''


def stamp_weight_file(path, version):
    """Writes `"weightsVersion": version` into a weight file's top level, as text (the rest of the file byte for byte)."""
    path = Path(path)
    text = path.read_text(encoding='utf-8')
    if _FIELD.search(text):
        text = _FIELD.sub(f'"weightsVersion": "{version}"', text, count=1)
    else:
        brace = text.index('{')
        text = text[:brace + 1] + f'"weightsVersion": "{version}", ' + text[brace + 1:]
    json.loads(text)   # still JSON
    path.write_text(text, encoding='utf-8')


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_export(root=None):
    path = config_dir(root) / EXPORT_NAME
    return json.loads(path.read_text()) if path.exists() else {}


def export(root=None, version=None, weights_version=None, note=None):
    """server/prompts/company_ai_v8/pipeline_version.json: the pipeline and weights versions the server compares stored
    scorecards with, and each weight file's hash as stamped (tests/test_weights_version.py reads them)."""
    d = config_dir(root)
    old = read_export(root)
    out = {'about': 'The pipeline version (python/pipeline_version.py VERSION) and the post-scoring weights version '
                    '(WEIGHTS_VERSION) for the server: ScoringVersions.ts stamps them on every saved scorecard and the dev '
                    "server's startup check compares them. Written by `python3 python/pipeline_version.py export` and every "
                    'weights bump; never edit by hand.',
           'version': version or VERSION, 'weightsVersion': weights_version or WEIGHTS_VERSION,
           'weightFiles': {name: file_hash(d / name) for name in WEIGHT_FILES if (d / name).exists()},
           'weightsNote': note if note is not None else old.get('weightsNote', '')}
    (d / EXPORT_NAME).write_text(json.dumps(out, indent=1, ensure_ascii=False) + '\n')
    return out


def changed_weight_files(root=None):
    """The weight files whose bytes differ from the hash the export recorded (or that carry another weightsVersion)."""
    d = config_dir(root)
    rec = read_export(root)
    hashes = rec.get('weightFiles') or {}
    return [name for name in WEIGHT_FILES if (d / name).exists()
            and (hashes.get(name) != file_hash(d / name) or file_weights_version(d / name) != rec.get('weightsVersion'))]


def next_version(version, level='minor'):
    major, minor, patch, _, _ = parse(version)
    return {'major': f'{major + 1}.0.0', 'minor': f'{major}.{minor + 1}.0', 'patch': f'{major}.{minor}.{patch + 1}'}[level]


def bump_weights(what, level='minor', root=None, source=None):
    """A new weights version: WEIGHTS_VERSION raised in this file (or `source`), every weight file stamped with it, the
    export rewritten with their hashes. Returns the new version."""
    global WEIGHTS_VERSION
    source = Path(source or __file__)
    text = source.read_text()
    current = _LINE.search(text).group(1)
    new = next_version(current, level)
    source.write_text(_LINE.sub(f"WEIGHTS_VERSION = '{new}'", text, count=1))
    if source.resolve() == Path(__file__).resolve():
        WEIGHTS_VERSION = new
    d = config_dir(root)
    for name in WEIGHT_FILES:
        if (d / name).exists():
            stamp_weight_file(d / name, new)
    note = f'{new} ({datetime.date.today().isoformat()}, pipeline {VERSION}): {what}'
    export(root, weights_version=new, note=note)
    return new


def bump_weights_if_changed(what, root=None, source=None, log=print):
    """Bumps the weights version (MINOR) when a live weight file changed since the export recorded it; None otherwise."""
    changed = changed_weight_files(root)
    if not changed:
        return None
    new = bump_weights(f'{what} (changed: {", ".join(changed)})', 'minor', root, source)
    log(f'weights version {new}: {what} changed {", ".join(changed)} (python/pipeline_version.py WEIGHTS_VERSION; '
        'server/prompts/company_ai_v8/pipeline_version.json)')
    return new


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='The pipeline and weights versions (see the module docstring).')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('export', help='write server/prompts/company_ai_v8/pipeline_version.json from VERSION and WEIGHTS_VERSION')
    bump = sub.add_parser('bump-weights', help='a new weights version after a hand edit of a weight file')
    bump.add_argument('--what', required=True, help='what changed in the weights')
    bump.add_argument('--level', choices=('major', 'minor', 'patch'), default='minor')
    sub.add_parser('status', help='the versions and any weight file changed without a bump')
    args = parser.parse_args()
    if args.command == 'export':
        out = export()
        print(f"pipeline {out['version']}, weights {out['weightsVersion']}: wrote {config_dir() / EXPORT_NAME}")
    elif args.command == 'bump-weights':
        print('weights version', bump_weights(args.what, args.level))
    else:
        rec = read_export()
        print(f'pipeline {VERSION} (exported {rec.get("version")}), weights {WEIGHTS_VERSION} (exported {rec.get("weightsVersion")})')
        print('changed without a bump:', ', '.join(changed_weight_files()) or 'none')
