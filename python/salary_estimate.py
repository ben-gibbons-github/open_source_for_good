"""Per-job salary estimates from public wage data: no model training and no AI call per job.

1. The job title -> an occupation (SOC code), matched against O*NET's job titles and reported titles
   (O*NET 31.0 Database by the U.S. Department of Labor, Employment and Training Administration (USDOL/ETA),
   used under the CC BY 4.0 license): exact after normalising, else the closest title by character n-grams.
2. The occupation in the job's state -> wage percentiles from the BLS Occupational Employment and Wage Statistics
   (OEWS, May 2025; public domain). The national figures are used when the state has none or the job has no state.
3. The job's seniority (the `seniority` meta the server stores, else words in the title) picks the percentile:
   intern 10th, entry 25th, mid the median, senior 75th, lead/principal/director 90th.

Downloads are cached in python/data/wages/, fetched with our honest crawler user agent after a robots.txt check.
US only for now (other countries publish similar data: ONS ASHE, Canada's Job Bank wages, ABS).
"""
import csv
import io
import re
import urllib.request
import urllib.robotparser
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

# The version of the pay estimates: bump it whenever how they're made changes (here, the wage or title data, or the
# server's serving rules in server/src/salary/SalaryEstimates.ts), then re-run python/export_salary_data.py. The
# server stamps it on every estimate, so each estimate says which method made it.
#   1 (2026-09-30): O*NET titles -> BLS OEWS May 2025 by state, seniority percentiles, the management rule, the
#     employer's own pay level; typical gap to posted pay 22% (python/experiments/2026-09-30_salary_estimates.ipynb).
VERSION = '2'   # 2: US titles' shorthand, place-and-store tails, shift leads (experiments/2026-10-06_us_salary_titles.ipynb)

DATA_DIR = Path(__file__).resolve().parent / 'data' / 'wages'
SOURCES = {
    'oews_national': 'https://www.bls.gov/oes/special-requests/oesm25nat.zip',
    'oews_state': 'https://www.bls.gov/oes/special-requests/oesm25st.zip',
    'onet_job_titles': 'https://www.onetcenter.org/dl_files/database/db_31_0_csv/job_titles.csv',
    'onet_reported_titles': 'https://www.onetcenter.org/dl_files/database/db_31_0_csv/sample_of_reported_titles.csv',
    'onet_occupations': 'https://www.onetcenter.org/dl_files/database/db_31_0_csv/occupation_data.csv',
}
CREDITS = ('Wage data: U.S. Bureau of Labor Statistics, Occupational Employment and Wage Statistics (May 2025). '
           'Occupation titles: O*NET 31.0 Database by the U.S. Department of Labor, Employment and Training Administration '
           '(USDOL/ETA), used under the CC BY 4.0 license.')
CRAWLER_NAME = 'JobSearchForGoodBot'


def user_agent():
    import public_records
    return public_records.USER_AGENT


def download(name, log=print):
    """A source file, downloaded once (robots.txt checked first) and kept in DATA_DIR."""
    url = SOURCES[name]
    path = DATA_DIR / url.rsplit('/', 1)[1]
    if path.exists():
        return path
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = re.match(r'https://[^/]+', url).group(0)
    robots = urllib.robotparser.RobotFileParser()
    request = urllib.request.Request(f'{root}/robots.txt', headers={'User-Agent': user_agent()})
    robots.parse(urllib.request.urlopen(request, timeout=30).read().decode('utf-8', 'replace').splitlines())
    if not robots.can_fetch(CRAWLER_NAME, url):
        raise PermissionError(f'robots.txt disallows {url}')
    request = urllib.request.Request(url, headers={'User-Agent': user_agent()})
    path.write_bytes(urllib.request.urlopen(request, timeout=120).read())
    log(f'Downloaded {url} ({path.stat().st_size / 1e6:.1f} MB)')
    return path


# ── Wages ────────────────────────────────────────────────────────────────────────────────────────
PERCENTILES = ('PCT10', 'PCT25', 'MEDIAN', 'PCT75', 'PCT90')
TOP_CODED = {'A': 239200.0, 'H': 115.0}  # '#' in OEWS: at least this much (May 2025 top code)


def _number(value, kind):
    if isinstance(value, (int, float)) and not pd.isna(value):
        return float(value)
    text = str(value).strip().replace(',', '')
    if text == '#':
        return TOP_CODED[kind]
    try:
        return float(text)
    except ValueError:
        return np.nan


def load_oews(name):
    """Detailed occupations from an OEWS zip: area, SOC code, employment and hourly/annual percentiles."""
    with zipfile.ZipFile(download(name)) as z:
        member = next(m for m in z.namelist() if m.endswith('.xlsx'))
        df = pd.read_excel(z.open(member), dtype=str)
    df.columns = [c.upper() for c in df.columns]
    df = df[df['O_GROUP'].str.lower() == 'detailed']
    out = pd.DataFrame({'area': df['AREA_TITLE'], 'state': df.get('PRIM_STATE', pd.Series('US', index=df.index)),
                        'soc': df['OCC_CODE'], 'occupation': df['OCC_TITLE'], 'employment': df['TOT_EMP'].map(lambda v: _number(v, 'A'))})
    for kind in ('H', 'A'):
        for pct in PERCENTILES:
            out[f'{kind}_{pct}'] = df[f'{kind}_{pct}'].map(lambda v, k=kind: _number(v, k))
    return out.reset_index(drop=True)


class Wages:
    """OEWS percentiles by (state, SOC) with national fallback."""

    def __init__(self):
        national = load_oews('oews_national')
        state = load_oews('oews_state')
        self.national = {row.soc: row for row in national.itertuples()}
        self.state = {(row.state, row.soc): row for row in state.itertuples()}
        self.occupations = {row.soc: row.occupation for row in national.itertuples()}

    def lookup(self, soc, state=None):
        """(row, area level): the state's row when it has percentiles, else the national one."""
        row = self.state.get((state, soc)) if state else None
        if row is not None and not np.isnan(row.A_MEDIAN if not np.isnan(row.A_MEDIAN) else row.H_MEDIAN):
            return row, 'state'
        row = self.national.get(soc)
        return (row, 'national') if row is not None else (None, None)


# ── Titles ───────────────────────────────────────────────────────────────────────────────────────
# Words that say how senior a job is, not what it is ("associate", "chief" and "head" stay: Sales Associate, Fire Chief).
SENIORITY_WORDS = r'senior|sr|junior|jr|lead|principal|staff|entry[\s-]*level|entry|trainee|apprentice|intern|internship|mid[\s-]*level'
NOISE = [
    r'\([^)]*\)', r'\[[^\]]*\]', r'\$[\d,.]+[kK]?(\s*-\s*\$?[\d,.]+[kK]?)?(\s*/\s*\w+)?',
    r'\b(up to|sign[\s-]*on bonus|bonus|remote|hybrid|on[\s-]*site|onsite|full[\s-]*time|part[\s-]*time|per diem|prn|travel|temporary|temp|contract|seasonal|'
    r'days?|nights?|evenings?|weekends?|overnight|shifts?|1st|2nd|3rd|first|second|third|fte|w2|1099|hiring immediately|urgently hiring|now hiring|new grad)\b',
    r'\b(i{1,3}|iv|v)\s*$', r'\b[1-4]\s*$', r'\blevel\s*\d\b',
]
SPLITTERS = re.compile(r'\s+[-–—|/]\s+|,\s+|:\s+')


# US titles' shorthand (2026-10-06, experiments/2026-10-06_us_salary_titles.ipynb): retailers' "ASST STORE MGR", "SUPV", "COORD".
# Only words that mean one thing in a job title ("admin" and "tech" stay: O*NET lists them as they are).
ABBREVIATIONS = {'asst': 'assistant', 'assoc': 'associate', 'mgr': 'manager', 'mngr': 'manager', 'mgmt': 'management',
                 'supv': 'supervisor', 'supvr': 'supervisor', 'coord': 'coordinator', 'rep': 'representative',
                 'reps': 'representatives', 'spec': 'specialist', 'svc': 'service', 'svcs': 'services', 'cust': 'customer',
                 'engr': 'engineer', 'ft': '', 'pt': ''}
# Where and which store a retailer's title adds after the job: "ASST STORE MGR in OAK RIDGE TN S04363", "LEAD SALES
# ASSOCIATE-FT in MC CONNELLSBURG PA S00620": " in "/" at " and what follows, when it ends in a state's code or a store number.
PLACE_TAIL = re.compile(r'\s+(?:[Ii][Nn]|[Aa][Tt])\s+[A-Za-z][\w .\'&-]*?\s(?:[A-Z]{2}|#?[A-Z]?\d{3,})\s*$')
STORE_CODE = re.compile(r'(?<![\w$])#?[A-Z]?\d{4,}\b')
US_TITLE_CLEANING = True   # the switches the notebook compares with
SUPERVISOR_RULE = True


def clean_us_title(title):
    """A title without its place-and-store tail and store codes, its shorthand spelled out (US_TITLE_CLEANING)."""
    text = str(title or '')
    if not US_TITLE_CLEANING:
        return text
    text = STORE_CODE.sub(' ', PLACE_TAIL.sub('', text))
    return re.sub(r'[A-Za-z]+', lambda m: ABBREVIATIONS.get(m.group(0).lower(), m.group(0)), text)


def normalize_title(title, strip_seniority=True):
    """A title (or one part of it) reduced to its occupation words: lowercase, no brackets, pay, shift or schedule
    words, and no seniority words."""
    text = str(title or '').lower().replace('&', ' and ')
    text = re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', text).strip()
    # A shift lead runs a shift: one word, so neither the schedule word nor the seniority word takes it away (US_TITLE_CLEANING).
    if US_TITLE_CLEANING:
        text = re.sub(r'\bshift\s+(?:lead|leader|supervisor)s?\b', 'shiftlead', text)
    for pattern in NOISE:
        text = re.sub(pattern, ' ', text)
    if strip_seniority:
        text = re.sub(rf'\b({SENIORITY_WORDS})\b\.?', ' ', text)
    text = re.sub(r'[^a-z0-9+ ]', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return re.sub(r'\s+(i{1,3}|iv|[1-4])$', '', text)


def title_candidates(title):
    """The ways a job title might name its occupation: the whole title, then each part between dashes, slashes,
    commas or colons (postings put places, shifts and teams there: "Abilene - Live-In Caregiver")."""
    text = re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', clean_us_title(title))
    parts = [normalize_title(p) for p in SPLITTERS.split(text) if p.strip()]
    out = []
    for candidate in [normalize_title(text)] + parts[:4]:
        if candidate and candidate not in out:
            out.append(candidate)
    return out


# Titles the similarity match sends to the wrong occupation, named outright (2026-10-05: school districts' paraprofessional
# ads matched Special Education Teachers, so Anchorage School District's pay measured 42% below market; "Certified
# Teaching Assistant" matched Nursing Assistants). Opt-in (`known_titles`): the pay measure (python/pay_level.py) uses them;
# the server's port of the matcher (SalaryEstimator.ts, checked by its parity fixture) doesn't have them yet.
AIDE = r'(?:para(?:professional|[ -]?educator)?|paraeducator|aide|assistant)'
SPECIAL_ED = r'(?:special (?:education|ed|needs)|sped)'
# OEWS publishes teaching assistants as one occupation, 25-9045 (25-9042 and 25-9043 have no wages of their own).
KNOWN_TITLES = [
    (re.compile(r'\bgraduate (?:teaching )?assistant', re.I), '25-9044'),
    (re.compile(rf'\b{AIDE}\b.*\b{SPECIAL_ED}\b|\b{SPECIAL_ED}\b.*\b{AIDE}\b', re.I), '25-9045'),
    (re.compile(r"\bpara[ -]?professional|\bpara[ -]?educator|\bparaeducator|\binstructional (?:assistant|aide)|\bteacher'?s? (?:aide|assistant)|"
                r'\bteaching assistant|\bclassroom (?:aide|assistant)|\beducational assistant|\beducation assistant\b|\bpara\b', re.I), '25-9045'),
]


class TitleMatcher:
    """Job title -> SOC code via O*NET titles: exact match on the normalised title, else the nearest title by
    character 3-5-gram TF-IDF cosine (a similarity index over O*NET's titles, not a model trained on our jobs)."""

    def __init__(self, employment=None, rows=None):
        """employment: {soc: US jobs}. When given, a title O*NET lists under several occupations goes to the one with the
        most jobs ("Account Manager" is far more often a sales rep than a sales manager); otherwise to the one it's listed
        under most. rows: [(title, code)] in place of O*NET's (world_wages: ESCO's labels in every language)."""
        if rows is not None:
            self._index(rows, employment)
            return
        rows = []
        for name, column in (('onet_job_titles', 'Job Title'), ('onet_reported_titles', 'Reported Job Title'), ('onet_occupations', 'Title')):
            with open(download(name), encoding='utf-8') as f:
                for r in csv.DictReader(f):
                    soc = r['O*NET-SOC Code'][:7]
                    rows.append((r[column], soc))
                    if name == 'onet_job_titles' and r.get('Short Title'):
                        rows.append((r['Short Title'], soc))
                    # "Registered Nurse (RN)": the abbreviation is a title too.
                    rows += [(abbr, soc) for abbr in re.findall(r'\(([A-Za-z]{2,6})\)', r[column])]
        self._index(rows, employment)

    def _index(self, rows, employment):
        by_title = {}
        for title, soc in rows:
            key = normalize_title(title)
            if key:
                by_title.setdefault(key, []).append(soc)
        employment = employment or {}
        # sorted(): a tie goes to the lowest code, the same in every run (a set's order changes with Python's hash seed, and
        # with it which occupation a tied title went to: 2026-10-06, the parity fixture's "Support Teacher" flipped).
        pick = (lambda v: max(sorted(set(v)), key=lambda soc: (employment.get(soc, 0), v.count(soc)))) if employment else (lambda v: max(sorted(set(v)), key=v.count))
        # A title that says supervisor or shift lead names a first-line supervisor, not a manager (11-): O*NET also files
        # "Shift Supervisor" under General and Operations Managers, which has the most US jobs (SUPERVISOR_RULE).
        def first_line(key, v):
            if SUPERVISOR_RULE and re.search(r'\b(?:supervisors?|shiftlead)\b', key):
                others = [soc for soc in v if not soc.startswith('11-')]
                return others or v
            return v
        self.exact = {k: pick(first_line(k, v)) for k, v in by_title.items()}
        self.choices = {k: set(v) for k, v in by_title.items()}   # every occupation O*NET lists a title under
        self.keys = list(self.exact)
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.vectorizer = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), min_df=1, sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(self.keys)

    def match(self, titles, batch=4000, known_titles=False):
        """[(soc, matched O*NET title, score, how)] per title: the first candidate (title_candidates) with an exact
        match, else the best-scoring candidate by similarity; score 1.0 for an exact match. With `known_titles`, a title
        KNOWN_TITLES names goes to its occupation first."""
        out = [None] * len(titles)
        pending = []  # (title index, candidate)
        for i, title in enumerate(titles):
            known = next((soc for pattern, soc in KNOWN_TITLES if pattern.search(str(title or ''))), None) if known_titles else None
            if known:
                out[i] = (known, 'known title', 1.0, 'known')
                continue
            candidates = title_candidates(title)
            exact = next((c for c in candidates if c in self.exact), None)
            if exact:
                out[i] = (self.exact[exact], exact, 1.0, 'exact')
            elif candidates:
                pending += [(i, c) for c in candidates]
            else:
                out[i] = (None, '', 0.0, 'empty')
        for start in range(0, len(pending), batch):
            chunk = pending[start:start + batch]
            sims = self.vectorizer.transform([c for _, c in chunk]) @ self.matrix.T
            for row, (i, _) in enumerate(chunk):
                r = sims.getrow(row)
                if r.nnz == 0:
                    continue
                score = float(r.data.max())
                if out[i] is None or score > out[i][2]:
                    # Tied titles: the first by index, as the server's port (SalaryEstimator.ts nearest) takes it.
                    j = int(r.indices[r.data == r.data.max()].min())
                    out[i] = (self.exact[self.keys[j]], self.keys[j], score, 'fuzzy')
        return [o if o is not None else (None, '', 0.0, 'none') for o in out]


# ── Places ───────────────────────────────────────────────────────────────────────────────────────
STATES = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR', 'california': 'CA', 'colorado': 'CO', 'connecticut': 'CT',
    'delaware': 'DE', 'district of columbia': 'DC', 'washington dc': 'DC', 'washington d c': 'DC', 'florida': 'FL', 'georgia': 'GA',
    'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL', 'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS', 'kentucky': 'KY', 'louisiana': 'LA',
    'maine': 'ME', 'maryland': 'MD', 'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN', 'mississippi': 'MS', 'missouri': 'MO',
    'montana': 'MT', 'nebraska': 'NE', 'nevada': 'NV', 'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
    'north carolina': 'NC', 'north dakota': 'ND', 'ohio': 'OH', 'oklahoma': 'OK', 'oregon': 'OR', 'pennsylvania': 'PA', 'rhode island': 'RI',
    'south carolina': 'SC', 'south dakota': 'SD', 'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT', 'vermont': 'VT', 'virginia': 'VA',
    'washington': 'WA', 'west virginia': 'WV', 'wisconsin': 'WI', 'wyoming': 'WY', 'puerto rico': 'PR',
}
CODES = set(STATES.values())
CITIES = {  # big cities often given without a state
    'new york city': 'NY', 'nyc': 'NY', 'brooklyn': 'NY', 'manhattan': 'NY', 'san francisco': 'CA', 'los angeles': 'CA', 'san diego': 'CA',
    'san jose': 'CA', 'oakland': 'CA', 'palo alto': 'CA', 'mountain view': 'CA', 'sunnyvale': 'CA', 'seattle': 'WA', 'bellevue': 'WA',
    'redmond': 'WA', 'boston': 'MA', 'cambridge': 'MA', 'chicago': 'IL', 'austin': 'TX', 'houston': 'TX', 'dallas': 'TX', 'san antonio': 'TX',
    'denver': 'CO', 'boulder': 'CO', 'atlanta': 'GA', 'miami': 'FL', 'orlando': 'FL', 'tampa': 'FL', 'phoenix': 'AZ', 'philadelphia': 'PA',
    'pittsburgh': 'PA', 'detroit': 'MI', 'minneapolis': 'MN', 'portland': 'OR', 'las vegas': 'NV', 'salt lake city': 'UT', 'nashville': 'TN',
    'charlotte': 'NC', 'raleigh': 'NC', 'baltimore': 'MD', 'st louis': 'MO', 'kansas city': 'MO', 'columbus': 'OH', 'cleveland': 'OH',
    'indianapolis': 'IN', 'milwaukee': 'WI', 'new orleans': 'LA', 'honolulu': 'HI', 'anchorage': 'AK', 'washington, dc': 'DC',
}
NOT_US = re.compile(r'\b(canada|united kingdom|uk|england|germany|india|australia|mexico|france|ireland|netherlands|spain|brazil|philippines|poland|singapore|japan)\b', re.I)


def us_state(location):
    """(state code or None, whether the location looks like the US). A two-letter code counts only in capitals,
    after a comma, a space-separated city, 'US -' or at the end."""
    text = str(location or '')
    lower = re.sub(r'[.]', '', text.lower())
    us = bool(re.search(r'\b(united states|usa|u s a|us)\b', lower)) or False
    for name in sorted(STATES, key=len, reverse=True):
        if re.search(rf'\b{name}\b', lower) and not (name == 'washington' and re.search(r'washington,? d ?c', lower)):
            return STATES[name], True
    for code in re.findall(r'(?:^|[,;\s-])\s*([A-Z]{2})\b(?=\s*(?:,|$|\d|;|\s+US\b|\s+USA\b|\s+United))', text):
        if code in CODES:
            return code, True
    for city, code in CITIES.items():
        if re.search(rf'\b{re.escape(city)}\b', lower):
            return code, True
    if NOT_US.search(text):
        return None, False
    return None, us


# ── Seniority ────────────────────────────────────────────────────────────────────────────────────
LEVELS = {'intern': 'PCT10', 'entry': 'PCT25', 'mid': 'MEDIAN', 'senior': 'PCT75', 'lead': 'PCT90', 'manager': 'MEDIAN',
          'director': 'PCT90', 'executive': 'PCT90'}
NEIGHBOURS = {'PCT10': ('PCT10', 'PCT25'), 'PCT25': ('PCT10', 'MEDIAN'), 'MEDIAN': ('PCT25', 'PCT75'), 'PCT75': ('MEDIAN', 'PCT90'), 'PCT90': ('PCT75', 'PCT90')}


def seniority(title, meta=None):
    """The job's level: the server's `seniority` meta when present, else words in the title. A shift lead's occupation is
    a supervisor's already, so "lead" isn't its level too (US_TITLE_CLEANING; the meta reads it as lead as well)."""
    t = str(title or '').lower()
    shift_lead = US_TITLE_CLEANING and re.search(r'\bshift\s+(?:lead|leader)s?\b', t)
    for pair in meta or []:
        if isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] == 'seniority' and pair[1] in LEVELS:
            if not (shift_lead and pair[1] == 'lead'):
                return pair[1]
    if shift_lead:
        t = re.sub(r'\bshift\s+(?:lead|leader)s?\b', 'shiftlead', t)
    if re.search(r'\bintern(ship)?\b', t):
        return 'intern'
    if re.search(r'\b(director|vp|vice president|head of)\b', t):
        return 'director'
    if re.search(r'\b(principal|staff|lead)\b', t):
        return 'lead'
    if re.search(r'\b(senior|sr\.?|iii|iv)\b', t):
        return 'senior'
    if re.search(r'\b(junior|jr\.?|entry[\s-]*level|trainee|apprentice|new grad|i)\b', t):
        return 'entry'
    return 'mid'


# ── Estimates ────────────────────────────────────────────────────────────────────────────────────
PERIOD_HOURS = {'hour': 1, 'day': 8, 'week': 40, 'month': 2080 / 12, 'year': 2080}


# Postings called "manager" are mostly first-line roles (store, shift, account, project), while the BLS management
# occupations are managers of whole organisations or departments: those postings sit near the 25th percentile.
MANAGEMENT_LEVELS = {'mid': 'PCT25', 'manager': 'PCT25', 'entry': 'PCT10', 'senior': 'MEDIAN', 'lead': 'MEDIAN', 'director': 'MEDIAN', 'executive': 'MEDIAN'}


class Estimator:
    def __init__(self, min_score=0.6, ties_by_employment=True):
        self.wages = Wages()
        employment = {soc: row.employment for soc, row in self.wages.national.items() if row.employment == row.employment}
        self.titles = TitleMatcher(employment if ties_by_employment else None)
        self.min_score = min_score

    def estimate(self, jobs, use_state=True, use_seniority=True, management_rule=True, known_titles=False):
        """One dict per job ({'title', 'location', 'meta', ...}): the matched occupation, its score, the area used,
        the level, and low / mid / high pay per hour and per year (None when there's no confident match)."""
        matches = self.titles.match([j.get('title') for j in jobs], known_titles=known_titles)
        out = []
        for job, (soc, matched, score, how) in zip(jobs, matches):
            state, is_us = us_state(job.get('location'))
            level = seniority(job.get('title'), job.get('meta')) if use_seniority else 'mid'
            result = {'soc': soc, 'matched_title': matched, 'score': score, 'how': how, 'state': state, 'us': is_us, 'level': level}
            row, area = self.wages.lookup(soc, state if use_state else None) if soc and score >= self.min_score else (None, None)
            if row is not None:
                centre = MANAGEMENT_LEVELS[level] if management_rule and soc.startswith('11-') and level in MANAGEMENT_LEVELS else LEVELS[level]
                low, high = NEIGHBOURS[centre]
                for kind, unit, other, factor in (('H', 'hour', 'A', 1 / 2080), ('A', 'year', 'H', 2080)):
                    # Some occupations are published only yearly (teachers) or only hourly (actors): 2,080 hours a year.
                    values = {p: getattr(row, f'{kind}_{p}') if not np.isnan(getattr(row, f'{kind}_{p}')) else getattr(row, f'{other}_{p}') * factor
                              for p in PERCENTILES}
                    result[f'{unit}_mid'], result[f'{unit}_low'], result[f'{unit}_high'] = values[centre], values[low], values[high]
                result.update({'area': area, 'occupation': self.wages.occupations.get(soc, '')})
            out.append(result)
        return out


# ── Checking against posted pay ──────────────────────────────────────────────────────────────────
def sample_posted_jobs(db_path, size, seed=0, log=print):
    """A random sample of stored US-dollar jobs with pay from the employer (salary_source posted or description; never
    another site's estimate), read-only, by probing random row ids."""
    import json
    import random
    import sqlite3
    db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=60)
    top = db.execute('SELECT max(rowid) FROM scraped_jobs').fetchone()[0]
    rng, out, probed, seen = random.Random(seed), [], 0, set()
    while len(out) < size and probed < 50 * size * 20:
        ids = [i for i in rng.sample(range(1, top + 1), 20000) if i not in seen]
        seen.update(ids)
        for start in range(0, len(ids), 900):
            chunk = ids[start:start + 900]
            for component, payload in db.execute(f"SELECT component_name, payload_json FROM scraped_jobs WHERE rowid IN ({','.join('?' * len(chunk))})", chunk):
                probed += 1
                job = json.loads(payload)
                if job.get('salary_currency') != 'USD' or job.get('salary_source') not in ('posted', 'description'):
                    continue
                low, high = job.get('salary_min'), job.get('salary_max')
                if not (low or high) or job.get('salary_period') not in PERIOD_HOURS:
                    continue
                mid = (low + high) / 2 if low and high else (low or high)
                out.append({'title': job.get('name', ''), 'company': job.get('company_name', ''), 'location': job.get('location', ''),
                            'meta': job.get('meta') or [], 'source': component, 'salary_source': job.get('salary_source'),
                            'period': job.get('salary_period'), 'posted_low': low, 'posted_high': high, 'posted_mid': mid,
                            'posted_hourly': mid / PERIOD_HOURS[job['salary_period']], 'type': job.get('type', '')})
    log(f'{len(out)} US-dollar jobs with posted pay from {probed} rows probed')
    return out[:size]


def evaluate(jobs, estimates):
    """Per job: posted and estimated pay per hour, the error, and whether posted pay falls in the estimated range."""
    rows = []
    for job, est in zip(jobs, estimates):
        row = {**{k: job[k] for k in ('title', 'company', 'location', 'source', 'period', 'posted_hourly', 'salary_source')}, **est}
        if est.get('hour_mid') and job['posted_hourly'] > 0:
            row['error'] = (est['hour_mid'] - job['posted_hourly']) / job['posted_hourly']
            row['in_range'] = est['hour_low'] <= job['posted_hourly'] <= est['hour_high']
        rows.append(row)
    return pd.DataFrame(rows)


def accuracy(df):
    """Coverage and error summary for an evaluate() table."""
    scored = df.dropna(subset=['error'])
    ape = scored['error'].abs()
    return {'jobs': len(df), 'estimated': f'{len(scored) / max(1, len(df)):.0%}', 'median error': f'{ape.median():.0%}' if len(scored) else '',
            'within 10%': f'{(ape <= 0.10).mean():.0%}' if len(scored) else '', 'within 25%': f'{(ape <= 0.25).mean():.0%}' if len(scored) else '',
            'posted in range': f"{scored['in_range'].mean():.0%}" if len(scored) else '', 'bias': f"{scored['error'].median():+.0%}" if len(scored) else ''}


MIN_WAGE = 7.25  # US federal minimum per hour: posted pay under it is a parsing error at the source, not a real wage


def with_employer_level(jobs, estimates, shrink=2.0, leave_one_out=True):
    """Estimates scaled by each employer's own pay level: the median of posted / estimated pay over its other jobs with
    posted pay, pulled toward 1 when it has few (n / (n + shrink)). No model: one ratio per employer. With leave_one_out,
    a job's own pay never informs its estimate (so this can be checked honestly against posted pay)."""
    by_company = {}
    for i, (job, est) in enumerate(zip(jobs, estimates)):
        if est.get('hour_mid') and job['posted_hourly'] >= MIN_WAGE and job.get('company'):
            by_company.setdefault(job['company'].strip().lower(), []).append((i, job['posted_hourly'] / est['hour_mid']))
    out = []
    for i, (job, est) in enumerate(zip(jobs, estimates)):
        ratios = [r for j, r in by_company.get(str(job.get('company', '')).strip().lower(), []) if not (leave_one_out and j == i)]
        est = dict(est)
        if ratios and est.get('hour_mid'):
            n = len(ratios)
            factor = 1 + (float(np.median(ratios)) - 1) * n / (n + shrink)
            for unit in ('hour', 'year'):
                for part in ('low', 'mid', 'high'):
                    est[f'{unit}_{part}'] *= factor
            est['employer_jobs'], est['employer_factor'] = n, factor
        out.append(est)
    return out
