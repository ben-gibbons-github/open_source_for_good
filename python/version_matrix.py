"""The per-version update matrix (the owner, 2026-10-24: "create a per-version update matrix that signals which questions need
to be rescored so you don't have to rescore the entire employer each time. New version will most likely just add small
question bumps, so it's just about updating, not redoing from scratch.").

Each row: a version, one thing it changed (a question added or re-levelled, a token, a medal, a recording rule, a code rule),
which stored answers it applies to (writer, types, the condition) and how a stored answer recorded before it is UPDATED:

  backfill      a question-level read of the answer's own stored evidence (version_align_2026_10_24/bf.py: Haiku workers, a
                blind checker on every non-neutral answer), into the overlay; no re-record
  token_fix     a token in the stored compact set by code from the answer itself or the refusal's own words (sent= from the
                rating's band, the figures a numbers-first refusal names, safety=low_risk without an item dropped, a merged
                medal renamed, matter_tie cited to the grave matter's item), or by a Haiku read of one item (scope=whole|part),
                then a mechanical re-add of the answer's own compact (update.py)
  re_add        a code rule `add` applies changed its levels: a re-add of the unchanged compact (update.py)
  update_task   a worker re-answers ONLY the listed questions or lines from the evidence (stored, plus searches when the
                listed question needs them) and re-adds the merged compact (`hand_score.py update KEY`)
  re_record     a full re-record: the answer has nothing to merge into (no compact kept, or a model answer missing medal
                questions)
  none          weights, display and in-place versions: the server re-scores; nothing to update

For an answer recorded (or last updated) at version V, its update list = the matrix rows after V that apply to it, as the
census (python/experiments/version_align_2026_10_24/census.py) and today's checks on its stored compact (drycheck.py) find
them. Its class is the heaviest of its items (none < backfill < token_fix < re_add < update_task < re_record).

    python3 python/version_matrix.py             # the matrix (out: version_align_2026_10_24/out/update_matrix.md)
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import version_scopes as vs  # noqa: E402

ORDER = ('none', 'backfill', 'token_fix', 're_add', 'update_task', 're_record')

# drycheck.KINDS (a refusal of today's checks on a stored compact) -> how it is updated
KIND_UPDATE = {
    'helped scope=': 'token_fix', 'sent= band': 'token_fix', 'safety item': 'token_fix', 'matter_tie rule': 'token_fix',
    'merged medal': 'token_fix', 'numbers-first': 'token_fix',
    'type question': 'backfill', 'matter_tie': 'backfill',
    'helped: line': 'update_task', 'item section': 'update_task', 'legal matter': 'update_task', 'philanthropy': 'update_task',
    'reach': 'update_task', 'size floor': 'update_task', 'climate/nature ladder': 'update_task', 'item missing': 'update_task',
    'enforcement purpose': 'update_task', 'job_kind rule': 'update_task', 'other type': 'update_task', 'other rule': 'update_task',
    'summary wording': 'none',
    'helped unit': 'update_task', 'accolade medal': 'update_task', 'dpa criminal': 'update_task',
    'count medal': 'update_task',
}
KIND_ITEM = {'helped scope=': 'helped: scope=', 'sent= band': 'qol: sent=', 'safety item': 'qol: safety=', 'matter_tie rule': 'x: matter_tie',
             'merged medal': 'medals: accessibility', 'numbers-first': 'qol: review numbers (rate=, subsrc=, category ratings, comp=)',
             'helped: line': 'helped:', 'item section': 'x: a type question\'s cited item', 'legal matter': 'audit: legal / grav / status',
             'philanthropy': 'medals: philanthropy', 'climate/nature ladder': 'medals: climate_solutions / nature_protected',
             'size floor': 'audit: size=', 'item missing': 'a cited item', 'enforcement purpose': 'x: purpose_government_or_public_agency',
             'job_kind rule': 'x: job_kind / audit hiring=', 'matter_tie': 'x: matter_tie', 'type question': 'x: the type question',
             'helped unit': 'helped: (an event unit: visits, uses)', 'accolade medal': 'medals: the medal citing a ranking or accreditation',
             'dpa criminal': 'audit: legal_status (a DPA)'}
KIND_VERSION = {'helped scope=': '9.94.1', 'sent= band': '9.73.1', 'safety item': '9.73.1', 'matter_tie rule': '9.89.0',
                'merged medal': '9.35.0', 'numbers-first': '9.92.0', 'helped: line': '9.25.0', 'legal matter': '9.73.1',
                'philanthropy': '9.88.0', 'climate/nature ladder': '9.90.0', 'size floor': '9.98.1', 'matter_tie': '9.33.0',
                'item section': '9.35.0', 'enforcement purpose': '9.35.1', 'job_kind rule': '9.35.0', 'other type': '9.100.0',
                'helped unit': '9.127.0', 'accolade medal': '9.127.0', 'dpa criminal': '9.127.0'}
KIND_HOW = {'helped scope=': 'Haiku reads the count\'s quote and item: whole or part (a blind checker on whole)',
            'sent= band': 'code: the band of its own rate=', 'safety item': 'code: dropped to its default (no item shows it)',
            'matter_tie rule': 'code: alleged_or_pending cited to the grave matter\'s own item', 'merged medal': 'code: accessibility -> inclusive_workforce (kept if it already holds one)',
            'numbers-first': 'code: the figures the refusal names, from the cited page'}


def heavier(a, b):
    return a if ORDER.index(a) >= ORDER.index(b) else b


def rows():
    """The matrix: [{version, item, change, writer, types, update, how}] for every version's scoped changes (each rule of a
    version: its primary scope and its `also` parts; the recording rules of drycheck's KINDS belong to the primary part)."""
    out = []
    kinds_by_version = {}
    for kind, v in KIND_VERSION.items():
        kinds_by_version.setdefault(v, []).append(kind)
    for v, scope in vs.all_scopes().items():
        for index, s in enumerate(vs.parts(scope)):
            out.extend(_rows_of(v, s, kinds_by_version if index == 0 else {}))
    return out


def _rows_of(v, s, kinds_by_version):
    out = []
    k = s['kind']
    base = {'version': v, 'writer': s['writer'], 'types': ','.join(s['types']) if s['types'] else 'any'}
    if k in ('weights', 'display', 'in_place', 'model_ask', 'major') and k != 'major' and not s['fields'] and v not in kinds_by_version:
        return out
    if k == 'question' or k == 'model_ask':
        for f in s['fields']:
            out.append({**base, 'item': f, 'change': 'question added', 'update': 'backfill' if k == 'question' else 're_record',
                        'how': ('medal_numbers.py backfill --apply (code, the overlay)' if f.endswith('_number') else 'bf.py (overlay)')
                        if k == 'question' else 'asked of model answers'})
    elif k == 'record_judgement':
        out.append({**base, 'item': ','.join(s['fields']) or s['touches'], 'change': 'judgement rule (' + (s['touches'] or '') + ')',
                    'update': 'update_task' if s['touches'] != 'none' else 'none', 'how': s['note']})
    elif k == 'code_at_add':
        if 'impact_measurement' in s['fields'] and v == '9.127.0':
            out.append({**base, 'item': 'impact_measurement', 'change': 'code rule at add (a people count no longer sets it)',
                        'update': 're_add', 'how': 'update.py re-add: the derived bronze goes (drycheck "differs")'})
        else:
            out.append({**base, 'item': ','.join(s['fields']) or 'levels set by code', 'change': 'code rule at add', 'update': 're_add',
                        'how': 'update.py re-add (drycheck finds the answers whose levels change)'})
    elif k == 'major':
        out.append({**base, 'item': 'every question', 'change': 'new question set', 'update': 're_record', 'how': 'a full re-ask'})
    for kind in kinds_by_version.get(v, ()):
        out.append({**base, 'writer': 'hand', 'item': KIND_ITEM.get(kind, kind), 'change': 'recording rule (`add` refuses: ' + kind + ')',
                    'update': KIND_UPDATE[kind], 'how': KIND_HOW.get(kind, 'hand_score.py update: a worker re-answers the listed lines')})
    return out


def update_list(r, dc, kind_of):
    """[(item, update, version, detail)] for one census row `r` and its drycheck row `dc` (kind_of: drycheck.kind_of)."""
    out = []
    if r['writer'] == 'model':
        for q, s in r['gaps'].items():
            out.append((q, 'backfill' if s[0] == 'core' else 're_record', vs.question_since(q), s[1]))
        for x in r.get('stale_rules', ()):
            if x.startswith('judgement rule'):   # 9.120.0's grave rulings: a model answer has no compact to update
                v = x.split()[-1]
                out.append((','.join(vs.SCOPES[v]['fields']), 're_record', v, vs.SCOPES[v]['note']))
        return out
    if not dc or dc['status'] in ('nocompact', 'error'):
        return [('compact', 're_record', '', 'no compact kept to update' if not dc or dc['status'] == 'nocompact' else dc.get('why', ''))]
    for q, s in r['gaps'].items():
        if s[0] != 'token':
            out.append((q, 'backfill' if s[0] == 'core' else 'update_task', vs.question_since(q), s[1]))
    for _k, _v, _q, line in dc.get('refusals', []):
        kind, v, q = kind_of(line)
        upd = KIND_UPDATE.get(kind, 'update_task')
        if upd == 'none':
            continue
        if kind == 'numbers-first' and 'give' not in line:
            upd = 'update_task'
        out.append((q or KIND_ITEM.get(kind, kind), upd, v if v not in ('question', 'display') else vs.question_since(q) if q else '', line))
    if dc['status'] == 'differs':
        out.append(('levels set by code', 're_add', '', '; '.join(dc.get('diffs', [])[:6])))
    for x in r['stale_rules']:
        if x.startswith('judgement rule'):
            v = x.split()[-1]
            out.append((','.join(vs.SCOPES[v]['fields']), 'update_task', v, vs.SCOPES[v]['note']))
    return out


def answer_class(items):
    c = 'none'
    for _, u, _, _ in items:
        c = heavier(u, c)
    return c


def table():
    R = rows()
    lines = ['# Update matrix (python/version_matrix.py)', '', '| version | item | change | writer | types | update | how |', '|---|---|---|---|---|---|---|']
    for r in R:
        lines.append(f"| {r['version']} | {r['item']} | {r['change']} | {r['writer']} | {r['types'][:60]} | {r['update']} | {r['how'][:90]} |")
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    out = HERE / 'experiments' / 'version_align_2026_10_24' / 'out' / 'update_matrix.md'
    out.write_text(table())
    import collections
    print(len(rows()), 'rows;', dict(collections.Counter(r['update'] for r in rows())), '->', out)
