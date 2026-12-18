"""The re-balance, fitted from the published v11 scorecards (the owner's list, 2026-10-08: "after we're done with all this
experimentation, re-balance all the scores so that they're all reasonable"). 8.46.0's and 9.4.0's fits as one command, to
run again whenever a re-ask changes the answers:

    python3 python/rebalance.py              # the fit, and how far it would move the shown scores (writes nothing)

The rule (8.46.0, "one rank shows one number in every score"), on the employers the live site shows (no red flag:
live_site.hide_reasons), from the scores as shown with today's knots:
  - Org Health and Quality of Life: knots at their raw 10th, 25th, 50th, 75th, 90th and 97th percentiles, each sent to the
    shown scores' average at that percentile; 0 and 100 stay. Below the median the average is of these two alone: Impact
    sits at 65 there by design (no harm, no medal), so counting it would pull their low end toward 65 a little more at
    every re-fit.
  - Impact (9.4.0): 65 and below stay. Each raw value above 65 that 5 or more employers share is matched at its mid-rank
    to the average of Org Health's and Quality of Life's shown numbers at that rank, and knots are kept at raw 66, 68, 70,
    73, 77 and 82, straight lines between and on to 100.
The knots live in scorecard.py (v10's REBALANCE: Org Health and Quality of Life) and scorecard_v11.py (IMPACT_REBALANCE);
export_scorecard.py writes them to the server's scorecard.json, and the server re-scores stored scorecards at startup."""
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
import collections
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent / 'server'
CACHE_DB = SERVER / 'cache' / 'scraped_jobs.sqlite'
RAW_TOOL = HERE / 'experiments' / 'tools' / 'v11_scores_raw.mts'
SCORES = ('audit', 'qualityOfLife', 'impact')
PERCENTILES = (10, 25, 50, 75, 90, 97)
IMPACT_AT = (66, 68, 70, 73, 77, 82)
MIN_SHARED = 5


def through(values, knots):
    """Values through re-balance knots (scorecard_v11.rebalanced, CompanyScorecard.ts): straight lines between them."""
    xs, ys = zip(*knots)
    return np.interp(np.asarray(values, dtype=float), xs, ys)


def published(db_path=CACHE_DB):
    """({key: v11 answers the server stored}, {key: whether the live site hides it for a red flag})."""
    import live_site
    db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=60)
    cards = {}
    for key, text in db.execute("SELECT employer_key, scorecard_json FROM scraped_employer_cache WHERE scorecard_json != ''"):
        card = json.loads(text)
        if card.get('scorecardVersion') == 'v11' and card.get('answers'):
            cards[key] = card['answers']
    latest = {}
    for key, answer, prompt, at in db.execute("SELECT key, answer, prompt, answered_at_ms FROM ai_batch_items WHERE task = 'company-ai' "
                                              "AND applied_at_ms > 0 AND pipeline_version LIKE '9.%' AND answer != ''"):
        if key in cards and (key not in latest or (at or 0) > latest[key][2]):
            latest[key] = (answer, prompt, at or 0)
    flagged = {key: bool(live_site.hide_reasons(*latest[key][:2])) if key in latest else False for key in cards}
    return cards, flagged


def raw_scores(cards):
    """{score: np.array} in sorted key order: the server's own scorer with the exported config, without the re-balance."""
    keys = sorted(cards)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'answers.json'
        path.write_text(json.dumps({key: cards[key] for key in keys}))
        subprocess.run(['npx', 'tsx', str(RAW_TOOL), str(path)], cwd=SERVER, check=True, capture_output=True, text=True)
        out = json.loads((Path(folder) / 'answers.raw.json').read_text())
    return keys, {score: np.array([float(out[key][score]) for key in keys]) for score in SCORES}


def fit_side(raw, targets):
    """Knots sending the raw values' PERCENTILES to targets (ties merged at their mean, as 8.46.0); 0 and 100 stay."""
    grouped = collections.OrderedDict()
    for x, y in zip(np.round(np.percentile(raw, PERCENTILES), 2), targets):
        grouped.setdefault(float(x), []).append(float(y))
    knots = [[0, 0.0]]
    for x, ys in grouped.items():
        y = round(float(np.mean(ys)), 2)
        if 0 < x < 100 and x > knots[-1][0] and y > knots[-1][1]:
            knots.append([x, y])
    return knots + [[100, 100.0]]


def fit_impact(raw, other_at, base=65.0):
    """9.4.0's Impact knots: each raw value above `base` shared by MIN_SHARED+ employers at its mid-rank to other_at(rank),
    then the values of that fit at IMPACT_AT; base and below unchanged; a knot that would not rise is dropped."""
    values = np.sort(raw)
    n = len(values)
    counts = collections.Counter(np.round(values, 2))
    mid, below = [[0, 0.0], [base, base]], 0
    for value in sorted(counts):
        first, last = below, below + counts[value] - 1
        below += counts[value]
        if value <= base or counts[value] < MIN_SHARED:
            continue
        y = round(float(other_at((first + last) / 2 / (n - 1))), 1)
        if y > mid[-1][1] and y > value:
            mid.append([float(value), y])
    mid.append([100, 100.0])
    knots = [[0, 0.0], [base, base]] + [[x, round(float(through(x, mid)), 1)] for x in IMPACT_AT] + [[100, 100.0]]
    return [knot for i, knot in enumerate(knots) if i == 0 or (knot[0] > knots[i - 1][0] and knot[1] > knots[i - 1][1])]


def fit(raw, clean, knots):
    """New knots {score: knots} from raw scores {score: array}, the live site's employers (clean: a mask) and today's
    knots (the shown scores the targets come from)."""
    shown = {score: through(raw[score], knots[score]) for score in SCORES}
    at = {score: np.percentile(shown[score][clean], PERCENTILES) for score in SCORES}
    targets = [np.mean([at[score][i] for score in (SCORES if p >= 50 else ('audit', 'qualityOfLife'))]) for i, p in enumerate(PERCENTILES)]
    new = {score: fit_side(raw[score][clean], targets) for score in ('audit', 'qualityOfLife')}
    oh, ql = (np.sort(through(raw[score][clean], new[score])) for score in ('audit', 'qualityOfLife'))
    n = len(oh)

    def other_at(rank):
        i = rank * (n - 1)
        lo, hi = int(i), min(int(i) + 1, n - 1)
        f = i - lo
        return ((oh[lo] * (1 - f) + oh[hi] * f) + (ql[lo] * (1 - f) + ql[hi] * f)) / 2
    new['impact'] = fit_impact(raw['impact'][clean], other_at)
    return new


def current_knots():
    """{score: knots} as the exported scorecard.json has them (what the server applies)."""
    config = json.loads((SERVER / 'prompts' / 'company_ai_v8' / 'scorecard.json').read_text())
    return {score: config['rebalance'][score] for score in SCORES}


FLOOR = 50   # the live site's floor of 2026-10-06 (any score under 50); since 9.13.0 report() reads live_site.under_floor


def report(raw, clean, before, after, sizes=None):
    """How the new knots move the shown scores of the live site's employers (lines of text): percentiles, moves, the
    employers under the floor, the top 30's averages and, given each employer's size, each size's averages."""
    lines = []
    old = {score: through(raw[score], before[score]) for score in SCORES}
    new = {score: through(raw[score], after[score]) for score in SCORES}
    for score in SCORES:
        moved = new[score] - old[score]
        lines.append(f"{score:13} shown p{'/p'.join(map(str, PERCENTILES))}: "
                     + ' '.join(f'{a:.1f}->{b:.1f}' for a, b in zip(np.percentile(old[score][clean], PERCENTILES), np.percentile(new[score][clean], PERCENTILES)))
                     + f'; moves: mean {moved[clean].mean():+.2f}, {moved[clean].min():+.1f} to {moved[clean].max():+.1f}')
    import live_site
    # The live site's floor (9.13.0: the three scores' mean under 50, or any one under 40; live_site.under_floor).
    under = {name: np.array([live_site.under_floor({score: float(shown[score][i]) for score in SCORES}) for i in range(len(clean))]) & clean
             for name, shown in (('today', old), ('fit', new))}
    lines.append(f"under the live site's floor (mean under {live_site.MEAN_FLOOR} or any score under {live_site.ANY_FLOOR}): today {int(under['today'].sum())}, fit {int(under['fit'].sum())} "
                 f"({int((under['fit'] & ~under['today']).sum())} newly, {int((under['today'] & ~under['fit']).sum())} no longer)")
    for name, shown in (('today', old), ('fit', new)):
        mean = np.mean([shown[score] for score in SCORES], axis=0)
        top = np.argsort(-np.where(clean, mean, -1))[:30]
        lines.append(f'top 30 by the three scores\' mean, {name}: ' + ' / '.join(f'{score} {shown[score][top].mean():.1f}' for score in SCORES))
    if sizes is not None:
        for size in sorted(set(sizes[clean])):
            mask = clean & (sizes == size)
            lines.append(f'{size:20} ({int(mask.sum()):4}): ' + '  '.join(
                f'{score} {old[score][mask].mean():.1f}->{new[score][mask].mean():.1f}' for score in SCORES))
    return lines


if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(HERE))
    cards, flagged = published()
    keys, raw = raw_scores(cards)
    clean = np.array([not flagged[key] for key in keys])
    before = current_knots()
    after = fit(raw, clean, before)
    print(f'{len(keys)} published v11 scorecards, {int(clean.sum())} shown on the live site (no red flag)')
    for score in SCORES:
        print(f'{score}: today {json.dumps(before[score])}\n{" " * len(score)}  fit   {json.dumps(after[score])}')
    sizes = np.array([str(((cards[key].get('audit') or {}).get('organisation_size')) or 'unknown') for key in keys])
    print('\n'.join(report(raw, clean, before, after, sizes)))
