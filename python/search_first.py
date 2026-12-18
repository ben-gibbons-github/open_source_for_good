"""Search-first employer AI for search_first_testing.ipynb: run a fixed set of web searches for an employer through a
search API with its own, robots-respecting index (Parallel, Exa, Linkup), keep what's relevant, and give it to one
Gemini call (no Google Search tool) that writes the usual JSON. Searches, robots.txt checks and answers are cached
on disk, so a re-run asks only what's new. Scoring reuses employer_ai.py (the server's parsing and calibration)."""
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import agent_budget
import employer_ai as ea
import evidence_meta
import research_sites

USER_AGENT = 'JobSearchForGoodBot/1.0 (+https://jobsearchforgood.com/sources)'
ROBOTS_TOKENS = ('jobsearchforgoodbot', 'job-finder-super-scraper')

# ── Providers ───────────────────────────────────────────────────────────────────────────────────
# USD per request, from each provider's pricing page on 2026-09-29. Exa reports each call's real cost, which is
# used instead when present. A Parallel request can carry several queries (one_request=True): one price for all.
PROVIDERS = {
    'parallel-fast':   {'api': 'parallel', 'mode': 'fast',     'price': 0.001, 'key': 'PARALLEL_API_KEY'},
    'parallel-turbo':  {'api': 'parallel', 'mode': 'turbo',    'price': 0.001, 'key': 'PARALLEL_API_KEY'},
    'parallel-basic':  {'api': 'parallel', 'mode': 'basic',    'price': 0.005, 'key': 'PARALLEL_API_KEY'},
    'exa-instant':     {'api': 'exa',      'type': 'instant',  'price': 0.004, 'key': 'EXA_API_KEY'},
    'exa-fast':        {'api': 'exa',      'type': 'fast',     'price': 0.007, 'key': 'EXA_API_KEY'},
    'linkup-standard': {'api': 'linkup',   'depth': 'standard', 'price': 0.005, 'key': 'LINKUP_API_KEY'},
    'linkup-fast':     {'api': 'linkup',   'depth': 'fast',     'price': 0.005, 'key': 'LINKUP_API_KEY'},
}


def read_key(name):
    """An API key from the environment or server/.env (never printed)."""
    import os
    key = os.environ.get(name, '').strip()
    env_file = ea.REPO / 'server' / '.env'
    if not key and env_file.exists():
        for line in env_file.read_text().split('\n'):
            match = re.match(rf'\s*{re.escape(name)}\s*=\s*(.*?)\s*$', line)
            if match:
                key = match.group(1).strip().strip('"').strip("'")
    return key


def _post(url, headers, body, timeout=60, tries=3):
    for attempt in range(tries):
        try:
            response = requests.post(url, headers={'Content-Type': 'application/json', **headers}, json=body, timeout=timeout)
        except requests.RequestException as error:
            if attempt == tries - 1:
                raise
            time.sleep(3 * (attempt + 1))
            continue
        if response.status_code in (429, 500, 502, 503, 504) and attempt < tries - 1:
            time.sleep(10 if response.status_code == 429 else 3 * (attempt + 1))
            continue
        if response.status_code >= 400:
            raise RuntimeError(f'{url} answered {response.status_code}: {response.text[:300]}')
        return response.json()


def _parallel(provider, queries, objective, key):
    # Default 10 results a request: each result beyond 10 costs extra ($1 per 1,000).
    data = _post('https://api.parallel.ai/v1/search', {'x-api-key': key},
                 {'objective': objective, 'search_queries': queries, 'mode': provider['mode']})
    results = [{'url': r.get('url', ''), 'title': r.get('title') or '', 'date': r.get('publish_date') or '',
                'text': ' … '.join(r.get('excerpts') or [])} for r in data.get('results') or []]
    return results, provider['price']


def _exa(provider, query, key, max_chars):
    data = _post('https://api.exa.ai/search', {'x-api-key': key},
                 {'query': query, 'type': provider['type'], 'numResults': 10, 'contents': {'highlights': {'maxCharacters': max_chars}}})
    results = [{'url': r.get('url', ''), 'title': r.get('title') or '', 'date': (r.get('publishedDate') or '')[:10],
                'text': ' … '.join(r.get('highlights') or []) or (r.get('text') or '')} for r in data.get('results') or []]
    cost = (data.get('costDollars') or {}).get('total')
    return results, float(cost) if cost is not None else provider['price']


def _linkup(provider, query, key):
    data = _post('https://api.linkup.so/v1/search', {'Authorization': f'Bearer {key}'},
                 {'q': query, 'depth': provider['depth'], 'outputType': 'searchResults', 'maxResults': 10})
    results = [{'url': r.get('url', ''), 'title': r.get('name') or '', 'date': '', 'text': r.get('content') or ''}
               for r in data.get('results') or [] if r.get('type', 'text') == 'text']
    return results, provider['price']


class SearchCache:
    """One JSON line per search: provider, queries and settings -> results and cost. Never asks twice.

    Only where each search's line starts is kept in memory, and a line is read when its search is asked for: the main cache
    is 1.5 GB of JSON, and loading it whole took about 4 GB a copy (preparing one employer opened three copies and peaked at
    12 GB; several scoring workers doing so at once ran the owner's machine out of memory, 2026-10-12). One instance per file
    is shared within a process (`SearchCache.shared`)."""
    _KEY = re.compile(rb'^\{"key": "([^"]+)"')
    _open = {}

    @classmethod
    def shared(cls, path):
        path = Path(path).resolve()
        if path not in cls._open:
            cls._open[path] = cls(path)
        return cls._open[path]

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.offsets = {}   # searches put by this process
        self.lock = threading.Lock()
        self.index = None
        if self.path.exists():
            self._open_index()

    # 2026-10-31: where each search's line starts used to be found by reading the whole file in every process (the readers' cache is 5.4 GB:
    # 3.5 s of CPU per `hand_score.py search` call, 23% of the warm helper's CPU). The offsets now live in a sidecar SQLite file next to the
    # cache, built once and then brought up to date by reading only the lines appended since (it remembers how far it has read). A cache
    # file that was replaced or shortened (different inode, first 64 KB, or smaller than the index has read) is indexed again from the start.
    def _fingerprint(self):
        import hashlib
        with self.path.open('rb') as handle:
            return f'{os.fstat(handle.fileno()).st_ino}:{hashlib.sha1(handle.read(65536)).hexdigest()}'

    def _open_index(self):
        import sqlite3
        db = sqlite3.connect(self.path.with_name(self.path.name + '.idx.sqlite'), timeout=120, isolation_level=None)
        db.execute('CREATE TABLE IF NOT EXISTS idx (key TEXT PRIMARY KEY, at INTEGER) WITHOUT ROWID')
        db.execute('CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)')
        db.execute('BEGIN IMMEDIATE')   # one process at a time brings the index up to date; the others wait, then find it current
        try:
            meta = dict(db.execute('SELECT k, v FROM meta'))
            size, fingerprint = self.path.stat().st_size, self._fingerprint()
            done = int(meta.get('done', 0))
            if meta.get('fingerprint') != fingerprint or done > size:
                db.execute('DELETE FROM idx')
                done = 0
            if done < size:
                rows, at = [], done
                with self.path.open('rb') as lines:
                    lines.seek(done)
                    for line in lines:
                        if not line.endswith(b'\n'):
                            break   # a line another process is still writing: left for the next catch-up
                        if line.strip():
                            found = self._KEY.match(line)
                            key = found.group(1).decode() if found else json.loads(line)['key']
                            rows.append((key, at))
                        at += len(line)
                db.executemany('INSERT OR REPLACE INTO idx VALUES (?, ?)', rows)
                done = at
            db.execute('INSERT OR REPLACE INTO meta VALUES (?, ?)', ('done', str(done)))
            db.execute('INSERT OR REPLACE INTO meta VALUES (?, ?)', ('fingerprint', fingerprint))
            db.execute('COMMIT')
        except BaseException:
            db.execute('ROLLBACK')
            raise
        self.index = db

    def _offset(self, key):
        at = self.offsets.get(key)
        if at is None and self.index is not None:
            found = self.index.execute('SELECT at FROM idx WHERE key = ?', (key,)).fetchone()
            at = found[0] if found else None
        return at

    def get(self, key):
        at = self._offset(key)
        if at is None:
            return None
        with self.lock, self.path.open('rb') as lines:
            lines.seek(at)
            row = json.loads(lines.readline())
        return row if row.get('key') == key else None   # a stale offset is a miss (asked again), never another search's answer

    def put(self, row):
        with self.lock:
            with self.path.open('ab') as out:
                out.seek(0, 2)
                self.offsets[row['key']] = out.tell()
                out.write((json.dumps(row, ensure_ascii=False) + '\n').encode())


def cache_key(provider_name, batch, objective, max_chars):
    """A search's key in the cache and the search database (python/search_db): its provider, queries, objective and length."""
    provider = PROVIDERS[provider_name]
    return hashlib.sha256(json.dumps([provider_name, batch, objective if provider['api'] == 'parallel' else '', max_chars]).encode()).hexdigest()[:20]


def _search_db():
    import sys
    try:
        folder = str(Path(__file__).resolve().parent / 'search_db')
        if folder not in sys.path:
            sys.path.insert(0, folder)
        import search_db
        return search_db
    except Exception:  # noqa: BLE001
        return None


# 2026-10-26 (evidence_gateway.charged_searches): when set, called with the number of queries before any search is asked, so a
# session's paid searches count against its budget (a refusal raises, and nothing is searched). None outside a session.
# 2026-10-30: kept per THREAD (threading.local), not as a bare module global -- charged_searches() sets it for the duration
# of one session's search; under the daemon's shared threads, a bare global would let one session's hook bill another
# session's search, or get silently swapped mid-search (found while auditing hand_score.py for the same daemon safety work
# that already fixed manual.py's CHUNK_ITEMS). SEARCH_HOOK stays as the module-level default (None, outside any session);
# read and set it through _search_hook()/_search_hook_local, never this name directly.
import threading as _threading
SEARCH_HOOK = None
_search_hook_local = _threading.local()


def _search_hook():
    """The calling thread's search hook: its own charged_searches() override, or the module default (None)."""
    return getattr(_search_hook_local, 'value', SEARCH_HOOK)


def search(provider_name, queries, objective, cache, one_request=False, max_chars=500, employer=None, how='prepare'):
    """[(query, results, cost, cached)]: each query's results (one entry for all of them with one_request). Every search is
    also kept in the search database (python/search_db, the owner 2026-10-24), tied to `employer` when it is given."""
    hook = _search_hook()
    if hook is not None:
        hook(len(queries))
    provider = PROVIDERS[provider_name]
    key = read_key(provider['key'])
    if not key:
        raise RuntimeError(f'No {provider["key"]} in the environment or server/.env')
    batches = [queries] if one_request and provider['api'] == 'parallel' else [[query] for query in queries]
    out = []
    for batch in batches:
        key_ = cache_key(provider_name, batch, objective, max_chars)
        row = cache.get(key_)
        cached = row is not None
        if row is None:
            agent_budget.guard(provider.get('price', 0.005), 'a web search')
            if provider['api'] == 'parallel':
                results, cost = _parallel(provider, batch, objective, key)
            elif provider['api'] == 'exa':
                results, cost = _exa(provider, batch[0], key, max_chars)
            else:
                results, cost = _linkup(provider, batch[0], key)
            row = {'key': key_, 'provider': provider_name, 'queries': batch, 'results': results, 'cost': cost,
                   'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
            cache.put(row)
            agent_budget.charge(cost, f'search ({provider_name})')
        if not cached or employer:
            store = _search_db()
            if store:
                store.record(row, objective, employer, how)
        out.append((' | '.join(batch), row['results'], row['cost'], cached))
    return out


# ── Queries ─────────────────────────────────────────────────────────────────────────────────────
LEGAL_SUFFIX = re.compile(r'[,.]?\s+(inc|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|gmbh|pty|p\.c|pc|s\.a|sa|ag|group)\.?$', re.I)


def clean_name(name):
    """The employer's name without its legal suffix, the " (domain)" we add to tell same-named ones apart, or " / X"."""
    name = re.sub(r'\s*\([^)]*\)\s*$', '', str(name or '')).split(' / ')[0].strip()
    for _ in range(2):
        name = LEGAL_SUFFIX.sub('', name).strip()
    return name


# A name whose "Company", "Group" or "Co" leaves one generic word is searched with it (2026-10-04): "Southern Company" was
# researched as "Southern", and its evidence held Southern Health Partners, Southern Ionics and Control Southern ("Public
# Group" as "Public", "Apex Group" as "Apex"). Legal suffixes ("Inc", "Corp", "plc") still go: "Apple Inc" is Apple, and
# public records still match "SOUTHERN CO" through clean_name. Exported for the server (research.json genericNameWords).
GENERIC_NAME_WORDS = frozenset("""
    north northern south southern east eastern west western central mid midwest midland midlands northeast northwest southeast southwest
    pacific atlantic gulf coastal coast mountain valley river lake bay harbor harbour island metro metropolitan urban rural national
    american america united global international world continental regional state county city community capital capitol colonial
    federal royal imperial public mutual general standard universal first premier prime apex summit pinnacle peak superior elite
    advanced liberty freedom patriot pioneer heritage legacy frontier horizon vista guardian sentinel diligent reliable reliance trust
    integrity precision quality excellence ultimate alpha omega delta sigma atlas titan phoenix eagle falcon hawk star sun sunrise sky
    blue green red white black gold golden silver diamond crystal emerald oak pine maple cedar evergreen harvest prairie crown kingdom
    empire unity harmony spirit grace hope faith life care health home family people partners solutions systems services resources
    management consulting logistics energy power water light bright smart simple modern classic new next future vision insight focus
    core key bridge gateway compass anchor beacon keystone cornerstone foundation landmark signature select choice preferred direct
    express rapid allied alliance associated consolidated integrated innovative creative dynamic strategic essential vital total
    complete booker taylor marshall hunter baker carter cooper parker turner walker
""".split())
SEARCH_KEEPS_SUFFIX = re.compile(r'[,.]?\s+(co|company|group)\b\.?', re.I)


def search_name(name):
    """The name research searches for and matches results by: clean_name, except that "Company", "Group" or "Co" stays
    when without it the name is one generic word ("Southern Company", "Public Group")."""
    cleaned = clean_name(name)
    if ' ' in cleaned or cleaned.lower() not in GENERIC_NAME_WORDS:
        return cleaned
    base = re.sub(r'\s*\([^)]*\)\s*$', '', str(name or '')).split(' / ')[0].strip()
    kept = re.match(re.escape(cleaned) + SEARCH_KEEPS_SUFFIX.pattern, base, re.I)
    return kept.group(0).rstrip('.,').strip() if kept else cleaned


def employer_domain(inputs):
    match = re.search(r"Employer's website:\s*(\S+)", inputs.get('employer_context', ''))
    return urlparse(match.group(1) if '//' in match.group(1) else 'https://' + match.group(1)).netloc.removeprefix('www.') if match else ''


# Recall outside the US (2026-10-02): the risk searches are phrased in English, so courts, regulators and press in other
# countries were rarely reached (European staffing agencies topped Org Health with nothing found). A job in one of these
# countries adds a phrasing with its own words for lawsuits, fines and rulings ({legal_terms}); English-speaking countries
# get their tribunals and regulators.
LEGAL_TERMS = {
    'United Kingdom': 'employment tribunal fine HSE prosecution', 'Ireland': 'WRC court fine prosecution',
    'Canada': 'tribunal fine class action', 'Australia': 'Fair Work court fine penalty', 'New Zealand': 'Employment Relations Authority fine court',
    'India': 'court case penalty fine', 'Singapore': 'MOM fine court charged', 'South Africa': 'CCMA court fine',
    'France': "condamnation amende prud'hommes tribunal", 'Belgium': 'rechtszaak boete amende condamnation', 'Luxembourg': 'condamnation amende tribunal',
    'Germany': 'Klage Bußgeld Urteil Arbeitsgericht', 'Austria': 'Klage Strafe Urteil Arbeitsgericht', 'Switzerland': 'Klage Busse Urteil amende',
    'Netherlands': 'rechtszaak boete uitspraak', 'Spain': 'demanda multa sanción condena', 'Mexico': 'demanda multa sanción',
    'Italy': 'causa multa sanzione condanna', 'Portugal': 'processo multa condenação', 'Brazil': 'processo multa condenação',
    'Sweden': 'stämning böter dom', 'Norway': 'søksmål bot dom', 'Denmark': 'retssag bøde dom', 'Finland': 'oikeudenkäynti sakko tuomio',
    'Poland': 'pozew kara wyrok', 'Czechia': 'žaloba pokuta rozsudek',
}
COUNTRY_ALIASES = {
    'uk': 'United Kingdom', 'u.k.': 'United Kingdom', 'great britain': 'United Kingdom', 'england': 'United Kingdom', 'scotland': 'United Kingdom',
    'wales': 'United Kingdom', 'northern ireland': 'United Kingdom', 'deutschland': 'Germany', 'nederland': 'Netherlands',
    'the netherlands': 'Netherlands', 'españa': 'Spain', 'italia': 'Italy', 'schweiz': 'Switzerland', 'suisse': 'Switzerland',
    'österreich': 'Austria', 'belgique': 'Belgium', 'belgië': 'Belgium', 'sverige': 'Sweden', 'norge': 'Norway', 'danmark': 'Denmark',
    'suomi': 'Finland', 'polska': 'Poland', 'czech republic': 'Czechia', 'méxico': 'Mexico', 'brasil': 'Brazil',
}


def country_of(location):
    """The country a job's location names (its parts, last first), by LEGAL_TERMS' names or COUNTRY_ALIASES; '' if none."""
    known = {name.lower(): name for name in LEGAL_TERMS}
    for part in reversed([p.strip().lower() for p in re.split(r'[,;|()]', str(location or '')) if p.strip()]):
        if part in known:
            return known[part]
        if part in COUNTRY_ALIASES:
            return COUNTRY_ALIASES[part]
    return ''


def period_values(today=None):
    """The years the deep profile's period searches name ({recent_years}, {earlier_years}, {older_years}): this year and
    last, the four before, and the five before those, so together they cover the scorecard's 10-year window."""
    year = (today or datetime.date.today()).year
    return {'recent_years': f'{year - 1} {year}', 'earlier_years': ' '.join(str(y) for y in range(year - 5, year - 1)),
            'older_years': ' '.join(str(y) for y in range(year - 10, year - 5))}


def build_queries(record, templates):
    """{facet: query} from the templates ({name}, {location}, {domain}); a template needing a value it lacks is skipped.
    A facet whose template is a list gets a list of queries (sent together in one Parallel request)."""
    inputs = record['inputs']
    # The first place listed, without notes in brackets, city and region only: "Japan (Remote / Hybrid – Tokyo preferred)" -> "Japan".
    location = re.sub(r'\s*\([^)]*\)', '', re.split(r'[;|]', inputs.get('location', ''))[0])
    location = ', '.join(part.strip() for part in location.split(',')[:2] if part.strip())
    values = {'name': search_name(inputs.get('company') or record['name']), 'location': '' if location.lower() in ('', 'unknown', 'remote') else location,
              'domain': employer_domain(inputs), 'legal_terms': LEGAL_TERMS.get(country_of(inputs.get('location', '')), ''),
              **period_values()}
    queries = {}
    for facet, template in templates.items():
        filled = [re.sub(r'\s+', ' ', one.format(**values)).strip() for one in ([template] if isinstance(template, str) else template)
                  if all(values.get(field) for field in re.findall(r'\{(\w+)\}', one))]
        if filled:
            queries[facet] = filled[0] if isinstance(template, str) else filled
    return queries


# Parallel picks each result's excerpts to fit the request's objective, so a facet's own objective keeps (say) the
# risks request's excerpts on lawsuits and violations rather than on what the company does.
FACET_OBJECTIVES = {
    'identity': 'What "{name}" ({location}) is: what it does, who owns or runs it, how big it is, where it is based, its official website.',
    'reviews': 'What employees say about working at "{name}": review ratings (Glassdoor, Indeed, Seek, Kununu and similar) and recurring '
               'praise or complaints about pay, management, workload, safety, culture and work-life balance.',
    'risks': 'Problems involving "{name}": lawsuits, settlements, government enforcement, regulatory or labour violations, investigations, '
             'scandals, fraud, layoffs, closures, financial trouble and critical news coverage.',
    'impact': 'The real-world social and environmental impact of "{name}": its mission, who it serves, its results, and any criticism of them.',
}
# Several phrasings per facet, sent in one Parallel request each (a request costs the same whatever its query count).
FACET_QUERY_TEMPLATES = {
    'identity': ['{name} {location}', '{name} about'],
    'reviews': ['{name} employee reviews', '{name} Glassdoor Indeed rating', 'working at {name} complaints'],
    'risks': ['{name} lawsuit', '{name} settlement fined violation investigation', '{name} layoffs scandal controversy news'],
    'impact': ['{name} mission impact', '{name} annual report outcomes'],
}


# "Review-rich" searches (2026-09-30): review queries that reach sub-ratings, recommend and CEO-approval shares, pros and
# cons and the interview experience; risk queries that reach regulators and data breaches. Same 4 requests per employer.
REVIEW_RICH_QUERY_TEMPLATES = {
    'identity': ['{name} {location}', '{name} about'],
    'reviews': ['{name} employee reviews ratings', '{name} Indeed reviews work-life balance pay management', '{name} Glassdoor pros cons recommend CEO approval',
                '{name} interview experience process'],
    'risks': ['{name} lawsuit settlement', '{name} OSHA EEOC NLRB labor violation fine penalty', '{name} investigation scandal layoffs news', '{name} data breach'],
    'impact': ['{name} mission impact', '{name} annual report outcomes'],
}
REVIEW_RICH_OBJECTIVES = {
    **FACET_OBJECTIVES,
    'reviews': 'What employees and job candidates say about "{name}": the overall rating and number of reviews on each review site; sub-ratings '
               '(work-life balance, pay and benefits, job security, management, culture, career); the share who would recommend it and who '
               'approve of the CEO; recurring praise and complaints; how ratings have changed; and the interview experience (fairness, respect, time demanded).',
    'risks': 'Problems involving "{name}": lawsuits and settlements; government enforcement or penalties (OSHA, EEOC, NLRB, Department of Labor, '
             'FTC, SEC, state regulators); investigations, scandals and critical news; layoffs, closures and financial trouble; data breaches.',
}


# "Search context" (2026-09-30, experiments/2026-09-30_search_context.ipynb): searches by name alone found other
# organisations with the same name (Hutchinson the manufacturer researched as a plumber; a UK schools recruiter as a
# US healthcare one). Each search's objective now says which employer is meant, from what the prompt's employer lines
# give: its website, a job it's hiring for (TITLE_LINE, prompt 8.0+) and the start of how its ad describes it.
TITLE_LINE = '- A job it is hiring for: "{title}"'
ABOUT_LINE_PREFIX = '- How the job ad describes the employer: "'
EMPLOYER_HINT = {
    'intro': 'The employer meant: ', 'website': 'its website is {domain}', 'title': 'it is hiring for roles such as "{title}"',
    'about': 'its job ad describes it as "{about}"', 'join': '; ', 'outro': '. Leave out other organisations with a similar name.',
    'about_chars': 160,
}


def context_line(context, prefix):
    """The quoted value of the employer line starting with `prefix` ('' when there's none)."""
    for line in context.split('\n'):
        line = line.strip()
        if line.startswith(prefix) and line.endswith('"'):
            return line[len(prefix):-1]
    return ''


def cut_words(text, limit):
    """text in at most `limit` characters, cut at a word and closed with an ellipsis when it's longer."""
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    space = head.rfind(' ')
    return (head[:space] if space > limit // 2 else head).rstrip(' ,;:.-–—') + '…'


def employer_hint(record):
    """' The employer meant: …' for the searches' objectives: what tells this employer apart from others of its name
    ('' when the prompt gives nothing)."""
    context = record['inputs'].get('employer_context', '')
    domain = employer_domain(record['inputs'])
    title = context_line(context, TITLE_LINE.split('{title}')[0])
    about = context_line(context, ABOUT_LINE_PREFIX)
    parts = ([EMPLOYER_HINT['website'].format(domain=domain)] if domain else []) \
        + ([EMPLOYER_HINT['title'].format(title=title)] if title else []) \
        + ([EMPLOYER_HINT['about'].format(about=cut_words(about, EMPLOYER_HINT['about_chars']))] if about else [])
    return ' ' + EMPLOYER_HINT['intro'] + EMPLOYER_HINT['join'].join(parts) + EMPLOYER_HINT['outro'] if parts else ''


def with_job_title(inputs, title):
    """Record inputs with the TITLE_LINE the server adds to prompt 8.0's employer lines (for prompts made here)."""
    title = re.sub(r'\s+', ' ', str(title or '')).strip().replace('"', "'")
    if not title or TITLE_LINE.split('{title}')[0] in inputs.get('employer_context', ''):
        return inputs
    context = inputs.get('employer_context', '').strip()
    return {**inputs, 'employer_context': (context + '\n' if context else '') + TITLE_LINE.format(title=title)}


def facet_objective(record, facet, objectives=None, hint=False):
    objectives = objectives or FACET_OBJECTIVES
    name = search_name(record['inputs'].get('company') or record['name'])
    objective = objectives[facet].format(name=name, location=record['inputs'].get('location', ''), **period_values()) if facet in objectives else objective_for(record)
    return objective + (employer_hint(record) if hint else '')


def objective_for(record):
    return (f'Due-diligence background on the employer "{search_name(record["inputs"].get("company") or record["name"])}" '
            f'({record["inputs"].get("location", "")}): employee reviews and workplace culture; lawsuits, layoffs, fraud or '
            'regulatory problems; its mission and real-world social or environmental impact; what it does and how big it is.')


# ── Filters ─────────────────────────────────────────────────────────────────────────────────────
class RobotsSignals:
    """Each site's Content-Signal preferences for us (contentsignals.org), from its robots.txt as RobotsPolicy.ts reads
    them: our group's lines, else "*"'s, plus lines before any group; a line may be limited to a path, longer paths
    override. Cached on disk for a day. A page whose signals say ai-input=no (or search=no) stays out of prompts.

    With the site rules on (`site_rules`, research_sites.SWITCH, off by default) a page also stays out when the same
    robots.txt keeps our crawler from it, or keeps any AI crawler it names from it (research_sites.AI_CRAWLERS), or when
    its site isn't allowed (`sites`: research_sites.Sites; None skips that check). refusal(url) says which."""

    # Bumped when what's kept from a robots.txt changes: entries from before are read again.
    VERSION = 2
    PRUNE_EXPIRED = True   # export_research.CachedRobots wants the entries however old

    def __init__(self, path, ttl_hours=24, sites=None, site_rules=False):
        self.path = Path(path)
        self.cache = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.changed = False   # 2026-10-31: save() rewrote the whole file (184 MB, ~1 s of CPU) on every search call even when nothing was fetched
        self.ttl = ttl_hours * 3600
        if self.PRUNE_EXPIRED:
            # 2026-10-31: 130,000 of the file's 137,000 origins were past their day (or an older VERSION): entry() ignores and re-reads
            # those, so they only cost every search call 1.5 s to parse. Dropped on load; the next save writes the small file.
            now = time.time()
            stale = [origin for origin, e in self.cache.items() if now - float(e.get('at') or 0) > self.ttl or e.get('v') != self.VERSION]
            for origin in stale:
                del self.cache[origin]
            self.changed = bool(stale)
        self.lock = threading.Lock()
        self.sites = sites
        # Off: only Content-Signal counts (search results may be used whatever else their sites say: the owner's switch,
        # research_sites.SWITCH). On: our crawler's rules, the named AI crawlers' and the site decisions too.
        self.site_rules = site_rules

    def save(self):
        # Written beside and swapped in whole: several readers' sessions share this file, and an in-place write left
        # one of them reading it half-written (2026-10-10).
        with self.lock:
            if not self.changed and self.path.exists():
                return
            tmp = self.path.with_name(f'{self.path.name}.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(self.cache))
            os.replace(tmp, self.path)
            self.changed = False

    @staticmethod
    def parse(text):
        groups, current, preamble, in_agents = [], None, [], False
        for raw in text.splitlines():
            line = raw.split('#', 1)[0].strip()
            if ':' not in line:
                continue
            field, value = [part.strip() for part in line.split(':', 1)]
            field = field.lower()
            if field == 'user-agent':
                if not in_agents:
                    current = {'agents': [], 'signals': []}
                    groups.append(current)
                current['agents'].append(value.lower())
                in_agents = True
                continue
            in_agents = False
            if field == 'content-signal':
                tokens = [t for t in re.split(r'[\s,]+', value) if t]
                path = tokens.pop(0) if tokens and tokens[0].startswith('/') else ''
                signals = {}
                for token in tokens:
                    name, _, setting = token.lower().partition('=')
                    if setting in ('yes', 'no'):
                        signals[name] = setting == 'yes'
                if signals:
                    (current['signals'] if current else preamble).append((path, signals))
        ours = [g for g in groups if any(any(token in agent for token in ROBOTS_TOKENS) for agent in g['agents'])]
        chosen = ours or [g for g in groups if '*' in g['agents']]
        return preamble + [rule for group in chosen for rule in group['signals']]

    @staticmethod
    def matches(pattern, path):
        regex = '^' + re.escape(pattern).replace(r'\*', '.*')
        regex = regex[:-2] + '$' if regex.endswith(r'\$') else regex
        return re.match(regex, path) is not None

    def signals_for(self, url):
        parsed = urlparse(url)
        origin = f'{parsed.scheme}://{parsed.netloc}'
        entry = self.entry(origin)
        path = parsed.path + (f'?{parsed.query}' if parsed.query else '')
        signals = {}
        for rule_path, rule_signals in sorted(entry['rules'], key=lambda rule: len(rule[0])):
            if not rule_path or self.matches(rule_path, path):
                signals.update(rule_signals)
        return signals

    @staticmethod
    def our_rules(text):
        """Our group's Allow/Disallow rules, else "*"'s (RFC 9309), as [(allow, path)]."""
        groups = research_sites.robots_groups(text)
        ours = [rules for agents, rules in groups if any(any(token in agent for token in ROBOTS_TOKENS) for agent in agents)]
        chosen = ours or [rules for agents, rules in groups if '*' in agents]
        return [rule for rules in chosen for rule in rules]

    def entry(self, origin):
        """The site's robots.txt as kept: Content-Signal rules, our rules and the AI crawlers' (read again after a day)."""
        entry = self.cache.get(origin)
        if not entry or time.time() - entry['at'] > self.ttl or entry.get('v') != self.VERSION:
            rules, ours, ai = [], [], {}
            try:
                response = requests.get(f'{origin}/robots.txt', headers={'User-Agent': USER_AGENT}, timeout=10)
                # Some sites answer every path with their HTML page: no robots file.
                if response.status_code == 200 and not response.text.lstrip().startswith('<'):
                    rules, ours, ai = self.parse(response.text), self.our_rules(response.text), research_sites.ai_rules(response.text)
            except requests.RequestException:
                rules = []
            except ValueError:
                # An address that can't be parsed (e.g. a host label over 63 characters) can't be fetched or checked:
                # its results are left out.
                rules = [('', {'search': False, 'ai-input': False})]
            entry = {'at': time.time(), 'v': self.VERSION, 'rules': rules, 'ours': ours, 'ai': ai}
            with self.lock:
                self.cache[origin] = entry
                self.changed = True
        return entry

    def refusal(self, url):
        """Why a page stays out of prompts (None when it may go in): its Content-Signal, its robots.txt keeping our crawler
        or a named AI crawler from it, or its site's decision."""
        signals = self.signals_for(url)
        if signals.get('ai-input') is False or signals.get('search') is False:
            return 'content-signal'
        if not self.site_rules:
            return None
        parsed = urlparse(url)
        entry = self.entry(f'{parsed.scheme}://{parsed.netloc}')
        path = (parsed.path or '/') + (f'?{parsed.query}' if parsed.query else '')
        if not research_sites.rules_allow([tuple(rule) for rule in entry.get('ours') or []], path):
            return 'robots'
        if research_sites.ai_blocked_by({agent: [tuple(r) for r in rules] for agent, rules in (entry.get('ai') or {}).items()}, path):
            return 'ai-crawlers'
        if self.sites is not None:
            verdict, _ = self.sites.decision(url)
            if verdict != 'allow':
                return f'site-{verdict}'
        return None

    def allowed(self, url):
        return self.refusal(url) is None


# Same-matter merging (2026-10-02): a facet keeps at most N results, and several outlets covering one matter used them
# up (four articles on one Massachusetts wage citation pushed KinderCare's abuse lawsuit, the 10th result, out). Results
# about a matter already kept wait until every other matter has its place; they fill any room left, in their order.
MATTER_STOPWORDS = set('''that with from this have will their they been were which about after over into more than also said says
news according company companies employees employee workers worker jobs years year report reports reported state states
court courts lawsuit lawsuits settlement settlements settle settles settled case cases filed claims claim alleged allegations
violation violations penalty penalties fine fined fines citation citations million billion against under other these those
would could should while where when what there here such some most many much very just only first last back time people'''.split())
MONEY = re.compile(r'\$\s?(\d[\d,.]*)\s*(k|thousand|m|million|bn|b|billion)?\b', re.I)
MATTER_WORD = re.compile(r'[a-zà-ÿ]{4,}')


def matter_signature(result, name_words):
    """The words (4+ letters, not stop words or the employer's name), money amounts and date that tell a matter apart."""
    text = f"{result.get('title') or ''} {(result.get('text') or '')[:400]}".lower()
    words = {w for w in MATTER_WORD.findall(text) if w not in MATTER_STOPWORDS and w not in name_words}
    amounts = set()
    for m in MONEY.finditer(text):
        try:
            value = float(m.group(1).replace(',', '').rstrip('.'))
        except ValueError:
            continue
        unit = (m.group(2) or '').lower()
        value *= 1e3 if unit in ('k', 'thousand') else 1e6 if unit in ('m', 'million') else 1e9 if unit in ('b', 'bn', 'billion') else 1
        if value >= 1000:
            amounts.add(value)
    return words, amounts, str(result.get('date') or '')[:10]


def _days_apart(a, b):
    try:
        return abs((datetime.date.fromisoformat(a) - datetime.date.fromisoformat(b)).days)
    except ValueError:
        return None


def same_matter(a, b):
    """Whether two results' signatures cover one matter: most specific words shared, some shared within 10 days, or the
    same sum (within 10%) within 30 days."""
    (words_a, money_a, date_a), (words_b, money_b, date_b) = a, b
    overlap = len(words_a & words_b) / max(1, len(words_a | words_b))
    days = _days_apart(date_a, date_b) if date_a and date_b else None
    if overlap >= 0.35:
        return True
    if days is not None and days <= 10 and overlap >= 0.2:
        return True
    return days is not None and days <= 30 and any(abs(x - y) <= 0.1 * max(x, y) for x in money_a for y in money_b)


def matters_first(results, name):
    """Results reordered so each matter's first result comes before any second result about it."""
    name_words = set(MATTER_WORD.findall(name.lower()))
    signatures = [matter_signature(result, name_words) for result in results]
    first, rest = [], []
    for i in range(len(results)):
        (rest if any(same_matter(signatures[i], signatures[j]) for j in first) else first).append(i)
    return [results[i] for i in first + rest]


# A one-word name followed directly by one of these is still the employer, its parent or its careers site
# ("ManpowerGroup", "knitwellgroup.com", "sanfordcareers.com", "Citibank"); any other run-on is another name ("AccentCare").
NAME_SUFFIXES = ('group', 'groupe', 'careers', 'jobs', 'americas', 'america', 'health', 'healthcare', 'global', 'usa', 'inc', 'corp',
                 'corporation', 'holdings', 'international', 'bank', 'financial', 'services')


def fold(text, apostrophe=''):
    """Lower case, without accents, apostrophes replaced ("Intermarché" = "intermarche", "Lowe’s" = "lowes" or "lowe s")."""
    import unicodedata
    text = unicodedata.normalize('NFKD', str(text or '').lower())
    return re.sub(r"['\u2019]", apostrophe, ''.join(c for c in text if not unicodedata.combining(c)))


def relevant(result, name, domain):
    """Whether a result is about this employer: its cleaned name as whole words (2026-10-02: "Accent" matched AccentCare
    and Accenture), allowing a corporate suffix run on to a one-word name; a name of more than one part also without its
    spaces or punctuation, as in a URL or handle; or its own domain."""
    raw = ' '.join([result.get('title', ''), result.get('text', ''), result.get('url', '')])
    haystack = fold(raw)
    phrase = re.sub(r'\s+', ' ', fold(name)).strip()
    compact = re.sub(r'[^a-z0-9]', '', phrase)
    if phrase:
        suffix = '(?:' + '|'.join(NAME_SUFFIXES) + ')?' if compact == phrase else ''
        pattern = re.compile(r'(?<![a-z0-9])' + re.escape(phrase) + suffix + r'(?![a-z0-9])')
        # Apostrophes dropped ("Lowes" for Lowe's) or spaced ("SpaceX's" for SpaceX).
        if any(pattern.search(re.sub(r'\s+', ' ', text)) for text in (haystack, fold(raw, ' '))):
            return True
    if compact != phrase and len(compact) >= 5 and compact in re.sub(r'[^a-z0-9]', '', haystack):
        return True
    return bool(domain and domain in haystack)


# ── Evidence ────────────────────────────────────────────────────────────────────────────────────
# Government records keep a longer excerpt (2026-10-03, the user's go-ahead): an OSHA inspection page cut at 800
# characters ended at "Initial Violations | 11 | 2", before the columns' totals and the penalty rows that settle which
# violations were serious, willful or other. The longer text was already in the search result; it costs no request.
GOVERNMENT_MAX_CHARS = 2500
# A longer excerpt for employee review pages, where a profile says so (`review_max_chars`). Tried 2026-10-03 at the user's
# call ("keep longer excerpts of review pages") and turned off the same day ("let's go back in general to v7 & stick with
# that"): with them the review themes grew less stable, not more (complaint themes the same across three runs for 31% of
# the 45 benchmark employers, against 80% at 800 characters; experiments/2026-10-03_accuracy_and_health.ipynb). The
# held-out hand-scored set's prompts were built with it (experiments/tools/heldout.py).
REVIEW_MAX_CHARS = 3000
GOVERNMENT_HOST = re.compile(r'(?:^|\.)(?:gov|mil|gouv|gob|govt|gc|go|gv)(?:\.[a-z]{2})?$|(?:^|\.)(?:canada\.ca|europa\.eu|admin\.ch|bund\.de)$')
# Pages a chatbot wrote are left out of the evidence (2026-10-03, the user's go-ahead): Built In's company "FAQ" pages
# summarise "responses generated by popular LLMs", and an answer cited one as employee reviews (Woodforest).
# This site's own pages are left out too (the owner's call, 2026-10-05: our own URL must never be a source): an employer's
# page here states our scores, so citing it would be circular. Our pay measures reach the evidence as our own items.
AI_WRITTEN_URL = re.compile(r'builtin\.com/company/[^/]+/faq/|^https?://(?:[a-z0-9-]+\.)*jobsearchforgood\.com(?:[/?#]|$)', re.I)
AI_WRITTEN_TEXT = re.compile(r'(?:responses|answers) generated by (?:popular )?(?:LLMs?|AI|large language models)', re.I)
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


def is_government(host):
    return bool(GOVERNMENT_HOST.search(host.lower()))


def is_ai_written(result):
    return bool(AI_WRITTEN_URL.search(result.get('url', '')) or AI_WRITTEN_TEXT.search(result.get('text', '') or ''))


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


FACET_TITLES = {
    'identity': 'What the employer is', 'reviews': 'Employee reviews and workplace', 'risks': 'Lawsuits, layoffs and controversies',
    'impact': 'Mission and real-world impact', 'education': 'Education quality and reach', 'people_served': 'Safety of the people it serves',
    'risks_recent': 'Lawsuits, fines and investigations (the last two years)', 'risks_earlier': 'Lawsuits, fines and investigations (the four years before)',
    'risks_older': 'Lawsuits, fines and investigations (five to ten years ago)', 'workers': 'Treatment of workers: wages, discrimination, safety, unions',
    'people_served_more': 'More on the safety of the people it serves', 'reviews_more': 'More employee reviews',
    'strengths': 'Recognition, certifications and staff programmes',
    'all': 'Search results',
}
# The top tiers' own search (8.35.0, python/top_tiers.py): outside recognition and documented staff programmes, which no
# other search asks for. Its results go to the tier call only: in the main prompt they made the model call reputations
# strong from the employers' own award pages (experiments/2026-10-05_strengths_research).
STRENGTHS_QUERIES = ['{name} ranked best award winner', '{name} B Corp certified ISO 45001 credit rating',
                     '{name} tuition assistance training employees four-day week']
STRENGTHS_OBJECTIVE = ('Independent recognition of "{name}" and documented programmes for its people: rankings, ratings, awards and '
                       'certifications from outside bodies (national or industry rankings, customer-satisfaction rankings, safety awards, '
                       'OSHA VPP, ISO 45001, 27001 or 14001, B Corp, credit ratings, ethics rankings, hospital safety grades), independent '
                       'audits or verifications it publishes, and its staff programmes (tuition assistance, management training, paid '
                       "certifications, a four-day week, job-security or retention policies). Prefer independent sources (news, the ranking or "
                       "certifying body) over the employer's own pages, and leave out awards the employer gives to others.")


def gather(record, provider_name, templates, cache, robots, settings):
    """Search, filter and number the evidence for one employer: (evidence block, stats)."""
    queries = build_queries(record, templates)
    name = search_name(record['inputs'].get('company') or record['name'])
    domain = employer_domain(record['inputs'])
    objective = objective_for(record)
    owner = record.get('key') or record.get('name')   # whose searches these are, in the search database
    one_request = settings.get('one_request', False) and PROVIDERS[provider_name]['api'] == 'parallel'
    if settings.get('facet_requests') and PROVIDERS[provider_name]['api'] == 'parallel':
        # One request per facet, carrying all its phrasings and the facet's own objective.
        batches, facet_of = [], {}
        for facet, facet_queries in queries.items():
            facet_queries = facet_queries if isinstance(facet_queries, list) else [facet_queries]
            facet_of[' | '.join(facet_queries)] = facet
            objective = facet_objective(record, facet, settings.get('facet_objectives'), settings.get('employer_hint', False))
            batches += search(provider_name, facet_queries, objective, cache, True, settings['max_chars'], employer=owner)
    else:
        flat = [(facet, query) for facet, many in queries.items() for query in (many if isinstance(many, list) else [many])]
        batches = search(provider_name, [query for _, query in flat], objective, cache, one_request, settings['max_chars'], employer=owner)
        facet_of = {query: facet for facet, query in flat}
    stats = {'queries': len(queries), 'requests': len(batches), 'search_cost': sum(cost for _, _, cost, cached in batches if not cached),
             'search_cost_full': sum(cost for _, _, cost, _ in batches), 'results': 0, 'irrelevant': 0, 'opted_out': 0, 'duplicates': 0,
             'ai_written': 0, 'kept': 0, 'facets_with_evidence': 0, 'dated_from_text': 0}
    seen, sections = set(), []
    for query, results, _, _ in batches:
        facet = facet_of.get(query, 'all')
        kept = []
        limit = settings['max_results_per_query'] * (len(queries) if one_request else 1)
        for result in results:
            stats['results'] += 1
            url = result.get('url', '').split('#')[0]
            if not url or url in seen or any(url == k.get('url', '').split('#')[0] for k in kept):
                stats['duplicates'] += 1
                continue
            if settings['relevance_filter'] and not relevant(result, name, domain):
                stats['irrelevant'] += 1
                continue
            if is_ai_written(result):
                stats['ai_written'] += 1
                continue
            # One review, or reviews filtered by a word, job title or place, aren't an employer's reviews (scorecard v6).
            if settings.get('drop_narrow_reviews') and evidence_meta.review_kind('', url, result.get('title', '')) in evidence_meta.NARROW_KINDS:
                stats['narrow_reviews'] = stats.get('narrow_reviews', 0) + 1
                continue
            if settings['honour_ai_opt_out']:
                refused = robots.refusal(url) if hasattr(robots, 'refusal') else (None if robots.allowed(url) else 'content-signal')
                if refused:
                    stats['opted_out'] += 1
                    stats.setdefault('refused', {})[refused] = stats.setdefault('refused', {}).get(refused, 0) + 1
                    continue
            kept.append(result)
            # One request for every query: its results are shared out among them.
            if len(kept) >= limit and not settings.get('matters_first'):
                break
        if settings.get('matters_first'):
            merged = matters_first(kept, name)[:limit]
            stats['merged'] = stats.get('merged', 0) + sum(1 for r in kept[:limit] if r not in merged)
            kept = merged
        for result in kept:
            seen.add(result.get('url', '').split('#')[0])
        stats['kept'] += len(kept)
        stats['facets_with_evidence'] += bool(kept)
        sections.append((facet, kept))
    lines, number = [], 0
    for facet, kept in sections:
        lines.append(f"### {FACET_TITLES.get(facet, facet)}")
        if not kept:
            lines.append('(no relevant public results found)')
        for result in kept:
            number += 1
            host = urlparse(result['url']).netloc.removeprefix('www.')
            limit = max(settings['max_chars'], GOVERNMENT_MAX_CHARS) if is_government(host) else settings['max_chars']
            if settings.get('review_max_chars') and evidence_meta.review_kind(host, result.get('url', ''), result.get('title', '')) in ('main', 'interviews'):
                limit = max(limit, settings['review_max_chars'])
            text = re.sub(r'\s+', ' ', result.get('text') or result.get('title') or '').strip()[:limit]
            dated = result.get('date', '')[:10] or text_date(text, settings.get('today'))
            stats['dated_from_text'] += bool(dated and not result.get('date'))
            date = f', {dated}' if dated else ''
            # With evidence_urls, the page's address closes the line, so an answer's [n] can link to it (prompt 8.0+).
            url = f" <{result['url'][:300]}>" if settings.get('evidence_urls') and result.get('url') else ''
            lines.append(f'[{number}] {host}{date}: {result.get("title", "").strip()[:120]} — {text}{url}')
    return '\n'.join(lines), stats


# JSON mode: the answer is valid JSON of this shape. "identified" false means the employer can't be told apart
# (a job title as its name, a placeholder, several unrelated organisations and nothing settling which): no scores.
COMPANY_AI_SCHEMA = {
    'type': 'OBJECT',
    'properties': {
        'identified': {'type': 'BOOLEAN'},
        'location_fallback': {'type': 'STRING'},
        'audit': {'type': 'OBJECT', 'properties': {'summary': {'type': 'STRING'}, 'companyQuality': {'type': 'INTEGER'}, 'redFlags': {'type': 'INTEGER'}},
                  'required': ['summary', 'companyQuality', 'redFlags'], 'propertyOrdering': ['summary', 'companyQuality', 'redFlags']},
        'impact': {'type': 'OBJECT', 'properties': {'impactSummary': {'type': 'STRING'}, 'impactScore': {'type': 'INTEGER'}},
                   'required': ['impactSummary', 'impactScore'], 'propertyOrdering': ['impactSummary', 'impactScore']},
        'qualityOfLife': {'type': 'OBJECT', 'properties': {'employeeQualityOfLifeSummary': {'type': 'STRING'}, 'employeeQualityOfLifeScore': {'type': 'INTEGER'}},
                          'required': ['employeeQualityOfLifeSummary', 'employeeQualityOfLifeScore'],
                          'propertyOrdering': ['employeeQualityOfLifeSummary', 'employeeQualityOfLifeScore']},
    },
    'required': ['identified', 'location_fallback', 'audit', 'impact', 'qualityOfLife'],
    'propertyOrdering': ['identified', 'location_fallback', 'audit', 'impact', 'qualityOfLife'],
}
INVALID_JSON_LINE = "If you can't find any information on the company, just return invalid json so we can retry."
UNIDENTIFIED_LINE = ('Set "identified" to true when you can tell which employer this is. If you can\'t (the company name is a job title '
                     'or a placeholder, or it matches several unrelated organisations and nothing here settles which), set "identified" to '
                     'false, write "Employer could not be identified." in each summary and give 0 for every score: it won\'t be asked again.')
# The same for a prompt with no scores of its own (scorecard v5: scores come from the scorecard).
UNIDENTIFIED_LINE_SUMMARIES = UNIDENTIFIED_LINE.replace(' in each summary and give 0 for every score:', ' in each summary:')


def is_unidentified(text):
    try:
        return json.loads(text).get('identified') is False
    except (ValueError, AttributeError, TypeError):
        return False


EVIDENCE_INSTRUCTIONS = """## Research evidence
You have no web search tool for this task. The web search results below were gathered for you about this employer
(numbered, with each source's domain and date where known). Base the evaluation on this evidence and on well-established
facts you are confident about. Where a section has no results, no public evidence was found: say so rather than guessing,
and keep that score moderate. Attribute claims as the legal guidelines above require. Don't put the [n] numbers in the JSON.
"""


def finish_prompt(prompt, evidence, json_mode=False, instructions=None, unidentified_line=UNIDENTIFIED_LINE):
    """A filled-in company AI prompt with the evidence after it (and, in JSON mode, the "identified" rule).
    instructions replaces EVIDENCE_INSTRUCTIONS (e.g. scorecard.EVIDENCE_INSTRUCTIONS: summaries cite [n])."""
    prompt = prompt.rstrip()
    if json_mode:
        # No retry would find more: the evidence is fixed, so an employer that can't be identified says so.
        prompt = prompt.replace(INVALID_JSON_LINE, unidentified_line) if INVALID_JSON_LINE in prompt else prompt + '\n' + unidentified_line
    return prompt + '\n\n' + (instructions or EVIDENCE_INSTRUCTIONS) + '\n' + evidence + '\n'


def build_prompt(record, template, evidence, json_mode=False, instructions=None):
    return finish_prompt(ea.fill_template(template, record['inputs']), evidence, json_mode, instructions)


# ── Production: evidence for prompts the server wrote (server/notebooks/ai_batch.ipynb) ────────────────
ROLE_DETAILS = re.compile(
    r'## Role Details\n- Company: (?P<company>.*)\n- Location: (?P<location>.*)\n'
    r'- Job posting URL: (?P<source_url>.*) \(source: (?P<source>[^)\n]*)\)\n(?P<context>(?:- .*\n)*)')
DEFAULT_QUERY_TEMPLATES = {
    'identity': '{name} {location} company',
    'reviews': '{name} employee reviews Glassdoor Indeed work culture',
    'risks': '{name} lawsuit layoffs fraud violation controversy',
    'impact': '{name} mission social impact community',
}
DEFAULT_SETTINGS = {'max_results_per_query': 5, 'max_chars': 500, 'relevance_filter': True, 'honour_ai_opt_out': True, 'one_request': False}
DEFAULT_PUBLIC_RECORDS = ['osha', 'whd', 'sec', 'propublica', 'courtlistener']
# The batch pipeline's evidence ("evidence v2", 2026-09-30): on Parallel, one request per facet carrying its own objective
# and several phrasings. Same cost as one query per facet; on the golden set it found review ratings for 60% of employers
# (51% before) and six times the legal findings.
RESEARCH_SETTINGS = {**DEFAULT_SETTINGS, 'facet_requests': True, 'max_results_per_query': 6, 'max_chars': 600}
# Named research setups the server's manifest can ask for (the task's searchFirst.profile): query templates and settings.
# review_rich (prompt 8.0): review queries that reach sub-ratings, % recommend and interviews, risk queries that reach
# regulators and data breaches, more and longer results, and page addresses in the evidence for citation links.
REVIEW_RICH_SETTINGS = {**RESEARCH_SETTINGS, 'max_results_per_query': 8, 'max_chars': 800, 'facet_objectives': REVIEW_RICH_OBJECTIVES,
                        'evidence_urls': True}
# review_rich_context (prompt 8.0 from 2026-09-30): review_rich, with each objective saying which employer is meant
# (employer_hint) and the employer's own website searched too when it's known.
CONTEXT_QUERY_TEMPLATES = {**REVIEW_RICH_QUERY_TEMPLATES, 'identity': REVIEW_RICH_QUERY_TEMPLATES['identity'] + ['{name} {domain}']}
# The safety of the people an employer serves (2026-10-02, experiments/2026-10-01_harm_to_people_served.ipynb): the risk
# searches ask about lawsuits, labour regulators, scandals and breaches, never about harm to customers, patients or
# children; KinderCare's abuse and neglect cases came back 10th, behind four articles on one wage citation, and were cut.
PEOPLE_SERVED_QUERIES = ['{name} abuse neglect injury lawsuit', '{name} inspection violations safety', '{name} recall patients customers harmed']
PEOPLE_SERVED_OBJECTIVE = ('Harm to the people "{name}" serves or looks after (customers, patients, children, students, residents, clients): '
                           'abuse, neglect, injuries or deaths, unsafe care or products, recalls; and the lawsuits, inspections, regulator '
                           'findings or criminal charges about them.')
# Large employers (2026-10-02, the user asked: "if we find that an employer is very large, then we do more searches"): a
# facet keeps at most 8 results from a request of up to 10, so a large employer's decade of lawsuits, regulator actions
# and safety cases competed for 8 places, and its reviews for one request. The deep profile adds requests by period (each
# with its own places in the evidence) and by kind of matter. About 6 more requests ($0.006) and a longer prompt.
DEEP_QUERY_TEMPLATES = {
    'risks_recent': ['{name} lawsuit settlement {recent_years}', '{name} fined penalty regulator {recent_years}', '{name} investigation charges {recent_years}'],
    'risks_earlier': ['{name} lawsuit settlement {earlier_years}', '{name} fined penalty regulator {earlier_years}', '{name} investigation charges {earlier_years}'],
    'risks_older': ['{name} lawsuit settlement {older_years}', '{name} fined penalty regulator {older_years}'],
    'workers': ['{name} wage theft overtime lawsuit', '{name} discrimination harassment EEOC lawsuit', '{name} OSHA workplace injuries union strike'],
    'people_served_more': ['{name} death lawsuit negligence', '{name} recall injuries', '{name} regulator findings unsafe customers patients children'],
    'reviews_more': ['{name} employee reviews by role and location', '{name} Glassdoor Indeed rating trend culture'],
}
DEEP_OBJECTIVES = {
    'risks_recent': 'Lawsuits, settlements, fines, regulator actions, investigations and criminal charges involving "{name}" in {recent_years}.',
    'risks_earlier': 'Lawsuits, settlements, fines, regulator actions, investigations and criminal charges involving "{name}" in {earlier_years}.',
    'risks_older': 'Lawsuits, settlements, fines, regulator actions and investigations involving "{name}" in {older_years}.',
    'workers': 'How "{name}" treats its workers: wage and overtime cases, discrimination and harassment cases, workplace injuries and '
               'safety citations, union disputes and strikes.',
    'people_served_more': PEOPLE_SERVED_OBJECTIVE,
    'reviews_more': REVIEW_RICH_OBJECTIVES['reviews'],
}
RESEARCH_PROFILES = {
    'facets': (FACET_QUERY_TEMPLATES, RESEARCH_SETTINGS),
    'review_rich': (REVIEW_RICH_QUERY_TEMPLATES, REVIEW_RICH_SETTINGS),
    'review_rich_context': (CONTEXT_QUERY_TEMPLATES, {**REVIEW_RICH_SETTINGS, 'employer_hint': True}),
    # Prompt 8.0 from scorecard v5 (2026-10-01): the public records numbered after the search results, so answers cite them.
    'review_rich_v5': (CONTEXT_QUERY_TEMPLATES, {**REVIEW_RICH_SETTINGS, 'employer_hint': True, 'numbered_records': True,
                                                 'unidentified_line': UNIDENTIFIED_LINE_SUMMARIES}),
    # Prompt 8.0 from 2026-10-02: review_rich_v5 and a search for the safety of the people it serves (one more request).
    'review_rich_v5_served': ({**CONTEXT_QUERY_TEMPLATES, 'people_served': PEOPLE_SERVED_QUERIES},
                              {**REVIEW_RICH_SETTINGS, 'employer_hint': True, 'numbered_records': True, 'unidentified_line': UNIDENTIFIED_LINE_SUMMARIES,
                               'facet_objectives': {**REVIEW_RICH_OBJECTIVES, 'people_served': PEOPLE_SERVED_OBJECTIVE}}),
    # Prompt 8.0 from 2026-10-02 (the user asked for better recall): matters first within each facet, and the risk search
    # in the local language outside the US (experiments/2026-10-02_research_recall.ipynb).
    'review_rich_v5_recall': ({**CONTEXT_QUERY_TEMPLATES, 'risks': CONTEXT_QUERY_TEMPLATES['risks'] + ['{name} {legal_terms}'],
                               'people_served': PEOPLE_SERVED_QUERIES},
                              {**REVIEW_RICH_SETTINGS, 'employer_hint': True, 'numbered_records': True, 'unidentified_line': UNIDENTIFIED_LINE_SUMMARIES,
                               'facet_objectives': {**REVIEW_RICH_OBJECTIVES, 'people_served': PEOPLE_SERVED_OBJECTIVE}, 'matters_first': True,
                               # 2026-10-03 (the user's call): single reviews and pages filtered by a word, job title or place are
                               # left out (python/evidence_meta.py): they set Jobgether's 100% recommend and Mavis Tire's 5.0.
                               'drop_narrow_reviews': True}),
}
# Large employers: the recall profile and the deep searches; each request keeps all 10 of its results.
RESEARCH_PROFILES['review_rich_v5_deep'] = (
    {**RESEARCH_PROFILES['review_rich_v5_recall'][0], **DEEP_QUERY_TEMPLATES},
    {**RESEARCH_PROFILES['review_rich_v5_recall'][1], 'max_results_per_query': 10,
     'facet_objectives': {**RESEARCH_PROFILES['review_rich_v5_recall'][1]['facet_objectives'], **DEEP_OBJECTIVES}})

# Tiers by how many jobs an employer lists (the owner, 2026-10-11: "17 for 50+ jobs. 10 requests for less jobs", after a
# six-request tier and a no-search tier for single-job employers were judged too aggressive). Parallel charges a request,
# not a query, so the lean profile keeps nine of the deep profile's eleven facets, folding the oldest lawsuits into the
# earlier ones and the impact call's main phrasings into `impact`; with the tier call's strengths search that is ten
# requests (1.0 cent against the full 1.7).
_DEEP = RESEARCH_PROFILES['review_rich_v5_deep'][0]
LEAN_TEMPLATES = {
    **{facet: list(_DEEP[facet]) for facet in ('identity', 'reviews', 'risks', 'people_served', 'risks_recent', 'workers', 'people_served_more')},
    'risks_earlier': list(_DEEP['risks_earlier']) + list(_DEEP['risks_older']),
    'impact': list(_DEEP['impact']) + ['{name} impact report people served results', '{name} independent rating ranking accreditation evaluation',
                                       '{name} donations grants foundation nonprofit 501(c)(3)'],
}
RESEARCH_PROFILES['lean_v1'] = (LEAN_TEMPLATES, dict(RESEARCH_PROFILES['review_rich_v5_deep'][1]))
FULL_SEARCH_JOBS = 50    # employers listing this many jobs (or large by staff) get the full searches; the rest the lean ones


def evidence_instructions(name):
    """The evidence section's instructions by name (the task's searchFirst.evidence): 'scorecard' = summaries cite [n]."""
    if name == 'scorecard':
        import scorecard
        return scorecard.EVIDENCE_INSTRUCTIONS
    return EVIDENCE_INSTRUCTIONS


class Researcher:
    """Search-first evidence for the prompts the server queued, with caches shared across runs: search results,
    robots.txt signals and public records under `work_dir`. `augment` returns the prompt to send and what it cost."""

    def __init__(self, work_dir, provider='parallel-fast', one_request=False, public_records=DEFAULT_PUBLIC_RECORDS,
                 templates=None, settings=None, rules=None, profile=None, evidence=None):
        import public_records as pr
        self.pr = pr
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.provider = provider
        # Other providers take one query per request, so several phrasings per facet would multiply their cost.
        parallel = PROVIDERS[provider]['api'] == 'parallel'
        if profile and parallel:
            profile_templates, profile_settings = RESEARCH_PROFILES[profile]
        else:
            profile_templates, profile_settings = (FACET_QUERY_TEMPLATES, RESEARCH_SETTINGS) if parallel else (DEFAULT_QUERY_TEMPLATES, DEFAULT_SETTINGS)
        self.templates = templates or profile_templates
        self.settings = {**profile_settings, **(settings or {}), 'one_request': one_request}
        self.instructions = evidence_instructions(evidence)
        self.search_cache = SearchCache.shared(self.work_dir / 'search_cache' / f'{provider}.jsonl')
        # With the site rules on, only allowed sites' pages go into prompts (research_sites.py; off by default).
        # One set of robots signals for every researcher of this folder in the process (55 MB of JSON, once).
        Researcher._robots = getattr(Researcher, '_robots', {})
        if self.work_dir not in Researcher._robots:
            Researcher._robots[self.work_dir] = RobotsSignals(self.work_dir / 'robots_signals.json', sites=research_sites.sites(), site_rules=research_sites.enforced())
        self.robots = Researcher._robots[self.work_dir]
        self.sources = list(public_records or [])
        self.records_cache = pr.RecordsCache.shared(self.work_dir / 'public_records_cache.jsonl') if self.sources else None
        self.rules = {**pr.DEFAULT_RULES, **(rules or {})}

    def record_for(self, prompt, employer_name, employer_key):
        role = ROLE_DETAILS.search(prompt.rstrip() + '\n')
        inputs = {field: role.group(field).strip() for field in ('company', 'location', 'source_url', 'source')} if role else \
            {'company': employer_name, 'location': '', 'source_url': '', 'source': ''}
        inputs['employer_context'] = role.group('context').strip() if role else ''
        return {'name': employer_name, 'employer_key': employer_key, 'inputs': inputs}

    def augment(self, prompt, employer_name, employer_key, json_mode=True):
        """(prompt with evidence, stats): stats has search_cost (new searches only), kept results, public-record alarms."""
        record = self.record_for(prompt, employer_name, employer_key)
        evidence, stats = gather(record, self.provider, self.templates, self.search_cache, self.robots, self.settings)
        if self.sources:
            public = self.pr.check(record, self.sources, self.rules, self.records_cache, self.work_dir)
            first = (max((int(n) for n in re.findall(r'^\[(\d+)\]', evidence, re.M)), default=0) + 1) if self.settings.get('numbered_records') else None
            evidence = self.pr.evidence_section(public, first) + '\n' + evidence
            stats['alarms'] = public['alarms']
        return finish_prompt(prompt, evidence, json_mode, self.instructions, self.settings.get('unidentified_line', UNIDENTIFIED_LINE)), stats

    def save(self):
        self.robots.save()


# ── Runs ────────────────────────────────────────────────────────────────────────────────────────
def public_records_for(records, settings, results_dir, log=print):
    """The public-records check for every record (cached): {employer_key: result}. Free sources only."""
    import public_records as pr
    options = settings.get('public_records') or {}
    if not options.get('sources'):
        return {}
    results_dir = Path(results_dir)
    cache = pr.RecordsCache(results_dir / 'public_records_cache.jsonl')
    rules = {**pr.DEFAULT_RULES, **(options.get('rules') or {})}
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for record, result in zip(records, pool.map(lambda r: pr.check(r, options['sources'], rules, cache, results_dir), records)):
            out[record['employer_key']] = result
    alarming = sum(1 for result in out.values() if result['alarming'])
    log(f'Public records: {len(out)} employer(s) checked, {alarming} with an alarm')
    return out


def run(client, records, run_config, template, templates, results_dir, settings, log=print, records_by_employer=None):
    """Public records first (free); an employer with an alarm is recorded with its findings and, when
    settings['public_records']['skip_ai_when_alarming'], skips search and the model. Otherwise searches (cached),
    builds the prompt with both kinds of evidence and asks Gemini without its search tool (cached by prompt)."""
    import public_records as pr
    results_dir = Path(results_dir)
    # A run can use its own prompt template (a file path), e.g. one of prompt_variants/.
    if run_config.get('template'):
        template = Path(run_config['template']).read_text()
    # A run can override settings: one_request, max_chars, json_mode, max_results_per_query.
    settings = {**settings, **{key: run_config[key] for key in ('one_request', 'max_chars', 'json_mode', 'max_results_per_query', 'thinking_level', 'facet_requests', 'facet_objectives',
                                                                       'employer_hint', 'evidence_urls') if key in run_config}}
    json_mode = settings.get('json_mode', False)
    cache = SearchCache(results_dir / 'search_cache' / f"{run_config['provider']}.jsonl")
    robots = RobotsSignals(results_dir / 'robots_signals.json', sites=research_sites.sites(), site_rules=research_sites.enforced())
    path = results_dir / f"{run_config['name']}.jsonl"
    done = ea.load_results(path)
    lock, stop = threading.Lock(), threading.Event()
    counters = {'asked': 0, 'reused': 0, 'failed': 0, 'skipped': 0}
    records_by_employer = records_by_employer if records_by_employer is not None else public_records_for(records, settings, results_dir, log)
    skip_alarming = (settings.get('public_records') or {}).get('skip_ai_when_alarming', False)

    def one(record):
        if stop.is_set():
            return
        public = records_by_employer.get(record['employer_key'])
        if public and public['alarming'] and skip_alarming:
            if (record['employer_key'], 'public-records') not in done:
                with lock, path.open('a') as out:
                    out.write(json.dumps({'employer_key': record['employer_key'], 'name': record['name'], 'hash': 'public-records',
                                          'run': run_config['name'], 'skipped': 'alarming public records', 'alarms': public['alarms'],
                                          'facts': public['facts'], 'asked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}) + '\n')
            with lock:
                counters['skipped'] += 1
            return
        try:
            evidence, stats = gather(record, run_config['provider'], templates, cache, robots, settings)
        except Exception as error:  # noqa: BLE001 - a provider error is recorded, the run goes on
            with lock:
                counters['failed'] += 1
            log(f"  {record['name'][:40]}: search failed: {str(error)[:160]}")
            return
        if public:
            evidence = pr.evidence_section(public) + '\n' + evidence
        prompt = build_prompt(record, template, evidence, json_mode, run_config.get('evidence_instructions'))
        thinking = settings.get('thinking_level')
        digest = ea.prompt_hash(prompt + ('\n[json mode]' if json_mode else '') + (f'\n[thinking {thinking}]' if thinking else ''),
                                run_config['model'], ea.SYSTEM_INSTRUCTION, False)
        previous = done.get((record['employer_key'], digest))
        if previous and not previous.get('error'):
            with lock:
                counters['reused'] += 1
            return
        row = {'employer_key': record['employer_key'], 'name': record['name'], 'hash': digest, 'run': run_config['name'],
               'model': run_config['model'], 'provider': run_config['provider'], 'evidence': evidence, 'stats': stats,
               'asked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
        try:
            row.update(ea.ask(client, run_config['model'], prompt, ea.SYSTEM_INSTRUCTION, google_search=False,
                              response_schema=(run_config.get('response_schema') or COMPANY_AI_SCHEMA) if json_mode else None,
                              thinking_level=thinking))
        except ea.CreditsExhausted as error:
            stop.set()
            log(f'Gemini credits are used up: stopping ({str(error)[:120]})')
            return
        except Exception as error:  # noqa: BLE001
            row['error'] = str(error)[:500]
        with lock:
            counters['asked'] += 1
            with path.open('a') as out:
                out.write(json.dumps(row, ensure_ascii=False) + '\n')

    log(f"{run_config['name']}: {run_config['provider']} search, then {run_config['model']}")
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, settings.get('concurrency', 4))) as pool:
        for count, _ in enumerate(pool.map(one, records), start=1):
            if count % 10 == 0:
                log(f"  {run_config['name']}: {count}/{len(records)}")
    robots.save()
    log(f"  {run_config['name']}: {counters['asked']} asked, {counters['reused']} answered before, {counters['skipped']} skipped for alarming "
        f"public records, {counters['failed']} search failures")
    if stop.is_set():
        raise ea.CreditsExhausted('Gemini credits are used up')


def latest_rows(path, include_skipped=False):
    """The newest answered row per employer in a results file (any prompt), e.g. the Google-grounded baseline."""
    rows = {}
    if Path(path).exists():
        for line in Path(path).read_text().split('\n'):
            if line.strip():
                row = json.loads(line)
                if not row.get('error') and (include_skipped or not row.get('skipped')):
                    rows[row['employer_key']] = row
    return rows


def scored(records, run_name, results_dir, offsets, baseline_path=None):
    """Legacy, new (and grounded-baseline) scores side by side for a run, with search and model costs."""
    rows = latest_rows(Path(results_dir) / f'{run_name}.jsonl', include_skipped=True)
    baseline = latest_rows(baseline_path) if baseline_path else {}
    out = []
    for record in records:
        row = rows.get(record['employer_key'])
        unidentified = bool(row and not row.get('skipped') and is_unidentified(row.get('text')))
        parsed = ea.parse_answer(row.get('text')) if row and not row.get('skipped') and not unidentified else None
        new = ea.shown_scores(parsed['raw_scores'], offsets) if parsed else {}
        base_parsed = ea.parse_answer(baseline[record['employer_key']].get('text')) if record['employer_key'] in baseline else None
        base = ea.shown_scores(base_parsed['raw_scores'], offsets) if base_parsed else {}
        stats = (row or {}).get('stats') or {}
        skipped = bool(row and row.get('skipped'))
        line = {'run': run_name, 'employer_key': record['employer_key'], 'name': record['name'], 'answered': bool(row) and not skipped,
                'skipped': skipped, 'unidentified': unidentified, 'alarms': '; '.join((row or {}).get('alarms') or []),
                'parsed': parsed is not None, 'search_cost': stats.get('search_cost_full', 0 if skipped else None),
                'llm_cost': 0 if skipped else (ea.call_cost(row) if row else None),
                'kept': stats.get('kept'), 'results': stats.get('results'), 'irrelevant': stats.get('irrelevant'), 'opted_out': stats.get('opted_out'),
                'facets_with_evidence': stats.get('facets_with_evidence'), 'queries': stats.get('queries'),
                'evidence_chars': len((row or {}).get('evidence') or ''), 'prompt_tokens': (row or {}).get('prompt_tokens'),
                'output_tokens': (row or {}).get('output_tokens'), 'thinking_tokens': (row or {}).get('thinking_tokens')}
        for metric in ea.METRICS:
            line[f'legacy_{metric}'] = record['legacy']['scores'][metric]
            line[f'new_{metric}'] = new.get(metric)
            line[f'grounded_{metric}'] = base.get(metric)
            line[f'legacy_{metric}_summary'] = record['legacy']['summaries'][metric]
            line[f'new_{metric}_summary'] = parsed['summaries'][metric] if parsed else None
        out.append(line)
    return out
