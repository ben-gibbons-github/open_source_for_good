"""Employer scores with no language model: facts from public records, our own jobs data, and numbers and keywords
pattern-matched out of the search evidence. A baseline to compare the Flash-Lite scorecard against.

    parse_evidence(text)            the numbered search results, by section
    review_numbers(items, name, location)   overall rating, review count, % recommend, % CEO approval, sub-ratings
    risk_hits(items)                 which kinds of trouble the risk results mention (lawsuits, enforcement, fraud...)
    structured(record, cache)        SEC (industry code, bankruptcy, restatements) and IRS 990 (nonprofit, category, finances)
    jobs_info(keys)                  per employer, from our job index: job count, remote share, posted-pay share, pay vs market
    score(...)                       audit / quality of life / impact, each with its reasons and a "limited information" flag
"""
import json
import re
import sqlite3
from pathlib import Path

import numpy as np

# ── Evidence ─────────────────────────────────────────────────────────────────────────────────────
ITEM = re.compile(r'^\[(\d+)\]\s+([^,:\s]+)(?:,\s*(\d{4}-\d{2}-\d{2}))?:\s*(.*)$')


def parse_evidence(evidence):
    """[{'n', 'domain', 'date', 'title', 'text', 'section'}] from a search_first evidence block."""
    items, section = [], ''
    for line in (evidence or '').split('\n'):
        if line.startswith('### '):
            section = line[4:].strip()
            continue
        match = ITEM.match(line)
        if match:
            title, _, text = match.group(4).partition(' — ')
            items.append({'n': int(match.group(1)), 'domain': match.group(2), 'date': match.group(3) or '', 'title': title, 'text': text, 'section': section})
    return items


REVIEWS, RISKS, IDENTITY, IMPACT = 'Employee reviews and workplace', 'Lawsuits, layoffs and controversies', 'What the employer is', 'Mission and real-world impact'
SUB_RATINGS = {
    'work_life_balance': r'work[\s/-]*life balance', 'pay_benefits': r'(?:compensation|pay)\s*(?:and|&)\s*benefits',
    'job_security': r'job security(?:\s*(?:and|&)\s*advancement)?', 'management': r'(?:senior\s+)?management',
    'culture': r'culture(?:\s*(?:and|&)\s*values)?', 'career': r'career opportunities',
}
RATING_PATTERNS = [
    re.compile(r'reviews?\s+(?P<rating>[1-5]\.\d)\s+(?P<rec>\d{1,3})% would recommend(?: to a friend)?\s*\((?P<count>[\d,]+) total reviews?\)', re.I),  # Glassdoor
    re.compile(r'(?:reviews overview\s+)?(?P<rating>[1-5]\.\d)\s+(?P<count>[\d,]+)\s+ratings', re.I),                                        # SEEK
    re.compile(r'overall rating\s+(?P<rating>[1-5]\.\d)\s+based on\s+(?P<count>[\d,]+)\s+reviews', re.I),                                  # Indeed
    re.compile(r'\brating\s+(?P<rating>[1-5]\.\d)\s*\((?P<count>[\d,]+)\)', re.I),                                                            # Indeed topic pages
    re.compile(r'(?P<rating>[1-5]\.\d)\s*(?:out of 5|/\s?5)(?:\s*stars?)?', re.I),
    re.compile(r'(?:rated|rating of|overall rating)\s+(?P<rating>[1-5]\.\d)', re.I),
    re.compile(r'(?P<rating>[1-5]\.\d)\s*(?:★|stars?)\b', re.I),
    re.compile(r'\breviews\s+(?P<rating>[1-5]\.\d)(?=\s)', re.I),                                                                           # "Reviews 1.0 ..."
]
COUNT = re.compile(r'\(?(\d[\d,]{0,7})\s+(?:total\s+)?(?:reviews?|ratings)\)?', re.I)
RECOMMEND = re.compile(r'(\d{1,3})%\s+(?:of employees\s+)?would recommend', re.I)
CEO = re.compile(r'(\d{1,3})%\s+approve of (?:the\s+)?CEO', re.I)
ORG_TAIL = re.compile(r'\s*(reviews?|employee|employees|company|careers?|jobs|salaries|inc\.?|llc|ltd|\||-|–|:|\(|$)', re.I)


def _tight(title, name):
    """The review page is about this employer, not a namesake: its name is followed by 'Reviews', 'company', '|' or the
    end ("Community Vision, Capital and Consulting Reviews" is someone else)."""
    match = re.search(rf'(?<!\w){re.escape(name)}(?!\w)', title, re.I)
    return bool(match) and bool(ORG_TAIL.match(title[match.end():]))


def review_numbers(items, name, location=''):
    """The review numbers from the review site with the most reviews among pages tightly about this employer (else any
    page naming it): {'rating', 'count', 'recommend', 'ceo', 'sub': {...}, 'source': n} or {} when none."""
    country_domain = '.au' if re.search(r'australia|\b(nsw|vic|qld|wa|sa|act|nt|tas)\b|perth|sydney|melbourne|brisbane', location or '', re.I) else ''
    best = None
    for item in items:
        text = f"{item['title']} {item['text']}"
        found = None
        for pattern in RATING_PATTERNS:
            m = pattern.search(text)
            if m:
                found = m
                break
        if not found:
            continue
        rating = float(found.group('rating'))
        count = found.groupdict().get('count')
        if not count:
            c = COUNT.search(text)
            count = c.group(1) if c else None
        digits = re.sub(r'\D', '', count or '')
        count = int(digits) if digits else None
        rec = found.groupdict().get('rec') or (RECOMMEND.search(text).group(1) if RECOMMEND.search(text) else None)
        ceo = CEO.search(text)
        sub = {}
        for key, label in SUB_RATINGS.items():
            m = re.search(rf'([1-5]\.\d)\s*{label}', text, re.I) or re.search(rf'{label}\s*[:\-]?\s*([1-5]\.\d)', text, re.I)
            if m:
                sub[key] = float(m.group(1))
        candidate = {'rating': rating, 'count': count, 'recommend': int(rec) if rec else None, 'ceo': int(ceo.group(1)) if ceo else None,
                     'sub': sub, 'source': item['n'], 'domain': item['domain'], 'tight': _tight(item['title'], name)}
        rank = (candidate['tight'], country_domain and item['domain'].endswith(country_domain), count or 0)
        if best is None or rank > best[0]:
            best = (rank, candidate)
    return best[1] if best else {}


RISK_WORDS = {
    'criminal_or_fraud': r'\b(fraud|indict\w*|criminal|charged with|pleaded guilty|convicted|embezzl\w*|kickback)\b',
    'enforcement': r'\b(OSHA|EEOC|NLRB|Department of Labor|attorney general|FTC|consent (?:order|decree)|fined|penalt(?:y|ies)|citations?|cited for|violations?)\b',
    'lawsuit': r'\b(lawsuits?|sued|suing|class[- ]action|settle(?:d|ment)|verdict|litigation|complaint filed|alleg\w+)\b',
    'financial_distress': r'\b(bankrupt\w*|chapter 11|insolven\w*|going concern|receivership|default(?:ed)? on)\b',
    'layoffs': r'\b(layoffs?|laid off|job cuts|WARN notice|mass redundanc\w*|closing (?:its|the) doors|shut(?:s|ting)? down)\b',
    'data_breach': r'\b(data breach\w*|ransomware|cyber ?attack\w*|hack(?:ed|ers?)|exposed (?:the )?(?:personal|patient) data)\b',
    'worker_harm': r'\b(wage theft|unpaid wages|back wages|unpaid overtime|harass\w*|discriminat\w*|retaliat\w*|unsafe|fatalit\w*|worker (?:death|injur\w*))\b',
}
NEGATED = re.compile(r'\b(no|without|free of|not (?:found|aware of)|zero)\s+(?:known\s+|public\s+|reported\s+)?(lawsuits?|violations?|layoffs?|breach\w*|penalt\w+|fines?)', re.I)


def risk_hits(items, since='2016'):
    """{kind: [evidence numbers]} for the kinds of trouble the risk results mention (a result dated before `since`
    doesn't count). Keywords only: a result about someone else's lawsuit counts too; that's this baseline's weakness."""
    hits = {kind: [] for kind in RISK_WORDS}
    for item in items:
        if item['section'] != RISKS or (item['date'] and item['date'][:4] < since):
            continue
        text = NEGATED.sub(' ', f"{item['title']} {item['text']}")
        for kind, pattern in RISK_WORDS.items():
            if re.search(pattern, text, re.I):
                hits[kind].append(item['n'])
    return hits


# ── Public records (cached by public_records.py) ─────────────────────────────────────────────────
HARMFUL_SIC = {'3480': 'ordnance and accessories', '3482': 'small arms ammunition', '3483': 'ammunition', '3484': 'small arms',
               '3489': 'ordnance', '3760': 'guided missiles and space vehicles', '3761': 'guided missiles', '3795': 'tanks and tank components',
               '2111': 'cigarettes', '2100': 'tobacco products', '7990': 'gambling and amusement', '7993': 'coin-operated amusement',
               '1311': 'crude petroleum and natural gas', '1221': 'coal mining', '1222': 'coal mining', '2911': 'petroleum refining',
               '6141': 'personal credit institutions'}
NTEE_MISSION = {'B': 'education', 'C': 'environment', 'E': 'health', 'F': 'mental health', 'G': 'disease and disorders', 'H': 'medical research',
                'I': 'crime and legal', 'J': 'employment', 'K': 'food and agriculture', 'L': 'housing', 'M': 'public safety', 'O': 'youth development',
                'P': 'human services', 'Q': 'international', 'R': 'civil rights', 'S': 'community improvement', 'U': 'science', 'A': 'arts and culture',
                'D': 'animal welfare', 'W': 'public benefit'}


def structured(record, cache, cache_dir):
    """SEC and IRS 990 facts read from the public-records cache (as public_records.sec / propublica find them); nothing is fetched."""
    import public_records as pr
    out = {}
    employer = pr.norm(record['inputs'].get('company') or record['name'])
    cik = pr._sec_companies(cache_dir).get(employer)
    if cik:
        data = cache.get(['sec-submissions', cik]) or {}
        recent = (data.get('filings') or {}).get('recent') or {}
        filings = [dict(zip(recent.keys(), values)) for values in zip(*recent.values())] if recent else []
        filings = [f for f in filings if str(f.get('filingDate', '')) >= '2021']
        items = [str(f.get('items') or '') for f in filings if f.get('form') == '8-K']
        out['sec'] = {'sic': str(data.get('sic') or ''), 'industry': data.get('sicDescription', ''), 'bankruptcy': any('1.03' in i for i in items),
                      'restatement': any('4.02' in i for i in items), 'late_filings': sum(str(f.get('form', '')).startswith('NT ') for f in filings)}
    found = cache.get(['propublica-search', {'q': pr.clean_name(record['inputs'].get('company') or record['name'])}]) or {}
    orgs = [o for o in found.get('organizations') or [] if pr.norm(o.get('name', '')) == employer]
    if not orgs:
        longer = [o for o in found.get('organizations') or [] if pr.norm(o.get('name', '')).startswith(employer + ' ')]
        orgs = longer if len(longer) == 1 else []
    if len(orgs) == 1:
        detail = cache.get(['propublica-org', orgs[0]['ein']]) or {}
        org = detail.get('organization') or {}
        latest = (detail.get('filings_with_data') or [{}])[0]
        num = lambda k: float(latest.get(k) or 0)
        out['nonprofit'] = {'ntee': org.get('ntee_code') or '', 'charity': org.get('subsection_code') == 3, 'revenue': num('totrevenue'),
                            'expenses': num('totfuncexpns'), 'assets': num('totassetsend'), 'liabilities': num('totliabend')}
    return out


# ── Our jobs data (the search index + the jobs database, read-only) ──────────────────────────────
def jobs_info(employer_keys, index_db, jobs_db, estimator=None, max_jobs=60):
    """Per employer key: job count and remote share from the search index; for up to max_jobs of its jobs, the share
    that post pay and (with a salary_estimate.Estimator) posted pay against the public-data estimate."""
    idx = sqlite3.connect(f'file:{index_db}?mode=ro', uri=True, timeout=60)
    jobs = sqlite3.connect(f'file:{jobs_db}?mode=ro', uri=True, timeout=60)
    components = dict(idx.execute('SELECT id, name FROM components').fetchall())
    out = {}
    for key in employer_keys:
        row = idx.execute('SELECT job_count, remote_count, hybrid_count, onsite_count FROM employers WHERE employer_key = ?', (key,)).fetchone()
        refs = idx.execute('SELECT component_id, job_key FROM jobs WHERE employer_key = ? LIMIT ?', (key, max_jobs)).fetchall()
        payloads = []
        for component_id, job_key in refs:
            got = jobs.execute('SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?', (components.get(component_id), job_key)).fetchone()
            if got:
                payloads.append(json.loads(got[0]))
        posted = [p for p in payloads if (p.get('salary_min') or p.get('salary_max')) and p.get('salary_source') in ('posted', 'description')]
        info = {'jobs': row[0] if row else len(refs), 'remote_share': (row[1] + row[2]) / max(1, sum(row[1:])) if row else None,
                'sampled': len(payloads), 'pay_posted_share': len(posted) / len(payloads) if payloads else None}
        if estimator and posted:
            import salary_estimate as se
            usd = [p for p in posted if p.get('salary_currency') == 'USD' and p.get('salary_period') in se.PERIOD_HOURS]
            sample = [{'title': p.get('name', ''), 'location': p.get('location', ''), 'meta': p.get('meta') or [],
                       'hourly': ((p.get('salary_min') or p['salary_max']) + (p.get('salary_max') or p['salary_min'])) / 2 / se.PERIOD_HOURS[p['salary_period']]} for p in usd]
            ests = estimator.estimate(sample) if sample else []
            ratios = [s['hourly'] / e['hour_mid'] for s, e in zip(sample, ests) if e.get('hour_mid') and s['hourly'] >= se.MIN_WAGE]
            info['pay_vs_market'] = float(np.median(ratios)) if ratios else None
        out[key] = info
    return out


# ── Scores ───────────────────────────────────────────────────────────────────────────────────────
NONPROFIT = re.compile(r'\b(non-?profit|not-for-profit|charit(?:y|able)|501\(c\)\(3\)|registered charity|NGO)\b', re.I)
FOR_PROFIT = re.compile(r'(?<!not-)(?<!not )\bfor-profit\b|\b(NYSE|NASDAQ|publicly traded|shareholders|stock exchange)\b', re.I)
# Military work counts as harmful (the impact prompt's rule): two or more defence terms.
DEFENSE = re.compile(r'\b(defen[cs]e contractors?|Department of Defense|DoD|missile defen[cs]e|missiles?|warfighters?|munitions|weapons? systems?|'
                     r'defen[cs]e (?:markets?|industry|sector|customers?|clients?|and intelligence)|for defen[cs]e|military(?:,| and) (?:space|security|intelligence|defen[cs]e)|'
                     r'military customers?|cleared talent|security clearances?|GovCon|intelligence community)\b', re.I)
PUBLIC_SECTOR = re.compile(r'\b(department of|state agency|city of|county of|public school|school district|state university|university of|ministry of|government agency|united nations)\b', re.I)
MISSION = re.compile(r'\b(hospital|clinic|patients?|healthcare provider|health system|mental health|behavio(?:u)?ral health|disabilit\w+|autism|child care|early learning|'
                     r'schools?|education(?:al)?|students|renewable|solar|wind energy|clean energy|climate|conservation|affordable housing|homeless\w*|food bank|'
                     r'refugee|social services|community services|aged care|elder care|recovery|addiction)\b', re.I)
HARMFUL = re.compile(r'\b(defen[cs]e contractor|weapons?|munitions|firearms?|missiles?|ammunition|casino|gambling|sports betting|payday loans?|'
                     r'cryptocurrenc\w+|crypto exchange|oil and gas|fossil fuels?|coal mining|tobacco|vap(?:e|ing) products)\b', re.I)
BCORP = re.compile(r'\b(B Corp|B Corporation|Certified B|public benefit corporation)\b', re.I)

AUDIT_PENALTIES = {'criminal_or_fraud': 0.40, 'enforcement': 0.25, 'lawsuit': 0.15, 'financial_distress': 0.40, 'layoffs': 0.12,
                   'data_breach': 0.12, 'worker_harm': 0.20}
NEUTRAL = {'audit': 60, 'qualityOfLife': 55, 'impact': 50}
FLOOR = 10


def score(record, items, facts, jobs=None, use_search=True):
    """{'audit', 'qualityOfLife', 'impact', '<score>_limited', '<score>_reasons', 'flags'}: no model involved."""
    name = re.sub(r'\s*\([^)]*\)\s*$', '', record['inputs'].get('company') or record['name']).strip()
    context = record['inputs'].get('employer_context', '')
    items = items if use_search else []
    out, flags = {}, []
    sec, npo = facts.get('sec') or {}, facts.get('nonprofit') or {}

    # Audit: a verified employer starts high; each kind of trouble multiplies it down.
    reasons = []
    verified = bool(sec) or bool(npo) or len({i['domain'] for i in items if i['section'] == IDENTITY}) >= 3
    audit = 82 if verified else 70
    limited = not verified and len(items) < 5
    reasons.append('verified by public records or several independent sources' if verified else 'few independent sources')
    penalties = []
    if sec.get('bankruptcy'):
        penalties.append((0.55, 'SEC: bankruptcy reported'))
    if sec.get('restatement'):
        penalties.append((0.20, 'SEC: financial statements restated'))
    if sec.get('late_filings'):
        penalties.append((0.10, f"SEC: {sec['late_filings']} late filing notice(s)"))
    if npo and npo['liabilities'] > npo['assets'] > 0:
        penalties.append((0.20, 'IRS 990: liabilities exceed assets'))
    if npo and npo['revenue'] > 0 and npo['expenses'] > 1.25 * npo['revenue']:
        penalties.append((0.10, 'IRS 990: spending well above revenue'))
    hits = risk_hits(items)
    for kind, numbers in hits.items():
        if numbers:
            factor = AUDIT_PENALTIES[kind] * (1.4 if len(numbers) >= 3 else 1.0)
            penalties.append((min(factor, 0.6), f"{kind.replace('_', ' ')} in {len(numbers)} search result(s) {numbers[:4]}"))
    for factor, reason in penalties:
        audit *= 1 - factor
        flags.append(reason)
    out['audit'] = NEUTRAL['audit'] if limited else max(FLOOR, audit)
    out['audit_limited'], out['audit_reasons'] = limited, reasons + [r for _, r in penalties]

    # Quality of life: review numbers, pulled toward neutral when there are few reviews; worker-harm mentions and pay
    # against market move it.
    reviews = review_numbers([i for i in items if i['section'] == REVIEWS], name, record['inputs'].get('location', '')) if items else {}
    reasons = []
    if reviews:
        parts = [((reviews['rating'] - 1) / 4 * 100, 0.5)]
        if reviews['sub']:
            parts.append((np.mean([(v - 1) / 4 * 100 for v in reviews['sub'].values()]), 0.3))
        if reviews.get('recommend') is not None:
            parts.append((reviews['recommend'], 0.2))
        combined = sum(v * w for v, w in parts) / sum(w for _, w in parts)
        n = reviews.get('count')
        weight = n / (n + 8) if n else 0.7
        qol = NEUTRAL['qualityOfLife'] + (combined - NEUTRAL['qualityOfLife']) * weight
        reasons.append(f"rated {reviews['rating']}/5" + (f" from {n} reviews" if n else '') + f" on {reviews['domain']} [{reviews['source']}]"
                       + (f", {reviews['recommend']}% would recommend" if reviews.get('recommend') is not None else ''))
        if hits.get('worker_harm'):
            qol *= 0.85
            reasons.append('worker-harm reports in the risk results')
        limited = False
    else:
        qol, limited = NEUTRAL['qualityOfLife'], True
        reasons.append('no review numbers found')
    if jobs and jobs.get('pay_vs_market'):
        shift = float(np.clip(jobs['pay_vs_market'] - 1, -0.3, 0.3)) / 0.3 * 8
        qol += shift
        reasons.append(f"posted pay at {jobs['pay_vs_market']:.0%} of the public-data estimate")
    out['qualityOfLife'] = max(FLOOR, min(100, qol))
    out['qualityOfLife_limited'], out['qualityOfLife_reasons'], out['review_numbers'] = limited, reasons, reviews

    # Impact: bands from the industry code, nonprofit status and category, and mission or harm words.
    text = ' '.join([context] + [f"{i['title']} {i['text']}" for i in items if i['section'] in (IDENTITY, IMPACT)])
    reasons, impact = [], 52
    harmful_sic = HARMFUL_SIC.get(sec.get('sic', ''))
    harm_words = HARMFUL.findall(text) + DEFENSE.findall(text)
    # An IRS 990 match counts only when the evidence also calls the employer a nonprofit and nothing says it's listed
    # (a nonprofit can share a company's name: "Sunnova").
    for_profit = bool(sec) or bool(FOR_PROFIT.search(text))
    nonprofit = not for_profit and bool(NONPROFIT.search(text))
    if harmful_sic or len(harm_words) >= 2:
        impact = 20
        reasons.append(f'harmful industry: {harmful_sic or ", ".join(sorted(set(w.lower() for w in harm_words))[:3])}')
    elif nonprofit:
        category = NTEE_MISSION.get((npo.get('ntee') or ' ')[0]) if npo.get('charity') else None
        impact = 85 if category or MISSION.search(text) else 72
        reasons.append('nonprofit' + (f" ({category}, IRS 990)" if category else ''))
    elif PUBLIC_SECTOR.search(text):
        impact = 72
        reasons.append('public sector')
    elif len(set(m.lower() for m in MISSION.findall(text))) >= 2:
        impact = 66
        reasons.append('mission words: ' + ', '.join(sorted(set(m.lower() for m in MISSION.findall(text)))[:4]))
    else:
        reasons.append('ordinary business (no mission or harm signals)')
    if BCORP.search(text) and impact < 90:
        impact += 8
        reasons.append('B Corp or public benefit corporation')
    out['impact'], out['impact_limited'], out['impact_reasons'] = impact, not items and not facts, reasons
    out['flags'] = flags
    return out
