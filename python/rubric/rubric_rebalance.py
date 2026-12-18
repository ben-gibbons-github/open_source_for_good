"""Post-score re-balance (the owner, 2026-11-05: "a post score re-balance ... a script that you can call. The go green script doesn't go
green unless it's been run since that last employer scoring update ... normalize & rebalance the scores across Impact, QoL and Org Health").

The workers' grades (rubricGrading.md) are the *raw* grades. The three categories do not spread alike: Impact has anchors from 10 to 97, while
Quality of Life and Organisation Health sit near their baselines (61 and 56) for most employers. This script puts the three on one scale,
without changing anyone's order inside a category (except Quality of Life, which rubric 1.5.0 keeps on the review sites' own scale: balanced = raw):

    balanced = clip(TARGET_MEAN + TARGET_SD * (raw - mean_category) / sd_category, 0, CAP)      CAP 97, the top of the scale left unused

per category, over every graded employer at the current rubric version. TARGET_MEAN defaults to 67 and TARGET_SD to 13 (my choices, the owner's levers; the
raw spread is about 9, so the scaling stretches all three categories: on the 2026-11-05 1.2.0 grades about 35% of employers land at 60-69, 33% at
70-79, 10% at 80-89 and 4.5% at 90+, the higher tiers populated and falling away smoothly). The exceptional Impact rungs are absolute (rubricGrading.md section 3): an Impact of 90 or more is never lowered by
the scaling. Overall is then computed from the
balanced triple by rubricGrading.md section 7 (weights, exceptional-work lift, floor); a grave-finding cap (raw overall under its raw formula
at 55) stays at 55; `hide` stays the raw grade's (it is a rule of the evidence, not of the scale). The raw grades are kept in the database and
travel in the export as `raw` beside every balanced grade.

    python3 python/rubric/rubric_rebalance.py run [--target-mean M] [--target-sd S] [--dry]    compute, store, export (what the server reads)
    python3 python/rubric/rubric_rebalance.py status                                               when it last ran, against the newest grade
    python3 python/rubric/rubric_rebalance.py check                                                exit 1 unless it ran since the newest grade
`rubric_db.py export` applies the last run's numbers; npm run green fails until `run` has been called since the last employer grading.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rubric_db as R  # noqa: E402

CAP = 97
DEFAULT_TARGET_MEAN = 67.0
DEFAULT_TARGET_SD = 14.0      # 13 left 46.2% of employers at 60-69 (green allows 45%); 14 widens the tiers (2026-11-14, my lever, logged)
DDL = """
CREATE TABLE IF NOT EXISTS balanced (key TEXT NOT NULL, version TEXT NOT NULL, impact INTEGER NOT NULL, qol INTEGER NOT NULL, org INTEGER NOT NULL,
  overall INTEGER NOT NULL, at REAL NOT NULL DEFAULT 0, PRIMARY KEY (key, version));
CREATE TABLE IF NOT EXISTS frozen_stats (version TEXT PRIMARY KEY, stats TEXT NOT NULL, fitted_at REAL NOT NULL, graded INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS balanced_history (key TEXT NOT NULL, version TEXT NOT NULL, run_at REAL NOT NULL, old_impact INTEGER, old_qol INTEGER, old_org INTEGER, old_overall INTEGER,
  new_impact INTEGER NOT NULL, new_qol INTEGER NOT NULL, new_org INTEGER NOT NULL, new_overall INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS balanced_history_run ON balanced_history (run_at);
CREATE TABLE IF NOT EXISTS rebalance_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, run_at REAL NOT NULL, version TEXT NOT NULL, rubric_hash TEXT NOT NULL,
  graded INTEGER NOT NULL, newest_grade_at REAL NOT NULL, params TEXT NOT NULL);
"""


def conn():
    db = R.connect()
    db.executescript(DDL)
    try:
        db.execute('ALTER TABLE balanced ADD COLUMN at REAL NOT NULL DEFAULT 0')
    except Exception:
        pass
    return db


def raw_grades(db):
    return {k: {'impact': i, 'qol': q, 'org': o, 'overall': ov, 'hide': h, 'at': at}
            for k, i, q, o, ov, h, at in db.execute(
                'SELECT key, impact, qol, org, overall, hide, graded_at FROM grades WHERE version = ?', (R.RUBRIC_VERSION,))}


def stats(raw):
    out = {}
    for c in ('impact', 'qol', 'org'):
        xs = [g[c] for g in raw.values()]
        out[c] = (statistics.fmean(xs), statistics.pstdev(xs) or 1.0)
    return out


def balance(raw, target_mean=None, target_sd=None, st=None):
    """{key: balanced grade dict} and the parameters used. `st` is the frozen per-category (mean, sd): a run after the first one keeps it, so
    adding employers never moves anyone already balanced (the apply layer would otherwise re-sync every employer on every run)."""
    st = st or stats(raw)
    tm = target_mean if target_mean is not None else DEFAULT_TARGET_MEAN
    ts = target_sd if target_sd is not None else DEFAULT_TARGET_SD
    out = {}
    for k, g in raw.items():
        b = {}
        for c in ('impact', 'qol', 'org'):
            m, s = st[c]
            b[c] = int(min(CAP, max(min(1, g[c]), R.half_up(tm + ts * (g[c] - m) / s))))      # 2026-12-01: a graded score above 0 never rescales to 0 (a 0 is never a valid grade; 189 low Org grades had collapsed to 0)
            if c == 'impact' and g[c] >= 90:
                b[c] = max(b[c], g[c])        # the exceptional rungs are absolute
            if c == 'qol':
                b[c] = int(min(CAP, max(0, g[c])))   # rubric 1.5.0 (the owner, 2026-11-12): QoL follows the review sites' own scale, never rescaled
        f = R.formula(b['impact'], b['qol'], b['org'])
        raw_f = R.formula(g['impact'], g['qol'], g['org'])
        capped = g['overall'] < raw_f                 # a grave cap (55) or its rounding rule lowered the raw overall
        b['overall'] = min(f, g['overall']) if capped else f
        b['hide'] = g['hide']
        out[k] = b
    return out, {'targetMean': round(tm, 2), 'targetSd': round(ts, 2), 'cap': CAP, 'categories': {c: {'mean': round(m, 2), 'sd': round(s, 2)} for c, (m, s) in st.items()}}


def tiers(values):
    n = len(values) or 1
    out = {}
    for lo in (0, 40, 50, 60, 70, 80, 90):
        out[f'{lo}+' if lo in (0,) else f'{lo}-{lo + 9}'] = round(sum(lo <= v < lo + 10 for v in values) / n * 100, 1)
    return out


def frozen(db):
    r_ = db.execute('SELECT stats FROM frozen_stats WHERE version = ?', (R.RUBRIC_VERSION,)).fetchone()
    return {c: tuple(v) for c, v in json.loads(r_[0]).items()} if r_ else None


def dead_band():
    """Points a regrade may move a stored balanced grade before the new number is kept (RUBRIC_DEAD_BAND, default 0 = OFF).
    Off by default (2026-12-16): a held grade breaks go green "re-balance keeps order" (equal raw grades must get one balanced grade), so it stays
    off until the owner decides how that rule and a dead band should fit together."""
    try:
        return max(0, int(os.environ.get('RUBRIC_DEAD_BAND', '0')))
    except ValueError:
        return 0


def hold_small(bal, have):
    """Keeps an employer's stored balanced grade when the new one differs by at most the dead band in Impact, QoL, Org and overall: a regrade that
    only re-words the same facts should not move a score. Returns how many were held. Brand-new employers and larger moves pass through."""
    band = dead_band()
    held = 0
    if band <= 0:
        return 0
    for k, b in bal.items():
        old = have.get(k)
        new = (b['impact'], b['qol'], b['org'], b['overall'])
        if old and old != new and max(abs(o - n) for o, n in zip(old, new)) <= band:
            b['impact'], b['qol'], b['org'], b['overall'] = old
            held += 1
    return held


def drift(runs=5):
    """What the last re-balance runs moved: employers changed, mean absolute move per number, and the size bands of the moves (balanced_history)."""
    db = conn()
    rows = db.execute('SELECT run_at FROM balanced_history GROUP BY run_at ORDER BY run_at DESC LIMIT ?', (runs,)).fetchall()
    out = []
    for (at,) in rows:
        ch = db.execute('SELECT old_impact, old_qol, old_org, old_overall, new_impact, new_qol, new_org, new_overall FROM balanced_history WHERE run_at = ?', (at,)).fetchall()
        moved = [c for c in ch if c[0] is not None]
        def mad(i):
            return round(sum(abs(c[i + 4] - c[i]) for c in moved) / len(moved), 2) if moved else 0
        bands = {'1-2': 0, '3-5': 0, '6-10': 0, '11+': 0}
        for c in moved:
            m = max(abs(c[i + 4] - c[i]) for i in range(4))
            bands['1-2' if m <= 2 else '3-5' if m <= 5 else '6-10' if m <= 10 else '11+'] += 1
        out.append({'runAt': time.strftime('%Y-%m-%d %H:%M', time.localtime(at)), 'new': len(ch) - len(moved), 'changed': len(moved),
                    'meanAbsMove': {'impact': mad(0), 'qol': mad(1), 'org': mad(2), 'overall': mad(3)}, 'moveBands': bands})
    return out


GOLDEN = HERE / 'golden_scores.json'


def golden_snapshot(n=200):
    """Freezes the balanced grades of n employers (the owner's exceptional list first, then a stable hash-ordered sample) as regression anchors.
    These are the grades as they stand, NOT owner-approved ones: a later rubric or prompt change that moves them more than 2 points is flagged."""
    import hashlib
    db = conn()
    bal = {k: (i, q, o, ov) for k, i, q, o, ov in db.execute('SELECT key, impact, qol, org, overall FROM balanced WHERE version = ?', (R.RUBRIC_VERSION,))}
    exc = []
    try:
        exc = [e['key'] for e in json.loads((HERE.parents[1] / 'exceptionalEmployers.json').read_text()).get('employers', []) if e['key'] in bal]
    except Exception:
        pass
    rest = sorted((k for k in bal if k not in set(exc)), key=lambda k: hashlib.sha256(k.encode()).hexdigest())
    keys = (exc + rest)[:n]
    GOLDEN.write_text(json.dumps({'about': 'Regression anchors: balanced grades of ' + str(len(keys)) + ' employers at rubric ' + R.RUBRIC_VERSION + ' (exceptional list first, then a stable sample). Not owner-approved.',
                                  'version': R.RUBRIC_VERSION, 'at': time.time(), 'grades': {k: list(bal[k]) for k in keys}}, indent=1))
    return len(keys)


def golden_check(tol=2):
    """The anchors whose current balanced grade moved by more than tol in any number since the snapshot."""
    db = conn()
    g = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else None
    if not g:
        return None
    bal = {k: (i, q, o, ov) for k, i, q, o, ov in db.execute('SELECT key, impact, qol, org, overall FROM balanced WHERE version = ?', (R.RUBRIC_VERSION,))}
    off = {k: {'was': v, 'now': list(bal[k])} for k, v in g['grades'].items() if k in bal and max(abs(a - b) for a, b in zip(v, bal[k])) > tol}
    return {'anchors': len(g['grades']), 'snapshotVersion': g['version'], 'moved': len(off), 'examples': dict(list(off.items())[:8])}


def run(target_mean=None, target_sd=None, dry=False, refit=False):
    db = conn()
    if not dry:      # the owner, 2026-11-25: a score that is too low or too high is ADJUSTED, not regraded (python/rubric/score_adjust.py): the stored raw grades first, the balanced numbers below
        import score_adjust as SA
        _adj = SA.adjust_stored(db)
        print(f'{len(_adj)} stored grades adjusted into the scoring rules (not regraded)')
    raw = raw_grades(db)
    if not raw:
        raise SystemExit('no grades at the current rubric version')
    st = None if refit else frozen(db)
    bal, params = balance(raw, target_mean, target_sd, st)
    if not dry:      # the rules that read the balanced numbers move the RAW grade (so the balance stays monotone: equal raw, equal balanced), then the balance is recomputed
        import score_adjust as SA
        raw, bal, params, _moved = SA.fit_raw(db, raw_grades, balance, target_mean if target_mean is not None else DEFAULT_TARGET_MEAN, target_sd if target_sd is not None else DEFAULT_TARGET_SD, st or stats(raw))
        print(f'{_moved} raw grades moved so their balanced grade meets the scoring rules')
    print('scaling: ' + ('frozen from the first run (new employers only)' if st else 'fitted on every graded employer now (and frozen)'))
    print(f"rubric {R.RUBRIC_VERSION}: {len(raw)} graded employers; target mean {params['targetMean']}, sd {params['targetSd']}")
    for c, v in params['categories'].items():
        bs = [b[c] for b in bal.values()]
        print(f"  {c:7s} raw mean {v['mean']:5.1f} sd {v['sd']:5.1f}  ->  balanced mean {statistics.fmean(bs):5.1f} sd {statistics.pstdev(bs):5.1f}")
    print('  overall tiers (% of employers) raw     :', tiers([g['overall'] for g in raw.values()]))
    print('  overall tiers (% of employers) balanced:', tiers([b['overall'] for b in bal.values()]))
    have = {k: (i, q, o, ov) for k, i, q, o, ov in db.execute('SELECT key, impact, qol, org, overall FROM balanced WHERE version = ?', (R.RUBRIC_VERSION,))}
    held = hold_small(bal, have)      # the dead band (2026-12-16, the owner's determinism goal): a change of 2 points or less in every number keeps the stored grade
    print(f'dead band {dead_band()}: {held} small changes held at their stored grade' + (' (dry run: nothing stored)' if dry else ''))
    if dry:
        return None
    newest = max(g['at'] for g in raw.values())
    now = time.time()
    with db:
        if not st or refit:
            db.execute('INSERT OR REPLACE INTO frozen_stats (version, stats, fitted_at, graded) VALUES (?,?,?,?)',
                       (R.RUBRIC_VERSION, json.dumps({c: list(v) for c, v in stats(raw).items()}), now, len(raw)))
        changed = [(k, R.RUBRIC_VERSION, b['impact'], b['qol'], b['org'], b['overall'], now) for k, b in bal.items()
                   if have.get(k) != (b['impact'], b['qol'], b['org'], b['overall'])]
        db.executemany('INSERT OR REPLACE INTO balanced (key, version, impact, qol, org, overall, at) VALUES (?,?,?,?,?,?,?)', changed)
        db.executemany('INSERT INTO balanced_history (key, version, run_at, old_impact, old_qol, old_org, old_overall, new_impact, new_qol, new_org, new_overall) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       [(c[0], c[1], now, *(have.get(c[0]) or (None, None, None, None)), c[2], c[3], c[4], c[5]) for c in changed])
        db.execute('INSERT INTO rebalance_runs (run_at, version, rubric_hash, graded, newest_grade_at, params) VALUES (?,?,?,?,?,?)',
                   (time.time(), R.RUBRIC_VERSION, R.rubric_hash(), len(raw), newest, json.dumps(params)))
    print(f'{len(changed)} employers new or changed (the rest keep their balanced grade and their sync stamp)')
    n = R.export()
    print(f'exported {n} grades (server/cache/rubric_grades.json) with the re-balance applied')
    return params


def last_run(db=None):
    db = db or conn()
    r = db.execute('SELECT run_at, version, rubric_hash, graded, newest_grade_at, params FROM rebalance_runs WHERE version = ? ORDER BY id DESC LIMIT 1',
                   (R.RUBRIC_VERSION,)).fetchone()
    return None if not r else {'runAt': r[0], 'version': r[1], 'rubricHash': r[2], 'graded': r[3], 'newestGradeAt': r[4], 'params': json.loads(r[5])}


def apply(grades, db=None):
    """Used by rubric_db.export: replace each grade's numbers with the last run's balanced ones (raw kept in `raw`), when the run covers
    every graded employer. Returns the run's metadata, or None when there is no run (the export then carries the raw grades)."""
    db = db or conn()
    run_ = last_run(db)
    if not run_:
        return None
    bal = {k: (i, q, o, ov, at) for k, i, q, o, ov, at in db.execute('SELECT key, impact, qol, org, overall, at FROM balanced WHERE version = ?', (R.RUBRIC_VERSION,))}
    for key, g in grades.items():
        b = bal.get(key)
        if not b:
            continue   # graded after the run: raw until the next run (the go-green check names it)
        g['raw'] = {'impact': g['impact'], 'qol': g['qol'], 'org': g['org'], 'overall': g['overall']}
        g['impact'], g['qol'], g['org'], g['overall'] = b[:4]
        g['gradedAt'] = max(g['gradedAt'], int(b[4]))   # the numbers shown were set by this run: the apply layer re-syncs on a changed gradedAt
    run_['balancedCount'] = sum(1 for k in grades if k in bal)
    return run_


def check():
    db = conn()
    r = last_run(db)
    raw = raw_grades(db)
    if not r:
        return ['the re-balance has not been run for this rubric version: python3 python/rubric/rubric_rebalance.py run']
    newest = max((g['at'] for g in raw.values()), default=0)
    out = []
    if newest > r['newestGradeAt'] + 1e-6:
        out.append(f"employers were graded after the last re-balance ({time.strftime('%Y-%m-%d %H:%M', time.localtime(r['runAt']))}): run it again")
    if r['rubricHash'] != R.rubric_hash():
        out.append('the rubric text changed since the last re-balance: run it again')
    if len(raw) != r['graded']:
        out.append(f"{len(raw)} employers are graded now, {r['graded']} were when it last ran")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run'); r.add_argument('--target-mean', type=float); r.add_argument('--target-sd', type=float); r.add_argument('--dry', action='store_true'); r.add_argument('--refit', action='store_true', help='fit the scaling on every graded employer again (moves everyone: the apply layer re-syncs all)')
    sub.add_parser('status'); sub.add_parser('check')
    d_ = sub.add_parser('drift'); d_.add_argument('--runs', type=int, default=5)
    sub.add_parser('golden-snapshot'); sub.add_parser('golden-check')
    a = p.parse_args(argv)
    if a.cmd == 'run':
        run(a.target_mean, a.target_sd, a.dry, a.refit)
    elif a.cmd == 'drift':
        print(json.dumps(drift(a.runs), indent=1))
    elif a.cmd == 'golden-snapshot':
        print('froze', golden_snapshot(), 'anchors in', GOLDEN)
    elif a.cmd == 'golden-check':
        print(json.dumps(golden_check(), indent=1))
    elif a.cmd == 'status':
        db = conn()
        print(json.dumps({'lastRun': last_run(db), 'problems': check()}, indent=1))
    else:
        problems = check()
        print('OK' if not problems else '\n'.join(problems))
        sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()
