"""Live-data checks of scorecard v9 (moved from python/tests/test_scorecard_v9.py on 2026-10-25: ai_batch.review_scorer fits the scorer
on the server's live database, which tests may not open; guardrails.md, Batch 3, check 24). Read-only; see live_checks/conftest.py."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import scorecard  # noqa: E402

V9 = scorecard.version('v9')
NEW = {key: [name for name, *_ in tiers] for key, tiers in scorecard.TOP_TIERS.items()
       if any(q['key'] == key for q in V9.RUBRIC['audit'])}


def question(key):
    return next(q for questions in V9.RUBRIC.values() for q in questions if q['key'] == key)


def owner(key):
    return next(score for score, questions in V9.RUBRIC.items() if any(q['key'] == key for q in questions))


def extreme_answers(scorer, sc, score, pick):
    """Every question of a score at its best-earning (pick=max) or worst-earning (min) answer, unknown included, and its
    ratings at their top or bottom: what scorecard.best_points adds up."""
    w, names = scorer.weights[score], sc.feature_names(score)
    weight = lambda name: w[1 + names.index(name)] if name in names else 0.0
    answers = {s: {} for s in ('audit', 'qualityOfLife', 'impact')}
    for owner, q in sc._questions_for(score):
        key = ('' if owner == score else f'{owner}.') + q['key']
        if q['kind'] == 'category':
            options = [(weight(f'{key}={name}'), name) for name, *_ in q['levels']]
        else:
            options = [(weight(key) * g, name) for name, g, *_ in q['levels'] if g is not None]
            if q['unknown']:
                options.append((weight(key) * sc._reference_goodness(q) + weight(f'{key}?'), 'unknown'))
        answers[owner][q['key']] = pick(options)[1]
    for key, _, scale in sc.NUMBERS.get(score, []):
        top = pick([(weight(key), True), (-weight(key), False)])[1]
        answers[score][key] = scale if top else (1 if scale == 5 else 0)
    return answers


def test_each_tier_earns_its_designed_points_and_the_ceiling_rises():
    import ai_batch
    import build_golden_dataset
    import export_scorecard
    import rubric_eval
    candidates, _ = build_golden_dataset.load_candidates()
    by_key = {c['employer_key']: c for c in candidates}
    answers = rubric_eval.load_answers(ai_batch.HERE / 'search_first_results' / 'train-v4s2-lite35.jsonl', V9)
    keys = [k for k in answers if k in by_key]
    targets = {m: [by_key[k]['legacy']['scores'][m] for k in keys] for m in rubric_eval.METRICS}
    scorer = rubric_eval.Scorer([answers[k] for k in keys], targets, rb=V9, fit_options=export_scorecard.FIT_OPTIONS, log=lambda *_: None)
    for (key, level), points in V9.TOP_TIER_POINTS.items():
        score = owner(key)
        w, names, factor = scorer.weights[score], V9.feature_names(score), scorer.stretch[score][1]
        levels = question(key)['levels']
        goodness = next(g for name, g, _, _ in levels if name == level)
        old_top = levels[len(scorecard.TOP_TIERS[key])][1]   # the question's top level before its tiers
        assert abs((goodness - old_top) * w[1 + names.index(key)] * factor - points) < 0.05, (key, level)
    w, names, factor = scorer.weights['audit'], V9.feature_names('audit'), scorer.stretch['audit'][1]
    best = {q['key']: max(((n, g) for n, g, *_ in q['levels'] if g is not None), key=lambda x: x[1])[0]
            for q in V9.RUBRIC['audit'] if q['kind'] != 'category'}
    old = dict(best, **{key: next(name for name, *_ in question(key)['levels'] if name not in levels) for key, levels in NEW.items()})
    audit = lambda a: scorer.scores_p1({'audit': a, 'qualityOfLife': {}, 'impact': {}})['audit']
    # 8.27.0: the best answers reach 100 (the bend's top is theirs); v7's best fall short by the new tiers' points, bent.
    assert audit(best) > 99.9 and 80 < audit(old) < audit(best) - 5


def test_every_score_runs_from_10_to_100():
    """The owner's ask (8.27.0): "all 3 score categories should range from 10-100". The best answers reach 100, the
    worst 10, and nothing passes either end."""
    import ai_batch
    scorer = ai_batch.review_scorer()
    import export_scorecard
    exported = scorecard.version(export_scorecard.SCORECARD_VERSION)   # v10 since 8.37.0: its two Impact questions count too
    for score in ('audit', 'qualityOfLife', 'impact'):
        best = scorer.scores_p1(extreme_answers(scorer, exported, score, max))[score]
        worst = scorer.scores_p1(extreme_answers(scorer, exported, score, min))[score]
        # Since 2026-10-06 the range's bottom is re-balanced like every score (scorecard.REBALANCE): 10 shows as a little more.
        assert abs(best - 100) < 1e-6 and abs(worst - exported.rebalanced(score, 10)) < 1e-6, (score, best, worst)
    assert V9.soft_ceiling(500, top=scorer.tops['audit']) == 100 and V9.SCORE_RANGE == (10.0, 100.0)


def test_harmful_ties_take_the_area_of_impacts_points_and_nothing_else():
    """The owner's rule (8.29.0): any defence, military or police work, any crypto or gambling tie, or other money from
    hurting people takes away every Area of Impact point (the Baseline, as harmful_industry), but none of harmful_industry's
    other effects (severe harm, no mission) and no Impact floor."""
    import ai_batch
    scorer = ai_batch.review_scorer()
    area = next(q for q in V9.RUBRIC['impact'] if q['key'] == 'impact_area')
    assert 'harmful_ties' in [name for name, *_ in area['levels']]
    points = V9.DESIGN['category_points'][('impact', 'impact_area')]
    assert points['harmful_ties'] == points['harmful_industry'] < points['ordinary_commercial']
    ordinary = {'impact_area': 'ordinary_commercial', 'mission_centrality': 'none', 'harm': 'none', 'mission_first': 'ordinary_business',
                'harm_to_people_served': 'none_found', 'cause_legitimacy': 'no_social_cause'}
    impact = lambda answers: scorer.scores_p1({'audit': {}, 'qualityOfLife': {}, 'impact': answers})
    tied = impact({**ordinary, 'impact_area': 'harmful_ties'})
    floor = scorer.rb.rebalanced('impact', 50)   # the no-harm floor of 50, re-balanced (2026-10-06)
    assert impact(ordinary)['impact'] == floor and tied['impact'] < floor, 'no Impact floor for an employer with harmful ties'
    gated = V9.gate({'impact': {**ordinary, 'impact_area': 'harmful_ties', 'impact_area_source': 1}}, 1)[0]
    assert gated['impact'].get('harm') == 'none', "harmful_industry's severe harm doesn't follow"
    # v10's prompt, as it was when v11 replaced it (server/prompts/company_ai_v10/): v11 has no Area of Impact.
    prompt = (Path(__file__).resolve().parents[2] / 'server' / 'prompts' / 'company_ai_v10' / 'prompt.txt').read_text()
    assert 'however small a share, makes its area of impact `harmful_ties`' in prompt and '`harmful_ties`†' in prompt
