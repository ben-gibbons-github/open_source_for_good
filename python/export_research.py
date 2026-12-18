"""Exports what the server's live prompt-8.0 research (server/src/searching/scorecard/EmployerResearch.ts) needs from
search_first.py and public_records.py, so Python stays the one definition: the review-rich searches (queries,
objectives, settings), the evidence section's wording and the "identified" rule. Also a parity fixture built only from
what's cached (searches, robots.txt signals, public records; nothing new is asked), which EmployerResearch.test.ts
checks the port against.

    python3 python/export_research.py [--out server/prompts/company_ai_v8/research.json]
                                      [--fixture server/src/searching/scorecard/research_parity.json]
"""
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
import argparse
import datetime
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import employer_ai as ea  # noqa: E402
import public_records as pr  # noqa: E402
import research_sites as rs  # noqa: E402
import search_first as sf  # noqa: E402

PROFILE = 'review_rich_v5_recall'
EVIDENCE = 'scorecard'
PROVIDER = 'parallel-fast'
# The keyless public records (what the practice runs used, and all the batch notebook finds without DOL and CourtListener keys).
PUBLIC_RECORD_SOURCES = ['sec', 'propublica']
FIXTURE_TEXT_CHARS = 1000
# The fixture's "today" (a result's date from its text is never after it), passed to EmployerResearch.test.ts.
FIXTURE_TODAY = datetime.date(2026, 9, 30)


def research_config():
    templates, settings = sf.RESEARCH_PROFILES[PROFILE]
    # The server ports these settings' behaviour only: fail here if they change shape.
    assert settings['facet_requests'] and not settings['one_request'] and settings['relevance_filter'] and settings['honour_ai_opt_out']
    assert settings['evidence_urls'] and settings['employer_hint'] and sf.PROVIDERS[PROVIDER]['api'] == 'parallel'
    assert all(isinstance(many, list) for many in templates.values())
    assert set(templates) <= set(settings['facet_objectives'])
    empty_records = pr.evidence_section({'alarms': [], 'facts': []}).split('\n')
    return {
        'profile': PROFILE,
        'provider': PROVIDER,
        'mode': sf.PROVIDERS[PROVIDER]['mode'],
        'pricePerRequest': sf.PROVIDERS[PROVIDER]['price'],
        'queryTemplates': templates,
        'objectives': {facet: settings['facet_objectives'][facet] for facet in templates},
        'facetTitles': {facet: sf.FACET_TITLES.get(facet, facet) for facet in templates},
        'maxResultsPerQuery': settings['max_results_per_query'],
        'maxChars': settings['max_chars'],
        # The AI crawlers whose robots.txt groups keep a page out of prompts (research_sites.py, 2026-10-03).
        'aiCrawlers': list(rs.AI_CRAWLERS),
        'noResults': no_results_line(),
        'evidenceInstructions': sf.evidence_instructions(EVIDENCE),
        'invalidJsonLine': sf.INVALID_JSON_LINE,
        # What tells the employer apart, added to every search's objective (search_first.employer_hint), and the prompt's
        # job-title line it reads (the server writes it into prompt 8.0's employer lines).
        'employerHint': {**{k: v for k, v in sf.EMPLOYER_HINT.items() if k != 'about_chars'}, 'aboutChars': sf.EMPLOYER_HINT['about_chars'],
                         'titleLine': sf.TITLE_LINE, 'aboutLinePrefix': sf.ABOUT_LINE_PREFIX},
        'unidentifiedLine': settings.get('unidentified_line', sf.UNIDENTIFIED_LINE),
        # Recall (2026-10-02): matters first within each facet, {legal_terms} for a job's country, whole-word names.
        'mattersFirst': bool(settings.get('matters_first')),
        # Scorecard v6 (2026-10-03): narrow review pages left out (python/evidence_meta.py, EvidenceMeta.ts).
        'dropNarrowReviews': bool(settings.get('drop_narrow_reviews')),
        'matterStopwords': sorted(sf.MATTER_STOPWORDS),
        'legalTerms': sf.LEGAL_TERMS,
        'countryAliases': sf.COUNTRY_ALIASES,
        'nameSuffixes': list(sf.NAME_SUFFIXES),
        # 2026-10-04: a name whose Company/Group/Co leaves one of these words is searched with it (search_first.search_name).
        'genericNameWords': sorted(sf.GENERIC_NAME_WORDS),
        # The evidence (2026-10-03): government pages keep a longer excerpt, pages a chatbot wrote are left out, and a
        # result with no date takes the latest date its text states (none after today).
        'governmentMaxChars': sf.GOVERNMENT_MAX_CHARS,
        # 2026-10-03: employee review pages keep a longer excerpt (the profile's review_max_chars).
        **({'reviewMaxChars': settings['review_max_chars']} if settings.get('review_max_chars') else {}),
        'governmentHost': sf.GOVERNMENT_HOST.pattern,
        'aiWritten': {'url': sf.AI_WRITTEN_URL.pattern, 'text': sf.AI_WRITTEN_TEXT.pattern},
        'textDates': [{'pattern': pattern.pattern, 'order': order, 'ignoreCase': bool(pattern.flags & re.I)} for pattern, order in sf.TEXT_DATES],
        # What each evidence section's search asked, by its title (the citations drawer, the owner's call, 2026-10-05): every
        # profile's facets, the deep ones and the tier call's strengths search included.
        'sectionSearches': section_searches(),
        'publicRecords': {'sources': PUBLIC_RECORD_SOURCES, 'years': pr.DEFAULT_RULES['years'], 'secBankruptcyAlarm': pr.DEFAULT_RULES['sec_bankruptcy'],
                          'title': empty_records[0], 'noRecords': empty_records[1],
                          # Lines with their page numbered on from the search results, as evidence items answers can cite.
                          'numbered': bool(settings.get('numbered_records'))},
    }


def section_searches():
    """{evidence section title: its search's phrasings} for every facet research asks ({name} and the like still in them)."""
    facets = {**sf.RESEARCH_PROFILES['review_rich_v5_deep'][0], 'strengths': sf.STRENGTHS_QUERIES}
    return {sf.FACET_TITLES.get(facet, facet): list(phrasings if isinstance(phrasings, list) else [phrasings]) for facet, phrasings in facets.items()}


def no_results_line():
    """What gather() writes under a facet with nothing kept."""
    record = {'name': 'Acme', 'inputs': {'company': 'Acme', 'location': ''}}
    templates, settings = sf.RESEARCH_PROFILES[PROFILE]
    evidence, _ = sf.gather(record, PROVIDER, templates, StubSearch([[] for _ in templates]), StubRobots(()), settings)
    return evidence.split('\n')[1]


class CachedRobots(sf.RobotsSignals):
    """robots.txt signals as last read (however old); a site never read states none. Never fetches. No site decisions:
    the fixture checks the port's evidence, and ResearchSites.test.ts checks the decisions."""
    PRUNE_EXPIRED = False

    def entry(self, origin):
        return self.cache.get(origin) or {'rules': [], 'ours': [], 'ai': {}}

    def signals_for(self, url):
        from urllib.parse import urlparse
        parsed = urlparse(url)
        entry = self.cache.get(f'{parsed.scheme}://{parsed.netloc}') or {'rules': []}
        path = parsed.path + (f'?{parsed.query}' if parsed.query else '')
        signals = {}
        for rule_path, rule_signals in sorted(entry['rules'], key=lambda rule: len(rule[0])):
            if not rule_path or self.matches(rule_path, path):
                signals.update(rule_signals)
        return signals


class CachedOnly:
    """A search cache that never searches: a miss raises, and the record is left out of the fixture."""

    def __init__(self, cache):
        self.cache = cache

    def get(self, key):
        row = self.cache.get(key)
        if row is None:
            raise LookupError('not cached')
        return row

    def put(self, row):
        raise LookupError('not cached')


class Trimmed:
    """Cached searches with each result's text cut to FIXTURE_TEXT_CHARS (keeps the fixture small; the expected
    evidence is worked out from the same cut text)."""

    def __init__(self, cache):
        self.cache = cache

    def get(self, key):
        row = self.cache.get(key)
        return {**row, 'results': [{**result, 'text': result.get('text', '')[:FIXTURE_TEXT_CHARS]} for result in row['results']]}

    def put(self, row):
        self.cache.put(row)


class FixedRecords:
    """Public-record answers from a dict (trimmed copies of the cached ones)."""

    def __init__(self, values):
        self.values = values

    def get_or(self, key_parts, fetch):
        return self.values.get(json.dumps(key_parts))


def trimmed_records(record, records_cache, tickers_file, since):
    """What sec() and propublica() read for this employer, cut down to the fields they use: (inputs for the server, values)."""
    name = record['inputs'].get('company') or record['name']
    employer = pr.norm(name)
    ticker_rows = [row for row in json.loads(Path(tickers_file).read_text()).values() if pr.norm(row['title']) == employer]
    values, inputs = {}, {'secTickerRows': [{'cik_str': row['cik_str'], 'title': row['title']} for row in ticker_rows], 'secSubmissions': {},
                          'propublicaSearch': None, 'propublicaOrgs': {}}
    if ticker_rows:
        cik = ticker_rows[0]['cik_str']
        data = records_cache.get(['sec-submissions', cik])
        if data is not None:
            recent = (data.get('filings') or {}).get('recent') or {}
            count = min((len(values_) for values_ in recent.values()), default=0)
            # The filings in the window (enough to count), and the two oldest, which the window leaves out.
            keep = sorted(set([i for i in range(count) if str(recent['filingDate'][i]) >= since][:80] + list(range(count))[-2:]))
            data = {'name': data.get('name'), 'filings': {'recent': {field: [recent[field][i] for i in keep] for field in ('form', 'filingDate', 'items')}}}
            inputs['secSubmissions'][str(cik)] = data
            values[json.dumps(['sec-submissions', cik])] = data
    params = {'q': sf.clean_name(name)}
    found = records_cache.get(['propublica-search', params])
    if found is not None:
        found = {'organizations': [{field: org.get(field) for field in ('name', 'ein', 'city', 'state')} for org in (found.get('organizations') or [])]}
        inputs['propublicaSearch'] = found
        values[json.dumps(['propublica-search', params])] = found
        for org in found['organizations']:
            detail = records_cache.get(['propublica-org', org['ein']])
            if detail is not None:
                filings = (detail.get('filings_with_data') or [])[:1]
                detail = {'filings_with_data': [{field: filing.get(field) for field in ('tax_prd_yr', 'totrevenue', 'totfuncexpns', 'totassetsend', 'totliabend')}
                                                for filing in filings]}
                inputs['propublicaOrgs'][str(org['ein'])] = detail
                values[json.dumps(['propublica-org', org['ein']])] = detail
    return inputs, values, ticker_rows


def public_section(record, values, ticker_rows, since, first_number=None):
    """public_records.check() for SEC and ProPublica on the trimmed values, as the prompt shows it."""
    cache = FixedRecords(values)
    pr._TICKERS.clear()
    for row in ticker_rows:
        pr._TICKERS.setdefault(pr.norm(row['title']), row['cik_str'])
    original = pr._sec_companies
    pr._sec_companies = lambda cache_dir: pr._TICKERS
    try:
        out = {}
        for source in PUBLIC_RECORD_SOURCES:
            if source == 'propublica' and (out.get('sec') or {}).get('facts'):   # as check(): a company the SEC lists
                out[source] = {'status': 'ok: a company the SEC lists', 'facts': [], 'alarms': []}
                continue
            try:
                out[source] = pr.sec(record, cache, pr.DEFAULT_RULES, since, None) if source == 'sec' else pr.propublica(record, cache, pr.DEFAULT_RULES, since)
            except Exception as error:  # noqa: BLE001 - as check() does
                out[source] = {'status': f'error: {str(error)[:160]}'}
    finally:
        pr._sec_companies = original
        pr._TICKERS.clear()
    result = {'alarms': [a for r in out.values() for a in r.get('alarms') or []], 'facts': [f for r in out.values() for f in r.get('facts') or []],
              # As check() gives them: each line with its page, alarms first (numbered when the profile numbers records).
              'items': [(f'ALERT: {a}', r.get('url')) for r in out.values() for a in r.get('alarms') or []]
                       + [(f, r.get('url')) for r in out.values() for f in r.get('facts') or []]}
    return pr.evidence_section(result, first_number), result


INDEX = HERE.parent / 'server' / 'cache' / 'search_index.sqlite'
_index = None


def live_record(key):
    """A live employer as experiments/2026-09-30_search_context.ipynb asked about it: its most common job, and the
    website and "about" the page checks stored."""
    import sqlite3
    representative_title(key)
    row = _index.execute('SELECT title, location, url, count(*) c FROM jobs WHERE employer_key = ? AND dup = 0 GROUP BY title ORDER BY c DESC LIMIT 1', (key,)).fetchone()
    cache = sqlite3.connect(f"file:{HERE.parent / 'server' / 'cache' / 'scraped_jobs.sqlite'}?mode=ro", uri=True, timeout=60)
    name = cache.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    context = cache.execute('SELECT website, about FROM employer_context WHERE employer_key = ?', (key,)).fetchone()
    if not row or not name:
        return None
    lines = ([f"- Employer's website: {context[0]}"] if context and context[0] else []) \
        + ([sf.ABOUT_LINE_PREFIX + context[1].replace('"', "'") + '"'] if context and context[1] else [])
    return {'name': name[0], 'employer_key': key,
            'inputs': sf.with_job_title({'company': name[0], 'location': row[1], 'source_url': row[2] or '', 'source': '', 'employer_context': '\n'.join(lines)}, row[0])}


def representative_title(key):
    """The employer's most common job title in the search index ('' when it has none), as experiments/2026-09-30_search_context.ipynb."""
    global _index
    import sqlite3
    if _index is None:
        _index = sqlite3.connect(f'file:{INDEX}?mode=ro', uri=True, timeout=60)
    row = _index.execute('SELECT title, count(*) c FROM jobs WHERE employer_key = ? AND dup = 0 GROUP BY title ORDER BY c DESC LIMIT 1', (key,)).fetchone()
    return row[0] if row else ''


# Live 8.0 employers join the golden ones in the fixture for what those lack: an employer website, pages whose sites
# opted out, SEC filings, public-record alerts, several nonprofits of one name.
WANTED = {'domain': 4, 'opted_out': 3, 'sec': 4, 'alarm': 2, 'shared_name': 1}


def fixture_cases(results_dir, size):
    results_dir = Path(results_dir)
    templates, settings = sf.RESEARCH_PROFILES[PROFILE]
    settings = {**settings, 'today': FIXTURE_TODAY}
    template = (HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / 'prompt.txt').read_text()
    search_cache = Trimmed(CachedOnly(sf.SearchCache(results_dir / 'search_cache' / f'{PROVIDER}.jsonl')))
    robots = CachedRobots(results_dir / 'robots_signals.json')
    records_cache = pr.RecordsCache(results_dir / 'public_records_cache.jsonl')
    since = (datetime.date(2026, 9, 30) - datetime.timedelta(days=365 * pr.DEFAULT_RULES['years'])).isoformat()
    instructions = sf.evidence_instructions(EVIDENCE)

    def case(record, full_prompt):
        record = {**record, 'inputs': sf.with_job_title(record['inputs'], representative_title(record['employer_key']))}
        prompt = ea.fill_template(template, record['inputs'])
        parsed = sf.Researcher.record_for(None, prompt, record['name'], record['employer_key'])
        try:
            evidence, stats = sf.gather(parsed, PROVIDER, templates, search_cache, robots, settings)
        except LookupError:
            return None
        searches = []
        for facet, facet_queries in sf.build_queries(parsed, templates).items():
            objective = sf.facet_objective(parsed, facet, settings.get('facet_objectives'), settings.get('employer_hint', False))
            [(_, results, _, _)] = sf.search(PROVIDER, facet_queries, objective, search_cache, True, settings['max_chars'])
            searches.append({'facet': facet, 'queries': facet_queries, 'objective': objective, 'results': results})
        urls = {result['url'].split('#')[0] for search in searches for result in search['results'] if result.get('url')}
        records_inputs, values, ticker_rows = trimmed_records(parsed, records_cache, results_dir / 'sec_company_tickers.json', since)
        first = (max((int(n) for n in re.findall(r'^\[(\d+)\]', evidence, re.M)), default=0) + 1) if settings.get('numbered_records') else None
        section, public = public_section(parsed, values, ticker_rows, since, first)
        # The role details are all the research reads from a prompt; a few cases carry the whole prompt, to check the finished one.
        start = prompt.index('## Role Details')
        return {
            'employerName': record['name'],
            'prompt': prompt if full_prompt else prompt[start:prompt.index('\n\n', start)] + '\n',
            'since': since,
            'searches': searches,
            'allowed': {url: robots.allowed(url) for url in sorted(urls)},
            'publicRecords': records_inputs,
            'expected': {
                'record': {'company': parsed['inputs']['company'], 'location': parsed['inputs']['location'], 'context': parsed['inputs']['employer_context']},
                'name': sf.clean_name(parsed['inputs'].get('company') or parsed['name']),
                'domain': sf.employer_domain(parsed['inputs']),
                'searchEvidence': evidence,
                'stats': {key: stats[key] for key in ('requests', 'results', 'irrelevant', 'opted_out', 'duplicates', 'kept')},
                'publicFacts': public['facts'], 'publicAlarms': public['alarms'],
                **({'prompt': sf.finish_prompt(prompt, section + '\n' + evidence, True, instructions,
                                               settings.get('unidentified_line', sf.UNIDENTIFIED_LINE))} if full_prompt else {}),
            },
        }

    def covers(found):
        e = found['expected']
        return {'domain': bool(e['domain']), 'opted_out': e['stats']['opted_out'] > 0, 'sec': any(f.startswith('SEC:') for f in e['publicFacts']),
                'alarm': bool(e['publicAlarms']), 'shared_name': any('share this name' in f for f in e['publicFacts'])}

    cases = []
    for record in json.loads((HERE / 'golden' / 'employer_ai_golden.json').read_text())['records']:
        if len(cases) >= size:
            break
        found = case(record, len(cases) < 3)
        if found:
            cases.append(found)
    # The employers live 8.0 had scored, as the search-context experiment asked about them (their searches are cached).
    wanted = dict(WANTED)
    live_run = results_dir / 'ctx-live-new.jsonl'
    live_keys = [json.loads(line)['employer_key'] for line in live_run.read_text().split('\n') if line.strip()] if live_run.exists() else []
    for key in dict.fromkeys(live_keys):
        if not any(wanted.values()):
            break
        record = live_record(key)
        found = case(record, False) if record else None
        if found and any(wanted[what] > 0 and hit for what, hit in covers(found).items()):
            cases.append(found)
            for what, hit in covers(found).items():
                wanted[what] -= bool(hit)
    missing = {what: count for what, count in wanted.items() if count > 0}
    if missing:
        print(f'Search cases lack: {missing} (the public-records cases cover those)')
    return cases


RECORD_CASES_WANTED = {'sec': 4, 'alarm': 2, 'shared_name': 2, 'propublica': 3}


def public_record_cases(results_dir):
    """Public records alone (no searches) for practice employers: SEC filings, alerts, several nonprofits of one name."""
    import build_golden_dataset
    results_dir = Path(results_dir)
    records_cache = pr.RecordsCache(results_dir / 'public_records_cache.jsonl')
    since = (datetime.date(2026, 9, 30) - datetime.timedelta(days=365 * pr.DEFAULT_RULES['years'])).isoformat()
    candidates = {c['employer_key']: c for c in build_golden_dataset.load_candidates()[0]}
    keys = [json.loads(line)['employer_key'] for line in (results_dir / 'train-v4s2-lite35.jsonl').read_text().split('\n') if line.strip()]
    wanted, out = dict(RECORD_CASES_WANTED), []
    for key in dict.fromkeys(keys):
        if not any(wanted.values()):
            break
        if key not in candidates:
            continue
        record = candidates[key]
        inputs, values, ticker_rows = trimmed_records(record, records_cache, results_dir / 'sec_company_tickers.json', since)
        _, public = public_section(record, values, ticker_rows, since)
        hits = {'sec': any(f.startswith('SEC:') for f in public['facts']), 'alarm': bool(public['alarms']),
                'shared_name': any('share this name' in f for f in public['facts']),
                'propublica': any(f.startswith('IRS 990') and 'share this name' not in f for f in public['facts'])}
        if any(wanted[what] > 0 and hit for what, hit in hits.items()):
            out.append({'employerName': record['name'], 'company': record['inputs'].get('company', ''), 'location': record['inputs'].get('location', ''),
                        'since': since, 'publicRecords': inputs, 'expected': {'publicFacts': public['facts'], 'publicAlarms': public['alarms']}})
            for what, hit in hits.items():
                wanted[what] -= bool(hit)
    return out


def made_up_record_cases(since):
    """Made-up records for the nonprofit match's edges (2026-10-04): a club with no filed figures, a one-word name's
    organisation in another state and in the job's, a tiny charity, two of one name, and a company the SEC lists."""
    def org(name, ein, city, state):
        return {'name': name, 'ein': ein, 'city': city, 'state': state}

    def figures(revenue, expenses):
        return {'filings_with_data': [{'tax_prd_yr': 2023, 'totrevenue': revenue, 'totfuncexpns': expenses, 'totassetsend': 1000, 'totliabend': 0}]}

    edges = [
        ('Circle K', 'Houston, TX, United States', [org('Circle K Inc', 813656478, 'Lincoln', 'NE')], {813656478: {'filings_with_data': []}}, []),
        ('Enterprise', 'Austin, TX, United States', [org('Enterprise Center', 232575901, 'Philadelphia', 'PA')], {232575901: figures(5_191_987, 4_739_912)}, []),
        ('MultiCare', 'Tacoma, WA, United States', [org('Multicare Health System', 911352172, 'Tacoma', 'WA')], {911352172: figures(4_500_119_544, 4_497_628_502)}, []),
        ('ProMedica', 'Oregon, OH, United States', [org('Promedica Health System Inc', 341477283, 'Toledo', 'OH')], {341477283: figures(327_862_575, 433_307_277)}, []),
        ('Tiny Charity Corporation', 'Boston, MA, United States', [org('Tiny Charity Corporation', 1, 'Boston', 'MA')], {1: figures(15_599, 7_021)}, []),
        ('Acme Widgets', 'Austin, TX, United States', [org('Acme Widgets', 2, 'Albany', 'NY'), org('Acme Widgets', 3, 'Fresno', 'CA')], {2: figures(9e6, 8e6), 3: figures(7e6, 6e6)}, []),
        ('M&T Bank', 'Buffalo, NY, United States', [org('M&t Bank Corporation', 222302218, 'Buffalo', 'NY')], {222302218: figures(2_578_021, 2_998_510)},
         [{'cik_str': 36270, 'title': 'M&T BANK CORP'}]),
    ]
    out = []
    for name, location, orgs, details, tickers in edges:
        record = {'name': name, 'inputs': {'company': name, 'location': location}}
        params = {'q': sf.clean_name(name)}
        inputs = {'secTickerRows': tickers, 'secSubmissions': {}, 'propublicaSearch': {'organizations': orgs},
                  'propublicaOrgs': {str(ein): detail for ein, detail in details.items()}}
        values = {json.dumps(['propublica-search', params]): inputs['propublicaSearch'],
                  **{json.dumps(['propublica-org', ein]): detail for ein, detail in details.items()}}
        for row in tickers:
            submissions = {'name': row['title'], 'filings': {'recent': {'form': ['10-K'], 'filingDate': ['2026-02-20'], 'items': ['']}}}
            inputs['secSubmissions'][str(row['cik_str'])] = submissions
            values[json.dumps(['sec-submissions', row['cik_str']])] = submissions
        _, public = public_section(record, values, tickers, since)
        out.append({'employerName': name, 'company': name, 'location': location, 'since': since, 'publicRecords': inputs,
                    'expected': {'publicFacts': public['facts'], 'publicAlarms': public['alarms']}})
    return out


class StubSearch:
    """A search cache holding given results for each facet's request, in the order gather() asks."""

    def __init__(self, results_in_order):
        self.queue = list(results_in_order)

    def get(self, key):
        return {'key': key, 'results': self.queue.pop(0), 'cost': 0.001}

    def put(self, row):
        raise AssertionError('never searches')


class StubRobots:
    def __init__(self, refused):
        self.refused = set(refused)

    def allowed(self, url):
        return url not in self.refused


def synthetic_case():
    """Made-up results for what real ones rarely show: the employer's own domain, odd whitespace, emoji at the cut,
    fragments and duplicates, missing titles and texts, long addresses, ports and "www."."""
    templates, settings = sf.RESEARCH_PROFILES[PROFILE]
    settings = {**settings, 'today': FIXTURE_TODAY}
    record = {'name': 'Acme Widgets, Inc.', 'employer_key': 'acme widgets, inc.',
              'inputs': {'company': 'Acme Widgets, Inc.', 'location': 'Portland, OR, United States (Hybrid)', 'source_url': 'https://jobs.example/1',
                         'source': 'Example', 'employer_context': "- Employer's website: https://www.acmewidgets.com/about\n"
                                                                  "- How the job ad describes the employer: \"We make widgets.\"\n"
                                                                  "- A job it is hiring for: \"Widget Engineer\""}}
    long_text = 'Acme Widgets pays well. ' + 'x' * 770 + ' 😀😀 tail\u00a0text\u2028more'
    results = {
        'identity': [
            {'url': 'https://www.acmewidgets.com/about#team', 'title': '  About us  ', 'date': '2025-01-02T10:00:00Z', 'text': 'We  make\n\twidgets.'},
            {'url': 'https://www.acmewidgets.com/about', 'title': 'Duplicate without the fragment', 'date': '', 'text': 'Acme Widgets'},
            {'url': 'https://news.example:8443/acmewidgets-story', 'title': 'Found by its compact name in the address', 'date': '2024-05', 'text': 'Nothing else.'},
            {'url': 'https://other.example/x', 'title': 'Unrelated', 'date': '', 'text': 'Nothing about them.'},
            {'url': '', 'title': 'No address', 'date': '', 'text': 'Acme Widgets'},
        ],
        'reviews': [
            {'url': 'https://reviews.example/acme', 'title': 'Acme Widgets reviews', 'date': '', 'text': long_text},
            {'url': 'https://www.optedout.example/acme', 'title': 'Acme Widgets on a site that opted out', 'date': '', 'text': 'Acme Widgets'},
            {'url': 'https://mentions.example/a', 'title': '', 'date': '', 'text': 'Visit acmewidgets.com today \x1c\x85 ok'},
            {'url': 'https://titles.example/b', 'title': 'ACME   WIDGETS title only', 'date': '', 'text': ''},
        ],
        # Three reports of one fine (shared words, days apart, the same sum) and seven other matters: the fine's other two
        # reports wait behind the rest and fall past the cap of 8.
        'risks': [
            {'url': 'https://news.example/fine-1', 'title': 'Acme Widgets fined $540,000 over Oregon wage and overtime violations', 'date': '2025-02-10', 'text': 'Oregon labor regulators fined Acme Widgets over overtime pay.'},
            {'url': 'https://news.example/fine-2', 'title': 'Widget maker Acme to pay $543K for Oregon overtime breaches', 'date': '2025-02-12', 'text': 'Acme Widgets will pay $543K after Oregon overtime findings.'},
            {'url': 'https://news.example/fine-3', 'title': 'Acme Widgets faces over $500,000 in restitution', 'date': '2025-02-11', 'text': 'Restitution ordered for Acme Widgets workers in Oregon.'},
        ] + [{'url': f'https://news.example/matter-{i}', 'title': f'Acme Widgets {topic}', 'date': f'202{i % 5}-0{i % 9 + 1}-15', 'text': f'Acme Widgets {topic} reported.'}
             for i, topic in enumerate(['recall of children toys', 'antitrust probe in Germany', 'data breach exposed customers', 'discrimination suit by engineers',
                                        'pollution permit dispute', 'pension plan shortfall', 'warehouse injury citation'])],
        'people_served': [
            {'url': 'https://news.example/acme-recall', 'title': 'Acme Widgets recall', 'date': '2025-03-04', 'text': 'Acme Widgets recalled a widget.'},
            # Left out: a chatbot wrote it (by its address, and by its own words).
            {'url': 'https://builtin.com/company/acme-widgets/faq/work-life-balance-wellbeing', 'title': 'Acme Widgets FAQ', 'date': '', 'text': 'Acme Widgets.'},
            {'url': 'https://faq.example/acme', 'title': 'Acme Widgets', 'date': '', 'text': 'This page summarizes recurring themes identified from '
                                                                                          'responses generated by popular LLMs about Acme Widgets.'},
            # A government page keeps a longer excerpt, and an undated one takes the latest date its text states.
            {'url': 'https://www.osha.gov/ords/imis/establishment.inspection_detail?id=1', 'title': 'Inspection: Acme Widgets', 'date': '',
             'text': 'Acme Widgets plant. ' + 'Inspection detail line. ' * 50 + 'Date Opened : 04/17/2019 Case Closed : 11/25/2019 Initial Penalty | $31,500'},
            {'url': 'https://news.example/acme-cuts', 'title': 'Acme Widgets cuts jobs', 'date': '',
             'text': 'Nov 7, 2022 \u2014 Acme Widgets announced cuts; on 25/12/2021 and 7 Sept. 2020 too; 2007年10月22日; next review 2030-01-01; 31/02/2020.'},
        ],
        'impact': [{'url': 'https://long.example/' + 'p' * 400, 'title': 'T' * 200 + ' Acme Widgets', 'date': '2023-12-31', 'text': '  '}],
    }
    queries = sf.build_queries(record, templates)
    searches = [{'facet': facet, 'queries': many, 'objective': sf.facet_objective(record, facet, settings.get('facet_objectives'), settings.get('employer_hint', False)),
                 'results': results[facet]}
                for facet, many in queries.items()]
    refused = {'https://www.optedout.example/acme'}
    evidence, stats = sf.gather(record, PROVIDER, templates, StubSearch([s['results'] for s in searches]), StubRobots(refused), settings)
    urls = {r['url'].split('#')[0] for s in searches for r in s['results'] if r.get('url')}
    return {'searches': searches, 'record': record, 'allowed': {url: url not in refused for url in sorted(urls)},
            'expected': {'searchEvidence': evidence, 'stats': {key: stats[key] for key in ('requests', 'results', 'irrelevant', 'opted_out', 'duplicates', 'kept')},
                         'name': sf.clean_name(record['inputs']['company']), 'domain': sf.employer_domain(record['inputs'])}}


def unit_cases():
    """Small cases for the text rules: names, places, websites, relevance."""
    templates, _ = sf.RESEARCH_PROFILES[PROFILE]
    names = ['Acme, Inc.', 'Acme Co.', 'Foo Group Ltd', 'Bar Holdings (bar.com)', 'Baz / Qux LLC', 'Müller GmbH', 'Café Corp.', '  Spaces   Inc  ',
             'Company', 'The Co', 'Emoji 😀 LLC', 'Name L.L.C.', 'Name P.C.', 'Widgets Pty Ltd', 'Acme S.A.', 'Acme SA', 'Acme AG.', 'Acme plc',
             'Acme Corporation', 'Acme Limited', 'Acme,Inc', 'Acme Inc Inc Inc', 'Acme (US) Inc.', 'Acme Inc (acme.com)', '', 'Group', 'Big Group Co']
    locations = ['Japan (Remote / Hybrid – Tokyo preferred)', 'Remote', 'Unknown', 'New York, NY, United States', 'Berlin; Munich', 'A | B', '',
                 'Paris,  , France', '  Lyon  ,  Rhône , France ', 'remote', 'Austin (TX), Texas']
    contexts = ["- Employer's website: https://www.example.com/careers", "- Employer's website: example.org", "- Employer's website: http://Sub.Example.com:8080/x",
                "- Employer's website: www.foo.co.uk", 'no website here', "- Employer's website: //weird.example/path", "- Employer's website:   https://www.www.double.example",
                "- Employer's website: https://user@host.example/", "- Employer's website: ftp://files.example/"]
    relevance = [
        ({'title': 'ACME Widgets hiring', 'text': '', 'url': ''}, 'Acme Widgets', ''),
        ({'title': 'x', 'text': 'acme\n  widgets', 'url': ''}, 'Acme  Widgets', ''),
        ({'title': 'x', 'text': 'see acme-widgets', 'url': ''}, 'Acme Widgets', ''),
        ({'title': 'x', 'text': 'acmew', 'url': ''}, 'Acme W', ''),
        ({'title': 'x', 'text': 'abc', 'url': 'https://a.b.c'}, 'A B C', ''),
        ({'title': 'x', 'text': '', 'url': 'https://www.example.com/jobs'}, 'Unrelated Name', 'example.com'),
        ({'title': 'x', 'text': 'nothing', 'url': 'https://z.example'}, 'Other', ''),
        ({'title': 'Müller Bau', 'text': '', 'url': ''}, 'MÜLLER BAU', ''),
        ({'title': 'x', 'text': 'IBM', 'url': ''}, 'IBM', ''),
        # Whole words (2026-10-02): another organisation whose name runs on from this one's is left out.
        ({'title': 'EEOC Sues AccentCare Home Health Care Company', 'text': '', 'url': ''}, 'Accent', ''),
        ({'title': 'Accenture Layoffs', 'text': '', 'url': ''}, 'Accent', ''),
        ({'title': 'Accent Jobs fined', 'text': '', 'url': ''}, 'Accent', ''),
        ({'title': 'Reeds Ferry Sheds', 'text': '', 'url': 'https://www.reedsferry.com/'}, 'Reed', ''),
        ({'title': 'Lowes Data Breach', 'text': '', 'url': ''}, "Lowe's", ''),
        ({'title': 'x', 'text': 'Shoppers at Lowe\u2019s stores', 'url': ''}, "Lowe's", ''),
        ({'title': "SpaceX's Starship engine failure", 'text': '', 'url': ''}, 'SpaceX', ''),
        ({'title': 'Intermarche Company', 'text': '', 'url': ''}, 'Intermarché', ''),
        ({'title': 'Annual Reports', 'text': '', 'url': 'https://investors.uhaul.com/financials'}, 'U-Haul', ''),
        ({'title': 'ManpowerGroup Belgium', 'text': '', 'url': ''}, 'MANPOWER', ''),
        ({'title': 'Citibank class action', 'text': '', 'url': ''}, 'Citi', ''),
        ({'title': 'Advent Health Partners data breach', 'text': '', 'url': ''}, 'Adventhealth', ''),
        ({'title': 'Benton v. AUTOZONERS, LLC', 'text': '', 'url': ''}, 'AutoZone', ''),
    ]
    return {
        'cleanName': [[name, sf.clean_name(name)] for name in names],
        'researchName': [[name, sf.search_name(name)] for name in names + ['Southern Company', 'Southern Company, Inc.', 'Public Group', 'Apex Group (US)', 'Adecco Group', 'Apple Inc']],
        'queries': [[location, sf.build_queries({'name': 'Acme', 'inputs': {'company': 'Acme', 'location': location}}, templates)] for location in locations],
        'objectives': [[location, sf.facet_objective({'name': 'Acme', 'inputs': {'company': 'Acme Inc', 'location': location}}, 'identity', sf.REVIEW_RICH_OBJECTIVES)]
                       for location in locations[:3]],
        'domain': [[context, sf.employer_domain({'employer_context': context})] for context in contexts],
        'relevant': [[result, name, domain, sf.relevant(result, name, domain)] for result, name, domain in relevance],
        'norm': [[name, pr.norm(name)] for name in names],
        'fold': [[text, sf.fold(text), sf.fold(text, ' ')] for text in ['Intermarché', "Lowe's", 'Lowe\u2019s', 'Société Générale', 'ÅRHUS', 'naïve café']],
        'countryOf': [[location, sf.country_of(location)] for location in [
            'Paris, Île-de-France, France', 'Amsterdam, North Holland, Netherlands', 'London, England, United Kingdom', 'Austin, TX, United States',
            'Remote', 'Bruxelles (Belgique)', 'Kuala Lumpur, Malaysia', 'München, Deutschland', '', 'Dublin; Ireland', 'São Paulo, Brasil']],
        'mattersFirst': [[results, name, [r['title'] for r in sf.matters_first(results, name)]] for results, name in [
            ([{'title': 'Acme fined $540,000 over wage violations', 'date': '2023-10-18', 'text': 'wage sick time meal break Massachusetts'},
              {'title': 'Acme to pay $543K for violating labor laws', 'date': '2023-10-20', 'text': 'Massachusetts labor laws'},
              {'title': '$33M lawsuit over abuse of a two-year-old', 'date': '2026-07-23', 'text': 'Culpeper center abuse lawsuit'},
              {'title': 'Acme faces over $500,000 in restitution', 'date': '2023-10-18', 'text': 'restitution wage labor Massachusetts'},
              {'title': 'Lawsuits accuse two Acme day cares of not keeping kids safe', 'date': '', 'text': 'injuries at two branches'}], 'Acme'),
            ([{'title': 'Same words alpha beta gamma delta', 'date': '', 'text': ''}, {'title': 'Same words alpha beta gamma epsilon', 'date': 'bad date', 'text': ''},
              {'title': 'Different topic entirely zeta', 'date': '20231018', 'text': 'priced $1.5 billion'}, {'title': 'Another report', 'date': '20231101', 'text': '$1.45bn deal'}], 'Acme Widgets'),
        ]],
        'cutWords': [[text, limit, sf.cut_words(text, limit)] for text, limit in [
            ('Short about.', 160), ('word ' * 50, 160), ('x' * 200, 160), ('Acme makes widgets, gadgets; and more.  ' * 6, 60),
            ('Café 😀 ' * 40, 50), ('One two three four five six seven eight nine ten', 20)]],
        'hint': [[context, sf.employer_hint({'name': 'Acme', 'inputs': {'company': 'Acme', 'location': 'X', 'employer_context': context}})] for context in [
            '', "- Employer's website: https://www.acme.com/jobs",
            sf.with_job_title({'employer_context': ''}, 'Senior  "Lead" Engineer')['employer_context'],
            "- Employer's website: acme.org\n" + sf.ABOUT_LINE_PREFIX + 'We build ' + 'very ' * 60 + 'good widgets."\n' + sf.TITLE_LINE.format(title='Nurse'),
            sf.ABOUT_LINE_PREFIX + 'No closing quote']],
    }


def export(out_path, fixture_path, results_dir, size):
    config = research_config()
    out_path = Path(out_path)
    out_path.write_text(json.dumps(config, indent=1, ensure_ascii=False) + '\n')
    cases = fixture_cases(results_dir, size) if fixture_path else []
    if fixture_path:
        Path(fixture_path).write_text(json.dumps({'profile': PROFILE, 'today': FIXTURE_TODAY.isoformat(), 'cases': cases, 'recordCases': public_record_cases(results_dir) + made_up_record_cases(
                                             (datetime.date(2026, 9, 30) - datetime.timedelta(days=365 * pr.DEFAULT_RULES['years'])).isoformat()),
                                                  'synthetic': synthetic_case(), 'units': unit_cases()},
                                                 ensure_ascii=False, indent=1) + '\n')
    print(f'Wrote {out_path} ({PROFILE} searches, {EVIDENCE} evidence)' + (f'; {len(cases)} parity cases to {fixture_path}' if fixture_path else ''))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default=str(HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / 'research.json'))
    parser.add_argument('--fixture', default=str(HERE.parent / 'server' / 'src' / 'searching' / 'scorecard' / 'research_parity.json'))
    parser.add_argument('--results', default=str(HERE / 'search_first_results'))
    parser.add_argument('--fixture-size', type=int, default=12)
    args = parser.parse_args()
    export(args.out, args.fixture, args.results, args.fixture_size)
