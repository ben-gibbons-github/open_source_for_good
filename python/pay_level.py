"""An employer's pay against the market, from its own US job ads that post pay: the scorecard's `compensation` answer.

The user's call (2026-10-02): "always take the real salary if that data exists, otherwise, we compare our estimated salary
with the model's output. If they differ, then we double check." The model's compensation answer ("pay against the market
for this kind of work") was the least supported: none of 59 large employers' answers was backed by its cited source, as
the model read an employee rating ("4.0/5 for pay") or a wage case as a comparison with the market
(experiments/2026-10-02_compensation_from_pay_data.ipynb). So:

- **Measured** (MIN_JOBS or more usable ads): the level comes from the median of posted / market pay over them (LEVELS),
  and the answer is set to it whatever the model said, citing a "Pay data" evidence item the research step adds.
- **Otherwise**, our estimate's level (that ratio pulled toward 1 by n / (n + SHRINK), as the salary estimates scale a
  job's estimate; 1 when no ad posts pay) is compared with the model's answer. An answer at another level is checked
  against its cited source, strictly: when the source doesn't compare this employer's pay with the market, the answer
  becomes `unknown` (python/ai_batch.py). 8.27.0 made every unmeasured answer `unknown`; the owner reverted that in
  8.28.0: "We can back things up with our own data, but it's good to use gemini / the web too".

A job's market pay is python/salary_estimate.py's: its title's occupation (O*NET), that occupation's wages in its state
(BLS OEWS), at the percentile for its seniority. Usable ads: US-dollar pay the employer posted (never another site's
estimate), from MIN_WAGE to MAX_HOURLY an hour, an occupation matched with confidence, and not sales work (posted pay
leaves out commission) or a commission-only ad. A staffing agency's or job board's ads are other employers' jobs: they're
never measured (employer_names.middleman_names, AGENCY_NAME).

    python3 python/pay_level.py "state of illinois" kyndryl     # the measures, with the ads behind them
"""
from __future__ import annotations

import datetime
import hashlib
import json
import random
import re
import sqlite3
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
INDEX_DB = HERE.parent / 'server' / 'cache' / 'search_index.sqlite'
JOBS_DB = HERE.parent / 'server' / 'cache' / 'scraped_jobs.sqlite'
SITE = 'https://jobsearchforgood.com/'
METHOD_URL = SITE + 'legal#estimated-pay'

MIN_JOBS = 5            # usable ads for a measure (experiments/2026-10-02_pay_level_rule.ipynb)
SHRINK = 2.0            # our estimate below MIN_JOBS: the ratio pulled toward 1 by n / (n + SHRINK)
PER_EMPLOYER = 400      # ads read per employer (its first in the search index)
MAX_HOURLY = 500.0      # posted pay above this an hour is a parsing error at the source
SALES = '41-'           # SOC major group 41, sales and related: posted pay is base pay without commission
COMMISSION_ONLY = re.compile(r'\b(commission[- ]only|100\s?% commission|straight commission|paid (solely|only) (on|by) commission)\b', re.I)
# Safeguards (experiments/2026-10-02_pay_level_rule.ipynb): an ad paying under MIN_RATIO or over MAX_RATIO of its market pay
# almost always has a title matched to the wrong occupation (American Greetings' part-time merchandisers matched an office
# occupation at 0.3) and is left out; so is a pay range one employer posts on BOILERPLATE_SHARE of its ads across 3 or more
# occupations (J.P. Morgan's $61k-$101k on lead software engineers): a default, not the job's pay. When fewer than
# MIN_KEPT_SHARE of an employer's ads with pay are left, there's no measure.
MIN_RATIO, MAX_RATIO = 0.5, 2.0
BOILERPLATE_SHARE = 0.3
MIN_KEPT_SHARE = 0.5
# Posted / market pay, its median over the usable ads: the level it measures (the top band first). A level only when the
# ads show it clearly: CONFIDENCE of the medians of DRAWS resamples of them fall in its band. Two random halves of one
# employer's ads then agree on the level 85-90% of the time (as often as the model agrees with itself), against 52-64%
# for any median in narrower bands; about 20% of employers get one.
LEVELS = [(1.50, 'way_above_market'), (1.20, 'above_market'), (0.85, 'at_market'), (0.0, 'below_market')]
LEVEL_WORDS = {'way_above_market': 'well above market', 'above_market': 'above market', 'at_market': 'at market', 'below_market': 'below market'}
CONFIDENCE, DRAWS = 0.8, 200
CITED_LEVELS = {'way_above_market', 'above_market', 'below_market', 'exploitative'}   # the levels that need a source
SECTION = "Pay data (measured by this site from the employer's own job ads)"
# The first 3.8 Flash answers with the item (2026-10-02) credited it to "independent compensation benchmarks": it's ours.
SECTION_NOTE = ('This item compares the pay in this employer\'s own US job ads with the market pay for the same work: answer '
                '`compensation` from it. In a summary, attribute it to this site\'s comparison of the employer\'s job-ad pay with '
                'U.S. Bureau of Labor Statistics wages: it is not an independent benchmark, survey or evaluation.')

_estimator = None


def estimator():
    global _estimator
    if _estimator is None:
        import salary_estimate
        _estimator = salary_estimate.Estimator()
    return _estimator


# OEWS publishes only annual wages for occupations worked in a school year or similar (teachers, teaching assistants):
# their hourly market figure would be the year over 2,080 hours, too low for an ad paying by the hour (a paraprofessional
# at $21 an hour works ~1,300 hours, not 2,080). Such ads are left out of the measure (8.25.8, with KNOWN_TITLES).
HOURLY_PERIODS = ('hour', 'day', 'week')


# A measure sets the answer as a fact, so it counts only ads whose occupation is clear (8.25.9): not a match on a generic
# word (Pep Boys' "Technician, A" matched "technician", Radiologic Technologists; "Advisor, Customer Service" matched
# "advisor", Educational Counselors; GPM's "Assistant Manager - Store" matched "assistant", Secretaries), nor on a title
# O*NET lists under occupations whose pay differs by more than AMBIGUOUS_SPREAD (BoxLunch's every "Store Manager" priced as
# General and Operations Managers). On posted-pay jobs these were the matches with the most large errors
# (experiments/2026-10-05_pay_measure_clear_occupations.ipynb). Other similarity matches are noisier but not biased: kept.
GENERIC_TITLES = {'technician', 'advisor', 'adviser', 'associate', 'specialist', 'assistant', 'manager', 'mechanic', 'driver', 'operator',
                  'coordinator', 'representative', 'consultant', 'analyst', 'administrator', 'officer', 'agent', 'clerk', 'worker',
                  'supervisor', 'lead', 'helper', 'attendant', 'inspector', 'engineer', 'designer', 'director', 'executive', 'partner',
                  'member', 'team member', 'crew member', 'crew', 'staff', 'professional', 'trainee', 'apprentice', 'aide', 'teacher'}
AMBIGUOUS_SPREAD = 1.5


def reliable_match(est):
    if est.get('how') == 'known':
        return True
    matched = est.get('matched_title') or ''
    if matched in GENERIC_TITLES:
        return False
    wages = estimator().wages
    medians = [m for soc in estimator().titles.choices.get(matched, ()) for m in [annual_median(wages, soc)] if m]
    return not medians or max(medians) <= AMBIGUOUS_SPREAD * min(medians)


def annual_median(wages, soc):
    row = wages.national.get(soc)
    if row is None:
        return None
    value = row.A_MEDIAN if row.A_MEDIAN == row.A_MEDIAN else row.H_MEDIAN * 2080
    return value if value == value else None


def annual_only(soc):
    row = estimator().wages.national.get(soc) if soc else None
    return row is not None and row.H_MEDIAN != row.H_MEDIAN   # NaN: no hourly wage published


def level_of(ratio):
    return next(level for bound, level in LEVELS if ratio >= bound)


def clear_level(ratios, key=''):
    """The level the ratios show clearly (CONFIDENCE of DRAWS resampled medians in one band), else None. Seeded by the
    employer's key, so a measure doesn't change between runs over the same ads."""
    rng = random.Random(int(hashlib.md5(key.encode()).hexdigest()[:8], 16))
    counts = {}
    for _ in range(DRAWS):
        level = level_of(statistics.median(rng.choices(ratios, k=len(ratios))))
        counts[level] = counts.get(level, 0) + 1
    level, n = max(counts.items(), key=lambda kv: kv[1])
    return level if n >= CONFIDENCE * DRAWS else None


def is_middleman(name):
    import employer_names as en
    return en.fold_name(name) in en.middleman_names() or bool(en.AGENCY_NAME.search(name or '') and not en.NOT_AGENCY.search(name or ''))


def posted_ads(keys, index=None, jobs=None):
    """{key: [ad]} for each employer: its US-dollar ads with pay the employer posted ({'title', 'location', 'meta', 'hourly'})."""
    import salary_estimate as se
    index = index or sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
    jobs = jobs or sqlite3.connect(f'file:{JOBS_DB}?mode=ro', uri=True, timeout=60)
    components = dict(index.execute('SELECT id, name FROM components'))
    out = {}
    for key in keys:
        by_component = {}
        for component_id, job_key in index.execute('SELECT component_id, job_key FROM jobs WHERE employer_key = ? AND dup = 0 LIMIT ?', (key, PER_EMPLOYER)):
            by_component.setdefault(components.get(component_id), []).append(job_key)
        ads = []
        for component, job_keys in by_component.items():
            for start in range(0, len(job_keys), 500):
                chunk = job_keys[start:start + 500]
                rows = jobs.execute(f"SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key IN ({','.join('?' * len(chunk))}) "
                                    "AND json_extract(payload_json, '$.salary_currency') = 'USD' "
                                    "AND json_extract(payload_json, '$.salary_source') IN ('posted', 'description')", (component, *chunk))
                for (payload,) in rows:
                    job = json.loads(payload)
                    low, high, period = job.get('salary_min'), job.get('salary_max'), job.get('salary_period')
                    if period not in se.PERIOD_HOURS or not (low or high) or COMMISSION_ONLY.search(job.get('description') or ''):
                        continue
                    hourly = ((low + high) / 2 if low and high else (low or high)) / se.PERIOD_HOURS[period]
                    if se.MIN_WAGE <= hourly <= MAX_HOURLY:
                        ads.append({'title': job.get('name') or '', 'location': job.get('location') or '', 'meta': job.get('meta') or [],
                                    'hourly': hourly, 'pay': (low, high, period)})
        out[key] = ads
    return out


def measure(employers, index=None, jobs=None):
    """employers: {key: name}. {key: {'jobs', 'ratio', 'level' (MIN_JOBS+ usable ads, else None), 'estimate' (our
    estimate's level), 'ads' (the usable ones, with their market pay)}}; a middleman gets no measure."""
    names = dict(employers)
    ads = posted_ads([key for key, name in names.items() if not is_middleman(name)], index, jobs)
    flat = [(key, ad) for key, items in ads.items() for ad in items]
    estimates = estimator().estimate([ad for _, ad in flat], known_titles=True) if flat else []
    matched = {}
    for (key, ad), est in zip(flat, estimates):
        if ad['pay'][2] in HOURLY_PERIODS and annual_only(est.get('soc')):
            continue   # a school-year occupation: no hourly market figure to set an hourly ad against
        if est.get('hour_mid') and est.get('us') and not str(est.get('soc') or '').startswith(SALES) and reliable_match(est):
            matched.setdefault(key, []).append({**ad, 'market': est['hour_mid'], 'occupation': est.get('occupation', ''), 'ratio': ad['hourly'] / est['hour_mid']})
    out = {}
    for key in names:
        items, left_out = usable(matched.get(key, []))
        n = len(items)
        ratio = statistics.median(item['ratio'] for item in items) if items else 1.0
        trusted = n >= MIN_JOBS and n >= MIN_KEPT_SHARE * len(matched.get(key, []))
        shrunk = 1 + (ratio - 1) * n / (n + SHRINK)
        out[key] = {'jobs': n, 'ratio': ratio, 'level': clear_level([item['ratio'] for item in items], key) if trusted else None,
                    'estimate': level_of(shrunk) if n else 'at_market',
                    'middleman': key not in ads, 'ads': items, 'left out': left_out}
    return out


def usable(items):
    """(the ads a measure can use, {why: how many were left out}): no boilerplate pay range, no likely occupation mismatch."""
    left_out = {'boilerplate pay': 0, 'occupation mismatch': 0}
    by_pay = {}
    for item in items:
        by_pay.setdefault(item['pay'], []).append(item)
    boilerplate = {pay for pay, group in by_pay.items()
                   if len(group) >= BOILERPLATE_SHARE * len(items) and len({item['occupation'] for item in group}) >= 3}
    kept = []
    for item in items:
        if item['pay'] in boilerplate:
            left_out['boilerplate pay'] += 1
        elif not MIN_RATIO <= item['ratio'] <= MAX_RATIO:
            left_out['occupation mismatch'] += 1
        else:
            kept.append(item)
    return kept, left_out


def evidence_text(measured, today=None):
    """The evidence line's text (after "[n] domain, date: ")."""
    ratio, n = measured['ratio'], measured['jobs']
    gap = round(abs(ratio - 1) * 100)
    how = 'the same as' if gap == 0 else f"{gap}% {'above' if ratio > 1 else 'below'}"
    return (f"Pay against the market: {LEVEL_WORDS[measured['level']]} — measured from {n} of this employer's US job ads that post pay: the median ad pays {how} the "
            f"market pay for the same occupation, state and seniority (U.S. Bureau of Labor Statistics wage data, May 2025; sales "
            f"jobs, whose posted pay leaves out commission, aren't counted) <{METHOD_URL}>")


def add_evidence(prompt, measured, today=None):
    """The prompt with the measure as its last numbered evidence item, under its own section: (prompt, the item's number).
    Unchanged (and None) when there's no measure or the prompt has no research evidence."""
    import claim_check
    if not measured or not measured.get('level') or '## Research evidence' not in prompt:
        return prompt, None
    n = max(claim_check.evidence_items(prompt), default=0) + 1
    day = (today or datetime.date.today()).isoformat()
    return prompt.rstrip() + f"\n\n### {SECTION}\n{SECTION_NOTE}\n[{n}] {SITE.split('//')[1].rstrip('/')}, {day}: {evidence_text(measured)}\n", n


def pay_item(prompt):
    """(the number of the prompt's pay-data item, the level it states), or (None, None)."""
    import claim_check
    for n, item in claim_check.evidence_items(prompt).items():
        if item['section'] == SECTION:
            stated = item['text'].split(' — ')[0].removeprefix('Pay against the market: ')
            level = next((name for name, words in LEVEL_WORDS.items() if words == stated), None)
            if level:
                return n, level
    return None, None


# Pay levels from lowest to highest: the higher of our measure and the model's checked level stands (the owner, 2026-10-06).
RANK = {'exploitative': 0, 'below_market': 1, 'at_market': 2, 'above_market': 3, 'way_above_market': 4}


def apply(answer_text, prompt, measured):
    """What the rule does to an answer: (answer text, what happened). A prompt with a pay item: compensation set to the
    level that item states, citing it ('set', or 'agreed' when the model gave it), unless the model's cited level is
    higher: then 'check higher', and the higher level stands only if its source holds up (double_check_claim; else
    set_measured). Otherwise 'check' when the model's cited level differs from our estimate's (`measured`'s), else
    'agreed', 'unknown' or 'no answer'. (The owner, 2026-10-06: "use whichever rating is higher, the AI model or our salary
    data calculations".)"""
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, 'no answer'
    qol = (answer.get('rubric') or {}).get('qualityOfLife')
    if not isinstance(qol, dict):
        return answer_text, 'no answer'
    given = qol.get('compensation')
    item, level = pay_item(prompt)
    if item:
        if given == level and qol.get('compensation_source') == item:
            return with_percent(answer_text, prompt), 'agreed'
        if given in CITED_LEVELS and RANK.get(given, -1) > RANK.get(level, -1) and isinstance(qol.get('compensation_source'), int):
            return answer_text, 'check higher'
        return set_measured(answer_text, prompt), 'set'
    if given in (None, 'unknown'):
        return answer_text, 'unknown'
    ours = (measured or {}).get('estimate') or 'at_market'
    if given in CITED_LEVELS and given != ours:
        return answer_text, 'check'
    return answer_text, 'agreed'


def set_measured(answer_text, prompt):
    """The answer with compensation set to the level the prompt's pay item states, citing it (unchanged without one)."""
    item, level = pay_item(prompt)
    answer = json.loads(answer_text)
    qol = (answer.get('rubric') or {}).get('qualityOfLife')
    if not item or not isinstance(qol, dict):
        return answer_text
    qol['compensation'], qol['compensation_source'] = level, item
    return with_percent(json.dumps(answer, ensure_ascii=False), prompt)


def stated_percent(prompt):
    """The percent above (+) or below (-) market pay the prompt's pay item states, else None (number_levels.pay_percent_stated)."""
    import claim_check
    import number_levels
    item, _ = pay_item(prompt)
    return number_levels.pay_percent_stated(claim_check.evidence_items(prompt)[item]['text']) if item else None


def with_percent(answer_text, prompt):
    """9.92.0 (numbers first): an answer whose compensation cites the pay item stores the item's figure beside it
    (`pay_vs_market_pct`, the median ad's pay against market pay in percent), which the tray shows with the level's band."""
    item, _ = pay_item(prompt)
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text
    qol = (answer.get('rubric') or {}).get('qualityOfLife')
    if not item or not isinstance(qol, dict) or qol.get('compensation_source') != item:
        return answer_text
    pct = stated_percent(prompt)
    if pct is None or qol.get('pay_vs_market_pct') == pct:
        return answer_text
    qol['pay_vs_market_pct'] = pct
    return json.dumps(answer, ensure_ascii=False)


CLAIMS = {
    'way_above_market': 'it pays at the top of the market for this kind of work',
    'above_market': 'it pays above the market rate for this kind of work',
    'below_market': 'it pays below the market rate for this kind of work',
    'exploitative': 'its pay is exploitative: unpaid work, withheld pay or poverty wages',
}


def double_check_claim(answer_text):
    """The compensation answer as a claim for claim_check, in its strict mode: supported only by a source that compares
    this employer's pay with what others pay for the same work (an employee rating of pay isn't one), or, for
    `exploitative`, one that reports unpaid work, withheld pay or poverty wages. None without a cited answer."""
    qol = (json.loads(answer_text).get('rubric') or {}).get('qualityOfLife') or {}
    level, source = qol.get('compensation'), qol.get('compensation_source')
    if level not in CLAIMS or not isinstance(source, int):
        return None
    comparison = ('' if level == 'exploitative' else
                  ', compared with what other employers pay for the same work (what employees say about their own pay, such as a '
                  'rating of pay and benefits, "the pay is low" or "paid well", is not such a comparison, and nor is a single salary figure)')
    return {'kind': 'answer', 'score': 'qualityOfLife', 'key': 'compensation', 'severity': 'low', 'mode': 'strict',
            'claim': f'Pay against the market: {CLAIMS[level]}{comparison}', 'cited': [source], 'window': None}


if __name__ == '__main__':
    import sys
    keys = [k.lower() for k in sys.argv[1:]]
    index = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
    names = {k: (index.execute('SELECT name FROM employers WHERE employer_key = ?', (k,)).fetchone() or [k])[0] for k in keys}
    for key, m in measure(names, index).items():
        print(f"{names[key]}: {m['jobs']} usable ads, ratio {m['ratio']:.2f}, level {m['level']}, our estimate {m['estimate']}"
              + (' (a middleman: not measured)' if m['middleman'] else ''))
        for ad in sorted(m['ads'], key=lambda a: a['ratio'])[:: max(1, len(m['ads']) // 8)]:
            print(f"    {ad['ratio']:.2f}  ${ad['hourly']:.2f}/h vs ${ad['market']:.2f}/h  {ad['title'][:60]}  ({ad['occupation'][:50]})")
