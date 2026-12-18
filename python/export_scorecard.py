"""Exports the employer scorecard for the server's prompt 8.0: the prompt, its JSON-mode schema, and the scorecard
itself (questions, citation rules, penalties, limits and the fitted points) that server/src/searching/scorecard/
CompanyScorecard.ts scores answers with. Python stays the one definition; the server reads these files.

    python3 python/export_scorecard.py [--out server/prompts/company_ai_v8] [--fixture server/src/searching/scorecard/v8_parity.json]

The points are fitted on the practice answers in search_first_results/ (search-first evidence read by Flash-Lite, see
python/experiments/2026-09-30_practice_answers_from_search.ipynb and 2026-09-30_scoring_fixes.ipynb). The fixture holds
golden answers with the scores Python gives them, so the server's port is tested against this code.
"""
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
import argparse
import copy
import datetime
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lazy_import  # noqa: E402

np = lazy_import.module('numpy')   # imported on first use: see lazy_import.py

import build_golden_dataset  # noqa: E402
import rubric_eval  # noqa: E402
import scorecard  # noqa: E402
import live_site  # noqa: E402
import search_first  # noqa: E402

PROMPT_VERSION = '8.0'
# v9 (Org Health's top tiers, the owner's ask) with v10's two Impact questions, asked in the tier call (8.37.0).
SCORECARD_VERSION = 'v10'
# The main call's prompt and schema: v9 without its top tiers, which python/top_tiers.py asks in a call of its own (8.35.0),
# with the explicit medal thresholds as its levels' definitions (v9bt, 8.47.0: experiments/2026-10-06_thresholds_prompt_benchmark).
MAIN_PROMPT_VERSION = 'v9bt'
SUMMARY_STYLE = 'long'
PRACTICE_RUN = 'train-v4s2-lite35'
GOLDEN_RUN = 'sc4s2-lite35'
MODEL = 'gemini-3.8-flash'   # since 2026-10-02 (the user's call, after experiments/2026-10-02_main_model_test.ipynb)


def question_json(question):
    return {'key': question['key'], 'kind': question['kind'], 'unknown': question['unknown'], 'fallback': question['fallback'],
            'levels': [{'name': name, 'goodness': goodness, 'cite': cite} for name, goodness, _, cite in question['levels']]}


# The fair quality-of-life fit (experiments/2026-09-30_fair_qol.ipynb, "V5"): no points for work arrangement (on-site
# work cost ~9 points against hybrid, against trades, care and retail) or review volume (no reviews scored ~20 points
# above 100+), only tags about working conditions (being a nonprofit or carbon neutral says nothing about working
# there), and rare yes/no features shrunk.
QOL_HALO_TAGS = ['b_corp', 'women_owned', 'minority_owned', 'veteran_owned', 'indigenous_owned', 'nonprofit', 'public_benefit_corp',
                 'carbon_neutral', 'one_percent_for_the_planet', 'fair_trade']
FIT_OPTIONS = {'qualityOfLife': {'exclude': ['remote_work=*', 'review_volume=*', *[f'tag:{tag}' for tag in QOL_HALO_TAGS]], 'shrink_below': 0.05}}


def humanize(key):
    return key.replace('_', ' ').replace(' pct', ' %').strip().capitalize()


# Medals (the user's call, 2026-10-01): each answer's medal follows from its rank in the scoring (Baseline, Bronze,
# Silver, Gold, Platinum: CompanyScorecard.ts), and its name below is the medal's descriptor, which states only what that
# level guarantees: something the research didn't find, or a strength it did. No adjective that isn't guaranteed.
# The scorecard's words in the UI (the tray), as levels in a game (the user's call, 2026-10-01): every question has a
# neutral name; its lowest answer is the Baseline (+0) and each answer above it is a level up, named for what the
# research did NOT find, or for a strength it did. Nothing is ever named as a finding against the employer: a level
# states only what its answer guarantees ("No matter within the last 2 years" is the level whose worst matter is 2-5
# years old). Display only: the prompt, the levels and the scoring are unchanged. Every level names what the research
# found (the user's call, 2026-10-02: "No legal matters noted in web search"; reworded 2026-10-05, the owner's call: "No
# legal matters found in web search", dated "as of" the research's day when the tray is served,
# server/src/searching/scorecard/Citations.ts), never a verdict of our own.
# {question: {'label', 'ask' (its description in the tray), 'levels': {level: (name, description)}}}.
BASELINE = ('Baseline', 'The starting level: each level above it adds points.')
DISPLAY = {
    # ── Org Health ────────────────────────────────────────────────────────────────────────────────
    'identity': {'label': 'Public Presence', 'ask': 'How clearly the organization can be identified in public sources.', 'levels': {
        'doubtful': BASELINE,
        'thin': ('Public presence found in web search', 'Mentions in public sources.'),
        'consistent': ('Signals of a consistent public presence found in web search', 'A consistent presence across its website, directories and news.'),
        'verified': ('Signals of verification by official records or independent sources found in web search', 'An official registry, regulator or government record confirms it.')}},
    'operating_history': {'label': 'Years in Operation', 'ask': 'How long it has been operating.', 'levels': {
        'under_2_years': ('Baseline', 'Under 2 years in operation.'),
        '2_to_5_years': ('Signals of 2+ years in operation found in web search', ''), '5_to_20_years': ('Signals of 5+ years in operation found in web search', ''),
        'over_20_years': ('Signals of 20+ years in operation found in web search', '')}},
    'organisation_size': {'label': 'Size', 'ask': 'Headcount (for context: size earns no points).', 'levels': {
        'micro_under_10': ('Signals of under 10 staff found in web search', ''), 'small_10_to_99': ('Signals of 10–99 staff found in web search', ''),
        'medium_100_to_999': ('Signals of 100–999 staff found in web search', ''), 'large_1000_plus': ('Signals of 1,000+ staff found in web search', '')}},
    'financial_health': {'label': 'Finances', 'ask': 'Its financial footing.', 'levels': {
        'closing': BASELINE,
        'distressed': ('No closure found in web search', ''),
        'uncertain': ('No financial distress found in web search', ''),
        'stable': ('Signals of stable finances found in web search', 'Steady operations within normal revenue or funding cycles.'),
        'strong': ('Signals of strong finances found in web search', 'Profitable, well funded, or securely funded long term.'),
        # 8.33.0 (the owner's ask): Titanium.
        'exceptional_strength': ('Signals of exceptional financial strength found in web search', 'A top credit rating, or years of strong profits with large reserves.')}},
    'third_party_auditing': {'label': 'Independent Checks', 'ask': 'Independent checks of its finances or practices: audited accounts, B Corp or ISO assessments, charity ratings, inspections passed.', 'levels': {
        'none_found': BASELINE,
        'some': ('Signals of an independent check found in web search', 'At least one independent audit or certification.'),
        'strong': ('Signals of multiple independent checks found in web search', 'Several independent checks, or a top rating.')}},
    'product_service_health': {'label': 'Customer Reputation', 'ask': 'How customers and clients see what it offers.', 'levels': {
        'serious_problems': BASELINE,
        'some_problems': ('No major recalls or warnings found in web search', ''),
        'normal': ('Signals of steady customer standing found in web search', ''),
        'strong_reputation': ('Signals of a strong customer reputation found in web search', 'Well reviewed by customers or clients, or recognized with awards.'),
        'exceptional_reputation': ('Signals of an exceptional customer reputation found in web search',
                                   'Among the best at what it does by independent measure: a top national ranking or rating.'),
        # 8.33.0 (the owner's ask): Titanium.
        'world_class_reputation': ('Signals of a world-class customer reputation found in web search',
                                   'The best at what it does by every independent measure, year after year.')}},
    'layoffs': {'label': 'Workforce Steadiness', 'ask': 'Workforce steadiness over the last 3 years.', 'levels': {
        'repeated_or_mass': BASELINE,
        'significant': ('No repeated layoffs found in web search', ''),
        'small': ('No large layoffs found in web search', 'A steady workforce overall.'),
        'none_found': ('No layoffs found in web search', ''),
        # 8.31.0 (the owner's ask): Platinum.
        'exceptional_retention': ('Signals of exceptional efforts to keep its staff found in web search',
                                  'No layoffs, and a stated job-security policy, named retention programmes or recognised low turnover.')}},
    'legal_severity': {'label': 'Legal History', 'ask': 'Legal and regulatory matters in the last 10 years, public records included.', 'levels': {
        'severe': BASELINE,
        'serious': ('No criminal cases found in web search', ''),
        'moderate': ('No class actions or major enforcement found in web search', ''),
        'minor': ('No notable settlements or serious suits found in web search', 'A routine legal profile.'),
        'none_found': ('No legal matters found in web search', '')}},
    'legal_status': {'label': 'Public Record Notes', 'ask': 'What public sources show about past formal reports or filings.', 'levels': {
        'criminal_conviction': BASELINE,
        # 2026-10-17 (the owner: medals only say what wasn't found, never what was): no descriptions stating findings.
        'ruled_against_or_penalised': ('No convictions found in web search', ''),
        'settled': ('No court or regulator rulings found in web search', ''),
        'alleged_or_pending': ('No settlements, rulings or convictions found in web search', ''),
        'no_issue': ('No matters found in web search', '')}},
    'legal_pattern': {'label': 'Track Record', 'ask': 'How many separate matters, relative to its size (a 50,000-person employer will have more).', 'levels': {
        'recurring': BASELINE,
        'several': ('No recurring pattern found in web search', ''),
        'isolated': ('No repeated matters found in web search', ''),
        'none': ('No matters found in web search', 'No matters found in web search or the public records checked.')}},
    'issue_recency': {'label': 'Timing of Public Notes', 'ask': 'How much time has passed since any notable public records.', 'levels': {
        'recent_or_ongoing': BASELINE,
        '2_to_5_years_ago': ('No notable records from the last 2 years found in web search', ''),
        'over_5_years_ago': ('No notable records from the last 5 years found in web search', ''),
        'no_issue': ('No notable records found in web search', '')}},
    # The seriousness of the most serious legal matter (scorecard.GRAVITY): not asked in the prompt; the claim check gives it.
    'allegation_gravity': {'label': 'Seriousness', 'ask': 'What the most serious legal matter is about, whatever the kind of case.', 'levels': {
        'grave': BASELINE,
        'deliberate_wrongdoing': ('No allegations of deaths or abuse found in web search', 'Its answers on its most serious matter weigh in full.'),
        'harm_to_people': ('No allegations of deliberate wrongdoing found in web search', 'Its answers on its most serious matter weigh in full.'),
        'business_dispute': ('No matters beyond disputes between companies found in web search',
                             'Answers on a dispute between companies weigh half as much.'),
        'technical': ('No matters beyond paperwork or procedure found in web search',
                      'Answers on a paperwork, notice or procedural matter weigh a quarter as much.')}},
    'worker_protection': {'label': 'Workplace Practices', 'ask': 'Wage, safety and fair-treatment matters involving its own workers.', 'levels': {
        'serious': BASELINE,
        'notable': ('No wilful or repeated violations found in web search', ''),
        'minor': ('No citations or back-wage orders found in web search', 'A sound workplace record.'),
        'none_found': ('No workplace matters found in web search', ''),
        'exemplary_practices': ('Signals of strong preventive workplace practices found in web search',
                                "No workplace matters, and outside signs of strong preventive practices: a regulator's model-workplace programme, an ISO 45001 certification, or safety or fair-labour awards.")}},
    'posting_legitimacy': {'label': 'This Posting', 'ask': 'How this job posting checks out against the employer.', 'levels': {
        'likely_scam': BASELINE,
        'likely_ghost_or_stale': ('No signs of a fake employer found in web search', ''),
        'minor_doubts': ('No signs of a filled role found in web search', ''),
        'consistent': ('Signals of a posting that matches the employer found in web search', 'Matches what the employer does and where it operates.')}},
    'transparency': {'label': 'Openness', 'ask': 'How much it publishes about who runs it and how it is doing.', 'levels': {
        'opaque': BASELINE,
        'low': ('Signals of some public detail found in web search', ''),
        'moderate': ('Signals of named leadership found in web search', 'Publishes its leadership team.'),
        'high': ('Signals of published leadership and reports found in web search', 'Named leadership plus annual reports, filings or accounts.'),
        # 8.33.0 (the owner's ask): Platinum.
        'self_auditing': ('Signals of public self-auditing and independent audits found in web search', 'It publishes its own audits and has independent third parties audit it.')}},
    'leadership': {'label': 'Leadership', 'ask': 'Leadership continuity.', 'levels': {
        'serious_concerns': BASELINE,
        'some_concerns': ('No leadership investigations found in web search', ''),
        'steady': ('Signals of stable leadership found in web search', ''),
        # 8.31.0 (the owner's ask): Gold.
        'exceptional': ('Signals of highly dedicated and skilled leadership found in web search',
                        'Leaders recognised by outside sources for their record, or very high employee approval of the chief executive.')}},
    'regulatory_enforcement': {'label': 'Regulatory History', 'ask': 'Actions by labor, safety, consumer, environmental or financial regulators in the last 10 years, public records included.', 'levels': {
        'severe': BASELINE,
        'significant': ('No major federal or state actions found in web search', ''),
        'minor': ('No substantial penalties or consent orders found in web search', 'A routine regulatory profile.'),
        'none_found': ('No government actions found in web search', ''),
        'exemplary_compliance': ('Signals of above-and-beyond compliance practices found in web search',
                                 "No government actions, and strong outside signs of practices beyond what rules require: a regulator's recognition, a compliance certification or an ethics ranking.")}},
    'public_controversies': {'label': 'Press Coverage', 'ask': 'Coverage beyond the courts: investigative reporting, campaigns and widely reported stories.', 'levels': {
        'major': BASELINE,
        'minor': ('No widely reported controversies found in web search', 'A steady public profile.'),
        'none_found': ('No controversies found in web search', ''),
        'positive': ('Signals of positive press coverage found in web search', 'No controversies, and press coverage praising how it treats its staff, customers or community.'),
        'very_positive': ('Signals of widely positive press coverage found in web search', 'No controversies, and praise from two or more national news outlets.'),
        # 8.33.0 (the owner's ask): Titanium.
        'praised_for_the_vulnerable': ('Signals of national press praise for serving the most vulnerable found in web search',
                                       'No controversies, and national coverage praising it for serving vulnerable or underserved communities, preventing deep harm or employing vulnerable people.')}},
    'data_breaches': {'label': 'Data & Privacy', 'ask': 'Data and privacy over the last 5 years.', 'levels': {
        'major': BASELINE,
        'minor': ('No major data incidents found in web search', 'A sound data record.'),
        'none_found': ('No data incidents found in web search', ''),
        # 8.31.0 (the owner's ask): Gold and Platinum.
        'strong_protection': ('Signals of strong data protection found in web search',
                              'No data incidents, and an independent security or privacy certification or audit.'),
        'exceptional_protection': ('Signals of exceptional data protection found in web search',
                                   'No data incidents, independent certifications, and outside recognition of its privacy practices.')}},
    'ownership_changes': {'label': 'Ownership', 'ask': 'Ownership over the last 3 years.', 'levels': {
        'private_equity_rollup': BASELINE,
        'acquired_or_merged': ('No private-equity buyout found in web search', 'Acquired or merged in the last 3 years.'),
        'bought_by_another_company': ('No private-equity buyout found in web search', 'Bought by or merged into another company in the last 3 years.'),
        'stable': ('Signals of same ownership found in web search', ''),
        'family_or_generational': ('Signals of family or generational ownership found in web search', 'The same owners: its founding family, or one family for generations.')}},
    'hiring_model': {'label': 'Pay Model', 'ask': 'How it hires and pays.', 'levels': {
        'mlm_or_pay_to_work': BASELINE,
        'some_red_flags': ('No pay-to-work model found in web search', ''),
        'normal': ('Signals of standard salary or hourly pay found in web search', '')}},
    # ── Quality of life ───────────────────────────────────────────────────────────────────────────
    'overall_sentiment': {'label': 'Employee Sentiment', 'ask': 'What staff say across review sites.', 'levels': {
        'very_negative': BASELINE,
        'negative': ('Signals of reviews around 2.4 or higher found in web search', ''), 'mixed': ('Signals of reviews around 3.0 or higher found in web search', ''),
        'positive': ('Signals of reviews around 3.6 or higher found in web search', ''), 'very_positive': ('Signals of reviews around 4.2 or higher found in web search', '')}},
    'compensation': {'label': 'Pay', 'ask': 'Pay against the market for this kind of work.', 'levels': {
        'exploitative': BASELINE,
        # Measured from its own job ads where they show it (python/pay_level.py), else a source the double check passed.
        'below_market': ('Signals of paid roles found in its job ads or web search', ''),
        'at_market': ('Signals of market-rate pay found in its job ads or web search', ''),
        'above_market': ('Signals of above-market pay found in its job ads or web search', ''),
        'way_above_market': ('Signals of top-of-market pay found in its job ads or web search', '')}},
    # Measured from its job ads on this site (python/own_data.py). Ads without pay are no pay data, the Baseline, never a mark
    # against the employer; posting pay adds points (the owner's call, 2026-10-03: "otherwise we say we don't have that data").
    'compensation_transparency': {'label': 'Pay Transparency', 'ask': 'Whether its job ads post pay.', 'levels': {
        'hidden': ('Baseline', 'No pay data: its job ads on this site don\'t post pay. Posting pay adds points.'),
        'some': ('Pay posted on some of its job ads', 'A tenth or more of its job ads on this site post pay.'),
        'ranges_published': ('Pay posted on most of its job ads', 'Half or more of its job ads on this site post pay.')}},
    'benefits': {'label': 'Benefits', 'ask': 'Health, leave, retirement and perks for this kind of work.', 'levels': {
        'minimal': BASELINE, 'standard': ('Signals of standard benefits found in web search', ''), 'generous': ('Signals of generous benefits found in web search', '')}},
    'work_life_balance': {'label': 'Pace & Hours', 'ask': 'Workload, hours and pace.', 'levels': {
        'burnout': BASELINE,
        'heavy': ('No sustained crunch found in web search', ''),
        'busy': ('No regular long hours found in web search', 'Busy at times.'),
        'sustainable': ('Signals of a sustainable pace found in web search', 'Predictable hours and manageable workloads.'),
        # 8.30.0 (the owner's ask): Platinum.
        'short_week': ('Signals of a four-day week or under-40-hour weeks found in web search', 'A four-day week, standard hours under 40, or the choice to work fewer than 40 hours.')}},
    'schedule_flexibility': {'label': 'Schedule Flexibility', 'ask': 'Control over when people work.', 'levels': {
        'rigid': BASELINE, 'some': ('Signals of schedule flexibility found in web search', ''), 'high': ('Signals of flexible or self-set hours found in web search', '')}},
    'creative_agency': {'label': 'Autonomy', 'ask': 'Say over how the work is done.', 'levels': {
        'low': BASELINE, 'some': ('Signals of say over the work found in web search', ''), 'high': ('Signals of high autonomy found in web search', ''),
        'very_high': ('Signals of full ownership of the work found in web search', 'Self-directed, with real ownership.')}},
    'leadership_opportunity': {'label': 'Leadership Pathways', 'ask': 'Routes into leadership: promotion from within, leadership development.', 'levels': {
        'limited': BASELINE, 'some': ('Signals of routes into leadership found in web search', ''), 'strong': ('Signals of strong routes into leadership found in web search', '')}},
    'growth_and_training': {'label': 'Growth & Training', 'ask': 'Training, mentorship and skill growth.', 'levels': {
        'limited': BASELINE, 'some': ('Signals of training found in web search', ''), 'strong': ('Signals of structured training found in web search', ''),
        'very_strong': ('Signals of standout development found in web search', 'Structured training, mentoring and paid development for everyone.')}},
    'management': {'label': 'Management', 'ask': 'How managers work with staff.', 'levels': {
        'abusive': BASELINE,
        'poor': ('No bullying or retaliation found in web search', ''),
        'mixed': ('Signals of praise for managers found in web search', ''),
        'supportive': ('Signals of supportive managers found in web search', ''),
        'exceptional': ('Signals of exceptional managers found in web search', 'Consistently praised as fair, supportive and developing people.')}},
    'culture': {'label': 'Culture', 'ask': 'Culture and respect among staff.', 'levels': {
        'harassment_or_discrimination': BASELINE,
        'toxic': ('No harassment or discrimination found in web search', ''),
        'mixed': ('Signals of praise for culture found in web search', ''),
        'respectful': ('Signals of a respectful culture found in web search', 'Respectful, inclusive and collaborative.'),
        'very_respectful': ('Signals of an exceptionally respectful culture found in web search', 'Consistently praised as respectful, inclusive and kind.')}},
    'job_security': {'label': 'Job Security', 'ask': 'How steady the roles are.', 'levels': {
        'precarious': BASELINE, 'some_risk': ('No frequent cuts found in web search', 'Roles may depend on funding or contracts.'),
        'secure': ('Signals of secure roles found in web search', '')}},
    'physical_safety': {'label': 'Safety', 'ask': 'Safety at work.', 'levels': {
        'serious_concerns': BASELINE,
        'some_concerns': ('No serious safety incidents found in web search', ''),
        'low_risk': ('Signals of low-hazard work or a good safety record found in web search', 'Low-hazard work, or hazardous work with a good safety record.'),
        # 8.33.0 (the owner's ask): Gold and Platinum.
        'strong_safety': ('Signals of safety above and beyond found in web search', 'A recognised safety certification or safety awards.'),
        'exceptional_safety': ('Signals of exceptional workplace safety found in web search', 'A model-workplace recognition, industry-leading injury rates or major safety awards.')}},
    'employment_duration': {'label': 'Tenure', 'ask': 'How long people stay.', 'levels': {
        'constant_churn': BASELINE, 'high_turnover': ('No constant turnover found in web search', ''),
        'normal': ('Signals of typical tenure found in web search', ''), 'long_tenure': ('Signals of long tenure found in web search', '')}},
    # v6: autonomy over the work and control over the hours, in one question (it replaced the two above).
    'job_freedom': {'label': 'Job Freedom', 'ask': 'Say over how and when the work is done: autonomy and control over hours.', 'levels': {
        'low': BASELINE, 'some': ('Signals of say over the work and hours found in web search', ''),
        'high': ('Signals of autonomy or flexible hours found in web search', 'Trusted to decide how the work is done, or flexible hours.'),
        'very_high': ('Signals of self-directed work and self-set hours found in web search', 'Real ownership of how and when the work is done.')}},
    # v7: culture and management in one question, and leadership routes with training (they replaced the four above).
    'treatment': {'label': 'Treatment of Staff', 'ask': 'How managers and colleagues treat people.', 'levels': {
        'harassment_or_discrimination': BASELINE,
        'hostile': ('No harassment or discrimination found in web search', ''),
        'poor': ('No bullying or retaliation found in web search', ''),
        'mixed': ('Signals of praise for how staff are treated found in web search', ''),
        'respectful': ('Signals of respectful, supportive treatment found in web search', 'Respectful and supportive in most reviews.'),
        'very_respectful': ('Signals of exceptionally respectful treatment found in web search', 'Consistently praised as fair, supportive and respectful.')}},
    'career_growth': {'label': 'Career Growth', 'ask': 'Training, mentoring and routes up: promotion from within and development.', 'levels': {
        'limited': BASELINE, 'some': ('Signals of training and promotion found in web search', ''),
        'strong': ('Signals of strong training and promotion from within found in web search', ''),
        'very_strong': ('Signals of standout development found in web search', 'Structured training, mentoring and paid development for everyone.'),
        # 8.31.0 (the owner's ask): Platinum.
        'exceptional_investment': ('Signals of deep investment in its people found in web search',
                                   'Substantial tuition support, management training and paid certifications, named with specifics.')}},
    'rating_trend': {'label': 'Rating Trend', 'ask': 'How employee ratings have moved over the last 2-3 years.', 'levels': {
        'declining': BASELINE, 'stable': ('Signals of steady ratings found in web search', ''), 'improving': ('Signals of improving ratings found in web search', '')}},
    'interview_experience': {'label': 'Hiring Experience', 'ask': 'How candidates describe the hiring process.', 'levels': {
        'poor': BASELINE, 'mixed': ('Signals of positive candidate reports found in web search', ''),
        'positive': ('Signals of a positive candidate experience found in web search', 'Respectful, clear and timely.'),
        'exceptional': ('Signals of an exceptional candidate experience found in web search', 'Consistently praised: respectful, quick and clear, with useful feedback.')}},
    # ── Impact ────────────────────────────────────────────────────────────────────────────────────
    'impact_area': {'label': 'Area of Impact', 'ask': 'The main area of its impact.', 'levels': {
        'harmful_industry': BASELINE,
        # 8.29.0 (the owner's call): any defence, military, police, crypto or gambling tie, or other money from hurting people.
        'harmful_ties': BASELINE,
        'community_support': ('Signals of impact in community support found in web search', ''),
        'social_justice': ('Signals of impact in social justice found in web search', ''),
        'education': ('Signals of impact in education found in web search', ''),
        'mental_health': ('Signals of impact in mental health found in web search', ''),
        'health_and_medical': ('Signals of impact in health and medical care found in web search', ''),
        'climate_and_environment': ('Signals of impact in climate and the environment found in web search', ''),
        'disability_and_accessibility': ('Signals of impact in disability and accessibility found in web search', ''),
        'child_protection': ('Signals of impact in child protection found in web search', ''),
        'other_social_good': ('Signals of impact in another area of social good found in web search', ''),
        'ordinary_commercial': ('Signals of a commercial business outside controversial industries found in web search', 'No defence, military or police work, weapons, fossil fuel, gambling, predatory lending or crypto business or ties found in web search.')}},
    'cause_legitimacy': {'label': 'Cause', 'ask': 'How well established the need it addresses is.', 'levels': {
        'questionable': BASELINE, 'no_social_cause': ('Signals of a market-defined need found in web search', ''),
        'plausible': ('Signals of an emerging public need found in web search', 'An emerging social or environmental need.'),
        'established_need': ('Signals of an established need found in web search', 'Documented by research, public health data or civil society reporting.')}},
    'mission_centrality': {'label': 'Mission Focus', 'ask': 'How central social or environmental impact is to what it does.', 'levels': {
        'none': BASELINE, 'incidental': ('Signals of incidental impact found in web search', 'Benefits that come from ordinary business.'),
        'side_program': ('Signals of a dedicated impact program found in web search', 'CSR programs, community investment or giving.'),
        'major_part': ('Signals of a major impact program found in web search', 'A large, funded part of the business.'),
        'core_mission': ('Signals of a core impact mission found in web search', 'Impact is the point of the organization.')}},
    'immediacy': {'label': 'Impact Delivery', 'ask': 'Whether its impact is happening now.', 'levels': {
        'none': BASELINE, 'future_hypothetical': ('Signals of future potential found in web search', ''), 'early_results': ('Signals of early results found in web search', 'Pilots or first results.'),
        'delivering_now': ('Signals of impact delivered now found in web search', 'People or places are helped today.')}},
    'scale_of_reach': {'label': 'Reach', 'ask': 'How many people or how much of the world its impact reaches now.', 'levels': {
        'none': BASELINE, 'small': ('Signals of reach to a handful of people or places found in web search', ''), 'local': ('Signals of local reach found in web search', 'A town or community; hundreds.'),
        'large': ('Signals of regional reach found in web search', 'A region; thousands.'), 'very_large': ('Signals of national or global reach found in web search', 'Hundreds of thousands of people or more.')}},
    'depth_of_need': {'label': 'Depth of Need', 'ask': 'How much the people or places it helps need that help.', 'levels': {
        'none': BASELINE, 'low': ('Signals of serving everyday customers found in web search', 'Established or affluent customers.'),
        'moderate': ('Signals of a broad public need found in web search', 'Essential goods and services for the general public.'),
        'high': ('Signals of serving underserved communities found in web search', 'Underserved or vulnerable groups.'),
        'critical': ('Signals of a critical need found in web search', 'Crises, life-saving care, deep poverty or essential safety.'),
        # 8.33.0 (the owner's ask): Titanium.
        'desperate': ('Signals of a desperate need among the most vulnerable found in web search', 'People in the gravest danger or need with no other help: refugees in crisis, the homeless, children at risk.')}},
    'life_changing': {'label': 'Life-Changing Potential', 'ask': 'For the people it helps, how life-changing the help is.', 'levels': {
        'none': BASELINE, 'slight': ('Signals of everyday benefit found in web search', 'Everyday convenience and quality of life.'),
        'moderate': ('Signals of meaningful benefit found in web search', 'A meaningful, lasting difference.'),
        'substantial': ('Signals of substantial benefit found in web search', 'Major, lasting improvements in health, education or financial stability.'),
        'transformative': ('Signals of transformative benefit found in web search', 'Restores health, saves lives, or creates lasting pathways to independence.')}},
    'systemic_change': {'label': 'Systemic Reach', 'ask': 'How much it improves the systems it works on, beyond the people it helps directly.', 'levels': {
        'none': BASELINE, 'modest': ('Signals of a systemic effect found in web search', 'A measurable improvement in a system.'),
        'significant': ('Signals of a significant systemic effect found in web search', 'Improvements adopted across a region or sector.'),
        'transformative': ('Signals of a transformative systemic effect found in web search', 'Field-wide standards, major renewable capacity or lasting system change.')}},
    'quantified_impact': {'label': 'Impact Measurement', 'ask': 'Measured evidence of its impact.', 'levels': {
        'none': BASELINE, 'claims_only': ('Signals of impact descriptions found in web search', ''), 'publishes_metrics': ('Signals of published impact metrics found in web search', ''),
        'independently_evaluated': ('Signals of independent evaluation found in web search', 'Evaluations, audits or independent reporting with numbers.')}},
    'impact_legacy': {'label': 'Impact Track Record', 'ask': 'How long it has been delivering its impact.', 'levels': {
        'none': BASELINE, 'under_3_years': ('Signals of up to 3 years of impact found in web search', ''), '3_to_10_years': ('Signals of 3+ years of impact found in web search', ''),
        'over_10_years': ('Signals of 10+ years of impact found in web search', '')}},
    'impact_washing': {'label': 'Impact Story', 'ask': 'How well its impact story matches what it does.', 'levels': {
        'deceptive': BASELINE, 'significant': ('No contradicted claims found in web search', ''),
        'mild': ('Signals of claims broadly matching the evidence found in web search', ''),
        'none': ('Signals of claims matching the evidence found in web search', '')}},
    'potential_payoff': {'label': 'Long-Term Potential', 'ask': 'The benefit if it reached its realistic full potential.', 'levels': {
        'negligible': BASELINE, 'modest': ('Signals of modest benefit found in web search', 'Localized or incremental public benefit.'),
        'significant': ('Signals of significant benefit found in web search', 'Broad, sector-wide public gains.'),
        'transformative': ('Signals of transformative benefit found in web search', 'Lasting gains for public health, the environment or economic mobility.')}},
    'innovation': {'label': 'Approach', 'ask': 'How new and effective its approach is. Proven approaches (a food bank, a hospital) count too.', 'levels': {
        'none': BASELINE, 'established': ('Signals of a proven approach found in web search', ''), 'improved': ('Signals of an improved approach found in web search', ''),
        'breakthrough': ('Signals of a breakthrough approach found in web search', 'A new approach with documented results.')}},
    'harm': {'label': 'Environmental & Social Footprint', 'ask': 'The environmental and social footprint of its core business.', 'levels': {
        'severe': BASELINE, 'significant': ('No weapons, fossil fuel, gambling or crypto business found in web search', ''),
        'minor': ('No environmental damage or harmful products found in web search', ''),
        'none': ('No notable footprint found in web search', ''),
        # 8.33.0 (the owner's ask): Platinum and Titanium.
        'positive_footprint': ('Signals of going above and beyond for a positive environmental or social footprint found in web search',
                               'Solid outside signs: an independent certification, verified cuts in emissions or recognised community programmes.'),
        'exceptional_footprint': ('Signals of exceptional efforts for a positive environmental or social footprint found in web search',
                                  'Exceptional, independently recognised efforts beyond its core business.')}},
    'harm_to_people_served': {'label': 'Safety of Those Served',
                              'ask': 'The safety of the customers, patients, children or clients it serves over the last 10 years, public records included.', 'levels': {
        'systemic': BASELINE,
        'serious': ('No repeated incidents across sites found in web search', ''),
        'isolated': ('No regulator findings or major cases found in web search', ''),
        'none_found': ('No safety matters found in web search', 'No safety matters involving the people it serves found in web search.'),
        # 8.33.0, the owner's wording.
        'precautionary': ('Precautionary safety recalls found in web search or other outstanding efforts to increase safety of customers found in web search',
                          'It recalled or warned about a product before anyone was reported hurt, or made outstanding efforts to keep its customers safe.'),
        'exceptional_care': ('Signals of exceptional efforts to keep the people it serves safe found in web search',
                             'Top safety ratings or awards from an outside body, with no one reported hurt.')}},
    'mission_first': {'label': 'Mission & Purpose', 'ask': 'How its mission and commercial goals fit together.', 'levels': {
        'exploitative': BASELINE, 'profit_heavy': ('No exploitation of the people it serves found in web search', ''),
        'ordinary_business': ('Signals of a commercial business found in web search', 'A business creating value for its customers.'),
        'balanced': ('Signals of a real mission alongside profit found in web search', 'A real mission alongside commercial goals.'),
        'mission_first': ('Signals of a mission-first organization found in web search', 'The mission is the point, and money serves it.')}},
    # v10 (candidate; the owner's ask, 2026-10-05): positive only, nothing found is the Baseline.
    'harm_reduced': {'label': 'Harm Reduced', 'ask': 'How much its work reduces harm to people or the planet: violence prevention, '
                     'justice, safety, pollution and emissions.', 'levels': {
        'none_found': BASELINE, 'some': ('Signals of work that reduces harm found in web search', ''),
        'significant': ('Signals of an established harm-reduction programme found in web search', 'A programme, product or service that reduces serious harm, with reported results.'),
        'major': ('Signals of major harm reduction found in web search', 'Reducing serious harm is central to its work, with results an outside source reports.')}},
    'customers_empowered': {'label': 'Customers Empowered', 'ask': 'How much it leaves the people it serves more capable and '
                            'independent: education, training, certifications, tools and resources.', 'levels': {
        'none_found': BASELINE, 'some': ('Signals of free resources or classes found in web search', ''),
        'significant': ('Signals of substantial education or training found in web search', 'Education, training, certification or free resources for the people it serves.'),
        'transformative': ('Signals of transformative skill-building found in web search', "Building people's skills or independence is what it offers, with recognised results.")}},
}
# Lists: {key: (label, description, {item: name})}. A complaint theme earns its points unless reviews raise it, so its
# items are named for what they're about.
DISPLAY_LISTS = {
    'complaint_themes': ('Workplace Basics in Reviews', 'Each is earned when employee reviews don\u2019t repeatedly bring it up.', {
        'understaffing': 'Staffing levels', 'low_pay': 'Pay levels', 'unpaid_overtime': 'Overtime pay', 'long_hours': 'Working hours',
        'poor_management': 'Management', 'favouritism': 'Fair treatment', 'harassment_or_discrimination': 'Respect and inclusion',
        'retaliation': 'Safe to speak up', 'unsafe_conditions': 'Workplace safety', 'high_pressure_targets': 'Achievable targets',
        'poor_training': 'Training', 'disorganisation': 'Organization', 'job_insecurity': 'Job security', 'poor_communication': 'Communication',
        'high_turnover': 'Staff turnover'}),
    'praise_themes': ('Praised in Reviews', 'What employees praise repeatedly.', {}),
}
# Ratings and shares as medal tiers ([at least, descriptor], lowest first: Baseline, Bronze, Silver, Gold, Platinum).
REVIEW_LEVELS = [(0, 'Baseline'), (2.5, 'Reviews found in web search'), (3.5, 'Signals of positive reviews found in web search'), (4, 'Signals of highly positive reviews found in web search'), (4.5, 'Signals of exceptionally positive reviews found in web search')]
DISPLAY_NUMBER_LEVELS = {
    **{key: REVIEW_LEVELS for key in ('review_rating', 'rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security',
                                      'rating_management', 'rating_culture', 'rating_career')},
    'recommend_pct': [(0, 'Baseline'), (20, 'Signals of recommendation by some reviewers found in web search'), (40, 'Signals of recommendation by many reviewers found in web search'), (60, 'Signals of recommendation by most reviewers found in web search'),
                      (80, 'Signals of recommendation by a strong majority of reviewers found in web search')],
    'ceo_approval_pct': [(0, 'Baseline'), (20, 'Signals of CEO approval by some reviewers found in web search'), (40, 'Signals of CEO approval by many reviewers found in web search'),
                         (60, 'Signals of CEO approval by most reviewers found in web search'), (80, 'Signals of CEO approval by a strong majority of reviewers found in web search')],
}
DISPLAY_NUMBERS = {
    'review_rating': 'Review Rating', 'rating_work_life_balance': 'Work-Life Balance Rating', 'rating_pay_benefits': 'Pay & Benefits Rating',
    'rating_job_security': 'Job Security Rating', 'rating_management': 'Management Rating', 'rating_culture': 'Culture Rating',
    'rating_career': 'Career Rating', 'recommend_pct': 'Would Recommend', 'ceo_approval_pct': 'CEO Approval',
}


# What the research checked for each question, for the breakdowns' "Checked ...: nothing found": the web-search topics
# (research.json queryTemplates) and the public records, keyed by their section titles in the prompt's evidence.
CHECK_LABELS = {
    'identity': 'web search for what it is (its own site, directories and filings)',
    'reviews': 'web search for employee reviews, ratings and interview reports (Indeed, Glassdoor and others)',
    'risks': 'web search for its legal, regulatory, workforce and data-protection record (courts, OSHA, EEOC and NLRB)',
    'impact': 'web search for its mission, impact and annual reports',
    'people_served': 'web search for the safety of the people it serves (inspections, recalls, lawsuits and regulators)',
    'records': 'SEC EDGAR filings and IRS Form 990s (via ProPublica)',
    'pay': 'its own US job ads that post pay, against U.S. Bureau of Labor Statistics wages for the same work',
    'own_data': 'its job ads on this site whose text or pay field shows whether they post pay, and its SEC and IRS filings',
}
RISK_QUESTIONS = ['legal_severity', 'legal_status', 'legal_pattern', 'worker_protection', 'regulatory_enforcement',
                  'public_controversies', 'data_breaches', 'layoffs', 'leadership', 'hiring_model', 'product_service_health']
# Answers that mean the research found nothing (the breakdowns say what was checked).
NOTHING_FOUND = {'legal_severity': ['none_found'], 'legal_status': ['no_issue'], 'legal_pattern': ['none'],
                 'worker_protection': ['none_found'], 'regulatory_enforcement': ['none_found'], 'public_controversies': ['none_found'],
                 'data_breaches': ['none_found'], 'layoffs': ['none_found'], 'third_party_auditing': ['none_found'],
                 'quantified_impact': ['none'], 'harm': ['none'], 'harm_to_people_served': ['none_found']}


# For a question the model can't cite (Gemini's response schema has no room for more source fields: one more nullable
# field is rejected, 2026-10-02), the questions whose cited source also covers it, in order: the tray shows that source,
# marked "via" the question it comes from, so every answer shows a source whenever possible (the user's call).
RELATED_SOURCES = {
    'legal_status': ['legal_severity'], 'legal_pattern': ['legal_severity', 'regulatory_enforcement'],
    'operating_history': ['identity'], 'organisation_size': ['identity'], 'transparency': ['identity'],
    'cause_legitimacy': ['impact_area', 'mission_first'], 'mission_centrality': ['impact_area', 'mission_first'],
    'immediacy': ['quantified_impact', 'impact_area'], 'scale_of_reach': ['quantified_impact', 'impact_area'],
    'depth_of_need': ['impact_area', 'mission_first'], 'life_changing': ['quantified_impact', 'impact_area'],
    'impact_legacy': ['quantified_impact', 'impact_area'], 'innovation': ['systemic_change', 'impact_area'],
}


def checks(sc):
    """{'sections': {check: {'title', 'label'}}, 'questions': {key: [checks]}, 'nothingFound': {key: [levels]}}."""
    import export_research
    research = export_research.research_config()
    sections = {facet: {'title': title, 'label': CHECK_LABELS[facet]} for facet, title in research['facetTitles'].items()}
    sections['records'] = {'title': research['publicRecords']['title'].lstrip('# ').strip(), 'label': CHECK_LABELS['records']}
    import pay_level
    sections['pay'] = {'title': pay_level.SECTION, 'label': CHECK_LABELS['pay']}
    import own_data
    sections['own_data'] = {'title': own_data.SECTION, 'label': CHECK_LABELS['own_data']}
    by = {}
    for score, questions in sc.RUBRIC.items():
        for question in questions:
            key = question['key']
            by[key] = (['risks', 'records'] if key in RISK_QUESTIONS else ['identity', 'records']) if score == 'audit' \
                else ['reviews'] if score == 'qualityOfLife' else ['impact', 'identity']
        by.update({key: ['reviews'] for key, *_ in sc.NUMBERS.get(score, [])})
        by.update({key: ['reviews'] for key, *_ in sc.LISTS.get(score, [])})
    by['harm_to_people_served'] = ['people_served', 'risks', 'records']
    by['compensation'] = ['pay', 'reviews']
    # v6: answered from our own data and filings (python/own_data.py).
    by['compensation_transparency'] = ['own_data']
    by['organisation_size'] = by['operating_history'] = ['identity', 'records', 'own_data']
    by['tags'] = ['identity', 'impact']
    return {'sections': sections, 'questions': by, 'nothingFound': NOTHING_FOUND}


def labels(sc):
    """Each question, number, list and tag in words for the UI: {'questions': {key: {'label', 'ask', 'levels': {name:
    description}, 'names': {name: short name}}}, ...}, with DISPLAY's wording where it differs from the prompt's."""
    questions = {}
    for score, items in sc.RUBRIC.items():
        for question in items:
            shown = DISPLAY.get(question['key'], {})
            overrides = shown.get('levels', {})
            # A level with an explicit threshold (scorecard.MEDAL_THRESHOLDS, 2026-10-06) shows it as its line when it is an
            # achievement: at or above the question's ordinary answer. Below it, the line keeps its wording, which names no
            # finding (the tray's no-accusations rule, ScorecardWording.test.ts); scoringThresholds.md has every level.
            thresholds = getattr(sc, 'MEDAL_THRESHOLDS', {}).get(question['key'], {})
            worth = {name: goodness for name, goodness, *_ in question['levels']}
            ordinary = worth.get((sc.REFERENCE or {}).get(question['key']))
            achieved = lambda name: ordinary is None or (worth.get(name) is not None and worth[name] >= ordinary)
            questions[question['key']] = {
                'label': shown.get('label', humanize(question['key'])), 'ask': shown.get('ask', question['ask']),
                'levels': {name: ((thresholds.get(name) if achieved(name) else None)
                                  or (overrides[name][1] if name in overrides else (description or humanize(name))))
                           for name, _, description, _ in question['levels']},
                'names': {name: overrides[name][0] for name, *_ in question['levels'] if name in overrides}}
    numbers = {key: {'label': DISPLAY_NUMBERS.get(key, humanize(key)), 'ask': ask, 'levels': [list(level) for level in DISPLAY_NUMBER_LEVELS.get(key, [])]}
               for items in sc.NUMBERS.values() for key, ask, _ in items}
    lists = {}
    for entries in sc.LISTS.values():
        for key, ask, items, _ in entries:
            label, shown_ask, names = DISPLAY_LISTS.get(key, (humanize(key), ask, {}))
            lists[key] = {'label': label, 'ask': shown_ask, 'items': {name: names.get(name, description or humanize(name)) for name, description in items}}
    if getattr(sc, 'GRAVITY', None):   # not a rubric question (no points of its own): it scales the most serious matter's
        shown = DISPLAY[sc.GRAVITY['question']]
        questions[sc.GRAVITY['question']] = {'label': shown['label'], 'ask': shown['ask'],
                                             'levels': {name: shown['levels'][name][1] or description for name, description in sc.GRAVITY['levels']},
                                             'names': {name: shown['levels'][name][0] for name, _ in sc.GRAVITY['levels']}}
    tags = {name: getattr(sc, 'TAG_OFFERED_TEXT', {}).get(name, description) for name, description in sc.TAGS}   # 9.35.0: a tag others merged into says so
    return {'questions': questions, 'numbers': numbers, 'lists': lists, 'tags': tags, 'unknown': 'Not found in web search'}


THRESHOLDS_DOC = HERE.parent / 'scoringThresholds.md'
# Questions whose good answers are badges, by their Baseline answer (server CompanyScorecard.ts BADGE_QUESTIONS).
BADGE_QUESTIONS = {'impact_area': 'ordinary_commercial'}
SCORE_TITLES = {'audit': 'Org Health', 'qualityOfLife': 'Quality of Life', 'impact': 'Impact'}
MEDAL_NAMES = ['Baseline', 'Bronze', 'Silver', 'Gold', 'Platinum', 'Titanium']   # server CompanyScorecard.ts MEDALS


def thresholds_document(config):
    """The live scoringThresholds.md for an exported config: v10's (thresholds_markdown), or under scorecard v11 its medals and
    new categories (scorecard_v11.thresholds_markdown) followed by the Org Health and Quality of Life questions it kept."""
    if config.get('scorecardVersion') != 'v11':
        return thresholds_markdown(config)
    import scorecard_v11
    covered = {scorecard_v11.GOVERNANCE[0]} | {key for key, *_ in scorecard_v11.CATEGORIES}
    kept = thresholds_markdown(config, scores=('audit', 'qualityOfLife'), skip=covered, head=False, depth=3)
    return (scorecard_v11.thresholds_markdown(live=True).rstrip() + '\n\n'
            + '## The questions v11 kept from v10\n\n'
            + 'Org Health and Quality of Life keep v10\'s questions and fitted points (Governance above replaces Openness). '
            + 'Each level: its medal, what it takes and the points it adds before the score is stretched and floored.\n\n'
            + kept)


# What hides an employer beyond its level, said under the question's table (live_site.hide_reasons, RedFlagHiding.ts).
HIDING_NOTES = {
    'legal_severity': ("`serious` and `severe` hide the employer on the live site, except a class, collective, representative or "
                       "group action still pending, or settled or proven for under $1 million and about no harm to people (the "
                       "owner's decision, 2026-10-07), and a `serious` matter whose Seriousness is a business dispute or a "
                       "technical matter (9.1.0). A matter alleging deaths or abuse hides whatever its kind or status."),
    'worker_protection': "A worker's death that OSHA's own narrative puts down to natural causes isn't one here (9.2.0).",
    'physical_safety': "A worker's death that OSHA's own narrative puts down to natural causes isn't one here (9.2.0).",
}


def thresholds_markdown(config, scores=None, skip=(), head=True, depth=2):
    """scoringThresholds.md: every question's levels with what each takes (scorecard.MEDAL_THRESHOLDS, else the rubric's
    definition) and its points, from the exported config, so the document is what the site scores with (the owner's ask,
    2026-10-06: medal thresholds "explicitly documented as part of the scoring")."""
    lines = [] if not head else ['# Scoring thresholds', '',
             '<!-- Generated by python/export_scorecard.py from python/scorecard.py (MEDAL_THRESHOLDS and the rubric); edit those, '
             'not this file. -->', '',
             'What each level of every scorecard question takes, as the model is asked it and as the employer page shows it, '
             'with the points the level adds before the score is stretched, re-balanced and floored '
             '([scoringPipeline.md](scoringPipeline.md)). Every level needs evidence the answer cites; the conventions:', '',
             '- **A pattern in reviews** is 3 or more separate reviews (5 for the top praise levels); one review is an anecdote.',
             "- **A rating** is a review site's average, about (sites differ by a tenth or two).",
             "- **An outside source** is anyone but the employer: its own pages count only where a level says so.",
             '- **Baseline** is the starting level: nothing found is not a criticism, and each level above it adds points.',
             '- Pay and pay transparency are measured by code from this site\'s job ads, not asked of the model.',
             '- **Area of Impact** is a badge, not a medal: an ordinary business is its Baseline, and work in a positive area earns '
             'its badge.',
             '- **Hidden (live site)**: an employer with this answer is hidden on the live site (its red flags, and since '
             '2026-10-06 a harmful industry or ties: defence, military or police business, weapons, crypto, gambling, fossil '
             'extraction, predatory lending, or harm to children; since 2026-10-07 a scam or pay to work, only when the answer '
             'cites its item).', '']
    labels = config['labels']['questions']
    for score, questions in config['questions'].items():
        if scores is not None and score not in scores:
            continue
        points = config['points'][score]
        weight_of = dict(zip(points['features'], points['weights']))
        lines += [f"{'#' * depth} {SCORE_TITLES.get(score, score)}", '']
        for question in questions:
            key = question['key']
            # Scorecard v11's medal and hiding-only questions are documented with its medals (thresholds_document).
            if key in skip or question.get('kind') in ('medal', 'context'):
                continue
            shown = labels.get(key, {})
            weight = weight_of.get(key, 0.0)
            lines += [f'{"#" * (depth + 1)} {shown.get("label", key)} (`{key}`)', '', shown.get('ask', ''), '']
            if key in config.get('codeAnswered', []):
                lines += ['*Measured by code from this site\'s job ads.*', '']
            # The medal is the level's rank by what it earns, lowest first (server CompanyScorecard.ts medalOf); points are
            # counted from the Baseline level, as the employer page's breakdown counts them.
            def worth(level):
                if question['kind'] == 'category':
                    return round(weight_of.get(f"{key}={level['name']}", 0.0), 6)
                return round(level['goodness'] or 0.0, 6)
            ranks = sorted({worth(level) for level in question['levels']})
            lines += ['| Level | Medal | Shown as | What it takes | Points |', '|---|---|---|---|---|']
            for level in question['levels']:
                name = level['name']
                # What it takes: the level's definition as the model is asked it (the breakdown's "Takes:" line).
                cue = config.get('citationCues', {}).get(key, {}).get('levels', {}).get(name) or shown.get('levels', {}).get(name) or ''
                text = (cue[:1].upper() + cue[1:]).replace('|', '/').replace('\\n', ' ')
                descriptor = (shown.get('names', {}).get(name) or '').replace('|', '/')
                medal = MEDAL_NAMES[min(ranks.index(worth(level)), len(MEDAL_NAMES) - 1)] if len(ranks) > 1 and key != 'organisation_size' else ''
                # Area of Impact is badges (server CompanyScorecard.ts BADGE_QUESTIONS): ordinary is the Baseline.
                if key in BADGE_QUESTIONS:
                    medal = 'Baseline' if name == BADGE_QUESTIONS[key] else 'Badge'
                # A level that hides the employer on the live site (live_site.HIDE_RULES, RedFlagHiding.ts) says so.
                if any(part == score and question_key == key and name in levels for part, question_key, levels in live_site.HIDE_RULES):
                    medal = 'Hidden (live site)'
                # From the Baseline: a badge question's is its ordinary answer (hiding answers fall below it).
                base = worth(next(l for l in question['levels'] if l['name'] == BADGE_QUESTIONS[key])) if key in BADGE_QUESTIONS else ranks[0]
                gained = (worth(level) - base) * (1 if question['kind'] == 'category' else weight)
                points = f'{gained:+.1f}' if (weight or question['kind'] == 'category') and len(ranks) > 1 else 'none (context)'
                lines.append(f'| `{name}` | {medal} | {descriptor if descriptor != "Baseline" else ""} | {text} | {points} |')
            lines.append('')
            if key in HIDING_NOTES:
                lines += [HIDING_NOTES[key], '']
    return '\n'.join(lines).rstrip() + '\n'


EVIDENCE_TODAY = datetime.date(2026, 10, 3)
EVIDENCE_CASES = 36
EVIDENCE_TEXT = 400   # characters of each item's text kept in the fixture (both sides read the same lines)


def trimmed_prompt(prompt):
    """A prompt cut down to what scoring reads: its role details and its numbered evidence (each item's text shortened),
    under their section headings."""
    import evidence_meta
    role = re.search(r'## Role Details\n(?:- .*\n)+', prompt or '')
    lines = []
    start = (prompt or '').find('## Research evidence')
    for line in (prompt[start:].split('\n') if start >= 0 else []):
        match = evidence_meta.EVIDENCE_LINE.match(line)
        if line.startswith('### '):
            lines.append(line)
        elif match:
            n, domain, date, text, url = match.groups()
            lines.append(f"[{n}] {domain}{', ' + date if date else ''}: {text[:EVIDENCE_TEXT]}" + (f' <{url}>' if url else ''))
    return (role.group(0) if role else '') + '\n## Research evidence\n' + '\n'.join(lines) + '\n'


def evidence_cases(sc, scorer, limit=EVIDENCE_CASES):
    """Published employers whose answers v6's evidence rules touch (narrow review pages, review counts, a mission area cited
    to its own site, a register, an agency, a date from an undated item), each with its model answer, its trimmed prompt,
    whether it's an agency, and Python's scores."""
    import sqlite3
    import evidence_meta
    import pay_level
    db = sqlite3.connect(f"file:{HERE.parent / 'server' / 'cache' / 'scraped_jobs.sqlite'}?mode=ro", uri=True, timeout=60)
    picked, out = Counter(), []
    rows = db.execute("SELECT employer_key, name, ai_prompt, scorecard_json FROM scraped_employer_cache WHERE prompt_version = '8.0' "
                      "AND scorecard_json != '' ORDER BY employer_key").fetchall()
    for key, name, prompt, stored in rows:
        answer = db.execute("SELECT answer FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND answer IS NOT NULL AND applied_at_ms > 0 "
                            'ORDER BY answered_at_ms DESC LIMIT 1', (key,)).fetchone()
        try:
            rubric = json.loads(answer[0])['rubric'] if answer else json.loads(stored)['answers']
        except (ValueError, KeyError, TypeError):
            continue
        trimmed = trimmed_prompt(prompt)
        evidence = evidence_meta.prompt_evidence(trimmed, EVIDENCE_TODAY)
        count = max(evidence, default=0)
        agency = pay_level.is_middleman(name)
        plain, _ = sc.gate(rubric, count, today=EVIDENCE_TODAY)
        gated, dropped = sc.gate(rubric, count, today=EVIDENCE_TODAY, evidence=evidence, context={'agency': agency})
        kinds = {'agency': agency, 'register': bool(gated['audit'].get('registered_nonprofit')),
                 'fewer reviews': any(count < 50 for count in (gated['qualityOfLife'].get('review_counts') or {}).values()),
                 'gate differs': json.dumps(plain, sort_keys=True) != json.dumps({**gated, 'audit': {k: v for k, v in gated['audit'].items() if k != 'registered_nonprofit'}}, sort_keys=True),
                 'mission own site': (rubric.get('impact') or {}).get('impact_area') in sc.MISSION_SOURCES['areas'] and gated['impact'].get('impact_area') == 'ordinary_commercial'}
        kind = next((k for k, hit in kinds.items() if hit and picked[k] < limit // len(kinds) + 1), None)
        if not kind:
            continue
        picked[kind] += 1
        scores = scorer.scores_p1(gated)
        out.append({'employer': f'{name} ({kind})', 'prompt': trimmed, 'rubric': rubric, 'context': {'agency': agency},
                    'expected': {'audit': scores['audit'], 'impact': scores['impact'], 'qualityOfLife': scores['qualityOfLife'],
                                 'auditLimited': bool(scores.get('audit_limited')), 'qualityOfLifeLimited': bool(scores.get('qualityOfLife_limited')),
                                 'penalties': scores['penalties'], 'dropped': dropped,
                                 'reviewCounts': gated['qualityOfLife'].get('review_counts'), 'impactArea': gated['impact'].get('impact_area')}})
        if len(out) >= limit:
            break
    return out


def export(out_dir, fixture_path, results_dir, v11_candidate=False):
    """The live scorecard's files (prompt, schema, scorecard, research, thresholds document) and the parity fixture. With
    v11_candidate: only scorecard v11's candidate, from today's fitted v10 (scorecard_v11.candidate_config), with the golden
    answers' parity cases under v11 (scorecard_v11.as_v11_case), to scorecard_v11.CANDIDATE_DIR and v11_golden_parity.json;
    the live files stay as they are."""
    import scorecard_v11
    sc = scorecard.version(SCORECARD_VERSION)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    live_prompt = (HERE.parent / 'server' / 'prompts' / 'unified_company_ai_prompt.txt').read_text()
    # Since 2026-10-07 (the owner's go-ahead for the full re-ask) the live files are scorecard v11's: its main prompt
    # (v11m), the config made from the fitted v10 (scorecard_v11.candidate_config) and v11's parity cases.
    v11 = v11_candidate or scorecard_v11.ADOPTED
    main = scorecard.version('v11m' if v11 else MAIN_PROMPT_VERSION)
    if v11_candidate:
        out_dir = scorecard_v11.CANDIDATE_DIR
        fixture_path = scorecard_v11.PARITY_FIXTURE.parent / 'v11_golden_parity.json'
        out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'prompt.txt').write_text(main.rubric_template(live_prompt, summary_style=SUMMARY_STYLE))
    # The live research's setup (EmployerResearch.ts), kept in step; its parity fixture comes from export_research.py.
    import export_research
    if not v11_candidate:
        (out_dir / 'research.json').write_text(json.dumps(export_research.research_config(), indent=1, ensure_ascii=False) + '\n')
    (out_dir / 'schema.json').write_text(json.dumps(main.full_schema(search_first.COMPANY_AI_SCHEMA, cited=True), indent=1))

    candidates, _ = build_golden_dataset.load_candidates()
    by_key = {c['employer_key']: c for c in candidates}
    answers = rubric_eval.load_answers(Path(results_dir) / f'{PRACTICE_RUN}.jsonl', sc)
    keys = [k for k in answers if k in by_key]
    targets = {m: [by_key[k]['legacy']['scores'][m] for k in keys] for m in rubric_eval.METRICS}
    scorer = rubric_eval.Scorer([answers[k] for k in keys], targets, rb=sc, rules=False, log=lambda *_: None, fit_options=FIT_OPTIONS)

    config = {
        'promptVersion': PROMPT_VERSION, 'scorecardVersion': SCORECARD_VERSION, 'model': MODEL,
        'exportedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'fittedOn': {'practiceRun': PRACTICE_RUN, 'employers': len(keys)},
        'unknown': sc.UNKNOWN, 'sourceSuffix': sc.SOURCE_SUFFIX,
        'questions': {score: [question_json(q) for q in questions] for score, questions in sc.RUBRIC.items()},
        # Each question's words as the model was asked it (its ask and its levels' definitions), for finding the passage of
        # a cited item that an answer rests on (the citations drawer, server Citations.ts; the owner's ask, 2026-10-05).
        'citationCues': {q['key']: {'ask': q['ask'], 'levels': {level[0]: level[2] for level in q['levels'] if len(level) > 2 and level[2]}}
                         for questions in sc.RUBRIC.values() for q in questions},
        'shared': {score: [{'owner': owner, 'key': key} for owner, key in pairs] for score, pairs in sc.SHARED.items()},
        'numbers': {score: [{'key': key, 'scale': scale} for key, _, scale in items] for score, items in sc.NUMBERS.items()},
        'numberSource': sc.NUMBER_SOURCE,
        'lists': {score: [{'key': key, 'items': [name for name, _ in items], 'sign': sign} for key, _, items, sign in lists]
                  for score, lists in sc.LISTS.items()},
        'tags': sc.TAG_NAMES,
        'legalReset': sc.LEGAL_RESET,
        'uncitedLegalKey': 'legal_severity',
        'sentimentBands': [{'atLeast': bound, 'level': level} for bound, level in sc.SENTIMENT_BANDS],
        'reviewRating': sc.REVIEW_RATING,
        'penalties': [{'score': score, 'when': condition, 'take': factor, 'label': label,
                       'sizeTempered': sc.penalty_size_tempered(condition),
                       **({'gravityScaled': True} if sc.penalty_gravity_scaled(condition) else {}),
                       **({'cluster': 'legal'} if sc.in_legal_cluster(condition) else {})} for score, condition, factor, label in sc.PENALTIES],
        # How serious the most serious legal matter is (scorecard.GRAVITY): at these levels, the answers in `scales` count the
        # factor of their shortfall and the red flags marked gravityScaled take it of their share (named by flagWords).
        **({'gravity': {'question': sc.GRAVITY['question'], 'levels': [name for name, _ in sc.GRAVITY['levels']], 'factors': sc.GRAVITY['factors'],
                        'scales': sc.GRAVITY['scales'], 'flagWords': sc.GRAVITY['flag_words'], 'asked': bool(sc.GRAVITY.get('asked'))}}
           if getattr(sc, 'GRAVITY', None) else {}),
        # v6: questions code answers (not in the prompt); review pages weighed by kind and count; a mission area needing a
        # source other than the employer's own description; a staffing agency's or job board's impact answers; job
        # freedom read from the two questions it replaced.
        'codeAnswered': sorted(getattr(sc, 'CODE_ANSWERED', ()) or ()),
        **({'levelRenames': sc.LEVEL_RENAMES} if getattr(sc, 'LEVEL_RENAMES', None) else {}),
        **({'reviewEvidence': sc.REVIEW_EVIDENCE} if getattr(sc, 'REVIEW_EVIDENCE', None) else {}),
        **({'missionSources': sc.MISSION_SOURCES} if getattr(sc, 'MISSION_SOURCES', None) else {}),
        **({'agency': sc.AGENCY} if getattr(sc, 'AGENCY', None) else {}),
        **({'jobFreedomFrom': sc.JOB_FREEDOM_FROM} if any(q['key'] == 'job_freedom' for q in sc.RUBRIC['qualityOfLife']) else {}),
        **({'folds': {key: {'from': fold['from'], 'levels': [list(pair) for pair in fold['levels']]} for key, fold in sc.FOLDS.items()}}
           if getattr(sc, 'FOLDS', None) else {}),
        **({'toThemes': {old: {level: list(move) for level, move in moves.items()} for old, moves in sc.TO_THEMES.items()}}
           if getattr(sc, 'TO_THEMES', None) else {}),
        **({'reviewBands': [[key, ratings, [list(band) for band in bands], kept, kept_top] for key, ratings, bands, kept, kept_top in sc.REVIEW_BANDS]}
           if getattr(sc, 'REVIEW_BANDS', None) else {}),
        **({'themesFromReviews': True} if getattr(sc, 'THEMES_FROM_REVIEWS', False) else {}),
        # Review levels above the ordinary one that need a sub-rating behind them (scorecard.UNRATED_CAPS, 2026-10-04).
        **({'unratedCaps': sc.UNRATED_CAPS} if getattr(sc, 'UNRATED_CAPS', None) else {}),
        # A level one answer implies of another (scorecard.IMPLIED_LEVELS, 2026-10-04): profit-heavy or exploitative makes harm at least minor.
        **({'impliedLevels': sc.IMPLIED_LEVELS} if getattr(sc, 'IMPLIED_LEVELS', None) else {}),
        # One legal record (scorecard.LEGAL_CLUSTER): the largest shortfall among these questions counts in full, the others
        # alpha of theirs; of the red flags marked cluster 'legal', only the largest takes its share.
        **({'legalCluster': sc.LEGAL_CLUSTER} if sc.LEGAL_CLUSTER else {}),
        # An industry with recognised harms (scorecard.HARMFUL_INDUSTRY): these impact answers, when its area is harmful_industry.
        **({'harmfulIndustry': sc.HARMFUL_INDUSTRY} if getattr(sc, 'HARMFUL_INDUSTRY', None) else {}),
        # A big employer's exposure answers (lawsuits, enforcement, complaints, press) count t of their shortfall, and its
        # exposure red flags (sizeTempered) take t of their share: t by its organisation_size answer, 1 for the rest.
        'sizeTemper': {'question': 'organisation_size', 't': sc.SIZE_TEMPER, 'tempered': sc.SIZE_TEMPERED, 'temperedWith': sc.SIZE_TEMPERED_WITH},
        'floors': [{'score': score, 'when': condition, 'floor': floor} for score, condition, floor in sc.FLOORS],
        'lift': sc.LIFT, 'neutral': sc.NEUTRAL, 'trustAt': sc.TRUST_AT, 'limitedBelow': sc.LIMITED_BELOW,
        'maxTake': sc.MAX_TAKE, 'scoreFloor': sc.SCORE_FLOOR, 'ceilingKnee': sc.CEILING_KNEE,
        # v10 (2026-10-06): a monotone remap of each score, applied last (scorecard.REBALANCE).
        **({'rebalance': sc.REBALANCE} if getattr(sc, 'REBALANCE', None) else {}),
        # 8.27.0: where each score's bend reaches 100 (its best answers), and the range every score ends in.
        **({'ceilingTop': {m: round(v, 6) for m, v in scorer.tops.items()}, 'scoreRange': list(sc.SCORE_RANGE)} if getattr(sc, 'SCORE_RANGE', None) else {}),
        # Words for the scorecard breakdown in the UI (the questions' own wording; answers by their descriptions), and the
        # practice employers' average features (what the breakdown measured answers against before v5's reference).
        'labels': labels(sc),
        # v5: each question's ordinary answer and the ordinary numbers (a not-found answer counts as it, and the breakdown
        # measures every answer against it), and the questions whose goodness is multiplied by another's.
        'reference': {'questions': {k: v for k, v in (sc.REFERENCE or {}).items() if not isinstance(v, (int, float))},
                      'numbers': {k: v for k, v in (sc.REFERENCE or {}).items() if isinstance(v, (int, float))}},
        'scaledBy': sc.SCALED_BY,
        # Earlier versions whose stored answers this one scores as they are (the server re-scores them).
        'reads': sc.READS,
        # Serious findings take their share of the score above scoreFloor (v5), not a mapping onto scoreFloor-100.
        'findingsAboveFloor': sc.FINDINGS_ABOVE_FLOOR,
        # Time-bound questions: a cited answer whose source is dated before the window (years) isn't counted.
        'dateWindows': sc.DATE_WINDOWS,
        'checks': checks(sc),
        'relatedSources': RELATED_SOURCES,
        'featureMeans': {metric: [round(float(v), 6) for v in np.mean([sc.features(answers[k], metric) for k in keys], axis=0)] for metric in rubric_eval.METRICS},
        'points': {metric: {'intercept': float(scorer.weights[metric][0]), 'features': sc.feature_names(metric),
                            'weights': [float(w) for w in scorer.weights[metric][1:]]} for metric in rubric_eval.METRICS},
        'stretch': {metric: {'fittedMean': float(mean), 'factor': float(factor), 'targetMean': float(target)}
                    for metric, (mean, factor, target) in scorer.stretch.items()},
    }
    if v11:
        config = scorecard_v11.candidate_config(config)
        if not v11_candidate:
            # Live, v11's answers keep prompt 8.0's version: the server's prompt gate, its scorecard check and the batch
            # runner's published prompts all read it; the scorecard version (v11) tells the two scorecards apart.
            config['promptVersion'] = PROMPT_VERSION
    (out_dir / 'scorecard.json').write_text(json.dumps(config, indent=1))
    if not v11_candidate:
        THRESHOLDS_DOC.write_text(thresholds_document(config))

    # Golden answers with Python's scores, for the server's parity test.
    rows = search_first.latest_rows(Path(results_dir) / f'{GOLDEN_RUN}.jsonl')
    cases = []
    for key, row in rows.items():
        text = row.get('text') or ''
        if search_first.is_unidentified(text):
            continue
        try:
            raw = json.loads(text)['rubric']
        except (ValueError, KeyError):
            continue
        count = rubric_eval.evidence_count(row.get('evidence'))
        gated, dropped = sc.gate(raw, count)
        scores = scorer.scores_p1(gated)
        cases.append({'employer': row.get('name', key), 'evidenceCount': count, 'rubric': raw,
                      'expected': {'audit': scores['audit'], 'impact': scores['impact'], 'qualityOfLife': scores['qualityOfLife'],
                                   'auditLimited': bool(scores.get('audit_limited')), 'qualityOfLifeLimited': bool(scores.get('qualityOfLife_limited')),
                                   'penalties': scores['penalties'], 'dropped': dropped}})
        if len(cases) >= 40:
            break
    # The seriousness meter (scorecard.GRAVITY): golden answers with a serious or moderate legal matter, scored again as a
    # technical matter and as a dispute with another company (lighter matter, lighter red flags, the impact floor).
    if getattr(sc, 'GRAVITY', None):
        extra = []
        for case in cases:
            if (case['rubric'].get('audit') or {}).get('legal_severity') not in ('serious', 'moderate') or len(extra) >= 8:
                continue
            for level in ('technical', 'business_dispute'):
                raw = copy.deepcopy(case['rubric'])
                raw['audit'][sc.GRAVITY['question']] = level
                gated, dropped = sc.gate(raw, case['evidenceCount'])
                scores = scorer.scores_p1(gated)
                extra.append({'employer': f"{case['employer']} ({level})", 'evidenceCount': case['evidenceCount'], 'rubric': raw,
                              'expected': {'audit': scores['audit'], 'impact': scores['impact'], 'qualityOfLife': scores['qualityOfLife'],
                                           'auditLimited': bool(scores.get('audit_limited')), 'qualityOfLifeLimited': bool(scores.get('qualityOfLife_limited')),
                                           'penalties': scores['penalties'], 'dropped': dropped}})
        cases += extra
    # v6's rules that read the evidence (review pages and their counts, the employer's own site, registers, dates from an
    # undated item's text) and whether it's a staffing agency or job board: published employers' answers with their
    # prompts' evidence, scored on a fixed day (the time windows).
    evidence = evidence_cases(sc, scorer) if getattr(sc, 'REVIEW_EVIDENCE', None) else []
    if v11:
        # Under v11: the golden answers as v11 answers; the evidence cases (v10's mission and agency rules) come from v11's
        # published answers once there are some.
        cases, evidence = [scorecard_v11.as_v11_case(case, sc, scorer) for case in cases], []
    if fixture_path:
        Path(fixture_path).parent.mkdir(parents=True, exist_ok=True)
        Path(fixture_path).write_text(json.dumps({'promptVersion': PROMPT_VERSION, 'cases': cases, 'evidenceToday': EVIDENCE_TODAY.isoformat(),
                                                  'evidenceCases': evidence}, indent=1))
    print(f"Wrote {out_dir}/prompt.txt, schema.json{'' if v11_candidate else ', research.json'} and scorecard.json (points fitted on {len(keys)} practice employers)"
          + (f'; {len(cases)} parity cases to {fixture_path}' if fixture_path else ''))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default=str(HERE.parent / 'server' / 'prompts' / 'company_ai_v8'))
    parser.add_argument('--fixture', default=str(HERE.parent / 'server' / 'src' / 'searching' / 'scorecard' / 'v8_parity.json'))
    parser.add_argument('--results', default=str(HERE / 'search_first_results'))
    parser.add_argument('--v11-candidate', action='store_true', help="only scorecard v11's candidate files (the live ones stay)")
    args = parser.parse_args()
    export(args.out, args.fixture, args.results, v11_candidate=args.v11_candidate)
