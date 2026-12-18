"""Rubric scoring for the employer AI: the model answers fixed multiple-choice questions (13 per score) and code turns
the answers into the three scores. The questions are fixed, not the events: any lawsuit, fine or review the model
finds becomes a level of a question here, so the code never needs a list of event types, and the scale belongs to us
rather than to a model's temperament (the reason gemini-2.5-flash and 3.x models score so differently).

    RUBRIC                              {score: [question]}; each ordinal level has a 0-1 "goodness"
    rubric_schema() / prompt_section()  what the model is asked (JSON mode enums)
    features(answers, score)            numeric features for one employer
    fit(answer_sets, targets, score)    weights: non-negative on goodness, ridge, fitted to legacy scores
    score(answers, weights)             {'audit', 'impact', 'qualityOfLife'} plus how much was known
"""
import numpy as np

UNKNOWN = 'unknown'
SCORES = ('audit', 'qualityOfLife', 'impact')


def q(key, ask, levels, unknown=True, kind='ordinal'):
    """A question. levels: [(name, goodness 0-1 or None for a category, description)]."""
    return {'key': key, 'ask': ask, 'levels': levels, 'unknown': unknown, 'kind': kind}


RUBRIC = {
    'audit': [
        q('identity', 'How firmly the employer is tied to a real, identifiable organisation.', [
            ('verified', 1.0, 'an official registry, regulator or government record, or its own established website plus independent sources, agree'),
            ('consistent', 0.7, 'a consistent web presence (website, directories, news) but no official record in the evidence'),
            ('thin', 0.35, 'only a few scattered mentions'),
            ('doubtful', 0.0, 'details conflict, or the organisation may not exist as described'),
        ], unknown=False),
        q('operating_history', 'How long it has operated.', [
            ('over_20_years', 1.0, ''), ('5_to_20_years', 0.8, ''), ('2_to_5_years', 0.5, ''), ('under_2_years', 0.25, ''),
        ]),
        q('organisation_size', 'Its headcount.', [
            ('large_1000_plus', 1.0, ''), ('medium_100_to_999', 0.8, ''), ('small_10_to_99', 0.6, ''), ('micro_under_10', 0.4, ''),
        ]),
        q('financial_health', 'Its financial position.', [
            ('strong', 1.0, 'profitable, well funded, or securely publicly funded'),
            ('stable', 0.75, 'no signs of trouble'),
            ('uncertain', 0.4, 'losses, funding doubts or budget cuts'),
            ('distressed', 0.1, 'insolvency risk, missed pay or emergency cuts'),
            ('closing', 0.0, 'bankruptcy, administration or winding down'),
        ]),
        q('layoffs', 'Layoffs or restructuring in the last 3 years.', [
            ('none_found', 1.0, 'nothing in the evidence'), ('small', 0.7, 'a small round or a single team'),
            ('significant', 0.35, 'a notable share of staff'), ('repeated_or_mass', 0.1, 'several rounds, or most of the workforce'),
        ], unknown=False),
        q('legal_severity', 'The most serious lawsuit, enforcement action or regulatory problem in the last 10 years (public records included).', [
            ('none_found', 1.0, 'nothing in the evidence'),
            ('minor', 0.8, 'routine disputes, small fines, isolated complaints'),
            ('moderate', 0.55, 'notable settlements, or suits alleging serious misconduct'),
            ('serious', 0.25, 'major enforcement, class actions, large penalties or systemic allegations'),
            ('severe', 0.0, 'criminal fraud or abuse, deaths, or findings of systemic wrongdoing'),
        ], unknown=False),
        q('legal_status', 'Where that most serious issue stands.', [
            ('no_issue', 1.0, 'there is none'), ('alleged_or_pending', 0.7, 'allegations, pending suits or open inquiries'),
            ('settled', 0.5, 'settled, with or without admitting fault'), ('ruled_against_or_penalised', 0.25, 'a court ruling or regulator penalty against it'),
            ('criminal_conviction', 0.0, 'a criminal conviction of the organisation or its leaders'),
        ], unknown=False),
        q('legal_pattern', 'How many separate legal or regulatory issues, relative to its size (a 50,000-person employer will have more).', [
            ('none', 1.0, ''), ('isolated', 0.75, 'one or two'), ('several', 0.4, 'several unrelated issues'), ('recurring', 0.1, 'the same kind of problem again and again'),
        ], unknown=False),
        q('issue_recency', 'When that most serious issue happened.', [
            ('no_issue', 1.0, ''), ('over_5_years_ago', 0.8, ''), ('2_to_5_years_ago', 0.5, ''), ('recent_or_ongoing', 0.2, 'within 2 years, or still open'),
        ], unknown=False),
        q('worker_protection', "Wage, safety, discrimination or labour-law violations toward its own workers.", [
            ('none_found', 1.0, 'nothing in the evidence'), ('minor', 0.7, 'isolated or small'),
            ('notable', 0.35, 'citations, back-wage orders or suits of real substance'), ('serious', 0.05, 'wilful or repeated violations, deaths, or large back-wage findings'),
        ], unknown=False),
        q('posting_legitimacy', 'Whether this job posting looks genuine.', [
            ('consistent', 1.0, 'matches what the employer does and where it operates'), ('minor_doubts', 0.6, 'small inconsistencies'),
            ('likely_ghost_or_stale', 0.25, 'probably filled, evergreen or not a real opening'), ('likely_scam', 0.0, 'signs of a fake employer or recruitment scam'),
        ], unknown=False),
        q('transparency', "How open it is about who runs it and how it's doing.", [
            ('high', 1.0, 'named leadership plus public annual reports, filings or accounts'), ('moderate', 0.65, 'named leadership, little else'),
            ('low', 0.3, 'little about who runs it'), ('opaque', 0.05, 'hides ownership or leadership'),
        ]),
        q('leadership', 'Leadership stability and conduct.', [
            ('steady', 1.0, 'stable, no public concerns'), ('some_concerns', 0.6, 'high turnover or public disputes'),
            ('serious_concerns', 0.2, 'misconduct allegations or investigations involving its leaders'),
        ]),
    ],
    'qualityOfLife': [
        q('review_volume', 'How many employee reviews the evidence shows across review sites.', [
            ('many_100_plus', None, ''), ('some_20_to_99', None, ''), ('few_under_20', None, ''), ('none', None, 'no reviews in the evidence'),
        ], unknown=False, kind='category'),
        q('overall_sentiment', 'Overall employee sentiment.', [
            ('very_positive', 1.0, 'around 4.2/5 or better, consistently praised'), ('positive', 0.75, 'around 3.6-4.1'),
            ('mixed', 0.5, 'around 3.0-3.5, or praise and complaints in balance'), ('negative', 0.25, 'around 2.4-2.9'), ('very_negative', 0.0, 'below 2.4, or consistent strong complaints'),
        ]),
        q('management', 'How managers treat staff.', [
            ('supportive', 1.0, ''), ('mixed', 0.5, ''), ('poor', 0.2, 'favouritism, poor communication, micromanagement'), ('abusive', 0.0, 'intimidation, bullying or retaliation'),
        ]),
        q('pay_and_benefits', 'Pay and benefits against the market for this kind of work.', [
            ('above_market', 1.0, ''), ('at_market', 0.65, ''), ('below_market', 0.3, ''), ('exploitative', 0.0, 'unpaid work, withheld pay or poverty wages'),
        ]),
        q('workload', 'Workload and pace.', [
            ('sustainable', 1.0, ''), ('busy', 0.6, 'demanding at times'), ('heavy', 0.3, 'regular long hours or high caseloads'), ('burnout', 0.05, 'crunch culture, burnout widely reported'),
        ]),
        q('flexibility', 'Schedule flexibility and remote or hybrid options, for this kind of work.', [
            ('high', 1.0, ''), ('some', 0.65, ''), ('rigid', 0.3, 'inflexible or unpredictable schedules'),
        ]),
        q('culture', 'Culture and respect among staff.', [
            ('respectful', 1.0, 'respectful, inclusive, collaborative'), ('mixed', 0.5, ''), ('toxic', 0.15, 'hostile, cliquey or blame-driven'),
            ('harassment_or_discrimination', 0.0, 'harassment or discrimination reported'),
        ]),
        q('growth', 'Career growth, training and mentorship.', [
            ('strong', 1.0, ''), ('some', 0.6, ''), ('limited', 0.25, 'dead-end roles, little training'),
        ]),
        q('job_security', 'Job security.', [
            ('secure', 1.0, ''), ('some_risk', 0.55, 'funding or contract dependent'), ('precarious', 0.15, 'frequent cuts, casualised or insecure work'),
        ]),
        q('physical_safety', 'Physical safety at work.', [
            ('low_risk', 1.0, 'office or low-hazard work, or hazardous work with a good safety record'),
            ('some_concerns', 0.5, 'injury reports or safety complaints'), ('serious_concerns', 0.1, 'serious injuries, deaths or wilful safety violations'),
        ]),
        q('turnover', 'Staff turnover.', [
            ('low', 1.0, ''), ('normal', 0.65, ''), ('high', 0.25, 'people leave quickly'), ('extreme', 0.05, 'constant churn'),
        ]),
        q('recognition', 'Workplace awards or certifications in the last 3 years (Great Place to Work, Best Places to Work, Top Employer and similar).', [
            ('awarded', 1.0, ''), ('none_found', 0.5, 'none in the evidence'),
        ], unknown=False),
    ],
    'impact': [
        q('impact_area', 'The main area of its impact.', [
            ('community_support', None, ''), ('social_justice', None, ''), ('education', None, ''), ('mental_health', None, ''),
            ('health_and_medical', None, ''), ('climate_and_environment', None, ''), ('disability_and_accessibility', None, ''),
            ('child_protection', None, ''), ('other_social_good', None, ''), ('ordinary_commercial', None, 'an ordinary business with no social mission'),
            ('harmful_industry', None, 'weapons, predatory lending, fossil extraction, gambling, crypto, surveillance'),
        ], unknown=False, kind='category'),
        q('cause_legitimacy', 'Whether the need it addresses is real and evidence-backed.', [
            ('established_need', 1.0, 'a well-documented need'), ('plausible', 0.6, 'a reasonable but unproven need'),
            ('no_social_cause', 0.3, 'it is an ordinary business or service'), ('questionable', 0.2, 'fringe, pseudoscientific or manufactured need'),
        ], unknown=False),
        q('mission_centrality', 'How central the impact is to what it does.', [
            ('core_mission', 1.0, 'the impact is the point of the organisation'), ('major_part', 0.7, 'a large, funded part of the business'),
            ('side_program', 0.35, 'CSR, donations or a side programme'), ('incidental', 0.15, 'a by-product of ordinary business'), ('none', 0.0, ''),
        ], unknown=False),
        q('immediacy', 'Whether the impact is happening now or hypothetical.', [
            ('delivering_now', 1.0, 'people or places are helped today'), ('early_results', 0.6, 'pilots or first results'),
            ('future_hypothetical', 0.25, 'depends on future research, products or growth'), ('none', 0.0, ''),
        ], unknown=False),
        q('scale_of_reach', 'How many people or how much of the world the impact reaches now.', [
            ('very_large', 1.0, 'national or international; hundreds of thousands of people or more'), ('large', 0.75, 'regional; thousands'),
            ('local', 0.45, 'a town or community; hundreds'), ('small', 0.2, 'a handful'), ('none', 0.0, ''),
        ]),
        q('depth_of_need', 'How much the people or places it helps need that help.', [
            ('critical', 1.0, 'life-saving care, crisis, child safety, severe poverty or disability'), ('high', 0.75, 'underserved or vulnerable groups'),
            ('moderate', 0.45, 'the general public'), ('low', 0.15, 'already well-served or affluent customers'), ('none', 0.0, ''),
        ], unknown=False),
        q('evidence_of_outcomes', 'Evidence that its impact actually happens.', [
            ('independently_verified', 1.0, 'evaluations, audits, regulators or independent reporting'), ('self_reported_metrics', 0.6, 'its own numbers'),
            ('claims_only', 0.25, 'statements without numbers'), ('none', 0.0, 'no impact claimed or shown'),
        ], unknown=False),
        q('impact_washing', 'The gap between its impact claims and the evidence.', [
            ('none', 1.0, 'claims match the evidence, or it makes none'), ('mild', 0.65, 'some marketing gloss'),
            ('significant', 0.25, 'claims well beyond the evidence'), ('deceptive', 0.0, 'claims contradicted by the evidence'),
        ], unknown=False),
        q('potential_payoff', 'The impact if it reached its realistic full potential. Judge from the evidence, not its own claims.', [
            ('transformative', 1.0, ''), ('significant', 0.7, ''), ('modest', 0.4, ''), ('negligible', 0.1, ''),
        ]),
        q('innovation', "How new its approach to the problem is. Proven, established approaches (a food bank, a hospital) aren't marked down.", [
            ('breakthrough', 1.0, 'a new approach with results'), ('improved', 0.75, 'a better version of an existing approach'),
            ('established', 0.6, 'a proven, established approach'), ('none', 0.3, 'no approach to a social problem'),
        ], unknown=False),
        q('harm', 'Harm done by its core business.', [
            ('none', 1.0, ''), ('minor', 0.7, 'some environmental or social cost'),
            ('significant', 0.3, 'environmental damage, exploitative products, surveillance, military supply'),
            ('severe', 0.0, 'weapons, predatory lending, fossil extraction, gambling, crypto, harm to children'),
        ], unknown=False),
        q('mission_integrity', 'Whether money comes before the mission.', [
            ('mission_first', 1.0, ''), ('balanced', 0.6, ''), ('profit_first', 0.3, 'impact is secondary to profit'), ('exploitative', 0.0, 'profits from the people it claims to help'),
        ], unknown=False),
    ],
}
REVIEW_RATING = 'review_rating'  # a number, not a level: the largest review source's average rating out of 5

# Cited answers: these questions are about the employer's own record, which only the evidence can show. Each gets a
# `<key>_source` evidence number; an answer without a valid one falls back to the level here (unknown, or "nothing
# found"), so every model follows the same rule about guessing, and no uncited negative reaches a score.
CITED = {
    'audit': {'financial_health': UNKNOWN, 'layoffs': 'none_found', 'legal_severity': 'none_found', 'worker_protection': 'none_found',
              'leadership': UNKNOWN},
    'qualityOfLife': {REVIEW_RATING: None, 'overall_sentiment': UNKNOWN, 'management': UNKNOWN, 'pay_and_benefits': UNKNOWN,
                      'workload': UNKNOWN, 'flexibility': UNKNOWN, 'culture': UNKNOWN, 'growth': UNKNOWN, 'job_security': UNKNOWN,
                      'physical_safety': UNKNOWN, 'turnover': UNKNOWN, 'recognition': 'none_found'},
    'impact': {'scale_of_reach': UNKNOWN, 'evidence_of_outcomes': 'claims_only', 'impact_washing': 'none'},
}
# An uncited legal issue is no issue: its status, pattern and recency go with it.
LEGAL_RESET = {'legal_status': 'no_issue', 'legal_pattern': 'none', 'issue_recency': 'no_issue'}
# Answers that need no source: they say nothing was found.
UNCITED_OK = {UNKNOWN, 'none_found', 'no_issue', 'none', 'claims_only'}


def levels(question):
    return [name for name, _, _ in question['levels']] + ([UNKNOWN] if question['unknown'] else [])


# ── What the model is asked ──────────────────────────────────────────────────────────────────────
def rubric_schema(cited=False):
    """The "rubric" object for a JSON-mode response schema (with cited=True, a `<key>_source` after each CITED question
    instead of one `sources` list per score)."""
    out = {'type': 'OBJECT', 'properties': {}, 'required': [], 'propertyOrdering': []}
    for score, questions in RUBRIC.items():
        props, order = {}, []

        def add(key, spec):
            props[key] = spec
            order.append(key)
            if cited and key in CITED[score]:
                props[f'{key}_source'] = {'type': 'INTEGER', 'nullable': True}
                order.append(f'{key}_source')
        if score == 'qualityOfLife':
            add(REVIEW_RATING, {'type': 'NUMBER', 'nullable': True})
        for question in questions:
            add(question['key'], {'type': 'STRING', 'enum': levels(question)})
        if not cited:
            props['sources'] = {'type': 'ARRAY', 'items': {'type': 'INTEGER'}}
            order.append('sources')
        out['properties'][score] = {'type': 'OBJECT', 'properties': props, 'required': order, 'propertyOrdering': order}
        out['required'].append(score)
        out['propertyOrdering'].append(score)
    return out


def full_schema(base, cited=False):
    """base (search_first.COMPANY_AI_SCHEMA) with the rubric answered first, before the summaries."""
    schema = {**base, 'properties': {**base['properties'], 'rubric': rubric_schema(cited)}}
    schema['required'] = list(base['required']) + ['rubric']
    order = list(base['propertyOrdering'])
    order.insert(order.index('identified') + 1, 'rubric')
    schema['propertyOrdering'] = order
    return schema


TITLES = {'audit': 'Audit', 'qualityOfLife': 'Quality of life', 'impact': 'Impact'}


def prompt_section(sources=True, cited=False):
    lines = ['## Scoring rubric',
             'Answer every question in `rubric` with the level that fits best. Judge from the evidence and well-established facts '
             "only. Answer `unknown` when the evidence doesn't settle a question: don't infer from the industry, the company's size "
             'or general impressions. Where a question has `none_found`, that is the answer when the evidence (public records '
             'included) shows nothing.']
    if cited:
        lines.append('Questions marked (cite) have a `<question>_source` field: give the number [n] of the evidence item that '
                     'supports your answer. An answer without a source counts as `unknown` (or as nothing found), so when no '
                     'numbered item supports a level, answer `unknown` or `none_found` rather than guess. Use null only with those.')
    elif sources:
        lines.append('In each `sources` list, give the evidence numbers [n] your answers for that part rely on (empty if none).')
    for score, questions in RUBRIC.items():
        lines.append(f'\n### {TITLES[score]} (`rubric.{score}`)')
        mark = lambda key: ' (cite)' if cited and key in CITED[score] else ''
        if score == 'qualityOfLife':
            lines.append(f'- `{REVIEW_RATING}`{mark(REVIEW_RATING)}: the average employee rating out of 5 on the review site with the most reviews in the evidence; null if none.')
        for question in questions:
            described = '; '.join(f'`{name}`' + (f' = {text}' if text else '') for name, _, text in question['levels'])
            lines.append(f"- `{question['key']}`{mark(question['key'])}: {question['ask']} {described}" + ('; `unknown`' if question['unknown'] else '') + '.')
    return '\n'.join(lines) + '\n'


def rubric_template(base_template, cited=False):
    """A prompt template with the rubric section before the role details."""
    marker = '## Role Details'
    assert marker in base_template
    shape = '  "rubric": { "audit": {...}, "qualityOfLife": {...}, "impact": {...} },\n'
    template = base_template.replace('{\n  "location_fallback"', '{\n' + shape + '  "location_fallback"', 1)
    return template.replace(marker, prompt_section(cited=cited) + '\n' + marker, 1)


def gate(answers, evidence_count):
    """Cited answers only: a CITED answer whose `_source` isn't a real evidence number (1..evidence_count) falls back
    (see CITED). Returns (gated answers, how many answers fell back)."""
    out, dropped = {}, 0
    for score, part in (answers or {}).items():
        part = dict(part or {})
        for key, fallback in CITED.get(score, {}).items():
            value, source = part.get(key), part.get(f'{key}_source')
            if value in UNCITED_OK or value is None or (isinstance(source, int) and 1 <= source <= evidence_count):
                continue
            part[key] = fallback
            dropped += 1
            if key == 'legal_severity':
                part.update(LEGAL_RESET)
        out[score] = part
    return out, dropped


# ── Scores from answers ──────────────────────────────────────────────────────────────────────────
def feature_names(score):
    names = []
    for question in RUBRIC[score]:
        if question['kind'] == 'category':
            names += [f"{question['key']}={name}" for name, _, _ in question['levels']]
        else:
            names.append(question['key'])
            if question['unknown']:
                names.append(f"{question['key']}?")
    if score == 'qualityOfLife':
        names += [REVIEW_RATING, f'{REVIEW_RATING}?']
    return names


def features(answers, score):
    """One employer's features for a score: each ordinal question's goodness (unknown -> 0.5, plus an "unknown"
    flag), each category as one-hot, and for quality of life the review rating scaled to 0-1."""
    part = (answers or {}).get(score) or {}
    out = []
    for question in RUBRIC[score]:
        answer = part.get(question['key'])
        if question['kind'] == 'category':
            out += [1.0 if answer == name else 0.0 for name, _, _ in question['levels']]
            continue
        goodness = {name: value for name, value, _ in question['levels']}.get(answer)
        out.append(0.5 if goodness is None else goodness)
        if question['unknown']:
            out.append(1.0 if goodness is None else 0.0)
    if score == 'qualityOfLife':
        rating = part.get(REVIEW_RATING)
        known = isinstance(rating, (int, float)) and 0 < rating <= 5
        out += [min(1.0, max(0.0, (rating - 1) / 4)) if known else 0.5, 0.0 if known else 1.0]
    return np.array(out, float)


def _signed(score):
    """Per feature: True where the weight must be >= 0 (goodness values: better answers can't lower a score)."""
    return np.array([not (name.endswith('?') or '=' in name) for name in feature_names(score)])


def fit(answer_sets, targets, score, ridge=None, folds=5, seed=0):
    """Weights (intercept first) that turn rubric answers into a 0-100 score, fitted to targets (legacy scores).
    Goodness weights are kept >= 0 and the fit is ridge-regularised (strength picked by k-fold CV when not given).
    Returns (weights, report)."""
    from scipy.optimize import lsq_linear
    X = np.array([features(answers, score) for answers in answer_sets])
    y = np.array(targets, float)
    signed = _signed(score)
    lower = np.concatenate([[-np.inf], np.where(signed, 0.0, -np.inf)])

    def solve(Xa, ya, lam):
        A = np.hstack([np.ones((len(Xa), 1)), Xa])
        penalty = np.hstack([np.zeros((Xa.shape[1], 1)), np.sqrt(lam) * np.eye(Xa.shape[1])])  # intercept not penalised
        return lsq_linear(np.vstack([A, penalty]), np.concatenate([ya, np.zeros(Xa.shape[1])]), bounds=(lower, np.inf)).x

    def predict(w, Xa):
        return np.clip(w[0] + Xa @ w[1:], 0, 100)

    order = np.random.default_rng(seed).permutation(len(y))
    split = np.array_split(order, folds)
    cv = {}
    for lam in ([ridge] if ridge is not None else [1, 10, 30, 100, 300, 1000]):
        errors = []
        for held in split:
            train = np.setdiff1d(order, held)
            errors.append(np.abs(predict(solve(X[train], y[train], lam), X[held]) - y[held]))
        cv[lam] = float(np.mean(np.concatenate(errors)))
    lam = min(cv, key=cv.get)
    w = solve(X, y, lam)
    fitted = predict(w, X)
    report = {'ridge': lam, 'cv_mae': cv[lam], 'train_mae': float(np.mean(np.abs(fitted - y))),
              'fitted_std': float(fitted.std()), 'target_std': float(y.std()), 'n': len(y)}
    return w, report


def weights_table(w, score):
    return sorted(zip(feature_names(score), w[1:]), key=lambda item: -abs(item[1]))


def equal_weight_score(answers, score):
    """No fitting: the mean goodness of the known ordinal answers, 0-100 (None when nothing is known)."""
    part = (answers or {}).get(score) or {}
    values = []
    for question in RUBRIC[score]:
        if question['kind'] != 'category':
            goodness = {name: value for name, value, _ in question['levels']}.get(part.get(question['key']))
            if goodness is not None:
                values.append(goodness)
    return 100 * float(np.mean(values)) if values else None


def known_share(answers, score):
    """How much of the rubric the evidence settled (0-1): answers that aren't `unknown`, plus the review rating."""
    part = (answers or {}).get(score) or {}
    asked = [question for question in RUBRIC[score] if question['unknown']]
    known = [part.get(question['key']) not in (None, UNKNOWN) for question in asked]
    if score == 'qualityOfLife':
        known.append(isinstance(part.get(REVIEW_RATING), (int, float)))
    return float(np.mean(known)) if known else 1.0


def score(answers, weights):
    """{score: 0-100} from rubric answers with fitted weights ({score: weights}), plus {score}_known shares."""
    out = {}
    for name, w in weights.items():
        out[name] = float(np.clip(w[0] + features(answers, name) @ w[1:], 0, 100))
        out[f'{name}_known'] = known_share(answers, name)
    return out
