"""Scores that are too low or too high are ADJUSTED, not regraded or rejected (the owner, 2026-11-25: "Modify the step 8 score invalidation rules: if a score is too low or too high, instead of re-grading it, just
adjust it up or down. Same with when the daemon receives a score that's too low or too high, instead of rejecting it, just adjust it").

One function, `adjust(key, g, ctx, ...)`, moves a score line's numbers the shortest way into what the go green scoring rules accept (the outlier rules, the chip counts by Impact, the QoL review-site anchor, the
exceptional-employer minimums), recomputes overall by the rubric formula (a grave cap stays) and the hide flag, and returns what it changed. Used in three places:
  - rubric_db.file_grades: a submitted line is adjusted before it is checked (the evidence proof, the scale of the numbers and the reason line are still judged by the filer);
  - rubric_rebalance.run: stored raw grades are adjusted in place before the re-balance, and the balanced numbers are adjusted again before they are stored and exported;
  - vet.gradeaudit: stored grades that break the chip / exceptional rules are adjusted instead of regraded.
Never touches the reason line, the summaries hash or the evidence proof.

    bash python/lean/dbc.sh py rubric/score_adjust.py dry     # how many stored grades would move, by rule
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python' / 'lean'))

CORE = re.compile(r"\b(lawsuit|sued|class action|settle[sd]?|settlement|fined|penalt\w*|violations?|indict\w*|convicted|pleaded guilty|fraud|whistleblow\w*|discriminat\w*|harass\w*|abuse[sd]?|deaths?|died|killed|fatal\w*|bankrupt\w*|misconduct|agreed to pay|admitted|ordered to pay)", re.I)
SERIOUS = re.compile(r"\b(lawsuit|sued|class action|settle[sd]?|settlement|fined|penalt\w*|violation\w*|indict\w*|convicted|pleaded guilty|fraud|whistleblow\w*|discriminat\w*|harass\w*|abuse[sd]?|deaths?|died|killed|fatal\w*|bankrupt\w*|investigat\w*|breach\w*|recall\w*|misconduct|agreed to pay|resolve[sd]? allegations|admitted|admissions ban|license\w*|revok\w*|suspend\w*|shut ?down|closure|clos(?:ed|ing) (?:its|the|down)|inspection\w*|citation\w*|ordered to pay)", re.I)
ORDINARY = re.compile(r"ordinary (business|employer)( row)?|row 55|baseline 55", re.I)
NOT_ORDINARY = re.compile(r"label ordinary|not (an )?ordinary|never|nothing notable|climate-solutions row|mission|charity row", re.I)


def _exceptional():
    try:
        return {e['key']: int(e.get('minOverall', 0)) for e in json.loads((ROOT / 'exceptionalEmployers.json').read_text()).get('employers', []) if not e.get('cappedBecause')}
    except Exception:
        return {}


def _chips(db):
    import rubric_categories as RC
    out = {}
    for k, c1, c2, c3 in db.execute('SELECT key, c1, c2, c3 FROM categories'):
        out[k] = RC.real_count([c1, c2, c3])
    return out


def context(db, qol=True):
    """What adjust() needs for the whole graded set: chip counts, the QoL targets the review-site audit names (employers off their anchor, unrated ones off 75), the exceptional minimums."""
    import rubric_db as _R
    ctx = {'chips': _chips(db), 'qol': {}, 'exceptional': _exceptional(), 'orgfloor': _R.org_floors()}      # rubric 1.7.0 (owner, 2026-12-01): Org is never under 60 with no lawsuit, never under 70 with no negative finding
    if qol:
        try:
            import qol_reviews as Q
            aud = Q.audit()
            for k in aud.get('off', {}):
                a = Q.anchor(k)
                if a:
                    ctx['qol'][k] = ('anchor', a[0], Q.tolerance(a[2]))
            for k in list(aud.get('unratedHigh', {})) + list(aud.get('unratedLow', {})):
                ctx['qol'][k] = ('unrated', 75, 0)
        except Exception as e:
            print('score_adjust: QoL audit failed:', str(e)[:120])
    return ctx


def texts_for(keys):
    """{key: (org, impact)} summaries of the employers named (the server cache), for the serious-matter rules."""
    out = {}
    try:
        import lean_db as L
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
        keys = list(keys)
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            for k, o, im in s.execute(f'SELECT employer_key, ai_summary, ai_impact_summary FROM scraped_employer_cache WHERE employer_key IN ({",".join("?" * len(part))})', part):
                out[k] = (o or '', im or '')
        s.close()
    except Exception:
        pass
    return out


def adjust(key, g, ctx, text=None, why=None, raw=False):
    """Mutates g ({impact, qol, org, overall, hide}) into what the scoring rules accept; returns [what was changed]. `text` = (org summary, impact summary) when known; `raw` applies the rules that read the raw grade."""
    import rubric_db as R
    notes = []
    i, q, o = int(g['impact']), int(g['qol']), int(g['org'])
    old_overall = g.get('overall')
    capped = isinstance(old_overall, int) and old_overall < R.formula(i, q, o)
    exc = ctx['exceptional'].get(key)
    i0, q0, o0 = i, q, o
    # absurd extremes
    i, q = max(15, min(99 if exc else 98, i)), max(15, min(98, q))
    o = min(98, o)
    # chips by Impact (the owner's chip rules): no real chip caps Impact at 60, one real chip at 50; three real chips never leave Impact at 40 or below
    real = ctx['chips'].get(key)
    if real is not None and not exc:
        if real < 1 and i > 60:
            i = 60
        elif real == 1 and i > 50:
            i = 50
        if i <= 40 and real >= 3:
            i = 41
    # the owner's chosen scoring rules that need no new fact (score_rules.py; only while its switch file exists): I17
    try:
        import score_rules as SR
        i, o, _sr = SR.apply_free(key, i, q, o, exceptional=bool(exc))
    except Exception:
        pass
    # QoL follows the review sites (or starts at 75 unrated)
    t = ctx['qol'].get(key)
    if t:
        q = t[1] if t[0] == 'unrated' else t[1] + max(-t[2], min(t[2], q - t[1]))
    # serious matters against the grade
    if text is not None and not exc:
        org_t, imp_t = text
        if o >= 90 and len(CORE.findall(org_t)) >= 6:
            o = 89
        if i >= 85 and len(CORE.findall(imp_t)) >= 5:
            i = 84
        if o <= 30 and not SERIOUS.search(org_t):
            o = 31
    fl = (ctx.get('orgfloor') or {}).get(key, 0)      # the Org floors (rubric 1.7.0, section 6): an employer whose summaries state no lawsuit is never under 60, no negative finding never under 70
    if fl and o < fl and not raw:      # only on the FINAL (balanced) grade: the floors are on the grade the site shows, never on the grader's raw number (that scale is stretched by the re-balance; fit_raw moves the raw up just enough)
        o = fl
    if not exc:
        if abs(i - q) >= 60:
            i = q + 59 if i > q else q - 59
        if o >= 85 and (q <= 30 or i <= 30):
            o = 84
        if raw and why and i >= 78 and ORDINARY.search(why) and not NOT_ORDINARY.search(why):
            i = 77
    # the owner's exceptional employers keep at least their minimum overall
    if exc:
        while R.formula(i, q, o) < exc and (i < 98 or o < 98):
            if i < 98:
                i += 1
            else:
                o += 1
    for name, a, b in (('impact', i0, i), ('qol', q0, q), ('org', o0, o)):
        if a != b:
            notes.append(f'{name} {a} -> {b}')
    f = R.formula(i, q, o)
    ov = min(f, old_overall) if capped and not (exc and f >= exc) else f
    if (i, q, o) == (i0, q0, o0) and isinstance(old_overall, int) and (abs(old_overall - f) <= 1 or capped):
        ov = old_overall      # nothing moved: the stored overall (within the filer's rounding of the formula) stays
    if exc and ov < exc:
        ov = max(ov, min(f, exc))
    hide = int(ov < 50 or i <= 40)
    if ov != old_overall:
        notes.append(f'overall {old_overall} -> {ov}')
    if g.get('hide') != hide:
        notes.append(f'hide {g.get("hide")} -> {hide}')
    g['impact'], g['qol'], g['org'], g['overall'], g['hide'] = i, q, o, ov, hide
    return notes


def adjust_one(key, g, cats=None, why=None):
    """A submitted line (rubric_db.file_grades): adjusted with just this employer's facts."""
    import rubric_categories as RC
    import qol_reviews as Q
    ctx = {'chips': {}, 'qol': {}, 'exceptional': _exceptional()}
    if cats is not None:
        ctx['chips'][key] = RC.real_count(cats)
    try:
        a = Q.anchor(key)
        reason = Q.qol_reason(why if why is not None else g.get('why'))
        q = g.get('qol')
        if a is None:
            if q is not None and ((q > 75 and not Q.PULL.search(reason)) or (q < 75 and not re.search(r'[+\-−]\s?\d', reason))):
                ctx['qol'][key] = ('unrated', 75, 0)
        elif q is not None and abs(q - a[0]) > Q.tolerance(a[2]) and not Q.PULL.search(reason):
            ctx['qol'][key] = ('anchor', a[0], Q.tolerance(a[2]))
    except Exception:
        pass
    text = texts_for([key]).get(key)
    return adjust(key, g, ctx, text, why if why is not None else g.get('why'), raw=True)


def adjust_stored(db, dry=False):
    """Adjust every stored raw grade of the current rubric version in place; returns {key: [notes]}. Grades keep their reason line, summaries hash and evidence proof."""
    import rubric_db as R
    ctx = context(db)
    rows = {k: {'impact': i, 'qol': q, 'org': o, 'overall': ov, 'hide': h, 'why': w} for k, i, q, o, ov, h, w in db.execute(
        'SELECT key, impact, qol, org, overall, hide, why FROM grades WHERE version = ?', (R.RUBRIC_VERSION,))}
    cand = [k for k, g in rows.items() if g['org'] >= 90 or g['impact'] >= 85 or g['org'] <= 30]
    texts = texts_for(cand)
    changed = {}
    for k, g in rows.items():
        before = (g['impact'], g['qol'], g['org'], g['overall'], g['hide'])
        notes = adjust(k, g, ctx, texts.get(k), g.get('why'), raw=True)
        if (g['impact'], g['qol'], g['org'], g['overall'], g['hide']) != before:
            changed[k] = notes
            if not dry:
                db.execute('UPDATE grades SET impact = ?, qol = ?, org = ?, overall = ?, hide = ? WHERE key = ? AND version = ?', (g['impact'], g['qol'], g['org'], g['overall'], g['hide'], k, R.RUBRIC_VERSION))
    if not dry:
        db.commit()
    return changed


def unfloor(db, dry=False):
    """One-off repair (2026-12-01): the first version of the Org floors raised the RAW Org grade of the employers under their floor to exactly 60 / 70, which the re-balance then stretched (median Org 91). The graders' own
    lines are still in python/rubric/work/*.jsonl: for every employer whose stored raw Org equals its floor, the grader's Org (the newest line filed for it) is put back when it is lower, then the other raw rules are applied
    again (no floor on the raw scale) and the overall and hide flag are recomputed. Returns {key: [notes]}."""
    import rubric_db as R
    work = HERE / 'work'
    org_of = {}
    for f in sorted(work.glob('*.jsonl'), key=lambda p: p.stat().st_mtime):
        try:
            for line in f.read_text().splitlines():
                if line.startswith('{'):
                    d = json.loads(line)
                    if 'key' in d and isinstance(d.get('org'), int):
                        org_of[d['key']] = d['org']
        except Exception:
            continue
    ctx = context(db)
    floors = ctx['orgfloor']
    ctx['orgfloor'] = {}      # no floor on the raw scale
    rows = {k: {'impact': i, 'qol': q, 'org': o, 'overall': ov, 'hide': h, 'why': w} for k, i, q, o, ov, h, w in db.execute(
        'SELECT key, impact, qol, org, overall, hide, why FROM grades WHERE version = ?', (R.RUBRIC_VERSION,))}
    cand = {k: g for k, g in rows.items() if floors.get(k, 0) and g['org'] == floors[k] and org_of.get(k, 999) < floors[k]}
    texts = texts_for(list(cand))
    changed = {}
    for k, g in cand.items():
        before = (g['impact'], g['qol'], g['org'], g['overall'], g['hide'])
        g['org'] = org_of[k]
        # the overall is the rubric formula of the restored numbers unless the stored one was capped below it (a grave cap stays)
        gg = dict(g)
        gg['overall'] = R.formula(g['impact'], g['qol'], g['org'])
        adjust(k, gg, ctx, texts.get(k), g.get('why'), raw=True)
        g.update({x: gg[x] for x in ('impact', 'qol', 'org', 'overall', 'hide')})
        changed[k] = [f'org {before[2]} -> {g["org"]} (the grader\'s own line)', f'overall {before[3]} -> {g["overall"]}']
        if not dry:
            db.execute('UPDATE grades SET impact = ?, qol = ?, org = ?, overall = ?, hide = ? WHERE key = ? AND version = ?', (g['impact'], g['qol'], g['org'], g['overall'], g['hide'], k, R.RUBRIC_VERSION))
    if not dry:
        db.commit()
    return changed


def adjust_balanced(bal, raw_why=None, db=None):
    """The balanced numbers {key: {impact, qol, org, overall, hide}} adjusted before they are stored and exported (the outlier rules read these)."""
    import rubric_db as R
    ctx = context(db or R.connect(), qol=False)
    cand = [k for k, g in bal.items() if g['org'] >= 90 or g['impact'] >= 85 or g['org'] <= 30]
    texts = texts_for(cand)
    n = 0
    for k, g in bal.items():
        before = (g['impact'], g['qol'], g['org'], g['overall'], g.get('hide'))
        adjust(k, g, ctx, texts.get(k), None, raw=False)
        if (g['impact'], g['qol'], g['org'], g['overall'], g.get('hide')) != before:
            n += 1
    n += _thorn_top(bal)
    return n


def _thorn_top(bal):
    """Thorn is the owner's reference for exceptional work: go green asserts it ranks in the top 1% of the board, so it is raised until its overall sits above the 100th best of the rest."""
    import rubric_db as R
    g = bal.get('thorn')
    if not g:
        return 0
    ranked = sorted((x['overall'] for k, x in bal.items() if k != 'thorn'), reverse=True)
    if len(ranked) < 120:
        return 0
    target = 99      # above every employer the formula caps at 98: go green asks for the top 1%; the absurd-extreme rule is reviewed for it in server/green/reviewed_outliers.json
    i, q, o = g['impact'], g['qol'], g['org']
    ov = g['overall']
    while R.formula(i, q, o) < target and (i < 99 or o < 98):
        if i < 99:
            i += 1
        else:
            o += 1
    f = R.formula(i, q, o)
    if f > ov:
        g['impact'], g['org'], g['overall'], g['hide'] = i, o, f, int(f < 50 or i <= 40)
        return 1
    return 0


def violations(bal, db=None):
    """{key: {category: target}} for the balanced numbers the scoring rules would move (what adjust_balanced used to change in place)."""
    import copy
    import rubric_db as R
    ctx = context(db or R.connect(), qol=False)
    cand = [k for k, g in bal.items() if g['org'] >= 90 or g['impact'] >= 85 or g['org'] <= 30]
    texts = texts_for(cand)
    work = {k: dict(g) for k, g in bal.items()}
    out = {}
    for k, g in work.items():
        adjust(k, g, ctx, texts.get(k), None, raw=False)
    _thorn_top(work)
    for k, g in work.items():
        d = {c: g[c] for c in ('impact', 'qol', 'org') if g[c] != bal[k][c]}
        if d:
            out[k] = d
    return out


def fit_raw(db, raw_grades, balance, tm, ts, st, passes=4):
    """The balanced numbers must stay a monotone function of the raw ones (go green: re-balance keeps order), so a score that is too low or too high is adjusted by moving its RAW
    grade to the value whose balanced grade the rules accept, then the balance is recomputed. Returns (raw, bal, params, moved)."""
    import rubric_db as R
    moved = 0
    for _ in range(passes):
        raw = raw_grades(db)
        bal, params = balance(raw, tm, ts, st)
        viol = violations(bal, db)
        if not viol:
            return raw, bal, params, moved
        for k, d in viol.items():
            g = dict(raw[k])
            for c, target in d.items():
                m, sd = st[c]
                if c == 'qol' or (k == 'thorn' and c == 'impact'):
                    best = target
                else:
                    base = round(m + sd * (target - tm) / ts)
                    best = None
                    for r in range(base - 8, base + 9):
                        b = int(min(100, max(0, R.half_up(tm + ts * (r - m) / sd))))
                        if c == 'impact' and r >= 90:
                            b = max(b, r)      # the exceptional rungs are absolute (rubric_rebalance.balance)
                        # a rule that RAISES a grade (a floor: the Org floors of rubric 1.7.0, 31, 41) needs a balanced grade AT LEAST the target, one that LOWERS it (a ceiling: 89, 84, 60, 50) AT MOST: the raw value is the nearest one on the right side (2026-12-01: the integer raw steps are about 2.5 balanced points apart, and the closest one used to land one under a floor)
                        cur_b = bal[k][c]
                        miss = (target - b if b < target else 0) if target > cur_b else (b - target if b > target else 0)
                        score = (miss * 100 + abs(b - target), abs(r - base))
                        if best is None or score < best[0]:
                            best = (score, r)
                    best = best[1]
                g[c] = int(max(0, min(100, best)))
            capped = g['overall'] < R.formula(raw[k]['impact'], raw[k]['qol'], raw[k]['org']) - 1      # one point of slack: a grader's rounding (corvallis clinic business office, 2026-12-02: 67 for a formula of 68) is not a grave cap
            f = R.formula(g['impact'], g['qol'], g['org'])
            g['overall'] = min(f, g['overall']) if capped else f
            g['hide'] = int(g['overall'] < 50 or g['impact'] <= 40)
            db.execute('UPDATE grades SET impact = ?, qol = ?, org = ?, overall = ?, hide = ? WHERE key = ? AND version = ?', (g['impact'], g['qol'], g['org'], g['overall'], g['hide'], k, R.RUBRIC_VERSION))
            moved += 1
        db.commit()
    raw = raw_grades(db)
    bal, params = balance(raw, tm, ts, st)
    return raw, bal, params, moved



def main():
    import rubric_db as R
    a = sys.argv[1:]
    if a and a[0] == 'dry':
        ch = adjust_stored(R.connect(), dry=True)
        from collections import Counter
        c = Counter(n.split(' ')[0] for v in ch.values() for n in v)
        print(len(ch), 'stored grades would move;', dict(c))
        for k, v in list(ch.items())[:8]:
            print('  ', k, v)
    elif a and a[0] == 'rules':      # the owner's chosen rules (rubricRuleChoices.json): what is implemented, what waits for the facts list, what the implemented ones would move on the balanced export
        import score_rules as SR
        g = json.loads((ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())
        g = g.get('grades', g)
        g = {k: v for k, v in g.items() if isinstance(v, dict) and 'impact' in v}
        st = SR.status(g)
        print(st['chosen'], 'chosen rules;', len(st['implemented']), 'implemented', st['implemented'], '; switch', 'ON' if st['switchOn'] else 'off (python/rubric/score_rules.on)')
        for rid, n in st['wouldMove'].items():
            print(' ', rid, 'would move', len(n), 'of', len(g), 'balanced grades; first:', n[:5])
        print(len(st['waiting']), 'wait for the facts list:', ', '.join(sorted(st['waiting'])))
    elif a and a[0] == 'apply':
        ch = adjust_stored(R.connect())
        print(len(ch), 'stored grades adjusted')
    elif a and a[0] == 'unfloor':      # one-off repair of the first Org-floor version (see unfloor); `unfloor dry` only counts
        ch = unfloor(R.connect(), dry=len(a) > 1 and a[1] == 'dry')
        print(len(ch), 'raw Org grades', 'would be put back' if len(a) > 1 and a[1] == 'dry' else 'put back', 'to the grader\'s own value')
        for k, v in list(ch.items())[:6]:
            print('  ', k, v)


if __name__ == '__main__':
    main()
