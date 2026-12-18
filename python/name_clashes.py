"""Employer name clashes. Employer AI is keyed by name, so two organisations under one name get one score: "Target" was
Target Corporation's 15,616 Workday jobs and 3 of Target Group's (a UK financial-services firm on Workable), and the AI
researched the wrong one. This finds such names, has a model confirm each, and writes the renames to
server/data/employer-renames.txt (below its marker line; hand-made lines above it stay). The server applies that file to
every job it saves and, when the file changes, to the jobs it has stored (server/src/scraping/core/EmployerRenames.ts).

A name's jobs come from boards: an account on a platform (a Workday tenant, a Workable account, a Greenhouse board) or a
job board; aggregators re-list ads from elsewhere and have none. Two ways a name shows two organisations:
- wording: its boards fall into groups that share none of their own ad sentences (experiments/2026-10-01_name_clash_detection.ipynb);
- websites: a board's website names another organisation than the board whose account name is the name itself, or two
  boards' websites differ (experiments/2026-10-01_name_clash_websites.ipynb). This catches boards whose ads have no
  text, like Target Corporation's Workday ads.
Each candidate is shown to Gemini Flash-Lite (per group: its boards, websites, job titles, places and ad openings); only
high-confidence "different organisation" answers on sources that carry only that organisation become renames, each with
a name from the ads, else `Name (country)` or `Name (city)` from where its jobs are. Answers are cached
(search_first_results/name_clash_judge.jsonl), so only new candidates cost anything (about $0.0001 each).

    python3 python/name_clashes.py                      # find and judge; stage new renames for a person to read
    python3 python/name_clashes.py pending              # the staged renames
    python3 python/name_clashes.py apply KEY [KEY ...]  # write those (or --all) into employer-renames.txt
    python3 python/name_clashes.py reject KEY [KEY ...] --note "why"   # keep those names as they are, for good

Since 2026-10-02 (the user's ask, after 2 of the 24 renames it had written unread that day were wrong) new renames are
staged in server/data/employer-renames-pending.txt, which the server doesn't read, until a person applies or rejects them.
"""
import collections
import concurrent.futures
import gzip
import hashlib
import json
import random
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
INDEX_DB = REPO / 'server/cache/search_index.sqlite'
JOBS_DB = REPO / 'server/cache/scraped_jobs.sqlite'
RENAMES_FILE = REPO / 'server/data/employer-renames.txt'
JUDGE_CACHE = REPO / 'python/search_first_results/name_clash_judge.jsonl'
MARKER = '# ── Detected by python/name_clashes.py (rewritten when it runs) ──'
PENDING_FILE = REPO / 'server/data/employer-renames-pending.txt'
PENDING_HEADER = """# Renames the name-clash check (python/name_clashes.py) proposes, waiting for a person to read them. Not applied: the
# server reads only employer-renames.txt. Rewritten each time the check runs. One per line: Source|Name|New name   # key: why
#   python3 python/name_clashes.py apply KEY [KEY ...]            write them into employer-renames.txt (or --all)
#   python3 python/name_clashes.py reject KEY [KEY ...] --note ""   keep the names as they are, for good
"""
OLD_MARKERS = ['# ── Detected by python/experiments/2026-10-01_name_clash_detection.ipynb (rewritten when it runs) ──']
MODEL = 'gemini-3.5-flash-lite'

PER_BOARD = 12          # ads read per board
GENERIC_NAMES = 3       # a sentence used by this many names' ads is generic ("We are an equal opportunity employer...")
MIN_OWN = 3             # boards with fewer of their own sentences are left out of the wording check
JOIN_COSINE = 0.3       # boards whose ads are this alike (TF-IDF) are one group

# Platforms hosting many employers on one address: the account is the first path segment.
SHARED_HOSTS = {'boards.greenhouse.io', 'job-boards.greenhouse.io', 'jobs.lever.co', 'jobs.eu.lever.co', 'jobs.ashbyhq.com',
                'apply.workable.com', 'jobs.smartrecruiters.com', 'careers.smartrecruiters.com', 'jobs.jobvite.com',
                'app.dover.com', 'jobs.gem.com', 'ats.rippling.com'}
# Platform domains: a board on one has the platform's address, not the employer's website.
VENDOR_DOMAINS = ('myworkdayjobs.com', 'oraclecloud.com', 'icims.com', 'taleo.net', 'brassring.com', 'jobs2web.com',
                  'successfactors.com', 'breezy.hr', 'recruitee.com', 'teamtailor.com', 'personio.de', 'personio.com',
                  'bamboohr.com', 'applytojob.com', 'paylocity.com', 'workable.com', 'greenhouse.io', 'lever.co',
                  'ashbyhq.com', 'adp.com', 'jazz.co', 'careerplug.com', 'applicantpro.com', 'isolvedhire.com',
                  'pinpointhq.com', 'csod.com', 'avature.net', 'eightfold.ai', 'phenompeople.com', 'hcshiring.com',
                  'pageuppeople.com', 'jobvite.com', 'ultipro.com', 'hireology.com', 'symplr.com', 'jooble.org',
                  'adzuna.com', 'eures.europa.eu', 'apec.fr', 'europa.eu', 'google.com', 'linkedin.com')
COUNTRY_TLDS = ('co.uk', 'org.uk', 'ac.uk', 'gov.uk', 'com.au', 'org.au', 'co.nz', 'co.za', 'com.br', 'co.jp', 'co.in', 'com.mx', 'com.sg')
DOMAIN_IN_TEXT = re.compile(r'\b((?:[a-z0-9-]+\.)+(?:com|org|net|co\.uk|org\.uk|io|ai|de|fr|nl|es|it|eu|ca|au|co|edu|gov|us|uk|ch|be|se|dk|no|fi|ie|nz|in|sg))\b', re.I)
TAG = re.compile(r'<[^>]+>')
SPLIT = re.compile(r'(?<=[.!?])\s+|\n+|\s*[•·▪●]\s*')


def log_default(*args):
    print(*args, flush=True)


# ── Boards ───────────────────────────────────────────────────────────────────────────────────────
def source_tiers():
    """The server's source tiers (CrossSourceDedupe.ts): 0 first-party, 2 aggregators, 1 the rest."""
    text = (REPO / 'server/src/scraping/core/CrossSourceDedupe.ts').read_text()
    primary = set(re.findall(r"'([^']+)'", re.search(r'PRIMARY_SOURCES = new Set\(\[(.*?)\]\)', text, re.S).group(1)))
    aggregators = set(re.findall(r"'([^']+)'", re.search(r'AGGREGATOR_SOURCES = new Set\(\[(.*?)\]\)', text, re.S).group(1)))
    return lambda component: 0 if component in primary else 2 if component in aggregators else 1


def registrable(host):
    """example.co.uk / example.com from a host name ('' for none)."""
    host = (host or '').lower().strip('.').removeprefix('www.')
    parts = host.split('.')
    if len(parts) < 2:
        return ''
    keep = 3 if '.'.join(parts[-2:]) in COUNTRY_TLDS else 2
    return '.'.join(parts[-keep:])


def label(domain):
    """The organisation part of a domain: targetgroup.com -> targetgroup."""
    return (domain or '').split('.')[0]


def name_label(name):
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())


class Boards:
    def __init__(self, index, log=log_default):
        self.tier = source_tiers()
        self.components = dict(index.execute('SELECT id, name FROM components'))
        self.log = log

    def board_of(self, component, url):
        if self.tier(component) == 2:
            return None
        host = urlparse(url or '').hostname or ''
        if host in SHARED_HOSTS:
            first = (urlparse(url).path.strip('/').split('/') or [''])[0]
            return f'{component}:{first}' if first and first not in ('j', 'view', 'jobs', 'api') else f'{component}:?'
        if self.tier(component) == 0 and host and not host.startswith('jobs.workable.com'):
            return f'{component}:{host}'
        return component if not host.startswith('jobs.workable.com') else f'{component}:?'

    def identity(self, board):
        """What the board's own address calls the employer: a Workday tenant, a platform account, a custom host's domain."""
        _, _, rest = board.partition(':')
        if not rest or rest == '?':
            return ''
        if rest.endswith('myworkdayjobs.com'):
            return name_label(rest.split('.')[0])
        if '.' not in rest:
            return name_label(rest)            # a shared host's account slug
        domain = registrable(rest)
        return '' if domain.endswith(VENDOR_DOMAINS) else name_label(label(domain))

    def own_website(self, board):
        _, _, rest = board.partition(':')
        domain = registrable(rest) if '.' in rest else ''
        return '' if not domain or domain.endswith(VENDOR_DOMAINS) else domain

    def scan(self, index):
        """{name key: Counter(board -> jobs)} over the whole index (aggregator jobs left out)."""
        names = collections.defaultdict(collections.Counter)
        after = 0
        while True:
            rows = index.execute('SELECT rid, component_id, employer_key, url FROM jobs WHERE rid > ? AND dup = 0 ORDER BY rid LIMIT 200000',
                                 (after,)).fetchall()
            if not rows:
                break
            after = rows[-1][0]
            for _, component_id, key, url in rows:
                if key and key != 'employer not named':
                    board = self.board_of(self.components[component_id], url)
                    if board is not None:
                        names[key][board] += 1
        return names


def sentence_hashes(text):
    text = TAG.sub(' ', text or '').replace('&nbsp;', ' ').replace('&amp;', '&')
    out = set()
    for s in SPLIT.split(text):
        s = re.sub(r'\s+', ' ', s).strip().lower()
        if len(s.split()) >= 8:
            out.add(hashlib.md5(s.encode()).hexdigest()[:16])
    return out


def read_boards(index, jobs_db, boards, keys, seed=7):
    """Per (name, board): up to PER_BOARD ads, their sentence hashes, sample titles and places (country buckets)."""
    jobs_of = ('SELECT c.name, j.job_key, j.url, j.title, b.name FROM jobs j JOIN components c ON c.id = j.component_id '
               'LEFT JOIN buckets b ON b.id = j.bucket_id WHERE j.employer_key = ? AND j.dup = 0')
    payload_of = 'SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?'
    rng = random.Random(seed)
    info = {}
    for key in keys:
        by_board = collections.defaultdict(list)
        for component, job_key, url, title, country in index.execute(jobs_of, (key,)):
            board = boards.board_of(component, url)
            if board is not None:
                by_board[board].append((component, job_key, title, country))
        for board, items in by_board.items():
            texts, sites = [], set()
            for component, job_key, _, _ in rng.sample(items, min(PER_BOARD, len(items))):
                row = jobs_db.execute(payload_of, (component, job_key)).fetchone()
                if row:
                    job = json.loads(row[0])
                    texts.append(job.get('description') or '')
                    for meta in job.get('meta') or []:
                        if isinstance(meta, list) and len(meta) == 2 and meta[0] == 'company_website':
                            sites.add(registrable(meta[1]))
            info[(key, board)] = {
                'texts': texts, 'sentences': [sentence_hashes(t) for t in texts], 'sites': sites,
                'titles': collections.Counter(t for _, _, t, _ in items), 'countries': collections.Counter(c for _, _, _, c in items if c),
            }
    return info


# ── Candidates ───────────────────────────────────────────────────────────────────────────────────
def wording_candidates(multi, info):
    """Names whose boards (with enough wording of their own) fall into 2+ groups sharing none of it."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    users = collections.defaultdict(set)
    for (key, _), board in info.items():
        for s in set().union(*board['sentences']) if board['sentences'] else ():
            users[s].add(key)
    generic = {s for s, keys in users.items() if len(keys) >= GENERIC_NAMES}
    own = {kb: (set().union(*b['sentences']) - generic) if b['sentences'] else set() for kb, b in info.items()}
    keys_boards = list(info)
    vec = TfidfVectorizer(min_df=2, max_df=0.5, stop_words='english', sublinear_tf=True).fit([TAG.sub(' ', ' '.join(info[kb]['texts'])) for kb in keys_boards])
    out = []
    for key, boards in multi.items():
        present = [b for b in boards if (key, b) in info and len(own[(key, b)]) >= MIN_OWN]
        if len(present) < 2:
            continue
        M = vec.transform([TAG.sub(' ', ' '.join(info[(key, b)]['texts'])) for b in present])
        sim = cosine_similarity(M)
        parent = list(range(len(present)))
        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i in range(len(present)):
            for j in range(i + 1, len(present)):
                if own[(key, present[i])] & own[(key, present[j])] or sim[i, j] >= JOIN_COSINE:
                    parent[find(i)] = find(j)
        groups = collections.defaultdict(list)
        for i, b in enumerate(present):
            groups[find(i)].append(b)
        if len(groups) >= 2:
            out.append({'key': key, 'via': 'wording', 'groups': sorted(groups.values(), key=lambda g: -sum(boards[b] for b in g))})
    return out


def workable_websites(jobs_db, log=log_default):
    """Workable's job search gives each company's website: {company name key: {domains}}, from the scraper's cached pages."""
    out = collections.defaultdict(set)
    rows = jobs_db.execute("SELECT body_text, body_gzip FROM scraper_http_cache WHERE url LIKE 'https://jobs.workable.com/api/v1/jobs%' AND status = 200")
    pages = 0
    for text, gz in rows:
        try:
            page = json.loads(text or gzip.decompress(gz).decode())
        except (ValueError, OSError, TypeError):
            continue
        pages += 1
        for job in page.get('jobs') or []:
            company = job.get('company') or {}
            domain = registrable(urlparse(str(company.get('website') or '')).hostname or '')
            if company.get('title') and domain and not domain.endswith(VENDOR_DOMAINS):
                out[str(company['title']).strip().lower()].add(domain)
    log(f'Workable job search: websites of {len(out):,} companies from {pages:,} cached pages')
    return out


def website_candidates(names, info, boards, workable):
    """Names where a board's website names another organisation: its domain differs from the name while another board's
    own address is the name (Target: targetgroup.com against Workday's 'target' tenant), or two boards' websites differ.
    Groups: boards by website (boards without one join the name's own group)."""
    out = []
    for key, counts in names.items():
        if len(counts) < 2:
            continue
        nl = name_label(key)
        sites = {}
        for board in counts:
            found = set(info.get((key, board), {}).get('sites', set()))
            if board.split(':')[0] in ('Workable', 'WorkableSearch'):
                found |= workable.get(key, set())
            own = boards.own_website(board)
            if own:
                found.add(own)
            sites[board] = {label(d) for d in found if d}
        named = {b for b in counts if boards.identity(b) == nl or nl in sites[b]}
        other_sites = {b: s for b, s in sites.items() if s and nl not in s}
        distinct = {frozenset(s) for s in sites.values() if s}
        if not other_sites or (not named and len(distinct) < 2):
            continue
        groups = collections.defaultdict(list)
        for board in counts:
            s = sites[board]
            groups['name' if board in named or not s else min(s)].append(board)
        if len(groups) >= 2:
            out.append({'key': key, 'via': 'websites', 'sites': {b: sorted(s) for b, s in sites.items() if s},
                        'groups': sorted(groups.values(), key=lambda g: -sum(counts[b] for b in g))})
    return out


# ── The model's check ────────────────────────────────────────────────────────────────────────────
JUDGE_SCHEMA = {'type': 'OBJECT', 'properties': {'groups': {'type': 'ARRAY', 'items': {'type': 'OBJECT', 'properties': {
    'group': {'type': 'INTEGER'}, 'same_organisation_as_group_1': {'type': 'BOOLEAN'},
    'confidence': {'type': 'STRING', 'enum': ['high', 'medium', 'low']}, 'distinct_name': {'type': 'STRING'}},
    'required': ['group', 'same_organisation_as_group_1', 'confidence', 'distinct_name']}}}, 'required': ['groups']}


def parts_text(candidate, counts):
    return ' | '.join(', '.join(f'{b} ({counts[b]})' for b in group) for group in candidate['groups'])


def parts_key(candidate_or_text):
    """The candidate's groups of boards without job counts (counts change between runs; the judgement doesn't)."""
    if isinstance(candidate_or_text, str):
        return re.sub(r' \(\d+\)', '', candidate_or_text)
    return ' | '.join(', '.join(group) for group in candidate_or_text['groups'])


def describe(candidate, counts, info):
    lines = [f'Employer name in our job index: "{candidate["key"]}". Its jobs come from these groups of sources:']
    for i, group in enumerate(candidate['groups'], 1):
        texts = [TAG.sub(' ', t) for b in group for t in info.get((candidate['key'], b), {}).get('texts', []) if t][:2]
        sites = sorted({s for b in group for s in candidate.get('sites', {}).get(b, [])} |
                       {d.lower() for t in texts for d in DOMAIN_IN_TEXT.findall(t)})[:5]
        titles = collections.Counter()
        countries = collections.Counter()
        for b in group:
            titles.update(info.get((candidate['key'], b), {}).get('titles', {}))
            countries.update(info.get((candidate['key'], b), {}).get('countries', {}))
        lines.append(f'\nGroup {i}: {", ".join(f"{b} ({counts[b]} jobs)" for b in group)}'
                     + (f'; websites: {", ".join(sites)}' if sites else ''))
        lines.append('  Job titles: ' + '; '.join(t for t, _ in titles.most_common(6)))
        if countries:
            lines.append('  Countries: ' + ', '.join(c for c, _ in countries.most_common(4)))
        for t in texts:
            lines.append('  Ad: ' + re.sub(r'\s+', ' ', t)[:400])
    lines.append('\nFor each group after group 1: is it the same organisation as group 1 (the same company, or its own brand, '
                 'subsidiary, franchise or recruitment arm)? Say different only when the evidence shows a different organisation '
                 '(a different business, website or country). distinct_name: a name that tells this group\'s organisation apart, '
                 'from its ads or website (its fuller name, e.g. "Target Group"), else the employer name with its website in brackets '
                 '("Canopy (canopy.fr)"), else with its city or country ("BSI (Germany)"); empty when it is the same organisation.')
    return '\n'.join(lines)


def gemini_client():
    from google import genai
    env = (REPO / 'server/.env').read_text()
    key = re.search(r'^\s*GEMINI_API_KEY\s*=\s*["\']?([^"\'\n]+)', env, re.M).group(1).strip()
    return genai.Client(api_key=key)


def judge(candidates, names, info, client=None, log=log_default):
    """{(key, parts_key): answer row} for every candidate, asking the model only about ones not in the cache."""
    from google.genai import types
    cached = {}
    if JUDGE_CACHE.exists():
        for line in JUDGE_CACHE.read_text().splitlines():
            row = json.loads(line)
            cached[(row['key'], parts_key(row['parts']))] = row
    todo = [c for c in candidates if (c['key'], parts_key(c)) not in cached]
    new_rows = []
    if todo:
        client = client or gemini_client()
        def ask(candidate):
            response = client.models.generate_content(model=MODEL, contents=describe(candidate, names[candidate['key']], info),
                config=types.GenerateContentConfig(response_mime_type='application/json', response_schema=JUDGE_SCHEMA, temperature=0))
            return {'key': candidate['key'], 'parts': parts_text(candidate, names[candidate['key']]), 'via': candidate['via'],
                    'answer': json.loads(response.text),
                    'tokens': [response.usage_metadata.prompt_token_count, response.usage_metadata.candidates_token_count]}
        with concurrent.futures.ThreadPoolExecutor(8) as pool, JUDGE_CACHE.open('a') as out:
            for row in pool.map(ask, todo):
                cached[(row['key'], parts_key(row['parts']))] = row
                new_rows.append(row)
                out.write(json.dumps(row) + '\n')
    spent = sum(r['tokens'][0] * 0.1e-6 + r['tokens'][1] * 0.4e-6 for r in new_rows)
    log(f'Judged {len(candidates)} candidate(s): {len(todo)} asked now, about ${spent:.3f}')
    wanted = {(c['key'], parts_key(c)) for c in candidates}
    return {k: v for k, v in cached.items() if k in wanted}


# ── Names ────────────────────────────────────────────────────────────────────────────────────────
SOURCE_WORDS = re.compile(r'(eures|workable|greenhouse|lever|ashby|teamtailor|recruitee|remoteok|indeed|jooble|adzuna|linkedin|'
                          r'paylocity|icims|workday|oracle|personio|breezy|careerplug|chilebne)', re.I)
TITLE_WORDS = re.compile(r'\b(engineer|manager|administrator|maintainer|developer|technician|assistant|director|specialist|analyst|'
                         r'nurse|driver|employer|recruit\w*|position|vacanc\w*|job|role|candidate|operator|consultant|coordinator|teacher)\b', re.I)


def tokens(text):
    return {t for t in re.findall(r'[a-z0-9]+', text.lower()) if len(t) >= 3}


def usable(old, name):
    # A bracket that says nothing ("du (?)", 2026-10-02) isn't a name.
    return (bool(name) and name.lower() != old.lower() and len(name) <= 60 and not SOURCE_WORDS.search(name) and not TITLE_WORDS.search(name)
            and not re.search(r'\([^()\w]*\)|\((?:unknown|n/?a|none)\)', name, re.I))


def tidy(name):
    """A website in a name's closing bracket as it's written: "(Www.Haegercarlsson.Com)" -> "(haegercarlsson.com)"."""
    def fix(match):
        words = re.sub(r'^www\.', '', match.group(1).strip(), flags=re.I)
        return f'({words.lower()})' if re.fullmatch(r'[\w.-]+\.[a-z]{2,}', words, re.I) else match.group(0)
    return re.sub(r'\(([^()]+)\)\s*$', fix, name)


def model_name(old, proposed):
    """The model's name for the group when it's a usable name; `Old (detail)` from its bracket otherwise; else None."""
    proposed = re.sub(r'\s+', ' ', proposed or '').strip()
    if proposed.lower().startswith(old.lower()):
        proposed = old + proposed[len(old):]
    proposed = tidy(proposed)
    if usable(old, proposed) and (tokens(old) & tokens(proposed) or proposed.lower().startswith(old.lower() + ' (')):
        return proposed
    detail = re.search(r'\(([^()]+)\)\s*$', proposed)
    if detail:
        words = detail.group(1).strip()
        words = words.title() if words.islower() and '.' not in words else words          # "(france)" -> "(France)"
        if words.lower() not in ('unknown', 'remote') and usable(old, f'{old} ({words})'):
            return f'{old} ({words})'
    return None


def place_name(old, group, main, key, info):
    """`Old (Country)` when the group's jobs are mostly in a country the main group's aren't; else None."""
    def top(boards):
        countries = collections.Counter()
        for b in boards:
            countries.update(info.get((key, b), {}).get('countries', {}))
        for vague in ('remote', 'unknown', 'worldwide', 'europe'):
            countries.pop(vague, None)
        return countries.most_common(1)[0][0] if countries else ''
    mine, theirs = top(group), top(main)
    if mine and mine != theirs:
        name = f'{old} ({mine.title()})'
        return name if usable(old, name) else None
    return None


# Names a person read and found to be one organisation, whatever the wording says: an employer whose jobs several
# recruiters post ("Mediplast": Rekryteringsspecialisten on Teamtailor, Hæger & Carlsson on Recruitee; 2026-10-02).
ONE_ORGANISATION = {'mediplast'}


def renames(candidates, answers, names, info, display):
    """The rename lines: [{source, name, new_name, key, why}] and a count of what was left out, by reason."""
    rules, left_out = [], collections.Counter()
    for candidate in candidates:
        row = answers.get((candidate['key'], parts_key(candidate)))
        if not row:
            continue
        if candidate['key'] in ONE_ORGANISATION:
            left_out['one organisation (read by a person)'] += 1
            continue
        groups = candidate['groups']
        for g in row['answer'].get('groups', []):
            i = g.get('group', 0)
            if not (2 <= i <= len(groups)) or g.get('same_organisation_as_group_1') or g.get('confidence') != 'high':
                continue
            mine = {b.split(':')[0] for b in groups[i - 1]}
            others = {b.split(':')[0] for j, grp in enumerate(groups, 1) if j != i for b in grp}
            if mine & others:
                left_out['its source also carries the other organisation'] += 1
                continue
            old = display.get(candidate['key'], candidate['key'])
            new = model_name(old, g.get('distinct_name')) or place_name(old, groups[i - 1], groups[0], candidate['key'], info)
            if not new:
                left_out['no usable name'] += 1
                continue
            for component in sorted(mine):
                rules.append({'source': component, 'name': old, 'new_name': new, 'key': candidate['key'], 'via': candidate['via'],
                              'why': f'not the {groups[0][0]} one ({candidate["via"]})'})
    seen, unique = set(), []
    for rule in rules:
        if (rule['source'], rule['key']) not in seen:
            seen.add((rule['source'], rule['key']))
            unique.append(rule)
    return unique, left_out


def sections(text):
    """(hand-made lines, detected lines): the file split at its marker."""
    for marker in [MARKER, *OLD_MARKERS]:
        if marker in text:
            return tuple(text.split(marker, 1))
    return text, ''


def rename_fields(line):
    """A rename line's fields, split at a bare '|' (a name may hold a spaced one), as the server reads it."""
    return [part.strip() for part in re.split(r'(?<!\s)\||(?<=\s)\|(?![\s|])', line)]


def entries(section):
    """{(source, lower-case name): (new name, the line)} for a section's rename lines."""
    out = {}
    for line in section.splitlines():
        bare = re.sub(r'\s+#.*$', '', line).strip()
        parts = rename_fields(bare)
        if len(parts) >= 3 and not bare.startswith('#'):
            out[(parts[0], parts[1].lower())] = (parts[2], line.strip())
    return out


def new_rules(rules, path=RENAMES_FILE):
    """The rules that would add or change a detected line: never one a hand-made line already decides."""
    hand, previous = sections(path.read_text() if path.exists() else '')
    taken, lines = entries(hand), entries(previous)
    return [r for r in rules if (r['source'], r['name'].lower()) not in taken
            and lines.get((r['source'], r['name'].lower()), (None,))[0] != r['new_name']]


def write_renames(rules, path=RENAMES_FILE):
    """Adds the rules to the detected section, keeping the lines it already has: once applied, a clash no longer shows in
    the data (the other organisation's jobs carry their new name), so a rename is never regenerated, only kept. Hand-made
    lines above the marker stay, and a detected line never repeats a hand-made source and name. Returns the name keys
    whose renames were added or changed."""
    hand, previous = sections(path.read_text() if path.exists() else '')
    taken = entries(hand)
    lines = {k: v for k, v in entries(previous).items() if k not in taken}
    changed = set()
    for r in rules:
        k = (r['source'], r['name'].lower())
        if k in taken:
            continue
        if lines.get(k, (None,))[0] != r['new_name']:
            changed.add(r['key'])
            lines[k] = (r['new_name'], f"{r['source']}|{r['name']}|{r['new_name']}   # {r['why']}")
    body = '\n'.join(line for _, (_, line) in sorted(lines.items(), key=lambda kv: (kv[0][1], kv[0][0])))
    path.write_text(hand.rstrip() + '\n\n' + MARKER + '\n' + body + '\n')
    return changed


def stage_renames(rules, path=RENAMES_FILE, pending=PENDING_FILE):
    """Stages the rules that would add or change a line, for a person to read (the pending file, rewritten). Returns the
    name keys with a staged rename: their queued AI requests wait until it's applied or rejected."""
    staged = new_rules(rules, path)
    pending.write_text(PENDING_HEADER + '\n' + ''.join(f"{r['source']}|{r['name']}|{r['new_name']}   # {r['key']}: {r['why']}\n" for r in staged))
    return {r['key'] for r in staged}


def read_pending(pending=PENDING_FILE):
    """The staged renames: [{source, name, new_name, key, why, line}]."""
    out = []
    for line in (pending.read_text().splitlines() if pending.exists() else []):
        if not line.strip() or line.startswith('#'):
            continue
        body, _, note = line.partition('   # ')
        source, name, new_name = rename_fields(body)[:3]
        key, _, why = note.partition(': ')
        out.append({'source': source, 'name': name, 'new_name': new_name, 'key': key.strip(), 'why': why.strip(), 'line': line})
    return out


def decide(keys, apply=True, note='', path=RENAMES_FILE, pending=PENDING_FILE, log=print):
    """Applies the staged renames of `keys` (all with keys=None) to the detected section, or, rejecting them, keeps their
    names as they are for good: a hand-made line renaming the name to itself, which the server skips but the check
    respects. Either way they leave the pending file."""
    staged = read_pending(pending)
    chosen = [r for r in staged if keys is None or r['key'] in keys]
    if not chosen:
        log('Nothing staged for those keys.')
        return []
    if apply:
        write_renames(chosen, path)
    else:
        hand, previous = sections(path.read_text())
        kept = ''.join(f"{r['source']}|{r['name']}|{r['name']}   # kept as it is ({note or 'read by a person'}); the clash check proposed \"{r['new_name']}\"\n"
                       for r in chosen)
        path.write_text(hand.rstrip() + '\n' + kept + '\n' + MARKER + previous)
    left = [r for r in staged if r not in chosen]
    pending.write_text(PENDING_HEADER + '\n' + ''.join(r['line'] + '\n' for r in left))
    log(f"{'Applied' if apply else 'Kept as they are'}: {len(chosen)} rename line(s) for {len({r['key'] for r in chosen})} name(s); {len(left)} still staged.")
    return chosen


# ── All of it ────────────────────────────────────────────────────────────────────────────────────
def update(log=log_default, client=None, write=True):
    """Finds clashes, judges new candidates and writes the renames. Returns a dict with the parts (for the notebooks) and
    'changed': the name keys whose renames were added or changed (their queued AI requests are wrong until re-queued)."""
    index = sqlite3.connect(f'file:{INDEX_DB}?mode=ro', uri=True, timeout=60)
    jobs_db = sqlite3.connect(f'file:{JOBS_DB}?mode=ro', uri=True, timeout=60)
    boards = Boards(index, log)
    names = boards.scan(index)
    multi = {k: b for k, b in names.items() if len(b) >= 2}
    log(f'{len(names):,} names; {len(multi):,} with jobs on 2+ boards')
    info = read_boards(index, jobs_db, boards, multi)
    workable = workable_websites(jobs_db, log)
    candidates = wording_candidates(multi, info) + website_candidates(multi, info, boards, workable)
    by_key = {}
    for c in candidates:              # one candidate per name: the wording one when both find it
        by_key.setdefault(c['key'], c)
    candidates = list(by_key.values())
    log(f"{len(candidates)} candidate(s): {sum(c['via'] == 'wording' for c in candidates)} by wording, "
        f"{sum(c['via'] == 'websites' for c in candidates)} by websites")
    answers = judge(candidates, names, info, client, log)
    display = dict(index.execute('SELECT employer_key, name FROM employers'))
    rules, left_out = renames(candidates, answers, names, info, display)
    changed = stage_renames(rules) if write else set()
    log(f'{len(rules)} rename line(s) for {len({r["key"] for r in rules})} name(s); left out: {dict(left_out)}; '
        f'{len(changed)} name(s) with a new or changed rename staged for review: python3 python/name_clashes.py pending')
    return {'names': names, 'info': info, 'candidates': candidates, 'answers': answers, 'rules': rules, 'left_out': left_out,
            'changed': changed, 'boards': boards, 'workable': workable}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('command', nargs='?', default='update', choices=['update', 'pending', 'apply', 'reject'])
    parser.add_argument('keys', nargs='*')
    parser.add_argument('--all', action='store_true', help='apply or reject every staged rename')
    parser.add_argument('--note', default='')
    args = parser.parse_args()
    if args.command == 'update':
        update()
    elif args.command == 'pending':
        staged = read_pending()
        print(f'{len(staged)} staged rename(s) in {PENDING_FILE}:')
        for r in staged:
            print(f"  {r['key']}: {r['source']}|{r['name']} -> {r['new_name']}   ({r['why']})")
    else:
        if not args.keys and not args.all:
            raise SystemExit('Say which names (keys), or --all.')
        decide(None if args.all else {k.lower() for k in args.keys}, apply=args.command == 'apply', note=args.note)
