"""Reach follows the figure (the owner, 2026-11-04: Thorn showed "Number: 3977" beside a Baseline Reach; "Level follows the figure").

The build (hand_score.build) used to raise Reach to the band of an answer's helped count only when the answer also had a
people-serving medal, so 241 stored answers hold a helped count (stored as `reach_number`) beside a lower Reach, which the
"accuracy: figures match levels" guardrail lists. Now the count sets Reach by its bands (REACH_FLOORS) whatever else the
answer holds, and this repairs the stored answers the same way, without asking a writer again: the level, its source (the
item the count was cited to) and its fact are written into the hand-answers overlay (server/data/hand_answers.json, bound to
the answer's savedAtMs, like medal_numbers.backfill), and the apply layer re-scores them.

    python3 python/reach_follow_figure.py            # dry run: the answers whose Reach is below their count's band
    python3 python/reach_follow_figure.py --apply    # writes the overlay

Only raises Reach (a count lowering a higher level stays the build's rule: a whole-employer count with a people-serving medal).
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
OVERLAY = ROOT / 'server' / 'data' / 'hand_answers.json'
DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'


def plan():
    """[(key, savedAtMs, old level, new level, source item, fact)] for the stored answers whose Reach is below their helped count's band."""
    import hand_score as hs
    import number_scan as ns
    import scorecard_v11 as v11
    helped = ns.latest_helped()
    skipped = plan.skipped = []
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=120)
    out = []
    for key, text in db.execute("SELECT employer_key, scorecard_json FROM scraped_employer_cache WHERE scorecard_json != ''"):
        h = helped.get(key)
        if not h or h.get('state') != 'counted' or not isinstance(h.get('people'), (int, float)) or h['people'] <= 0:
            continue
        level = hs.reach_from_people(h['people'])
        if not level:
            continue
        card = json.loads(text)
        impact = (card.get('answers') or {}).get('impact') or {}
        now = impact.get('reach')
        if now not in v11.MEDALS and now not in (None, 'none_found'):
            continue
        if v11.medal_rank(now if now in v11.MEDALS else 'none_found') >= v11.medal_rank(level):
            continue
        # The count's item must be one of the stored answer's evidence items: the ledger line may belong to another save of the
        # employer's answer, whose numbering differs (a cited item that is not there fails "every cited item exists").
        have = {src.get('n') for src in (card.get('sources') or [])}
        if h.get('item') not in have:
            skipped.append(key)
            continue
        scope = h.get('scope')
        stated = hs.helped_stated(h)
        if scope == 'part':
            stated = f'at least {stated}, one part of its work'
        out.append((key, card.get('savedAtMs'), now, level, h.get('item'), stated))
    db.close()
    return out


def main(apply=False):
    rows = plan()
    counts = {}
    for _, _, old, new, *_ in rows:
        counts[(old, new)] = counts.get((old, new), 0) + 1
    print(f'{len(rows)} stored answers have Reach below the band of their helped count ({len(plan.skipped)} left out: the count\'s item is not in the stored evidence):')
    for (old, new), n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f'  {old} -> {new}: {n}')
    for key, _, old, new, item, stated in rows[:6]:
        print(f'  e.g. {key}: {old} -> {new} ({stated}, item {item})')
    if not apply:
        print('Dry run: nothing written.')
        return
    overlay = json.loads(OVERLAY.read_text())
    written = 0
    for key, saved, old, new, item, stated in rows:
        entry = overlay['employers'].get(key)
        if entry is None or entry.get('savedAtMs') != saved:
            # An entry bound to an older save of the employer's answer is not applied (the layer ignores it), so it is replaced by
            # one for the answer stored now.
            entry = overlay['employers'][key] = {'savedAtMs': saved, 'answers': {}, 'why': {}}
        impact = entry['answers'].setdefault('impact', {})
        impact['reach'], impact['reach_source'], impact['reach_fact'] = new, item, stated
        written += 1
    OVERLAY.write_text(json.dumps(overlay, ensure_ascii=False))
    print(f'{written} overlay entries written (the apply layer re-scores them).')


if __name__ == '__main__':
    main('--apply' in sys.argv)
