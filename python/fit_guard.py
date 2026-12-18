"""No fit on a mixed pool (the owner, 2026-10-24: "Whenever we adopt a new pipeline, we must immediately update all questions to
use that pipeline, then re-balance the medals. Otherwise, medal balancing is useless against a mishmash of pipeline versions.").

The tools that write a fitted layer, medal points or the category balance into the live files (server/prompts/company_ai_v8/)
call `require_aligned(argv, what)` before writing (since 2026-11-03 it no longer refuses a mixed pool: fits read only newest-version answers via `restrict`). It runs the version census
(experiments/version_align_2026_10_24/census.py) in its strict form: every live answer must be on the newest version (every
question and token its type has today, recorded under the current recording rules), or listed in that census's allowance
file with a reason. Otherwise the tool stops with what blocks it. `--mixed-pool-ok` lets a staging-only experiment run on a
mixed pool (a stage's copy of the files, a notebook); it is never for a write that is adopted.

Every caller also gets the weights version's bump (python/pipeline_version.py WEIGHTS_VERSION; the owner, 2026-10-24: "which
post scoring medal weights did we apply after the fact?"): at exit, when the tool changed a live weight file (layer.json,
category_balance.json, display_layer.json), the weights version is raised, stamped into every weight file and exported to
the server. A staging write leaves the live files alone, so it bumps nothing.
"""
from __future__ import annotations

import atexit
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FLAG = '--mixed-pool-ok'


def _census():
    sys.path.insert(0, str(HERE / 'experiments' / 'version_align_2026_10_24'))
    import census
    return census


def blockers(census=None):
    """[(key, why)] of live answers off the newest version and not allowed (census.strict_blockers)."""
    census = census or _census()
    return census.strict_blockers()


_bump_registered = set()
# What require_aligned found when this process started: the census state each re-balance record carries (None: not checked).
_CENSUS = {'state': None}
REBALANCE_FILE = 'rebalance.json'
USER_FACING_FILES = ('category_balance.json', 'display_layer.json')


def minify(text):
    """The JSON text with whitespace outside strings removed (the same in RebalanceGuardrails.ts)."""
    out, in_string, escaped = [], False, False
    for ch in text:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch not in ' \t\r\n':
            out.append(ch)
    return ''.join(out)


def fingerprint(path):
    """sha256 of a weight file's JSON with its weightsVersion member removed and its whitespace ignored: unchanged by a stamp
    or a re-indent, changed by any weight (the re-balance records, rebalance.json, check the live files against it)."""
    import hashlib
    import re
    text = re.sub(r'"weightsVersion":"[^"]*",?', '', minify(Path(path).read_text(encoding='utf-8')), count=1)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def record_rebalances(changed, what, weights_version, root=None):
    """The re-balance records (rebalance.json beside the weight files; the owner, 2026-10-26: "we can assert that a medal
    re-balance did occur, and that then also the server can assert a follow up re-balance to user facing scores"). A fit that
    changed layer.json writes the medal record (its census state and the weights version it produced); a fit that changed
    category_balance.json or display_layer.json writes that file's user-facing record, against the medal fingerprint then live."""
    sys.path.insert(0, str(HERE))
    import datetime
    import json
    import pipeline_version
    d = pipeline_version.config_dir(root)
    path = d / REBALANCE_FILE
    rec = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    rec.setdefault('about', 'The re-balance records (python/fit_guard.py record_rebalances, written at exit of every fit that changed a '
                            'live weight file; RebalanceGuardrails.ts asserts them on the server). medal: layer.json\'s medal re-balance; '
                            'userFacing: category_balance.json and display_layer.json, each fitted against the medal fingerprint then live. '
                            'fingerprint: fit_guard.fingerprint (the file without its weightsVersion member and whitespace).')
    rec.setdefault('medal', None)
    rec.setdefault('userFacing', {})
    now = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
    census = dict(_CENSUS['state'] or {'aligned': False, 'blockers': None, 'check': 'not checked (no require_aligned)'})
    version = pipeline_version.VERSION
    if 'layer.json' in changed:
        rec['medal'] = {'at': now, 'what': what, 'pipelineVersion': version, 'weightsVersion': weights_version,
                        'fingerprint': fingerprint(d / 'layer.json'), 'census': census}
    medal = rec.get('medal')
    for name in USER_FACING_FILES:
        if name in changed and (d / name).exists():
            rec['userFacing'][name] = {
                'at': now, 'what': what, 'pipelineVersion': version, 'weightsVersion': weights_version,
                'fingerprint': fingerprint(d / name), 'census': census,
                'against': {'medalAt': medal.get('at') if medal else None,
                            'medalWeightsVersion': medal.get('weightsVersion') if medal else None,
                            'medalFingerprint': fingerprint(d / 'layer.json') if (d / 'layer.json').exists() else None}}
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    return rec


_bump_registered = set()


def bump_weights_at_exit(what):
    """Registers (once per `what`) the weights version's bump at exit, should this process change a live weight file; the
    fit's re-balance record is written with it (record_rebalances)."""
    if what in _bump_registered:
        return
    _bump_registered.add(what)
    sys.path.insert(0, str(HERE))
    import pipeline_version

    def bump():
        try:
            changed = pipeline_version.changed_weight_files()
            new = pipeline_version.bump_weights_if_changed(what, log=lambda line: print(line, file=sys.stderr))
            if new and changed:
                record_rebalances(changed, what, new)
                print(f'{what}: re-balance record written ({", ".join(changed)}; python/fit_guard.py, rebalance.json)', file=sys.stderr)
        except Exception as error:   # never hide the tool's own result; the weights test catches a missed bump
            print(f'{what}: bumping the weights version failed ({error}); run python3 python/pipeline_version.py bump-weights '
                  '--what "..."', file=sys.stderr)
    atexit.register(bump)


def require_aligned(argv=None, what='this fit', census=None):
    """Return when the pool is aligned (or FLAG is in argv); else raise SystemExit naming what blocks the write. Either way
    a live weight file this process then changes raises the weights version at exit (bump_weights_at_exit), with its
    re-balance record (what the census said at this start is written into it)."""
    argv = sys.argv[1:] if argv is None else argv
    if census is None:
        bump_weights_at_exit(what)
    if FLAG in argv:
        _CENSUS['state'] = {'aligned': False, 'blockers': None, 'mixedPool': True, 'check': f'skipped ({FLAG}, staging only)'}
        print(f'{what}: {FLAG}: writing on a mixed pool (staging only; never adopt this write)', file=sys.stderr)
        return
    # The owner, 2026-11-03: "the re-balance only affects the latest version in the pool & ignores everything else". A mixed pool
    # no longer stops a fit: the fit reads only the answers on the newest version (restrict / newest_keys), which keeps the
    # 2026-10-24 rule's point (never balance against a mishmash of versions) without waiting for every answer to be re-recorded.
    bad = blockers(census)
    _CENSUS['state'] = {'aligned': not bad, 'blockers': len(bad), 'latestOnly': True, 'check': 'census.py --check --strict; fit reads newest-version answers only'}
    if bad:
        print(f'{what}: {len(bad)} live answers are off the newest pipeline version; ignored (the fit reads only the newest-version answers)', file=sys.stderr)


def newest_keys(census_module=None):
    """Keys of the answers stamped with the newest pipeline version (the owner, 2026-11-03: "the latest version in the pool").
    Not the census's on_newest, which also needs every question answered and today's drycheck clean: 0 of the 3,722 answers
    stamped 9.129.0 passed that, so a fit would have had 75 employers to read."""
    census_module = census_module or _census()
    import pipeline_version
    return {k for k, r in census_module.census().items() if r['version'] == pipeline_version.VERSION}


def restrict(answers, keys=None):
    """answers (dict by key) limited to the newest-version keys; everything else is ignored by the fit."""
    keys = newest_keys() if keys is None else keys
    return {k: v for k, v in answers.items() if k in keys}
