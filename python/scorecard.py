"""The employer scorecard (rubric v2): fixed multiple-choice questions per score, cited where a claim needs a source,
bonus tags from a fixed list, and scores computed in code (fitted points plus a few fitted caps and floors).

Same interface as rubric.py (v1), so rubric_eval.py works with either:
    RUBRIC, levels(), rubric_schema(), full_schema(), prompt_section(), rubric_template(), gate(), features(),
    fit(), score(), weights_table(), equal_weight_score(), known_share()
plus: TAGS, RULES, fit_rules(), apply_rules(), summary_instructions(), EVIDENCE_INSTRUCTIONS, training_section().

Citations: a level marked cite=True is a claim about this employer's own record (a lawsuit, a rating, a certification,
pay above market...) and needs the number [n] of the evidence item behind it. gate() turns an uncited one into the
question's fallback (unknown, or "nothing found"). Safe defaults (low-risk work, no issue found) need none.
"""
import math
import re
from collections import Counter

import numpy as np

import item_rules  # 9.127.0: the DPA word rule (dpa_only), scoringGuide 10.80

UNKNOWN = 'unknown'
SCORES = ('audit', 'qualityOfLife', 'impact')
REVIEW_RATING = 'review_rating'


def L(name, goodness, description='', cite=False):
    return (name, goodness, description, cite)


def q(key, ask, levels, unknown=True, kind='ordinal', fallback=None):
    """A question. fallback: what an uncited cite-level answer becomes (default: unknown, else the first uncited level)."""
    if fallback is None:
        fallback = UNKNOWN if unknown else next((name for name, _, _, cite in levels if not cite), levels[0][0])
    return {'key': key, 'ask': ask, 'levels': levels, 'unknown': unknown, 'kind': kind, 'fallback': fallback}


RUBRIC = {
    'audit': [
        q('identity', 'How firmly the employer is tied to a real, identifiable organisation.', [
            L('verified', 1.0, 'an official registry, regulator or government record, or its own established website plus independent sources, agree'),
            L('consistent', 0.7, 'a consistent web presence (website, directories, news) but no official record in the evidence'),
            L('thin', 0.35, 'only a few scattered mentions'),
            L('doubtful', 0.0, 'details conflict, or the organisation may not exist as described', cite=True),
        ], unknown=False, fallback='thin'),
        q('operating_history', 'How long it has operated.', [
            L('over_20_years', 1.0), L('5_to_20_years', 0.8), L('2_to_5_years', 0.5), L('under_2_years', 0.25)]),
        q('organisation_size', 'Its headcount.', [
            L('large_1000_plus', 1.0), L('medium_100_to_999', 0.8), L('small_10_to_99', 0.6), L('micro_under_10', 0.4)]),
        q('financial_health', 'Its financial position.', [
            L('strong', 1.0, 'profitable, well funded, or securely publicly funded', cite=True),
            L('stable', 0.75, 'no signs of trouble'),
            L('uncertain', 0.4, 'losses, funding doubts or budget cuts', cite=True),
            L('distressed', 0.1, 'insolvency risk, missed pay or emergency cuts', cite=True),
            L('closing', 0.0, 'bankruptcy, administration or winding down', cite=True),
        ]),
        q('third_party_auditing', 'Independent checks of its finances or practices: audited accounts, a charity evaluator rating, B Corp or ISO assessment, regulator inspections passed.', [
            L('strong', 1.0, 'several independent checks, or a top rating', cite=True),
            L('some', 0.7, 'at least one independent check', cite=True),
            L('none_found', 0.4, 'none in the evidence'),
        ], unknown=False),
        q('product_service_health', 'The health of what it sells or delivers.', [
            L('strong_reputation', 1.0, 'well reviewed by customers or clients, awards', cite=True),
            L('normal', 0.7, 'nothing notable either way'),
            L('some_problems', 0.35, 'customer complaints, service failures, minor recalls', cite=True),
            L('serious_problems', 0.05, 'major recalls, regulator warnings, deceptive-practice complaints', cite=True),
        ], unknown=False),
        q('layoffs', 'Layoffs or restructuring in the last 3 years.', [
            L('none_found', 1.0, 'nothing in the evidence'), L('small', 0.7, 'a small round or a single team', cite=True),
            L('significant', 0.35, 'a notable share of staff', cite=True), L('repeated_or_mass', 0.1, 'several rounds, or most of the workforce', cite=True),
        ], unknown=False),
        q('legal_severity', 'The most serious lawsuit, enforcement action or regulatory problem in the last 10 years (public records included).', [
            L('none_found', 1.0, 'nothing in the evidence'),
            L('minor', 0.8, 'routine disputes, small fines, isolated complaints', cite=True),
            L('moderate', 0.55, 'notable settlements, or suits alleging serious misconduct', cite=True),
            L('serious', 0.25, 'major enforcement, class actions, large penalties or systemic allegations', cite=True),
            L('severe', 0.0, 'criminal fraud or abuse, deaths, or findings of systemic wrongdoing', cite=True),
        ], unknown=False),
        q('legal_status', 'Where that most serious issue stands.', [
            L('no_issue', 1.0, 'there is none'), L('alleged_or_pending', 0.7, 'allegations, pending suits or open inquiries'),
            L('settled', 0.5, 'settled, with or without admitting fault'), L('ruled_against_or_penalised', 0.25, 'a court ruling or regulator penalty against it'),
            L('criminal_conviction', 0.0, 'a criminal conviction of the organisation or its leaders'),
        ], unknown=False),
        q('legal_pattern', 'How many separate legal or regulatory issues, relative to its size (a 50,000-person employer will have more).', [
            L('none', 1.0), L('isolated', 0.75, 'one or two'), L('several', 0.4, 'several unrelated issues'), L('recurring', 0.1, 'the same kind of problem again and again'),
        ], unknown=False),
        q('issue_recency', 'When that most serious issue happened.', [
            L('no_issue', 1.0), L('over_5_years_ago', 0.8), L('2_to_5_years_ago', 0.5), L('recent_or_ongoing', 0.2, 'within 2 years, or still open'),
        ], unknown=False),
        q('worker_protection', 'Wage, safety, discrimination or labour-law violations toward its own workers.', [
            L('none_found', 1.0, 'nothing in the evidence'), L('minor', 0.7, 'isolated or small', cite=True),
            L('notable', 0.35, 'citations, back-wage orders or suits of real substance', cite=True),
            L('serious', 0.05, 'wilful or repeated violations, deaths, or large back-wage findings', cite=True),
        ], unknown=False),
        q('posting_legitimacy', 'Whether this job posting looks genuine.', [
            L('consistent', 1.0, 'matches what the employer does and where it operates'), L('minor_doubts', 0.6, 'small inconsistencies'),
            L('likely_ghost_or_stale', 0.25, 'probably filled, evergreen or not a real opening', cite=True),
            L('likely_scam', 0.0, 'signs of a fake employer or recruitment scam', cite=True),
        ], unknown=False, fallback='minor_doubts'),
        q('transparency', "How open it is about who runs it and how it's doing.", [
            L('high', 1.0, 'named leadership plus public annual reports, filings or accounts'), L('moderate', 0.65, 'named leadership, little else'),
            L('low', 0.3, 'little about who runs it'), L('opaque', 0.05, 'hides ownership or leadership'),
        ]),
        q('leadership', 'Leadership stability and conduct.', [
            L('steady', 1.0, 'stable, no public concerns'), L('some_concerns', 0.6, 'high turnover or public disputes', cite=True),
            L('serious_concerns', 0.2, 'misconduct allegations or investigations involving its leaders', cite=True),
        ]),
    ],
    'qualityOfLife': [
        q('review_volume', 'How many employee reviews the evidence shows across review sites.', [
            L('many_100_plus', None), L('some_20_to_99', None), L('few_under_20', None), L('none', None, 'no reviews in the evidence'),
        ], unknown=False, kind='category'),
        q('overall_sentiment', 'Overall employee sentiment.', [
            L('very_positive', 1.0, 'around 4.2/5 or better, consistently praised', cite=True), L('positive', 0.75, 'around 3.6-4.1', cite=True),
            L('mixed', 0.5, 'around 3.0-3.5, or praise and complaints in balance', cite=True), L('negative', 0.25, 'around 2.4-2.9', cite=True),
            L('very_negative', 0.0, 'below 2.4, or consistent strong complaints', cite=True),
        ]),
        q('compensation', 'Pay against the market for this kind of work.', [
            L('above_market', 1.0, cite=True), L('at_market', 0.65), L('below_market', 0.3, cite=True),
            L('exploitative', 0.0, 'unpaid work, withheld pay or poverty wages', cite=True),
        ]),
        q('compensation_transparency', 'Whether it publishes pay.', [
            L('ranges_published', 1.0, 'pay ranges on its job ads or a public pay scale', cite=True), L('some', 0.6, 'on some ads', cite=True),
            L('hidden', 0.25, 'no pay information'),
        ]),
        q('benefits', 'Benefits (health, leave, retirement, perks) for this kind of work.', [
            L('generous', 1.0, cite=True), L('standard', 0.6), L('minimal', 0.2, 'few or none, or benefits withheld', cite=True),
        ]),
        q('work_life_balance', 'Workload, hours and pace.', [
            L('sustainable', 1.0, cite=True), L('busy', 0.6, 'demanding at times', cite=True),
            L('heavy', 0.3, 'regular long hours or high caseloads', cite=True), L('burnout', 0.05, 'crunch culture, burnout widely reported', cite=True),
        ]),
        q('remote_work', 'Whether the work can be done from home.', [
            L('remote_first', None, cite=True), L('hybrid', None, cite=True), L('on_site', None, 'on-site work (normal for trades, care and retail)'),
        ], kind='category'),
        q('schedule_flexibility', 'Control over when people work.', [
            L('high', 1.0, 'flexible or self-set hours', cite=True), L('some', 0.65), L('rigid', 0.3, 'inflexible or unpredictable schedules', cite=True),
        ]),
        q('creative_agency', 'Autonomy and ownership over how the work is done.', [
            L('high', 1.0, cite=True), L('some', 0.6), L('low', 0.25, 'micromanaged or scripted', cite=True),
        ]),
        q('leadership_opportunity', 'Routes into leadership: promotion from within, leadership development.', [
            L('strong', 1.0, cite=True), L('some', 0.6), L('limited', 0.25, 'flat, dead-end or outside hires only', cite=True),
        ]),
        q('growth_and_training', 'Training, mentorship and skill growth.', [
            L('strong', 1.0, cite=True), L('some', 0.6), L('limited', 0.25, cite=True),
        ]),
        q('management', 'How managers treat staff.', [
            L('supportive', 1.0, cite=True), L('mixed', 0.5, cite=True), L('poor', 0.2, 'favouritism, poor communication, micromanagement', cite=True),
            L('abusive', 0.0, 'intimidation, bullying or retaliation', cite=True),
        ]),
        q('culture', 'Culture and respect among staff.', [
            L('respectful', 1.0, 'respectful, inclusive, collaborative', cite=True), L('mixed', 0.5, cite=True),
            L('toxic', 0.15, 'hostile, cliquey or blame-driven', cite=True), L('harassment_or_discrimination', 0.0, 'harassment or discrimination reported', cite=True),
        ]),
        q('job_security', 'Job security.', [
            L('secure', 1.0, cite=True), L('some_risk', 0.55, 'funding or contract dependent'), L('precarious', 0.15, 'frequent cuts, casualised or insecure work', cite=True),
        ]),
        q('physical_safety', 'Physical safety at work.', [
            L('low_risk', 1.0, 'office or low-hazard work, or hazardous work with a good safety record'),
            L('some_concerns', 0.5, 'injury reports or safety complaints', cite=True), L('serious_concerns', 0.1, 'serious injuries, deaths or wilful safety violations', cite=True),
        ]),
        q('employment_duration', 'How long people stay.', [
            L('long_tenure', 1.0, cite=True), L('normal', 0.65), L('high_turnover', 0.25, 'people leave quickly', cite=True),
            L('constant_churn', 0.05, cite=True),
        ]),
    ],
    'impact': [
        q('impact_area', 'The main area of its impact.', [
            L('community_support', None), L('social_justice', None), L('education', None), L('mental_health', None),
            L('health_and_medical', None), L('climate_and_environment', None), L('disability_and_accessibility', None),
            L('child_protection', None), L('other_social_good', None), L('ordinary_commercial', None, 'an ordinary business with no social mission'),
            L('harmful_industry', None, 'weapons, predatory lending, fossil extraction, gambling, crypto, surveillance'),
        ], unknown=False, kind='category'),
        q('cause_legitimacy', 'Whether the need it addresses is real and evidence-backed.', [
            L('established_need', 1.0, 'a well-documented need'), L('plausible', 0.6, 'a reasonable but unproven need'),
            L('no_social_cause', 0.3, 'it is an ordinary business or service'), L('questionable', 0.2, 'fringe, pseudoscientific or manufactured need'),
        ], unknown=False),
        q('mission_centrality', 'How central the impact is to what it does.', [
            L('core_mission', 1.0, 'the impact is the point of the organisation'), L('major_part', 0.7, 'a large, funded part of the business'),
            L('side_program', 0.35, 'CSR, donations or a side programme'), L('incidental', 0.15, 'a by-product of ordinary business'), L('none', 0.0),
        ], unknown=False),
        q('immediacy', 'Whether the impact is happening now or hypothetical.', [
            L('delivering_now', 1.0, 'people or places are helped today'), L('early_results', 0.6, 'pilots or first results'),
            L('future_hypothetical', 0.25, 'depends on future research, products or growth'), L('none', 0.0),
        ], unknown=False),
        q('scale_of_reach', 'How many people or how much of the world the impact reaches now.', [
            L('very_large', 1.0, 'national or international; hundreds of thousands of people or more'), L('large', 0.75, 'regional; thousands'),
            L('local', 0.45, 'a town or community; hundreds'), L('small', 0.2, 'a handful'), L('none', 0.0),
        ]),
        q('depth_of_need', 'How much the people or places it helps need that help.', [
            L('critical', 1.0, 'life-saving care, crisis, child safety, severe poverty or disability'), L('high', 0.75, 'underserved or vulnerable groups'),
            L('moderate', 0.45, 'the general public'), L('low', 0.15, 'already well-served or affluent customers'), L('none', 0.0),
        ], unknown=False),
        q('quantified_impact', 'Measured evidence of its impact.', [
            L('independently_evaluated', 1.0, 'evaluations, audits, regulators or independent reporting with numbers', cite=True),
            L('publishes_metrics', 0.6, 'its own impact numbers or reports', cite=True),
            L('claims_only', 0.25, 'statements without numbers'), L('none', 0.0, 'no impact claimed or shown'),
        ], unknown=False),
        q('impact_legacy', 'How long it has been delivering its impact.', [
            L('over_10_years', 1.0), L('3_to_10_years', 0.7), L('under_3_years', 0.35), L('none', 0.0, 'no impact track record'),
        ], unknown=False),
        q('impact_washing', 'The gap between its impact claims and the evidence.', [
            L('none', 1.0, 'claims match the evidence, or it makes none'), L('mild', 0.65, 'some marketing gloss'),
            L('significant', 0.25, 'claims well beyond the evidence', cite=True), L('deceptive', 0.0, 'claims contradicted by the evidence', cite=True),
        ], unknown=False),
        q('potential_payoff', 'The impact if it reached its realistic full potential. Judge from the evidence, not its own claims.', [
            L('transformative', 1.0), L('significant', 0.7), L('modest', 0.4), L('negligible', 0.1)]),
        q('innovation', "How new its approach to the problem is. Proven, established approaches (a food bank, a hospital) aren't marked down.", [
            L('breakthrough', 1.0, 'a new approach with results'), L('improved', 0.75, 'a better version of an existing approach'),
            L('established', 0.6, 'a proven, established approach'), L('none', 0.3, 'no approach to a social problem'),
        ], unknown=False),
        q('harm', 'Harm done by its core business.', [
            L('none', 1.0), L('minor', 0.7, 'some environmental or social cost'),
            L('significant', 0.3, 'environmental damage, exploitative products, surveillance, military supply'),
            L('severe', 0.0, 'weapons, predatory lending, fossil extraction, gambling, crypto, harm to children'),
        ], unknown=False),
        q('mission_integrity', 'Whether money comes before the mission.', [
            L('mission_first', 1.0), L('balanced', 0.6), L('profit_first', 0.3, 'impact is secondary to profit', cite=True),
            L('exploitative', 0.0, 'profits from the people it claims to help', cite=True),
        ], unknown=False, fallback='balanced'),
    ],
}
# A question counted in another score too: turnover says something about the employer's health as well.
SHARED = {'audit': [('qualityOfLife', 'employment_duration')]}

# Bonus tags: facts shown as badges, each needing a source. Also fed to the fit (as 0/1 features).
TAGS = [
    ('b_corp', 'certified B Corporation'), ('employee_owned', 'employee-owned (ESOP) or a worker co-operative'),
    ('women_owned', 'women-owned'), ('minority_owned', 'minority-owned'), ('veteran_owned', 'veteran-owned'),
    ('indigenous_owned', 'Indigenous-owned'), ('unionised', 'a unionised workforce or collective agreement'),
    ('living_wage_accredited', 'accredited Living Wage employer'), ('four_day_week', 'a four-day week'),
    ('flexible_hours', 'work whenever you want hours'), ('nonprofit', 'nonprofit or registered charity'),
    ('public_benefit_corp', 'public benefit corporation'), ('great_place_to_work', 'Great Place to Work or similar workplace award in the last 3 years'),
    ('osha_vpp_star', 'OSHA VPP Star or SHARP safety recognition'), ('carbon_neutral', 'certified carbon neutral, or science-based climate targets'),
    ('one_percent_for_the_planet', '1% for the Planet member'), ('fair_trade', 'Fair Trade certified'),
]
TAG_NAMES = [name for name, _ in TAGS]
# 9.35.0 (the owner, 2026-10-12: "merge medals, don't prune"): seven tags hardly any answer used (0 to 5 of 2,757 hand
# answers) are merged into a tag of the same kind. A merged tag is offered to nobody (the prompt, the schema, the hand
# tool) and still scores for the answers that hold it; what it named is asked under the tag it joined, whose wording
# (TAG_OFFERED_TEXT) covers it. Nothing about the fit changes: the features are the same.
TAG_MERGED_INTO = {'women_owned': 'minority_owned', 'veteran_owned': 'minority_owned', 'indigenous_owned': 'minority_owned',
                   'four_day_week': 'flexible_hours', 'public_benefit_corp': 'b_corp', 'one_percent_for_the_planet': 'b_corp',
                   'fair_trade': 'b_corp'}
TAG_OFFERED_TEXT = {
    'minority_owned': 'certified as owned by women, by people of a minority group, by Indigenous people or by veterans',
    'flexible_hours': 'a four-day week, or hours its staff choose',
    'b_corp': 'an independently certified mission business: a certified B Corporation, a public benefit corporation, a 1% for '
              'the Planet member or Fair Trade certified'}
TAGS_OFFERED = [(name, TAG_OFFERED_TEXT.get(name, text)) for name, text in TAGS if name not in TAG_MERGED_INTO]
TAG_NAMES_OFFERED = [name for name, _ in TAGS_OFFERED]

# Numbers the model reads off the evidence (each cited): (key, what it is, scale: 5 = a rating out of 5, 100 = a percentage).
NUMBERS = {'qualityOfLife': [(REVIEW_RATING, 'the average employee rating out of 5 on the review site with the most reviews in the evidence; null if none', 5)]}
# A score whose numbers share one source field (named here) instead of one each: review numbers come from the same page,
# and Gemini's response schemas have a size limit (v4 hit it).
NUMBER_SOURCE = {}
SOURCE_SUFFIX = '_source'
# Cited multi-select lists: (key, what it is, [(item, description)], sign: +1 items can only raise a score, -1 only lower it).
LISTS = {}

# v5 and later (see _v5_overrides): each question's ordinary answer, the questions whose goodness scales with another's,
# and the designed points. Unset before v5.
REFERENCE = None
SCALED_BY = {}
DESIGN = None
# Earlier scorecard versions whose stored answers this one scores as they are (v5 only adds answers to v4's questions).
READS = []
# Summaries state findings as what the cited sources report, not as the model's own verdict (v5).
ATTRIBUTED_SUMMARIES = False
# Every summary sentence cites its evidence, but for a line saying what the research didn't find: no closing verdict or
# advice to applicants (2026-10-03, with the user's go-ahead to drop uncited closing judgements: the line asking for
# "what they mean for someone applying" drew one or two in most answers; experiments/2026-10-03_rubric_and_summary_rules.ipynb).
CITED_SUMMARIES = False
# The legal record's facts from the model, its levels from code (v8, tested 2026-10-03 and not adopted: see _v8_overrides;
# None in every version in use). The owner's ask: "Have the model extract
# each legal matter's facts (type, amount, outcome) and let code apply the dollar lines"). None: the model answers the
# legal questions alone. A dict: the model lists `legal_matters` before them, and apply_matters sets them from the facts
# ('mode' 'exact': the facts decide wherever a matter is listed; 'raise': the facts only raise the model's levels).
MATTERS = None
# Summaries in the model's own words, never quoting a source (v7, 2026-10-03): the owner's condition for using search
# snippets from sites whose terms don't allow our use: "make sure our llm isn't quoting pages directly & is summarizing +
# linking back to the original sources". A sentence that still copies COPIED_WORDS words in a row from a source is written
# again before it's published (claim_check.copying; ai_batch.apply_own_words). Measured before: 8 of 648 published
# answers had one (experiments/2026-10-03_summary_quoting.ipynb).
OWN_WORDS = False
OWN_WORDS_LINE = (' Write the summaries in your own words: never copy a sentence, or more than a few words in a row, from an '
                  'evidence item, and never quote one; say what the source reports and cite it, so readers can follow the link '
                  'to it.')
# Summaries cover only strengths and what the research didn't find; findings stay in the scorecard answers, which still
# record every one (the user's call, 2026-10-01: the UI never accuses an employer, it awards medals). Off: on the 3-employer
# test the instruction also moved the scorecard answers (scores 17-22 points vs ~3 noise), so summaries need their own step.
POSITIVE_SUMMARIES = False
# Serious findings take their share of the score above SCORE_FLOOR (v5): a finding always lowers a score. Before v5 a
# penalised score's 0-100 was mapped onto SCORE_FLOOR-100, which lifted low scores (97 live employers scored higher
# with their findings than without; 2026-10-01).
FINDINGS_ABOVE_FLOOR = False
# Time-bound questions (v5): a cited answer whose source is dated before the question's window (in years) isn't counted,
# as an uncited one isn't (2026-10-01: 29% of dated breach citations were over 5 years old, 40% of ownership changes over 3).
DATE_WINDOWS = {}
# The prompt without the old direct scores and their guidance, evaluating from the evidence only (v5).
LEAN_PROMPT = False
# Free-form badges in the answer (other_tags): shown nowhere, so v5 leaves them out to keep the response schema under
# Gemini's limit. The limit (measured 2026-10-01) isn't the schema's size in characters: it grows with the field names
# and allowed answers, and v5 sits just under it (about one more question with a source fits).
OTHER_TAGS = True
# v6 (see _v6_overrides; empty or None before): questions code answers from our own data, not asked in the prompt; review
# pages weighed by what they are and how many reviews they cover; a mission area needing a source other than the
# employer's own description; staffing agencies and job boards with no social mission of their own.
CODE_ANSWERED = set()
# Levels renamed in a later version: {question: {old name: new name}}, applied to answers given before (v6).
LEVEL_RENAMES = {}
REVIEW_EVIDENCE = None
MISSION_SOURCES = None
AGENCY = None

# Caps and floors fitted from data (fit_rules): straight-line points can't say "no social mission caps impact",
# so these limit what the other answers can add. Each: (score, kind, {question: levels}).
RULES = [
    ('impact', 'cap', {'mission_centrality': ['none']}),
    ('impact', 'cap', {'mission_centrality': ['incidental']}),
    ('impact', 'cap', {'impact_area': ['harmful_industry']}),
    ('impact', 'cap', {'harm': ['severe']}),
    ('impact', 'cap', {'harm': ['significant']}),
    ('impact', 'cap', {'cause_legitimacy': ['questionable']}),
    ('impact', 'floor', {'mission_centrality': ['core_mission'], 'immediacy': ['delivering_now'], 'depth_of_need': ['critical', 'high']}),
    ('audit', 'cap', {'identity': ['doubtful']}),
    ('audit', 'cap', {'posting_legitimacy': ['likely_scam', 'likely_ghost_or_stale']}),
    ('audit', 'cap', {'financial_health': ['closing', 'distressed']}),
    ('audit', 'cap', {'legal_severity': ['severe']}),
    ('audit', 'cap', {'legal_severity': ['serious'], 'issue_recency': ['recent_or_ongoing']}),
    ('audit', 'cap', {'worker_protection': ['serious']}),
    ('qualityOfLife', 'cap', {'overall_sentiment': ['very_negative']}),
    ('qualityOfLife', 'cap', {'overall_sentiment': ['negative']}),
    ('qualityOfLife', 'cap', {'management': ['abusive']}),
    ('qualityOfLife', 'cap', {'culture': ['harassment_or_discrimination', 'toxic']}),
    ('qualityOfLife', 'floor', {'overall_sentiment': ['very_positive']}),
]


def levels(question):
    return [name for name, _, _, _ in question['levels']] + ([UNKNOWN] if question['unknown'] else [])


def _cited(question):
    return any(cite for _, _, _, cite in question['levels'])


def _goodness(question, answer):
    return {name: value for name, value, _, _ in question['levels']}.get(answer)


# ── What the model is asked ──────────────────────────────────────────────────────────────────────
def rubric_schema(cited=True):
    out = {'type': 'OBJECT', 'properties': {}, 'required': [], 'propertyOrdering': []}
    for score, questions in RUBRIC.items():
        props, order = {}, []

        def add(key, spec, needs_source):
            props[key] = spec
            order.append(key)
            if cited and needs_source:
                props[f'{key}{SOURCE_SUFFIX}'] = {'type': 'INTEGER', 'nullable': True}
                order.append(f'{key}{SOURCE_SUFFIX}')
        shared = NUMBER_SOURCE.get(score)
        for key, _, _ in NUMBERS.get(score, []):
            add(key, {'type': 'NUMBER', 'nullable': True}, not shared)
        if shared and NUMBERS.get(score) and cited:
            props[f'{shared}{SOURCE_SUFFIX}'] = {'type': 'INTEGER', 'nullable': True}
            order.append(f'{shared}{SOURCE_SUFFIX}')
        for question in questions:
            if question['key'] in CODE_ANSWERED:
                continue
            if MATTERS and question['key'] == 'legal_severity':
                props['legal_matters'] = {'type': 'ARRAY', 'items': matter_schema()}
                order.append('legal_matters')
            add(question['key'], {'type': 'STRING', 'enum': levels(question)}, _cited(question))
            # The seriousness of the most serious legal matter, asked right after it (v6: GRAVITY 'asked').
            if GRAVITY and GRAVITY.get('asked') and question['key'] == GRAVITY.get('after'):
                add(GRAVITY['question'], {'type': 'STRING', 'enum': [name for name, _ in GRAVITY['levels']] + [UNKNOWN]}, False)
        for key, _, items, _ in LISTS.get(score, []):
            item = {'type': 'OBJECT', 'properties': {'item': {'type': 'STRING', 'enum': [name for name, _ in items]}, 'source': {'type': 'INTEGER', 'nullable': True}},
                    'required': ['item', 'source'], 'propertyOrdering': ['item', 'source']}
            props[key] = {'type': 'ARRAY', 'items': item}
            order.append(key)
        out['properties'][score] = {'type': 'OBJECT', 'properties': props, 'required': order, 'propertyOrdering': order}
        out['required'].append(score)
        out['propertyOrdering'].append(score)
    tag = {'type': 'OBJECT', 'properties': {'tag': {'type': 'STRING', 'enum': TAG_NAMES_OFFERED}, 'source': {'type': 'INTEGER', 'nullable': True}},
           'required': ['tag', 'source'], 'propertyOrdering': ['tag', 'source']}
    other = {'type': 'OBJECT', 'properties': {'label': {'type': 'STRING'}, 'source': {'type': 'INTEGER', 'nullable': True}},
             'required': ['label', 'source'], 'propertyOrdering': ['label', 'source']}
    out['properties']['tags'] = {'type': 'ARRAY', 'items': tag}
    lists = ['tags']
    if OTHER_TAGS:
        out['properties']['other_tags'] = {'type': 'ARRAY', 'items': other}
        lists.append('other_tags')
    out['required'] += lists
    out['propertyOrdering'] += lists
    return out


def full_schema(base, cited=True):
    """base (search_first.COMPANY_AI_SCHEMA) with the scorecard answered first, before the summaries."""
    base = lean_schema(base) if LEAN_PROMPT else base
    schema = {**base, 'properties': {**base['properties'], 'rubric': rubric_schema(cited)}}
    schema['required'] = list(base['required']) + ['rubric']
    order = list(base['propertyOrdering'])
    order.insert(order.index('identified') + 1, 'rubric')
    schema['propertyOrdering'] = order
    return schema


TITLES = {'audit': 'Org health', 'qualityOfLife': 'Quality of life', 'impact': 'Impact'}


def prompt_section(sources=True, cited=True):
    lines = ['## Employer scorecard (`rubric`)',
             'Answer every question with the level that fits best. '
             + ('Judge from the evidence: well-established general facts (what a hospital or a bank does) can help, but every claim '
                "about this employer's own record needs an evidence number. " if LEAN_PROMPT else 'Judge from the evidence and well-established facts only. ')
             + 'Answer '
             "`unknown` when the evidence doesn't settle a question: don't infer from the industry, the company's size or general "
             'impressions. Where a question has `none_found`, that is the answer when the evidence (public records included) shows nothing.']
    if cited:
        lines.append('Levels marked † are claims about this employer\'s own record: give the number [n] of the evidence item that supports '
                     f'it in the question\'s `{SOURCE_SUFFIX}` field. A † answer without a real evidence number is not counted, so when no item '
                     'supports it, answer `unknown` (or the unmarked level that fits) rather than guess. Unmarked levels take a null source.')
    for score, questions in RUBRIC.items():
        lines.append(f'\n### {TITLES[score]} (`rubric.{score}`)')
        shared = NUMBER_SOURCE.get(score)
        for key, text, _ in NUMBERS.get(score, []):
            lines.append(f'- `{key}`: {text}' + (' (give its source)' if cited and not shared else '') + '.')
        if shared and NUMBERS.get(score) and cited:
            lines.append(f'- `{shared}{SOURCE_SUFFIX}`: the evidence number of the review page these numbers come from (the one with the most reviews)'
                         + ('; give only numbers from that page, null for the rest.' if LEAN_PROMPT else '.'))
        for question in questions:
            if question['key'] in CODE_ANSWERED:
                continue
            if MATTERS and question['key'] == 'legal_severity':
                lines.append(matters_prompt_line())
            described = '; '.join(f'`{name}`' + ('†' if cited and cite else '') + (f' = {text}' if text else '')
                                  for name, _, text, cite in question['levels'])
            lines.append(f"- `{question['key']}`: {question['ask']} {described}" + ('; `unknown`' if question['unknown'] else '') + '.')
            if GRAVITY and GRAVITY.get('asked') and question['key'] == GRAVITY.get('after'):
                described = '; '.join(f'`{name}` = {text}' for name, text in GRAVITY['levels'])
                lines.append(f"- `{GRAVITY['question']}`: {GRAVITY['ask']} {described}; `unknown` when there is no legal matter.")
        for key, text, items, _ in LISTS.get(score, []):
            lines.append(f'- `{key}`: {text} Pick any that apply' + (', each with its evidence number' if cited else '') + ' (an empty list if none): '
                         + '; '.join(f'`{name}`' + (f' = {desc}' if desc else '') for name, desc in items) + '.')
    lines.append('\n### Tags (`rubric.tags`' + (', `rubric.other_tags`)' if OTHER_TAGS else ')'))
    lines.append('Add each of these that the evidence shows' + (', with its evidence number' if cited else '') + ': '
                 + '; '.join(f'`{name}` = {text}' for name, text in TAGS_OFFERED) + '.')
    if OTHER_TAGS:
        lines.append('In `other_tags`, add other short, verifiable facts worth a badge (a certification, an ownership model, a working '
                     'pattern such as "paid volunteer days"), each with its evidence number. No opinions or marketing phrases.')
    return '\n'.join(lines) + '\n'


SUMMARY_FIELDS = {'audit': 'summary', 'impact': 'impactSummary', 'qualityOfLife': 'employeeQualityOfLifeSummary'}
MIN_SUMMARY_WORDS = 80
CITATION = re.compile(r'\[(\d+(?:\s*,\s*\d+)*)\]')


def word_count(text):
    """Words in a summary, citation markers left out."""
    return len(CITATION.sub('', text or '').split())


def summary_instructions(style='v1'):
    """style 'v1': "about 100-150 words, never under 80" (Flash-Lite still wrote 14-16% under 80). 'floor': a sentence
    count as well as words, which small models follow more reliably, and a floor of 90."""
    length = {'v1': 'in about 100-150 words, never under 80',
              'floor': 'in 4-6 sentences and 100-150 words; a summary under 90 words is too short, even when evidence is thin (then say what was and wasn\'t found)',
              'long': 'in 5-7 sentences and 120-180 words; never under 100 words, even when evidence is thin (then say what was and wasn\'t found)'}[style]
    if POSITIVE_SUMMARIES:
        return ('## Summaries\n'
                f'Write each summary (`audit.summary`, `impact.impactSummary`, `qualityOfLife.employeeQualityOfLifeSummary`) {length}. '
                'The summaries describe only strengths and what the research did not find; they never describe a negative finding '
                '(a lawsuit, enforcement, complaint, controversy, layoff, safety incident, or criticism in reviews). Record those in the '
                'scorecard answers above, which must still capture every finding: this section changes only the summaries, and for '
                'them it replaces "do not soften negative findings". Cover the strengths the evidence shows (what the employer does, '
                'its stability, its record where nothing was found, what employees praise, its impact), and say what the research '
                'checked and did not find. Never say or imply that something was not found, or that a record is clean, when the '
                'evidence shows otherwise: where a topic has findings, leave it out of the summary rather than describe it. Cite '
                'evidence inline as [n] (the numbers of the research evidence below) right after each claim it supports, e.g. '
                '"Employees praise its training [8]." The `audit` fields are the organisation\'s health (stability, legitimacy and '
                'record): don\'t call the evaluation or summary an audit, an audit profile or an audit score.'
                + (OWN_WORDS_LINE if OWN_WORDS else '') + '\n')
    findings = ('a few specific findings, each from the evidence that states it' if CITED_SUMMARIES
                else 'a few specific findings with what they mean for someone applying')
    # 2026-10-04 (python/experiments/2026-10-04_not_found_prompt_rule.ipynb): naming the search as the subject, with no
    # citation, and showing the two wrong forms took the free rules' drops of uncited judgements and cited denials from
    # 0.67 an answer to 0 on the prompt test set, and the honest not-found lines kept from 0.73 to 1.60; answers moved no
    # more than the asking's own noise.
    cited = (' Every sentence cites the evidence item that states it, except a plain line saying what the research didn\'t find, '
             'which names the search as its subject and cites nothing (e.g. "Web search found no reports of layoffs."; never '
             '"Public records show no layoffs [4]." or "No reports of layoffs appear."): no closing verdict, overall assessment or '
             'advice to applicants.'
             if CITED_SUMMARIES else '')
    return ('## Summaries\n'
            f'Write each summary (`audit.summary`, `impact.impactSummary`, `qualityOfLife.employeeQualityOfLifeSummary`) {length}: '
            f'{findings}. Cite evidence inline '
            'as [n] (the numbers of the research evidence below) right after each claim it supports, e.g. "Employees rate it 1.8/5 [8]." '
            f'Every negative finding needs a citation.{cited} The `audit` fields are the organisation\'s health (stability, legitimacy and legal '
            'record): don\'t call the evaluation or summary an audit, an audit profile or an audit score (the employer\'s own audited '
            'accounts or independent audits of it can be mentioned).'
            + (' State findings as what the cited sources report or show ("court records show...", "reviewers describe...", '
               '"regulators fined..."), not as your own verdict, and without softening them.'
               # The owner's ask (2026-10-04): no legally heavier words for what reviewers or posts say ("some employee
               # accounts allege ..." from one review); a lawsuit's "alleges" is the accurate word and stays. On the prompt test
               # set the claim check found no loss of factuality (experiments/2026-10-04_plain_verbs_prompt_rule).
               + ' Use plain verbs that fit the source: reviewers mention, describe or say; records and reports show or say; a lawsuit, '
                 'complaint or charge alleges. Don\'t write that reviewers, employees or posts "allege", "assert" or "accuse": those words '
                 'belong to legal filings.'
               # 2026-10-04 (experiments/2026-10-04_mission_verdicts_prompt_rule): the claim check's failing summary sentences were
               # the model's own verdicts on an ordinary business's mission; asked not to add them, unsupported or contradicted
               # sentences fell from 11 to 6 on the prompt test set.
               + ' For an employer with no social mission of its own, describe what it does and what its sources report; don\'t add '
                 'that it lacks a social mission, or that its giving or programmes are peripheral or secondary: no source says so, and '
                 'the scorecard records it.'
               # 2026-10-04 (experiments/2026-10-04_knowledge_prompt_rule): recurrence words on one review, and names, dates and causes
               # the cited item doesn't hold ("Royal Philips", "a MOVEit incident"); asked not to, unsupported sentences fell 6 to 2.
               + ' One review is "one reviewer"; "often", "frequently", "repeatedly" or "consistently" need several reviews in the '
                 'evidence or the review site\'s own summary. Add nothing from your own knowledge: every name, date, figure and cause in '
                 'a sentence must be in an item it cites.' if ATTRIBUTED_SUMMARIES else '')
            + (OWN_WORDS_LINE if OWN_WORDS else '')
            + '\n')


EXPAND_PROMPT = """This {title} summary about the employer "{name}" is too short ({words} words). Rewrite it longer: 4-6 sentences
and 100-150 words, staying on its topic ({topic}). Keep every finding and every [n] citation it has. Add only on-topic detail from the
numbered evidence below, citing items by their numbers (1 to {count}) right after the claim they support. Where the evidence has
nothing more on this topic, say briefly what it does and doesn't show; don't pad, and don't bring in other topics. Follow these rules:

{rules}
## Summary
{summary}

{evidence}"""
EXPAND_SCHEMA = {'type': 'OBJECT', 'properties': {'summary': {'type': 'STRING'}}, 'required': ['summary']}
SUMMARY_TOPICS = {'audit': "the employer's legitimacy, stability, and legal and financial record",
                  'impact': 'its real-world social and environmental impact', 'qualityOfLife': 'what working there is like'}


def clean_citations(text, evidence_count):
    """Citation markers with only real evidence numbers (1..evidence_count): a marker citing nothing real is removed,
    so every hover in the UI finds a source."""
    def keep(match):
        numbers = [n for n in (int(x) for x in match.group(1).split(',')) if 1 <= n <= evidence_count]
        return '[' + ', '.join(map(str, numbers)) + ']' if numbers else ''
    return re.sub(r'\s*\[\s*\]', '', CITATION.sub(keep, text or '')).replace(' .', '.')


def legal_rules(template_text):
    """The prompt's legal attribution section, for prompts that rewrite summaries."""
    match = re.search(r'## LEGAL DISCLOSURE.*?(?=\n## )', template_text, re.S)
    return match.group(0).strip() + '\n' if match else ''


# Replaces search_first.EVIDENCE_INSTRUCTIONS for the scorecard: summaries cite [n], and no "keep that score moderate".
EVIDENCE_INSTRUCTIONS = """## Research evidence
You have no web search tool for this task. The web search results below were gathered for you about this employer
(numbered, with each source's domain and date where known). Base the evaluation on this evidence and on well-established
facts you are confident about. Where a section has no results, no public evidence was found: say so rather than guessing.
Attribute claims as the legal guidelines above require, and cite them as [n].
"""


def rubric_template(base_template, cited=True, summary_style='v1'):
    """The prompt template with the scorecard and summary instructions before the role details."""
    marker = '## Role Details'
    assert marker in base_template
    shape = '  "rubric": { "audit": {...}, "qualityOfLife": {...}, "impact": {...}, "tags": [...]' + (', "other_tags": [...]' if OTHER_TAGS else '') + ' },\n'
    template = lean_template(base_template) if LEAN_PROMPT else base_template
    template = template.replace('{\n  "location_fallback"', '{\n' + shape + '  "location_fallback"', 1)
    return template.replace(marker, prompt_section(cited=cited) + '\n' + summary_instructions(summary_style) + '\n' + marker, 1)


# The live prompt's lines the scorecard replaces (v5): scores come from the scorecard, so the model gives none of its own,
# and the old score guidance contradicted it ("50 means side social good"). Each (old, new); new None drops the line.
LEAN_REPLACEMENTS = [
    ('Do background research and return ONLY valid JSON evaluating this company in three dimensions:',
     'Evaluate this company from the research evidence below and return ONLY valid JSON in three dimensions:'),
    ('  "audit": { "summary": "string", "companyQuality": number, "redFlags": number },', '  "audit": { "summary": "string" },'),
    ('  "impact": { "impactSummary": "string", "impactScore": number },', '  "impact": { "impactSummary": "string" },'),
    ('  "qualityOfLife": { "employeeQualityOfLifeSummary": "string", "employeeQualityOfLifeScore": number }',
     '  "qualityOfLife": { "employeeQualityOfLifeSummary": "string" }'),
    ('- **Cite Data Sources:** Reference public data types where applicable (SEC EDGAR filings, public job descriptions, Glassdoor/Blind review trends, news reporting).',
     '- **Cite the Evidence:** Put the number [n] of the evidence item behind each claim right after it; every claim about this employer\'s own record needs one.'),
    ('Take points off the impact score for speculative companies without direct measurable impact.', None),
]
SCORING_RULES = re.compile(r'Scoring rules \(0-100\):\n(?:[-* ].*\n)+\n?')


# v11: the live prompt's Impact Focus section, replaced whole (None keeps it).
IMPACT_FOCUS = None
IMPACT_FOCUS_SECTION = re.compile(r'## Impact Focus\n.*?(?=\n## )', re.S)


def lean_template(base_template):
    """The live prompt without the direct scores and their guidance (LEAN_PROMPT)."""
    template, n = SCORING_RULES.subn('', base_template)
    assert n == 1, 'the live prompt\'s scoring rules changed'
    for old, new in LEAN_REPLACEMENTS:
        assert old in template, old
        template = template.replace(old + '\n', '', 1) if new is None else template.replace(old, new, 1)
    if IMPACT_FOCUS is not None:
        template, n = IMPACT_FOCUS_SECTION.subn(IMPACT_FOCUS.rstrip('\n') + '\n', template)
        assert n == 1, 'the live prompt\'s Impact Focus changed'
    return template


def lean_schema(base):
    """search_first.COMPANY_AI_SCHEMA without the direct scores (LEAN_PROMPT): only the summaries."""
    import copy
    schema = copy.deepcopy(base)
    for part, scores in (('audit', ['companyQuality', 'redFlags']), ('impact', ['impactScore']), ('qualityOfLife', ['employeeQualityOfLifeScore'])):
        section = schema['properties'][part]
        for key in scores:
            section['properties'].pop(key)
            section['required'].remove(key)
            section['propertyOrdering'].remove(key)
    return schema


def training_section():
    """The scorecard questions for reading a written report instead of evidence (no sources)."""
    return (prompt_section(cited=False)
            .replace('Judge from the evidence and well-established facts only.', 'Judge from the report only.')
            .replace('when the evidence (public records included) shows nothing', 'when the report mentions nothing')
            .replace("when the evidence doesn't settle", "when the report doesn't settle")
            .replace('that the evidence shows', 'that the report shows'))


LEGAL_RESET = {'legal_status': 'no_issue', 'legal_pattern': 'none', 'issue_recency': 'no_issue'}
# Overall sentiment follows the review rating whenever there is one: the rating is the fact and these bands are ours
# (Flash-Lite called a cited 1.8/5 "mixed").
SENTIMENT_BANDS = [(4.2, 'very_positive'), (3.6, 'positive'), (3.0, 'mixed'), (2.4, 'negative'), (0.0, 'very_negative')]


# An industry with recognised harms (2026-10-01, the user's call: Lockheed Martin scored 85 on impact with its area cited as
# harmful_industry, harm "none" and defence as a core mission): when impact_area is harmful_industry (a cited answer), the
# impact answers follow from it: harm at its top level (whose own definition lists weapons, predatory lending, fossil
# extraction, gambling and crypto), and no social mission. The conduct answers (mission_first, impact_washing) are left
# as the model gave them. None: the answers as given.
HARMFUL_INDUSTRY = None


# Job freedom (v6) from the two questions it replaced, for answers given before it (scored as they are, READS): each
# answer's step from the ordinary one, added up.
JOB_FREEDOM_FROM = {'creative_agency': {'very_high': 2, 'high': 1, 'some': 0, 'low': -1}, 'schedule_flexibility': {'high': 1, 'some': 0, 'rigid': -1}}


def derive_job_freedom(qol):
    """A quality-of-life part with `job_freedom` set from creative agency and schedule flexibility when it has neither it
    nor an answer to both missing: the sum of their steps (2+ very high, 1 high, 0 some, below 0 low), citing the source
    of the answer that set its direction. Unchanged when job freedom isn't a question or is answered."""
    if not any(q['key'] == 'job_freedom' for q in RUBRIC.get('qualityOfLife', [])) or qol.get('job_freedom') not in (None, ''):
        return qol
    steps = [(JOB_FREEDOM_FROM[key][qol[key]], qol.get(f'{key}{SOURCE_SUFFIX}')) for key in JOB_FREEDOM_FROM if qol.get(key) in JOB_FREEDOM_FROM[key]]
    if not steps:
        return qol
    total = sum(step for step, _ in steps)
    level = 'very_high' if total >= 2 else 'high' if total == 1 else 'some' if total == 0 else 'low'
    out = {**qol, 'job_freedom': level}
    if total:
        lead = max((pair for pair in steps if pair[0] * total > 0), key=lambda pair: abs(pair[0]))
        out[f'job_freedom{SOURCE_SUFFIX}'] = lead[1]
    return out


# v7 (see _v7_overrides): questions merged into one, read from the answers they replaced for answers given before them
# (READS): {new key: {'from': {old key: {level: step from the ordinary}}, 'levels': [(at least, level)]}}. The steps' mean,
# rounded down, or the worst step when one is below 0.
FOLDS = {}
# v7: answers moved into the review themes: {old key: {level: (list key, item)}}.
TO_THEMES = {}
# v7: review levels from the sub-ratings the answer took from an employee review page (the guide's bands):
# [(key, [rating keys, averaged], [(at least, level)], levels kept whatever the rating, levels kept when the rating is in the top band)].
REVIEW_BANDS = []
# Review levels above the ordinary one that need a sub-rating behind them (unrated_capped): {question: {above, to}}.
UNRATED_CAPS = {}
# v7: a level one answer implies of another (implied_levels): [{score, when: [question, [levels]], key, from: [levels], to}].
IMPLIED_LEVELS = []
# v7: complaint and praise themes count only from an employee review site's page, or a class, collective or representative
# action its workers brought (guide 6.5: AHS's 200-worker overtime suit).
THEMES_FROM_REVIEWS = False
WORKERS_ACTION = re.compile(r'\b(?:class|collective|representative)[- ]actions?\b|\bclass settlement\b|\bPAGA\b', re.I)


def derive_folds(qol):
    """A quality-of-life part with each merged question (FOLDS) set from the answers it replaced, and answers moved into the
    review themes (TO_THEMES), for answers given before v7. Unchanged when they're answered, or aren't questions."""
    keys = {question['key'] for question in RUBRIC.get('qualityOfLife', [])}
    out = qol
    for key, fold in FOLDS.items():
        if key not in keys or out.get(key) not in (None, ''):
            continue
        steps = [(fold['from'][old][out[old]], out.get(f'{old}{SOURCE_SUFFIX}')) for old in fold['from'] if out.get(old) in fold['from'][old]]
        if not steps:
            continue
        values = [step for step, _ in steps]
        combined = min(values) if min(values) < 0 else math.floor(sum(values) / len(values))
        out = {**out, key: next(level for bound, level in fold['levels'] if combined >= bound)}
        source = next((n for step, n in steps if step == combined and n is not None), None)
        if source is None:
            source = next((n for _, n in steps if n is not None), None)
        if source is not None:
            out[f'{key}{SOURCE_SUFFIX}'] = source
    for old, moves in TO_THEMES.items():
        if old in keys or out.get(old) not in moves:
            continue
        list_key, item = moves[out[old]]
        listed = [x for x in out.get(list_key) or [] if isinstance(x, dict)]
        if item not in {x.get('item') for x in listed}:
            out = {**out, list_key: listed + [{'item': item, 'source': out.get(f'{old}{SOURCE_SUFFIX}')}]}
    return out


def unrated_capped(qol, given):
    """v7 (2026-10-04, the improvement agent's cycle 8 finding): a review level above the ordinary one with no
    sub-rating behind it counts as the ordinary level, whether the model gave it or it was read through the folds (so
    the score breakdown's "what if" rows and the score agree). The model called treatment respectful or very
    respectful in 15 of 135 benchmark runs on an overall rating, a few reviews or a branding page; no hand sheet ever
    does (UNRATED_CAPS). `given` is kept for the call's shape."""
    out = qol
    for key, cap in (UNRATED_CAPS or {}).items():
        ratings = next((r for k, r, *_ in REVIEW_BANDS if k == key), [])
        rated = any(isinstance(qol.get(r), (int, float)) and not isinstance(qol.get(r), bool) and 0 < qol.get(r) <= 5 for r in ratings)
        if not rated and out.get(key) in cap['above']:
            out = {**out, key: cap['to']}
            out.pop(f'{key}{SOURCE_SUFFIX}', None)
    return out


def implied_levels(answers):
    """v7 (2026-10-04, guide 5.8): a level one answer implies of another (IMPLIED_LEVELS), citing what the first cites. A
    profit-heavy practice (a federal regulator, or two or more state regulators, alleging it deceives or overcharges its
    customers) makes `harm` at least minor, and so does an exploitative one (so a worse answer never scores higher in the
    breakdown): the model had answered Mavis Tire's attorney-general settlements and H&R Block's FTC case profit-heavy
    with no harm in 4 of 6 runs, where both sheets say minor. Applied when scoring, so an answer the claim check drops
    takes its implication with it."""
    for rule in IMPLIED_LEVELS or []:
        part = answers.get(rule['score'])
        key, levels = rule['when']
        if isinstance(part, dict) and part.get(key) in levels and part.get(rule['key']) in (None, *rule['from']):
            source = part.get(f"{rule['key']}{SOURCE_SUFFIX}") if rule.get('keep_source') else part.get(f'{key}{SOURCE_SUFFIX}')
            answers[rule['score']] = {**part, rule['key']: rule['to'], f"{rule['key']}{SOURCE_SUFFIX}": source}
    return answers


SUB_RATINGS = 'sub_ratings'   # 9.92.0: the category ratings' own review page (sub_ratings_source), NumberFacts.ts's SUB_RATINGS
SUB_RATING_KEYS = ('rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security', 'rating_management', 'rating_culture',
                   'rating_career')


def number_source_of(score, part, key):
    """9.92.0 (server NumberFacts.numberSourceOf): the evidence number a review number cites: a category rating its own page's
    (`sub_ratings_source`) when one is given, every other number the shared page's (`review_numbers_source`)."""
    part = part or {}
    own = part.get(f'{SUB_RATINGS}{SOURCE_SUFFIX}')
    if score == 'qualityOfLife' and key in SUB_RATING_KEYS and isinstance(own, int) and not isinstance(own, bool):
        return own
    shared = NUMBER_SOURCE.get(score)
    return part.get(f'{shared}{SOURCE_SUFFIX}') if shared else part.get(f'{key}{SOURCE_SUFFIX}')


def banded_rating(value):
    """9.92.0: the rating sentimentBands reads, at one decimal (server NumberFacts.bandedRating)."""
    return round(value * 10 + 1e-6) / 10


# 9.94.0 (the coordinator, from scoringGuide 10.41's rule; server CompanyScorecard.FINDING_FLOORS): a treatment level cited
# to another item than the review page (a settled or upheld discrimination, harassment or retaliation matter brought by staff)
# is a floor: the worse of it and the ratings' band stands, so a finding always costs points.
FINDING_FLOORS = {'treatment': ('very_respectful', 'respectful', 'mixed', 'poor', 'hostile', 'harassment_or_discrimination')}


def finding_floor(key, given, level, given_source, page):
    """Whether a given level stands over its ratings' band: worse than the band and cited to another item than the page."""
    order = FINDING_FLOORS.get(key)
    if not order or given not in order or level not in order:
        return False
    return isinstance(given_source, int) and not isinstance(given_source, bool) and given_source != page and order.index(given) > order.index(level)


def banded(qol):
    """v7: each banded review level (REVIEW_BANDS) set from the sub-ratings the answer took from an employee review page,
    citing that page; a level a rating can't show (abuse, harassment, burnout; a standout when the rating is in the top
    band) stays as given."""
    if not REVIEW_BANDS or not NUMBER_SOURCE.get('qualityOfLife'):
        return qol
    out = qol
    for key, ratings, bands, kept, kept_top in REVIEW_BANDS:
        source = number_source_of('qualityOfLife', qol, ratings[0])
        values = [qol.get(r) for r in ratings if isinstance(qol.get(r), (int, float)) and not isinstance(qol.get(r), bool) and 0 < qol.get(r) <= 5]
        if not values or not isinstance(source, int):
            continue
        level = next(name for bound, name in bands if sum(values) / len(values) >= bound - 1e-9)
        given = out.get(key)
        if given in kept or (given in kept_top and level == bands[0][1]):
            continue
        folded = any(out.get(old) not in (None, '') for old in (FOLDS.get(key) or {}).get('from', {}))   # an old answer's fold
        if not folded and finding_floor(key, given, level, out.get(f'{key}{SOURCE_SUFFIX}'), source):
            continue
        if (given, out.get(f'{key}{SOURCE_SUFFIX}')) != (level, source):
            out = {**out, key: level, f'{key}{SOURCE_SUFFIX}': source}
    return out


def review_weight(count):
    """How much a review-based answer counts for the reviews behind it (the user's call, 2026-10-03: "the more reviews we
    find, the more it multiplies the other review scores; fewer reviews found: scores in either direction count less"):
    n / (n + k), so 5 reviews count 20%, 20 count half, 100 count 83% and 1,000 count 98%."""
    return count / (count + REVIEW_EVIDENCE['prior_reviews'])


def answer_review_weight(qol, key):
    """The review weight of a quality-of-life answer: its source's in `review_counts` (an employee review page it cites;
    the review numbers share theirs), else 1 (not from reviews, or weighed before v6)."""
    counts = qol.get('review_counts') if REVIEW_EVIDENCE else None
    if not isinstance(counts, dict):
        return 1.0
    numbers = {k for k, _, _ in NUMBERS.get('qualityOfLife', [])}
    source = number_source_of('qualityOfLife', qol, key) if key in numbers else qol.get(f'{key}{SOURCE_SUFFIX}')
    count = counts.get(str(source))
    return review_weight(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else 1.0


def item_review_weight(qol, source):
    """The review weight of a list item (a complaint or praise theme) citing `source`: 1 unless it's a review page."""
    counts = qol.get('review_counts') if REVIEW_EVIDENCE else None
    count = counts.get(str(source)) if isinstance(counts, dict) else None
    return review_weight(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else 1.0


def weighted_rating(qol):
    """The review rating weighed for its reviews: the ordinary rating plus its weight times the difference (a Bayesian
    average toward the ordinary 3.5), or as given before v6."""
    rating = qol.get(REVIEW_RATING)
    if not (REVIEW_EVIDENCE and isinstance(rating, (int, float))):
        return rating
    w = answer_review_weight(qol, REVIEW_RATING)
    return REVIEW_EVIDENCE['prior'] + w * (rating - REVIEW_EVIDENCE['prior'])


def normalize(answers):
    """Answers with the rules code owns applied: overall sentiment from the review rating (v6: weighed by the reviews
    behind it); an industry with recognised harms (HARMFUL_INDUSTRY); a staffing agency or job board with no social
    mission of its own (v6 AGENCY); job freedom from the two questions it replaced (v6); v7's merged questions and review
    levels from the sub-ratings (FOLDS, TO_THEMES, REVIEW_BANDS)."""
    answers = renamed_levels(answers)
    impact = answers.get('impact') or {}
    if HARMFUL_INDUSTRY and impact.get('impact_area') == 'harmful_industry':
        answers['impact'] = {**impact, **HARMFUL_INDUSTRY}
    elif AGENCY and impact.get('agency') and not ((answers.get('audit') or {}).get('registered_nonprofit')):
        answers['impact'] = mission_reset(impact)
    answers = implied_levels(answers)
    given = dict(answers.get('qualityOfLife') or {})
    qol = unrated_capped(banded(derive_folds(derive_job_freedom(given))), given)
    rating = weighted_rating(qol)
    if isinstance(rating, (int, float)) and 0 < rating <= 5:
        shown = banded_rating(rating)   # 9.92.0: read at one decimal (an edge rating above 3.5 had always fallen a band)
        qol['overall_sentiment'] = next(level for bound, level in SENTIMENT_BANDS if shown >= bound - 1e-9)
        answers['qualityOfLife'] = qol
    elif qol is not given:
        answers['qualityOfLife'] = qol
    return answers


def renamed_levels(answers):
    """A copy of the answers with levels a later version renamed given their new names (LEVEL_RENAMES)."""
    answers = dict(answers or {})
    for score in SCORES:
        part = answers.get(score)
        if not isinstance(part, dict):
            continue
        hits = {key: names[part[key]] for key, names in LEVEL_RENAMES.items() if part.get(key) in names}
        if hits:
            answers[score] = {**part, **hits}
    return answers


def mission_reset(impact):
    """An impact part with no social mission of its own (AGENCY: the ordinary answers to the mission questions), its
    mission_first no better than an ordinary business's; harm and conduct answers as given."""
    out = {**impact, **AGENCY}
    if out.get('mission_first') in ('mission_first', 'balanced'):
        out['mission_first'] = 'ordinary_business'
        out.pop(f'mission_first{SOURCE_SUFFIX}', None)
    return out


def review_family(domain):
    """The review site an item is on ('glassdoor', 'indeed', ...): a page without a count borrows one only from its own site."""
    import evidence_meta
    match = evidence_meta.REVIEW_HOST.search((domain or '').lower())
    return match.group(0).strip('.').split('.')[0] if match else ''


def review_count_for(evidence, source):
    """How many reviews an employee review page stands on: its stated count; else the most another aggregate page of the
    same site states; else REVIEW_EVIDENCE's assumed count."""
    item = (evidence or {}).get(source) or {}
    if isinstance(item.get('reviews'), int):
        return item['reviews']
    family = review_family(item.get('domain'))
    counts = [x['reviews'] for x in (evidence or {}).values()
              if x.get('review_kind') == 'main' and isinstance(x.get('reviews'), int) and review_family(x.get('domain')) == family]
    return max(counts) if counts else REVIEW_EVIDENCE['assumed_reviews']


# ── Legal matters (v8) ───────────────────────────────────────────────────────────────────────────
MATTER_FIELDS = {
    'kind': ['wage_hour', 'discrimination_harassment', 'safety', 'retaliation_or_labour_rights', 'consumer_or_patient_harm',
             'fraud_or_financial', 'privacy_or_data', 'environment', 'antitrust_or_bribery', 'contract_or_business', 'other'],
    'about': ['workers', 'customers_or_people_served', 'investors', 'the_public', 'another_company'],
    'brought_by': ['government', 'class_or_collective', 'individual', 'company'],
    'outcome': ['alleged_or_pending', 'dismissed', 'settled', 'ruled_against', 'penalised', 'criminal_resolution'],
}
MATTER_ORDER = {'legal_severity': ['none_found', 'minor', 'moderate', 'serious', 'severe'],
                'worker_protection': ['none_found', 'minor', 'notable', 'serious'],
                'regulatory_enforcement': ['none_found', 'minor', 'significant', 'severe'],
                'legal_pattern': ['none', 'isolated', 'several', 'recurring']}
STATUS_OF = {'alleged_or_pending': 'alleged_or_pending', 'dismissed': 'alleged_or_pending', 'settled': 'settled',
             'ruled_against': 'ruled_against_or_penalised', 'penalised': 'ruled_against_or_penalised', 'criminal_resolution': 'criminal_conviction'}
RESOLVED = ('settled', 'ruled_against', 'penalised', 'criminal_resolution')
SERIOUS_MISCONDUCT = ('discrimination_harassment', 'safety', 'consumer_or_patient_harm')


def matter_schema():
    props = {key: {'type': 'STRING', 'enum': values} for key, values in MATTER_FIELDS.items()}
    props.update({'amount_usd': {'type': 'NUMBER', 'nullable': True}, 'grave': {'type': 'BOOLEAN'},
                  'year': {'type': 'INTEGER', 'nullable': True}, 'source': {'type': 'INTEGER', 'nullable': True}})
    order = list(MATTER_FIELDS) + ['amount_usd', 'grave', 'year', 'source']
    return {'type': 'OBJECT', 'properties': props, 'required': order, 'propertyOrdering': order}


def matters_prompt_line():
    pick = lambda key: ', '.join(f'`{v}`' for v in MATTER_FIELDS[key])
    return ('- `legal_matters`: before the legal questions, list each distinct legal or enforcement matter the evidence states about '
            f"this employer, most serious first (at most {MATTERS.get('max', 10)}; an empty list when there is none): `kind` ({pick('kind')}); "
            f"`about` whom ({pick('about')}); `brought_by` ({pick('brought_by')}; `class_or_collective` is a class, collective or "
            f"representative action, California PAGA claims included); `outcome` ({pick('outcome')}); `amount_usd`: what it ended in "
            '(settlement, judgment, penalty or back pay) in US dollars, other currencies converted at about today\'s rate, this '
            "employer's share when several are named; null when no amount is stated or it's still pending; `grave`: true for deaths, "
            'abuse, forced or child labour, or endangering the public; `year`; and `source`, its evidence number. Several reports of one '
            'case are one matter; a penalty database page lists several matters, each with its own amount. Matters of another '
            'company with a similar name are left out. Code sets the legal answers below from these facts.')


def matter_severity(matter):
    """One matter's legal_severity by v7's lines."""
    outcome, amount, by = matter.get('outcome'), matter.get('amount_usd') or 0, matter.get('brought_by')
    if outcome == 'criminal_resolution' or (matter.get('grave') and outcome in RESOLVED):
        return 'severe'
    if outcome == 'dismissed':
        return 'minor'
    if by == 'class_or_collective' or matter.get('grave'):
        return 'serious'
    if outcome in RESOLVED:
        return 'serious' if amount >= 1_000_000 else 'moderate' if amount >= 100_000 else 'minor'
    if by == 'government' or (by == 'individual' and matter.get('kind') in SERIOUS_MISCONDUCT):
        return 'moderate'
    return 'minor'


def matters_levels(matters, size, text_of=None):
    """{question: (level, source)} the facts set: legal_severity and legal_status from the most serious matter,
    worker_protection from the workers' matters' total, regulatory_enforcement from the government's, legal_pattern from
    the count (v7's lines)."""
    rank = lambda key, level: MATTER_ORDER[key].index(level)
    out = {}
    worst = max(matters, key=lambda m: (rank('legal_severity', matter_severity(m)), m.get('outcome') in RESOLVED, m.get('amount_usd') or 0))
    out['legal_severity'] = (matter_severity(worst), worst['source'])
    status = STATUS_OF.get(worst.get('outcome'), 'alleged_or_pending')
    # 9.127.0 (the owner's ruling of 2026-10-27, scoringGuide 10.80): a criminal resolution that its item names as a deferred or
    # non-prosecution agreement, and no plea or conviction, is ruled_against_or_penalised, never criminal_conviction.
    if worst.get('outcome') == 'criminal_resolution' and text_of and item_rules.dpa_only(text_of(worst.get('source'))):
        status = 'ruled_against_or_penalised'
    out['legal_status'] = (status, worst['source'])
    workers = [m for m in matters if m.get('about') == 'workers' and m.get('outcome') != 'dismissed']
    if workers:
        total = sum(m.get('amount_usd') or 0 for m in workers if m.get('outcome') in RESOLVED)
        big = max(workers, key=lambda m: m.get('amount_usd') or 0)
        level = ('serious' if total >= 1_000_000 or any(m.get('grave') for m in workers) else
                 'notable' if total >= 100_000 or any(m.get('brought_by') == 'class_or_collective' and m.get('outcome') == 'alleged_or_pending' for m in workers)
                 else 'minor')
        out['worker_protection'] = (level, big['source'])
    government = [m for m in matters if m.get('brought_by') == 'government' and m.get('outcome') != 'dismissed']
    if government:
        total = sum(m.get('amount_usd') or 0 for m in government if m.get('outcome') in RESOLVED)
        big = max(government, key=lambda m: (m.get('outcome') == 'criminal_resolution', m.get('amount_usd') or 0))
        level = 'severe' if any(m.get('outcome') == 'criminal_resolution' for m in government) else 'significant' if total >= 100_000 else 'minor'
        out['regulatory_enforcement'] = (level, big['source'])
    counted = [m for m in matters if m.get('outcome') != 'dismissed']
    qualifying = [m for m in counted if m.get('brought_by') in ('government', 'class_or_collective') or (m.get('amount_usd') or 0) >= 100_000]
    kinds = Counter(m.get('kind') for m in qualifying)
    large = size == 'large_1000_plus'
    pattern = ('recurring' if kinds and max(kinds.values()) >= 3 else
               'several' if len(counted) >= (4 if large else 3) else 'isolated' if counted else 'none')
    out['legal_pattern'] = (pattern, None)
    return out


def apply_matters(audit, valid, text_of=None):
    """The audit part with the legal answers the cited matters set (MATTERS['mode'] 'exact': theirs wherever a matter is
    listed; 'raise': only where higher than the model's). Matters without a real evidence number are left out."""
    matters = [m for m in audit.get('legal_matters') or []
               if isinstance(m, dict) and valid(m.get('source')) and all(m.get(k) in v for k, v in MATTER_FIELDS.items())]
    audit = {**audit, 'legal_matters': matters}
    if not matters:
        return audit
    exact = MATTERS.get('mode', 'exact') == 'exact'
    for key, (level, source) in matters_levels(matters, audit.get('organisation_size'), text_of).items():
        given = audit.get(key)
        if key in MATTER_ORDER and given in MATTER_ORDER[key] and not exact and MATTER_ORDER[key].index(level) <= MATTER_ORDER[key].index(given):
            continue
        if key == 'legal_status' and not exact and audit.get('legal_severity') != level:
            continue
        audit[key] = level
        if source is not None and key in ('legal_severity', 'worker_protection', 'regulatory_enforcement'):
            audit[f'{key}{SOURCE_SUFFIX}'] = source
    return audit


MISSION_CITES = {'impact_area': None, 'mission_first': {'mission_first', 'balanced'}, 'quantified_impact': None, 'systemic_change': None,
                 'potential_payoff': None}


def gate(answers, evidence_count, evidence_dates=None, today=None, evidence=None, context=None):
    """A † answer without a real evidence number (1..evidence_count) becomes its question's fallback; tags without one
    are dropped. evidence_dates ({n: 'YYYY-MM-DD'}): a time-bound question's † answer citing a source dated before its
    window (DATE_WINDOWS) falls back too. Returns (gated answers, how many answers or tags were dropped).

    v6, with `evidence` ({n: item}, evidence_meta.prompt_evidence: dates for undated items too): a citation of a narrow
    review page (a single review, a filtered, job-title or place page) counts as none; review numbers count only from an
    employee review site's aggregate page; each quality-of-life answer cited to such a page carries how many reviews it
    stands on (`review_counts`, which weighs its points); a mission claim whose every citation is the employer's own
    description falls back to no mission unless it's a registered nonprofit (a register's record the answer cites) or a
    public body (MISSION_SOURCES). context {'agency': bool}: a staffing agency or job board (AGENCY), when known."""
    import datetime
    answers = renamed_levels(answers)
    meta = evidence or {}
    if meta and evidence_dates is None:
        evidence_dates = {n: item['date'] for n, item in meta.items() if item.get('date')}
    narrow = set((REVIEW_EVIDENCE or {}).get('narrow_kinds') or ())
    # A source on a site research may not use (research_sites.py, 2026-10-03) counts as none, in every version.
    excluded = {n for n, item in meta.items() if item.get('review_kind') in narrow or item.get('blocked')}
    valid = lambda source: isinstance(source, int) and 1 <= source <= evidence_count and source not in excluded
    day = today or datetime.date.today()

    def too_old(key, source):
        years, dated = DATE_WINDOWS.get(key), (evidence_dates or {}).get(source)
        return bool(years and dated) and datetime.date.fromisoformat(dated) < day - datetime.timedelta(days=365 * years)
    out, dropped = {}, 0
    for score, questions in RUBRIC.items():
        part = dict((answers or {}).get(score) or {})
        if score == 'qualityOfLife':
            part = derive_folds(derive_job_freedom(part))
        for key, _, _ in NUMBERS.get(score, []):
            source = number_source_of(score, part, key)   # 9.92.0: a category rating its own page when it has one
            # v6: review numbers only from an employee review site's aggregate page (Actief Interim's 5.0 was one Yelp review).
            not_reviews = bool(REVIEW_EVIDENCE and meta and NUMBER_SOURCE.get(score) and (meta.get(source) or {}).get('review_kind') != 'main')
            if part.get(key) is not None and (not valid(source) or not_reviews):
                part[key] = None
                dropped += 1
        for key, _, _, _ in LISTS.get(score, []):
            kept = [x for x in part.get(key) or [] if valid(x.get('source')) and theme_source(meta, x.get('source'))]
            dropped += len(part.get(key) or []) - len(kept)
            part[key] = kept
        for question in questions:
            answer = part.get(question['key'])
            cite = {name: c for name, _, _, c in question['levels']}.get(answer, False)
            source = part.get(f"{question['key']}{SOURCE_SUFFIX}")
            if cite and (not valid(source) or too_old(question['key'], source)):
                part[question['key']] = question['fallback']
                dropped += 1
                if question['key'] == 'legal_severity':
                    part.update(LEGAL_RESET)
        if REVIEW_EVIDENCE and meta and score == 'qualityOfLife':
            part['review_counts'] = review_counts(part, meta)
        if MATTERS and score == 'audit':
            part = apply_matters(part, valid, lambda n: (meta.get(n) or {}).get('text') if isinstance(n, int) else None)
        out[score] = part
    tags = [t for t in (answers or {}).get('tags') or [] if valid(t.get('source'))]
    others = [t for t in (answers or {}).get('other_tags') or [] if valid(t.get('source'))]
    dropped += len((answers or {}).get('tags') or []) - len(tags) + len((answers or {}).get('other_tags') or []) - len(others)
    out['tags'], out['other_tags'] = tags, others
    if meta and (MISSION_SOURCES or AGENCY):
        # A register's record (an IRS 990 via ProPublica, the Charity Commission) counts only when the answer cites it as
        # the employer's: name matches put "Affirm" (the lender) beside a charity of that name.
        cited = cited_sources(out)
        registry = next((n for n, item in sorted(meta.items()) if item.get('registry') and n in cited), None)
        if registry:
            out['audit']['registered_nonprofit'] = registry
        else:
            out['audit'].pop('registered_nonprofit', None)
    if MISSION_SOURCES and meta and out['impact'].get('impact_area') in MISSION_SOURCES['areas'] and not out['audit'].get('registered_nonprofit'):
        impact = out['impact']
        sources = [impact.get(f'{key}{SOURCE_SUFFIX}') for key, levels in MISSION_CITES.items()
                   if impact.get(key) is not None and (levels is None or impact.get(key) in levels)]
        items = [meta[n] for n in sources if valid(n) and n in meta]
        # A press release (evidence_meta.PRESS_WIRE) is the employer's own words too (2026-10-05).
        if items and all((item.get('own') or item.get('release')) and not item.get('official') for item in items):
            out['impact'] = mission_reset(impact)
            dropped += 1
    if AGENCY and context is not None:
        if context.get('agency'):
            out['impact']['agency'] = True
        else:
            out['impact'].pop('agency', None)
    return normalize(out), dropped


def theme_source(meta, source):
    """v7 (THEMES_FROM_REVIEWS): whether a complaint or praise theme's source can show one: an employee review site's page,
    or a class, collective or representative action its workers brought. Always, before v7 or without the evidence."""
    item = (meta or {}).get(source)
    if not (THEMES_FROM_REVIEWS and meta and item):
        return True
    return item.get('review_kind') == 'main' or bool(WORKERS_ACTION.search((item.get('text') or '').split(' — ')[0]))


def cited_sources(answers):
    """Every evidence number the answers cite (question sources, list items, tags)."""
    out = set()
    for score in SCORES:
        for key, value in ((answers or {}).get(score) or {}).items():
            if key.endswith(SOURCE_SUFFIX) and isinstance(value, int):
                out.add(value)
            elif isinstance(value, list):
                out |= {x.get('source') for x in value if isinstance(x, dict) and isinstance(x.get('source'), int)}
    return out | {t.get('source') for t in (answers or {}).get('tags') or [] if isinstance(t.get('source'), int)}


def review_counts(qol, evidence):
    """{str(n): reviews} for each employee review aggregate page the quality-of-life answers cite (REVIEW_EVIDENCE)."""
    cited = {v for k, v in qol.items() if k.endswith(SOURCE_SUFFIX) and isinstance(v, int)}
    cited |= {x.get('source') for key, *_ in LISTS.get('qualityOfLife', []) for x in qol.get(key) or [] if isinstance(x.get('source'), int)}
    return {str(n): review_count_for(evidence, n) for n in sorted(cited) if (evidence.get(n) or {}).get('review_kind') in ('main', 'interviews')}


# ── Scores from answers ──────────────────────────────────────────────────────────────────────────
def _questions_for(score):
    """(score the question belongs to, question) for every question a score uses."""
    own = [(score, question) for question in RUBRIC[score]]
    shared = [(other, next(x for x in RUBRIC[other] if x['key'] == key)) for other, key in SHARED.get(score, [])]
    return own + shared


def feature_names(score):
    names = []
    for owner, question in _questions_for(score):
        prefix = '' if owner == score else f'{owner}.'
        if question['kind'] == 'category':
            names += [f"{prefix}{question['key']}={name}" for name, _, _, _ in question['levels']]
        else:
            names.append(prefix + question['key'])
            if question['unknown']:
                names.append(f"{prefix}{question['key']}?")
    for key, _, _ in NUMBERS.get(score, []):
        names += [key, f'{key}?']
    for key, _, items, sign in LISTS.get(score, []):
        names += [f"{key}:{name}{'+' if sign > 0 else '-'}" for name, _ in items]
    return names + [f'tag:{name}' for name in TAG_NAMES]


def _reference_goodness(question):
    """What a not-found answer counts as: the ordinary answer's goodness from v5 on (before v5, a flat 0.5)."""
    level = (REFERENCE or {}).get(question['key'])
    goodness = _goodness(question, level) if level is not None else None
    return 0.5 if goodness is None else goodness


def _scaler_goodness(answers, key):
    """The goodness of the answer a scaled question is multiplied by (not found: its ordinary answer's)."""
    for questions in RUBRIC.values():
        for question in questions:
            if question['key'] == key:
                for score, part in answers.items():
                    if isinstance(part, dict) and key in part:
                        goodness = _goodness(question, part.get(key))
                        if goodness is not None:
                            return goodness
                return _reference_goodness(question)
    raise KeyError(key)


def reference_answers():
    """The ordinary employer (v5): every question's ordinary answer and the ordinary numbers, no list items, no tags.
    Each answer's points are measured against this one, so its own are all 0."""
    out = {}
    for score, questions in RUBRIC.items():
        part = {q['key']: REFERENCE[q['key']] for q in questions if q['key'] in (REFERENCE or {})}
        part.update({key: REFERENCE[key] for key, _, _ in NUMBERS.get(score, []) if key in (REFERENCE or {})})
        part.update({key: [] for key, *_ in LISTS.get(score, [])})
        out[score] = part
    out['tags'] = []
    return normalize(out)


def design_points(score, fitted, factor, answer_sets, fitted_names):
    """v5's points from the fitted points of DESIGN['points_from'] (by feature name, fitted_names; a feature it lacks
    starts at 0): the designed points set by hand (shown points, so a weight is the points / the stretch factor),
    not-found flags worth nothing (a not-found answer counts as the ordinary one), peer answers at their average (weighted
    by how often each is given) and fitted points scaled where asked. The caller moves the intercept so the practice
    employers' average points stay the same."""
    names = feature_names(score)
    index = {name: i for i, name in enumerate(names)}
    w = np.zeros(len(names) + 1)
    w[0] = fitted[0]
    for i, name in enumerate(fitted_names):
        if name in index:
            w[1 + index[name]] = fitted[1 + i]
    for (owner, key), per_unit in DESIGN.get('per_unit', {}).items():
        if owner == score:
            w[1 + index[key]] = per_unit / factor
    for key, per_star in DESIGN.get('per_star', {}).items():
        if key in index:
            w[1 + index[key]] = 4 * per_star / factor
    for key, per_20 in DESIGN.get('per_20_points', {}).items():
        if key in index:
            w[1 + index[key]] = 5 * per_20 / factor
    for key, items in DESIGN.get('lists', {}).items():
        for item, points in items.items():
            for name in (f'{key}:{item}+', f'{key}:{item}-'):
                if name in index:
                    w[1 + index[name]] = points / factor
    for tag in TAG_NAMES:
        w[1 + index[f'tag:{tag}']] = DESIGN.get('tags', {}).get(score, {}).get(tag, 0.0) / factor
    for name in names:
        if name.endswith('?'):
            w[1 + index[name]] = 0.0
    X = np.array([features(a, score) for a in answer_sets])
    for (owner, key), levels in DESIGN.get('tied', {}).items():
        if owner == score:
            group = [index[f'{key}={level}'] for level in levels]
            share = X[:, group].mean(axis=0)
            w[[1 + i for i in group]] = float(np.average(w[[1 + i for i in group]], weights=share)) if share.sum() else 0.0
    # A category's points set by hand, level by level (shown points): v5's impact areas, whose citation requirement left the
    # practice answers no variation to fit (all fell back to ordinary_commercial, so the fit gave every area 0).
    for (owner, key), levels in DESIGN.get('category_points', {}).items():
        if owner == score:
            for level, points in levels.items():
                w[1 + index[f'{key}={level}']] = points / factor
    for (owner, key), multiplier in DESIGN.get('after_fit', {}).items():
        if owner == score:
            w[1 + index[key]] *= multiplier
    return w


def features(answers, score, size_temper=None):
    """size_temper ({size: t}, see SIZE_TEMPER): the exposure answers a big employer gives count t of their shortfall.
    None (as in the fit) leaves the answers as given."""
    answers = normalize(answers)
    t, tempered = size_tempered(answers, size_temper) if size_temper else (1.0, set())
    g, scaled = gravity_factor(answers)
    out = []
    for owner, question in _questions_for(score):
        answer = (answers.get(owner) or {}).get(question['key'])
        if question['kind'] == 'category':
            out += [1.0 if answer == name else 0.0 for name, _, _, _ in question['levels']]
            continue
        goodness = _goodness(question, answer)
        known = goodness is not None
        factor = (t if question['key'] in tempered else 1.0) * (g if question['key'] in scaled else 1.0)
        if known and owner == 'audit' and factor != 1:   # a grave matter weighs more (8.32.0), others less
            # 9.13.0 (TEMPER_TO_ORDINARY, the exported sizeTemper.anchor): a finding counts factor of its shortfall from the
            # ordinary answer, not the best one (CompanyScorecard.ts features).
            anchor = min(1.0, _reference_goodness(question)) if TEMPER_TO_ORDINARY else 1.0
            goodness = anchor - factor * (anchor - goodness) if goodness < anchor else 1 - factor * (1 - goodness)
        if known and owner == 'qualityOfLife':
            # v6: an answer from reviews counts for the reviews behind it (overall sentiment follows the rating, weighed already).
            qol = answers.get('qualityOfLife') or {}
            derived = question['key'] == 'overall_sentiment' and isinstance(qol.get(REVIEW_RATING), (int, float))
            w = 1.0 if derived else answer_review_weight(qol, question['key'])
            if w < 1:
                goodness = _reference_goodness(question) + w * (goodness - _reference_goodness(question))
        value = goodness if known else _reference_goodness(question)
        if question['key'] in SCALED_BY:
            value *= _scaler_goodness(answers, SCALED_BY[question['key']])
        out.append(value)
        if question['unknown']:
            out.append(0.0 if known else 1.0)
    part = answers.get(score) or {}
    to_unit = lambda value, scale: (value - 1) / 4 if scale == 5 else value / 100
    for key, _, scale in NUMBERS.get(score, []):
        value = part.get(key)
        known = isinstance(value, (int, float)) and 0 < value <= scale
        if not known and REFERENCE and key in REFERENCE:
            value, known_value = REFERENCE[key], True
        else:
            known_value = known
        scaled = to_unit(value, scale) if known_value else 0.5
        # v6: a review number counts for the reviews behind it.
        w = answer_review_weight(part, key) if known and REFERENCE and key in REFERENCE else 1.0
        if w < 1:
            scaled = to_unit(REFERENCE[key], scale) + w * (scaled - to_unit(REFERENCE[key], scale))
        out += [min(1.0, max(0.0, scaled)), 0.0 if known else 1.0]
    for key, _, items, _ in LISTS.get(score, []):
        chosen = {x.get('item'): item_review_weight(part, x.get('source')) for x in part.get(key) or []}
        out += [chosen.get(name, 0.0) for name, _ in items]
    tags = {t.get('tag') for t in answers.get('tags') or []}
    return np.array(out + [1.0 if name in tags else 0.0 for name in TAG_NAMES], float)


def _signed(score):
    return np.array([not (name.endswith('?') or '=' in name or name.endswith('-')) for name in feature_names(score)])


def _bounds(score):
    """(lower, upper) per weight, intercept first: goodness, praise and tag points >= 0; complaint points <= 0."""
    names = feature_names(score)
    lower = np.concatenate([[-np.inf], np.where(_signed(score), 0.0, -np.inf)])
    upper = np.concatenate([[np.inf], np.array([0.0 if name.endswith('-') else np.inf for name in names])])
    return lower, upper


def fit(answer_sets, targets, score, ridge=None, folds=5, seed=0, exclude=(), shrink_below=None):
    """Points per answer (intercept first) fitted to targets; goodness and tag points kept >= 0; ridge by k-fold CV.
    exclude: feature-name patterns (fnmatch) given no points. shrink_below: a yes/no feature (tag, list item, category)
    held by a smaller share of employers than this gets ridge x (shrink_below / share), so rare ones can't earn big points
    (experiments/2026-09-30_fair_qol.ipynb)."""
    import fnmatch
    from scipy.optimize import lsq_linear
    names = feature_names(score)
    X = np.array([features(a, score) for a in answer_sets])
    y = np.array(targets, float)
    lower, upper = _bounds(score)
    keep = np.array([not any(fnmatch.fnmatch(name, pattern) for pattern in exclude) for name in names])
    X[:, ~keep] = 0.0
    scale = np.ones(len(names))
    if shrink_below:
        binary = np.array([name.startswith('tag:') or '=' in name or ':' in name for name in names])
        scale = np.where(binary, np.maximum(1.0, shrink_below / np.maximum((X > 0).mean(axis=0), 1e-3)), 1.0)

    def solve(Xa, ya, lam):
        A = np.hstack([np.ones((len(Xa), 1)), Xa])
        penalty = np.hstack([np.zeros((Xa.shape[1], 1)), np.diag(np.sqrt(lam * scale))])
        w = lsq_linear(np.vstack([A, penalty]), np.concatenate([ya, np.zeros(Xa.shape[1])]), bounds=(lower, upper)).x
        w[1:][~keep] = 0.0
        return w

    order = np.random.default_rng(seed).permutation(len(y))
    split = np.array_split(order, folds)
    cv = {}
    for lam in ([ridge] if ridge is not None else [1, 10, 30, 100, 300]):
        errors = []
        for held in split:
            train = np.setdiff1d(order, held)
            w_fold = solve(X[train], y[train], lam)
            errors.append(np.abs(np.clip(w_fold[0] + X[held] @ w_fold[1:], 0, 100) - y[held]))
        cv[lam] = float(np.mean(np.concatenate(errors)))
    lam = min(cv, key=cv.get)
    w = solve(X, y, lam)
    fitted = np.clip(w[0] + X @ w[1:], 0, 100)
    return w, {'ridge': lam, 'cv_mae': cv[lam], 'train_mae': float(np.mean(np.abs(fitted - y))), 'fitted_std': float(fitted.std()),
               'target_std': float(y.std()), 'n': len(y)}


def weights_table(w, score):
    return sorted(zip(feature_names(score), w[1:]), key=lambda item: -abs(item[1]))


def _owner(key):
    if GRAVITY and key == GRAVITY['question']:
        return 'audit'
    for score in SCORES:
        if any(x['key'] == key for x in RUBRIC.get(score, [])) or any(k == key for k, *_ in NUMBERS.get(score, []) + LISTS.get(score, [])):
            return score
    raise KeyError(key)


def _matches(answers, condition):
    """All conditions hold: {question: [levels]}; for a list, any of its chosen items is in the given ones. A question
    this version doesn't ask never matches."""
    for key, wanted in condition.items():
        try:
            owner = _owner(key)
        except KeyError:
            return False
        value = ((answers or {}).get(owner) or {}).get(key)
        # A question the answers predate (added to the scorecard later) counts as its ordinary answer, as in the points.
        if value is None and any(question['key'] == key for question in RUBRIC.get(owner, [])):
            value = (REFERENCE or {}).get(key)
        if isinstance(value, list):
            if not any(x.get('item') in wanted for x in value):
                return False
        elif value not in wanted:
            return False
    return True


def fit_rules(answer_sets, targets, min_group=12, quantile=0.9):
    """Each RULE's limit from the data: a cap is the 90th percentile of the target among employers the rule matches
    (a floor, the 10th). Rules matching fewer than min_group training employers are left out.
    Returns [(score, kind, condition, limit, group size)]."""
    fitted = []
    answer_sets = [normalize(a) for a in answer_sets]
    for score, kind, condition in RULES:
        group = [t for a, t in zip(answer_sets, targets[score]) if _matches(a, condition)]
        if len(group) >= min_group:
            limit = float(np.quantile(group, quantile if kind == 'cap' else 1 - quantile))
            fitted.append((score, kind, condition, round(limit), len(group)))
    return fitted


# "Lift, then drag down hard" scoring (the user's idea, 2026-09-30): a solid employer's score is lifted a little, then
# each serious flag multiplies it down (a factor of 0.55 keeps 45% of it), so red flags bite much harder than
# straight-line points. Impact instead gets a floor: an ordinary business doing no harm stays in the 50s.
LIFT = {'audit': 8, 'qualityOfLife': 6, 'impact': 0}
PENALTIES = [  # (score, condition, share of the score taken away, label)
    ('audit', {'legal_severity': ['severe']}, 0.55, 'severe legal issue'),
    ('audit', {'legal_severity': ['serious'], 'issue_recency': ['recent_or_ongoing', '2_to_5_years_ago']}, 0.40, 'serious recent legal issue'),
    ('audit', {'legal_severity': ['serious'], 'issue_recency': ['over_5_years_ago']}, 0.20, 'serious older legal issue'),
    ('audit', {'legal_severity': ['moderate'], 'issue_recency': ['recent_or_ongoing']}, 0.12, 'moderate open legal issue'),
    ('audit', {'legal_pattern': ['recurring']}, 0.20, 'recurring legal problems'),
    ('audit', {'financial_health': ['closing']}, 0.55, 'closing or bankrupt'),
    ('audit', {'financial_health': ['distressed']}, 0.40, 'financially distressed'),
    ('audit', {'worker_protection': ['serious']}, 0.40, 'serious worker-protection violations'),
    ('audit', {'worker_protection': ['notable']}, 0.20, 'notable worker-protection violations'),
    ('audit', {'posting_legitimacy': ['likely_scam']}, 0.85, 'likely scam posting'),
    ('audit', {'posting_legitimacy': ['likely_ghost_or_stale']}, 0.30, 'likely ghost posting'),
    ('audit', {'identity': ['doubtful']}, 0.70, 'doubtful identity'),
    ('audit', {'layoffs': ['repeated_or_mass']}, 0.20, 'repeated or mass layoffs'),
    ('audit', {'leadership': ['serious_concerns']}, 0.25, 'serious leadership concerns'),
    ('audit', {'product_service_health': ['serious_problems']}, 0.30, 'serious product or service problems'),
    ('qualityOfLife', {'culture': ['harassment_or_discrimination']}, 0.45, 'harassment or discrimination reported'),
    ('qualityOfLife', {'culture': ['toxic']}, 0.35, 'toxic culture'),
    ('qualityOfLife', {'management': ['abusive']}, 0.45, 'abusive management'),
    ('qualityOfLife', {'management': ['poor']}, 0.12, 'poor management'),
    ('qualityOfLife', {'overall_sentiment': ['very_negative']}, 0.35, 'very negative reviews'),
    ('qualityOfLife', {'overall_sentiment': ['negative']}, 0.15, 'negative reviews'),
    ('qualityOfLife', {'compensation': ['exploitative']}, 0.45, 'exploitative pay'),
    ('qualityOfLife', {'physical_safety': ['serious_concerns']}, 0.40, 'serious safety concerns'),
    ('qualityOfLife', {'work_life_balance': ['burnout']}, 0.30, 'burnout reported'),
]
FLOORS = [  # (score, condition, floor)
    ('impact', {'impact_area': ['ordinary_commercial'], 'harm': ['none', 'minor'], 'mission_first': ['mission_first', 'balanced', 'ordinary_business']}, 50),
]


# "Limited information" (2026-09-30): a score is pulled toward neutral in proportion to how little of its scorecard the
# evidence settled (fully trusted from TRUST_AT answered), and labelled limited below LIMITED_BELOW. Without it, "unknown"
# read as good: employers with no reviews averaged 70 on quality of life, above reviewed ones (54).
NEUTRAL = {'audit': 60, 'qualityOfLife': 55, 'impact': 50}
TRUST_AT = {'audit': 0.5, 'qualityOfLife': 0.5}
LIMITED_BELOW = 0.3
# Softer stacking (2026-09-30): the flags combine as before (1 - product of what each leaves), but only MAX_TAKE of that
# is taken, so more flags always lower a score yet it never goes to zero (the first try, a hard cap at 20% of the
# score, tied all the worst employers at 10). SCORE_FLOOR is a soft floor: a penalised score's 0-100 maps onto
# SCORE_FLOOR-100, so none goes below it and the worst keep their order (a hard floor tied them too: their fitted points
# are already low before any penalty).
MAX_TAKE = 0.8
SCORE_FLOOR = 10
# Size-weighed audit (2026-09-30, experiments/2026-09-30_size_tempered_audit.ipynb, the user's call: temper, but not too
# much). An employer with 100,000 staff and millions of customers has lawsuits, regulator actions, complaints and press
# whatever its conduct, so the audit answers whose odds grow with headcount count only a share t of what they cost
# (goodness' = 1 - t * (1 - goodness), in the points) and the red flags made only of them take t of their share. Never
# tempered: severe legal issues and enforcement, wilful worker-protection violations, recurring legal problems (that
# question already asks relative to size), serious product problems, leadership misconduct, and every flag that isn't
# about exposure. 1,000+ employers went from 0.75 to 0.60 and then 0.50 on 2026-10-01 (the user's calls: less harsh on
# huge employers; experiments/2026-10-01_size_temper_large_employers.ipynb).
SIZE_TEMPER = {'large_1000_plus': 0.50, 'medium_100_to_999': 0.875}  # under 100 staff or unknown size: t = 1
TEMPER_TO_ORDINARY = False   # 9.13.0's reading (scorecard_v11.sized_scoring turns it on, as its export's sizeTemper.anchor does)
SIZE_TEMPERED = {
    'legal_severity': ['minor', 'moderate', 'serious'],
    'legal_status': ['alleged_or_pending', 'settled', 'ruled_against_or_penalised'],
    'issue_recency': ['over_5_years_ago', '2_to_5_years_ago', 'recent_or_ongoing'],
    'regulatory_enforcement': ['minor', 'significant'],
    'worker_protection': ['minor', 'notable'],
    'public_controversies': ['minor', 'major'],
    'data_breaches': ['minor', 'major'],
    'layoffs': ['small', 'significant', 'repeated_or_mass'],
    'product_service_health': ['some_problems'],
}
# The most serious legal issue's status and recency are tempered only with it (not when it is severe).
SIZE_TEMPERED_WITH = {'legal_status': 'legal_severity', 'issue_recency': 'legal_severity'}


def size_tempered(answers, size_temper=None):
    """(t, the audit questions whose answers are tempered) for an employer's answers; t = 1 tempers nothing."""
    audit = (answers or {}).get('audit') or {}
    t = (SIZE_TEMPER if size_temper is None else size_temper).get(audit.get('organisation_size'), 1.0)
    if t >= 1:
        return 1.0, set()
    hit = {key for key, levels in SIZE_TEMPERED.items() if audit.get(key) in levels}
    return t, {key for key in hit if key not in SIZE_TEMPERED_WITH or SIZE_TEMPERED_WITH[key] in hit}


def penalty_size_tempered(condition):
    """A red flag is tempered when every answer it needs is a tempered one."""
    return all(key in SIZE_TEMPERED and set(levels) <= set(SIZE_TEMPERED[key]) for key, levels in condition.items())


# Soft ceiling (2026-09-30, experiments/2026-09-30_soft_ceiling.ipynb): the points, stretch and lift used to be clipped at
# 100, so strong employers tied there (children's hospitals at 100 on impact; 99 on quality of life for a 3.7-star
# employer). Now a lifted score runs on past 100 and anything above CEILING_KNEE bends toward 100 without reaching it
# (slope 1 at the knee, so nothing below it moves): the top keeps its order and room. ceiling=100 is the hard clip.
CEILING_KNEE = 80


# Scores range from 10 to 100 (8.27.0, the owner's call: "why is org health 100 out of reach by design? That seems like a
# weird flaw. I think all 3 score categories should range from 10-100"): SCORE_RANGE's top is reached by the best answers
# a score can have (its highest fitted points, `top` below: Scorer.tops, exported as ceilingTop), the bend above the knee
# scaled to land there, and nothing ends below its bottom. None keeps the old bend toward a 100 never reached.
SCORE_RANGE = None
# A monotone remap of each score, applied last ({score: [[x, y], ...]}, straight lines between the knots), or None. v10
# (2026-10-06, the owner's ask): the median scored employer is lifted to 65, so the live site's score floor of 50 hides only
# employers clearly worse than typical (0 and 100 stay put; nothing is lowered, the order is kept).
REBALANCE = None


def rebalanced(score, value, knots=None):
    """A score after REBALANCE's remap for its name (as it is when there is none)."""
    knots = (REBALANCE or {}).get(score) if knots is None else knots
    if not knots:
        return value
    for (x0, y0), (x1, y1) in zip(knots, knots[1:]):
        if value <= x1:
            return y1 if x1 == x0 else y0 + (value - x0) * (y1 - y0) / (x1 - x0)
    return knots[-1][1]


def soft_ceiling(value, knee=CEILING_KNEE, top=None):
    """Unchanged up to the knee, then bent: toward 100 without reaching it, or, given `top` (the highest lifted value a
    score can have), reaching 100 exactly there."""
    if knee >= 100:
        return min(100.0, value)
    if value <= knee:
        return value
    room = 100 - knee
    bent = 1 - math.exp(-(value - knee) / room)
    if top is not None and top > knee:
        return min(100.0, knee + room * bent / (1 - math.exp(-(top - knee) / room)))
    return knee + room * bent


def best_points(score, w):
    """The fitted points of a score's best answers (the intercept, then every question at its best-earning level or
    unknown, numbers at their best end, list items and tags absent). With the score's stretch and lift, where SCORE_RANGE's
    top is reached."""
    names = feature_names(score)
    weight = lambda name: w[1 + names.index(name)] if name in names else 0.0
    total = w[0]
    for owner, question in _questions_for(score):
        prefix = '' if owner == score else f'{owner}.'
        key = prefix + question['key']
        if question['kind'] == 'category':
            total += max(weight(f"{key}={name}") for name, *_ in question['levels'])
            continue
        scaler = 1.0
        if question['key'] in SCALED_BY:
            scaler = max([g for q in (q for qs in RUBRIC.values() for q in qs if q['key'] == SCALED_BY[question['key']])
                          for _, g, _, _ in q['levels'] if g is not None] or [1.0])
        options = [weight(key) * g * scaler for _, g, _, _ in question['levels'] if g is not None]
        if question['unknown']:
            options.append(weight(key) * _reference_goodness(question) * scaler + weight(f'{key}?'))
        total += max(options)
    for key, _, _ in NUMBERS.get(score, []):
        total += max(weight(key) * 1.0, weight(key) * 0.0, weight(key) * 0.5 + weight(f'{key}?'))
    # List items and tags count as absent: every praise theme and tag at once is no real employer's profile (it would put
    # the top at about 175 on quality of life and impact, out of reach in practice). One with them can pass the top: 100.
    return total


def penalized(scores, answers, lift=None, penalties=None, floors=None, shrink=True, max_take=None, floor=None, ceiling=None, size_temper=None,
              ceiling_top=None):
    """Scores lifted; pulled toward neutral when little is known (adds '<score>_limited'); multiplied down by each
    serious flag the answers carry (taking at most MAX_TAKE of the score, softly floored at SCORE_FLOOR); then floored by the
    FLOORS rules. Adds 'penalties': the labels that applied (the scorecard UI's red flags). shrink=False, max_take=1 and
    floor=0 give the scoring as it was before these fixes. Lifted scores above `ceiling` (CEILING_KNEE) bend softly toward
    100 (soft_ceiling); ceiling=100 clips at 100 as before. A big employer's exposure red flags take t of their share
    (size_temper, default SIZE_TEMPER; {} for none)."""
    answers, out, hits = normalize(answers), dict(scores), []
    t, _ = size_tempered(answers, size_temper)
    g, _ = gravity_factor(answers)
    lift = LIFT if lift is None else lift
    max_take = MAX_TAKE if max_take is None else max_take
    floor = SCORE_FLOOR if floor is None else floor
    ceiling = CEILING_KNEE if ceiling is None else ceiling
    for s in SCORES:
        if s not in out:
            continue
        value = soft_ceiling(out[s] + lift.get(s, 0), ceiling, (ceiling_top or {}).get(s))
        if shrink and s in TRUST_AT:
            known = known_share(answers, s)
            value = NEUTRAL[s] + (value - NEUTRAL[s]) * min(1.0, known / TRUST_AT[s])
            out[f'{s}_limited'] = known < LIMITED_BELOW
        multiplier = 1.0
        cluster_takes = {}
        for score, condition, factor, label in (PENALTIES if penalties is None else penalties):
            if score == s and _matches(answers, condition):
                lighter = g != 1 and penalty_gravity_scaled(condition)   # lighter or, for a grave matter, heavier
                take = factor * (t if penalty_size_tempered(condition) else 1.0) * (g if lighter else 1.0) * penalty_review_weight(answers, condition)
                if in_legal_cluster(condition):
                    matter = legal_matter(answers, next(iter(condition)))
                    cluster_takes[matter] = max(cluster_takes.get(matter, 0.0), take)
                else:
                    multiplier *= 1 - take
                hits.append(f"{label} ({GRAVITY['flag_words'][gravity_level(answers)]})" if lighter else label)
        for matter in sorted(cluster_takes, key=str):
            multiplier *= 1 - cluster_takes[matter]
        if multiplier < 1:
            take = max_take * (1 - multiplier)
            if FINDINGS_ABOVE_FLOOR:
                value = floor + (value - floor) * (1 - take) if value > floor else value
            else:
                value = floor + value * (1 - take) * (100 - floor) / 100
        for score, condition, limit in (FLOORS if floors is None else floors):
            if score == s and _matches(answers, condition):
                value = max(value, limit)
        if SCORE_RANGE:
            value = min(SCORE_RANGE[1], max(SCORE_RANGE[0], value))
        out[s] = rebalanced(s, value)
    out['penalties'] = hits
    return out


def penalty_review_weight(answers, condition):
    """v6: a red flag made only of review-based answers takes the review weight behind them (the least of its answers';
    for a theme, its items' most), so "hostile culture" from five reviews takes a fifth of its share. 1 otherwise."""
    if not REVIEW_EVIDENCE:
        return 1.0
    qol, weights = (answers or {}).get('qualityOfLife') or {}, []
    for key, levels in condition.items():
        try:
            if _owner(key) != 'qualityOfLife':
                return 1.0
        except KeyError:
            return 1.0
        value = qol.get(key)
        if isinstance(value, list):
            weights.append(max([item_review_weight(qol, x.get('source')) for x in value if x.get('item') in levels] or [1.0]))
        elif key == 'overall_sentiment' and isinstance(qol.get(REVIEW_RATING), (int, float)):
            weights.append(1.0)   # follows the rating, weighed already
        else:
            weights.append(answer_review_weight(qol, key))
    return min(weights) if weights else 1.0


def apply_rules(scores, answers, rules):
    """Scores after the fitted caps and floors (a cap wins over a floor)."""
    out, answers = dict(scores), normalize(answers)
    for score, kind, condition, limit, _ in sorted(rules, key=lambda r: r[1] == 'cap'):
        if score in out and _matches(answers, condition):
            out[score] = max(out[score], limit) if kind == 'floor' else min(out[score], limit)
    return out


def equal_weight_score(answers, score):
    answers = normalize(answers)
    values = [g for owner, question in _questions_for(score) if question['kind'] != 'category'
              for g in [_goodness(question, ((answers or {}).get(owner) or {}).get(question['key']))] if g is not None]
    return 100 * float(np.mean(values)) if values else None


def known_share(answers, score):
    part = (answers or {}).get(score) or {}
    asked = [question for question in RUBRIC[score] if question['unknown']]
    known = [part.get(question['key']) not in (None, UNKNOWN) for question in asked]
    known += [isinstance(part.get(key), (int, float)) for key, _, _ in NUMBERS.get(score, [])]
    return float(np.mean(known)) if known else 1.0


# One legal record, counted once (2026-10-01, the user's call; experiments/2026-10-01_legal_record_cluster.ipynb): a
# single lawsuit used to lower the most serious matter, its status, its timing, the number of matters, government
# enforcement and labour findings, each in full, and to trigger several red flags that stacked. With LEGAL_CLUSTER, the
# questions in it are one cluster: the largest shortfall (fitted points below its best answer) counts in full and the
# others `alpha` of theirs, and of the cluster's red flags only the largest takes its share. None: as before.
LEGAL_CLUSTER = None


def legal_matter(answers, key):
    """Which matter a legal-cluster answer is about: the evidence item it cites (status and recency describe the most
    serious matter, so they go with legal_severity's). Uncited answers share one matter. With LEGAL_CLUSTER
    'by_source' off, every answer is the same matter."""
    audit = (answers or {}).get('audit') or {}
    # The model reports several separate matters: each answer is its own (counted in full, as before the legal record).
    if any(audit.get(question) in levels for question, levels in LEGAL_CLUSTER.get('distinct_when', {}).items()):
        return key
    if not LEGAL_CLUSTER.get('by_source'):
        return 'one'
    owner = LEGAL_CLUSTER.get('describes', {}).get(key, key)
    source = audit.get(f'{owner}{SOURCE_SUFFIX}')
    return source if isinstance(source, int) else 'uncited'


def legal_cluster_restore(answers, score_name, w, x):
    """Points given back by the legal cluster: within each matter, (1 - alpha) of every shortfall but the largest
    (answers about one matter count it once; distinct matters each count). x: the features as scored."""
    if not LEGAL_CLUSTER:
        return 0.0
    names = feature_names(score_name)
    matters = {}
    for key in LEGAL_CLUSTER['questions']:
        if key in names:
            value = w[1 + names.index(key)] * (1 - x[names.index(key)])
            if value > 0:
                matters.setdefault(legal_matter(answers, key), []).append(value)
    return (1 - LEGAL_CLUSTER['alpha']) * sum(sum(v) - max(v) for v in matters.values() if len(v) > 1)


def in_legal_cluster(condition):
    """A red flag made only of the legal cluster's questions."""
    return bool(LEGAL_CLUSTER) and all(key in LEGAL_CLUSTER['questions'] for key in condition)


# The seriousness of the most serious legal matter (2026-10-03, the user's call: "there's no measure of how serious the
# allegations were"): what the matter accuses the employer of, apart from the kind of case. A class action over a
# debt-collection letter was as serious as one over unpaid wages, because class actions are. With GRAVITY, the answers
# about that matter (its severity, status and recency) count `factors[level]` of their shortfall and of the red flags made
# only of them; other levels, and no answer (every answer from before), count in full. The answer isn't asked in the
# scorecard prompt (Gemini's response schema has no room for another audit question): the claim check of the
# legal_severity answer gives it (claim_check.LEGAL_CHECK), and it is stored with the answer under GRAVITY['question'].
GRAVITY = None


def gravity_level(answers):
    """The seriousness answer stored with the employer's answers, or None."""
    return ((answers or {}).get('audit') or {}).get(GRAVITY['question']) if GRAVITY else None


def gravity_factor(answers):
    """(g, the audit questions it scales) for an employer's answers; g = 1 scales nothing."""
    if not GRAVITY:
        return 1.0, set()
    g = GRAVITY['factors'].get(gravity_level(answers), 1.0)
    return (g, set(GRAVITY['scales'])) if g != 1 else (1.0, set())


def penalty_gravity_scaled(condition):
    """A red flag is scaled by the seriousness when every answer it needs describes the most serious legal matter."""
    return bool(GRAVITY) and all(key in GRAVITY['scales'] for key in condition)


def score(answers, weights, top=100.0, size_temper=None):
    """Fitted points per score, from 0 up to `top` (None: no upper limit, for the soft ceiling in penalized); size_temper
    (SIZE_TEMPER) tempers a big employer's exposure answers, as production scores them (the fit leaves them as given)."""
    out = {}
    for name, w in weights.items():
        x = features(answers, name, size_temper)
        out[name] = float(np.clip(w[0] + x @ w[1:] + legal_cluster_restore(answers, name, w, x), 0, top))
        out[f'{name}_known'] = known_share(answers, name)
    return out


# ── Versions ─────────────────────────────────────────────────────────────────────────────────────
# This file's questions are v2. A later version is a copy of this module with some definitions replaced, so every
# function above uses its questions, while earlier experiments keep v2 (and their cached answers) unchanged.
MISSION_FIRST = q('mission_first', 'How the mission and profit rank against each other.', [
    L('mission_first', 1.0, 'the mission is the point and money serves it (most nonprofits, social enterprises)'),
    L('balanced', 0.75, 'a real mission alongside profit'),
    L('ordinary_business', 0.5, 'an ordinary business run for profit: neutral, not a criticism'),
    L('profit_heavy', 0.2, 'leans hard into profit at the expense of customers, staff or its stated mission', cite=True),
    L('exploitative', 0.0, 'profits from the people it claims to help', cite=True),
], unknown=False, fallback='ordinary_business')


def _v3_overrides():
    """v3 (2026-09-30): mission_first in place of mission_integrity. An ordinary for-profit business is a neutral
    middle level needing no source; leaning hard into profit scores lower and needs one."""
    import copy
    rubric = copy.deepcopy(RUBRIC)
    rubric['impact'] = [MISSION_FIRST if question['key'] == 'mission_integrity' else question for question in rubric['impact']]
    return {'RUBRIC': rubric}


def _v4_overrides():
    """v4 (2026-09-30): v3 plus more audit questions on harmful signals, review numbers (sub-ratings, recommend and CEO
    approval, positive interview share), a rating trend, the interview experience (the user's addition), and cited
    complaint and praise themes; penalties for the new red flags."""
    rubric = _v3_overrides()['RUBRIC']
    audit_new = [
        q('regulatory_enforcement', 'Government enforcement against it in the last 10 years: labour, safety, consumer, environmental or financial regulators (public records included).', [
            L('none_found', 1.0, 'nothing in the evidence'), L('minor', 0.75, 'warnings or small fines', cite=True),
            L('significant', 0.35, 'substantial penalties, consent orders or repeated citations', cite=True),
            L('severe', 0.0, 'major federal or state action, debarment or criminal referral', cite=True)], unknown=False),
        q('public_controversies', 'Public scandals beyond court cases: investigative reporting, boycotts, widely reported misconduct.', [
            L('none_found', 1.0, 'nothing in the evidence'), L('minor', 0.6, 'limited or local coverage', cite=True),
            L('major', 0.1, 'widely reported misconduct', cite=True)], unknown=False),
        q('data_breaches', 'Data breaches or privacy violations in the last 5 years.', [
            L('none_found', 1.0, 'nothing in the evidence'), L('minor', 0.6, cite=True), L('major', 0.2, 'large breaches or privacy penalties', cite=True)], unknown=False),
        q('ownership_changes', 'Ownership changes in the last 3 years.', [
            L('stable', 1.0, 'same ownership'), L('acquired_or_merged', 0.6, cite=True),
            L('private_equity_rollup', 0.4, 'bought by private equity, or part of a roll-up', cite=True)]),
        q('hiring_model', 'Whether its hiring and pay model exploits applicants.', [
            L('normal', 1.0), L('some_red_flags', 0.35, 'commission-only pay, contractor misclassification, pay-to-train, unpaid trial shifts', cite=True),
            L('mlm_or_pay_to_work', 0.0, 'multi-level marketing, fees to start, pay-to-work', cite=True)], unknown=False),
    ]
    rubric['audit'] = rubric['audit'] + audit_new
    qol_new = [
        q('rating_trend', 'Whether employee ratings are getting better or worse over the last 2-3 years.', [
            L('improving', 1.0, cite=True), L('stable', 0.6), L('declining', 0.2, cite=True)]),
        q('interview_experience', 'How candidates describe the hiring process: fair, respectful, and not a waste or demand of too much time.', [
            L('positive', 1.0, 'respectful, clear and timely', cite=True), L('mixed', 0.55, cite=True),
            L('poor', 0.15, 'disrespectful, ghosting, or excessive rounds or unpaid work', cite=True)]),
    ]
    rubric['qualityOfLife'] = rubric['qualityOfLife'] + qol_new
    numbers = {'qualityOfLife': NUMBERS['qualityOfLife'] + [
        ('rating_work_life_balance', 'the work-life balance sub-rating out of 5 (Indeed, Glassdoor or similar); null if none', 5),
        ('rating_pay_benefits', 'the pay and benefits (compensation) sub-rating out of 5; null if none', 5),
        ('rating_job_security', 'the job security and advancement sub-rating out of 5; null if none', 5),
        ('rating_management', 'the management (or senior leadership) sub-rating out of 5; null if none', 5),
        ('rating_culture', 'the culture (or culture and values) sub-rating out of 5; null if none', 5),
        ('rating_career', 'the career opportunities sub-rating out of 5; null if none', 5),
        ('recommend_pct', 'the share of reviewers who would recommend working there to a friend, 0-100; null if none', 100),
        ('ceo_approval_pct', 'the share of reviewers who approve of the CEO, 0-100; null if none', 100),
        ('interview_positive_pct', 'the share of candidates describing a positive interview experience, 0-100; null if none', 100),
    ]}
    lists = {'qualityOfLife': [
        ('complaint_themes', 'What employees complain about repeatedly (a pattern across reviews, not one review).', [
            ('understaffing', ''), ('low_pay', ''), ('unpaid_overtime', ''), ('long_hours', ''), ('poor_management', ''), ('favouritism', ''),
            ('harassment_or_discrimination', ''), ('retaliation', ''), ('unsafe_conditions', ''), ('high_pressure_targets', ''),
            ('poor_training', ''), ('disorganisation', ''), ('job_insecurity', ''), ('poor_communication', '')], -1),
        ('praise_themes', 'What employees praise repeatedly.', [
            ('supportive_team', ''), ('good_pay', ''), ('good_benefits', ''), ('flexibility', ''), ('meaningful_work', ''),
            ('training_and_growth', ''), ('work_life_balance', ''), ('good_management', ''), ('job_security', ''), ('inclusive_culture', '')], 1),
    ]}
    penalties = PENALTIES + [
        ('audit', {'regulatory_enforcement': ['severe']}, 0.45, 'severe government enforcement'),
        ('audit', {'regulatory_enforcement': ['significant']}, 0.25, 'significant government enforcement'),
        ('audit', {'public_controversies': ['major']}, 0.30, 'major public controversy'),
        ('audit', {'hiring_model': ['mlm_or_pay_to_work']}, 0.70, 'MLM or pay-to-work'),
        ('audit', {'hiring_model': ['some_red_flags']}, 0.25, 'exploitative hiring model'),
        ('audit', {'data_breaches': ['major']}, 0.15, 'major data breach'),
        ('qualityOfLife', {'complaint_themes': ['harassment_or_discrimination']}, 0.30, 'harassment complaints'),
        ('qualityOfLife', {'complaint_themes': ['retaliation']}, 0.25, 'retaliation complaints'),
        ('qualityOfLife', {'complaint_themes': ['unsafe_conditions']}, 0.20, 'unsafe-conditions complaints'),
        ('qualityOfLife', {'interview_experience': ['poor']}, 0.10, 'poor interview experience'),
    ]
    return {'RUBRIC': rubric, 'NUMBERS': numbers, 'LISTS': lists, 'PENALTIES': penalties, 'NUMBER_SOURCE': {'qualityOfLife': 'review_numbers'}}


MISSION_AREAS = ['community_support', 'social_justice', 'education', 'mental_health', 'health_and_medical', 'climate_and_environment',
                 'disability_and_accessibility', 'child_protection', 'other_social_good']


def _v5_overrides():
    """v5 (2026-10-01, the user's review of the scorecard tray; experiments/2026-10-01_scorecard_consistency_audit.ipynb).

    Each question has an ordinary answer (REFERENCE) worth 0 points: the tray measures every answer against it, and a
    not-found answer counts as it (missing evidence is weighed once, by "limited information"). Reach, immediacy,
    measured results, track record and depth of need describe a mission's impact: they count in proportion to how central
    the mission is (SCALED_BY), so an ordinary business's size isn't social impact. DESIGN holds the points set by hand
    (shown points, after the stretch) in place of v4's fitted ones, which are kept for the rest: questions the fit gave
    nothing, the sub-ratings (equal, by value), complaint and praise themes (by seriousness), tags (only in the score
    they're about), organisation size (no points: it only weighs exposure findings), impact areas (mission areas at their
    average) and interview experience (25% down, then set level by level). New top levels: exceptional management, very
    respectful culture, way above market pay, an exceptional interview experience, very high creative agency, very strong
    growth and training; harsher points for high turnover and constant churn; new impact questions, life changing and
    systemic change (the user's additions)."""
    import copy
    v4 = _v4_overrides()
    rubric = copy.deepcopy(v4['RUBRIC'])
    for question in rubric['qualityOfLife']:
        if question['key'] == 'management':
            question['levels'] = [L('exceptional', 1.25, 'consistently praised: fair, supportive and developing people', cite=True)] + question['levels']
        elif question['key'] == 'culture':
            question['levels'] = [L('very_respectful', 1.25, 'consistently praised as respectful, inclusive and kind', cite=True)] + question['levels']
        elif question['key'] == 'compensation':
            question['levels'] = [L('way_above_market', 1.25, 'top of the market for this kind of work', cite=True)] + question['levels']
        elif question['key'] == 'creative_agency':
            question['levels'] = [L('very_high', 1.25, 'trusted to decide how the work is done: self-directed, with real ownership', cite=True)] + question['levels']
        elif question['key'] == 'growth_and_training':
            question['levels'] = [L('very_strong', 1.25, 'a standout: structured training, mentoring and paid development for everyone', cite=True)] + question['levels']
        elif question['key'] == 'interview_experience':
            # Set by hand (DESIGN per_unit 10): exceptional +4, positive +2.5, mixed 0, poor -3.5.
            question['levels'] = [L('exceptional', 0.95, 'consistently praised: respectful, quick and clear, with useful feedback', cite=True),
                                  L('positive', 0.80, 'respectful, clear and timely', cite=True), L('mixed', 0.55, cite=True),
                                  L('poor', 0.20, 'disrespectful, ghosting, or excessive rounds or unpaid work', cite=True)]
    # Room in Gemini's response-schema limit (2026-10-01): review volume and remote work never counted toward a score, and
    # the positive-interview share was missing for 96% of employers. Stored answers keep them; nothing reads them.
    rubric['qualityOfLife'] = [question for question in rubric['qualityOfLife'] if question['key'] not in ('review_volume', 'remote_work')]
    numbers = {'qualityOfLife': [number for number in v4['NUMBERS']['qualityOfLife'] if number[0] != 'interview_positive_pct']}
    # Judgments that move impact most need a source (the user's call, 2026-10-01): an uncited one falls back to the
    # ordinary answer, as an uncited legal finding does.
    cited_levels = {'harm': {'significant', 'severe'}, 'mission_first': {'mission_first', 'balanced', 'profit_heavy', 'exploitative'},
                    'impact_area': set(MISSION_AREAS) | {'harmful_industry'}, 'potential_payoff': {'transformative'}}
    for question in rubric['impact']:
        if question['key'] in cited_levels:
            question['levels'] = [L(name, goodness, description, cite or name in cited_levels[question['key']])
                                  for name, goodness, description, cite in question['levels']]
        if question['key'] == 'impact_area':
            question['fallback'] = 'ordinary_commercial'
    # How much the help changes the life of each person helped (the user's addition, 2026-10-01).
    life_changing = q('life_changing', 'For the people it helps, how life-changing the help is.', [
        L('transformative', 1.0, 'changes the course of a life: saves lives, ends homelessness, restores health or independence'),
        L('substantial', 0.7, "a major, lasting improvement in people's lives"),
        L('moderate', 0.4, 'helpful, with a modest lasting difference'),
        L('slight', 0.15, 'a small or passing benefit'),
        L('none', 0.0, 'no one is helped in this way (an ordinary business)'),
    ], unknown=False, fallback='none')
    # How much whole systems improve, beyond the people helped directly (the user's addition, 2026-10-01): a company that
    # doesn't save lives itself but makes every doctor a little more efficient, or installs solar that powers a region for
    # decades. A claim of measurable change needs a source.
    systemic_change = q('systemic_change', 'How much the systems it works on (energy, health care, education, housing, justice...) are '
                        'measurably improved by its work, beyond the people it helps directly.', [
        L('transformative', 1.0, 'lasting change to a whole system: a standard or treatment adopted field-wide, or renewable capacity powering a region for decades', cite=True),
        L('significant', 0.65, 'measurable improvement across a sector or region: thousands of solar installations, a practice adopted across many hospitals', cite=True),
        L('modest', 0.3, 'some measurable improvement in a system'),
        L('none', 0.0, 'no systemic effect (an ordinary business, or direct help only)'),
    ], unknown=False, fallback='none')
    # Distinct matters, counted and cited separately (2026-10-01: KinderCare's research had a state wage citation, a
    # federal suit, a shareholder class action and a DOJ settlement, answered as "isolated" and cited to one item thrice).
    asks = {
        'legal_pattern': 'How many separate legal or regulatory matters, relative to its size (a 50,000-person employer will have '
                         'more). Count each distinct case, agency action, settlement or citation once: a state wage citation, a '
                         'federal lawsuit and a DOJ settlement are three matters, even about one employer.',
        'regulatory_enforcement': None, 'worker_protection': None,
    }
    note = ' Cite the evidence item about this matter, which may differ from the most serious legal matter\'s.'
    harmful_note = (' Weapons and military supply, fossil-fuel extraction, gambling, predatory lending and crypto are not a social '
                    'mission: for them, answer `none`.')
    for question in rubric['impact']:
        if question['key'] == 'mission_centrality':
            question['ask'] = question['ask'].rstrip() + harmful_note
    for question in rubric['audit']:
        if question['key'] in asks:
            question['ask'] = asks[question['key']] or question['ask'].rstrip() + note
    at = next(i for i, question in enumerate(rubric['impact']) if question['key'] == 'depth_of_need') + 1
    rubric['impact'] = rubric['impact'][:at] + [life_changing, systemic_change] + rubric['impact'][at:]
    # The safety of the people it serves (2026-10-02, the user's call; experiments/2026-10-01_harm_to_people_served.ipynb):
    # KinderCare scored 89 on impact for an early-education mission while lawsuits and inspections described abuse and
    # neglect of the children in its care. Harm to the very people a mission serves tempers its impact (red flags below).
    # Judged by the pattern, not the count: a big chain's routine, unrelated suits aren't systemic.
    # Physical safety only (2026-10-02, the user's call after 100 employers: 4 of 14 "serious" answers were financial or
    # consumer cases, such as fraud reimbursements and kickbacks, which the legal and regulatory questions already cover).
    # Precautionary recalls (2026-10-03, the user's call after Velux lost the serious-harm penalty for two recalls that hurt
    # no one): a recall or safety warning issued before anyone was reported hurt isn't harm, and counts for the employer.
    people_served = q('harm_to_people_served', 'The physical safety and health of the people it serves or looks after (customers, patients, '
                      'children, students, residents, clients) over the last 10 years: abuse, neglect, injuries or deaths, or unsafe care, '
                      'food or products, from lawsuits, inspections, regulators, recalls or criminal charges. Only harm to people\'s bodies '
                      'or health counts: financial, fraud, billing, privacy or consumer-protection matters belong in the legal and '
                      'regulatory questions, not here. Not harm to its own staff (that is `worker_protection`), nor the harm its industry '
                      'does (that is `harm`). A recall or safety warning counts as harm only when the evidence reports people hurt or made '
                      'ill; one issued before anyone was reported hurt is `precautionary`. Judge the pattern, not the count: a large '
                      'chain\'s routine, unrelated lawsuits are `isolated` or `serious`. Cite the evidence item about it.', [
        L('precautionary', 1.3, 'only precautionary recalls or safety warnings, with no one reported hurt or made ill', cite=True),
        L('none_found', 1.0, 'nothing in the evidence'),
        L('isolated', 0.7, 'a single incident, or allegations in one lawsuit', cite=True),
        L('serious', 0.3, 'several unrelated incidents, a regulator finding, or a major lawsuit, or a recall after people were hurt', cite=True),
        L('systemic', 0.0, "a pattern: the same kind of harm repeated across several sites or years, a regulator's finding of systemic "
                           'failure, or a recall or failure that caused deaths or widespread injury', cite=True),
    ], unknown=False, fallback='none_found')
    at = next(i for i, question in enumerate(rubric['impact']) if question['key'] == 'harm') + 1
    rubric['impact'] = rubric['impact'][:at] + [people_served] + rubric['impact'][at:]
    # Findings named as what the AI found others reporting ('reported', 'alleged', 'found'), at the same strength.
    relabel = {
        'severe legal issue': 'severe legal matter reported', 'serious recent legal issue': 'serious legal matter reported in the last 5 years',
        'serious older legal issue': 'serious legal matter reported over 5 years ago', 'moderate open legal issue': 'open moderate legal matter reported',
        'recurring legal problems': 'recurring legal matters reported', 'closing or bankrupt': 'closure or bankruptcy reported',
        'financially distressed': 'financial distress reported', 'serious worker-protection violations': 'serious worker-protection violations reported',
        'notable worker-protection violations': 'worker-protection citations or back-wage orders reported',
        'likely scam posting': 'recruitment scam signs reported', 'likely ghost posting': 'signs of a filled posting found',
        'doubtful identity': 'identity not confirmed by sources', 'repeated or mass layoffs': 'repeated or mass layoffs reported',
        'serious leadership concerns': 'misconduct allegations involving leaders reported',
        'serious product or service problems': 'major recalls or regulator warnings reported', 'toxic culture': 'hostile culture reported',
        'abusive management': 'bullying or retaliation by managers reported', 'poor management': 'poor management reported',
        'very negative reviews': 'very negative employee reviews found', 'negative reviews': 'negative employee reviews found',
        'exploitative pay': 'unpaid, withheld or poverty pay reported', 'serious safety concerns': 'serious safety problems reported',
        'severe government enforcement': 'severe government enforcement reported',
        'significant government enforcement': 'significant government enforcement reported',
        'major public controversy': 'widely reported misconduct allegations', 'MLM or pay-to-work': 'MLM or pay-to-work model reported',
        'exploitative hiring model': 'exploitative hiring practices reported', 'major data breach': 'major data breach reported',
        'harassment complaints': 'repeated harassment complaints in reviews', 'retaliation complaints': 'repeated retaliation complaints in reviews',
        'unsafe-conditions complaints': 'repeated unsafe-conditions complaints in reviews',
        'poor interview experience': 'poor hiring experience reported by candidates',
    }
    penalties = [(score, condition, 0.075 if condition == {'interview_experience': ['poor']} else take, relabel.get(label, label))
                 for score, condition, take, label in v4['PENALTIES']]
    # Legal findings beyond Org Health (2026-10-01, the user's call; experiments/2026-10-01_legal_matters_on_qol_and_impact.ipynb):
    # labour findings against its own workers lower quality of life; a serious or severe legal matter lowers impact (and
    # lifts the no-harm floor). Weighed for size like the audit's exposure findings (severe ones never are).
    penalties += [('qualityOfLife', {'worker_protection': ['notable']}, 0.10, 'worker-protection citations or back-wage orders (quality of life)'),
                  ('qualityOfLife', {'worker_protection': ['serious']}, 0.20, 'serious worker-protection violations (quality of life)'),
                  ('impact', {'legal_severity': ['serious']}, 0.10, 'serious legal matter (impact)'),
                  ('impact', {'legal_severity': ['severe']}, 0.20, 'severe legal matter (impact)'),
                  # Harm to the people it serves (2026-10-02, the user's call): never weighed for size (judged by its pattern).
                  ('impact', {'harm_to_people_served': ['serious']}, 0.30, 'serious safety matters involving people served reported'),
                  ('impact', {'harm_to_people_served': ['systemic']}, 0.60, 'repeated safety matters involving people served reported')]
    reference = {
        # Org health: nothing found, ordinary standing.
        'identity': 'consistent', 'operating_history': '5_to_20_years', 'organisation_size': 'medium_100_to_999', 'financial_health': 'stable',
        'third_party_auditing': 'none_found', 'product_service_health': 'normal', 'layoffs': 'none_found', 'legal_severity': 'none_found',
        'legal_status': 'no_issue', 'legal_pattern': 'none', 'issue_recency': 'no_issue', 'worker_protection': 'none_found',
        'posting_legitimacy': 'consistent', 'transparency': 'moderate', 'leadership': 'steady', 'regulatory_enforcement': 'none_found',
        'public_controversies': 'none_found', 'data_breaches': 'none_found', 'ownership_changes': 'stable', 'hiring_model': 'normal',
        # Quality of life: the middle of the road.
        'overall_sentiment': 'mixed', 'compensation': 'at_market', 'compensation_transparency': 'hidden',
        'benefits': 'standard', 'work_life_balance': 'busy', 'schedule_flexibility': 'some', 'creative_agency': 'some',
        'leadership_opportunity': 'some', 'growth_and_training': 'some', 'management': 'mixed', 'culture': 'mixed', 'job_security': 'some_risk',
        'physical_safety': 'low_risk', 'employment_duration': 'normal', 'rating_trend': 'stable', 'interview_experience': 'mixed',
        'review_rating': 3.5, 'rating_work_life_balance': 3.5, 'rating_pay_benefits': 3.5, 'rating_job_security': 3.5,
        'rating_management': 3.5, 'rating_culture': 3.5, 'rating_career': 3.5, 'recommend_pct': 60, 'ceo_approval_pct': 60,
        # Impact: an ordinary business that does no harm.
        'impact_area': 'ordinary_commercial', 'cause_legitimacy': 'no_social_cause', 'mission_centrality': 'none', 'immediacy': 'none',
        'scale_of_reach': 'none', 'depth_of_need': 'none', 'life_changing': 'none', 'systemic_change': 'none', 'quantified_impact': 'none', 'impact_legacy': 'none', 'impact_washing': 'none',
        'potential_payoff': 'modest', 'innovation': 'established', 'harm': 'none', 'harm_to_people_served': 'none_found',
        'mission_first': 'ordinary_business',
    }
    scaled ={key: 'mission_centrality' for key in ['immediacy', 'scale_of_reach', 'depth_of_need', 'life_changing', 'systemic_change',
                                                    'quantified_impact', 'impact_legacy']}
    serious, core, minor = (['harassment_or_discrimination', 'retaliation', 'unsafe_conditions', 'unpaid_overtime'],
                            ['low_pay', 'poor_management', 'long_hours', 'understaffing', 'job_insecurity', 'high_pressure_targets', 'favouritism'],
                            ['poor_training', 'disorganisation', 'poor_communication'])
    design = {
        # v4's fitted points are the starting point (same features); the rest of this replaces some of them.
        'points_from': 'v4',
        # Shown points per unit of goodness (a level's goodness less the ordinary one's, times this).
        'per_unit': {('audit', 'operating_history'): 5, ('audit', 'third_party_auditing'): 5, ('audit', 'organisation_size'): 0,
                     ('qualityOfLife', 'compensation_transparency'): 4, ('qualityOfLife', 'creative_agency'): 4,
                     ('qualityOfLife', 'leadership_opportunity'): 4, ('qualityOfLife', 'growth_and_training'): 5,
                     ('qualityOfLife', 'management'): 6, ('qualityOfLife', 'employment_duration'): 12.5,
                     ('qualityOfLife', 'interview_experience'): 10, ('impact', 'life_changing'): 8, ('impact', 'systemic_change'): 8,
                     ('impact', 'cause_legitimacy'): 3, ('impact', 'immediacy'): 3, ('impact', 'scale_of_reach'): 4,
                     ('impact', 'quantified_impact'): 3, ('impact', 'impact_legacy'): 2, ('impact', 'impact_washing'): 6,
                     ('impact', 'harm_to_people_served'): 10},
        # Sub-ratings count by value, the same for each: points per star from 3.5/5 (the overall rating is fitted).
        'per_star': {key: 1.0 for key in ['rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security', 'rating_management',
                                          'rating_culture', 'rating_career']},
        # Shares: points per 20 percentage points from 60%.
        'per_20_points': {'recommend_pct': 1.0, 'ceo_approval_pct': 0.5},
        'lists': {'complaint_themes': {**{item: -5.0 for item in serious}, **{item: -4.0 for item in core}, **{item: -2.5 for item in minor}},
                  'praise_themes': {item: 3.0 for item, _ in v4['LISTS']['qualityOfLife'][1][2]}},
        # Each tag counts in the scores it's about (every other tag-score pair: 0); flexible hours on impact too (the user's call).
        'tags': {'impact': {'b_corp': 6, 'public_benefit_corp': 4, 'nonprofit': 3.7, 'carbon_neutral': 3, 'one_percent_for_the_planet': 3,
                            'fair_trade': 3, 'women_owned': 3.7, 'minority_owned': 3.7, 'veteran_owned': 3.7, 'indigenous_owned': 3.7,
                            'employee_owned': 3.7, 'living_wage_accredited': 2, 'flexible_hours': 2},
                 'qualityOfLife': {'great_place_to_work': 4, 'four_day_week': 3, 'flexible_hours': 3, 'unionised': 2,
                                   'living_wage_accredited': 3, 'employee_owned': 2, 'osha_vpp_star': 3},
                 'audit': {}},
        # Peer answers sharing one fitted value.
        'tied': {('impact', 'impact_area'): MISSION_AREAS},
        # Impact areas levelled (the user's call, 2026-10-01): every mission area alike, an ordinary business the zero point.
        'category_points': {('impact', 'impact_area'): {**{area: 8.6 for area in MISSION_AREAS}, 'ordinary_commercial': 0.0, 'harmful_industry': -14.5}},
    }
    # Defence suppliers that make no weapons are ordinary businesses (the user's call, 2026-10-02; experiments/
    # 2026-10-02_harmful_industry_wording.ipynb): 3.8 Flash called StandardAero, AAR Corp and KBR (engine maintenance,
    # logistics, engineering) a harmful industry from "weapons", "military supply" and the template's "anything related to
    # military"; weapons makers (Lockheed Martin, Northrop Grumman) stay harmful. Wording only: no level or point changes.
    weapons = {('impact_area', 'harmful_industry'): 'making weapons or weapon parts, predatory lending, fossil extraction, gambling, crypto, '
                                                   'surveillance (a defence or government supplier that makes neither, such as maintenance and '
                                                   'repair, IT, logistics, engineering, training or catering, is not one)',
               ('harm', 'significant'): 'environmental damage, exploitative products, surveillance, parts made for weapons',
               ('harm', 'severe'): 'making weapons, predatory lending, fossil extraction, gambling, crypto, harm to children'}
    for question in rubric['impact']:
        question['levels'] = [(name, goodness, weapons.get((question['key'], name), description), cite)
                              for name, goodness, description, cite in question['levels']]
    # Class and collective actions are serious, proposed or certified (the user's call, 2026-10-03, after reviews had
    # graded them both ways). Merger matters don't count (the user's call, 2026-10-03: "they don't harm employees or the
    # public"), unless the deal itself harms its workers or the people it serves (WTW's Newfront noncompete suit does).
    merger_note = (' Leave out merger matters (a regulator reviewing, conditioning or suing to block a deal; disputes between companies '
                   'or shareholders over one) unless they harm its workers or the people it serves.')
    # Only matters it is accused in (2026-10-03, the user's call: "Companies should only lose points when they're the ones
    # accused of misconduct"): 8 published answers had graded suits the employer brought (Delinea Inc. v. Saviynt). Its own
    # officers' misconduct in office counts even when it later sued them (the user's call on UofL v. Ramsey).
    accused_note = (' Count only matters in which it is the one accused (sued, charged, cited, investigated or penalised): leave out suits, '
                    'complaints or claims it brought against others, and matters where it was the victim. Misconduct by its own officers '
                    'or staff in their jobs counts, even if it later sued them.')
    legal_levels = {('legal_severity', 'serious'): 'major enforcement, class or collective actions (filed or certified), large penalties '
                                                   'or systemic allegations'}
    for question in rubric['audit']:
        if question['key'] in ('legal_severity', 'legal_pattern', 'regulatory_enforcement', 'public_controversies'):
            question['ask'] = question['ask'].rstrip() + merger_note + accused_note
        question['levels'] = [(name, goodness, legal_levels.get((question['key'], name), description), cite)
                              for name, goodness, description, cite in question['levels']]
    template_lines = [
        ('Give very low impact score to companies that engage with anything related to military or weapons.',
         'Give very low impact score to companies that make weapons or weapon parts. Supplying the military in other ways (maintenance '
         "and repair, IT, logistics, engineering, catering) doesn't make a company a weapons maker; judge the rest of its record as any "
         "other company's."),
        ('- defense/surveillance/military use', '- weapons or surveillance'),
    ]
    return {**v4, 'RUBRIC': rubric, 'PENALTIES': penalties, 'REFERENCE': reference, 'SCALED_BY': scaled, 'DESIGN': design,
            'READS': ['v4'], 'ATTRIBUTED_SUMMARIES': True, 'POSITIVE_SUMMARIES': False, 'CITED_SUMMARIES': True, 'LEAN_REPLACEMENTS': LEAN_REPLACEMENTS + template_lines,
            # The no-harm floor protects every employer doing no notable harm, mission areas as well as ordinary businesses
            # (2026-10-01: an ordinary business previewed as an education employer fell below the floor it had kept).
            # Not with a serious or severe legal matter (the user's call, 2026-10-01), nor serious harm to the people it serves.
            'FLOORS': [('impact', {'impact_area': list(MISSION_AREAS) + ['ordinary_commercial'], 'harm': ['none', 'minor'],
                                   'mission_first': ['mission_first', 'balanced', 'ordinary_business'],
                                   'legal_severity': ['none_found', 'minor', 'moderate'],
                                   'harm_to_people_served': ['precautionary', 'none_found', 'isolated']}, 50),
                       # A serious matter that is technical or a business dispute isn't notable harm either (GRAVITY).
                       ('impact', {'impact_area': list(MISSION_AREAS) + ['ordinary_commercial'], 'harm': ['none', 'minor'],
                                   'mission_first': ['mission_first', 'balanced', 'ordinary_business'],
                                   'legal_severity': ['serious'], 'allegation_gravity': ['technical', 'business_dispute'],
                                   'harm_to_people_served': ['precautionary', 'none_found', 'isolated']}, 50)],
            # How serious the most serious legal matter is (2026-10-03, the user's call; see GRAVITY above): a technical matter
            # counts a quarter, a dispute with another company half.
            'GRAVITY': {'question': 'allegation_gravity',
                        'ask': 'What the most serious legal matter accuses it of, whatever the kind of case.',
                        # Wording 2 (2026-10-03, experiments/2026-10-03_seriousness_meter_and_accused_only.ipynb): a debt-collection
                        # letter said to mislead had read as harm to people ("misleading consumers").
                        'levels': [('technical', 'a form, letter, notice, disclosure, filing or licence that broke a rule (its wording, content or '
                                                 'timing), with no one shown to have lost money or been hurt'),
                                   ('business_dispute', 'contracts, intellectual property, trade secrets or competition with other companies'),
                                   ('harm_to_people', 'harm to workers, customers, patients or the public: unpaid or unequal pay, discrimination, '
                                                      'safety, privacy, or customers deceived out of money'),
                                   ('deliberate_wrongdoing', 'deliberate fraud, price-fixing, bribery, cover-ups or retaliation'),
                                   ('grave', 'deaths, abuse, forced or child labour, or endangering the public')],
                        'factors': {'technical': 0.25, 'business_dispute': 0.5},
                        # A red flag it lightens names it: 'serious legal matter reported over 5 years ago (a paperwork or procedural matter)'.
                        'flag_words': {'technical': 'a paperwork or procedural matter', 'business_dispute': 'a dispute with another company'},
                        'scales': ['legal_severity', 'legal_status', 'issue_recency']},
            'HARMFUL_INDUSTRY': {'harm': 'severe', 'mission_centrality': 'none', 'cause_legitimacy': 'questionable', 'immediacy': 'none',
                                 'scale_of_reach': 'none', 'depth_of_need': 'none', 'life_changing': 'none', 'systemic_change': 'none',
                                 'quantified_impact': 'none', 'impact_legacy': 'none', 'potential_payoff': 'negligible', 'innovation': 'none'},
            'LEGAL_CLUSTER': {'questions': ['legal_severity', 'legal_status', 'issue_recency', 'regulatory_enforcement', 'worker_protection'], 'alpha': 0.5,
                              'by_source': True, 'describes': {'legal_status': 'legal_severity', 'issue_recency': 'legal_severity'},
                              # Several or recurring matters (the model's own count): its legal answers are separate matters.
                              'distinct_when': {'legal_pattern': ['several', 'recurring']}}, 'FINDINGS_ABOVE_FLOOR': True, 'LEAN_PROMPT': True,
            'NUMBERS': numbers, 'OTHER_TAGS': False,
            'DATE_WINDOWS': {'layoffs': 3, 'ownership_changes': 3, 'data_breaches': 5, 'legal_severity': 10, 'regulatory_enforcement': 10,
                             'harm_to_people_served': 10}}


def _v6_overrides():
    """v6 (2026-10-03, the user's calls after 45 employers were scored by hand from the same evidence as the model;
    experiments/2026-10-03_hand_scored_top_100.ipynb and 2026-10-03_scoring_improvements.ipynb).

    - Quality of life: rating trend and job security dropped, creative agency and schedule flexibility merged into job
      freedom. The evidence settled each of them for only 7-14 of the 45, and the model filled the rest with the ordinary
      answer (job security moved a score by up to 8.6 points on a guess). Answers given before are read as they are: job
      freedom from the two it replaced (derive_job_freedom).
    - Pay transparency comes from our own data (the share of its job ads that post pay: CODE_ANSWERED, set by
      python/ai_batch.py from the evidence item the research adds), not the model, which answered `hidden` for 38 of the
      45 (9 of them post pay on their ads).
    - The seriousness of the most serious legal matter is asked in the prompt (GRAVITY 'asked'), with the room the dropped
      questions left in Gemini's response schema; the legal check still settles it when it checks that matter.
    - Review pages (REVIEW_EVIDENCE, python/evidence_meta.py): narrow pages (one review, filtered by a word, a job title or
      a place) count as no source; a rating is weighed by how many reviews it stands on (a Bayesian average toward 3.5),
      and sub-ratings, shares and themes need enough reviews.
    - Impact: a mission area cited only to the employer's own description falls back to ordinary (MISSION_SOURCES) unless
      it's a registered nonprofit (an IRS or Charity Commission record in the evidence) or a public body; a staffing agency
      or job board (server/data/middlemen.txt, a staffing word in its name) has no social mission of its own (AGENCY);
      nationwide opioid suits or settlements are systemic harm to the people served (the owner's call); and the no-harm
      floor steps down by seriousness (a serious legal matter 40, serious harm to the people served 35) instead of
      falling away (Tractor Supply's $5.1M settlement graded serious rather than moderate moved its impact 50 -> 16)."""
    import copy
    import evidence_meta
    v5 = _v5_overrides()
    rubric = copy.deepcopy(v5['RUBRIC'])
    job_freedom = q('job_freedom', 'How much say people have over how and when they work: autonomy over the work itself and control over their hours.', [
        L('very_high', 1.25, 'self-directed work with self-set hours: real ownership of how and when the work is done', cite=True),
        L('high', 1.0, 'trusted to decide how the work is done, or flexible or self-set hours', cite=True),
        L('some', 0.6, 'the ordinary say over the work and the hours'),
        L('low', 0.25, 'micromanaged or scripted work, or rigid or unpredictable schedules', cite=True),
    ])
    # Misread levels (the hand-scored benchmark): buying another company was read as being bought (Mavis Tire buying Midas,
    # GI Group buying Kelly's European business), and large revenue as strong finances (18 of 45). The user's calls
    # (2026-10-03): the level is named for what it is, and `strong` needs a profit, cash or a credit rating.
    for question in rubric['audit']:
        if question['key'] == 'ownership_changes':
            question['ask'] = ("Changes in who owns it in the last 3 years: whether it was bought by or merged into another company, or bought "
                               "by private equity. Its own purchases of other companies don't count.")
            question['levels'] = [L('stable', 1.0, 'the same owners'),
                                  L('bought_by_another_company', 0.6, "it was bought by, or merged into, another company (buying other companies doesn't count)", cite=True),
                                  L('private_equity_rollup', 0.4, 'bought by private equity, or part of a roll-up', cite=True)]
        elif question['key'] == 'financial_health':
            question['levels'] = [(name, goodness, {'strong': 'a reported profit or surplus, strong cash reserves or a strong credit rating '
                                                              '(revenue or size alone is `stable`)',
                                                    'stable': 'no signs of trouble, or only its revenue or size is known'}.get(name, description), cite)
                                  for name, goodness, description, cite in question['levels']]
    rubric['qualityOfLife'] = [job_freedom if question['key'] == 'creative_agency' else question for question in rubric['qualityOfLife']
                               if question['key'] not in ('rating_trend', 'job_security', 'schedule_flexibility')]
    for question in rubric['impact']:
        if question['key'] == 'impact_area':
            question['ask'] = (question['ask'].rstrip() + ' A staffing or recruitment agency, a job board or a hiring platform is '
                               '`ordinary_commercial`, whatever its clients do. Cite a mission area to an independent source (news, an '
                               "encyclopedia, a government or registry record), not the employer's own site, careers pages or job ads.")
        elif question['key'] == 'harm_to_people_served':
            question['ask'] = (question['ask'].rstrip() + ' Nationwide lawsuits or settlements over how it dispensed, distributed or made '
                               'opioids are `systemic`.')
    # When an issue happened doesn't count, only whether it did (the user's call, 2026-10-03, after undated items let old
    # breaches stand as recent): issue_recency is dropped and the issue questions lose their time windows. Ownership changes
    # keep theirs (3 years): a change of owner decades ago says nothing about the employer today.
    rubric['audit'] = [question for question in rubric['audit'] if question['key'] != 'issue_recency']
    for question in rubric['audit'] + rubric['impact']:
        for phrase in (' in the last 10 years', ' in the last 5 years', ' in the last 3 years', ' over the last 10 years'):
            if question['key'] != 'ownership_changes':
                question['ask'] = question['ask'].replace(phrase, '')
    penalties = [(score, condition, take, label) for score, condition, take, label in v5['PENALTIES'] if 'issue_recency' not in condition]
    at = next(i for i, (_, condition, _, _) in enumerate(penalties) if condition == {'legal_severity': ['severe']}) + 1
    penalties[at:at] = [('audit', {'legal_severity': ['serious']}, 0.30, 'serious legal matter reported'),
                        ('audit', {'legal_severity': ['moderate']}, 0.08, 'moderate legal matter reported')]
    no_recency = lambda keys: [key for key in keys if key != 'issue_recency']
    reference = {key: value for key, value in v5['REFERENCE'].items()
                 if key not in ('rating_trend', 'job_security', 'schedule_flexibility', 'creative_agency', 'issue_recency')}
    reference['job_freedom'] = 'some'
    design = copy.deepcopy(v5['DESIGN'])
    design['per_unit'].pop(('qualityOfLife', 'creative_agency'))
    # Schedule flexibility was worth 9.6 points per unit of goodness (+3.4 / -3.4) and creative agency 4 (+2.6 / -1.4): one
    # answer now, so a little under the two together (very high +5.2, high +3.2, low -2.8).
    design['per_unit'][('qualityOfLife', 'job_freedom')] = 8
    ordinary_or_mission = {'impact_area': list(MISSION_AREAS) + ['ordinary_commercial'], 'harm': ['none', 'minor'],
                           'mission_first': ['mission_first', 'balanced', 'ordinary_business']}
    floors = v5['FLOORS'] + [
        ('impact', {**ordinary_or_mission, 'legal_severity': ['serious'], 'harm_to_people_served': ['precautionary', 'none_found', 'isolated']}, 40),
        ('impact', {**ordinary_or_mission, 'legal_severity': ['none_found', 'minor', 'moderate', 'serious'], 'harm_to_people_served': ['serious']}, 35),
    ]
    return {**v5, 'RUBRIC': rubric, 'REFERENCE': reference, 'DESIGN': design, 'FLOORS': floors, 'READS': ['v4', 'v5'], 'PENALTIES': penalties,
            'DATE_WINDOWS': {'ownership_changes': 3},
            'LEGAL_RESET': {key: value for key, value in LEGAL_RESET.items() if key != 'issue_recency'},
            'SIZE_TEMPERED': {key: levels for key, levels in SIZE_TEMPERED.items() if key != 'issue_recency'},
            'SIZE_TEMPERED_WITH': {key: owner for key, owner in SIZE_TEMPERED_WITH.items() if key != 'issue_recency'},
            'LEGAL_CLUSTER': {**v5['LEGAL_CLUSTER'], 'questions': no_recency(v5['LEGAL_CLUSTER']['questions']),
                              'describes': {key: owner for key, owner in v5['LEGAL_CLUSTER']['describes'].items() if key != 'issue_recency'}},
            'CODE_ANSWERED': {'compensation_transparency'},
            'LEVEL_RENAMES': {'ownership_changes': {'acquired_or_merged': 'bought_by_another_company'}},
            'GRAVITY': {**v5['GRAVITY'], 'asked': True, 'after': 'legal_severity', 'scales': no_recency(v5['GRAVITY']['scales'])},
            # Review answers count for the reviews behind them: n / (n + prior_reviews); a page stating no count (and none
            # on its site) is taken to stand on assumed_reviews.
            'REVIEW_EVIDENCE': {'narrow_kinds': list(evidence_meta.NARROW_KINDS), 'prior': 3.5, 'prior_reviews': 20, 'assumed_reviews': 20},
            'MISSION_SOURCES': {'areas': list(MISSION_AREAS), 'fallback': 'ordinary_commercial'},
            'AGENCY': {key: reference[key] for key in ('impact_area', 'cause_legitimacy', 'mission_centrality', 'immediacy', 'scale_of_reach',
                                                       'depth_of_need', 'life_changing', 'systemic_change', 'quantified_impact',
                                                       'impact_legacy', 'potential_payoff', 'innovation')}}


def _v7_overrides():
    """v7 (2026-10-03, the user's ask after experiments/2026-10-03_accuracy_gap_causes.ipynb: "refine our prompt to be more
    exact & fold some of the more ambiguous qol questions together to make up the room"). On the 45 hand-scored employers
    the model's remaining gap was mostly systematic (76-93%), on the boundary between two neighbouring levels, set by
    precedents in scoringGuide.md that the prompt never stated.

    - Exact boundaries in the prompt, written from the guide's precedents: dollar lines for the legal record (the owner's
      calls: a large settlement with no finding of fault is serious, drawn at $1 million; a California PAGA action is a
      class action), matter counts by size, what makes a controversy major, a breach major, a product problem serious,
      the industries whose core business harms, profit-heavy, health care's mission, and rating bands for review levels.
    - Folded: culture and management into how staff are treated (`treatment`), leadership opportunity and growth into
      `career_growth`, and tenure (rarely in the evidence: 1 of 45 sheets) into the review themes (`high_turnover`,
      `long_tenure`). Answers given before are read through FOLDS and TO_THEMES.
    - Code: review levels set from the page's sub-ratings (REVIEW_BANDS); themes only from review pages or a workers'
      class action (THEMES_FROM_REVIEWS); an OSHA complaint, referral or accident inspection raises safety at work to
      some concerns (python/completeness.py)."""
    import copy
    v6 = _v6_overrides()
    rubric = copy.deepcopy(v6['RUBRIC'])
    levels_of = lambda question: {name: (goodness, description, cite) for name, goodness, description, cite in question['levels']}

    def reword(question, ask=None, add=None, **descriptions):
        if ask is not None:
            question['ask'] = ask
        if add:
            question['ask'] = question['ask'].rstrip() + ' ' + add
        question['levels'] = [L(name, goodness, descriptions.get(name, description), cite) for name, goodness, description, cite in question['levels']]

    sized = 'Settlements, penalties, judgments and back pay count by their amount, whether or not it admitted fault.'
    for question in rubric['audit']:
        key = question['key']
        if key == 'third_party_auditing':
            reword(question, add="Its own reports, the audits it runs on its suppliers, and lists of its penalties aren't independent checks of it.",
                   strong='two or more independent checks (audited accounts plus an ISO, LEED, B Corp or accreditation), or a top charity-evaluator rating',
                   some="one independent check: audited accounts (a listed company's annual report counts), a certification, an accreditation or an inspection it passed")
        elif key == 'product_service_health':
            # 9.6.0: counts for the judgement words (agent_todo.txt: "avoid ambiguous language"): customer ratings from 100 or more
            # reviews, 4.0 or more out of 5 strong and under 3.0 low; the ordinary level is what neither list names.
            reword(question, strong_reputation="independent awards, rankings or ratings of what it sells (an analyst's leader rating, a 'best of' "
                                               'designation, customer ratings of 4.0 or more out of 5 from 100 or more reviews); not its own '
                                               'claims, investor awards or its size',
                   normal='no independent award, ranking or rating of what it sells, and none of the problems below',
                   some_problems="customer complaints or customer ratings under 3.0 out of 5 from 100 or more reviews, customers' lawsuits or "
                                 'class actions over fees, advertising or '
                                 'warranties, a recall, a health-inspection closure, or a regulator penalty under $100,000',
                   serious_problems="a regulator's or attorney general's action over deceiving or harming its customers (an order, a suit, or a "
                                    'penalty or settlement of $100,000 or more), an FDA warning letter, repeated safety citations about its '
                                    'products or care, or a product failure that halted operations or hurt people')
        elif key == 'legal_severity':
            reword(question, add=sized + " A subsidiary's or predecessor's matter counts when the evidence ties it to this employer.",
                   minor="routine disputes, fines under $100,000, or one person's suit or complaint (pending, dismissed or settled for little)",
                   moderate="a settlement, judgment or penalty from $100,000 to under $1 million, or one person's suit alleging serious misconduct",
                   serious='a class, collective or representative action (California PAGA claims included), filed, certified or settled; a '
                           'settlement, judgment or penalty of $1 million or more; major enforcement; or systemic allegations',
                   severe='a criminal resolution (a plea, conviction or deferred prosecution agreement), deaths, or a finding of systemic wrongdoing')
        elif key == 'legal_pattern':
            reword(question, add='Several actions or reports about one case or one incident (one breach, one recall) are one matter.',
                   isolated='1-3 distinct matters for an employer of 1,000 or more staff; 1-2 for a smaller one',
                   several='4 or more unrelated matters (3 or more for an employer under 1,000 staff)',
                   recurring='the same kind of matter (wage, discrimination, safety, consumer deception, fraud...) in 3 or more separate '
                             'cases, each brought by a government agency, filed as a class or collective action, or ending in $100,000 or '
                             "more; individual suits and small penalty-database entries don't count toward it")
        elif key == 'worker_protection':
            # "I think it should be 1m no matter what" (the owner, 2026-10-03): no paperwork exception; a $1 million settlement
            # over job ads without pay ranges (Target's) is `serious` like any other.
            reword(question, add=sized + ' Applicants count as workers.',
                   minor='a single inspection or complaint, citations or payouts under $100,000 in all, or one person\'s suit',
                   notable='citations, back pay or settlements from $100,000 to under $1 million, many serious safety citations, or a '
                           "workers' class or collective action not yet settled",
                   serious='$1 million or more in settlements, penalties or back pay, wilful or repeat violations, or a worker\'s death')
        elif key == 'regulatory_enforcement':
            reword(question, add="A subsidiary's or predecessor's matter counts when the evidence ties it to this employer.",
                   minor='warnings, citations or penalties under $100,000 in all',
                   significant='penalties or settlements with a regulator of $100,000 or more (a civil settlement however large), consent '
                               'orders, or repeated citations',
                   severe='a criminal resolution (a plea, conviction or deferred prosecution agreement), debarment, or a sanction beyond money '
                          '(a licence revoked, a monitor imposed)')
        elif key == 'public_controversies':
            reword(question, add="A product failure or a merger isn't misconduct.",
                   minor='local, regional, trade, legal or business press, or a single national outlet',
                   major="alleged misconduct reported by two or more national general-news outlets (AP, Reuters' news desk, CNN, NPR, the "
                         "BBC, a national paper's news desk)")
        elif key == 'data_breaches':
            reword(question, add="A vendor's breach of its data counts.",
                   minor="a breach of under 100,000 people's data, one of unstated size, or a hacker's unconfirmed claim",
                   major="a breach of 100,000 or more people's data, or a privacy penalty of $1 million or more")
        elif key == 'leadership':
            reword(question, add="Its present leaders only. Low CEO approval in reviews isn't a leadership finding.",
                   some_concerns='the CEO or several top executives replaced within two years, a public dispute among leaders, or a '
                                 "shareholder suit naming its executives (one planned CEO succession isn't)",
                   serious_concerns='misconduct allegations or an investigation naming a current leader')
        elif key == 'transparency':
            reword(question, high="named leadership plus annual reports, audited accounts or regulatory filings (a listed company's SEC "
                                  'filings count)')
    folded = {'culture', 'management', 'leadership_opportunity', 'growth_and_training', 'employment_duration'}
    treatment = q('treatment', 'How managers and colleagues treat people: fairness, respect and support. When the review page with the '
                               'most reviews gives management and culture sub-ratings, their average sets the level.', [
        L('very_respectful', 1.25, 'consistently praised as fair, supportive and respectful (ratings about 4.2 or more)', cite=True),
        L('respectful', 1.0, 'ratings of about 3.6-4.1, or respectful and supportive in most reviews', cite=True),
        L('mixed', 0.5, 'ratings of about 3.0-3.5, or praise and complaints in balance', cite=True),
        L('poor', 0.2, 'ratings under 3.0, or favouritism, poor communication, micromanagement or cliques reported again and again', cite=True),
        L('hostile', 0.1, 'bullying, intimidation, retaliation or a blame culture reported again and again', cite=True),
        L('harassment_or_discrimination', 0.0, "harassment or discrimination reported as a pattern: in several reviews, or across several "
                                               "sites (one lawsuit isn't a pattern)", cite=True),
    ])
    career_growth = q('career_growth', 'Training, mentoring and routes up: promotion from within and development. The career-opportunities '
                                       "sub-rating sets the level when there is one; the employer's own programmes and job ads alone give `some`.", [
        L('very_strong', 1.25, 'a standout: structured training, mentoring and paid development for everyone, praised in reviews or by '
                               'independent sources', cite=True),
        L('strong', 1.0, 'a career rating of 4.0 or more, or reviews or independent sources praising training and promotion from within', cite=True),
        L('some', 0.6, 'the ordinary: some training and promotion (a career rating of 3.0-3.9)'),
        L('limited', 0.25, 'a career rating under 3.0, or flat, dead-end work with outside hires only', cite=True),
    ])
    qol = []
    for question in rubric['qualityOfLife']:
        key = question['key']
        if key == 'culture':
            qol.append(treatment)
        elif key == 'leadership_opportunity':
            qol.append(career_growth)
        elif key in folded:
            continue
        else:
            qol.append(question)
            if key == 'compensation':
                reword(question, add="Only a source comparing its pay with the market for the same work sets it (this site's pay measure, a pay "
                                     "survey, a salary site's comparison); employees' ratings of pay or remarks that pay could be better don't: "
                                     'answer `unknown`.')
            elif key == 'work_life_balance':
                reword(question, add='The work-life sub-rating of the review page with the most reviews sets the level when there is one.',
                       sustainable='a work-life rating of 4.0 or more, or manageable hours in most reviews', busy='a rating of 3.0-3.9, or demanding at times',
                       heavy='a rating under 3.0, or regular long hours or high caseloads', burnout='burnout or crunch reported again and again')
            elif key == 'physical_safety':
                reword(question, add='At an employer of 100,000 or more staff, one serious injury among routine citations is `some_concerns`.',
                       low_risk='office or low-hazard work with no safety findings in the evidence, or hazardous work with a good record',
                       some_concerns='an OSHA or other safety inspection of it opened on a complaint, referral or accident, or that found '
                                     'violations; injury reports or safety complaints',
                       serious_concerns="a worker's death, wilful or repeat safety violations, or two or more serious injuries (a "
                                        'hospitalisation, amputation or loss of an eye) in separate incidents')
            elif key == 'interview_experience':
                reword(question, positive='about 70% or more of candidates positive, or respectful, clear and timely',
                       mixed='about 55-69% positive, or praise and complaints in balance',
                       poor='under 55% positive, or disrespect, ghosting, or excessive rounds or unpaid work')
    rubric['qualityOfLife'] = qol
    for question in rubric['impact']:
        key = question['key']
        if key == 'harm':
            reword(question, none="an ordinary business with no specific cost of what it does in the evidence (the ordinary footprint of any "
                                  "business isn't harm)",
                   minor='a specific social or environmental cost of what it does, shown in the evidence (misleading or high-pressure sales, '
                         'a polluting operation)',
                   significant='environmental damage, exploitative products, surveillance, parts made for weapons, selling road fuel as a main '
                               'business, or making fossil-fuel power or extraction equipment (gas turbines)')
        elif key == 'mission_first':
            reword(question, profit_heavy='leans hard into profit at the expense of customers, staff or its mission: a federal regulator, or two '
                                          'or more state regulators, alleging a practice of deceiving or overcharging its customers')
        elif key == 'mission_centrality':
            reword(question, add='Health care: a hospital system or care provider is `core_mission`; a retail pharmacy chain whose stores also '
                                 'sell general goods is `major_part`.')
        elif key == 'potential_payoff':
            reword(question, add='An ordinary business is `modest`.')
    lists = copy.deepcopy(v6['LISTS'])
    theme_rule = ("Stated in several reviews in the evidence, or in a review site's own summary of its reviews: one review isn't a theme, nor a "
                  "sub-rating on its own, nor a lawsuit, inspection or news report (except a class or collective action brought by many of its "
                  'own workers). Cite the review page.')
    for index, (key, text, items, sign) in enumerate(lists['qualityOfLife']):
        if key == 'complaint_themes':
            lists['qualityOfLife'][index] = (key, 'What employees complain about again and again. ' + theme_rule,
                                             items + [('high_turnover', 'people leave quickly, constant churn')], sign)
        elif key == 'praise_themes':
            lists['qualityOfLife'][index] = (key, 'What employees praise again and again. ' + theme_rule, items + [('long_tenure', 'people stay for years')], sign)
    reference = {key: value for key, value in v6['REFERENCE'].items() if key not in folded}
    reference.update({'treatment': 'mixed', 'career_growth': 'some'})
    design = copy.deepcopy(v6['DESIGN'])
    for key in ('management', 'leadership_opportunity', 'growth_and_training', 'employment_duration'):
        design['per_unit'].pop(('qualityOfLife', key), None)
    # Culture gave respectful +4.6 and management supportive +3.0 at an ordinary employer; treatment respectful +5 (very
    # respectful +7.5). Leadership strong +1.6 and growth strong +2.0: career growth strong +3.2 (very strong +5.2).
    design['per_unit'][('qualityOfLife', 'treatment')] = 10
    design['per_unit'][('qualityOfLife', 'career_growth')] = 8
    design['lists']['complaint_themes']['high_turnover'] = -4.0
    design['lists']['praise_themes']['long_tenure'] = 3.0
    penalties = [(score, condition, take, label) for score, condition, take, label in v6['PENALTIES']
                 if not set(condition) & {'culture', 'management'}]
    at = next(i for i, (_, condition, _, _) in enumerate(penalties) if 'overall_sentiment' in condition)
    penalties[at:at] = [('qualityOfLife', {'treatment': ['harassment_or_discrimination']}, 0.45, 'harassment or discrimination reported'),
                        ('qualityOfLife', {'treatment': ['hostile']}, 0.40, 'bullying, retaliation or a hostile culture reported'),
                        ('qualityOfLife', {'treatment': ['poor']}, 0.12, 'poor treatment of staff reported')]
    shared = {score: [(owner, key) for owner, key in pairs if key not in folded] for score, pairs in v6.get('SHARED', SHARED).items()}
    return {**v6, 'RUBRIC': rubric, 'LISTS': lists, 'REFERENCE': reference, 'DESIGN': design, 'PENALTIES': penalties,
            'SHARED': {score: pairs for score, pairs in shared.items() if pairs}, 'READS': ['v4', 'v5', 'v6'], 'OWN_WORDS': True,
            'IMPLIED_LEVELS': [{'score': 'impact', 'when': ['mission_first', ['profit_heavy', 'exploitative']], 'key': 'harm', 'from': ['none'],
                                'to': 'minor'}],
            'UNRATED_CAPS': {'treatment': {'above': ['respectful', 'very_respectful'], 'to': 'mixed'},
                             # 2026-10-04 evening (experiments/2026-10-04_unrated_cap_more): the same for work-life balance and career growth.
                             'work_life_balance': {'above': ['sustainable'], 'to': 'busy'},
                             'career_growth': {'above': ['strong', 'very_strong'], 'to': 'some'}},
            'FOLDS': {'treatment': {'from': {'culture': {'very_respectful': 2, 'respectful': 1, 'mixed': 0, 'toxic': -2, 'harassment_or_discrimination': -3},
                                             'management': {'exceptional': 2, 'supportive': 1, 'mixed': 0, 'poor': -1, 'abusive': -2}},
                                    'levels': [(2, 'very_respectful'), (1, 'respectful'), (0, 'mixed'), (-1, 'poor'), (-2, 'hostile'),
                                               (-99, 'harassment_or_discrimination')]},
                      'career_growth': {'from': {'leadership_opportunity': {'strong': 1, 'some': 0, 'limited': -1},
                                                 'growth_and_training': {'very_strong': 2, 'strong': 1, 'some': 0, 'limited': -1}},
                                        'levels': [(2, 'very_strong'), (1, 'strong'), (0, 'some'), (-99, 'limited')]}},
            'TO_THEMES': {'employment_duration': {'high_turnover': ('complaint_themes', 'high_turnover'),
                                                  'constant_churn': ('complaint_themes', 'high_turnover'),
                                                  'long_tenure': ('praise_themes', 'long_tenure')}},
            # The guide's bands (1.5, 6.5) and the hand-scoring rules (2, 3).
            'REVIEW_BANDS': [('treatment', ['rating_management', 'rating_culture'], [(3.6, 'respectful'), (3.0, 'mixed'), (0.0, 'poor')],
                              ['hostile', 'harassment_or_discrimination'], ['very_respectful']),
                             ('work_life_balance', ['rating_work_life_balance'], [(4.0, 'sustainable'), (3.0, 'busy'), (0.0, 'heavy')], ['burnout'], []),
                             ('career_growth', ['rating_career'], [(4.0, 'strong'), (3.0, 'some'), (0.0, 'limited')], [], ['very_strong'])],
            'THEMES_FROM_REVIEWS': True}


def _v8_overrides(mode='exact'):
    """v8: TESTED AND NOT ADOPTED (2026-10-03). It was worse than v7 on both hand-scored sets (benchmark legal_severity
    agreement 0.92 -> 0.79; held-out Org Health gap 3.38 -> 4.90; experiments/2026-10-03_accuracy_and_health.ipynb), and the
    owner chose to "go back in general to v7 & stick with that". Kept only so that notebook re-runs; the export uses v7.

    The owner's asks after v7 it tried:
    - "I think it should be 1m no matter what" (also in v7 since the same day: no paperwork exception in worker_protection).
    - "Have the model extract each legal matter's facts (type, amount, outcome) and let code apply the dollar lines": the
      model lists `legal_matters` (kind, whom it's about, who brought it, outcome, amount in US dollars, grave or not, year,
      evidence number) before the legal answers, and apply_matters sets legal_severity, legal_status, worker_protection,
      regulatory_enforcement and legal_pattern from them by v7's lines. On v7 the remaining dollar-line misses were mostly
      penalty-database pages where the model had to work out which sum went with which offence.
    'v8' applies the facts exactly; 'v8r' only lets them raise the model's levels (an experiment's comparison)."""
    import copy
    v7 = _v7_overrides()
    rubric = copy.deepcopy(v7['RUBRIC'])
    for question in rubric['audit']:
        if question['key'] == 'worker_protection':
            question['ask'] = re.sub(r' A paperwork matter \(.*?whatever it cost\.', '', question['ask'])
            assert 'paperwork' not in question['ask']
    return {**v7, 'RUBRIC': rubric, 'READS': v7['READS'] + ['v7'], 'MATTERS': {'mode': mode, 'max': 10}}


# v9's new top levels (the owner's ask, 2026-10-05: "org health can only go up to a maximum of 85 points. Let's add a few
# more platinum tiers so it can score higher"): {question: [(level, goodness, prompt description)]}, best first. Each earns
# its shown points over the question's old top level through its goodness, at v7's fitted points per unit (shown points =
# goodness above 1 x points per unit x the stretch): Platinum +4, a new Gold +2. Ownership's per-unit points are small
# (ownership barely moves the fitted score), so its Gold needs a large goodness. tests/test_scorecard_v9.py checks the
# shown points against TOP_TIER_POINTS. The tray names them in export_scorecard.DISPLAY.
TOP_TIER_POINTS = {('product_service_health', 'exceptional_reputation'): 4, ('worker_protection', 'exemplary_practices'): 4,
                   ('public_controversies', 'very_positive'): 4, ('public_controversies', 'positive'): 2,
                   ('ownership_changes', 'family_or_generational'): 2, ('regulatory_enforcement', 'exemplary_compliance'): 4,
                   ('work_life_balance', 'short_week'): 4,
                   # 8.31.0 (the owner's asks): Workforce Steadiness and Career Growth Platinum, Data & Privacy Gold and
                   # Platinum, Leadership Gold. Points over the question's old top level (career growth's is 1.25).
                   ('layoffs', 'exceptional_retention'): 4, ('data_breaches', 'exceptional_protection'): 4,
                   ('data_breaches', 'strong_protection'): 2, ('leadership', 'exceptional'): 2, ('career_growth', 'exceptional_investment'): 4,
                   # 8.33.0 (the owner's asks): Titanium, a sixth medal above Platinum, +2 over a Platinum below it (+6 over the
                   # old top where the Platinum was a new tier); new Platinums +4 and Golds +2 over the old top, as before.
                   ('product_service_health', 'world_class_reputation'): 6, ('public_controversies', 'praised_for_the_vulnerable'): 6,
                   ('financial_health', 'exceptional_strength'): 2, ('transparency', 'self_auditing'): 4,
                   ('physical_safety', 'exceptional_safety'): 4, ('physical_safety', 'strong_safety'): 2,
                   ('depth_of_need', 'desperate'): 2, ('harm', 'exceptional_footprint'): 6, ('harm', 'positive_footprint'): 4,
                   ('harm_to_people_served', 'exceptional_care'): 2}
TOP_TIERS = {
    'product_service_health': [
        ('world_class_reputation', 1.193, 'the best at what it does by every independent measure: the top national or international ranking in '
                                          'its field, held year after year, or the highest independent ratings everywhere it is rated; no serious '
                                          'problems with what it sells (not its own claims)'),
        ('exceptional_reputation', 1.129, "among the best at what it does by independent measure: a top national ranking or rating (a "
                                          "top-ranked hospital, CMS 5 stars or a Leapfrog A, an inspector's Outstanding, a #1 "
                                          "customer-satisfaction ranking such as J.D. Power's or the ACSI's), or "
                                          'consistently top ratings across independent sources; no serious problems with what it sells')],
    'worker_protection': [
        ('exemplary_practices', 1.286, "no violations toward its workers in the evidence, and independent signs of strong preventive "
                                       "practices: a regulator's model-workplace programme (OSHA's VPP Star, SHARP), an ISO 45001 "
                                       'certification, a Magnet or Pathway to Excellence designation, Investors in People Gold or '
                                       'Platinum, Living Wage accreditation, or safety or fair-labour awards from an outside body (not '
                                       'its own claims)')],
    'regulatory_enforcement': [
        ('exemplary_compliance', 1.964, 'no enforcement in the evidence, and strong independent signs it goes beyond what the rules '
                                        "require: a regulator's recognition or partnership award, a regulator's top inspection grade (a "
                                        "CQC or Ofsted Outstanding, a survey with no deficiencies), a compliance or environmental management "
                                        "certification (ISO 37301, ISO 14001), or an independent ethics ranking (Ethisphere's World's Most "
                                        'Ethical Companies); not its own claims')],
    'public_controversies': [
        ('praised_for_the_vulnerable', 1.734, 'no controversy in the evidence, and national news coverage praising it for serving the most '
                                              'vulnerable or underserved communities, preventing deep harm, or widely employing vulnerable people'),
        ('very_positive', 1.490, 'no controversy in the evidence, and two or more national general-news outlets praising how it treats '
                                 'its staff, customers or community'),
        ('positive', 1.245, "no controversy in the evidence, and press coverage praising how it treats its staff, customers or community "
                            "(a news outlet's report or a press award; not its own press releases)")],
    'ownership_changes': [
        ('family_or_generational', 6.162, 'the same owners, and family-owned: owned or controlled by its founding family, or run by the '
                                          'same family for generations (not owned by private equity)')],
    # 8.31.0, the owner's asks: "Workforce Steadiness platinum: Documented signals of strong attempts to retain staff through
    # exceptional treatement & support"; "Data & Privacy: Gold: signals of strong data protection practices found in search.
    # Platinum: signals of exception data protection practices in search"; "Leadership: Gold: signs of highly dedicated &
    # skilled leadership found in search".
    'layoffs': [
        ('exceptional_retention', 1.469, 'no layoffs in the evidence, and documented efforts to keep its staff through exceptional '
                                         'treatment and support: a stated no-layoff or job-security policy, named retention '
                                         'programmes, staff turnover under 10% a year (under 15% in care, retail or hospitality), or '
                                         'retention awards from an outside source')],
    'data_breaches': [
        ('exceptional_protection', 1.778, 'no breach in the evidence, and exceptional data protection by independent measure: '
                                          'independent security and privacy certifications or audits (ISO 27001 and 27701, SOC 2 '
                                          'Type II) together with outside recognition of its privacy practices, or a privacy record '
                                          'praised by regulators or independent reviewers (not its own claims)'),
        ('strong_protection', 1.389, 'no breach in the evidence, and strong data protection shown by an outside source: an '
                                     'independent security or privacy certification or audit (ISO 27001, SOC 2 Type II, HITRUST, Cyber '
                                     'Essentials Plus) or recognition of its privacy practices (not its own claims)')],
    'leadership': [
        ('exceptional', 1.154, 'stable, and highly dedicated and skilled leadership shown by an outside source: leaders '
                               'recognised for their record (awards, independent profiles), a long tenure with a strong '
                               "record, or very high employee approval of the chief executive (90% or more on a review site "
                               'with many reviews); not its own claims')],
    # 8.33.0, the owner's asks (Titanium ranks; Platinum for Openness; Gold and Platinum for Safety; Platinum and Titanium for the
    # Environmental & Social Footprint; Titanium for Depth of Need and Safety of Those Served).
    'financial_health': [
        ('exceptional_strength', 1.098, 'exceptional financial strength by independent measure: a top credit rating (AAA or AA), or years of '
                                        'strong profits or surpluses with large reserves and no debt trouble, shown by filings or an outside source')],
    'transparency': [
        ('self_auditing', 1.307, 'named leadership and published reports, and it audits itself in public: it publishes its own audits '
                                 '(impact, pay equity, safety or supply chain) and has independent third parties audit it, with their '
                                 'reports or verifications published')],
    'physical_safety': [
        ('exceptional_safety', 1.311, 'no safety findings, and exceptional, independently recognised safety: a model-workplace programme '
                                      "(OSHA's VPP Star), industry-leading injury rates or major safety awards (not its own claims)"),
        ('strong_safety', 1.156, 'no safety findings, and safety above and beyond the norm shown by an outside source: a recognised safety '
                                 'certification (ISO 45001) or safety awards')],
    'depth_of_need': [
        ('desperate', 1.070, 'a desperate need among the most desperately vulnerable: people facing death, starvation, homelessness, '
                             'violence or abuse with no other help (refugees in crisis, the dying, children at risk)')],
    'harm': [
        ('exceptional_footprint', 1.173, 'no harm from its core business, and exceptional, independently recognised efforts beyond it for a '
                                         'positive environmental or social footprint (verified net-zero or regenerative operations, B Corp with a '
                                         'top score, major independent awards); not its own claims'),
        ('positive_footprint', 1.115, 'no harm from its core business, and solid outside signs that it goes above and beyond for a positive '
                                      'environmental or social footprint (an independent certification such as B Corp, verified emission cuts, '
                                      'recognised community programmes); not its own claims')],
    'harm_to_people_served': [
        ('exceptional_care', 1.5, "exceptional efforts to keep the people it serves safe, recognised by an outside source: top safety ratings or "
                                  'awards (a Leapfrog A or Top Hospital, a regulator\'s highest rating), with no one reported hurt')],
    # "Career Growth platinum. Documented signals of deep investment into employees including deep tuition / training
    # support, management training, and certification" (8.31.0): named programmes are facts its own pages may state.
    'career_growth': [
        ('exceptional_investment', 1.75, 'documented deep investment in its people: substantial tuition support (in full, or a '
                                         'large stated amount), management or leadership training programmes, and paid '
                                         'certifications, named with specifics on its own pages or by outside sources; general '
                                         "mentions of training or growth aren't enough; it stands whatever the career rating")],
    # Quality of life's Pace & Hours (8.30.0, the owner's ask: "Pace & Hours: platinum (4 hour work week or under 40 hours
    # flexibility)"): a working-hours fact, so it stands whatever the work-life rating (REVIEW_BANDS, UNRATED_CAPS) and its own
    # pages may state it (claim_check's judgement rule, OWN_FACT_LEVELS).
    'work_life_balance': [
        ('short_week', 1.407, 'a four-day work week, or a full-time week shorter than the usual one where it works (under 40 hours '
                              'in the US; 35-37.5 hours is the usual week in much of Europe), as a policy for most staff, or the '
                              'choice to work fewer hours keeping its benefits; a stated policy (its own pages may state it) or '
                              "several reviews; it stands whatever the work-life rating. Long-shift patterns (three 12-hour shifts) "
                              "aren't one")],
}
# The levels its own pages may state, as facts about it, whatever the judgement rule says of its own description.
OWN_FACT_LEVELS = {('work_life_balance', 'short_week'), ('career_growth', 'exceptional_investment')}
# The levels an employer's own description of itself can't set (claim_check: its site, careers pages or a job ad): they
# need an outside source. A family's ownership is a fact its own site can state.
INDEPENDENT_ONLY = {'product_service_health': {'exceptional_reputation'}, 'worker_protection': {'exemplary_practices'},
                    'regulatory_enforcement': {'exemplary_compliance'}, 'public_controversies': {'positive', 'very_positive'},
                    'data_breaches': {'strong_protection', 'exceptional_protection'}, 'leadership': {'exceptional'},
                    # 8.33.0
                    'financial_health': {'exceptional_strength'}, 'physical_safety': {'strong_safety', 'exceptional_safety'},
                    'harm': {'positive_footprint', 'exceptional_footprint'}, 'harm_to_people_served': {'exceptional_care'}}
# 9.4.1: `strong_reputation` too, as its level text says ("independent awards, rankings or ratings of what it sells"): its own
# pages or press releases had set 82 of 245 stored v11 reputations at strong or above, the fix made most often by hand
# (experiments/2026-10-08_rules_for_hand_fixes.ipynb).
INDEPENDENT_ONLY['product_service_health'] = {'strong_reputation', 'exceptional_reputation', 'world_class_reputation'}
INDEPENDENT_ONLY['public_controversies'] = {'positive', 'very_positive', 'praised_for_the_vulnerable'}


def _v9_overrides():
    """v9 (2026-10-05, the owner's ask): v7 with new top levels in five Org Health questions, so an employer with strong
    positive signals can score above v7's ceiling of 85: Platinum customer reputation, Platinum workplace practices (strong
    preventive practices), Gold and Platinum press coverage (positive, very positive), Gold ownership (family or
    generational) and Platinum regulatory history (above-and-beyond compliance). TOP_TIERS gives each its description and
    goodness; every one cites its evidence."""
    import copy
    v7 = _v7_overrides()
    rubric = copy.deepcopy(v7['RUBRIC'])
    for score in ('audit', 'qualityOfLife', 'impact'):
        for i, question in enumerate(rubric[score]):
            tiers = TOP_TIERS.get(question['key'])
            if tiers:
                levels = [L(name, goodness, description, cite=True) for name, goodness, description in tiers] + list(question['levels'])
                rubric[score][i] = q(question['key'], question['ask'], levels, unknown=question['unknown'], kind=question['kind'],
                                     fallback=question['fallback'])
    # Pace & Hours' Platinum is a working-hours fact: the work-life sub-rating's band doesn't move it (8.30.0).
    facts = {'work_life_balance': ['short_week'], 'career_growth': ['exceptional_investment']}
    bands = [(key, ratings, cuts, below + facts.get(key, []), above) for key, ratings, cuts, below, above in v7['REVIEW_BANDS']]
    # Area of Impact (8.29.0, the owner's call, 2026-10-05): "Any defense contracting, anything to do with crypto, gambling,
    # (even if tangental) disqualifies them from any points from 'Area of Impact'. Basically, if the company gets it's money
    # from hurting people in any way, it's disqualifed". `harmful_ties` sits at the Baseline beside `harmful_industry`, with
    # none of harmful_industry's other effects (HARMFUL_INDUSTRY: severe harm and no mission), and no Impact floor (FLOORS
    # need an ordinary or mission area). It replaces the 2026-10-02 call that a defence supplier making no weapons is ordinary.
    for i, question in enumerate(rubric['impact']):
        if question['key'] == 'impact_area':
            levels = []
            for name, goodness, description, cite in question['levels']:
                if name == 'ordinary_commercial':
                    description = AREA_ORDINARY
                elif name == 'harmful_industry':
                    description = AREA_HARMFUL_INDUSTRY
                levels.append(L(name, goodness, description, cite))
                if name == 'harmful_industry':
                    levels.append(L('harmful_ties', None, AREA_HARMFUL_TIES, cite=True))
            rubric['impact'][i] = q(question['key'], question['ask'], levels, unknown=question['unknown'], kind=question['kind'],
                                    fallback=question['fallback'])
    design = copy.deepcopy(v7['DESIGN'])
    area_points = design['category_points'][('impact', 'impact_area')]
    area_points['harmful_ties'] = area_points['harmful_industry']
    # A matter alleging deaths or abuse (8.32.0, the owner's call: "yes, this should additionally disqualfiy and drop the
    # employer from the site"): the Seriousness meter's `grave` weighs 1.5x in the legal answers and their red flags
    # (GRAVITY factors), lifts the legal severity to at least serious (IMPLIED_LEVELS, keeping its citation), and hides the
    # employer on the live site (RedFlagHiding.ts).
    for i, question in enumerate(rubric['audit']):
        if question['key'] == 'legal_severity':
            levels = [L(name, goodness, description + ('; or any matter alleging deaths or abuse, whatever its kind' if name == 'serious' else ''), cite)
                      for name, goodness, description, cite in question['levels']]
            rubric['audit'][i] = q(question['key'], question['ask'], levels, unknown=question['unknown'], kind=question['kind'],
                                   fallback=question['fallback'])
    gravity = {**v7['GRAVITY'], 'factors': {**v7['GRAVITY']['factors'], 'grave': GRAVE_FACTOR},
               'flag_words': {**v7['GRAVITY']['flag_words'], 'grave': 'a matter of the gravest kind'}}   # the tray names findings only vaguely
    implied = list(v7['IMPLIED_LEVELS']) + [{'score': 'audit', 'when': ['allegation_gravity', ['grave']], 'key': 'legal_severity',
                                            'from': ['minor', 'moderate'], 'to': 'serious', 'keep_source': True}]
    # 8.33.0 (the owner's wording): precautionary recalls "or other outstanding efforts to increase safety of customers".
    for question in rubric['impact']:
        if question['key'] == 'harm_to_people_served':
            question['levels'] = [(name, goodness, description + ', or other outstanding efforts to make the people it serves safer'
                                   if name == 'precautionary' else description, cite) for name, goodness, description, cite in question['levels']]
    # The new top levels count wherever the level below them does: the Impact floor's "no notable harm" and the implied harm.
    above = {'none': ['positive_footprint', 'exceptional_footprint'], 'precautionary': ['exceptional_care'],
             'low_risk': ['strong_safety', 'exceptional_safety']}
    widen = lambda levels: list(levels) + [new for level in levels for new in above.get(level, []) if new not in levels]
    floors = [(score, {key: widen(levels) for key, levels in condition.items()}, floor) for score, condition, floor in v7['FLOORS']]
    implied = [{**rule, 'from': widen(rule['from'])} for rule in implied]
    military = 'Give very low impact score to companies that engage with anything related to military or weapons.'
    replacements = [(old, AREA_TEMPLATE_LINE if old == military else new) for old, new in v7['LEAN_REPLACEMENTS']]
    assert any(old == military for old, _ in replacements)
    return {**v7, 'RUBRIC': rubric, 'DESIGN': design, 'LEAN_REPLACEMENTS': replacements, 'REVIEW_BANDS': bands, 'READS': v7['READS'] + ['v7'],
            'SCORE_RANGE': (10.0, 100.0), 'GRAVITY': gravity, 'IMPLIED_LEVELS': implied, 'FLOORS': floors}



def _v9b_overrides():
    """v9 as the main call asks it once the top tiers are asked apart (python/top_tiers.py; the owner's go-ahead,
    2026-10-05: "let's try this!"): the same questions without their TOP_TIERS levels. Scored with v9: an answer from the
    main call never holds a tier, and top_tiers.merge puts the tier call's on top."""
    import copy
    v9 = _v9_overrides()
    rubric = copy.deepcopy(v9['RUBRIC'])
    for score in rubric:
        for i, question in enumerate(rubric[score]):
            tiers = {name for name, *_ in TOP_TIERS.get(question['key'], [])}
            if tiers:
                rubric[score][i] = q(question['key'], question['ask'], [level for level in question['levels'] if level[0] not in tiers],
                                     unknown=question['unknown'], kind=question['kind'], fallback=question['fallback'])
    return {**v9, 'RUBRIC': rubric}

def _v9bt_overrides():
    """v9b (the main call) with MEDAL_THRESHOLDS as its levels' definitions: the candidate for putting the explicit
    thresholds into the live prompt (experiments/2026-10-06_thresholds_prompt_benchmark.ipynb). Scored as v9b is."""
    v9b = _v9b_overrides()
    return {**v9b, 'RUBRIC': with_thresholds(v9b['RUBRIC'])}


GRAVE_FACTOR = 1.5   # how much more a matter alleging deaths or abuse weighs (8.32.0)


# The Area of Impact levels' prompt wording from 8.29.0 (the owner's rule above).
AREA_HARMFUL_INDUSTRY = ('its core business is making weapons or weapon parts, predatory lending, fossil extraction, gambling, crypto '
                         'or surveillance')
AREA_HARMFUL_TIES = ('its core business is none of those, but any part of it, however small, earns money from military, defence '
                     'or police force: weapons or their parts, parts or equipment for military vehicles, aircraft, ships or '
                     'satellites, military training, intelligence, surveillance or mission systems, maintaining military '
                     'equipment, or being mainly a defence contractor; or from crypto or gambling (as a supplier too); or '
                     'otherwise from hurting people. A drone maker selling 10% of its drones to the military or police is one, '
                     'however much of the rest saves lives. Ordinary, non-violent goods or services the military buys like any '
                     'customer (medical supplies, clothing, food, moving, general software or IT, facilities) count only when '
                     "they are over 10% of its revenue; a university's or hospital's military research grants count only when "
                     'they are over 30% of its grants or the research improves weapons')
AREA_ORDINARY = 'an ordinary business with no social mission, and no ties to defence, the military or police, crypto or gambling'
AREA_TEMPLATE_LINE = ('Give very low impact score to companies that make weapons or weapon parts (`harmful_industry`). Other '
                      'defence work (parts or equipment for military vehicles, aircraft, ships or satellites, military training, '
                      'intelligence or mission systems, maintaining military equipment, being mainly a defence contractor), or any '
                      'tie to crypto or gambling, however small a share, makes its area of impact `harmful_ties`; ordinary, '
                      'non-violent goods or services sold to the military count only over 10% of revenue, and military research '
                      "grants only over 30% of a university's or hospital's grants or for weapons research. Judge the rest of its "
                      "record as any other company's.")


_VERSIONS = {}


# v10's new Impact questions (the owner's ask, 2026-10-05: "two new scoring categories under impact: harm reduced (via
# violence prevention, social justice, environmental harm reduction etc); customers empowered (via education, resources,
# self defense, certifications, etc)"). Positive only: nothing found is the Baseline, worth 0; the levels above it earn
# their points by hand (DESIGN per_unit NEW_IMPACT_POINTS x goodness): Platinum +4, Gold +2.5, Silver +1. Gold and Platinum
# need an outside source (INDEPENDENT_ONLY): the employer's own account of its good works is where impact-washing lives.
# Explicit metric thresholds for the medals (the owner's ask, 2026-10-06: "make sure medals have explicit metric thresholds
# (100 lives saved, 1000 customers, multiple states / counties, etc)"): v10's level definitions in the prompt, and the
# medals' detail line on the site (export_scorecard.labels), so what grades an answer is what the medal says. Pay and pay
# transparency are measured by code (pay_level.LEVELS, own_data.transparency_level): their lines state those bounds.
MEDAL_THRESHOLDS = {
    'scale_of_reach': {
        'small': 'Under 100 people, or one site.',
        'local': '100 to 999 people, or one town, city or county.',
        'large': '1,000 to 99,999 people, or several counties or one state or province.',
        'very_large': '100,000 people or more, or several states or countries.'},
    'life_changing': {
        'slight': 'A small or passing benefit: convenience or everyday products.',
        'moderate': 'A modest, lasting difference for 100 or more people a year.',
        'substantial': 'A major, lasting improvement in health, education, work or finances for 1,000 or more people a year.',
        'transformative': 'Lives saved or restored: 100 or more people a year whose lives are saved, who leave homelessness, or who '
                          'regain their health or independence.'},
    'systemic_change': {
        'modest': 'A measured improvement in one system or place: one institution, town or county.',
        'significant': 'A measured improvement across several counties, a state or a sector: 1,000 or more installations, or a '
                       'practice adopted by 10 or more organisations.',
        'transformative': 'Lasting change across several states or countries: a standard or treatment adopted nationally, or 1 GW '
                          'or more of renewable capacity.'},
    'potential_payoff': {
        'negligible': 'No gains beyond its own customers.',
        'modest': 'Local or incremental gains: one town, county or group of customers.',
        'significant': 'Gains across a sector or a state.',
        'transformative': 'National or global gains for public health, the environment or economic mobility.'},
    'quantified_impact': {
        'claims_only': 'Impact statements without numbers.',
        'publishes_metrics': 'Its own reports give at least one impact number (people served, emissions cut).',
        'independently_evaluated': 'An outside evaluation, audit, regulator or press report gives at least one impact number.'},
    'harm_reduced': {
        'some': 'A programme, product or service that reduces harm, without results at the scale of the levels above (1,000 or '
                'more people a year, or several counties) reported.',
        'significant': 'An established programme, product or service that reduces serious harm, with reported results for 1,000 '
                       'or more people a year or across several counties.',
        'major': 'Reducing serious harm is central to its work, with results an outside source reports at state, national or '
                 'global scale.'},
    'customers_empowered': {
        'some': 'Some free resources, guides or classes for the people it serves.',
        'significant': 'Education, training or certification for 1,000 or more people a year.',
        'transformative': 'Accredited education or a recognised certification for 10,000 or more people a year, with results an '
                          'outside source reports.'},
    'compensation': {
        'below_market': "Its job ads' median pay is under 85% of the market pay for the same occupation, state and seniority.",
        'at_market': '85% to 119% of the market pay for the same occupation, state and seniority.',
        'above_market': '120% to 149% of the market pay for the same occupation, state and seniority.',
        'way_above_market': '150% or more of the market pay for the same occupation, state and seniority.'},
    'compensation_transparency': {
        'some': 'At least one of its job ads on this site posts pay.',
        'ranges_published': 'Half or more of its job ads on this site post pay (at least 3 ads).'},
    # Every other level a judgement word used to define ("exceptional", "generous", "again and again"), in numbers
    # (the owner, 2026-10-06: "for all thresholds... get away from 'exceptional management behavior' toward concrete
    # 'management repeatedly praised across multiple reviews'"). A pattern in reviews is 3 or more separate reviews; a
    # rating is a review site's average (about, as sites differ). Levels not named here keep their definitions.
    'operating_history': {
        'under_2_years': 'Under 2 years since it was founded or began operating.',
        '2_to_5_years': '2 to 4 years since it was founded.',
        '5_to_20_years': '5 to 19 years since it was founded.',
        'over_20_years': '20 years or more since it was founded.'},
    'organisation_size': {
        'micro_under_10': 'Under 10 staff.',
        'small_10_to_99': '10 to 99 staff.',
        'medium_100_to_999': '100 to 999 staff.',
        'large_1000_plus': '1,000 staff or more.'},
    'financial_health': {
        'exceptional_strength': 'A credit rating of AAA or AA, or a profit or surplus in each of its last 3 reported years with '
                                'large reserves and no debt trouble, shown by filings or an outside source.',
        'strong': 'A profit or surplus in its latest reported year, cash reserves of 6 months or more of its costs, or a credit '
                  'rating of A or better (revenue or size alone is stable).',
        'stable': 'No signs of trouble, or only its revenue or size is known.',
        'uncertain': 'A loss in its latest reported year, doubts about its funding, or budget cuts.',
        'distressed': 'Insolvency risk (a going-concern warning, a credit rating of CCC or lower), missed pay or emergency cuts.'},
    'layoffs': {
        'exceptional_retention': 'No layoffs in the evidence, and a stated no-layoff or job-security policy, a named retention '
                                 'programme, staff turnover under 10% a year (under 15% in care, retail or hospitality), or a '
                                 'retention award from an outside source.',
        'small': 'Under 5% of its staff (under 100 people when the share is not known), or a single team.',
        'significant': '5% to 19% of its staff (100 to 999 people when the share is not known).',
        'repeated_or_mass': '20% or more of its staff (1,000 people or more when the share is not known), or 3 or more '
                            'separate rounds.'},
    'leadership': {
        'exceptional': 'Stable leadership with a record an outside source recognises: a leadership award or an independent '
                       'profile of its record, a chief executive 10 or more years in post with a strong record, chief '
                       'executive approval of 90% or more on a review site with 100 or more reviews, or management praised '
                       'in 5 or more separate reviews with no pattern of complaints about it (not its own claims).',
        'steady': 'No change of chief executive or of several top executives in 2 years (one planned succession aside), and no '
                  'public concerns.'},
    'overall_sentiment': {
        'very_positive': 'An overall rating of about 4.2 of 5 or more, or praise in most of 10 or more reviews read.',
        'positive': 'An overall rating of about 3.6 to 4.1.',
        'mixed': 'An overall rating of about 3.0 to 3.5, or praise and complaints in balance.',
        'negative': 'An overall rating of about 2.4 to 2.9.',
        'very_negative': 'An overall rating under 2.4, or strong complaints in most of 10 or more reviews read.'},
    'benefits': {
        'generous': 'Beyond the usual, with 2 or more of: health cover fully or almost fully paid, a retirement match of 5% '
                    'or more or a defined-benefit pension, paid leave 5 or more days above the legal minimum (20 or more '
                    'days in the US), 12 or more weeks of paid parental leave, tuition support; stated on its own pages or '
                    'by an outside source.',
        'standard': 'The usual package where it works: health cover (in the US), a retirement plan and paid leave.',
        'minimal': 'Few or none: no health cover (in the US) or no paid leave beyond the legal minimum, or benefits withheld.'},
    'work_life_balance': {
        'sustainable': 'A work-life rating of about 4.0 or more, or manageable hours in most reviews read.',
        'busy': 'A work-life rating of about 3.0 to 3.9, or demanding at times.',
        'heavy': 'A work-life rating under 3.0, or regular long hours or high caseloads in 3 or more separate reviews.',
        'burnout': 'Burnout or crunch in 3 or more separate reviews, or a work-life rating under 2.5.'},
    'job_freedom': {
        'very_high': 'Self-set hours and self-directed work for most staff: a stated policy (results-only work, hours staff '
                     'choose), or praised in 3 or more separate reviews.',
        'high': 'Flexible hours or remote or hybrid work as a stated policy, or trust over how the work is done praised in 3 '
                'or more separate reviews.',
        'some': 'The ordinary say over the work and the hours.',
        'low': 'Micromanaged or scripted work, or rigid or unpredictable schedules (shifts set at short notice), in 3 or more '
               'separate reviews.'},
    'career_growth': {
        # The owner's decision (2026-10-07): a capped reimbursement counts from $10,000 a year; $5,250 (the US tax-free
        # limit) isn't enough. completeness.overstated_tuition holds the line in code.
        'exceptional_investment': 'Tuition support of $10,000 or more a year (capped or not), or full tuition, or a named '
                                  'leadership programme with paid certifications, stated with specifics on its own pages or by '
                                  'an outside source.',
        'very_strong': 'A named training programme of training, mentoring and paid development open to all staff, praised in '
                       '3 or more separate reviews or by an outside source (a training award, a Top Employer certification).',
        'strong': 'A career rating of about 4.0 or more, or training and promotion from within praised in 3 or more separate '
                  'reviews or by an outside source.',
        'some': 'A career rating of about 3.0 to 3.9, or the ordinary training and promotion.',
        'limited': 'A career rating under 3.0, or dead-end work or promotion only from outside in 3 or more separate reviews.'},
    'treatment': {
        'very_respectful': 'Ratings of about 4.2 or more, or praised as fair, supportive and respectful in 5 or more separate '
                           'reviews with no pattern of complaints.',
        'respectful': 'Ratings of about 3.6 to 4.1, or respectful and supportive in most reviews read.',
        'mixed': 'Ratings of about 3.0 to 3.5, or praise and complaints in balance.',
        'poor': 'Ratings under 3.0, or favouritism, poor communication, micromanagement or cliques in 3 or more separate reviews.',
        'hostile': 'Bullying, intimidation, retaliation or a blame culture in 3 or more separate reviews or 2 or more '
                   'independent sources.',
        'harassment_or_discrimination': "Harassment or discrimination as a pattern: in 3 or more separate reviews, 2 or more "
                                        "lawsuits, charges or regulator findings, or at 2 or more of its sites (one lawsuit "
                                        "isn't a pattern)."},
    'physical_safety': {
        'exceptional_safety': "No safety findings, and independently recognised safety: OSHA's VPP Star (or a national "
                              "equivalent), an injury rate under half its industry's average from an outside source, or a "
                              "major national safety award (not its own claims)."},
    'interview_experience': {
        'exceptional': 'About 85% or more of candidates positive, or respectful, quick and clear with useful feedback in most '
                       'of 10 or more interview reviews.',
        'positive': 'About 70% to 84% of candidates positive, or respectful, clear and timely in most interview reviews.',
        'mixed': 'About 55% to 69% positive, or praise and complaints in balance.',
        'poor': 'Under 55% positive, or disrespect, ghosting, or excessive rounds or unpaid work in 3 or more separate reviews.'},
    'mission_centrality': {
        'core_mission': 'The impact is the point: over half of its revenue, budget or staff goes to it (most charities and '
                        'social enterprises).',
        'major_part': 'A large, funded part: 10% to 50% of its revenue, budget or staff, or a division of its own.',
        'side_program': 'Under 10% of its revenue, budget or staff: CSR, donations, a foundation or a side programme.',
        'incidental': 'A by-product of ordinary business, with no budget of its own.'},
    'immediacy': {
        'delivering_now': 'People or places are helped today: a service running for a year or more, or results reported.',
        'early_results': 'Pilots or first results: running under a year, or results from a pilot or trial only.',
        'future_hypothetical': 'Nothing delivered yet: it depends on future research, approval, products or growth.'},
    'impact_legacy': {
        'under_3_years': 'Its impact work began under 3 years ago.',
        '3_to_10_years': 'Its impact work began 3 to 10 years ago.',
        'over_10_years': 'Its impact work began over 10 years ago.'},
    'impact_washing': {
        'none': 'Its impact claims match the evidence, or it makes none.',
        'mild': "1 or 2 claims the evidence doesn't back (marketing gloss), none contradicted.",
        'significant': "3 or more claims beyond the evidence, or a headline claim (its mission or main impact number) the "
                       "evidence doesn't back.",
        'deceptive': 'Claims the evidence contradicts, or a regulator, court or advertising authority finding its claims '
                     'misleading.'},
    'legal_pattern': {'none': 'No legal matters in the evidence.'},
    'hiring_model': {'normal': 'Paid employment or ordinary contract work, paid from the first day with no fee to start.'},
    'worker_protection': {
        'exemplary_practices': "No findings about how it treats its workers in the evidence, and independent signs of strong "
                               "preventive practices: OSHA's VPP Star or SHARP, an ISO 45001 certification, a Magnet or Pathway to "
                               "Excellence designation, Investors in People Gold or Platinum, Living Wage accreditation, or "
                               "safety or fair-labour awards from an outside body (not its own claims)."},
    'depth_of_need': {
        'desperate': 'The most urgent need: people in a life-threatening situation with no other help (refugees in crisis, '
                     'the dying, children at risk, people facing starvation or homelessness).',
        'critical': 'Life-saving care, crisis support, child safety, severe poverty or disability.',
        'high': 'Underserved or vulnerable groups: people on low incomes, in rural areas, older or disabled people, minorities.',
        'moderate': 'The general public.',
        'low': 'Already well-served or affluent customers.'},
    'innovation': {
        'breakthrough': 'A new approach with results: a patent, a peer-reviewed study, a regulator approval or an outside '
                        'award for it, and results reported.',
        'improved': 'A better version of an existing approach, with a measured gain (cheaper, faster, wider reach) or an '
                    'outside award.',
        'established': 'A proven approach others use.'},
}


def as_definition(text):
    """A threshold in the rubric's style: "Under 10 staff." -> "under 10 staff" (an acronym keeps its capitals)."""
    text = text.strip().rstrip('.')
    return text[:1].lower() + text[1:] if text[1:2].islower() or text[1:2] == ' ' else text


def with_thresholds(rubric):
    """The rubric with MEDAL_THRESHOLDS as its levels' definitions (v10)."""
    for questions in rubric.values():
        for question in questions:
            bounds = MEDAL_THRESHOLDS.get(question['key'])
            if bounds:
                question['levels'] = [L(name, goodness, as_definition(bounds[name]) if name in bounds else description, cite)
                                      for name, goodness, description, cite in question['levels']]
    return rubric


NEW_IMPACT_POINTS = 4
NEW_IMPACT = [
    ('harm_reduced', "How much its work reduces harm to people or the planet beyond its own operations: violence and abuse "
                     "prevention, injustice, accidents and injuries, pollution and emissions. Not harm it avoids causing itself "
                     "(that is `harm`).", [
        ('major', 1.0, 'reducing serious harm is central to its work, with results an outside source reports: an evaluated '
                       'violence-prevention or justice programme, pollution or emissions cut at scale'),
        ('significant', 0.625, 'an established programme, product or service that reduces serious harm, with reported results'),
        ('some', 0.25, 'a smaller programme, product or service that reduces harm')]),
    ('customers_empowered', "How much it leaves the people it serves (customers, students, clients, patients) more capable and "
                            "independent, beyond the sale itself: education, training and certifications, tools and resources, "
                            "safety or self-defence skills.", [
        ('transformative', 1.0, "building people's skills, knowledge or independence is what it offers, with recognised results "
                                'an outside source reports: accredited education, a certification people use to find work, '
                                'evaluated training'),
        ('significant', 0.625, 'substantial education, training, certification or free resources for the people it serves'),
        ('some', 0.25, 'some free resources, guides or classes for the people it serves')]),
]


def _v10_overrides():
    """v10 (candidate, 2026-10-05, the owner's ask): v9 with two new Impact questions, harm reduced and customers
    empowered (NEW_IMPACT). A new question set: prompt 9.0."""
    import copy
    v9 = _v9_overrides()
    rubric = copy.deepcopy(v9['RUBRIC'])
    design = copy.deepcopy(v9['DESIGN'])
    for key, ask, levels in NEW_IMPACT:
        rubric['impact'].append(q(key, ask, [L(name, goodness, text, cite=True) for name, goodness, text in levels]
                                  + [L('none_found', 0.0, 'nothing in the evidence')], unknown=False))
        design['per_unit'][('impact', key)] = NEW_IMPACT_POINTS
    rubric = with_thresholds(rubric)
    reference = {**v9['REFERENCE'], **{key: 'none_found' for key, _, _ in NEW_IMPACT}}
    independent = {**INDEPENDENT_ONLY, **{key: {levels[0][0], levels[1][0]} for key, _, levels in NEW_IMPACT}}
    agency = {**v9['AGENCY'], **{key: 'none_found' for key, _, _ in NEW_IMPACT}}
    # The owner's re-balance (2026-10-06). 8.43.0 lifted each score's median over the 1,633 published scorecards (53.0, 50.0,
    # 62.1) to 65 (experiments/2026-10-06_score_floor_rebalance.ipynb). 8.46.0 (experiments/2026-10-06_rebalance_quantiles.ipynb;
    # the owner: "impact is consistently higher... org health is consistently lower"): knots at the 10th-97th percentiles of
    # the employers with no red flag, each sent to the three scores' average there, so one rank shows one number in every
    # score (raw values; Impact's tied ordinary-business mass at its percentiles' average, a whole number: 65).
    rebalance = {'audit': [[0, 0.0], [50.31, 61.86], [58.52, 64.95], [62.82, 68.02], [67.12, 75.39], [72.82, 85.05], [77.61, 89.61], [100, 100.0]],
                 'qualityOfLife': [[0, 0.0], [56.18, 61.86], [57.98, 64.95], [63.95, 68.02], [70.7, 75.39], [77.44, 85.05], [86.39, 89.61], [100, 100.0]],
                 'impact': [[0, 0.0], [50.0, 65.0], [68.11, 75.39], [94.57, 85.05], [97.2, 89.61], [100, 100.0]]}
    return {**v9, 'RUBRIC': rubric, 'DESIGN': design, 'REFERENCE': reference, 'INDEPENDENT_ONLY': independent, 'AGENCY': agency,
            'READS': v9['READS'] + ['v9'], 'REBALANCE': rebalance}


# v11's main call (scorecard_v11.py): the live prompt's Impact Focus, which asked for a stingy holistic score, becomes the
# owner's rule for measured outcomes.
V11_IMPACT_FOCUS = """## Impact Focus
Impact is scored for measured outcomes: another call gives its medals from counted evidence. Here, answer only the Impact
questions in the scorecard: the safety of the people it serves, its environmental record, and whether its business is harmful.

In `impact.impactSummary`, describe what it measurably does for people and the planet: who it serves and how many, outcome
figures, outside ratings, evaluations and accreditations, and concrete programmes, products or decisions it reports. Never
repeat its goals, pledges, values or slogans. Name any harm the evidence shows (to the people it serves, to the environment, or
a harmful business). If the evidence measures nothing it does, say so plainly.
"""


def _v11m_overrides():
    """v11's main call (candidate, 2026-10-07, the owner's redesign; scorecard_v11.py): v9bt with Impact's medal categories
    asked apart (impact_call.py) and the removed questions gone. Org Health's Openness becomes Governance (its main-call
    levels; the tier call asks Exemplary and Certified). Impact asks Safety's lower levels as v9bt does (the owner: "keep the
    gold & below"; precautionary recalls moved to Safety's Platinum in the impact call), the environment's lower levels, and
    whether its business is harmful. Posting and pay model stay asked (a cited scam or pay to work hides), unscored."""
    import copy
    import scorecard_v11 as v11
    v9bt = _v9bt_overrides()
    rubric = copy.deepcopy(v9bt['RUBRIC'])
    key, _, ask, levels = v11.GOVERNANCE
    governance = q(key, ask, [L(name, goodness, as_definition(text)) for name, goodness, _, text in levels if name not in v11.GOVERNANCE_TIERS])
    rubric['audit'] = [governance if question['key'] == 'transparency' else question for question in rubric['audit']]
    safety = next(question for question in rubric['impact'] if question['key'] == 'harm_to_people_served')
    safety['levels'] = [level for level in safety['levels'] if level[0] != 'precautionary']
    for before, after in (('nor the harm its industry does (that is `harm`)', 'nor the harm its business does (that is `environment` or `harmful_business`)'),
                          ('one issued before anyone was reported hurt is `precautionary`', 'one issued before anyone was reported hurt is `none_found`')):
        assert before in safety['ask'], before
        safety['ask'] = safety['ask'].replace(before, after)
    key, _, ask, levels = v11.ENVIRONMENT
    environment = q(key, ask + ' The ordinary footprint of any business is not a finding.',
                    [L(name, round(1 + points / 20, 2), as_definition(text), cite=name != v11.NONE_FOUND)
                     for name, points, _, text in levels if name not in v11.UPPER[key]], unknown=False, fallback=v11.NONE_FOUND)
    key, levels = v11.HARMFUL_BUSINESS
    # 2026-10-07 benchmark: asked on its own, the question found ties v10's Area of Impact never did in a 1980s contract of a
    # sold subsidiary (Emerson) and a weapons maker among a software firm's customers (Chainguard).
    harmful = q(key, 'Whether its business is harmful. A staffing or recruitment agency, a job board or a hiring platform is judged '
                     'by its own business, not its clients\'. It must earn this money now, from its own work: a contract that ended, '
                     'or a business it has sold, is not one; nor is a defence company among the customers of general software or '
                     'services it sells like any customer (the 10% rule below).',
                [L(name, {'core': 0.0, 'ties': 0.25, 'none': 1.0}[name], text, cite=name != 'none') for name, text in levels],
                unknown=False, kind='category', fallback='none')
    # 9.14.0 (the owner, 2026-10-09: the employer categories in the main call, no second pass): what kind of organisation it is.
    org_type = q(v11.ORG_TYPE_KEY, v11.ORG_TYPE_ASK, [L(name, 0.5, definition, cite=name != 'other') for name, definition in v11.ORG_TYPES],
                 unknown=False, kind='category', fallback='other')
    rubric['impact'] = [safety, environment, harmful, org_type]
    # 9.14.0: how it is owned (Org Health's Ownership medal).
    rubric['audit'] = rubric['audit'] + [q(v11.OWNERSHIP_KEY, v11.OWNERSHIP_ASK, [L(name, 0.5, definition, cite=name != 'unknown') for name, definition in v11.OWNERSHIPS],
                                           unknown=False, kind='category', fallback='unknown')]
    military = AREA_TEMPLATE_LINE
    replacements = [(old, new) for old, new in v9bt['LEAN_REPLACEMENTS'] if new != military] + [
        ("Remember, don't give high impact score unless the company is truly mission centric! Keep scores closer to 50% impact "
         'unless the company is really focused on directly solving a very important problem.', None)]
    return {**v9bt, 'RUBRIC': rubric, 'LEAN_REPLACEMENTS': replacements, 'IMPACT_FOCUS': V11_IMPACT_FOCUS}


def version(name):
    """The scorecard module for a version: 'v2' is this one; 'v3' has mission_first; 'v4' more audit and quality-of-life
    questions; 'v5' ordinary answers worth 0 and designed points; 'v6' the hand-scored benchmark's changes; 'v7' exact
    boundaries and folded quality-of-life questions; 'v9' v7 with Org Health's new top tiers (see the _overrides functions)."""
    import importlib.util
    import sys
    if name == 'v2':
        return sys.modules[__name__]
    if name not in _VERSIONS:
        overrides = {'v3': _v3_overrides, 'v4': _v4_overrides, 'v5': _v5_overrides, 'v6': _v6_overrides, 'v7': _v7_overrides,
                     'v8': _v8_overrides, 'v8r': lambda: _v8_overrides('raise'), 'v9': _v9_overrides, 'v9b': _v9b_overrides, 'v9bt': _v9bt_overrides,
                     'v10': _v10_overrides, 'v11m': _v11m_overrides}[name]()
        spec = importlib.util.spec_from_file_location(f'scorecard_{name}', __file__)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for key, value in overrides.items():
            setattr(module, key, value)
        module.VERSION = name
        _VERSIONS[name] = module
    return _VERSIONS[name]
