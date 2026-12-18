"""Answers from this site's own data and official filings (scorecard v6, 2026-10-03; the user's call: "Answer from our
own data: pay transparency from our ads, and size and age from SEC and IRS 990 filings").

- **Pay transparency** (`compensation_transparency`, no longer asked of the model, which answered `hidden` for 38 of 45
  hand-scored employers, 9 of whose ads post pay): the share of the employer's job ads this site holds that post pay
  (the employer's own figure, from the ad's data or its text; never our estimate). Half or more: `ranges_published`; a
  tenth or more: `some`; less: `hidden`; under MIN_ADS ads: not measured. `hidden` is the ordinary answer and counts as an
  unknown one does (the Baseline: it adds nothing), so posting pay scores higher and not posting it is shown as no pay
  data, never as a mark against the employer (the owner's call, 2026-10-03).
- **Size and age from filings**: SEC EDGAR (the year of its first electronic filing; the headcount its latest annual
  report states), the IRS (via ProPublica: the year its tax exemption was granted; its Form 990's salaries and wages, a
  rough headcount at typical pay) and the Charity Commission for England and Wales (its registration; the employees its
  latest annual return states; python/charity_register.py).
- **Finances**: a public company's net income in its latest fiscal year (SEC XBRL figures): a profit is `strong`, a loss
  `uncertain`. The model still answers `organisation_size` and `operating_history` from the
  evidence; a filing's headcount replaces its size, and a filing's date raises its age, never lowers it (a filing shows
  the organisation was at least that old, not that it began then).

Each measure goes into the prompt as a numbered evidence item under its own section (add_evidence), credited to this
site or to the filing, and apply() sets the answers citing them. python/ai_batch.py runs both on new answers, and
`reapply` on published ones.

    python3 python/own_data.py walmart "trinity health"     # the measures and the evidence items they'd add
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
INDEX_DB = HERE.parent / 'server' / 'cache' / 'search_index.sqlite'
JOBS_DB = HERE.parent / 'server' / 'cache' / 'scraped_jobs.sqlite'
RECORDS_DIR = HERE.parent / 'server' / 'cache' / 'ai_batch' / 'research'
SITE = 'https://jobsearchforgood.com/'
METHOD_URL = SITE + 'legal#own-data'
SECTION = "This site's measures and official filings"
SECTION_NOTE = ('These items are this site\'s own measures from the employer\'s job ads and figures from its official filings. Answer '
                '`organisation_size` and `operating_history` from a filing\'s figure where there is one. In a summary, attribute the pay '
                'measure to this site ("this site\'s", never its name or address) and a filing to the agency that holds it.')

PER_EMPLOYER = 400          # ads read per employer (its first in the search index), as pay_level does
MIN_ADS = 10                # fewer ads than this: no pay seen isn't measured as `hidden`
# Posted pay is evidence however few ads show it (the owner's ask, 2026-10-06: "if we have pay for jobs, it elevates the
# medals: some / all jobs with pay transparency"): any countable ad posting pay is `some`, and half or more of at least
# MIN_ADS_TOP of them `ranges_published` (with enough of its ads countable, MIN_COVERAGE).
MIN_ADS_TOP = 3
TRANSPARENCY = [(0.5, 'ranges_published'), (1e-9, 'some'), (0.0, 'hidden')]
TRANSPARENCY_RANK = {'hidden': 0, 'some': 1, 'ranges_published': 2}
TRANSPARENCY_WORDS = {'ranges_published': 'most of its job ads post pay', 'some': 'some of its job ads post pay', 'hidden': 'few or none of its job ads post pay'}
SIZE_BANDS = [(1000, 'large_1000_plus'), (100, 'medium_100_to_999'), (10, 'small_10_to_99'), (0, 'micro_under_10')]
AGE_BANDS = [(20, 'over_20_years'), (5, '5_to_20_years'), (2, '2_to_5_years'), (0, 'under_2_years')]
AGE_ORDER = [level for _, level in reversed(AGE_BANDS)]
TYPICAL_PAY = 60_000        # a year: 990 salaries and wages over this give a rough headcount (US nonprofit average, about)
MAX_10K_BYTES = 6_000_000   # an annual report's employee count is in its first part (Item 1); the rest isn't read


def size_level(count):
    return next(level for bound, level in SIZE_BANDS if count >= bound)


def age_level(years):
    return next(level for bound, level in AGE_BANDS if years >= bound)


# ── Pay transparency ─────────────────────────────────────────────────────────────────────────────
# Which ads can show whether pay is posted (measured 2026-10-03 over the 45 biggest sources): an ad whose whole text this
# site holds, or one from a source that fills its pay field for most ads (Reed, ApplicantPro, ADP: there a missing figure
# means none was posted). The big enterprise systems (Workday, Oracle, Taleo, SuccessFactors, Phenom...) give neither: their
# ads say nothing either way, and Tractor Supply's 400 ads read as "no pay" though its ads post ranges. Which ads count
# never depends on whether they post pay (counting ads for their pay fields alone made every share 100%).
MIN_DESCRIPTION = 800       # characters: shorter, the ad is an excerpt
RELIABLE_PAY_FIELDS = 0.5   # a source whose sampled ads have pay fields this often fills the field whenever pay is posted
SOURCE_SAMPLE = 300         # ads sampled per source to tell
# Sources whose whole descriptions this site holds for a sample of each employer's jobs, not all of them: Workday's list
# carries no description or pay, and the page checks fill them from each job's public page (its JobPosting markup), up to
# 20 ads of each employer with a published answer first (server pageSignals/PriorityPages.ts, 2026-10-07). Their described
# ads stand for the employer's ads there, once there are MIN_SAMPLED of them.
SAMPLED_DESCRIPTIONS = {'Workday'}
MIN_SAMPLED = 5
CURRENCY = r'(?:[$£€¥]|\b(?:USD|GBP|EUR|CAD|AUD|CHF|SEK|NOK|DKK|PLN|CZK|HUF|RON|INR|SGD|NZD|kr|zł|Kč|Ft|lei)\b)'
AMOUNT = r'\d{1,3}(?:[.,\s ]\d{3})*(?:[.,]\d{1,2})?\s*[kK]?'
PAY_TEXT = re.compile(
    CURRENCY + r'\s?' + AMOUNT + r'\s*(?:-|–|—|to|bis|à|a|tot|do)\s*' + CURRENCY + r'?\s?' + AMOUNT               # $60,000 - $80,000; € 2.500 - € 3.000
    + r'|' + AMOUNT + r'\s?' + CURRENCY + r'\s*(?:-|–|—|bis|à|a|tot|do)\s*' + AMOUNT + r'\s?' + CURRENCY             # 2.500 € - 3.000 €
    + r'|' + CURRENCY + r'\s?' + AMOUNT + r'\s*(?:per|an?|/|par|pro|la|al|w|za)\s*(?:hour|hr|h|year|yr|annum|month|week|heure|mois|an|'
      r'Stunde|Std|Monat|Jahr|uur|maand|jaar|hora|mes|año|ora|mese|godzin\w*|miesiąc)\b'                                # $18 per hour, € 14,50/uur
    + r'|' + AMOUNT + r'\s?' + CURRENCY + r'\s*(?:brut\w*|net\w*|bruto|brutto|netto)?\s*(?:/|par|pro|per|la|al)\s*(?:h|hour|heure|mois|an|'
      r'Stunde|Std|Monat|Jahr|uur|maand|jaar|hora|mes|año|ora|mese)\b'                                                    # 14,50 €/h, 1 900 € brut/mois
    + r'|\b(?:pay|salary|wage|compensation|hourly)\s+(?:range|rate|band|scale)s?\b[^.]{0,80}?\d'                         # Pay range: ...
    + r'|\b(?:salaire|rémunération|salaris|loon|gehalt|lohn|vergütung|sueldo|salario|stipendio|retribuzione|wynagrodzenie|lön|løn|lønn|palkka)'
      r'\b[^.\n]{0,40}?\d{2}', re.I)                                                                                    # Salaire : 1 900 €, Loon: 14,50
MIN_COVERAGE = 0.25         # the ads that can show it must be this share of all its ads: Citi's and Hilton's were a few
                            # dozen European ads (which rarely post pay) beside thousands of US ones that do
RELIABLE_FILE = HERE / 'claim_checks' / 'pay_field_sources.json'   # reliable_sources, kept a week
_RELIABLE = {}


def has_pay_fields(source, low, high):
    return source in ('posted', 'description') and ((low or 0) > 0 or (high or 0) > 0)


def reliable_sources(index, jobs):
    """The sources (components) whose ads have pay fields at least RELIABLE_PAY_FIELDS of the time (a sample of each),
    worked out at most weekly (about 2.5 minutes) and kept in RELIABLE_FILE."""
    import time
    if not _RELIABLE and RELIABLE_FILE.exists() and time.time() - RELIABLE_FILE.stat().st_mtime < 7 * 86400:
        _RELIABLE.update(json.loads(RELIABLE_FILE.read_text()))
    if not _RELIABLE:
        # Each source's sample in one pass over the index (the same first SOURCE_SAMPLE jobs in scan order a LIMIT per source
        # took: the jobs table has no index by source, so that scanned it once per source, 147 times; over an hour on 2026-10-10).
        samples = {}
        for component_id, job_key in index.execute('SELECT component_id, job_key FROM jobs WHERE dup = 0'):
            sample = samples.setdefault(component_id, [])
            if len(sample) < SOURCE_SAMPLE:
                sample.append(job_key)
        for component_id, name in index.execute('SELECT id, name FROM components').fetchall():
            keys = samples.get(component_id, [])
            if not keys:
                continue
            rows = jobs.execute(f"""SELECT json_extract(payload_json, '$.salary_source'), json_extract(payload_json, '$.salary_min'),
                                           json_extract(payload_json, '$.salary_max') FROM scraped_jobs
                                    WHERE component_name = ? AND job_key IN ({','.join('?' * len(keys))})""", (name, *keys)).fetchall()
            _RELIABLE[name] = bool(rows) and sum(has_pay_fields(*row) for row in rows) / len(rows) >= RELIABLE_PAY_FIELDS
        RELIABLE_FILE.parent.mkdir(exist_ok=True)
        RELIABLE_FILE.write_text(json.dumps(_RELIABLE, indent=1))
    return {name for name, reliable in _RELIABLE.items() if reliable}


def sampled_ads(index, jobs, key, component_id, component, limit):
    """Whether each of the employer's ads from a SAMPLED_DESCRIPTIONS source that carries its whole description posts
    pay (at most `limit` of them)."""
    keys = [k for (k,) in index.execute('SELECT job_key FROM jobs WHERE employer_key = ? AND component_id = ? AND dup = 0', (key, component_id))]
    out = []
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        for source, low, high, description in jobs.execute(
                f"""SELECT json_extract(payload_json, '$.salary_source'), json_extract(payload_json, '$.salary_min'),
                           json_extract(payload_json, '$.salary_max'), json_extract(payload_json, '$.description')
                    FROM scraped_jobs WHERE component_name = ? AND job_key IN ({','.join('?' * len(chunk))})
                      AND length(json_extract(payload_json, '$.description')) >= ?""", (component, *chunk, MIN_DESCRIPTION)):
            out.append(bool(has_pay_fields(source, low, high) or PAY_TEXT.search(description or '')))
            if len(out) >= limit:
                return out
    return out


def transparency(keys, index=None, jobs=None):
    """{key: {'ads', 'with_pay', 'share', 'coverage', 'level'}}: of the employer's job ads that can show it (its whole
    text, or a source that reliably fills its pay field), at most PER_EMPLOYER of them, how many post pay: the employer's
    figure in the ad's data or its text. level None under MIN_ADS such ads, or when they're under MIN_COVERAGE of its ads
    (estimated source by source from a sample)."""
    index = index or sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
    jobs = jobs or sqlite3.connect(f'file:{JOBS_DB}?mode=ro', uri=True, timeout=60)
    components = dict(index.execute('SELECT id, name FROM components'))
    reliable = reliable_sources(index, jobs)
    out = {}
    for key in keys:
        per_component = index.execute('SELECT component_id, COUNT(*) FROM jobs WHERE employer_key = ? AND dup = 0 GROUP BY component_id', (key,)).fetchall()
        total = sum(count for _, count in per_component)
        ads = with_pay = 0
        by_hour = by_period = 0   # 9.35.1: of the ads whose pay field states its period, how many pay by the hour
        countable = 0.0
        for component_id, count in sorted(per_component, key=lambda row: -row[1]):
            component = components.get(component_id)
            if component in SAMPLED_DESCRIPTIONS:
                described = sampled_ads(index, jobs, key, component_id, component, PER_EMPLOYER - ads)
                if len(described) >= MIN_SAMPLED:
                    countable += count
                    ads += len(described)
                    with_pay += sum(described)
                continue
            sample = [k for (k,) in index.execute('SELECT job_key FROM jobs WHERE employer_key = ? AND component_id = ? AND dup = 0 LIMIT ?',
                                                  (key, component_id, PER_EMPLOYER))]
            seen = shown = 0
            for start in range(0, len(sample), 500):
                chunk = sample[start:start + 500]
                for source, low, high, description, period in jobs.execute(
                        f"""SELECT json_extract(payload_json, '$.salary_source'), json_extract(payload_json, '$.salary_min'),
                                   json_extract(payload_json, '$.salary_max'), json_extract(payload_json, '$.description'),
                                   json_extract(payload_json, '$.salary_period')
                            FROM scraped_jobs WHERE component_name = ? AND job_key IN ({','.join('?' * len(chunk))})""", (component, *chunk)):
                    seen += 1
                    whole = len(description or '') >= MIN_DESCRIPTION
                    if not (whole or component in reliable):
                        continue
                    shown += 1
                    if ads < PER_EMPLOYER:
                        ads += 1
                        with_pay += bool(has_pay_fields(source, low, high) or (whole and PAY_TEXT.search(description)))
                        if has_pay_fields(source, low, high) and period:
                            by_period += 1
                            by_hour += period == 'hour'
            countable += count * (shown / seen if seen else 0.0)
        share, coverage = (with_pay / ads if ads else 0.0), (countable / total if total else 0.0)
        out[key] = {'ads': ads, 'with_pay': with_pay, 'share': share, 'coverage': coverage, 'level': transparency_level(ads, with_pay, coverage),
                    'by_hour': by_hour, 'by_period': by_period}
    return out


# ── Filings ──────────────────────────────────────────────────────────────────────────────────────
# The subject may be the company's own name (8.25.3: "Xcel Energy had 11,534 full-time employees" went unread, so its
# "Approximately 400 employees retired" stood as its size), but not a whole industry's or place's workforce. Up to two
# qualifiers may stand before the noun, and "N full-time and M part-time" counts N + M (8.25.5: Macy's "approximately
# 90,134 full-time and part-time U.S. employees", Tractor Supply's "26,000 full-time and 26,000 part-time team members",
# Apple's "166,000 full-time equivalent employees").
# "full and part-time employees" names one workforce (8.25.15: Copart's 10-K states "approximately 11,900 full and part-time
# employees", and the reader had taken its international segment's 4,600)
QUALIFIER = (r'(?:full(?:[- ]time|-)?\s+(?:and|or|&)\s+part[- ]time|full[- ]time|part[- ]time|regular|permanent|active|total|global|'
             r'worldwide|domestic|equivalent|u\.s\.|us|united states)')
# "individuals" and "persons", like "people", only after employ (8.42.9: Western Union's 10-K, "our businesses employed
# approximately 9,600 individuals, of which approximately 1,600 employees are located inside the United States").
STAFF_NOUN = r'(?:employees|associates|team members|colleagues|people|individuals|persons|workers|personnel|staff)'
MAYBE_NOT_STAFF = ('people', 'individuals', 'persons')
EMPLOYEES = re.compile(
    r'(?:\b(?P<subject>[a-z][\w&.\'-]*)\s+(?P<verb>had|employed|employs?|have|has)\s+(?:a total of\s+)?'
    r'(?:approximately|about|around|over|more than|nearly|roughly|some)?|\b(?:approximately|about|around|over|more than|nearly|roughly))\s*'
    r'(?P<count>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?\s*million|\d{3,7})\s+'
    # Qualifiers may be listed with a comma (8.42.10: Morningstar's 10-K, "we had 10,973 permanent, full-time employees").
    + rf'(?:{QUALIFIER}(?:,?\s+(?:and|or)\s+{QUALIFIER})?,?\s+){{0,2}}{STAFF_NOUN}\b', re.I)
SPLIT_EMPLOYEES = re.compile(
    r'(?P<a>\d{1,3}(?:,\d{3})+|\d{3,7})\s+full[- ]time\s+and\s+(?:approximately\s+|about\s+)?(?P<b>\d{1,3}(?:,\d{3})+|\d{3,7})\s+part[- ]time\s+'
    + rf'(?:{QUALIFIER}\s+){{0,2}}{STAFF_NOUN}\b', re.I)
# A table's total states the number after the noun (8.42.2: Constellation Energy's 10-K, "Total Employees 15,339", where the
# reader had taken "With the addition of Calpine, we add approximately 2,500 employees").
TOTAL_EMPLOYEES = re.compile(r'\bTotal (?:number of )?(?:employees|headcount|workforce|associates|team members)\b[^\d]{0,12}?'
                             r'(?P<count>\d{1,3}(?:,\d{3})+|\d{3,7})\b', re.I)
# Employees hired, added, cut or retired in a year aren't its workforce ("In 2025, we hired over 2,100 employees"; 8.42.5:
# Dana's "accrued employee termination benefits include costs to reduce approximately 400 employees").
NOT_A_HEADCOUNT = re.compile(r'\b(?:hired|hire|hiring|add|adds|added|adding|acquired|acquiring|welcomed|laid off|lay off|eliminated|'
                             r'eliminating|reduce|reduces|reduced|reducing|reduction of|cut|cutting|retired|retiring|furloughed|'
                             # 8.42.10: what a platform supports or serves, or training (Diageo's "platform now supports more than
                             # 14,000 employees", ServiceNow's "portal serving over 50,000 employees", Granite's "completed over
                             # 35,000 training courses and more than 200 employees"); not "supported by" (DXC's "supported by
                             # approximately 115,000 employees" is its workforce).
                             r'transferred|supports?|supporting|serv(?:es|ing)|train(?:s|ing)?)\b[^.;]{0,30}$', re.I)
# Employees counted by what they did aren't its workforce (8.42.10: BP's 20-F, "In 2025 around 8,100 employees completed
# anti-bribery and corruption training").
NOT_A_HEADCOUNT_AFTER = re.compile(r'^\s*(?:who\s+|have\s+|had\s+)?(?:completed|completing|received|receiving|attended|attending|took|'
                                   r'taking part|participated|participating|enrolled|undertook|responded|were (?:eligible|trained|surveyed)|'
                                   r'are eligible)\b', re.I)
NOT_ITS_WORKFORCE = {'industry', 'industries', 'sector', 'sectors', 'economy', 'state', 'states', 'country', 'countries', 'nation',
                     'county', 'city', 'region', 'market', 'markets', 'competitors', 'customers', 'suppliers', 'peers', 'who', 'which'}
# A word split across inline tags ("approxima<span>tely</span>", 8.25.5) is joined; other tags still part words.
INLINE_TAGS = re.compile(r'</?(?:span|font|b|i|u|em|strong|a|sup|sub|small|ix:[\w:]+)(?:\s[^>]*)?>', re.I)
TAGS = re.compile(r'<[^>]+>')


def _count(raw):
    raw = raw.lower().replace(',', '').strip()
    return int(float(raw.replace('million', '').strip()) * 1_000_000) if 'million' in raw else int(float(raw))


# The date a count is stated at: right before it ("At December 31, 2025, we had", "In 2024 we had"), or a full date right
# after it ("people (total headcount) as of December 31, 2024", "employees worldwide as of …"). A date further off isn't
# the count's: Ingredion's "agreements that expire in 2026 for approximately 160 total employees" and "covers approximately
# 120 employees and expires on August 1, 2026" (8.42.5's first versions).
_DATE = r'(?:[A-Z][a-z]+\.?\s+\d{1,2},?\s+)((?:19|20)\d{2})\b'
DATED_BEFORE = re.compile(r'\b(?i:as of|as at|at|on|in)\s+(?:[A-Z][a-z]+\.?\s+\d{1,2},?\s+)?((?:19|20)\d{2}),?\s*$')
DATED_AFTER = re.compile(r'^(?:\s*\([^()]{0,30}\)|\s+(?i:worldwide|globally|in total|in all|around the world))*\s*,?\s+'
                         rf'(?i:as of|as at|at|on)\s+{_DATE}')


def _year_stated(text, match):
    """The year a count's sentence dates it to, else None."""
    stated = DATED_AFTER.search(text[match.end():match.end() + 60]) or DATED_BEFORE.search(text[max(0, match.start() - 40):match.start()])
    return int(stated.group(1)) if stated else None


def annual_report_employees(html):
    """The headcount an annual report states ("our approximately 2.1 million associates"), else None: the largest it
    states (a report also gives parts of its workforce: Citigroup's first was "about 800 employees" of one business), not
    counting "people", who may be customers, unless it employs them (8.42.5: Dana's "we employed approximately 26,900
    people"), nor a count dated to an earlier year than another's (8.42.5: Fresenius Medical Care's 20-F compares 2024
    with 2023, "We employed 111,513 people (total headcount) as of December 31, 2024")."""
    import html as entities
    # Entities decoded first: "&#8217;" read as the number 8,217 (8.42.2's first version, Hilltop Holdings).
    text = re.sub(r'\s+', ' ', entities.unescape(TAGS.sub(' ', INLINE_TAGS.sub('', html or ''))).replace('\xa0', ' '))
    found = [(_count(m.group('count')), _year_stated(text, m)) for m in EMPLOYEES.finditer(text)
             if not (m.group(0).lower().rstrip().endswith(MAYBE_NOT_STAFF) and not (m.group('verb') or '').lower().startswith('employ'))
             and (m.group('subject') or '').lower() not in NOT_ITS_WORKFORCE
             and not NOT_A_HEADCOUNT.search(text[max(0, m.start() - 40):m.start('count')])
             and not NOT_A_HEADCOUNT_AFTER.search(text[m.end():m.end() + 60])]
    found += [(_count(m.group('count')), _year_stated(text, m)) for m in TOTAL_EMPLOYEES.finditer(text)]
    found += [(_count(m.group('a')) + _count(m.group('b')), _year_stated(text, m)) for m in SPLIT_EMPLOYEES.finditer(text)]
    latest = max((year for _, year in found if year), default=None)
    counts = [count for count, year in found if 1 <= count <= 3_000_000 and not (year and latest and year < latest)]
    return max(counts) if counts else None


def _text(url, pacer='sec', limit=MAX_10K_BYTES, timeout=60):
    """A page's text, read up to `limit` bytes, as public_records fetches (its User-Agent with a contact, its pacing)."""
    import public_records as pr
    import requests
    pr.PACERS[pacer].wait()
    with requests.get(url, headers={'User-Agent': pr.USER_AGENT}, timeout=timeout, stream=True) as response:
        if response.status_code != 200:
            return ''
        data = b''
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) >= limit:
                break
        return data.decode('utf-8', errors='replace')


# A filer the evidence's own SEC links name: an EDGAR page or document address carries its CIK.
SEC_CIK_LINK = re.compile(r'sec\.gov/(?:cgi-bin/browse-edgar\?[^\s<>]*?CIK=|(?:ix\?doc=)?(?:/|%2F)?Archives(?:/|%2F)edgar(?:/|%2F)data(?:/|%2F))0*(\d{1,10})',
                          re.I)


def submissions(cik, cache):
    import public_records as pr
    return cache.get_or(['sec-submissions', cik], lambda: pr._get(f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json', pacer='sec')) or {}


# A name given its own website because another organisation shares it ("Everstar (everstar.in.ua)"): a filer of the bare
# name may be that other one.
NAMED_BY_SITE = re.compile(r'\([^()\s]+\.[a-z]{2,}\)', re.I)


def linked_filer(employer, prompt, cache, given_name=''):
    """(CIK, the name of it that is the employer's) of a filer the evidence links to whose current or former name is the
    employer's, else (None, None). EDGAR's company list holds listed companies by their current names only (8.42.6:
    American Axle & Manufacturing Holdings has been Dauch Corp since January 2026, so its filings went unread). Not for a
    name told apart by its website (NAMED_BY_SITE: a US "Everstar Inc." isn't the Ukrainian Everstar)."""
    import public_records as pr
    if NAMED_BY_SITE.search(given_name or ''):
        return None, None
    # A former name the filer dropped more than a year ago may have passed to another company: PerkinElmer Inc. became
    # Revvity in 2023 while the carved-out analytical business kept the PerkinElmer name (15a740, 2026-10-10), so
    # Revvity's headcount, results and pay ratio were read as PerkinElmer's. A recent rename (American Axle -> Dauch,
    # January 2026) is still the same company.
    cutoff = (datetime.date.today() - datetime.timedelta(days=365)).isoformat()
    for cik, _ in Counter(SEC_CIK_LINK.findall(prompt or '')).most_common(3):
        data = submissions(cik, cache)
        names = [data.get('name')] + [former.get('name') for former in data.get('formerNames') or []
                                      if str(former.get('to') or '9999')[:10] >= cutoff]
        match = next((name for name in names if name and pr.sec_cik({pr.norm(name): cik}, employer)), None)
        if match:
            return cik, match
    return None, None


def sec_filings(record, cache, cache_dir, today=None, prompt=''):
    """Facts from the employer's SEC filings ({'kind', 'text', 'url', 'level'}): when it first filed electronically (its
    age, at least) and the headcount its latest annual report states (its size). [] for a company that doesn't file. A
    company EDGAR's list doesn't hold by the employer's name is found through the evidence's links to its filings
    (linked_filer), under its current name with the employer's."""
    import public_records as pr
    given = record['inputs'].get('company') or record['name']
    employer = pr.norm(given)
    cik, known_as = pr.sec_cik(pr._sec_companies(cache_dir), employer), None
    if not cik:
        cik, known_as = linked_filer(employer, prompt, cache, given)
    if not cik:
        return []
    data = submissions(cik, cache)
    filings = data.get('filings') or {}
    recent = filings.get('recent') or {}
    rows = [dict(zip(recent.keys(), values)) for values in zip(*recent.values())] if recent else []
    dates = [str(row.get('filingDate') or '') for row in rows] + [str(f.get('filingFrom') or '') for f in filings.get('files') or []]
    dates = [d for d in dates if re.fullmatch(r'\d{4}-\d{2}-\d{2}', d)]
    name, out = data.get('name') or employer, []
    if known_as and pr.norm(known_as) != pr.norm(name):
        name = f'{name} (formerly {known_as})'
    page = f'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik):010d}'
    day = today or datetime.date.today()
    if dates:
        first = min(dates)
        years = day.year - int(first[:4])
        out.append({'kind': 'age', 'level': age_level(years), 'url': page,
                    'text': f'SEC EDGAR: {name} (CIK {cik}) has filed with the SEC since {first[:4]} (its first electronic filing, {first}): '
                            f'it has operated for at least {years} years.'})
    report = next((row for row in rows if row.get('form') in ('10-K', '20-F', '40-F')), None)
    finances = finances_fact(name, cik, cache, today, as_of=str((report or {}).get('filingDate') or ''),
                             period=str((report or {}).get('reportDate') or ''))
    if finances:
        out.append(finances)
    if report and report.get('primaryDocument'):
        accession = str(report.get('accessionNumber') or '')
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{report['primaryDocument']}"
        employees = cache.get_or(['sec-annual-report-employees-v11', accession], lambda: annual_report_employees(_text(url)))
        year = str(report.get('reportDate') or report.get('filingDate') or '')[:4]
        if employees:
            out.append({'kind': 'size', 'level': size_level(employees), 'url': url,
                        'text': f"SEC annual report ({report.get('form')}, period ending {report.get('reportDate') or year}): {name} states about "
                                f'{employees:,} employees.'})
        else:
            # Only restates a line an earlier reading wrote (refresh_sizes); never added to a prompt (8.42.10: Granite
            # Construction's "200 employees" were those who joined a leadership programme).
            out.append({'kind': 'size', 'level': None, 'url': url,
                        'text': f"SEC annual report ({report.get('form')}, period ending {report.get('reportDate') or year}): {name} {NO_COUNT}."})
    proxy = next((row for row in rows if row.get('form') == 'DEF 14A' and current_year_end(str(row.get('filingDate') or ''), today)), None)
    if proxy and proxy.get('primaryDocument'):
        accession = str(proxy.get('accessionNumber') or '')
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{proxy['primaryDocument']}"
        ratio = cache.get_or(['sec-proxy-pay-ratio-v2', accession], lambda: proxy_pay_ratio(_text(url, limit=PROXY_BYTES)))
        if ratio:
            out.append({'kind': 'pay_ratio', 'level': pay_ratio_level(ratio), 'url': url, 'text': pay_ratio_text(name, proxy.get('filingDate'), ratio)})
    return out


# ── The chief executive's pay ratio (SEC proxy statements) ───────────────────────────────────────
# The owner's Executive Compensation & Pay Equity category (agent_todo.txt, 2026-10-07: "pulling from public SEC CEO pay
# ratio disclosures"): Item 402(u) of Regulation S-K has a US-listed company state its chief executive's annual total
# compensation as a multiple of its median employee's in its proxy statement (DEF 14A). The latest one filed within two
# years sets the medal scorecard_v11's thresholds give (under 200 to 1 Bronze, 100 Silver, 50 Gold, 20 Platinum; Titanium
# also needs a stated cap, which a ratio alone doesn't show); 200 to 1 or more earns none from the ratio.
PROXY_BYTES = 25_000_000     # a proxy statement's pay ratio comes after its compensation tables, late in the document
PAY_RATIO_LEVELS = [(20, 'platinum'), (50, 'gold'), (100, 'silver'), (200, 'bronze')]
RATIO_WINDOW = 3_000
# The words that open the disclosure, and the ratio within the next few hundred characters: "183 to 1", "183:1", "183-to-1",
# "183 times" the median employee's.
RATIO_CUE = re.compile(r'\bpay\s+ratio\b|\bratio\s+of\s+(?:the\s+)?(?:(?:annual|total|annualized)\s+)*(?:total\s+)?compensation\b|'
                       r'\bratio\s+of\s+(?:our\s+|the\s+)?(?:CEO|chief\s+executive)', re.I)
RATIO_VALUE = re.compile(r'(?<![\d.,$])((?:\d{1,3}(?:,\d{3})+|\d{1,5})(?:\.\d{1,2})?)\s*(?:to\s*(?:1|one)|:\s*1|-to-1)(?!\d|[.,]\d|:\d)|'
                         r'(?<![\d.,$])((?:\d{1,3}(?:,\d{3})+|\d{1,5})(?:\.\d{1,2})?)\s+times\s+(?:that\s+of\s+|the\s+)?(?:annual\s+total\s+compensation\s+of\s+)?'
                         r'(?:our|the|its)\s+median', re.I)
PAY_RATIO_ITEM = re.compile(r'SEC proxy statement \(DEF 14A, filed (\d{4}-\d{2}-\d{2})\): .+? states a chief executive to median employee pay ratio of '
                            r'about ([\d,]+(?:\.\d)?) to 1\.')


def proxy_pay_ratio(document):
    """The chief executive to median employee pay ratio a proxy statement states (Affirm's 1.74, TJX's 1,774), or None: the first
    ratio after "median" within RATIO_WINDOW characters of words opening the disclosure ("pay ratio", "ratio of the annual
    total compensation"); companies explain how they found the median employee first, so the ratio comes late."""
    import html
    text = ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', document or '')).split())
    for cue in RATIO_CUE.finditer(text):
        window = text[cue.start(): cue.start() + RATIO_WINDOW]
        median = re.search(r'median', window, re.I)
        if not median:
            continue
        for match in RATIO_VALUE.finditer(window):
            # "N to 1" after the median employee is named; "N times ... our median" names it itself.
            if match.group(1) and match.start() < median.start():
                continue
            value = float((match.group(1) or match.group(2)).replace(',', ''))
            if 1 <= value <= 20_000:
                return value
    return None


def pay_ratio_level(ratio):
    """The Executive Pay medal a pay ratio alone shows: `none_found` at 200 to 1 or more."""
    return next((level for limit, level in PAY_RATIO_LEVELS if ratio < limit), 'none_found')


def ratio_words(ratio):
    """A ratio as the evidence line states it: one decimal under 10 (1.7), else a whole number (1,774)."""
    return f'{ratio:,.1f}' if ratio < 10 else f'{round(ratio):,}'


def pay_ratio_text(name, filed, ratio):
    return f'SEC proxy statement (DEF 14A, filed {filed}): {name} states a chief executive to median employee pay ratio of about {ratio_words(ratio)} to 1.'


EXEC_PAY_ORDER = ['none_found', 'bronze', 'silver', 'gold', 'platinum', 'titanium']


def research_from_records(impact, found):
    """Research & Innovation raised to the best level the research records show (found: [(n, level, line)]): clinical
    trials it sponsors, grants it won (research_records). Records outrank the model; an answer at or above them stands
    (a regulator approval, R&D spending, an adopted innovation). [what changed]."""
    import research_records
    if not found:
        return []
    n, level, line = max(found, key=lambda entry: research_records.ORDER.index(entry[1]))
    now = impact.get('research_innovation') if impact.get('research_innovation') in research_records.ORDER else 'none_found'
    if research_records.ORDER.index(level) <= research_records.ORDER.index(now):
        return []
    fact = re.sub(r'\s+', ' ', re.split(r'; the (?:latest|largest)', line)[0]).strip()
    impact['research_innovation'], impact['research_innovation_source'], impact['research_innovation_fact'] = level, n, fact
    return [f'research_innovation {level} (public research records: {fact})']


def research_floor(answer_text, prompt, today=None):
    """The research records' floor (research_from_records) laid again on an answer whose claims a check dropped: the claim
    check can call a trial's sponsor named with a country and a legal form another organisation ("Immatics US, Inc." for
    Immatics, 2026-10-08), but research_records.same_name matched the record to the employer's own name, and records
    outrank the model. (answer text, [what changed])."""
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, []
    rubric = answer.get('rubric') if isinstance(answer, dict) else None
    found = own_items(prompt or '', today)['research'] if isinstance(rubric, dict) else []
    changed = research_from_records(rubric.setdefault('impact', {}), found) if found else []
    return (json.dumps(answer, ensure_ascii=False), changed) if changed else (answer_text, [])


def exec_pay_from_ratio(audit, found, prompt):
    """Executive Pay from the proxy statement's pay ratio (n, level, ratio): the filing's ratio replaces an answer that rests on
    a pay ratio (its fact or its cited item states one: another year's, or misread), and raises one below it; a higher medal
    earned another way (a pay equity audit, published salary bands) stands. [what changed]."""
    import claim_check
    n, level, ratio = found
    now = audit.get('exec_pay') if audit.get('exec_pay') in EXEC_PAY_ORDER else 'none_found'
    source = audit.get('exec_pay_source')
    cited = claim_check.evidence_items(prompt).get(source) if isinstance(source, int) else None
    by_ratio = bool(RATIO_VALUE.search(str(audit.get('exec_pay_fact') or ''))) or bool(
        cited and RATIO_CUE.search(cited.get('text') or '') and RATIO_VALUE.search(cited.get('text') or ''))
    if not (by_ratio or EXEC_PAY_ORDER.index(level) > EXEC_PAY_ORDER.index(now)):
        return []
    fact = f'CEO to median employee pay ratio of about {ratio_words(ratio)} to 1 (SEC proxy statement)' if level != 'none_found' else None
    to = (level, n if fact else None, fact)
    if (now, source, audit.get('exec_pay_fact')) == to:
        return []
    audit['exec_pay'], audit['exec_pay_source'], audit['exec_pay_fact'] = to
    return [f"exec_pay {level} (the proxy statement's pay ratio, {ratio_words(ratio)} to 1)"]


FINANCE_CONCEPTS = [('us-gaap', 'NetIncomeLoss'), ('us-gaap', 'ProfitLoss'), ('ifrs-full', 'ProfitLoss')]
ANNUAL_FORMS = ('10-K', '10-K/A', '20-F', '20-F/A', '40-F')
# An annual report shows its finances now only while it is its latest (8.25.13): an active filer's fiscal year ended within
# the last two years. A company that stopped filing (bought, taken private) keeps its last figures on EDGAR for good.
CURRENT_DAYS = 731


def current_year_end(end, today=None):
    """Whether a fiscal year ending on `end` (YYYY-MM-DD) is recent enough to show its finances now."""
    try:
        return ((today or datetime.date.today()) - datetime.date.fromisoformat(end)).days <= CURRENT_DAYS
    except ValueError:
        return False


def reaches(end, period):
    """Whether a fiscal year ending on `end` is the one a report for `period` covers (a week's slack: 52-53-week years)."""
    try:
        return datetime.date.fromisoformat(end) >= datetime.date.fromisoformat(period) - datetime.timedelta(days=7)
    except ValueError:
        return False


def annual_profit(cik, cache, today=None, as_of='', period=''):
    """[(fiscal year end, value, currency)] of the annual net income (or loss) its annual reports state in XBRL (US GAAP
    NetIncomeLoss, else ProfitLoss; IFRS ProfitLoss for a foreign filer), latest first; the latest filing's figure for
    each year. From the concept whose figures run latest: concepts are read in order until one is current (8.25.13:
    Alcon's US GAAP figures stop at 2010, before Novartis bought it, and its IFRS figures run from its 2019 spin-off to
    2025; the first concept found had set its finances from 2010). [] when it files none. `as_of`, the filing date of its
    latest annual report, keys the cached figures, and `period`, that report's period end, is where reading stops
    (8.25.14): Broadcom's figures had been cached before its FY2025 10-K, which tags net income `ProfitLoss`, not the
    `NetIncomeLoss` it had used, so the first concept's FY2024 had looked current."""
    import public_records as pr
    best = []
    for taxonomy, concept in FINANCE_CONCEPTS:
        data = cache.get_or(['sec-concept', int(cik), taxonomy, concept] + ([as_of] if as_of else []),
                            lambda: pr._get(f'https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/{taxonomy}/{concept}.json', pacer='sec'))
        annual = {}
        for currency, facts in ((data or {}).get('units') or {}).items():
            for fact in sorted(facts, key=lambda f: str(f.get('filed') or '')):
                start, end = str(fact.get('start') or ''), str(fact.get('end') or '')
                if fact.get('form') not in ANNUAL_FORMS or not (start and end):
                    continue
                days = (datetime.date.fromisoformat(end) - datetime.date.fromisoformat(start)).days
                if 350 <= days <= 380 and isinstance(fact.get('val'), (int, float)):
                    annual[end] = (fact['val'], currency)
        if annual:
            years = [(end, value, currency) for end, (value, currency) in sorted(annual.items(), reverse=True)]
            if not best or years[0][0] > best[0][0]:
                best = years
            if reaches(best[0][0], period) if period else current_year_end(best[0][0], today):
                break
    return best


def money(value, currency):
    amount = abs(value)
    words = f'{amount / 1e9:,.1f} billion' if amount >= 1e9 else f'{amount / 1e6:,.1f} million' if amount >= 1e6 else f'{amount:,.0f}'
    return f"{'$' if currency == 'USD' else currency + ' '}{words}"


def finances_fact(name, cik, cache, today=None, as_of='', period=''):
    """Its finances from its annual reports' figures (the user's call, 2026-10-03: "answer finances from SEC figures (net
    income) for public companies"): a profit in its latest fiscal year is `strong`, a loss `uncertain`. None when it
    files none, or its latest ended over two years ago (8.25.13)."""
    years = annual_profit(cik, cache, today, as_of, period)
    if not years or not current_year_end(years[0][0], today):
        return None
    end, value, currency = years[0]
    before = f" ({'net income' if years[1][1] >= 0 else 'a net loss'} of {money(years[1][1], years[1][2])} the year before)" if len(years) > 1 else ''
    stated = f"net income of {money(value, currency)}" if value >= 0 else f"a net loss of {money(value, currency)}"
    return {'kind': 'finances', 'level': 'strong' if value > 0 else 'uncertain',
            'url': f'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik):010d}&type=10-K',
            'text': f'SEC annual reports (XBRL figures): {name} reported {stated} for its fiscal year ended {end}{before}.'}


def irs_filings(record, cache, today=None):
    """Facts from the employer's IRS records via ProPublica (its exemption's year: its age, at least; its 990's salaries and
    wages: a rough headcount at TYPICAL_PAY), on public_records.propublica's match (the exact name, or the only longer
    registered name that adds an institution's words). [] when there's no clear match."""
    import public_records as pr
    org, detail = pr.propublica_match(record, cache)
    if not org:
        return []
    page = f"https://projects.propublica.org/nonprofits/organizations/{org['ein']}"
    info = (detail or {}).get('organization') or {}
    out, day = [], today or datetime.date.today()
    ruling = str(info.get('ruling_date') or '')
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', ruling) and ruling[:4] > '1900':
        years = day.year - int(ruling[:4])
        out.append({'kind': 'age', 'level': age_level(years), 'url': page,
                    'text': f"IRS (via ProPublica): {org.get('name')} (EIN {org['ein']}) has been tax-exempt since {ruling[:4]}: it has operated "
                            f'for at least {years} years.'})
    latest = ((detail or {}).get('filings_with_data') or [{}])[0]
    wages = pr._num(latest, 'othrsalwages') + pr._num(latest, 'compnsatncurrofcr')
    if wages >= TYPICAL_PAY:
        staff = int(round(wages / TYPICAL_PAY))
        out.append({'kind': 'size', 'level': size_level(staff), 'url': page,
                    'text': f"IRS Form 990 (via ProPublica), tax year {latest.get('tax_prd_yr')}: {org.get('name')} paid {pr._money(wages)} in salaries "
                            f'and wages, roughly {staff:,} staff at a typical ${TYPICAL_PAY:,} a year (an estimate).'})
    return out


EMPLOYEE_COUNT = re.compile(
    r'(?:employs?|employing|employer of|workforce of|staff of|team of|headcount of|has|with|of)\s+(?:about|approximately|around|over|more than|nearly|some|roughly)?\s*'
    r'(\d{1,3}(?:,\d{3})+|\d{1,3}(?:\.\d{3})+(?![\d.,])(?!\s*(?:million|thousand|k)\b)|\d+(?:\.\d+)?\s*(?:million|thousand|k)\b|\d{4,7})\s*\+?\s*(?:full[- ]time\s+)?'
    r'(?:employees|staff|team members|associates|workers|people|colleagues|caregivers|personnel)\b', re.I)


# 9.99.1 (chief b run 51, 2026-10-21): a number followed by a street name is a street address, not a headcount ("24-hour
# licensed, professional staff 18100 Slade School Rd": Brooke Grove held as large on 18,100 staff). A house number then one
# to four words and a street type ("Rd", "Road", "Street", "Ave", "Blvd", "Suite" ...).
STREET_AFTER = (r"\s+(?:[NSEW]\.?\s+)?(?:[A-Za-z0-9.'&-]+\s+){0,4}(?:Rd|Road|St|Street|Ave|Avenue|Blvd|Boulevard|Dr|Drive|Ln|Lane|Way|"
                r"Pike|Hwy|Highway|Pkwy|Parkway|Ct|Court|Pl|Place|Cir|Circle|Ter|Terrace|Sq|Square|Trl|Trail|Suite|Ste)\b\.?")


# The count written after the noun (2026-10-05, 8.25.2): "total employees ~4,300", Wikipedia's "Number of employees |
# 470,100", Tracxn's "Employee Count Official: 74012". Never a year written without a comma, a 401(k) or a share.
EMPLOYEE_COUNT_AFTER = re.compile(
    r'\b(?:total\s+|number\s+of\s+)?(?:employees|staff|headcount|workforce|employee\s+count(?:\s+official)?)\s*'
    r'(?:of|:|\||~|≈|=|is|are|totals?|stands\s+at|numbers?)?\s*(?:about|approximately|around|over|more\s+than|nearly|roughly|~|≈)?\s*'
    r'(\d{1,3}(?:,\d{3})+|\d{1,3}(?:\.\d{3})+(?![\d.,])|\d{3,7})\b(?!\s*\(k\))(?!\s*(?:%|percent))(?!' + STREET_AFTER + ')', re.I)


def stated_employees(prompt):
    """The largest headcount the employer's own evidence states (what it is, public records): 0 when none. Only phrasings
    that tie the number to its workforce ("employs 40,000 people", "a team of 2,500 associates", "Number of employees |
    6,500"), not "serves 2 million people"."""
    start = prompt.find('## Research evidence')
    sections = re.split(r'^### ', prompt[start:] if start >= 0 else '', flags=re.M)
    return headcount_in(' '.join(section for section in sections if section.startswith(('What the employer is', 'Public records'))))


# 9.98.1 (the coordinator, 2026-10-21): a count of people that is not a workforce never sets staff. "A city of 100,807
# people", "a population of more than 270,000 people", "a market area of 400,000 people", "serving over 50,000 people each
# year", "the personal data of 300,000 people", "a survey of 160,000 employees of companies", "the chemical industry employs
# 784,000 people" all held small employers as large. "People" counts only after a workforce verb (employs, a team of ...);
# a count after a survey, a poll or a whole industry's, sector's or country's workforce never counts.
OTHER_BODY_BEFORE = re.compile(r'\b(?:survey(?:ed)?|poll(?:ed)?|respondents|nationwide|statewide|'
                               r'across the (?:country|state|nation)|in the (?:country|state|nation|us|u\.s\.))\b[^.;]{0,40}$', re.I)
# A whole industry's or sector's workforce ("the chemical industry employs 784,000 people"), but not a directory's
# "Industry Hospital & Health Care Employees 12,966" field, which states no verb.
INDUSTRY_BEFORE = re.compile(r'\b(?:industry|sector)(?: (?:in|of) [^.;,]{0,25})?\s*$', re.I)
WORKFORCE_VERB = re.compile(r'employs?|employing|employer of|workforce of|staff of|team of|headcount of', re.I)


def _workforce_count(match, text):
    """Whether an EMPLOYEE_COUNT / EMPLOYEE_COUNT_AFTER match states a workforce (9.98.1)."""
    before = text[max(0, match.start() - 60):match.start()]
    said = match.group(0)
    at = said.find(match.group(1))
    lead = said[:at] if at >= 0 else ''
    if OTHER_BODY_BEFORE.search(before + ' ' + lead):
        return False
    if re.search(r'[\d,.]\+?\s*(?:employees?|staff|workers)\s*$', before, re.I) \
            or (match.re is EMPLOYEE_COUNT_AFTER and (re.search(r'\d[\d,.]*[-\u2013]?\+?\s*$', before)
                                                      or text[match.end():match.end() + 1] == '+')):
        return False   # a size-filter menu's run of band options ("5,001-10,000 employees 10,001+ employees"): the previous
        # option's band sits right before the figure, or a '+' right after it (2026-10-28, The Emily Program: an aggregator's
        # menu made a 1,505-staff employer a 10,001-staff large one). "Employees: 8,200" (a label after plain text) still counts
    if match.re is EMPLOYEE_COUNT and INDUSTRY_BEFORE.search(before):
        return False
    if match.re is EMPLOYEE_COUNT and re.search(r'\bpeople\b', said[at:], re.I) and not WORKFORCE_VERB.search(lead):
        return False
    return True


def headcount_in(text):
    """The largest workforce headcount a text states (stated_employees' phrasings): 0 when none. Counts of a population, of
    the people served, of a survey or of another body are not a workforce (9.98.1, _workforce_count)."""
    import evidence_meta
    text = evidence_meta.plain_numbers(text)
    best = 0
    for match in EMPLOYEE_COUNT.finditer(text):
        if not _workforce_count(match, text):
            continue
        raw = match.group(1).lower().replace(',', '').strip()
        if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', raw):   # 9.99.1: European thousands ("1.200 employees", "166.100")
            raw = raw.replace('.', '')
        number = float(re.match(r'[\d.]+', raw).group(0))
        if 'million' in raw:
            number *= 1_000_000
        elif 'thousand' in raw or raw.endswith('k'):
            number *= 1_000
        if number <= 3_000_000:   # Walmart, the largest private employer, has about 2.1 million
            best = max(best, int(number))
    for match in EMPLOYEE_COUNT_AFTER.finditer(text):
        raw = match.group(1)
        if ',' not in raw and len(raw) == 4 and 1900 <= int(raw) <= 2099:
            continue
        if not _workforce_count(match, text):
            continue
        number = int(raw.replace(',', '').replace('.', ''))
        if number <= 3_000_000:
            best = max(best, number)
    return best


def stated_employees_item(prompt):
    """(headcount, item number): the evidence item in those sections stating the largest headcount, or (0, None)."""
    import claim_check
    found = [(headcount_in(item['text']), n) for n, item in claim_check.evidence_items(prompt).items()
             if (item.get('section') or '').startswith(('What the employer is', 'Public records'))]
    return max(found, default=(0, None))


# An IRS line is another organisation of the name, or one entity of a system, when its 990's payroll pays fewer than 100
# staff and the employer's own evidence states 1,000 or more, or this site holds more of its job ads than that payroll's
# staff (2026-10-04, plausible). 8.25.17: the size it states sets nothing from a stored prompt either.
FEW_STAFF = 100
MANY_STAFF = 1_000
# 8.42.1: one entity of a system pays more than 100 too: a 990 is too small for the employer when its evidence states
# 1,000 or more staff and at least FAR_MORE times the 990's (Tufts Medicine's parent entity, roughly 238, beside 1,274;
# Bryan Health's 381 beside 7,000: experiments/2026-10-06_990_too_small_for_the_employer.ipynb).
FAR_MORE = 4


def too_small(count, stated):
    """Whether a 990's headcount is another organisation's or one entity's of a system, given the evidence's own."""
    return stated >= MANY_STAFF and (count < FEW_STAFF or stated >= FAR_MORE * count)


def plausible(filings, prompt, ads=0):
    """The filing facts without the IRS ones when the 990's payroll is too small for the employer its evidence describes
    (too_small), or pays fewer than 100 while this site holds more of its job ads than that payroll's staff: another
    organisation of that name, or one entity of a system (2026-10-04, public_records.propublica_match; "Sanford" of
    Wheaton, MN for Sanford Health; 8.42.1: Tufts Medicine's parent entity)."""
    irs = [fact for fact in filings if 'propublica' in (fact.get('url') or '')]
    staff = [int(match.group(1).replace(',', '')) for fact in irs if fact['kind'] == 'size' for match in [SIZE_ITEM.search(fact['text'])] if match]
    if staff and ((max(staff) < FEW_STAFF and (ads or 0) > max(staff)) or too_small(max(staff), stated_employees(prompt or ''))):
        return [fact for fact in filings if fact not in irs]
    return filings


def records_for(record, cache=None, cache_dir=RECORDS_DIR, today=None, prompt=''):
    """Every filing fact for one employer (cached with the research's public records); the prompt's links to SEC filings
    find a filer EDGAR's list doesn't hold by the employer's name (linked_filer)."""
    import public_records as pr
    cache = cache or pr.RecordsCache.shared(Path(cache_dir) / 'public_records_cache.jsonl')
    out = []
    def charity():
        import charity_register
        entry = charity_register.match(record['inputs'].get('company') or record['name'], record['inputs'].get('location', ''),
                                       search_first.employer_domain(record['inputs']))
        return charity_register.facts(entry, today) if entry else []
    def research():
        import research_records
        return research_records.facts(record['inputs'].get('company') or record['name'], cache)
    import search_first
    for source in (lambda: sec_filings(record, cache, cache_dir, today, prompt), lambda: irs_filings(record, cache, today), charity, research):
        try:
            out += source()
        except Exception:   # noqa: BLE001 - one source failing leaves the model's answer
            continue
    return out


def measure(employers, records=None, today=None):
    """employers: {key: (name, prompt)}. {key: {'transparency': ..., 'filings': [...]}}; `records` ({key: record}) skips
    reading the role details from each prompt."""
    import search_first
    found = transparency(list(employers))
    out = {}
    for key, (name, prompt) in employers.items():
        record = (records or {}).get(key) or search_first.Researcher.record_for(None, prompt or '', name, key)
        out[key] = {'transparency': found.get(key), 'filings': plausible(records_for(record, today=today, prompt=prompt), prompt, (found.get(key) or {}).get('ads', 0))}
    return out


# ── The evidence items and the answers they set ──────────────────────────────────────────────────
def transparency_level(ads, with_pay, coverage):
    """`ranges_published` for half or more of at least MIN_ADS_TOP countable ads posting pay (with MIN_COVERAGE of its ads
    countable), `some` for any posting pay, `hidden` for none of at least MIN_ADS (with MIN_COVERAGE), else None."""
    share = with_pay / ads if ads else 0.0
    if with_pay and share >= TRANSPARENCY[0][0] and ads >= MIN_ADS_TOP and coverage >= MIN_COVERAGE:
        return 'ranges_published'
    if with_pay:
        return 'some'
    return 'hidden' if ads >= MIN_ADS and coverage >= MIN_COVERAGE else None


def transparency_text(measured):
    """The measure as an evidence line. The ads counted are those whose pay this site can read (their whole text, or a source
    that fills its pay field), not all it holds; when most of them post pay but they are too few of its ads to say so of the
    employer (MIN_COVERAGE), the line says why it reads `some` (9.4.3: 48forty's "some ... 73 of the 73 ... (100%)")."""
    pct = round(100 * measured['share'])
    short = (measured['level'] == 'some' and measured['share'] >= TRANSPARENCY[0][0] and measured['ads'] >= MIN_ADS_TOP
             and measured.get('coverage', 1.0) < MIN_COVERAGE)
    why = f"; those are about {max(1, round(100 * measured['coverage']))}% of its ads here, too few to say most" if short else ''
    # 9.35.1 (the owner, 2026-10-12: "We know if a job is hourly or not"): how its ads state their pay, for `job_kind`.
    hourly = (f"; of the {measured['by_period']} that state a pay period, {measured['by_hour']} pay by the hour"
              if measured.get('by_period', 0) >= MIN_ADS else '')
    return (f"Pay on its job ads: {TRANSPARENCY_WORDS[measured['level']]} — {measured['with_pay']} of the {measured['ads']} job ads of this "
            f"employer whose pay this site can read post pay ({pct}%), as the employer's own figure (never this site's estimate){why}{hourly} <{METHOD_URL}>")


def add_evidence(prompt, measured, today=None):
    """The prompt with this site's measures and the filings' facts as numbered evidence items under SECTION (after the
    last item): (prompt, {item number: what it states}). Unchanged when there's nothing to add or the prompt has no research
    evidence; when it has the section already, its annual report's headcount and net-income lines are restated
    (refresh_sizes), and the SEC's facts are added if it has none (add_missing_sec)."""
    import claim_check
    if not measured or '## Research evidence' not in prompt:
        return prompt, {}
    if f'### {SECTION}' in prompt:
        prompt, restated = refresh_sizes(prompt, measured)
        prompt, added = add_missing_sec(prompt, measured)
        prompt, researched = add_missing_records(prompt, measured)
        prompt, paid = refresh_transparency(prompt, measured, today)
        return prompt, {**restated, **added, **researched, **paid}
    lines, n = [], max(claim_check.evidence_items(prompt), default=0)
    day = (today or datetime.date.today()).isoformat()
    added = {}
    if (measured.get('transparency') or {}).get('level'):
        n += 1
        lines.append(f"[{n}] {SITE.split('//')[1].rstrip('/')}, {day}: {transparency_text(measured['transparency'])}")
        added[n] = {'kind': 'transparency', 'level': measured['transparency']['level']}
    for fact in measured.get('filings') or []:
        if fact.get('level') is None:
            continue
        n += 1
        host = re.sub(r'^https?://(?:www\.)?', '', fact['url']).split('/')[0]
        lines.append(f"[{n}] {host}: {fact['text']} <{fact['url']}>")
        added[n] = {'kind': fact['kind'], 'level': fact['level']}
    if not lines:
        return prompt, {}
    return prompt.rstrip() + f'\n\n### {SECTION}\n{SECTION_NOTE}\n' + '\n'.join(lines) + '\n', added


NO_COUNT = "states no workforce count this site's reader takes"
SEC_SIZE_LINE = re.compile(r'^\[(\d+)\] sec\.gov: (SEC annual report \([^\n]*? (?:states about [\d,]+ employees|' + re.escape(NO_COUNT) + r')\.) <[^>\n]+>$', re.M)
SEC_FINANCE_LINE = re.compile(r'^\[(\d+)\] sec\.gov: (SEC annual reports \(XBRL figures\): [^\n]*? for its fiscal year ended [^\n]*?) <[^>\n]+>$', re.M)
SEC_PAY_RATIO_LINE = re.compile(r'^\[(\d+)\] sec\.gov: (SEC proxy statement \(DEF 14A, [^\n]*?) <[^>\n]+>$', re.M)


def refresh_sizes(prompt, measured):
    """The prompt with its own section's annual-report headcount and net-income lines restated from a fresh measure, under
    the same item numbers so the answers citing them still do (8.25.3: the reader that wrote Xcel Energy's "states about 400
    employees" had missed "Xcel Energy had 11,534 full-time employees"; 8.25.13: Alcon's net income line was its 2010
    figure): (prompt, {item number: what it now states}). A line the measure has no fresh fact for, or states the same,
    stays as it was."""
    start, added = prompt.find(f'### {SECTION}'), {}
    for kind, line in (('size', SEC_SIZE_LINE), ('finances', SEC_FINANCE_LINE)):
        fresh = next((fact for fact in measured.get('filings') or [] if fact['kind'] == kind and '//www.sec.gov/' in fact['url']), None)
        match = line.search(prompt, start) if fresh else None
        if not match or match.group(2) == fresh['text']:
            continue
        n = int(match.group(1))
        prompt = prompt[:match.start()] + f"[{n}] sec.gov: {fresh['text']} <{fresh['url']}>" + prompt[match.end():]
        added[n] = {'kind': kind, 'level': fresh['level']}
    return prompt, added


TRANSPARENCY_LINE = re.compile(r'^\[(\d+)\] [^\n]*?: (Pay on its job ads: [^\n]*)$', re.M)


def refresh_transparency(prompt, measured, today=None):
    """The prompt's pay line restated from a fresh measure when that measure stands higher (2026-10-06: the line was written
    once, when the prompt was built, so ads that post pay since, or pay this site has learnt to read, never raised the
    medal), under the same item number; added after the section's last item when it has none. Only ever up: a fresh
    measure that stands lower leaves the line as it is. (prompt, {item number: what it states})."""
    import claim_check
    fresh = (measured.get('transparency') or {})
    level = fresh.get('level')
    start = prompt.find(f'### {SECTION}')
    if not level or start < 0:
        return prompt, {}
    line = f"{SITE.split('//')[1].rstrip('/')}, {(today or datetime.date.today()).isoformat()}: {transparency_text(fresh)}"
    following = re.search(r'^#', prompt[start + 4:], re.M)
    end = start + 4 + following.start() if following else len(prompt)
    match = TRANSPARENCY_LINE.search(prompt, start, end)
    if match:
        stated = TRANSPARENCY_ITEM.match(match.group(2))
        was = next((name for name, words in TRANSPARENCY_WORDS.items() if stated and words == stated.group(1)), None)
        if was and TRANSPARENCY_RANK[level] <= TRANSPARENCY_RANK[was]:
            return prompt, {}
        n = int(match.group(1))
        return prompt[:match.start()] + f'[{n}] {line}' + prompt[match.end():], {n: {'kind': 'transparency', 'level': level}}
    if level == 'hidden':   # a new line saying none post pay would only lower an answer: none is added
        return prompt, {}
    section = prompt[start:end]
    items = list(re.finditer(r'^\[\d+\] [^\n]*$', section, re.M))
    at = start + items[-1].end() if items else start + len(section.rstrip())
    n = max(claim_check.evidence_items(prompt), default=0) + 1
    return prompt[:at] + f'\n[{n}] {line}' + prompt[at:], {n: {'kind': 'transparency', 'level': level}}


SEC_AGE_LINE = re.compile(r'^\[(\d+)\] sec\.gov: SEC EDGAR: ', re.M)


def add_missing_sec(prompt, measured):
    """The prompt with the SEC's facts added to its own section when the section lacks their kind (8.25.16: it was built
    while EDGAR's "INTERNATIONAL PAPER CO /NEW/" matched no employer, so International Paper's $3.5 billion FY2025 loss
    never reached its evidence; 8.42.10: Morningstar's had its EDGAR and net-income lines but no headcount, which the 10-K
    reader had missed): numbered after the last item, placed after the section's last item. (prompt, {item number: what it
    states})."""
    import claim_check
    start = prompt.find(f'### {SECTION}')
    facts = [fact for fact in measured.get('filings') or [] if '//www.sec.gov/' in fact['url'] and fact.get('level') is not None]
    if start < 0 or not facts:
        return prompt, {}
    following = re.search(r'^#', prompt[start + 4:], re.M)
    end = start + 4 + following.start() if following else len(prompt)
    section = prompt[start:end]
    present = {kind for kind, line in (('age', SEC_AGE_LINE), ('finances', SEC_FINANCE_LINE), ('size', SEC_SIZE_LINE), ('pay_ratio', SEC_PAY_RATIO_LINE))
               if line.search(section)}
    if re.search(r'^\[\d+\] sec\.gov: ', section, re.M):
        # A section with SEC lines gains only the kinds it lacks; its lines are restated by refresh_sizes.
        facts = [fact for fact in facts if fact['kind'] in ('age', 'finances', 'size', 'pay_ratio') and fact['kind'] not in present]
        if not facts:
            return prompt, {}
    items = list(re.finditer(r'^\[\d+\] [^\n]*$', section, re.M))
    at = start + items[-1].end() if items else start + len(section.rstrip())
    n, lines, added = max(claim_check.evidence_items(prompt), default=0), [], {}
    for fact in facts:
        n += 1
        lines.append(f"[{n}] sec.gov: {fact['text']} <{fact['url']}>")
        added[n] = {'kind': fact['kind'], 'level': fact['level']}
    return prompt[:at] + '\n' + '\n'.join(lines) + prompt[at:], added


RESEARCH_KINDS = ('trials', 'grants')
RESEARCH_LINE = re.compile(r'^\[\d+\] [^\n]*?: (?:ClinicalTrials\.gov: |NIH and NSF award records: )', re.M)


def add_missing_records(prompt, measured):
    """The prompt with the research records' facts (research_records: trials it sponsors, grants it won) added to its own
    section when the section has none of them (a prompt built before 9.8.0): numbered after the last item, placed after
    the section's last item. (prompt, {item number: what it states})."""
    import claim_check
    start = prompt.find(f'### {SECTION}')
    facts = [fact for fact in measured.get('filings') or [] if fact['kind'] in RESEARCH_KINDS and fact.get('level') is not None]
    if start < 0 or not facts:
        return prompt, {}
    following = re.search(r'^#', prompt[start + 4:], re.M)
    end = start + 4 + following.start() if following else len(prompt)
    section = prompt[start:end]
    if RESEARCH_LINE.search(section):
        return prompt, {}
    items = list(re.finditer(r'^\[\d+\] [^\n]*$', section, re.M))
    at = start + items[-1].end() if items else start + len(section.rstrip())
    n, lines, added = max(claim_check.evidence_items(prompt), default=0), [], {}
    for fact in facts:
        n += 1
        host = re.sub(r'^https?://(?:www\.)?', '', fact['url']).split('/')[0]
        lines.append(f"[{n}] {host}: {fact['text']} <{fact['url']}>")
        added[n] = {'kind': fact['kind'], 'level': fact['level']}
    return prompt[:at] + '\n' + '\n'.join(lines) + prompt[at:], added


TRANSPARENCY_ITEM = re.compile(r'^Pay on its job ads: (.+?) — ')
SIZE_ITEM = re.compile(r"(?:states about|roughly) ([\d,]+) (?:employees|staff)")
AGE_ITEM = re.compile(r'has operated for at least (\d+) years')
FINANCE_ITEM = re.compile(r'reported (net income|a net loss) of .+? for its fiscal year ended (\d{4}-\d{2}-\d{2})')
WORSE_FINANCES = ('distressed', 'closing')   # a model answer worse than a filing's level stands (news of a bankruptcy)
# v7's `strong` needs a reported profit or surplus, cash reserves or a credit rating; revenue or size alone is `stable`
# (2026-10-04, the improvement agent's cycle 17: the model called finances strong from company profiles, Wikipedia, a
# careers page or an About page in 10 of 135 benchmark runs). Without a filing behind it, `strong` stands only when its
# cited item states one of these (claim_check.SHOWS_STRENGTH's words for summary sentences, and these).
# Transparency `high` is "named leadership plus annual reports, audited accounts or regulatory filings": it needs a filing
# or annual report in the evidence (our own SEC, IRS 990 or Charity Commission items, or an item stating one). Without
# one it's `moderate` (2026-10-04, experiments/2026-10-04_transparency_needs_filing: the model gave staffing agencies
# `high` from a listed parent; on the runs only Org Health's gap fell on both hand-scored sets). An integrated report, an
# annual impact report, an investor-relations page or a charity's GuideStar or Charity Navigator profile counts: the
# first version missed those and lowered NTT DATA and LifeWise Academy against their sheets.
# Two faults found on the development set the same night (experiments/2026-10-04_irs_matches_and_transparency): "Investor
# Relations" in recruit-holdings.com's menu, on every page, made a filing of a page about Start People France; and a
# ProPublica line about another organisation of the name (Circle K Inc, Lincoln, NE, no figures) made one for Circle K. An
# investor-relations page now counts by its title, and a ProPublica item by the figures it states.
FILING_STATED = re.compile(r'annual report|audited (?:financial )?(?:accounts|statements|financials)|financial statements|10-K|form 990|\b990\b|'
                           r'annual return|securities and exchange|sec filing|registration document|jaarverslag|rapport annuel|'
                           r'document d.enregistrement|annual impact report|integrated report|guidestar\.org/profile|'
                           r'charitynavigator\.org/ein', re.I)
FILING_HOST = re.compile(r'sec\.gov|irs\.gov|charity-commission|register-of-charities|guidestar\.org|charitynavigator\.org', re.I)


def filing_in_evidence(evidence):
    """Whether any evidence item is a filing or states an annual report, audited accounts or a regulatory filing."""
    def filing(item):
        where, text = f"{item.get('domain') or ''} {item.get('url') or ''}", item.get('text') or ''
        if 'propublica' in where.lower():
            return bool(re.search(r'\btax year \d{4}: revenue', text))
        title = text.split(' — ')[0]
        return bool(FILING_HOST.search(where) or FILING_STATED.search(text[:1500]) or re.search(r'investor relations', title, re.I))
    return any(filing(item) for item in evidence.values())


# A 990 too small to be the whole employer (a parent, a foundation or one member of a system) doesn't make it `uncertain`
# (8.25.11; the guide's Virtua line): revenue under MIN_REVENUE_PER_STAFF a stated employee. Logan Health's cited 990 had $4,186
# of revenue against 4,324 staff, Carle Health's $324M against 16,500.
IRS_REVENUE = re.compile(r'IRS 990 \(via ProPublica\)[^\n]*?revenue \$([\d,]+)')
MIN_REVENUE_PER_STAFF = 40_000

# 9.4.2: not EBITDA (the guide's Loews line: adjusted EBITDA isn't a reported profit; 5 stored answers had stood on it alone,
# experiments/2026-10-08_ebitda_and_dated_purchases.ipynb).
SHOWS_STRENGTH = re.compile(r'\bprofit\w*|net income|operating income|\bsurplus|\bearnings\b|earnings per share|\bEPS\b|'
                            r'credit rating|\b(?:AAA|AA[+-]?|A[+-]|Aa[1-3]|Baa[1-3])\b|investment[- ]grade|cash reserves?|'
                            r'cash and (?:cash )?equivalents|cash (?:flow|position)|free cash|'
                            # 9.1.2: "underlying NPAT growth of 25.8%", "a record FY26 result" (ALS Global's results).
                            r'\bNPAT\b|record (?:years? of )?(?:FY ?\d{2,4} |fiscal (?:year )?\d{2,4} )?(?:financial )?(?:performance|results?|earnings)|'
                            # 9.1.3: net profit in the evidence's other languages (Eiffage's Russian Wikipedia figures).
                            r'чистая прибыль|bénéfice net|résultat net|Jahresüberschuss|Nettogewinn|beneficio neto|utilidad neta|'
                            r'utile netto|lucro líquido|nettowinst|nettoresultaat', re.I)


def own_items(prompt, today=None):
    """{'transparency': (n, level), 'size': [(n, level)], 'age': [(n, level)], 'finances': (n, level), 'stale_finances':
    (n, fiscal year end), 'implausible_size': [(n, level)]} from the prompt's SECTION items. A net-income line from an
    annual report over two years old sets no finances (8.25.13), and a 990's headcount too small for the employer its
    evidence describes sets no size (too_small: 8.25.17, 8.42.1)."""
    import claim_check
    import research_records
    out = {'transparency': None, 'size': [], 'age': [], 'finances': None, 'stale_finances': None, 'implausible_size': [], 'pay_ratio': None,
           'research': [], 'size_estimate': {}}
    many = None
    for n, item in claim_check.evidence_items(prompt).items():
        if item['section'] != SECTION:
            continue
        stated = TRANSPARENCY_ITEM.match(item['text'])
        if stated:
            level = next((name for name, words in TRANSPARENCY_WORDS.items() if words == stated.group(1)), None)
            if level:
                out['transparency'] = (n, level)
            continue
        size = SIZE_ITEM.search(item['text'])
        if size:
            count = int(size.group(1).replace(',', ''))
            if 'propublica' in (item.get('domain') or ''):
                many = stated_employees(prompt) if many is None else many
                if too_small(count, many):   # a 990 too small to be the whole employer (plausible; 8.25.17, 8.42.1)
                    out['implausible_size'].append((n, size_level(count)))
                    continue
                out['size_estimate'][n] = count   # 9.72.1: a 990 payroll's estimate is a floor, never a ceiling
            out['size'].append((n, size_level(count)))
        age = AGE_ITEM.search(item['text'])
        if age:
            out['age'].append((n, age_level(int(age.group(1)))))
        finances = FINANCE_ITEM.search(item['text'])
        if finances and current_year_end(finances.group(2), today):
            out['finances'] = (n, 'strong' if finances.group(1) == 'net income' else 'uncertain')
        elif finances:
            out['stale_finances'] = (n, finances.group(2))
        ratio = PAY_RATIO_ITEM.search(item['text'])
        if ratio and current_year_end(ratio.group(1), today):
            value = float(ratio.group(2).replace(',', ''))
            out['pay_ratio'] = (n, pay_ratio_level(value), value)
        researched = research_records.item_level(item['text'])
        if researched:
            out['research'].append((n, researched, item['text']))
    return out


SIZE_ORDER = [level for _, level in reversed(SIZE_BANDS)]


# 9.72.1: workforce counts the size floor also reads, beyond headcount_in's phrasings: a directory's band ("1001 to 5000
# Employees", "201-500 employees": its lower bound) and a count written straight before the noun ("The Guthrie Clinic's
# 6,500 caregivers"). Never a year written without a comma.
FLOOR_COUNT = re.compile(
    r'(?<![\d,.$])(\d{1,3}(?:,\d{3})+|\d{2,7})\s*(?:\+|or more)?\s*(?:(?:to|-|–)\s*\d[\d,]*\s*)?(?:full[- ]time\s+)?'
    r'(?:employees|staff members|staff|team members|associates|caregivers|colleagues|personnel)\b', re.I)


FLOOR_NOT_BEFORE = re.compile(r'\b(?:from|ranging|between|estimated)\b|[\d,.]\s*$', re.I)
FLOOR_NOT_AFTER = re.compile(r'\s*(?:(?:and|&|or|,)?\s*(?:volunteers|users|development|costs?|expenses?|salar)|[:|]?\s*\d)', re.I)   # or a label: 'VA 22042 Employees 201 to 500'


def floor_count(text):
    """The largest workforce count a text states for the size floor (headcount_in, plus FLOOR_COUNT's): 0 when none."""
    best = headcount_in(text)
    for match in FLOOR_COUNT.finditer(text):
        raw = match.group(1)
        if ',' not in raw and len(raw) == 4 and 1900 <= int(raw) <= 2099:
            continue
        before, after = text[max(0, match.start() - 30):match.start()], text[match.end():match.end() + 25]
        # Not a count of this employer's staff: a pay site's sample ("estimated from 512 employees, users"), other
        # organisations' ("staff ranging from 400 to more than 1000"), a table's figure ("35,808 Staff development") or
        # staff and volunteers together.
        if FLOOR_NOT_BEFORE.search(before) or FLOOR_NOT_AFTER.match(after):
            continue
        number = int(raw.replace(',', ''))
        if number <= 3_000_000:
            best = max(best, number)
    return best


# 9.116.2 (review lead 6): a Form 990 profile page of the employer in any section (an own search's IntelliSpect, Cause IQ,
# Charity Navigator or Candid page) states the 990's own employee count (Part I line 5), the filing's headcount, and it leads
# the payroll estimate when it states more: Boys & Girls Clubs of the Capital Area's IntelliSpect page states "Employees 272"
# while the payroll estimate gave about 70, and the estimate had held it small, which hid it. Only a page whose title names
# the employer, only its "Employees N" field, and never more than eight times the estimate (an average pay under $7,500: a
# garbled snippet, as Cause IQ's "employees 7,002" beside a $16.5M payroll).
FORM_990_HOSTS = re.compile(r'(?:^|\.)(?:intellispect\.co|causeiq\.com|charitynavigator\.org|candid\.org|guidestar\.org|'
                            r'projects\.propublica\.org|nonprofitfigures\.com|instrumentl\.com)$', re.I)
FORM_990_WORDS = re.compile(r'\bForm\s+990s?\b|\b990s?\s*(?:&|and)\s*Financials\b|\bNonprofit Profile\b', re.I)
# 9.116.4: IntelliSpect prints the year's change before the count ("Employees +6 127", "Employees \\-5 135"), Cause IQ the
# count after "Num. employees." ("Num. employees. 158. 2025").
FORM_990_EMPLOYEES = re.compile(r'\b(?:Num\.\s*)?Employees\.?\s*[:|]?\s*(?:\\?[+\-−]\s?\d{1,6}\s+)?(\d{1,3}(?:,\d{3})+|\d{1,6})\b'
                                r'(?!\s*(?:to|-|–|\+)\s*\d)(?![,]\d)', re.I)
FORM_990_MAX_RATIO = 8


def form_990_headcount(item, company):
    """The employee count a Form 990 profile page of this employer states ("Employees 272"), else 0."""
    import public_records as pr
    text = item.get('text') or ''
    domain = (item.get('domain') or '').lower().removeprefix('www.')
    if not (FORM_990_HOSTS.search(domain) or FORM_990_WORDS.search(text)):
        return 0
    employer = pr.norm(company or '')
    if not employer or employer not in pr.norm(text.split(' — ')[0]):
        return 0
    counts = [int(m.group(1).replace(',', '')) for m in FORM_990_EMPLOYEES.finditer(text)]
    return max(counts, default=0)


def size_floor(n, level, estimate, audit, prompt):
    """9.72.1: a Form 990's payroll estimate (salaries over TYPICAL_PAY a head) is a floor on the employer's size, never a
    ceiling. When an item of the employer's own evidence (what it is, public records), or the item the answer's size cites,
    states more staff than the estimate (floor_count), and that count is a larger size level, the size follows the stated
    count and cites its item (Guthrie and RHA, systems of thousands, had been held at medium by a 990 of a few hundred;
    the lower-bound rule of howToGradeEvidenceBased.md). An SEC annual report's own headcount still leads (it comes first
    in own_items). Returns (item number, level)."""
    import claim_check
    items = claim_check.evidence_items(prompt or '')
    found = [(floor_count(item['text']), m) for m, item in items.items()
             if (item.get('section') or '').startswith(('What the employer is', 'Public records'))]
    company = re.search(r'^- Company: (.+)$', prompt or '', re.M)
    found += [(count, m) for m, item in items.items() for count in [form_990_headcount(item, company.group(1) if company else '')]
              if 0 < count <= FORM_990_MAX_RATIO * estimate]
    cited = audit.get('organisation_size_source')
    if isinstance(cited, int) and cited != n and cited in items:
        found.append((floor_count(items[cited]['text']), cited))
    count, source = max(found, default=(0, None))
    if source is not None and count > estimate and SIZE_ORDER.index(size_level(count)) > SIZE_ORDER.index(level):
        return source, size_level(count)
    return n, level


def apply(answer_text, prompt, today=None):
    """The answers our measures set, citing their items: (answer text, [what changed]). Pay transparency from this site's
    measure; size from a filing's headcount (an annual report's before a 990's estimate); age raised to the oldest a
    filing shows; finances from the annual reports' net income (unless the model found distress or a closure), and an
    answer resting on an annual report over two years old falls back to `stable` (8.25.13)."""
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, []
    rubric = answer.get('rubric')
    if not isinstance(rubric, dict):
        return answer_text, []
    items, changed = own_items(prompt, today), []
    qol, audit = rubric.setdefault('qualityOfLife', {}), rubric.setdefault('audit', {})
    # 9.1.4: review numbers read from Craft.co's template ratings (claim_check.craft_template) aren't reviews: they go.
    import claim_check
    if isinstance(qol.get('review_numbers_source'), int) and \
            claim_check.craft_template(claim_check.evidence_items(prompt or '').get(qol['review_numbers_source'])):
        for key in ('review_rating', 'rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security', 'rating_management',
                    'rating_culture', 'rating_career', 'recommend_pct', 'ceo_approval_pct'):
            if qol.get(key) is not None:
                qol[key] = None
        qol['review_numbers_source'] = None
        changed.append("review numbers dropped (Craft.co's template ratings, not reviews)")
    if items['pay_ratio']:
        changed += exec_pay_from_ratio(audit, items['pay_ratio'], prompt)
    if items['research']:
        changed += research_from_records(rubric.setdefault('impact', {}), items['research'])
    if items['transparency']:
        n, level = items['transparency']
        if (qol.get('compensation_transparency'), qol.get('compensation_transparency_source')) != (level, n):
            qol['compensation_transparency'], qol['compensation_transparency_source'] = level, n
            changed.append(f'compensation_transparency {level}')
    if items['size']:
        n, level = items['size'][0]   # in order: the annual report (SEC) before the 990's estimate (IRS)
        if n in items['size_estimate']:
            n, level = size_floor(n, level, items['size_estimate'][n], audit, prompt)
        if (audit.get('organisation_size'), audit.get('organisation_size_source')) != (level, n):
            audit['organisation_size'], audit['organisation_size_source'] = level, n
            changed.append(f'organisation_size {level}')
    elif audit.get('organisation_size_source') in {n for n, _level in items['implausible_size']}:
        count, n = stated_employees_item(prompt)
        if count:
            level = size_level(count)
            audit['organisation_size'], audit['organisation_size_source'] = level, n
            changed.append(f'organisation_size {level} (the 990 it cited is too small to be the whole employer)')
    if items['age']:
        n, level = max(items['age'], key=lambda pair: AGE_ORDER.index(pair[1]))
        given = audit.get('operating_history')
        if given not in AGE_ORDER or AGE_ORDER.index(level) > AGE_ORDER.index(given):
            audit['operating_history'], audit['operating_history_source'] = level, n
            changed.append(f'operating_history {level}')
    # A filing's profit shows at least `strong`; an outside source's exceptional strength (8.33.0's Titanium) stands above it.
    if items['finances'] and audit.get('financial_health') not in WORSE_FINANCES \
            and not (items['finances'][1] == 'strong' and audit.get('financial_health') == 'exceptional_strength'):
        n, level = items['finances']
        if (audit.get('financial_health'), audit.get('financial_health_source')) != (level, n):
            audit['financial_health'], audit['financial_health_source'] = level, n
            changed.append(f'financial_health {level}')
    elif (items['stale_finances'] and audit.get('financial_health') in ('strong', 'uncertain')
          and audit.get('financial_health_source') == items['stale_finances'][0]):
        audit['financial_health'] = 'stable'
        changed.append(f"financial_health stable (the annual report it cites ended {items['stale_finances'][1]})")
    elif audit.get('financial_health') in ('strong', 'exceptional_strength'):
        import claim_check
        cited = claim_check.evidence_items(prompt).get(audit.get('financial_health_source'))
        text = (cited or {}).get('text') or ''
        # Our 990 item's revenue over its expenses is a reported surplus (8.33.1), when the 990 can be the whole employer's.
        # One year's surplus shows `strong`, not 8.33.0's exceptional strength (years of it, with large reserves).
        revenue, staff = IRS_REVENUE.search(text), stated_employees(prompt)
        whole = not (revenue and staff >= 1000 and int(revenue.group(1).replace(',', '')) < MIN_REVENUE_PER_STAFF * staff)
        if not SHOWS_STRENGTH.search(text) and (claim_check.irs_surplus(text) or 0) > 0 and whole:
            if audit['financial_health'] == 'exceptional_strength':
                audit['financial_health'] = 'strong'
                changed.append("financial_health strong (one year's 990 surplus shows strength, not exceptional strength)")
        # A strong agency grade too (8.42.14: Nationwide's "rated A+ by both A.M. Best and Standard & Poor's").
        elif not (cited and (SHOWS_STRENGTH.search(text) or claim_check.STRONG_RATING.search(text))):
            audit['financial_health'] = 'stable'
            changed.append('financial_health stable (no profit, cash or credit rating cited)')
    elif audit.get('financial_health') == 'uncertain':
        import claim_check
        cited = claim_check.evidence_items(prompt).get(audit.get('financial_health_source'))
        revenue = IRS_REVENUE.search((cited or {}).get('text') or '')
        staff = stated_employees(prompt)
        if revenue and staff >= 1000 and int(revenue.group(1).replace(',', '')) < MIN_REVENUE_PER_STAFF * staff:
            audit['financial_health'] = 'stable'
            changed.append('financial_health stable (the cited 990 is too small to be the whole employer)')
    if audit.get('transparency') == 'high':
        import claim_check
        if not filing_in_evidence(claim_check.evidence_items(prompt)):
            audit['transparency'] = 'moderate'
            changed.append('transparency moderate (no filing or annual report in the evidence)')
    return (json.dumps(answer, ensure_ascii=False) if changed else answer_text), changed


if __name__ == '__main__':
    import sys
    keys = [k.lower() for k in sys.argv[1:]]
    index = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
    cache = sqlite3.connect(f'file:{JOBS_DB}?mode=ro', uri=True, timeout=60)
    employers = {}
    for key in keys:
        name = (index.execute('SELECT name FROM employers WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
        row = cache.execute('SELECT ai_prompt FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        employers[key] = (name, row[0] if row else '')
    for key, measured in measure(employers).items():
        print(f"{employers[key][0]}: transparency {measured['transparency']}")
        for fact in measured['filings']:
            print(f"    {fact['kind']} {fact['level']}: {fact['text']}")


# 9.90.0 (the owner, 2026-10-20: "bigger companies need bigger impacts"): the staff count an intensity reading divides by.
# headcount_in's stated counts, else a directory band's lower bound ("1,001 to 5,000 employees", "10,001+ employees").
STAFF_BAND = re.compile(r'\b(\d{1,3}(?:,\d{3})+|\d{1,6})\s*(?:\+|(?:to|-|–|—)\s*(?:\d{1,3}(?:,\d{3})+|\d{1,6}))\s*(?:employees|staff|workers)\b', re.I)


def evidenced_staff(prompt, notme=()):
    """The staff count the employer's own evidence states (stated_employees), else the largest headcount any evidence item
    states, else a directory band's lower bound in its sections (the largest such bound, so a per-staff figure is never
    overstated); 0 when none (no per-staff reading). Items on the answer's `notme:` line (`notme`, item numbers) never set it,
    nor does a population or people-served count (headcount_in, 9.98.1)."""
    if notme:
        drop = re.compile(r'^\[(' + '|'.join(str(int(n)) for n in sorted(notme)) + r')\]\s')
        prompt = '\n'.join(line for line in prompt.split('\n') if not drop.match(line))
    stated = stated_employees(prompt)
    if stated:
        return stated
    start = prompt.find('## Research evidence')
    # Then a headcount any evidence item states in those phrasings (its own report's "10,405 employees in 2024"): the
    # largest, so a per-staff figure is never overstated.
    anywhere = headcount_in(prompt[start:] if start >= 0 else '')
    if anywhere:
        return anywhere
    sections = re.split(r'^### ', prompt[start:] if start >= 0 else '', flags=re.M)
    text = ' '.join(section for section in sections if section.startswith(('What the employer is', 'Public records')))
    bands = [int(m.group(1).replace(',', '')) for m in STAFF_BAND.finditer(text)]
    bands = [b for b in bands if b > 0]
    return max(bands, default=0)
