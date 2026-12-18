"""The weekly drift and fairness report (M, safeguards plan, the owner's approval 2026-10-27).

    python3 python/drift_report.py build      # writes agent/reports/drift_<YYYY-WW>.md and .json, records this run's snapshot

Drift: per organisation type, this run's evidence-score distribution (n, mean, median, sd, share under the live site's score floor)
against the latest snapshot from an earlier ISO week. The scorecards keep no history of their own, so every run records its snapshot
in server/cache/drift_history.sqlite (the first run is the baseline). A type whose mean of a category moved more than
guardrail_thresholds' drift_mean_points (seed 3) is flagged; only types with at least MIN_TYPE employers in both weeks are compared.

Fairness: employers of one organisation type with identical structured answers must have identical scores. The structured answers are
the scorecard's answers without their provenance (who answered) and source citations (*_source). A differing pair whose pipeline and
weights versions are the same fails the check; a differing pair across a version change is counted as explained by that change.

Read only, except the snapshot file and the seeded threshold row (INSERT OR IGNORE, as the server seeds it). The report holds
employer keys (the owner's report); the dashboard shows counts only.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import collections
import datetime as dt
import json
import math
import sqlite3
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import live_site  # noqa: E402  (under_floor: the live site's score floor, read in place)
import sqlite_retry  # noqa: E402

CACHE_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
HISTORY_DB = ROOT / 'server' / 'cache' / 'drift_history.sqlite'
REPORTS = ROOT / 'agent' / 'reports'
THRESHOLD_CHECK = 'drift_mean_points'
THRESHOLD_SEED = 3.0
THRESHOLD_REASON = 'owner 2026-10-27: weekly drift report'
MIN_TYPE = 30                  # agreement.py MIN_TYPE: fewer employers give a mean too unstable to compare
CATS = ('overall', 'impact', 'audit', 'qualityOfLife')   # audit is the organisation health score
LABEL = {'overall': 'Overall', 'impact': 'Impact', 'audit': 'Organisation health', 'qualityOfLife': 'Quality of life'}
PROVENANCE = ('answered_by', 'scored_by', 'verified_by')
PAIR_EXAMPLES = 20
EPS = 1e-9
SNAPSHOT_SQL = """
CREATE TABLE IF NOT EXISTS drift_runs (run_ms INTEGER PRIMARY KEY, week TEXT NOT NULL, at TEXT NOT NULL, employers INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS drift_scores (run_ms INTEGER NOT NULL, employer_key TEXT NOT NULL, org_type TEXT NOT NULL,
    overall REAL, impact REAL, audit REAL, qualityOfLife REAL, hidden INTEGER NOT NULL, PRIMARY KEY (run_ms, employer_key));
"""


def now_ms() -> int:
    return int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)


def iso_time(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def iso_week(ms: int) -> str:
    """ISO year and week, zero padded: 2026-44. Strings of this form sort in week order."""
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime('%G-%V')


def comb2(n: int) -> int:
    return n * (n - 1) // 2


def threshold(db_path: Path = CACHE_DB) -> float:
    """guardrail_thresholds' drift_mean_points. The seed row is inserted when the table exists and has no such row (INSERT OR IGNORE:
    a value the owner set is never overwritten). Without the table (a test database) the seed is used."""
    if not Path(db_path).exists():
        return THRESHOLD_SEED
    db = sqlite_retry.connect(db_path)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'guardrail_thresholds'").fetchone():
            return THRESHOLD_SEED
        db.execute("INSERT OR IGNORE INTO guardrail_thresholds (check_name, scope, value, reason, set_by, set_at) "
                   "VALUES (?, 'global', ?, ?, 'seed', ?)",
                   (THRESHOLD_CHECK, THRESHOLD_SEED, THRESHOLD_REASON, iso_time(now_ms())))
        db.commit()
        row = db.execute("SELECT value FROM guardrail_thresholds WHERE check_name = ? AND scope = 'global'", (THRESHOLD_CHECK,)).fetchone()
    finally:
        db.close()
    return float(row[0]) if row else THRESHOLD_SEED


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(float(value), 4)


def org_type(card: dict) -> str:
    """The organisation type the scorecard states (answers.impact.organisation_type: its level, or the value itself)."""
    value = ((card.get('answers') or {}).get('impact') or {}).get('organisation_type')
    if isinstance(value, dict):
        value = value.get('level')
    return str(value or 'unknown')


def structured(card: dict) -> str:
    """The scorecard's answers without provenance and source citations, as a canonical string: two employers are alike when these match."""
    out = {}
    for section, fields in (card.get('answers') or {}).items():
        if isinstance(fields, dict):
            out[section] = {k: v for k, v in fields.items() if not k.endswith('_source') and k not in PROVENANCE}
        else:
            out[section] = fields
    return json.dumps(out, sort_keys=True, ensure_ascii=False)


def load_employers(db_path: Path = CACHE_DB) -> list[dict]:
    """Every stored scorecard (scraped_employer_cache.scorecard_json), read in place: key, type, scores, version, structured answers."""
    db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=60)
    try:
        cols = {row[1] for row in db.execute('PRAGMA table_info(scraped_employer_cache)')}
        pipeline = "COALESCE(scorecard_pipeline_version, '')" if 'scorecard_pipeline_version' in cols else "''"
        weights = "COALESCE(scorecard_weights_version, '')" if 'scorecard_weights_version' in cols else "''"
        rows = db.execute(f"SELECT employer_key, scorecard_json, {pipeline}, {weights} FROM scraped_employer_cache "
                          "WHERE scorecard_json != ''").fetchall()
    finally:
        db.close()
    employers = []
    for key, raw, pipeline_v, weights_v in rows:
        try:
            card = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(card, dict):
            continue
        scores = card.get('scores') or {}
        values = {c: number(scores.get(c)) for c in CATS}
        employers.append({
            'key': key, 'type': org_type(card), 'scores': values,
            'hidden': bool(live_site.under_floor(values)),
            'version': f'{pipeline_v or "none"}|{weights_v or "none"}', 'structured': structured(card),
        })
    return employers


def stats(values: list) -> dict:
    n = len(values)
    if n == 0:
        return {'n': 0, 'mean': None, 'median': None, 'sd': None}
    return {'n': n, 'mean': round(statistics.fmean(values), 2), 'median': round(statistics.median(values), 2),
            'sd': round(statistics.stdev(values), 2) if n >= 2 else None}


def type_summary(employers: list[dict]) -> dict:
    """{type: {n, hidden_share, scores: {category: stats}}} from employers shaped like load_employers' rows."""
    by_type = collections.defaultdict(list)
    for e in employers:
        by_type[e['type']].append(e)
    out = {}
    for name, members in sorted(by_type.items()):
        out[name] = {
            'n': len(members),
            'hidden_share': round(sum(1 for m in members if m['hidden']) / len(members), 4),
            'scores': {c: stats([m['scores'][c] for m in members if m['scores'][c] is not None]) for c in CATS},
        }
    return out


def record_snapshot(history_path: Path, run_ms: int, employers: list[dict]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(history_path, timeout=60)
    try:
        db.executescript(SNAPSHOT_SQL)
        db.execute('INSERT OR REPLACE INTO drift_runs VALUES (?, ?, ?, ?)', (run_ms, iso_week(run_ms), iso_time(run_ms), len(employers)))
        db.execute('DELETE FROM drift_scores WHERE run_ms = ?', (run_ms,))
        db.executemany('INSERT INTO drift_scores VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       [(run_ms, e['key'], e['type'], e['scores']['overall'], e['scores']['impact'], e['scores']['audit'],
                         e['scores']['qualityOfLife'], int(e['hidden'])) for e in employers])
        db.commit()
    finally:
        db.close()


def previous_week_snapshot(history_path: Path, week: str):
    """(week, employer rows) of the latest snapshot taken in an earlier ISO week; (None, []) when there is none."""
    if not Path(history_path).exists():
        return None, []
    db = sqlite3.connect(f'file:{history_path}?mode=ro', uri=True, timeout=60)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'drift_runs'").fetchone():
            return None, []
        row = db.execute('SELECT run_ms, week FROM drift_runs WHERE week < ? ORDER BY run_ms DESC LIMIT 1', (week,)).fetchone()
        if not row:
            return None, []
        rows = db.execute('SELECT employer_key, org_type, overall, impact, audit, qualityOfLife, hidden FROM drift_scores WHERE run_ms = ?',
                          (row[0],)).fetchall()
    finally:
        db.close()
    employers = [{'key': k, 'type': t, 'scores': {'overall': o, 'impact': i, 'audit': a, 'qualityOfLife': q}, 'hidden': bool(h)}
                 for k, t, o, i, a, q, h in rows]
    return row[1], employers


def drift_flags(this: dict, last: dict, limit: float) -> list[dict]:
    """Categories whose mean moved more than LIMIT between the two weeks, for types with MIN_TYPE employers in both."""
    flags = []
    for name, row in this.items():
        prev = last.get(name)
        if not prev or row['n'] < MIN_TYPE or prev['n'] < MIN_TYPE:
            continue
        for c in CATS:
            now_mean, was_mean = row['scores'][c]['mean'], prev['scores'][c]['mean']
            if now_mean is None or was_mean is None:
                continue
            if abs(now_mean - was_mean) > limit + EPS:
                flags.append({'type': name, 'category': c, 'last_mean': was_mean, 'this_mean': now_mean,
                              'delta': round(now_mean - was_mean, 2), 'n_this': row['n'], 'n_last': prev['n']})
    return flags


def fairness(employers: list[dict]) -> dict:
    """Pairs of employers of one type with identical structured answers, and whether their scores agree."""
    groups = collections.defaultdict(list)
    for e in employers:
        groups[(e['type'], e['structured'])].append(e)
    out = {'groups': 0, 'pairs': 0, 'differing': 0, 'differing_same_version': 0, 'differing_version_change': 0, 'examples': []}
    for (name, _), members in sorted(groups.items(), key=lambda kv: kv[0][0]):
        g = len(members)
        if g < 2:
            continue
        out['groups'] += 1
        out['pairs'] += comb2(g)
        tuples = [tuple(m['scores'][c] for c in CATS) for m in members]
        versions = [m['version'] for m in members]
        same_tuple = sum(comb2(n) for n in collections.Counter(tuples).values())
        same_version = sum(comb2(n) for n in collections.Counter(versions).values())
        same_both = sum(comb2(n) for n in collections.Counter(zip(tuples, versions)).values())
        differing = comb2(g) - same_tuple
        differing_same = same_version - same_both
        out['differing'] += differing
        out['differing_same_version'] += differing_same
        out['differing_version_change'] += differing - differing_same
        if differing_same and len(out['examples']) < PAIR_EXAMPLES:
            ordered = sorted(zip(versions, tuples, members), key=lambda x: (x[0], x[1]))
            for (v1, t1, m1), (v2, t2, m2) in zip(ordered, ordered[1:]):
                if v1 == v2 and t1 != t2:
                    out['examples'].append({'type': name, 'a': m1['key'], 'b': m2['key'], 'version': v1,
                                            'scores_a': dict(zip(CATS, t1)), 'scores_b': dict(zip(CATS, t2))})
                    break
    out['status'] = 'ok' if out['differing_same_version'] == 0 else 'FAILED'
    return out


def build_report(employers: list[dict], last_week, last_employers: list[dict], limit: float, run_ms: int) -> dict:
    week = iso_week(run_ms)
    this = type_summary(employers)
    last = type_summary(last_employers) if last_week else {}
    notes = ['Hidden is under the live site\'s score floor (live_site.under_floor); red-flag hides are not counted here.',
             'Fairness compares the scores stored in scorecard_json; the structured answers exclude provenance and *_source citations.']
    if last_week is None:
        notes.insert(0, 'No earlier week is recorded in drift_history.sqlite: this run is the baseline, and next week\'s report compares with it.')
    types = []
    for name, row in this.items():
        prev = last.get(name)
        types.append({'type': name, **row, 'last': prev,
                      'delta': {c: (round(row['scores'][c]['mean'] - prev['scores'][c]['mean'], 2)
                                    if prev and row['scores'][c]['mean'] is not None and prev['scores'][c]['mean'] is not None else None)
                                for c in CATS}})
    flags = drift_flags(this, last, limit) if last_week else []
    return {'week': week, 'generatedAt': iso_time(run_ms), 'runMs': run_ms, 'employers': len(employers),
            'threshold': limit, 'minType': MIN_TYPE, 'comparedWith': last_week, 'types': types, 'flags': flags,
            'fairness': fairness(employers), 'notes': notes}


def fmt(value, digits=2) -> str:
    return '-' if value is None else f'{value:.{digits}f}'


def markdown(report: dict) -> str:
    lines = [f"# Drift and fairness report, {report['week']}", '',
             f"Generated {report['generatedAt']} from {report['employers']} stored scorecards. Compared with: "
             f"{report['comparedWith'] or 'nothing yet (baseline)'}. Flag threshold: a category mean moved more than "
             f"{report['threshold']:g} points (guardrail_thresholds drift_mean_points), types with at least {report['minType']} "
             'employers in both weeks.', '']
    lines += ['## Flags', '']
    if report['flags']:
        lines += ['| type | category | last week mean | this week mean | moved |', '|---|---|---|---|---|']
        lines += [f"| {f['type']} | {LABEL[f['category']]} | {fmt(f['last_mean'])} | {fmt(f['this_mean'])} | {f['delta']:+.2f} |"
                  for f in report['flags']]
    else:
        lines.append('No type moved beyond the threshold.' if report['comparedWith'] else 'No comparison yet.')
    fair = report['fairness']
    lines += ['', '## Fairness', '',
              f"Status: **{fair['status']}**. {fair['groups']} group(s) of one type with identical structured answers, "
              f"{fair['pairs']} pair(s) checked; {fair['differing_same_version']} pair(s) differ with the same pipeline and weights "
              f"versions (failures); {fair['differing_version_change']} differ across a version change (explained by it).", '']
    if fair['examples']:
        lines += ['Examples of failing pairs:', '']
        for ex in fair['examples']:
            lines.append(f"- {ex['type']}: {ex['a']} {ex['scores_a']} and {ex['b']} {ex['scores_b']} (version {ex['version']})")
        lines.append('')
    lines += ['## Types', '', '| type | n | hidden | ' + ' | '.join(f'{LABEL[c]} mean (sd)' for c in CATS) + ' |',
              '|---|---|---|' + '---|' * len(CATS)]
    for t in report['types']:
        cells = [f"{fmt(t['scores'][c]['mean'])} ({fmt(t['scores'][c]['sd'])})" for c in CATS]
        lines.append(f"| {t['type']} | {t['n']} | {t['hidden_share']:.0%} | " + ' | '.join(cells) + ' |')
    lines += ['', '## Notes', ''] + [f'- {n}' for n in report['notes']] + ['']
    return '\n'.join(lines)


def write_report(report: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"drift_{report['week']}.md"
    js = out_dir / f"drift_{report['week']}.json"
    md.write_text(markdown(report), encoding='utf-8')
    js.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    return md, js


def build(db_path: Path = CACHE_DB, history_path: Path = HISTORY_DB, out_dir: Path = REPORTS, run_ms: int | None = None) -> dict:
    run_ms = run_ms or now_ms()
    limit = threshold(db_path)
    employers = load_employers(db_path)
    last_week, last_employers = previous_week_snapshot(history_path, iso_week(run_ms))
    record_snapshot(history_path, run_ms, employers)
    report = build_report(employers, last_week, last_employers, limit, run_ms)
    write_report(report, out_dir)
    return report


def summary_lines(report: dict) -> list[str]:
    fair = report['fairness']
    lines = [f"drift report {report['week']}: {report['employers']} scorecards, {len(report['types'])} types, "
             f"compared with {report['comparedWith'] or 'nothing (baseline)'}, threshold {report['threshold']:g} points",
             f"  flags: {len(report['flags'])}"]
    lines += [f"    {f['type']} / {LABEL[f['category']]}: {fmt(f['last_mean'])} -> {fmt(f['this_mean'])} ({f['delta']:+.2f})"
              for f in report['flags']]
    lines.append(f"  fairness: {fair['status']}; {fair['pairs']} pair(s) of identical answers, {fair['differing_same_version']} "
                 f"differing with the same versions, {fair['differing_version_change']} across a version change")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    b = sub.add_parser('build', help='write agent/reports/drift_<YYYY-WW>.md and .json and record this run\'s snapshot')
    b.add_argument('--db', default=str(CACHE_DB))
    b.add_argument('--history', default=str(HISTORY_DB))
    b.add_argument('--out-dir', default=str(REPORTS))
    args = parser.parse_args(argv)
    if args.command == 'build':
        report = build(Path(args.db), Path(args.history), Path(args.out_dir))
        print('\n'.join(summary_lines(report)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
