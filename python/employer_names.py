"""Wrong employer names: board IDs, slugs, job boards and placeholders shown as the employer.

A Workday board with no name in data/ats-discovery/workday.txt shows its tenant ID ("Genpt", "Jci", "Globalhr"), a board
named from its slug shows the slug ("openai"), and some feeds name a job board, an ad platform or a placeholder as the
employer ("Appcastenterprise", "Particulier Employeur"). This module finds them in the search index, gathers evidence (a
web search for the board's address or the name, plus the jobs' titles and text) and asks Gemini for the organisation's
everyday name. Every proposal is reviewed before it's applied (python/experiments/2026-10-02_employer_name_fixes.ipynb).

It also holds the batch runner's agency check (flag_agencies, since 2026-10-02): an employer about to be sent whose ads
mostly say it hires "on behalf of our client" is held back and staged in server/data/middlemen-pending.txt for a person:

    python3 python/employer_names.py agencies                             the staged ones
    python3 python/employer_names.py agency KEY [KEY ...]                 list them in middlemen.txt as agencies (or --all)
    python3 python/employer_names.py employer KEY [KEY ...] --note ""     keep them as employers, for good
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import collections
import concurrent.futures as cf
import html
import json
import re
import sqlite3
import threading
import unicodedata
from pathlib import Path

import employer_ai as ea
import search_first as sf

SERVER = ea.REPO / 'server'
DISCOVERY = SERVER / 'data' / 'ats-discovery'
RENAMES_FILE = SERVER / 'data' / 'employer-renames.txt'
INDEX_DB = SERVER / 'cache' / 'search_index.sqlite'
JOBS_DB = SERVER / 'cache' / 'scraped_jobs.sqlite'
WORK = Path(__file__).resolve().parent / 'search_first_results' / 'employer_names'
MODEL = 'gemini-3.8-flash'

# prettifyCompanySlug (server/src/scraping/core/PortalIngestionUtils.ts): an unnamed board's name.
UPPERCASE_SLUG_WORDS = {'ai', 'io', 'hq', 'uk', 'us', 'eu', 'usa', 'xr', 'vr', 'ml', 'hr', 'ngo', 'llc', 'gmbh', 'ag', 'bv', 'nyc', 'sf',
                        'api', 'crm', 'erp', 'saas', 'b2b'}


def prettify(slug):
    return ' '.join(word.upper() if word.lower() in UPPERCASE_SLUG_WORDS else word[:1].upper() + word[1:]
                    for word in re.split(r'[-_\s]+', str(slug or '').strip()) if word)


def read_only(path):
    # Shared across the proposal threads, always under Index.lock.
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True, check_same_thread=False, timeout=60)


def text_of(description):
    text = html.unescape(re.sub(r'<[^>]+>', ' ', description or ''))
    return re.sub(r'\s+', ' ', text).strip()


# ── The index ───────────────────────────────────────────────────────────────────────────────────
class Index:
    """Employers in the search index, with their jobs' sources, addresses and text."""

    def __init__(self):
        self.idx = read_only(INDEX_DB)
        self.jobs = read_only(JOBS_DB)
        self.components = dict(self.idx.execute('SELECT id, name FROM components'))
        self.employers = {key: {'key': key, 'name': name, 'jobs': n, 'titles': json.loads(titles or '[]')}
                          for key, name, n, titles in self.idx.execute('SELECT employer_key, name, job_count, sample_titles FROM employers')}
        self.lock = threading.Lock()

    def sources(self, key):
        rows = self.idx.execute('SELECT component_id, COUNT(*) FROM jobs WHERE employer_key = ? GROUP BY component_id ORDER BY 2 DESC', (key,))
        return {self.components.get(c, str(c)): n for c, n in rows}

    def samples(self, key, n=3, component=None, head=600, tail=400, spread=False):
        """Up to n distinct jobs: source, title, location, address, and the start and end of the description. spread: drawn
        from all its jobs in a scrambled but fixed order, not its first (an agency's first ads can be its own recruiters')."""
        with self.lock:
            sql = ('SELECT component_id, job_key FROM jobs WHERE employer_key = ?' + (' AND component_id = ?' if component is not None else '')
                   + (' ORDER BY (rid * 2654435761) % 4294967296' if spread else '') + ' LIMIT 60')   # spread, but the same each time
            rows = self.idx.execute(sql, (key, component) if component is not None else (key,)).fetchall()
            out, seen = [], set()
            for comp, job_key in rows:
                row = self.jobs.execute('SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?',
                                        (self.components[comp], job_key)).fetchone()
                if not row:
                    continue
                job = json.loads(row[0])
                text = text_of(job.get('description'))
                if text[:200] in seen and text:
                    continue
                seen.add(text[:200])
                out.append({'source': self.components[comp], 'title': job.get('name') or '', 'location': job.get('location') or '',
                            'url': job.get('source_url') or '', 'head': text[:head], 'tail': text[-tail:] if len(text) > head else ''})
                if len(out) >= n:
                    break
            return out


# ── Workday boards with no name ─────────────────────────────────────────────────────────────────
def workday_boards():
    boards = []
    for number, raw in enumerate((DISCOVERY / 'workday.txt').read_text().split('\n'), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        parts = [part.strip() for part in line.split('|')]
        if len(parts) < 3:
            continue
        tenant, wd, site = parts[:3]
        boards.append({'line': number, 'tenant': tenant, 'wd': wd, 'site': site, 'name': '|'.join(parts[3:]).strip(),
                       'url': f'https://{tenant}.{wd}.myworkdayjobs.com/{site}'})
    return boards


def unnamed_workday(index):
    """Unnamed Workday boards with their jobs in the index (shown as the prettified tenant ID)."""
    out = []
    for board in workday_boards():
        if board['name']:
            continue
        shown = prettify(board['tenant'])
        employer = index.employers.get(shown.lower(), {})
        out.append({**board, 'shown': shown, 'key': shown.lower(), 'jobs': employer.get('jobs', 0), 'titles': employer.get('titles', [])})
    return sorted(out, key=lambda b: -b['jobs'])


# ── Evidence and the model's proposal ───────────────────────────────────────────────────────────
NAME_SCHEMA = {
    'type': 'object',
    'properties': {
        'name': {'type': 'string', 'description': "The organisation's everyday name, or '' when the evidence doesn't show it."},
        'kind': {'type': 'string', 'enum': ['employer', 'staffing_agency', 'job_board', 'several_organisations', 'not_an_organisation', 'unknown']},
        'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
        'evidence': {'type': 'string', 'description': 'The fact that shows it, quoting the result or job text.'},
    },
    'required': ['name', 'kind', 'confidence', 'evidence'],
}

RULES = """Rules:
- Use the name the organisation uses for itself in everyday use and its own ads: "Johnson Controls", not "Johnson Controls International plc"; "Booz Allen Hamilton", not "BAH"; "Mass General Brigham", not "Massgeneralbrigham". Keep its own spelling and capitals ("KinderCare", "AdventHealth", "O'Reilly Auto Parts").
- No legal forms (Inc., LLC, plc, GmbH, NV) unless they're part of how it's known.
- When several organisations share the name, add what tells this one apart in brackets: its place or website, e.g. "Baptist Health (Kentucky)".
- A parent whose career site lists several brands: the name the site uses (e.g. "RTX" for Raytheon, Pratt & Whitney and Collins Aerospace).
- kind: "staffing_agency" for a recruitment, staffing or temp agency hiring for clients; "job_board" for a job board, aggregator or ad platform listing other organisations' jobs; "several_organisations" when the jobs are plainly with different organisations under a name that isn't theirs (a software tool, a feed, a placeholder); "not_an_organisation" for a placeholder or a private individual.
- Only name what the evidence shows (or what is certain from the address itself). Otherwise name '' and confidence "low"."""


def workday_evidence(board, index, cache):
    queries = [f'"{board["tenant"]}.{board["wd"]}.myworkdayjobs.com"', f'{board["tenant"]} {board["site"]} myworkdayjobs careers']
    objective = f'Which company or organisation runs the Workday career site {board["url"]} (tenant "{board["tenant"]}", site "{board["site"]}")?'
    [(_, results, cost, cached)] = sf.search('parallel-fast', queries, objective, cache, True, 400)
    samples = index.samples(board['key'], 4) if board['jobs'] else []
    return results, samples, cost


def workday_prompt(board, results, samples):
    lines = [f'A job search site shows the jobs of a Workday career site under its tenant ID. Name the organisation that runs it.',
             f'Career site: {board["url"]}', f'Tenant ID: {board["tenant"]}   Site ID: {board["site"]}', '']
    if samples:
        lines.append('Some of its jobs (title | location):')
        lines += [f'- {s["title"]} | {s["location"]}' for s in samples]
        lines.append('')
    lines.append('Web search results:')
    for i, r in enumerate(results[:8], 1):
        lines.append(f'[{i}] {r["title"]} <{r["url"]}>: {r["text"][:350]}')
    return '\n'.join(lines + ['', RULES])


def needs_search(name):
    """A one-word name (a slug, an acronym or words run together) or one with URL-like characters: a web search shows who it is."""
    name = str(name or '').strip()
    return ' ' not in name or bool(re.search(r'[_/]|\.(?:com|org|net|io|co)\b', name))


def name_evidence(employer, index, cache):
    """A non-Workday candidate: its jobs' text, and for a one-word name a web search for it with its jobs' addresses."""
    samples = index.samples(employer['key'], 3)
    if not needs_search(employer['name']):
        return [], samples, 0
    hosts = sorted({re.sub(r'^www\.', '', re.findall(r'https?://([^/]+)', s['url'])[0]) for s in samples if s['url'].startswith('http')})
    queries = [f'"{employer["name"]}" company', f'{employer["name"]} jobs ' + ' '.join(hosts[:2])]
    objective = f'Which organisation is "{employer["name"]}", the employer named on job ads at {", ".join(hosts[:3]) or "job boards"}?'
    [(_, results, cost, cached)] = sf.search('parallel-fast', queries, objective, cache, True, 400)
    return results, samples, cost


def name_prompt(employer, results, samples, sources):
    lines = [f'A job search site shows these jobs under the employer name "{employer["name"]}". Is that the name of the organisation the jobs '
             'are with, as it calls itself? If not, what is? Or is the name a job board, ad platform, staffing agency or placeholder rather than the employer?',
             f'Sources: {", ".join(f"{k} ({v})" for k, v in list(sources.items())[:4])}   Jobs: {employer["jobs"]}', '', 'Some of its jobs:']
    for s in samples:
        lines.append(f'- {s["title"]} | {s["location"]} | {s["url"][:120]}')
        if s['head']:
            lines.append(f'  Start: {s["head"][:500]}')
        if s['tail']:
            lines.append(f'  End: {s["tail"][:300]}')
    if results:
        lines += ['', 'Web search results:']
        for i, r in enumerate(results[:8], 1):
            lines.append(f'[{i}] {r["title"]} <{r["url"]}>: {r["text"][:300]}')
    return '\n'.join(lines + ['', RULES, '- If the shown name is already right, return it unchanged (kind "employer", or "staffing_agency" / "job_board" when it is one).'])


class Proposals:
    """One JSON line per candidate: its evidence summary and the model's answer. Never asks twice."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.rows = {}
        if self.path.exists():
            for line in self.path.read_text().split('\n'):
                if line.strip():
                    row = json.loads(line)
                    self.rows[row['id']] = row
        self.lock = threading.Lock()

    def put(self, row):
        with self.lock:
            self.rows[row['id']] = row
            with self.path.open('a') as out:
                out.write(json.dumps(row, ensure_ascii=False) + '\n')


def propose(items, evidence, prompt_for, proposals, concurrency=8, log=print):
    """items: dicts with an 'id'. evidence(item) -> (results, samples, search cost); prompt_for(item, results, samples) -> prompt."""
    from google import genai
    client = genai.Client(api_key=ea.read_api_key())
    todo = [item for item in items if item['id'] not in proposals.rows]
    done = [0]

    def one(item):
        results, samples, search_cost = evidence(item)
        prompt = prompt_for(item, results, samples)
        answer = ea.ask(client, MODEL, prompt, None, False, response_schema=NAME_SCHEMA, temperature=0)
        parsed = json.loads(answer['text'] or '{}')
        row = {'id': item['id'], **{k: item.get(k) for k in ('name', 'shown', 'tenant', 'site', 'url', 'jobs', 'key')},
               'proposal': parsed, 'results': [{'title': r['title'], 'url': r['url']} for r in results[:5]],
               'samples': [s['title'] for s in samples], 'cost': (ea.call_cost({**answer, 'model': MODEL}) or 0) + (search_cost or 0)}
        proposals.put(row)
        done[0] += 1
        if done[0] % 100 == 0:
            log(f'{done[0]} of {len(todo)} proposed')

    with cf.ThreadPoolExecutor(concurrency) as pool:
        for future in cf.as_completed([pool.submit(one, item) for item in todo]):
            error = future.exception()
            if isinstance(error, ea.CreditsExhausted):
                pool.shutdown(cancel_futures=True)
                raise error
            if error:
                log(f'failed: {error}')
    return proposals


# ── Applying ────────────────────────────────────────────────────────────────────────────────────
def name_workday_lines(names_by_line):
    """Writes names into workday.txt's 4th field: {line number: name}. Returns how many lines changed."""
    path = DISCOVERY / 'workday.txt'
    lines = path.read_text().split('\n')
    changed = 0
    for number, name in names_by_line.items():
        parts = lines[number - 1].split('|')
        if len(parts) < 3 or (len(parts) > 3 and parts[3].strip()):
            continue
        lines[number - 1] = '|'.join(parts[:3] + [name])
        changed += 1
    path.write_text('\n'.join(lines))
    return changed


def rename_fields(line):
    """A rename line's fields, split at a bare '|': a name may hold a spaced one ("VluchtelingenWerk | Vrijwilligers") or end
    with one ("FAB |"), as the server reads it (EmployerRenames.renameFields)."""
    return [part.strip() for part in re.split(r'(?<!\s)\||(?<=\s)\|(?![\s|])', line)]


HAND_SECTION = '# Wrong names (board IDs, slugs, job boards): python/employer_names.py, reviewed by hand'


def add_renames(rows, reason):
    """Appends `Source|Name|New name   # why` lines to the hand-made part of employer-renames.txt (above its marker line).
    rows: (source, shown name, new name). Lines already there are skipped. Returns how many were added."""
    text = RENAMES_FILE.read_text()
    have = {tuple(part.lower() for part in rename_fields(line.split('   #')[0])[:2]) for line in text.split('\n') if '|' in line and not line.startswith('#')}
    new = [f'{source}|{shown}|{name}   # {reason}' for source, shown, name in rows if (source.lower(), shown.lower()) not in have]
    if not new:
        return 0
    marker = next((line for line in text.split('\n') if line.startswith('# ---') or 'name_clashes' in line and line.startswith('#')), None)
    block = '\n'.join(([HAND_SECTION] if HAND_SECTION not in text else []) + new) + '\n'
    if HAND_SECTION in text:
        at = text.index(HAND_SECTION) + len(HAND_SECTION) + 1
        text = text[:at] + '\n'.join(new) + '\n' + text[at:]
    elif marker:
        at = text.index(marker)
        text = text[:at] + block + '\n' + text[at:]
    else:
        text = text.rstrip('\n') + '\n\n' + block
    RENAMES_FILE.write_text(text)
    return len(new)


# ── A rename's other sources ────────────────────────────────────────────────────────────────────
SOURCE_SCHEMA = {
    'type': 'object',
    'properties': {
        'same': {'type': 'boolean', 'description': 'Whether these jobs are with the organisation named.'},
        'evidence': {'type': 'string', 'description': 'The words in the ads that show it either way.'},
    },
    'required': ['same', 'evidence'],
}


def source_prompt(old, new, source, samples):
    lines = [f'A job search site shows these jobs from the source "{source}" under the employer name "{old}". We believe the employer is '
             f'"{new}". Are these jobs with {new}? Answer from the ads only: false if they are plainly with another organisation, or if '
             'nothing in them points to it.', '']
    for s in samples:
        lines.append(f'- {s["title"]} | {s["location"]} | {s["url"][:120]}')
        if s['head']:
            lines.append(f'  Start: {s["head"][:500]}')
        if s['tail']:
            lines.append(f'  End: {s["tail"][:300]}')
    return '\n'.join(lines)


def check_sources(pairs, index, path=WORK / 'source_checks.jsonl', concurrency=8, log=print):
    """pairs: [(key, old name, new name, source)]. Asks, for each, whether the source's own ads are with the new name.
    Returns {(key, source): {'same': bool, 'evidence': str}} (cached)."""
    from google import genai
    client = genai.Client(api_key=ea.read_api_key())
    store = Proposals(path)
    todo = [p for p in pairs if f'{p[0]}|{p[3]}' not in store.rows]

    def one(pair):
        key, old, new, source = pair
        comp = next((cid for cid, name in index.components.items() if name == source), None)
        samples = index.samples(key, 3, component=comp)
        answer = ea.ask(client, MODEL, source_prompt(old, new, source, samples), None, False, response_schema=SOURCE_SCHEMA, temperature=0)
        store.put({'id': f'{key}|{source}', 'old': old, 'new': new, 'source': source, 'answer': json.loads(answer['text'] or '{}'),
                   'cost': ea.call_cost({**answer, 'model': MODEL}) or 0})

    with cf.ThreadPoolExecutor(concurrency) as pool:
        for future in cf.as_completed([pool.submit(one, p) for p in todo]):
            if future.exception():
                log(f'failed: {future.exception()}')
    return {tuple(row['id'].split('|', 1)): row['answer'] for row in store.rows.values()}


# ── Name clashes: one name, several organisations ─────────────────────────────────────────────
SHARED_HOSTS = {'boards.greenhouse.io', 'job-boards.greenhouse.io', 'jobs.lever.co', 'jobs.eu.lever.co', 'jobs.ashbyhq.com',
                'apply.workable.com', 'jobs.smartrecruiters.com', 'jobs.jobvite.com', 'ats.rippling.com', 'jobs.workable.com'}


def board_of(url):
    """A job's board: its platform account (first path segment on a shared host), else its host."""
    from urllib.parse import urlparse
    parsed = urlparse(url or '')
    host = parsed.netloc.lower().removeprefix('www.')
    if host in SHARED_HOSTS:
        segment = next((part for part in parsed.path.split('/') if part), '')
        return f'https://{host}/{segment}' if segment else f'https://{host}/'
    return f'https://{host}/' if host else ''


def clash_boards(index, key, per_board=2):
    """[(component, board address, job count, samples)] for one employer key."""
    with index.lock:
        rows = index.idx.execute('SELECT component_id, job_key, url, title, location FROM jobs WHERE employer_key = ?', (key,)).fetchall()
    groups = collections.defaultdict(list)
    for comp, job_key, url, title, location in rows:
        groups[(index.components.get(comp, str(comp)), board_of(url))].append((comp, job_key, title, location))
    out = []
    for (component, board), jobs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        samples = []
        for comp, job_key, title, location in jobs[:per_board]:
            with index.lock:
                row = index.jobs.execute('SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?', (component, job_key)).fetchone()
            text = text_of(json.loads(row[0]).get('description')) if row else ''
            samples.append({'title': title or '', 'location': location or '', 'opening': text[:260]})
        out.append({'component': component, 'board': board, 'jobs': len(jobs), 'samples': samples})
    return out


CLASH_SCHEMA = {
    'type': 'object',
    'properties': {
        'groups': {'type': 'array', 'items': {'type': 'object', 'properties': {
            'boards': {'type': 'array', 'items': {'type': 'integer'}, 'description': 'The numbers of the boards that are this organisation.'},
            'organisation': {'type': 'string', 'description': 'Who it is, in a few words.'},
            'name': {'type': 'string', 'description': "Its name as it calls itself, made distinct where others share it: add its place or website in brackets."},
            'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
        }, 'required': ['boards', 'organisation', 'name', 'confidence']}},
        'plain': {'type': 'integer', 'description': 'The index in groups of the organisation the plain name most commonly means (it keeps it), or -1.'},
    },
    'required': ['groups', 'plain'],
}


def clash_prompt(name, boards):
    lines = [f'A job search site shows all these jobs under the employer name "{name}", but they may come from different organisations '
             'that share the name. Group the boards (numbered) by the organisation the jobs are with, using the ads only. Boards on a '
             'feed of many employers (Jooble, Adzuna, Himalayas, EURES and the like) may mix several organisations: put such a board with '
             'the organisation most of its sampled ads are with. Name each organisation as it calls itself, adding its place or website in '
             'brackets where another organisation shares the name. Say which group the plain name most commonly means (it keeps the name).', '']
    for i, b in enumerate(boards):
        lines.append(f"[{i}] {b['component']} {b['board']} ({b['jobs']} jobs)")
        for s in b['samples']:
            lines.append(f"    - {s['title']} | {s['location']} | {s['opening'][:240]}")
    return '\n'.join(lines)


def group_clashes(candidates, index, path=WORK / 'clash_groups.jsonl', concurrency=8, log=print):
    """candidates: [{'key', 'name'}]. The model's grouping of each name's boards (cached)."""
    from google import genai
    client = genai.Client(api_key=ea.read_api_key())
    store = Proposals(path)
    todo = [c for c in candidates if c['key'] not in store.rows]

    def one(candidate):
        boards = clash_boards(index, candidate['key'])
        if len(boards) == 0:
            store.put({'id': candidate['key'], 'name': candidate['name'], 'boards': [], 'answer': {'groups': [], 'plain': -1}, 'cost': 0})
            return
        answer = ea.ask(client, MODEL, clash_prompt(candidate['name'], boards[:25]), None, False, response_schema=CLASH_SCHEMA, temperature=0)
        store.put({'id': candidate['key'], 'name': candidate['name'], 'boards': [{k: b[k] for k in ('component', 'board', 'jobs')} for b in boards[:25]],
                   'answer': json.loads(answer['text'] or '{}'), 'cost': ea.call_cost({**answer, 'model': MODEL}) or 0})

    with cf.ThreadPoolExecutor(concurrency) as pool:
        for future in cf.as_completed([pool.submit(one, c) for c in todo]):
            if future.exception():
                log(f'failed: {future.exception()}')
    return store


# ── Agencies writing for clients ─────────────────────────────────────────────────────────────────
# Before the batch runner sends employers (ai_batch.py send), it reads each one's ads: one that mostly says, as a recruiter
# does, that it's hiring for a client, and that server/data/middlemen.txt doesn't list, is held back and staged for a
# person to read (the user's ask, 2026-10-02). Listed as an agency, its ads that name their employer are filed under that
# employer and the rest carry the tile's "Staffing agency" badge.
MIDDLEMEN_FILE = SERVER / 'data' / 'middlemen.txt'
MIDDLEMEN_PENDING = SERVER / 'data' / 'middlemen-pending.txt'
KEPT_MARKER = '# ── Read and kept as employers (the check never flags these again) ──'
MIDDLEMEN_PENDING_HEADER = """# Employers whose ads read like a staffing agency's ("on behalf of our client"), found by the batch runner's agency check
# (python/employer_names.py flag_agencies) and held back from sending until a person reads them. Not read by the server.
# One per line: Name | agency   # key: why
#   python3 python/employer_names.py agencies                             list them
#   python3 python/employer_names.py agency KEY [KEY ...]                 list them in middlemen.txt as agencies (or --all)
#   python3 python/employer_names.py employer KEY [KEY ...] --note ""     keep them as employers, for good
"""
AGENCIES_BLOCK = '# Flagged by the agency check (python/employer_names.py flag_agencies), read by a person'
# MiddlemanEmployers.ts's AGENCY_NAME and NOT_AGENCY: the server needs no line for a name with a staffing word.
AGENCY_NAME = re.compile(r'\b(?:staffing|recruitment|recruiting|recruiters?|personnel|interim|intérim|uitzend\w*|zeitarbeit|personaldienst\w*|'
                         r'personalvermittlung|personalservice|headhunt\w*|executive search|bemanning|henkilöstöpalvelu\w*|travail temporaire|'
                         r'temporary services|temp agency|manpower|workforce solutions|talent solutions)\b', re.I)
NOT_AGENCY = re.compile(r'\b(?:navy|army|marine corps|air force|office of personnel management|department|division|county|city of|state of|'
                        r'university|college|school|hospital)\b', re.I)
# A recruiter's phrasing, not a service firm's "our clients" (a bank's, a home-care firm's): hiring for or on behalf of a
# client, or a client who is hiring, in the languages our sources carry. Matching any "our clients" flagged 50 of the top
# 5,000, 3 of them agencies (python/experiments/2026-10-02_top5000_name_check.ipynb).
FOR_A_CLIENT = re.compile(r"\b(?:on behalf of (?:our|a|an|one of our) clients?|our client(?: is| are|, an?| has)? (?:a |an )?(?:looking|seeking|"
                          r"searching|hiring|recruiting|currently)|(?:recruiting|hiring|looking|searching) for (?:our|a|an) (?:client|well[- ]established "
                          r"client)|we are working with (?:a|an|our) (?:client|leading)|pour le compte (?:de l'un )?de (?:ses|nos|son|notre) clients?|"
                          r"(?:recrute|recherche) pour (?:son|notre|l'un de (?:ses|nos)) clients?|notre client(?:,| est| recherche| recrute)|voor (?:een|onze) "
                          r"(?:klant|opdrachtgever)|onze (?:klant|opdrachtgever) (?:is|zoekt)|für unseren kunden (?:suchen|sucht)|unser kunde (?:ist|sucht)|"
                          r"im auftrag unseres kunden|para (?:nuestro|un) cliente|nuestro cliente (?:es|busca)|per (?:un )?(?:nostro|importante) cliente|"
                          r"vår kund (?:söker|är)|för vår kunds räkning|asiakkaamme (?:etsii|on)|na zlecenie (?:naszego )?klienta|para (?:o )?nosso cliente)\b", re.I)
AGENCY_SHARE = 0.2      # of its ads (0.3 until 2026-10-02: an agency writing many ads as if it were the employer slipped under)
AGENCY_ADS = 20         # ads read per employer, drawn at random from all its jobs
AGENCY_MIN_ADS = 3      # fewer can't show a habit


def fold_name(name):
    """foldMiddlemanName (MiddlemanEmployers.ts): how the server matches middlemen.txt's names."""
    text = re.sub('[̀-ͯ]', '', unicodedata.normalize('NFKD', str(name or '')))
    return re.sub(r'[^a-z0-9]+', ' ', text.lower().replace('&', ' and ')).strip()


def middleman_names(path=None):
    """The names middlemen.txt lists, folded."""
    path = path or MIDDLEMEN_FILE
    names = set()
    for raw in (path.read_text().splitlines() if path.exists() else []):
        line = re.sub(r'\s+#.*$', '', raw).strip()
        if line and not line.startswith('#') and '|' in line:
            names.add(fold_name(line.split('|')[0]))
    return names


def read_middlemen_pending(path=None):
    """(staged, kept): the employers waiting to be read, and those read and kept as employers: [{name, key, why, line}]."""
    path = path or MIDDLEMEN_PENDING
    text = path.read_text() if path.exists() else ''
    waiting, _, kept = text.partition(KEPT_MARKER)

    def rows(part):
        out = []
        for line in part.splitlines():
            if line.strip() and not line.startswith('#'):
                body, _, note = line.partition('   # ')
                key, _, why = note.partition(': ')
                out.append({'name': body.split('|')[0].strip(), 'key': key.strip(), 'why': why.strip(), 'line': line})
        return out
    return rows(waiting), rows(kept)


def write_middlemen_pending(staged, kept, path=None):
    (path or MIDDLEMEN_PENDING).write_text(MIDDLEMEN_PENDING_HEADER + '\n' + ''.join(r['line'] + '\n' for r in staged)
                    + '\n' + KEPT_MARKER + '\n' + ''.join(r['line'] + '\n' for r in kept))


def agency_wording(index, key):
    """(the share of an employer's ads written as a recruiter's, the ads read, the first such phrase)."""
    ads = index.samples(key, n=AGENCY_ADS, head=700, tail=200, spread=True)
    hits = [m for m in (FOR_A_CLIENT.search(f"{a['head']} {a['tail']}") for a in ads) if m]
    return (len(hits) / len(ads) if ads else 0.0), len(ads), (hits[0].group(0) if hits else '')


def flag_agencies(employers, index=None, stage=True, path=None, middlemen=None, log=print):
    """employers: {key: name} about to be sent. Those whose ads read like a staffing agency's, that middlemen.txt doesn't
    list, that aren't named like an agency (the server knows those) and that weren't read before are staged for a person
    to read (with stage=False, only reported). Returns their keys, to hold back."""
    staged, kept = read_middlemen_pending(path)
    known = middleman_names(middlemen) | {fold_name(r['name']) for r in staged + kept}
    flags = []
    for key, name in employers.items():
        if fold_name(name) in known or (AGENCY_NAME.search(name) and not NOT_AGENCY.search(name)):
            continue
        index = index or Index()
        share, ads, phrase = agency_wording(index, key)
        if ads >= AGENCY_MIN_ADS and share >= AGENCY_SHARE:
            why = f'{share:.0%} of {ads} ads say it hires for a client ("{phrase}")'
            flags.append({'name': name, 'key': key, 'why': why, 'line': f'{name} | agency   # {key}: {why}'})
    if flags:
        if stage:
            write_middlemen_pending(staged + flags, kept, path)
        log(f"{len(flags)} employer(s) whose ads read like a staffing agency's held back"
            + (' for review (python3 python/employer_names.py agencies)' if stage else '') + ': ' + ', '.join(r['name'] for r in flags[:8]))
    return {r['key'] for r in flags}


def decide_middlemen(keys, agency=True, note='', path=None, middlemen=None, log=print):
    """Lists the staged employers of `keys` (all with keys=None) in middlemen.txt as agencies, or keeps them as employers
    for good (below the pending file's marker, which the check reads). Either way they leave the staged list."""
    staged, kept = read_middlemen_pending(path)
    chosen = [r for r in staged if keys is None or r['key'] in keys]
    if not chosen:
        log('Nothing staged for those keys.')
        return []
    if agency:
        middlemen = middlemen or MIDDLEMEN_FILE
        text = middlemen.read_text() if middlemen.exists() else ''
        if AGENCIES_BLOCK not in text:
            text = text.rstrip('\n') + '\n\n' + AGENCIES_BLOCK + '\n'
        middlemen.write_text(text.rstrip('\n') + '\n' + ''.join(f"{r['name']} | agency   # {note + '; ' if note else ''}{r['why']}\n" for r in chosen))
    else:
        kept = kept + [{**r, 'line': f"{r['name']} | employer   # {r['key']}: {note or 'read by a person'}; the check had found {r['why']}"}
                       for r in chosen]
    write_middlemen_pending([r for r in staged if r not in chosen], kept, path)
    log(f"{'Listed in middlemen.txt as agencies' if agency else 'Kept as employers'}: {len(chosen)}; {len(staged) - len(chosen)} still staged.")
    return chosen


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="Employers the batch runner held back because their ads read like a staffing agency's.")
    parser.add_argument('command', choices=['agencies', 'agency', 'employer'],
                        help='agencies: list them; agency: list them in middlemen.txt as agencies; employer: keep them as employers, for good')
    parser.add_argument('keys', nargs='*')
    parser.add_argument('--all', action='store_true', help='every staged employer')
    parser.add_argument('--note', default='')
    args = parser.parse_args()
    if args.command == 'agencies':
        staged, kept = read_middlemen_pending()
        print(f'{len(staged)} employer(s) held back as possible staffing agencies ({len(kept)} read and kept as employers before):')
        for r in staged:
            print(f"  {r['key']}: {r['name']}   ({r['why']})")
    elif not args.keys and not args.all:
        raise SystemExit('Say which employers (keys), or --all.')
    else:
        decide_middlemen(None if args.all else {k.lower() for k in args.keys}, agency=args.command == 'agency', note=args.note)
