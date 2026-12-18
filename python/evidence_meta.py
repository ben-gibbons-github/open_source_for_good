"""What an evidence item is, for the scorecard's rules (scorecard v6, 2026-10-03, the user's calls after the hand-scored
benchmark; python/experiments/2026-10-03_scoring_improvements.ipynb):

- **Review pages.** A review site's page is one of: the employer's own aggregate page (`main`: its overall rating and
  sub-ratings, from all its reviews; a whole country's page counts), its interview page (`interviews`), or a narrower page
  the research no longer keeps and the scorecard doesn't count: a single review (`single`), reviews filtered by a keyword
  or topic (`filtered`: Glassdoor's "layoff" reviews), by a job title (`role`), or by a city, metro area or state
  (`place`). On 45 hand-scored employers, such pages were behind Jobgether's 100% recommend (a handful of reviews),
  Mavis Tire's 5.0 rating (one review) and Trinity Health's "significant layoffs" ("layoff" reviews).
- **Review counts.** How many reviews an aggregate page covers ("(13,146 total reviews)", "Reviews (95)", "12,059 reviews"),
  so a rating from a few reviews is pulled toward the ordinary 3.5 (scorecard v6 REVIEW_EVIDENCE).
- **The employer's own description** (its site, careers pages, applicant-tracking pages and job ads): a mission area
  cited only to it doesn't count (v6 MISSION_SOURCES), as a judgement about how it treats staff doesn't (claim_check).
- **Official registers**: an IRS 990 filing (via ProPublica), the IRS exempt-organisation list or the Charity Commission
  register: a registered nonprofit.
- **Dates**: an undated item takes the latest date its text states, none after today (search_first has done this for new
  research since 2026-10-03; stored prompts get it when they're scored).

One definition: server/src/searching/scorecard/EvidenceMeta.ts ports it, and its parity test reads
EvidenceMeta.parity.json, written by `python3 python/evidence_meta.py --fixture`.
"""
from __future__ import annotations

import datetime
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# ── Review pages ─────────────────────────────────────────────────────────────────────────────────
# Employee review sites (not customer reviews: Yelp, Trustpilot and Google ratings are customers' views of what it sells).
REVIEW_HOST = re.compile(r'(?:^|\.)(?:glassdoor|indeed|comparably|kununu|ambitionbox|careerbliss|repvue|teamblind|jobcase|breakroom|'
                         r'inhersight|fairygodboss|zippia|vault|payscale|seek|jobstreet|jobplanet|openwork|vorkers)\.[a-z.]+$', re.I)
# Kinds of review page the research drops and the scorecard doesn't count.
NARROW_KINDS = ('single', 'filtered', 'role', 'place')
GLASSDOOR_SINGLE = re.compile(r'-RVW\d+', re.I)
GLASSDOOR_KEYWORD = re.compile(r'_KH\d', re.I)          # reviews mentioning a word ("CBRE "benefit" Reviews")
GLASSDOOR_TITLE = re.compile(r'_KO\d', re.I)            # reviews by a job title ("CBRE Building Engineer Reviews")
GLASSDOOR_PLACE = re.compile(r'_IL\.\d+,\d+_I[CMS]\d', re.I)   # a city (IC), metro area (IM) or state (IS); a country (IN) is kept
GLASSDOOR_PAGES = re.compile(r'^/(?:Reviews|Interview|Overview)/', re.I)
INDEED_REVIEW = re.compile(r'^/cmp/[^/]+/reviews/[^/]+', re.I)   # /cmp/Schnucks/reviews/fun-and-a-great-workout?id=...
INDEED_COMPANY = re.compile(r'^/cmp/[^/]+(?:/reviews)?/?$', re.I)
SINGLE_TITLE = re.compile(r'\bEmployee Review\b|\bReview:\s', re.I)


def review_kind(domain, url, title=''):
    """The kind of review page an item is ('main', 'interviews', 'single', 'filtered', 'role', 'place', 'other'), or None
    when it isn't on a review site."""
    host = (domain or urlparse(url or '').netloc or '').lower().removeprefix('www.')
    if not REVIEW_HOST.search(host):
        return None
    parsed = urlparse(url or '')
    path, query = parsed.path or '', parse_qs(parsed.query or '')
    if 'glassdoor.' in host:
        if not GLASSDOOR_PAGES.search(path):
            return 'other'   # job listings, salaries, benefits
        if GLASSDOOR_SINGLE.search(path):
            return 'single'
        if GLASSDOOR_KEYWORD.search(path):
            return 'filtered'
        if GLASSDOOR_TITLE.search(path):
            return 'role'
        if GLASSDOOR_PLACE.search(path):
            return 'place'
        return 'interviews' if path.lower().startswith('/interview/') else 'main'
    if 'indeed.' in host:
        if INDEED_REVIEW.search(path) or 'id' in query and '/reviews' in path:
            return 'single'
        if not path.lower().startswith('/cmp/'):
            return 'other'   # job ads, comparisons, career guides
        if 'ftopic' in query or 'ftext' in query:
            return 'filtered'
        if 'fjobtitle' in query:
            return 'role'
        if 'floc' in query:
            return 'place'
        return 'main' if INDEED_COMPANY.search(path) else 'other'
    if SINGLE_TITLE.search(title or ''):
        return 'single'
    return 'main'


NUMBER = r'(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?\s*[kK]|\d+)'
REVIEW_COUNTS = [
    re.compile(r'\breviews?\s*\(\s*' + NUMBER + r'\s*\)', re.I),                                   # Reviews (37,308)
    re.compile(r'\(\s*' + NUMBER + r'\s+(?:total\s+)?reviews?\s*\)', re.I),                         # (13,146 total reviews)
    re.compile(r'\bbased on\s+' + NUMBER + r'\s+(?:\w+\s+){0,2}?(?:reviews?|ratings?)\b', re.I),     # based on 1,234 reviews
    # Out of 1276 Acelero Learning employee reviews (never "3.7 out of 5 stars. ... Write a review")
    re.compile(r'\bout of\s+' + NUMBER + r'\s+(?!stars?\b)(?:[A-Za-z&\'.-]+\s+){0,6}?employee\s+reviews?\b', re.I),
    re.compile(NUMBER + r'\+?\s+(?:total\s+|employee\s+|company\s+|anonymous\s+)?reviews?\b', re.I),  # 12,059 reviews
]


def _number(text):
    raw = text.strip().lower().replace(' ', '')
    if raw.endswith('k'):
        return int(round(float(raw[:-1].replace(',', '.') if raw.count(',') == 1 and '.' not in raw else raw[:-1].replace(',', '')) * 1000))
    return int(raw.replace(',', '').replace('.', ''))


# AmbitionBox titles its page "Reviews by 700+ Employees": a floor for the page's count (9.2.6). A smaller number found first
# is a sub-statistic's ("based on 52 reviews" for FORVIA HELLA's work-from-home figure), and with none found it is the count.
REVIEWS_BY = re.compile(r'\breviews?\s+by\s+' + NUMBER + r'\+?\s+employees\b', re.I)


# 9.99.1 (chief a run 83, 2026-10-21): pages copied as Markdown escape a decimal point or comma between digits ("5\\.0",
# "4\\.1 out of 5", "1\\,234 reviews"); every number reader sees the plain figure.
ESCAPED_NUMBER = re.compile(r'(?<=\d)\\([.,])(?=\d)')


def plain_numbers(text):
    """The text with Markdown-escaped decimal points and commas between digits unescaped ("5\\.0" -> "5.0")."""
    return ESCAPED_NUMBER.sub(r'\1', text or '')


def review_count(text):
    """How many reviews a page's text says it covers (the first statement found, by the patterns' order; at least the
    "Reviews by N+ Employees" of its title), else None."""
    text = plain_numbers(text)
    floor = REVIEWS_BY.search(text or '')
    floor = _number(floor.group(1)) if floor else None
    for pattern in REVIEW_COUNTS:
        match = pattern.search(text or '')
        if match:
            try:
                count = _number(match.group(1))
            except ValueError:
                continue
            if 0 < count < 5_000_000:
                return max(count, floor or 0)
    return floor if floor and floor < 5_000_000 else None


# ── The employer's own description of itself ─────────────────────────────────────────────────────
ATS_HOST = re.compile(r'(?:^|\.)(?:myworkdayjobs\.com|greenhouse\.io|lever\.co|ashbyhq\.com|applicantpro\.com|icims\.com|jobvite\.com|'
                      r'smartrecruiters\.com|taleo\.net|successfactors\.(?:com|eu)|workable\.com|bamboohr\.com|recruitee\.com|teamtailor\.com|'
                      r'breezy\.hr|paylocity\.com|ultipro\.com|ukg\.net|workforcenow\.adp\.com|jazzhr\.com|applytojob\.com|firststage\.co|'
                      r'pinpointhq\.com|dayforcehcm\.com|oraclecloud\.com|avature\.net)$', re.I)
# Job boards whose pages are an employer's ads or profile (seen in evidence, 2026-10-03), whatever the path.
JOB_BOARD_HOST = re.compile(r'(?:^|\.)(?:talents\.vaia\.com|startup\.jobs|ziprecruiter\.com|himalayas\.app|jobleads\.com|jobgether\.com|'
                            r'reqhunt\.com|remotive\.com|migratemate\.co|snagajob\.com|simplyhired\.com|monster\.com|careerbuilder\.com|'
                            r'jooble\.org|talent\.com|lensa\.com|jobright\.ai|tealhq\.com|dice\.com|wellfound\.com|themuse\.com)$', re.I)
JOB_AD_PATH = re.compile(r'/(?:jobs?|job-listing|careers?|vacanc(?:y|ies)|viewjob|job-detail|positions?|find-jobs)(?:/|$|\?)|-jobs\.html', re.I)
ROLE_LINE = re.compile(r"^- (Company|Employer's website): (.+)$", re.M)


def own_site(prompt):
    """(company name, website domain) from a prompt's role details: what tells the employer's own pages apart."""
    lines = dict(ROLE_LINE.findall(prompt or ''))
    domain = re.sub(r'^(?:https?://)?(?:www\.)?', '', lines.get("Employer's website", '').strip()).split('/')[0].lower()
    return lines.get('Company', '').strip(), domain


def self_description(domain, url, company, own_domain):
    """Whether an evidence item is the employer describing itself: its own site, a careers site named for it, an
    applicant-tracking page or a job ad."""
    host = (domain or '').lower().removeprefix('www.')
    name = re.sub(r'[^a-z0-9]', '', (company or '').lower())
    if own_domain and (host == own_domain or host.endswith('.' + own_domain)):
        return True
    # Its own name as the site's name, on any country or brand domain (velux.com for a job ad that gave velux.nl). Three
    # letters count when they are a whole label (ohb.de for OHB, wsp.com for WSP, jll.com for JLL; 2026-10-05).
    if len(name) >= 3 and name in host.split('.')[:-1]:
        return True
    if len(name) >= 4 and name in re.sub(r'[^a-z0-9]', '', host) and re.search(r'career|jobs|recruit|talent|^hr\.', host):
        return True
    if ATS_HOST.search(host) or JOB_BOARD_HOST.search(host):
        return True
    return bool(JOB_AD_PATH.search(urlparse(url or '').path))


# A public body's own site (a government, a public school or university, the NHS): what it says its mission is is a
# statutory remit, not marketing.
# Public bodies' own sites: government and education domains, and (2026-10-04) intergovernmental bodies' — the .int domain
# and the UN system's and other intergovernmental organisations' own .org domains (UNDP's mission had fallen back to ordinary).
OFFICIAL_HOST = re.compile(r'(?:^|\.)(?:gov|mil|gouv|gob|govt|gc|go|gv|edu|ac|sch|k12\.[a-z]{2}\.us)(?:\.[a-z]{2})?$|'
                           r'(?:^|\.)(?:canada\.ca|europa\.eu|admin\.ch|bund\.de|nhs\.uk|nhs\.net|hscni\.net)$|'
                           r'\.int$|(?:^|\.)(?:un\.org|undp\.org|unicef\.org|unhcr\.org|wfp\.org|unesco\.org|ilo\.org|fao\.org|worldbank\.org|imf\.org|unfpa\.org|unops\.org|unwomen\.org|ifad\.org|unido\.org|unaids\.org|unep\.org|unhabitat\.org|unrwa\.org|unv\.org|ifc\.org|oecd\.org|wto\.org|iaea\.org|paho\.org)$', re.I)


def official(domain):
    return bool(OFFICIAL_HOST.search((domain or '').lower().removeprefix('www.')))


# ── Official registers ───────────────────────────────────────────────────────────────────────────
REGISTRY_HOST = re.compile(r'(?:^|\.)(?:projects\.propublica\.org|apps\.irs\.gov|irs\.gov|register-of-charities\.charitycommission\.gov\.uk|'
                           r'charitycommission\.gov\.uk)$', re.I)
NOT_A_MATCH = re.compile(r'share this name|none clearly this employer', re.I)


def registry_record(domain, text):
    """Whether an item is an official register's record of the employer as a nonprofit or charity."""
    host = (domain or '').lower().removeprefix('www.')
    return bool(REGISTRY_HOST.search(host)) and not NOT_A_MATCH.search(text or '')


# ── Dates ────────────────────────────────────────────────────────────────────────────────────────
# A result with no date gets the latest date its text states (2026-10-03, the user's go-ahead): undated items let windowed
# answers stand on old matters (Velux's 2022 layoffs, Wistron NeWeb's 2009 FCC decree, Woodforest's 2019 breach). The
# latest date, so an item about a recent event is never pushed out of a window; dates after today are ignored.
MONTHS = {name: number for number, name in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}
MONTH = r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?'
TEXT_DATES = [
    (re.compile(r'\b((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b'), 'ymd'),        # 2019-08-08, 2019/08/08, 2019.10.09
    (re.compile(r'\b(\d{1,2})/(\d{1,2})/((?:19|20)\d{2})\b'), 'mdy'),                # 09/04/2019 (day first when the month can't be)
    (re.compile(MONTH + r'\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})\b', re.I), 'Mdy'),   # Nov 7, 2022
    (re.compile(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+' + MONTH + r',?\s+((?:19|20)\d{2})\b', re.I), 'dMy'),  # 7 November 2022
    (re.compile(r'((?:19|20)\d{2})年(\d{1,2})月(\d{1,2})日'), 'ymd'),                   # 2007年10月22日
]


def text_date(text, today=None):
    """The latest date a text states (YYYY-MM-DD), none after today; '' when it states none."""
    today = today or datetime.date.today()
    found = []
    for pattern, order in TEXT_DATES:
        for match in pattern.finditer(text or ''):
            a, b, c = match.groups()
            if order == 'ymd':
                year, month, day = int(a), int(b), int(c)
            elif order == 'mdy':
                year, month, day = (int(c), int(a), int(b)) if int(a) <= 12 else (int(c), int(b), int(a))
            elif order == 'Mdy':
                year, month, day = int(c), MONTHS[a[:3].lower()], int(b)
            else:
                year, month, day = int(c), MONTHS[b[:3].lower()], int(a)
            try:
                date = datetime.date(year, month, day)
            except ValueError:
                continue
            if date <= today:
                found.append(date)
    return max(found).isoformat() if found else ''


# ── An item's meta ───────────────────────────────────────────────────────────────────────────────
EVIDENCE_LINE = re.compile(r'^\[(\d+)\]\s+(\S+?)(?:,\s*(\d{4}-\d{2}-\d{2}))?:\s*(.*?)(?:\s+<(https?://[^>\s]+)>)?$')


# Press-release wires (2026-10-05, experiments/2026-10-05_mission_self_description): a release is its issuer announcing
# itself, so for the mission rule (scorecard.gate, guide 5.6) it is no source besides the employer's own description. A
# flag of its own: elsewhere a release can be someone else's words about the employer (a law firm's on a class action).
PRESS_WIRE = re.compile(r'(?:^|\.)(?:prnewswire\.com|prnewswire\.co\.uk|businesswire\.com|globenewswire\.com|accesswire\.com|'
                        r'einpresswire\.com|newsfilecorp\.com|prweb\.com|newswire\.ca|newswire\.com|prlog\.org|openpr\.com|issuewire\.com|'
                        r'mynewsdesk\.com|news\.cision\.com|presseportal\.de|ots\.at|pressat\.co\.uk)$', re.I)


def press_release(domain):
    return bool(PRESS_WIRE.search((domain or '').lower().removeprefix('www.')))


def item_meta(domain, date, text, url, company='', own_domain='', today=None):
    """{'date' (stated, else from its text), 'dated_from_text', 'review_kind', 'reviews', 'own', 'official', 'registry',
    'release' (a press-release wire's), 'blocked'}. blocked: the item's site is one research may not use while the site
    rules are on (research_sites.py): the scorecard counts a citation of it as none, so answers resting on it fall back."""
    import research_sites
    title = (text or '').split(' — ')[0]
    kind = review_kind(domain, url, title)
    inferred = '' if date else text_date(text, today)
    return {'date': date or inferred, 'dated_from_text': bool(inferred), 'review_kind': kind,
            'reviews': review_count(text) if kind in ('main', 'interviews') else None,
            'own': self_description(domain, url, company, own_domain), 'official': official(domain), 'registry': registry_record(domain, text),
            'release': press_release(domain), 'blocked': research_sites.blocked(url or domain)}


def prompt_evidence(prompt, today=None):
    """{n: {'domain', 'date', 'text', 'url', 'section', **item_meta}} for a prompt's numbered evidence."""
    company, own_domain = own_site(prompt)
    start = (prompt or '').find('## Research evidence')
    items, section = {}, ''
    for line in (prompt[start:].split('\n') if start >= 0 else []):
        heading = re.match(r'^###\s+(.*)', line)
        if heading:
            section = heading.group(1).strip()
            continue
        match = EVIDENCE_LINE.match(line)
        if match:
            n, domain, date, text, url = match.groups()
            items[int(n)] = {'domain': domain, 'text': text, 'url': url or '', 'section': section,
                             **item_meta(domain, date or '', text, url or '', company, own_domain, today)}
    return items


# ── Parity fixture for the server's port ─────────────────────────────────────────────────────────
FIXTURE = Path(__file__).resolve().parent.parent / 'server' / 'src' / 'searching' / 'scorecard' / 'EvidenceMeta.parity.json'
FIXTURE_TODAY = datetime.date(2026, 10, 3)


def fixture_cases(limit_per_kind=12):
    """Evidence lines from the stored prompts (every kind of review page, own sites, registers, undated items), each with
    Python's meta, for the server's parity test."""
    import sqlite3
    db = sqlite3.connect(f"file:{Path(__file__).resolve().parent.parent / 'server' / 'cache' / 'scraped_jobs.sqlite'}?mode=ro", uri=True, timeout=60)
    cases, seen = [], {}
    for (prompt,) in db.execute("SELECT ai_prompt FROM scraped_employer_cache WHERE prompt_version = '8.0' AND scorecard_json != '' ORDER BY employer_key"):
        company, own_domain = own_site(prompt)
        start = prompt.find('## Research evidence')
        for line in prompt[start:].split('\n'):
            match = EVIDENCE_LINE.match(line)
            if not match:
                continue
            _, domain, date, text, url = match.groups()
            meta = item_meta(domain, date or '', text, url or '', company, own_domain, FIXTURE_TODAY)
            bucket = (meta['review_kind'], meta['reviews'] is not None, meta['own'], meta['registry'], meta['dated_from_text'], meta['release'])
            if seen.get(bucket, 0) >= limit_per_kind:
                continue
            seen[bucket] = seen.get(bucket, 0) + 1
            cases.append({'company': company, 'ownDomain': own_domain, 'line': line, 'expected': meta})
    return cases


if __name__ == '__main__':
    if '--fixture' in sys.argv:
        cases = fixture_cases()
        FIXTURE.write_text(json.dumps({'today': FIXTURE_TODAY.isoformat(), 'cases': cases}, indent=1, ensure_ascii=False) + '\n')
        print(f'Wrote {len(cases)} cases to {FIXTURE}')
