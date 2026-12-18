"""Every pipeline version in the search database, so the versions can be looked back through in one place (the owner,
2026-10-24: "log the details of every prompt version to the new searches database. Medals, searches, notes, and a thorough
spec").

For each version (python/pipeline_version.py's VERSION, found in the commit that set it):

    pipeline_versions   its date, commit, notes (its PIPELINE_VERSIONS.md line), medals (every medal question with its levels
                        and points), type questions, search settings (research.json: provider, query templates, limits),
                        how many searches ran under it and what they cost, and a generated spec in Markdown that also says
                        what changed from the version before
    version_files       a snapshot of the files that define it (scorecard, layer, type questions, category balance, the
                        model prompt, research settings, the hand scorers' brief and rules, the grading guides,
                        search_first.py and hand_score.py), each kept once by content (blobs)

    python3 python/search_db/search_db.py versions             # add every version not stored yet (safe to repeat)
    python3 python/search_db/search_db.py version 9.117.0      # print one version's spec
    python3 python/search_db/search_db.py version 9.117.0 --file agent/hand_score_brief.md   # a file as it was then

Searches carry the version they ran under (searches.pipeline_version): live ones from pipeline_version.FULL, older ones
from the version in force when they were asked.
"""
from __future__ import annotations

import bisect
import json
import re
import subprocess
import zlib
from pathlib import Path

CONFIG = 'server/prompts/company_ai_v8/'
FILES = [CONFIG + name for name in ('scorecard.json', 'layer.json', 'type_questions.json', 'category_balance.json',
                                    'display_layer.json', 'pipeline_version.json', 'research.json', 'schema.json', 'tray_wording.json', 'prompt.txt')] + [
    'agent/hand_score_brief.md', 'python/experiments/track_batch/pool_loop/loop16/chief_run_rules.md',
    'howToGradeEvidenceBased.md', 'howToVibeGrade.md', 'scoringGuide.md', 'scoringPipeline.md',
    'python/search_first.py', 'python/hand_score.py', 'python/pipeline_version.py', 'python/version_scopes.py', 'python/version_matrix.py']

SCHEMA = """
CREATE TABLE IF NOT EXISTS pipeline_versions (
    version TEXT PRIMARY KEY,
    sort_key TEXT NOT NULL,
    date TEXT,
    git_commit TEXT,
    committed_at TEXT,
    subject TEXT,
    notes TEXT,                 -- the version's PIPELINE_VERSIONS.md line
    medals TEXT,                -- JSON: [{key, owner, levels: [{name, points, medal}]}]
    type_questions TEXT,        -- JSON: type_questions.json as it was
    search_spec TEXT,           -- JSON: research.json's settings as they were
    spec TEXT,                  -- Markdown: everything above, plus the changes from the version before
    weights_version TEXT,       -- the post-scoring weights version in force (pipeline_version.WEIGHTS_VERSION, 2026-10-24);
                                -- '' for versions before weights were versioned
    scope TEXT,                 -- JSON: python/version_scopes.scope(version): which stored answers it can change (2026-10-24)
    update_matrix TEXT          -- JSON: python/version_matrix.rows() for the version: what it changed and how an older answer
                                -- is updated (backfill, token_fix, re_add, update_task, re_record, none)
);
CREATE TABLE IF NOT EXISTS blobs (hash TEXT PRIMARY KEY, size INTEGER NOT NULL, content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS version_files (version TEXT NOT NULL, path TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (version, path));
"""


def _git(repo, *args, binary=False):
    out = subprocess.run(['git', *args], cwd=repo, capture_output=True)
    return out.stdout if binary else out.stdout.decode('utf-8', 'replace')


def sort_key(version):
    major, minor, patch = (re.match(r'(\d+)\.(\d+)\.(\d+)', version).groups())
    return f'{int(major):04d}.{int(minor):05d}.{int(patch):05d}'


def version_commits(repo):
    """[(version, commit, committed_at, subject)], oldest first: the first commit that set each VERSION."""
    log = _git(repo, 'log', '--reverse', '--format=%H|%cI|%s', '-G', "^VERSION = '", '--', 'python/pipeline_version.py')
    seen, out = set(), []
    for line in log.splitlines():
        commit, at, subject = line.split('|', 2)
        found = re.search(r"^VERSION = '([^']+)'", _git(repo, 'show', f'{commit}:python/pipeline_version.py'), re.M)
        if found and found.group(1) not in seen and re.match(r'\d+\.\d+\.\d+$', found.group(1)):
            seen.add(found.group(1))
            out.append((found.group(1), commit, at, subject))
    return out


def notes_by_version(repo):
    """version -> (date, commit column, its line) from today's PIPELINE_VERSIONS.md (lines are never rewritten)."""
    out = {}
    for line in (repo / 'PIPELINE_VERSIONS.md').read_text().splitlines():
        found = re.match(r'^\|\s*(\d+\.\d+\.\d+)\s*\|([^|]*)\|([^|]*)\|', line)   # the commit column may be empty
        if found:
            out.setdefault(found.group(1), (found.group(2).strip(), found.group(3).strip(), line))
    return out


def _json_at(repo, commit, path):
    text = _git(repo, 'show', f'{commit}:{path}')
    try:
        return json.loads(text) if text.strip() else None
    except ValueError:
        return None


def medals_of(scorecard):
    if not scorecard:
        return []
    return [{'key': q.get('key'), 'owner': q.get('owner'),
             'levels': [{k: l.get(k) for k in ('name', 'points', 'medal') if k in l} for l in q.get('levels', [])]}
            for q in (scorecard.get('medals') or {}).get('questions', [])]


SEARCH_KEYS = ('profile', 'provider', 'mode', 'pricePerRequest', 'queryTemplates', 'objectives', 'maxResultsPerQuery',
               'maxChars', 'sectionSearches', 'publicRecords', 'governmentMaxChars', 'mattersFirst', 'dropNarrowReviews')


def search_spec_of(research):
    return {k: research[k] for k in SEARCH_KEYS if research and k in research}


def _type_list(types):
    """{type: [question keys]} from type_questions.json."""
    out = {}
    for name, entry in ((types or {}).get('types') or {}).items():
        qs = entry.get('questions') if isinstance(entry, dict) else entry
        out[name] = sorted(q.get('key') if isinstance(q, dict) else str(q) for q in (qs or []))
    return out


def spec_of(version, date, commit, subject, notes, medals, types, search, layer, balance, files, before, searches):
    lines = [f'# Pipeline {version}', '', f'- Date: {date or "?"}', f'- Commit: {commit or "?"} ({subject or ""})',
             f'- Searches asked under it: {searches[0]:,} (${searches[1]:,.2f})', '', '## Notes (PIPELINE_VERSIONS.md)', '',
             notes or '(no line)', '']
    if before:
        lines += ['## Changed from ' + before['version'], '']
        old_m = {m['key']: m for m in before['medals']}
        new_m = {m['key']: m for m in medals}
        for key in sorted(set(new_m) - set(old_m)):
            lines.append(f'- Medal question added: {key}')
        for key in sorted(set(old_m) - set(new_m)):
            lines.append(f'- Medal question removed: {key}')
        for key in sorted(set(new_m) & set(old_m)):
            if new_m[key]['levels'] != old_m[key]['levels']:
                lines.append(f'- Medal points or levels changed: {key}')
        old_t, new_t = _type_list(before['types']), _type_list(types)
        for t in sorted(set(new_t) | set(old_t)):
            added, removed = set(new_t.get(t, [])) - set(old_t.get(t, [])), set(old_t.get(t, [])) - set(new_t.get(t, []))
            if t not in old_t:
                lines.append(f'- Type added: {t}')
            if added:
                lines.append(f'- {t}: type questions added: {", ".join(sorted(added))}')
            if removed:
                lines.append(f'- {t}: type questions removed: {", ".join(sorted(removed))}')
        if search != before['search']:
            changed = sorted(k for k in set(search) | set(before['search']) if search.get(k) != before['search'].get(k))
            lines.append(f'- Search settings changed: {", ".join(changed)}')
        changed_files = sorted(p for p, h in files.items() if before['files'].get(p) != h)
        if changed_files:
            lines.append(f'- Files changed: {", ".join(changed_files)}')
        lines.append('')
    lines += ['## Medals', '', '| Question | Part | Levels (points) |', '|---|---|---|']
    for m in medals:
        lines.append(f'| {m["key"]} | {m["owner"]} | ' + ', '.join(f'{l.get("name")} {l.get("points")}' for l in m['levels']) + ' |')
    type_list = _type_list(types)
    lines += ['', f'## Type questions ({sum(len(v) for v in type_list.values())} across {len(type_list)} types)', '']
    for t, qs in sorted(type_list.items()):
        if qs:
            lines.append(f'- {t}: {", ".join(qs)}')
    if layer:
        typed = (layer.get('overall') or {}).get('typePoints') or {}
        lines += ['', '## Score layer', '', f'- Types with their own points: {len(typed)}']
        for part, block in (layer.get('scores') or {}).items():
            if isinstance(block, dict):
                rows = block.get('rows') or []
                lines.append(f'- {part}: {len(rows)} rows ({sum(1 for r in rows if isinstance(r, dict) and (r.get("types") or r.get("type")))} '
                             f'typed), intercept {block.get("intercept")}, scale {block.get("scale")}')
    if balance:
        lines += ['', '## Category balance', '', '```', json.dumps(balance, indent=1)[:4000], '```']
    lines += ['', '## Searches', '']
    for k, v in search.items():
        text = json.dumps(v, ensure_ascii=False)
        lines.append(f'- {k}: {text if len(text) < 600 else text[:600] + " ..."}')
    lines += ['', '## Files kept for this version', ''] + [f'- {p}' for p in sorted(files)]
    return '\n'.join(lines) + '\n'


def weights_version_at(repo, commit):
    """WEIGHTS_VERSION in the commit's python/pipeline_version.py ('' before 2026-10-24, when it began)."""
    found = re.search(r"^WEIGHTS_VERSION = '([^']+)'", _git(repo, 'show', f'{commit}:python/pipeline_version.py'), re.M)
    return found.group(1) if found else ''


def store_matrix(db, repo):
    """Each version's scope and update-matrix rows (the owner, 2026-10-24: a per-version update matrix), as the current
    python/version_scopes.py and version_matrix.py state them (they cover every version, past ones included)."""
    import sys
    sys.path.insert(0, str(Path(repo) / 'python'))
    import version_matrix
    import version_scopes
    cols = {row[1] for row in db.execute('PRAGMA table_info(pipeline_versions)')}
    for col in ('scope', 'update_matrix'):
        if col not in cols:
            db.execute(f'ALTER TABLE pipeline_versions ADD COLUMN {col} TEXT')
    rows = {}
    for r in version_matrix.rows():
        rows.setdefault(r['version'], []).append(r)
    for (version,) in db.execute('SELECT version FROM pipeline_versions').fetchall():
        if version.startswith('9.'):
            db.execute('UPDATE pipeline_versions SET scope = ?, update_matrix = ? WHERE version = ?',
                       (json.dumps(version_scopes.scope(version)), json.dumps(rows.get(version, [])), version))
    db.commit()


def store_versions(db, repo, log=print):
    db.executescript(SCHEMA)
    if 'weights_version' not in {row[1] for row in db.execute('PRAGMA table_info(pipeline_versions)')}:
        db.execute('ALTER TABLE pipeline_versions ADD COLUMN weights_version TEXT')
    have = {v for (v,) in db.execute('SELECT version FROM pipeline_versions')}
    notes = notes_by_version(repo)
    commits = version_commits(repo)
    previous = None
    added = 0
    for version, commit, at, subject in commits:
        files = {}
        for path in FILES:
            blob = _git(repo, 'rev-parse', f'{commit}:{path}').strip()
            if re.fullmatch(r'[0-9a-f]{40}', blob):
                files[path] = blob
        scorecard = _json_at(repo, commit, CONFIG + 'scorecard.json')
        types = _json_at(repo, commit, CONFIG + 'type_questions.json')
        research = _json_at(repo, commit, CONFIG + 'research.json')
        current = {'version': version, 'medals': medals_of(scorecard), 'types': types, 'search': search_spec_of(research), 'files': files}
        if version not in have:
            for path, blob in files.items():
                if not db.execute('SELECT 1 FROM blobs WHERE hash=?', (blob,)).fetchone():
                    content = _git(repo, 'cat-file', 'blob', blob, binary=True)
                    db.execute('INSERT INTO blobs VALUES (?,?,?)', (blob, len(content), zlib.compress(content, 6)))
                db.execute('INSERT OR REPLACE INTO version_files VALUES (?,?,?)', (version, path, blob))
            layer = _json_at(repo, commit, CONFIG + 'layer.json') if CONFIG + 'layer.json' in files else None
            balance = _json_at(repo, commit, CONFIG + 'category_balance.json') if CONFIG + 'category_balance.json' in files else None
            date, _col, line = notes.get(version, (at[:10], '', ''))
            weights = weights_version_at(repo, commit)
            spec = spec_of(version, date or at[:10], commit[:9], subject, line, current['medals'], types, current['search'],
                           layer, balance, files, previous, (0, 0.0))
            spec = spec.replace('\n- Searches asked', f'\n- Weights version: {weights or "(not versioned yet)"}\n- Searches asked', 1)
            db.execute('INSERT OR REPLACE INTO pipeline_versions (version, sort_key, date, git_commit, committed_at, subject, notes, '
                       'medals, type_questions, search_spec, spec, weights_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (version, sort_key(version), date or at[:10], commit, at, subject, line,
                        json.dumps(current['medals']), json.dumps(types), json.dumps(current['search']), spec, weights))
            db.commit()
            added += 1
        elif db.execute('SELECT weights_version IS NULL FROM pipeline_versions WHERE version=?', (version,)).fetchone()[0]:
            db.execute('UPDATE pipeline_versions SET weights_version=? WHERE version=?', (weights_version_at(repo, commit), version))
        previous = current
    # Versions numbered from their commits after the fact (8.0.0-8.24.1) have no VERSION commit: their notes alone.
    for version, (date, col, line) in notes.items():
        if version not in {v for v, *_ in commits} and not db.execute('SELECT 1 FROM pipeline_versions WHERE version=?', (version,)).fetchone():
            db.execute('INSERT INTO pipeline_versions (version, sort_key, date, git_commit, notes, spec) VALUES (?,?,?,?,?,?)',
                       (version, sort_key(version), date, col, line, f'# Pipeline {version}\n\n- Date: {date}\n- Commit: {col}\n\n## Notes\n\n{line}\n'))
            added += 1
    db.commit()
    store_matrix(db, repo)
    stamp_searches(db)
    log(f'{added} version(s) stored; {db.execute("SELECT count(*) FROM pipeline_versions").fetchone()[0]} in all')


def stamp_searches(db):
    """Each search's version: the one in force when it was asked (versions with a commit time), and each version's search
    count and spend written into its spec's line."""
    if 'pipeline_version' not in {r[1] for r in db.execute('PRAGMA table_info(searches)')}:
        db.execute('ALTER TABLE searches ADD COLUMN pipeline_version TEXT')
    timeline = sorted((at, v) for v, at in db.execute('SELECT version, committed_at FROM pipeline_versions WHERE committed_at IS NOT NULL'))
    times = [_utc(at) for at, _ in timeline]
    rows = db.execute("SELECT cache_key, asked_at FROM searches WHERE pipeline_version IS NULL AND asked_at IS NOT NULL").fetchall()
    updates = []
    for key, asked in rows:
        i = bisect.bisect_right(times, _utc(asked)) - 1
        if i >= 0:
            updates.append((timeline[i][1], key))
    db.executemany('UPDATE searches SET pipeline_version=? WHERE cache_key=?', updates)
    for version, count, cost in db.execute("""SELECT substr(pipeline_version, 1, instr(pipeline_version || '+', '+') - 1) v, count(*),
                                              coalesce(sum(cost), 0) FROM searches WHERE pipeline_version IS NOT NULL GROUP BY v""").fetchall():
        db.execute("UPDATE pipeline_versions SET spec = replace(spec, substr(spec, instr(spec, '- Searches asked under it:'), "
                   "instr(substr(spec, instr(spec, '- Searches asked under it:')), char(10))), ?) WHERE version=? AND instr(spec, '- Searches asked under it:') > 0",
                   (f'- Searches asked under it: {count:,} (${cost:,.2f})\n', version))
    db.commit()


def _utc(stamp):
    import datetime
    try:
        return datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone(datetime.timezone.utc).isoformat()
    except ValueError:
        return stamp


def show(db, version, path=None):
    if path:
        row = db.execute('SELECT b.content FROM version_files f JOIN blobs b ON b.hash=f.hash WHERE f.version=? AND f.path=?', (version, path)).fetchone()
        print(zlib.decompress(row[0]).decode('utf-8', 'replace') if row else f'{path}: not kept for {version}')
        return
    row = db.execute('SELECT spec FROM pipeline_versions WHERE version=?', (version,)).fetchone()
    print(row[0] if row else f'{version}: not stored (run `versions`)')
