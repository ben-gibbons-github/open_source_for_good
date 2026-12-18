"""Public records about an employer, checked before any paid search (search_first_testing.ipynb): government and
nonprofit data that's free to use. Each source gives facts (fed to the AI as evidence) and, past a threshold, alarms.
An employer with an alarm can skip the AI audit: the alarms are its findings.

Sources (all optional; one without its key is skipped):
- OSHA inspections and violations, and Wage & Hour (WHD) cases: US Department of Labor open data API v4
  (public domain; free key DOL_API_KEY from dataportal.dol.gov). At full scale, load DOL's bulk files instead.
- SEC EDGAR: public companies' filings (no key; the SEC's fair-access policy wants a contact in the User-Agent and
  at most 10 requests a second).
- ProPublica Nonprofit Explorer: IRS 990 figures (no key; ProPublica's data terms: cite ProPublica, don't charge for
  the data or republish it raw).
- CourtListener (Free Law Project): federal dockets naming the employer (free token COURTLISTENER_API_TOKEN; small
  volumes; commercial use allowed, larger volumes need their agreement).
- GDELT news (no key; unrestricted use with a citation; throttled hard, so one request every GDELT_PACE_S seconds).

Name matching is the hard part: records are matched on the employer's cleaned name, exactly or as the start of the
record's name ("WALMART STORE #123"), and on its state when that's needed to tell short names apart."""
import datetime
import hashlib
import json
import re
import threading
import time
from pathlib import Path

import requests

import employer_ai as ea
from search_first import clean_name, read_key

USER_AGENT = 'JobSearchForGoodBot/1.0 (+https://jobsearchforgood.com/sources; contact.jobsearch.forgood@gmail.com)'
STATE_NAMES = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR', 'california': 'CA', 'colorado': 'CO', 'connecticut': 'CT',
    'delaware': 'DE', 'district of columbia': 'DC', 'florida': 'FL', 'georgia': 'GA', 'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL',
    'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS', 'kentucky': 'KY', 'louisiana': 'LA', 'maine': 'ME', 'maryland': 'MD',
    'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN', 'mississippi': 'MS', 'missouri': 'MO', 'montana': 'MT',
    'nebraska': 'NE', 'nevada': 'NV', 'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
    'north carolina': 'NC', 'north dakota': 'ND', 'ohio': 'OH', 'oklahoma': 'OK', 'oregon': 'OR', 'pennsylvania': 'PA',
    'rhode island': 'RI', 'south carolina': 'SC', 'south dakota': 'SD', 'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT',
    'vermont': 'VT', 'virginia': 'VA', 'washington': 'WA', 'west virginia': 'WV', 'wisconsin': 'WI', 'wyoming': 'WY',
}

# Alarms: a finding past one of these makes the employer "alarming". The window is the last YEARS years. OSHA counts
# scale for employers with many inspections (a big employer is inspected, and cited, more): thresholds × inspections / 50.
DEFAULT_RULES = {
    'years': 5,
    'osha_willful_violations': 1,
    'osha_repeat_violations': 3,
    'osha_accident_investigations_with_citations': 1,
    'osha_penalties_usd': 250_000,
    'osha_scale_above_inspections': 50,
    'whd_child_labor_minors': 1,
    'whd_back_wages_usd': 250_000,
    'whd_repeat_or_willful': True,
    'sec_bankruptcy': True,                 # a restatement (8-K Item 4.02) is evidence, not an alarm
    'court_government_enforcement_suits': 1,
}


def norm(name):
    """Letters and digits only, upper case, legal suffix removed: comparable across datasets."""
    return re.sub(r'[^A-Z0-9]+', ' ', clean_name(name).upper()).strip()


# Words that can follow an employer's name in a record without making it another business: legal forms and
# facility labels ("WALMART STORE #1234", "ACME INC PLANT 2"). A restaurant chain files as its restaurants (9.0.1:
# "Whataburger Restaurants Llc #748", whose 2022 fatality inspection had gone unread; "Cargill, Incorporated" likewise).
FACILITY_WORDS = {'LLC', 'INC', 'INCORPORATED', 'CORP', 'CORPORATION', 'CO', 'COMPANY', 'LTD', 'LP', 'LLP', 'PC', 'PLLC', 'DBA', 'THE',
                  'STORE', 'STORES', 'RESTAURANT', 'RESTAURANTS', 'NO', 'NUMBER', 'UNIT', 'LOCATION', 'SITE', 'PLANT', 'FACILITY',
                  'BRANCH', 'WAREHOUSE', 'DC', 'CAMPUS', 'SUPERCENTER'}


# A national unit's country marker after the name: "Weatherford U.S., L.P." is Weatherford's US unit (8.42.8; OSHA's
# fatality inspection of it had gone unread), as "Home Depot U.S.A., Inc." is Home Depot.
COUNTRY_WORDS = {'US', 'USA', 'AMERICAS'}
# A regional unit's marker of more than one word, read as one word (9.0.1: "Veolia North America, Inc.", as "Bridgestone
# Americas, Inc" is Bridgestone; experiments/2026-10-07_osha_restaurant_names.ipynb).
REGION_PHRASES = ('NORTH AMERICA',)
# Abbreviations written with dots ("U.S.", "L.P.") read as one word, not single letters.
DOTTED = re.compile(r'(?<![A-Za-z])([A-Za-z])\.(?=[A-Za-z]\.)')


def name_matches(record_name, employer_norm):
    """The record is this employer: the same name, or the name followed by a facility label or a country marker
    (COUNTRY_WORDS), or by a dash, slash or number sign and a site name ("ACADIA HEALTHCARE - RIVERWOODS"), never by
    other words that make it a different business ("ACADIA HEALTHCARE CONSULTANTS OF OHIO")."""
    record_name = DOTTED.sub(r'\1', str(record_name))
    candidate = norm(record_name)
    if candidate == employer_norm:
        return True
    if not candidate.startswith(employer_norm + ' '):
        return False
    words = [word for word in re.split(r'\s+', str(record_name).upper().strip()) if word]
    raw = ' '.join(words)
    head = re.escape(employer_norm).replace(r'\ ', r'[^A-Z0-9]+')
    if re.match(rf'^{head}\W*\s*[-–/#:(]', raw):
        return True
    rest = candidate[len(employer_norm):]
    for phrase in REGION_PHRASES:
        rest = re.sub(rf'\b{phrase}\b', ' ', rest)
    return all(word in FACILITY_WORDS or word in COUNTRY_WORDS or word.isdigit() for word in rest.split())


def employer_state(record):
    """The employer's US state (two letters) from its location, when there's one. A two-letter code wins over a town
    named for a state: "Oregon, OH" is in Ohio, "Washington, DC" in DC, "Indiana, PA" in Pennsylvania (2026-10-04)."""
    parts = [part.strip() for part in re.split(r'[,;|]', record['inputs'].get('location', ''))]
    for part in parts:
        if re.fullmatch(r'[A-Z]{2}', part) and part in STATE_NAMES.values():
            return part
    for part in parts:
        if part.lower() in STATE_NAMES:
            return STATE_NAMES[part.lower()]
    return ''


def needs_state(employer_norm):
    """A short or one-word name matches too many unrelated establishments without the state."""
    return len(employer_norm) < 8 or ' ' not in employer_norm


class RecordsCache:
    """One JSON line per lookup. Only where each line starts is kept in memory and a value is read when asked for: the file
    is hundreds of MB, and loaded whole it took about 2 GB a copy (three copies while preparing one employer; with the search
    cache that ran the owner's machine out of memory, 2026-10-12). One instance per file is shared in a process (`shared`)."""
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
        self.offsets = {}
        self.lock = threading.Lock()
        if self.path.exists():
            with self.path.open('rb') as lines:
                at = 0
                for line in lines:
                    found = self._KEY.match(line)
                    if found and line.endswith(b'\n'):   # a line another process's write cut into is looked up again
                        self.offsets[found.group(1).decode()] = at
                    at += len(line)

    def _read(self, key):
        with self.lock, self.path.open('rb') as lines:
            lines.seek(self.offsets[key])
            try:
                return True, json.loads(lines.readline())['value']
            except ValueError:
                return False, None

    def get(self, key_parts, default=None):
        """A cached value, or default; never fetches or writes."""
        key = hashlib.sha256(json.dumps(key_parts).encode()).hexdigest()[:24]
        if key in self.offsets:
            ok, value = self._read(key)
            if ok:
                return value
        return default

    def get_or(self, key_parts, fetch):
        key = hashlib.sha256(json.dumps(key_parts).encode()).hexdigest()[:24]
        if key in self.offsets:
            ok, value = self._read(key)
            if ok:
                return value
        value = fetch()
        with self.lock:
            # One unbuffered write per line, so two processes appending (the batch runner and a notebook) don't interleave.
            with self.path.open('ab', buffering=0) as out:
                out.seek(0, 2)
                self.offsets[key] = out.tell()
                out.write((json.dumps({'key': key, 'parts': key_parts, 'value': value}) + '\n').encode())
        return value


class Pacer:
    """At most one request per `seconds` to a host, across threads."""

    def __init__(self, seconds):
        self.seconds, self.next_at, self.lock = seconds, 0.0, threading.Lock()

    def wait(self):
        with self.lock:
            now = time.time()
            wait = max(0.0, self.next_at - now)
            self.next_at = max(now, self.next_at) + self.seconds
        if wait:
            time.sleep(wait)


PACERS = {'fda': Pacer(0.5), 'dol': Pacer(0.5), 'sec': Pacer(0.25), 'propublica': Pacer(1.1), 'courtlistener': Pacer(1.0), 'gdelt': Pacer(6.0)}


def _get(url, params=None, headers=None, pacer=None, timeout=45, tries=3):
    for attempt in range(tries):
        if pacer:
            PACERS[pacer].wait()
        try:
            response = requests.get(url, params=params, headers={'User-Agent': USER_AGENT, **(headers or {})}, timeout=timeout)
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(3 * (attempt + 1))
            continue
        if response.status_code == 429 or response.status_code >= 500:
            if attempt == tries - 1:
                raise RuntimeError(f'{url} answered {response.status_code}')
            time.sleep(15 * (attempt + 1))
            continue
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise RuntimeError(f'{url} answered {response.status_code}: {response.text[:200]}')
        try:
            return response.json()
        except ValueError:
            return None
    return None


def _num(row, *fields):
    for field in fields:
        value = row.get(field)
        if value not in (None, ''):
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return 0.0


def _date(row, *fields):
    for field in fields:
        value = str(row.get(field) or '')[:10]
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            return value
    return ''


def _money(amount):
    return f'${amount:,.0f}'


# ── US Department of Labor: OSHA and Wage & Hour ────────────────────────────────────────────────
def _dol(agency, endpoint, filter_object, key, limit=500):
    data = _get(f'https://apiprod.dol.gov/v4/get/{agency}/{endpoint}/json', pacer='dol',
                params={'X-API-KEY': key, 'limit': limit, 'filter_object': json.dumps(filter_object)})
    return (data or {}).get('data') or []


def osha(record, cache, rules, since):
    key = read_key('DOL_API_KEY')
    if not key:
        return {'status': 'skipped: add DOL_API_KEY'}
    employer, state = norm(record['inputs'].get('company') or record['name']), employer_state(record)
    if needs_state(employer) and not state:
        return {'status': 'skipped: short name and no US state to tell it apart'}
    conditions = [{'field': 'estab_name', 'operator': 'like', 'value': f'%{employer}%'}, {'field': 'open_date', 'operator': 'gt', 'value': since}]
    if needs_state(employer):
        conditions.append({'field': 'site_state', 'operator': 'eq', 'value': state})
    inspections = cache.get_or(['osha-inspection', conditions], lambda: _dol('OSHA', 'inspection', {'and': conditions}, key))
    inspections = [row for row in inspections if name_matches(row.get('estab_name', ''), employer)]
    if not inspections:
        return {'status': 'ok', 'matches': 0, 'facts': [], 'alarms': []}
    ids = [str(row.get('activity_nr')) for row in inspections if row.get('activity_nr')]
    violations = []
    for start in range(0, len(ids), 100):
        chunk = ids[start:start + 100]
        violations += cache.get_or(['osha-violation', chunk], lambda: _dol('OSHA', 'violation', {'field': 'activity_nr', 'operator': 'in', 'value': chunk}, key, 5000))
    violations = [row for row in violations if str(row.get('delete_flag') or '').upper() != 'X']
    kinds = {}
    for row in violations:
        kinds[str(row.get('viol_type') or '?').upper()] = kinds.get(str(row.get('viol_type') or '?').upper(), 0) + 1
    penalties = sum(_num(row, 'current_penalty', 'initial_penalty') for row in violations)
    cited = {str(row.get('activity_nr')) for row in violations}
    accidents = [row for row in inspections if str(row.get('insp_type') or '').upper() == 'A']
    accidents_cited = [row for row in accidents if str(row.get('activity_nr')) in cited]
    places = sorted({f"{row.get('site_city', '').title()}, {row.get('site_state', '')}".strip(', ') for row in inspections})[:4]
    facts = [f"OSHA: {len(inspections)} inspection(s) since {since[:4]} ({', '.join(places)}), {len(violations)} violation(s) cited "
             f"({kinds.get('S', 0)} serious, {kinds.get('W', 0)} willful, {kinds.get('R', 0)} repeat), {_money(penalties)} in penalties; "
             f"{len(accidents)} accident investigation(s)."]
    scale = max(1.0, len(inspections) / rules['osha_scale_above_inspections'])
    alarms = []
    if kinds.get('W', 0) >= rules['osha_willful_violations'] * scale:
        alarms.append(f"OSHA: {kinds['W']} willful violation(s) since {since[:4]}")
    if kinds.get('R', 0) >= rules['osha_repeat_violations'] * scale:
        alarms.append(f"OSHA: {kinds['R']} repeat violation(s) since {since[:4]}")
    if len(accidents_cited) >= rules['osha_accident_investigations_with_citations'] * scale:
        alarms.append(f"OSHA: {len(accidents_cited)} fatality/catastrophe investigation(s) that led to citations since {since[:4]}")
    if penalties >= rules['osha_penalties_usd'] * scale:
        alarms.append(f"OSHA: {_money(penalties)} in penalties since {since[:4]}")
    return {'status': 'ok', 'matches': len(inspections), 'facts': facts, 'alarms': alarms}


def whd(record, cache, rules, since):
    key = read_key('DOL_API_KEY')
    if not key:
        return {'status': 'skipped: add DOL_API_KEY'}
    employer, state = norm(record['inputs'].get('company') or record['name']), employer_state(record)
    if needs_state(employer) and not state:
        return {'status': 'skipped: short name and no US state to tell it apart'}
    conditions = [{'or': [{'field': 'trade_nm', 'operator': 'like', 'value': f'%{employer}%'},
                          {'field': 'legal_name', 'operator': 'like', 'value': f'%{employer}%'}]},
                  {'field': 'findings_end_date', 'operator': 'gt', 'value': since}]
    if needs_state(employer):
        conditions.append({'field': 'st_cd', 'operator': 'eq', 'value': state})
    cases = cache.get_or(['whd-enforcement', conditions], lambda: _dol('WHD', 'enforcement', {'and': conditions}, key))
    cases = [row for row in cases if name_matches(row.get('trade_nm', ''), employer) or name_matches(row.get('legal_name', ''), employer)]
    if not cases:
        return {'status': 'ok', 'matches': 0, 'facts': [], 'alarms': []}
    back_wages = sum(_num(row, 'bw_atp_amt') for row in cases)
    workers = sum(_num(row, 'ee_atp_cnt', 'ee_violtd_cnt') for row in cases)
    penalties = sum(_num(row, 'cmp_assd_amt', 'flsa_cmp_assd_amt') for row in cases)
    minors = sum(_num(row, 'flsa_cl_minor_cnt') for row in cases)
    repeat = any(str(row.get('flsa_repeat_violator') or '').upper() in ('R', 'W', 'RW', 'Y', '1', 'TRUE') for row in cases)
    facts = [f"Wage & Hour: {len(cases)} concluded case(s) since {since[:4]}: {_money(back_wages)} in back wages for {workers:,.0f} worker(s), "
             f"{_money(penalties)} in civil penalties" + (f", child labor violations involving {minors:,.0f} minor(s)" if minors else '') + '.']
    alarms = []
    if minors >= rules['whd_child_labor_minors']:
        alarms.append(f'Wage & Hour: child labor violations involving {minors:,.0f} minor(s) since {since[:4]}')
    if back_wages >= rules['whd_back_wages_usd']:
        alarms.append(f'Wage & Hour: {_money(back_wages)} in back wages owed to {workers:,.0f} worker(s) since {since[:4]}')
    if rules['whd_repeat_or_willful'] and repeat:
        alarms.append('Wage & Hour: found a repeat or willful FLSA violator')
    return {'status': 'ok', 'matches': len(cases), 'facts': facts, 'alarms': alarms}


# ── SEC EDGAR ───────────────────────────────────────────────────────────────────────────────────
_TICKERS = {}


def _sec_companies(cache_dir):
    if not _TICKERS:
        path = Path(cache_dir) / 'sec_company_tickers.json'
        if not path.exists() or time.time() - path.stat().st_mtime > 7 * 86400:
            data = _get('https://www.sec.gov/files/company_tickers.json', pacer='sec')
            path.write_text(json.dumps(data or {}))
        for row in json.loads(path.read_text()).values():
            _TICKERS.setdefault(norm(row['title']), row['cik_str'])
    return _TICKERS


# Words a listed company's registered name can add to the employer's name and still be the same company ("Kyndryl
# Holdings, Inc." for Kyndryl), as norm() gives them.
SEC_SAME_COMPANY_WORDS = {'INC', 'INCORPORATED', 'CORP', 'CORPORATION', 'CO', 'COMPANY', 'COMPANIES', 'LLC', 'LTD', 'LIMITED', 'PLC', 'NV',
                          'SA', 'AG', 'SE', 'THE', 'HOLDINGS', 'HOLDING', 'GROUP', 'COM'}
# The state of incorporation EDGAR appends to some names ("NORTHROP GRUMMAN CORP /DE/", "TRACTOR SUPPLY CO /DE/"), as norm() leaves it.
SEC_SAME_COMPANY_WORDS |= set(STATE_NAMES.values())
# Its other markers of the same registrant (8.25.16): a successor of the name ("INTERNATIONAL PAPER CO /NEW/", "COSTCO
# WHOLESALE CORP /NEW/" had matched nothing, so their annual reports never reached the evidence), a Canadian province or
# Canada ("/ON/", "/CAN/", "/CN/"), a foreign issuer ("BAE SYSTEMS PLC /FI/"), Delaware spelled out, Puerto Rico, the UK.
# Not "/ADR/": a depositary's ADR programme, not the company's own filings.
SEC_SAME_COMPANY_WORDS |= {'NEW', 'CAN', 'CN', 'ON', 'BC', 'FI', 'DEL', 'PR', 'UK'}


def sec_cik(companies, employer):
    """The employer's CIK: its exact name, else the only listed company whose name adds just a legal form or Holdings /
    Group to it (2026-10-01: "Kyndryl" missed "Kyndryl Holdings, Inc."); then the same with an apostrophe's gap closed
    ("LOWE S" is "LOWES COMPANIES INC")."""
    for name in dict.fromkeys([employer, re.sub(r'\b([A-Z0-9]+) S\b', r'\1S', employer)]):
        if name in companies:
            return companies[name]
        longer = [cik for listed, cik in companies.items() if listed.startswith(name + ' ') and set(listed[len(name) + 1:].split()) <= SEC_SAME_COMPANY_WORDS]
        if len(set(longer)) == 1:
            return longer[0]
    return None


def sec(record, cache, rules, since, cache_dir):
    employer = norm(record['inputs'].get('company') or record['name'])
    cik = sec_cik(_sec_companies(cache_dir), employer)
    if not cik:
        return {'status': 'ok', 'matches': 0, 'facts': [], 'alarms': []}
    data = cache.get_or(['sec-submissions', cik], lambda: _get(f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json', pacer='sec'))
    recent = ((data or {}).get('filings') or {}).get('recent') or {}
    filings = [dict(zip(recent.keys(), values)) for values in zip(*recent.values())] if recent else []
    filings = [row for row in filings if str(row.get('filingDate', '')) >= since]
    items = [(row.get('filingDate'), str(row.get('items') or '')) for row in filings if row.get('form') == '8-K']
    bankruptcy = [date for date, item in items if '1.03' in item]
    restated = [date for date, item in items if '4.02' in item]
    late = [row.get('filingDate') for row in filings if str(row.get('form', '')).startswith('NT ')]
    facts = [f"SEC: {data.get('name', employer)} (CIK {cik}) filed {len(filings)} report(s) since {since[:4]}"
             + (f"; late-filing notices on {', '.join(late[:3])}" if late else '') + '.']
    if restated:
        facts.append(f"SEC: earlier financial statements declared no longer reliable (8-K Item 4.02) on {', '.join(restated[:3])}.")
    alarms = []
    if rules.get('sec_bankruptcy', True) and bankruptcy:
        alarms.append(f"SEC: bankruptcy reported (8-K Item 1.03) on {', '.join(bankruptcy[:3])}")
    return {'status': 'ok', 'matches': 1, 'facts': facts, 'alarms': alarms,
            'url': f'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik):010d}'}


# ── ProPublica Nonprofit Explorer (IRS 990s) ─────────────────────────────────────────────────────
# Words a nonprofit's registered name can add to the employer's name and still be the same organisation (as norm() gives them).
SAME_ENTITY_WORDS = {'INC', 'INCORPORATED', 'CORP', 'CORPORATION', 'CO', 'COMPANY', 'LLC', 'LTD', 'LIMITED', 'THE', 'OF',
                     'MEDICAL', 'CENTER', 'CENTRE', 'HOSPITAL', 'HOSPITALS', 'HEALTH', 'HEALTHCARE', 'SYSTEM', 'SYSTEMS',
                     'SERVICES', 'ASSOCIATION', 'SOCIETY'}


def propublica_candidates(record, cache):
    """The nonprofits ProPublica lists under the employer's name: the exact name, else the only longer registered name
    that adds just a legal form or an institution's words. [] when none."""
    employer = norm(record['inputs'].get('company') or record['name'])
    # Searched nationwide: a job's place isn't where the charity is registered (Community Options: jobs in PA, filed in NJ).
    params = {'q': clean_name(record['inputs'].get('company') or record['name'])}
    found = cache.get_or(['propublica-search', params], lambda: _get('https://projects.propublica.org/nonprofits/api/v2/search.json', params, pacer='propublica'))
    candidates = (found or {}).get('organizations') or []
    orgs = [org for org in candidates if norm(org.get('name', '')) == employer]
    if not orgs:
        # A longer registered name ("White Plains Hospital Medical Center"), only when it's the only one and the extra
        # words are a legal form or an institution's ("Inc", "Medical Center"): "Kindercare In Aneho" or "Kyndryl
        # Charitable Foundation" is another organisation (2026-10-01, now that public records can be cited).
        longer = [org for org in candidates if norm(org.get('name', '')).startswith(employer + ' ')
                  and set(norm(org.get('name', ''))[len(employer) + 1:].split()) <= SAME_ENTITY_WORDS]
        orgs = longer if len(longer) == 1 else []
    return orgs


# The match must be the employer (2026-10-04 night, experiments/2026-10-04_irs_matches_and_transparency): about 20 of the
# 58 published matches were another organisation of the same name, and their 990s set facts in code. Circle K's was a
# Nebraska club with no figures, Enterprise's was Enterprise Center (a Philadelphia nonprofit, whose payroll made
# Enterprise 43 staff), Emerson's Emerson Hospital, M&T Bank's a charitable trust. So a nonprofit with no filed figures,
# or spending and earning under $100,000 a year (an employer that pays staff spends more), isn't a match; a short or
# one-word name needs the job's state, as the other records do; and check() skips ProPublica for a company the SEC lists.
MIN_NONPROFIT_SPEND = 100_000


def filed_figures(detail):
    """Whether the latest filing ProPublica has shows the organisation earning or spending $100,000 or more."""
    latest = ((detail or {}).get('filings_with_data') or [{}])[0] or {}
    return max(_num(latest, 'totrevenue'), _num(latest, 'totfuncexpns')) >= MIN_NONPROFIT_SPEND


def propublica_match(record, cache):
    """(organisation, its ProPublica detail) when one nonprofit is clearly the employer, else (None, None): the only one
    under its name, or the one in the job's state (always the one in the job's state for a short or one-word name), with
    filed figures."""
    orgs, state = propublica_candidates(record, cache), employer_state(record)
    if needs_state(norm(record['inputs'].get('company') or record['name'])):
        orgs = [org for org in orgs if state and org.get('state') == state]
    if not orgs:
        return None, None
    org = next((org for org in orgs if state and org.get('state') == state), orgs[0])
    if len(orgs) > 1 and not (state and org.get('state') == state):
        return None, None
    detail = cache.get_or(['propublica-org', org['ein']], lambda: _get(f"https://projects.propublica.org/nonprofits/api/v2/organizations/{org['ein']}.json", pacer='propublica'))
    return (org, detail) if filed_figures(detail) else (None, None)


def propublica(record, cache, rules, since):
    orgs, state = propublica_candidates(record, cache), employer_state(record)
    if not orgs:
        return {'status': 'ok', 'matches': 0, 'facts': [], 'alarms': []}
    # Several with the exact name: the one in the job's state, else the one with the most revenue listed first by ProPublica.
    org, detail = propublica_match(record, cache)
    if not org:
        facts = [f"IRS 990 (via ProPublica): {len(orgs)} nonprofits share this name; none clearly this employer."] if len(orgs) > 1 else []
        return {'status': 'ok', 'matches': len(orgs), 'facts': facts, 'alarms': []}
    filings = (detail or {}).get('filings_with_data') or []
    latest = filings[0] if filings else {}
    facts = [f"IRS 990 (via ProPublica): {org.get('name')} ({org.get('city') or ''}, {org.get('state') or ''}), EIN {org['ein']}"
             + (f"; tax year {latest.get('tax_prd_yr')}: revenue {_money(_num(latest, 'totrevenue'))}, expenses {_money(_num(latest, 'totfuncexpns'))}, "
                f"assets {_money(_num(latest, 'totassetsend'))}, liabilities {_money(_num(latest, 'totliabend'))}" if latest else '') + '.']
    return {'status': 'ok', 'matches': len(orgs), 'facts': facts, 'alarms': [],
            'url': f"https://projects.propublica.org/nonprofits/organizations/{org['ein']}"}


# ── CourtListener (federal dockets) ──────────────────────────────────────────────────────────────
GOVERNMENT_PLAINTIFF = re.compile(
    r'^(united states|usa\b|u\.s\.|securities and exchange commission|sec\b|equal employment opportunity commission|eeoc|'
    r'secretary of labor|su\b|chavez-deremer|walsh\b|scalia\b|acosta\b|federal trade commission|ftc\b|consumer financial protection bureau|'
    r'national labor relations board|nlrb|department of labor|state of |people of the state|commonwealth of )', re.I)


def courtlistener(record, cache, rules, since):
    key = read_key('COURTLISTENER_API_TOKEN')
    if not key:
        return {'status': 'skipped: add COURTLISTENER_API_TOKEN'}
    name = clean_name(record['inputs'].get('company') or record['name'])
    params = {'type': 'r', 'q': f'"{name}"', 'filed_after': since, 'order_by': 'dateFiled desc'}
    data = cache.get_or(['courtlistener', params], lambda: _get('https://www.courtlistener.com/api/rest/v4/search/', params,
                                                                  {'Authorization': f'Token {key}'}, pacer='courtlistener'))
    employer = norm(name)
    dockets = [row for row in (data or {}).get('results') or [] if employer in norm(row.get('caseName', ''))]
    if not dockets:
        return {'status': 'ok', 'matches': 0, 'facts': [], 'alarms': []}
    enforcement = [row for row in dockets if GOVERNMENT_PLAINTIFF.match(row.get('caseName', '')) and re.search(r'\bv\.?\s', row.get('caseName', ''))]
    natures = {}
    for row in dockets:
        natures[row.get('suitNature') or 'unknown'] = natures.get(row.get('suitNature') or 'unknown', 0) + 1
    facts = [f"Federal courts (CourtListener): {len(dockets)} docket(s) naming the employer since {since[:4]}"
             + (f" (most by type: {', '.join(f'{k} {v}' for k, v in sorted(natures.items(), key=lambda kv: -kv[1])[:3])})" if natures else '') + '.']
    facts += [f"Court: {row.get('caseName')} ({str(row.get('dateFiled', ''))[:10]}, {row.get('court', '')})" for row in dockets[:5]]
    alarms = []
    if len(enforcement) >= rules['court_government_enforcement_suits']:
        alarms += [f"Court: government enforcement suit {row.get('caseName')} ({str(row.get('dateFiled', ''))[:10]})" for row in enforcement[:3]]
    return {'status': 'ok', 'matches': len(dockets), 'facts': facts, 'alarms': alarms}


# ── GDELT news ──────────────────────────────────────────────────────────────────────────────────
_GDELT_THROTTLED = threading.Event()


def gdelt(record, cache, rules, since):
    name = clean_name(record['inputs'].get('company') or record['name'])
    if len(norm(name)) < 5:
        return {'status': 'skipped: name too short for news search'}
    if _GDELT_THROTTLED.is_set():
        return {'status': 'skipped: GDELT throttled us earlier in this run'}
    params = {'query': f'"{name}" (lawsuit OR fraud OR layoffs OR scandal OR abuse OR violation OR fined)', 'mode': 'artlist',
              'format': 'json', 'maxrecords': 15, 'timespan': '12m', 'sort': 'datedesc'}
    try:
        data = cache.get_or(['gdelt', params], lambda: _get('https://api.gdeltproject.org/api/v2/doc/doc', params, pacer='gdelt', tries=1))
    except RuntimeError as error:
        if '429' in str(error):
            _GDELT_THROTTLED.set()   # GDELT blocks for a long while once it throttles; stop asking this run
        raise
    articles = [row for row in (data or {}).get('articles') or [] if norm(name) in norm(row.get('title', ''))]
    facts = [f"News (GDELT): {row.get('title')} — {row.get('domain')}, {str(row.get('seendate', ''))[:8]}" for row in articles[:6]]
    return {'status': 'ok', 'matches': len(articles), 'facts': facts, 'alarms': []}


# ── Charity Commission for England and Wales (scorecard v6, 2026-10-03) ─────────────────────────────
def charity_commission(record, cache, rules, since):
    """A registered charity that is clearly this employer (python/charity_register.py: open data, OGL v3.0)."""
    import charity_register
    from search_first import employer_domain
    entry = charity_register.match(record['inputs'].get('company') or record['name'], record['inputs'].get('location', ''),
                                   employer_domain(record['inputs']))
    if not entry:
        return {'status': 'ok', 'matches': 0, 'facts': [], 'alarms': []}
    fact = (f"Charity Commission for England and Wales: {entry['name']} is registered charity {entry['number']} (registered {entry['registered']})"
            + (f"; income £{entry['income']:,.0f}" if entry.get('income') else '') + (f", {entry['employees']:,} employees" if entry.get('employees') else '')
            + ' in its latest annual return.')
    return {'status': 'ok', 'matches': 1, 'facts': [fact], 'alarms': [], 'url': charity_register.PAGE.format(number=entry['number'])}


# ── openFDA recall enforcement reports (9.36.0) ─────────────────────────────────────────────────────────
# The FDA's recall records for drugs, devices and food, by the recalling firm (api.fda.gov: public domain, open terms, no key
# at this volume). Product-safety facts for makers of medicines, devices and food, which the searches brought unevenly. Only
# records whose firm is the employer by name_matches count ("Acme Inc", never "Acme Respironics"); three requests an employer,
# cached. data.hrsa.gov and echodata.epa.gov were looked at the same day and left alone: their robots.txt turns crawlers away.
_FDA_THROTTLED = threading.Event()
FDA_KINDS = (('drug', 'medicines'), ('device', 'medical devices'), ('food', 'food'))


def fda_recalls(record, cache, rules, since):
    name = clean_name(record['inputs'].get('company') or record['name'])
    employer = norm(name)
    if len(employer) < 6:   # the firm must match by name_matches, so one distinctive word is enough ("Medtronic")
        return {'status': 'skipped: name too short for a firm search'}
    if _FDA_THROTTLED.is_set():
        return {'status': 'skipped: openFDA throttled us earlier in this run'}
    window = f"[{since.replace('-', '')} TO {datetime.date.today().strftime('%Y%m%d')}]"
    facts, matches = [], 0
    for kind, words in FDA_KINDS:
        params = {'search': f'recalling_firm:"{name}" AND report_date:{window}', 'limit': 100, 'sort': 'report_date:desc'}
        try:
            data = cache.get_or(['fda', kind, params['search']], lambda: _get(f'https://api.fda.gov/{kind}/enforcement.json', params, pacer='fda', tries=1))
        except RuntimeError as error:
            if '429' in str(error):
                _FDA_THROTTLED.set()
            raise
        rows = [row for row in (data or {}).get('results') or [] if name_matches(row.get('recalling_firm', ''), employer)]
        if not rows:
            continue
        matches += len(rows)
        classes = {c: sum(1 for row in rows if row.get('classification') == c) for c in ('Class I', 'Class II', 'Class III')}
        line = (f"FDA recall records (openFDA) since {since[:4]}: {len(rows)}{'+' if len(rows) == 100 else ''} for its {words}, "
                f"{classes['Class I']} Class I (a reasonable chance of serious harm or death), {classes['Class II']} Class II, {classes['Class III']} Class III")
        worst = next((row for row in rows if row.get('classification') == 'Class I'), None)
        if worst:
            line += (f"; the latest Class I ({worst.get('report_date', '')[:4]}): {' '.join(str(worst.get('product_description', '')).split())[:110]}: "
                     f"{' '.join(str(worst.get('reason_for_recall', '')).split())[:160]}")
        facts.append(line + '.')
    out = {'status': 'ok', 'matches': matches, 'facts': facts, 'alarms': []}
    if facts:
        out['url'] = 'https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts'
    return out


def _federal_quality(kind, record):
    """One kind of python/federal_quality.py's records for this employer (US federal bulk data, public domain; 9.34.0)."""
    import federal_quality as fq
    from search_first import employer_domain
    name, state = record['inputs'].get('company') or record['name'], employer_state(record)
    if kind == 'colleges':
        found = fq.college(name, state, employer_domain(record['inputs']))
        lines = fq.college_lines(found)
    elif kind == 'hospitals':
        found = fq.matches(kind, name, state, sites=True)
        lines = fq.hospital_lines(found)
        system_name, hospitals = fq.system(name)   # 9.37.0: a health system by AHRQ's list of its hospitals
        if hospitals and len(hospitals) > len(found):
            found, lines = hospitals, fq.system_lines(system_name, hospitals)
        elif len(found) == 1 and found[0]['id'] in (fq.load().get('uncompensated') or {}):
            lines.append(f"AHRQ Compendium of US Health Systems (2023): uncompensated care (charity care and unpaid bills) is "
                         f"{fq.load()['uncompensated'][found[0]['id']] * 100:.1f}% of this hospital's operating expenses.")
    elif kind == 'home_health':   # 9.98.0: CMS home-health quality of patient care stars, by the employer's own name
        found = fq.matches(kind, name, state)
        lines = fq.home_health_lines(found)
    else:
        found, chain = fq.matches(kind, name, state), (fq.load().get('chains') or {}).get(norm(name))
        lines = fq.nursing_home_lines(found, chain)
    result = {'status': 'ok', 'matches': len(found), 'facts': lines, 'alarms': []}
    if lines:
        one = len(found) == 1 or kind not in ('hospitals', 'home_health')
        result['url'] = (fq.PAGES[kind].format(id=found[0]['id']) if found and one else
                         f"https://data.cms.gov/provider-data/dataset/{fq.CMS_DATASETS.get(kind, '4pq5-n9py')}")
    return result


def cms_hospitals(record, cache, rules, since):
    return _federal_quality('hospitals', record)


def cms_nursing_homes(record, cache, rules, since):
    return _federal_quality('nursing_homes', record)


def cms_home_health(record, cache, rules, since):
    return _federal_quality('home_health', record)


def college_scorecard(record, cache, rules, since):
    return _federal_quality('colleges', record)


SOURCES = {'osha': osha, 'whd': whd, 'sec': sec, 'propublica': propublica, 'courtlistener': courtlistener, 'gdelt': gdelt,
           'charity_commission': charity_commission, 'cms_hospitals': cms_hospitals, 'cms_nursing_homes': cms_nursing_homes,
           'cms_home_health': cms_home_health, 'college_scorecard': college_scorecard, 'fda_recalls': fda_recalls}


def check(record, sources, rules, cache, cache_dir):
    """Every enabled source's facts and alarms for one employer; `alarming` when any source raised an alarm."""
    since = (datetime.date.today() - datetime.timedelta(days=365 * rules['years'])).isoformat()
    out = {}
    for source in sources:
        if source == 'propublica' and (out.get('sec') or {}).get('facts'):
            out[source] = {'status': 'ok: a company the SEC lists', 'matches': 0, 'facts': [], 'alarms': []}
            continue
        try:
            if source == 'sec':
                out[source] = sec(record, cache, rules, since, cache_dir)
            else:
                out[source] = SOURCES[source](record, cache, rules, since)
        except Exception as error:  # noqa: BLE001 - one source failing doesn't stop the others
            out[source] = {'status': f'error: {str(error)[:160]}'}
    alarms = [alarm for result in out.values() for alarm in result.get('alarms') or []]
    facts = [fact for result in out.values() for fact in result.get('facts') or []]
    # Each line with the page it comes from (alarms first), for numbered, citable evidence (evidence_section).
    items = [(f'ALERT: {alarm}', result.get('url')) for result in out.values() for alarm in result.get('alarms') or []]
    items += [(fact, result.get('url')) for result in out.values() for fact in result.get('facts') or []]
    return {'sources': out, 'alarms': alarms, 'facts': facts, 'items': items, 'alarming': bool(alarms)}


def evidence_section(result, first_number=None):
    """Public-records facts for the prompt (alarms first). With first_number, a line with its page is a numbered evidence
    item ([n] domain: text <url>, numbered on from the search results) so an answer can cite it."""
    from urllib.parse import urlparse
    lines = ['### Public records (government and nonprofit data)']
    if first_number is None:
        lines += [f'- ALERT: {alarm}' for alarm in result['alarms']]
        lines += [f'- {fact}' for fact in result['facts']]
    else:
        n = first_number
        for text, url in result.get('items') or []:
            if url:
                lines.append(f'[{n}] {urlparse(url).netloc.removeprefix("www.")}: {text} <{url}>')
                n += 1
            else:
                lines.append(f'- {text}')
    if len(lines) == 1:
        lines.append('(nothing found under this name in the public records checked)')
    return '\n'.join(lines)
