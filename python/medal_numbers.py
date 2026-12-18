"""N2, a number field beside every numeric medal (the owner, 2026-10-25: "for every medal that asks a numeric question, a number field
exists ... present and marked with a null"). The medals whose level is set by a number (numbers-first, python/number_levels.py,
medal_steps.py, hand_score.giving_reading and REACH_FLOORS) are NUMERIC_MEDALS; each answer holds `<question>_number` in impact:
the figure (people a year for Reach, dollars a year for Philanthropy, the counted yearly figure for Climate and Nature) or null.
null, not -1: the answers are JSON, which holds null (and the layer already reads null as "not answered").

    python3 python/medal_numbers.py list             # the numeric medals
    python3 python/medal_numbers.py backfill         # dry run: counts of real numbers vs null (what --apply would add)
    python3 python/medal_numbers.py backfill --apply # writes the fields into server/data/hand_answers.json (the overlay, bound to savedAtMs)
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
NUMERIC_MEDALS = {'reach': 'people reached a year (the helped count)', 'philanthropy': 'US dollars a year of giving',
                  'climate_solutions': 'the counted yearly figure (tonnes CO2e, MW, ...)', 'nature_protected': 'the counted yearly figure (hectares, animals)'}


def field(question):
    return f'{question}_number'


def figure_from_fact(question, fact, helped_count=None):
    """The number a numeric medal stands for: the helped count for Reach (when a count is on record), else the figure its fact
    states (the largest non-year number for Reach, Climate and Nature; the largest amount for Philanthropy whose fact reads as
    giving), or None. hand_score.build calls this for each new answer, so `add` and the backfill agree."""
    import number_scan as ns
    if question == 'reach' and isinstance(helped_count, (int, float)) and helped_count > 0:
        return float(helped_count)
    if not isinstance(fact, str):
        return None
    if question == 'philanthropy':
        import hand_score as hs
        reading = hs.giving_reading(fact)
        nums = [v for v, *_ in ns.numbers_in(fact)]
        return max(nums) if reading and nums else None
    nums = [full for _, full, year, _ in ns.stated(fact) if not year]
    return max(nums) if nums else None


def figure(question, card, helped=None):
    impact = (card.get('answers') or {}).get('impact') or {}
    return figure_from_fact(question, impact.get(f'{question}_fact'), (helped or {}).get('count'))


def backfill(apply=False):
    """Counts (and with apply, writes) the number fields. The overlay is read again right before the write (the coordinator
    may have written it during the scan), so the write only adds the fields and the window is one read and one write."""
    import number_scan as ns
    helped = ns.latest_helped()
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=60)
    pending = []   # (key, savedAtMs, {field: value})
    real = nulls = answers = 0
    for key, sj in db.execute("SELECT employer_key, scorecard_json FROM scraped_employer_cache WHERE scorecard_json != ''"):
        card = json.loads(sj)
        impact = (card.get('answers') or {}).get('impact') or {}
        new = {}
        for q in NUMERIC_MEDALS:
            if field(q) not in impact:
                v = figure(q, card, helped.get(key))
                new[field(q)] = v
                real += v is not None
                nulls += v is None
        if new:
            answers += 1
            pending.append((key, card.get('savedAtMs'), new))
    db.close()
    written = 0
    if apply:
        overlay = json.loads(OVERLAY.read_text())
        for key, saved, new in pending:
            entry = overlay['employers'].setdefault(key, {'savedAtMs': saved, 'answers': {}, 'why': {}})
            if entry.get('savedAtMs') == saved:
                impact_part = entry['answers'].setdefault('impact', {})
                fresh = {k: v for k, v in new.items() if k not in impact_part}
                impact_part.update(fresh)
                written += bool(fresh)
        OVERLAY.write_text(json.dumps(overlay, ensure_ascii=False))
    print(f'{answers} answers lack a number field; {real} real numbers, {nulls} nulls'
          + (f' ({written} overlay entries written)' if apply else ' (dry run)'))


if __name__ == '__main__':
    if sys.argv[1:2] == ['backfill']:
        backfill('--apply' in sys.argv)
    else:
        for q, what in NUMERIC_MEDALS.items():
            print(f'{q}: {field(q)} = {what}')
