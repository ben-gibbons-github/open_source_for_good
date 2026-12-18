"""Identity of employers and of the pages cited for them (the owner, 2026-12-16: "add the new identity test to step 3. Assert that we've gathered the identity fields for every employer and every fact. Also, make
the judge see the whole citation, not just an excerpt").

Why: the item judge rates each stored search result match yes/no from a title, a domain and at most 500 characters of excerpt. A namesake page (another St Luke's, a different EIN, a parent's news) shows its identity in
a header, an address or a registry field, usually beyond those 500 characters, so it was rated "yes" and cited. This module gathers the facts that decide identity, and checks every cited page against them with plain
code (no agent), so a mismatch is caught at the door and by go green; the judge's sheet now also shows the page itself (item_judge.claim).

Tables (lean.sqlite, an audit ledger, never trimmed):
  identity_employer (key PK, name, cities JSON, regions JSON, domains JSON, eins JSON, nlocs, at)    the employer's own identity fields
  identity_source   (key, n, url, verdict, reason, page_sig, at, PRIMARY KEY (key, n))              verdict ok | mismatch | unknown, per stored result

Verdicts: the code only SUSPECTS (a national organisation's headquarters differs from its job locations, so a scripted mismatch alone would pull true sentences: 22 of 23 hits in a 600-employer sample were such
cases); a Haiku reader then decides each suspect from the WHOLE cached page and the employer's identity fields (recheck-claim / recheck-file, agent/workflows/identity_recheck.js).
  ok        the page is on the employer's own website, or names one of the employer's known cities
  unknown   nothing in the page decides it (a rating page without an address, a news item)
  suspect   the page names an EIN the employer's known EINs do not include, or a US address (city, state, ZIP) in a state the employer has no location in, and in none of its cities (at most 3 known states)
  cleared   the reader read the page and found it IS this employer (stays until the page changes)
  mismatch  the reader found it is ANOTHER organisation (a namesake, a parent, a supplier): the result becomes judged NOT a match, so the sentences that cite it are pulled

    bash python/lean/dbc.sh py lean/identity.py build KEY~...            # identity fields of one employer
    bash python/lean/dbc.sh py lean/identity.py check KEY~... N          # verdict of one cited source
    bash python/lean/dbc.sh py lean/identity.py backfill [--limit N]     # fields for every visible employer and a verdict for every source its summaries cite
    bash python/lean/dbc.sh py lean/identity.py audit [--all]            # what go green step 3 asserts (JSON)
    bash python/lean/dbc.sh py lean/identity.py recheck-claim WORKER [--n 10]   # a sheet of suspect sources with the whole page; prints sheet_file / out_file
    bash python/lean/dbc.sh py lean/identity.py recheck-file SHEET OUT          # lines {"key","n","same":true|false,"why"}: cleared / mismatch
    bash python/lean/dbc.sh py lean/identity.py apply [--dry]            # a cited source with verdict mismatch becomes judged NOT a match (item_judge.mark_dead)
"""
import json
import re
import sqlite3
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python' / 'rubric'))

SEARCH_INDEX = ROOT / 'server' / 'cache' / 'search_index.sqlite'
SRC_DB = HERE / 'sourceDatabase.db'
MODEL_VERSION = '5'      # 1 job locations + 1 reader; 2 + the employer's own pages; 3 + an adversarial confirmation reader before a source is judged another organisation, reader prompts that weigh the page above job locations
PAGE_HEAD = 6000          # characters of a cached page the identity check and the judge's sheet read

US_STATES = {'AL': 'alabama', 'AK': 'alaska', 'AZ': 'arizona', 'AR': 'arkansas', 'CA': 'california', 'CO': 'colorado', 'CT': 'connecticut', 'DE': 'delaware', 'FL': 'florida', 'GA': 'georgia', 'HI': 'hawaii',
             'ID': 'idaho', 'IL': 'illinois', 'IN': 'indiana', 'IA': 'iowa', 'KS': 'kansas', 'KY': 'kentucky', 'LA': 'louisiana', 'ME': 'maine', 'MD': 'maryland', 'MA': 'massachusetts', 'MI': 'michigan',
             'MN': 'minnesota', 'MS': 'mississippi', 'MO': 'missouri', 'MT': 'montana', 'NE': 'nebraska', 'NV': 'nevada', 'NH': 'new hampshire', 'NJ': 'new jersey', 'NM': 'new mexico', 'NY': 'new york',
             'NC': 'north carolina', 'ND': 'north dakota', 'OH': 'ohio', 'OK': 'oklahoma', 'OR': 'oregon', 'PA': 'pennsylvania', 'RI': 'rhode island', 'SC': 'south carolina', 'SD': 'south dakota',
             'TN': 'tennessee', 'TX': 'texas', 'UT': 'utah', 'VT': 'vermont', 'VA': 'virginia', 'WA': 'washington', 'WV': 'west virginia', 'WI': 'wisconsin', 'WY': 'wyoming', 'DC': 'district of columbia'}
STATE_BY_NAME = {v: k for k, v in US_STATES.items()}
ADDR_ZIP = re.compile(r"([A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]+){0,3}),\s*([A-Z]{2})\s+(\d{5})(?:-\d{4})?\b")
STRUCT_PLACE = re.compile(r"(?:based in|headquartered in|headquarters in|located in|facility state|state:|hq:?)\s+(?:[A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]+){0,3},?\s+)?(Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming)\b", re.I)
CITY_ST = re.compile(r"\b([A-Z][a-z][A-Za-z.'\-]+(?: [A-Z][a-z]+){0,2}),\s*([A-Z]{2})\b(?!\s*\d)")
AMBIGUOUS_ST = {'MD', 'DO', 'RN', 'LP', 'PC', 'LLC'}      # credentials as well as states (Dr. Smith, MD)
EIN_LABELLED = re.compile(r'(?:\bEIN\b|Employer Identification(?: Number)?|Tax ID)\D{0,25}(\d{2}-\d{7})', re.I)
EIN_BARE = re.compile(r'\b(\d{2}-\d{7})\b')
REGISTRY = ('propublica.org', 'causeiq.com', 'guidestar.org', 'charitynavigator.org', 'philanthropy.org', 'irs.gov', 'candid.org', 'intellispect.com', 'instrumentl.com', 'cause iq')


_LC = {'c': None}


def _exec(c, sql, args=()):
    """A write that waits for the daemon's and the writer pools' short locks instead of failing (database is locked): 40 tries, 2 s apart. A failed try rolls the connection back first: in WAL mode a connection that holds an old read snapshot is refused at once (SQLITE_BUSY_SNAPSHOT) and would otherwise retry forever holding its locks (2026-12-16: dozens of identity calls stuck for half an hour)."""
    for i in range(40):
        try:
            return c.execute(sql, args)
        except sqlite3.OperationalError as e:
            if 'locked' not in str(e) and 'busy' not in str(e):
                raise
            try:
                c.rollback()
            except sqlite3.Error:
                pass
            time.sleep(2)
    return c.execute(sql, args)


def _commit(c):
    for i in range(40):
        try:
            return c.commit()
        except sqlite3.OperationalError as e:
            if 'locked' not in str(e) and 'busy' not in str(e):
                raise
            time.sleep(2)
    return c.commit()


def _lean():
    # ONE connection per process (2026-12-16): the build/check/refresh loops read with open cursors while they write; two connections to the same file blocked each other (database is locked)
    if _LC['c'] is not None:
        return _LC['c']
    import lean_db as L
    c = L.connect()
    _LC['c'] = c
    c.execute('PRAGMA busy_timeout=180000')      # the writer pools hold short write locks all day
    c.execute('CREATE TABLE IF NOT EXISTS identity_employer (key TEXT PRIMARY KEY, name TEXT, cities TEXT, regions TEXT, domains TEXT, eins TEXT, nlocs INTEGER, at REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS identity_source (key TEXT NOT NULL, n INTEGER NOT NULL, url TEXT, verdict TEXT NOT NULL, reason TEXT, page_sig TEXT, at REAL, PRIMARY KEY (key, n))')
    return c


_SI = {'c': None}


def _search_index():
    if _SI['c'] is None:
        _SI['c'] = sqlite3.connect(f'file:{SEARCH_INDEX}?mode=ro', uri=True, timeout=60)
    return _SI['c']


def _server():
    import lean_db as L
    return sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)


def _host(u):
    return re.sub(r'^www\.', '', re.sub(r'^https?://([^/]+).*$', r'\1', str(u or '').lower()))


def _parse_locations(locs):
    cities, regions = set(), set()
    for s in locs:
        s = str(s or '').strip()
        m = re.match(r"^([^,]{2,40}),\s*([A-Za-z .]{2,30})$", s)
        if not m:
            continue
        city, reg = m.group(1).strip().lower(), m.group(2).strip()
        code = reg.upper() if reg.upper() in US_STATES else STATE_BY_NAME.get(reg.lower())
        if code:
            regions.add(code)
            cities.add(city)
        else:
            cities.add(city)       # a non-US place: kept as a city name for the "names one of its cities" test
    return cities, regions


def page_text(url):
    """The cached visible text of a page (sourceDatabase.db), '' when it was never cached."""
    try:
        c = sqlite3.connect(f'file:{SRC_DB}?mode=ro', uri=True, timeout=60)
        try:
            row = c.execute('SELECT title, text FROM pages WHERE url = ? AND outcome = ?', (url, 'cached')).fetchone()
        finally:
            c.close()
        if not row:
            return ''
        body = zlib.decompress(row[1]).decode('utf-8', 'replace') if row[1] else ''
        return ((row[0] or '') + ' | ' + body)[:PAGE_HEAD]
    except Exception:
        return ''


def build(key, write=True):
    """The employer's identity fields (places from its job locations, its own domain, its EINs)."""
    name, locs = key, []
    try:
        row = _search_index().execute('SELECT name, locations FROM employers WHERE employer_key = ?', (key,)).fetchone()
        if row:
            name, locs = row[0], json.loads(row[1] or '[]')
    except Exception:
        pass
    cities, regions = _parse_locations(locs)
    domains = set()
    try:
        r = _server().execute('SELECT website FROM employer_context WHERE employer_key = ?', (key,)).fetchone()
        if r and r[0]:
            domains.add(_host(r[0]))
    except Exception:
        pass
    own_places = set()
    own_regions = set()
    try:      # v2 (2026-12-16): the employer's OWN pages are the best identity evidence: the domains of the sources its summaries attribute to "its own website", and the addresses printed on those pages (a national
        # organisation's headquarters is not where it hires, which made most scripted flags false)
        import evidence as EV
        sr = _server().execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        byn = {int(x.get('n') or 0): x for x in EV.items(key)}
        for t in (sr or ()):
            for sent in re.split(r'(?<=[.!?])\s+(?=[A-Z])', t or ''):
                if re.search(r"\b(?:its|the (?:company|employer|organi[sz]ation|firm|group|school|district|hospital|agency)'?s?|their) own (?:web ?site|about page|careers page|page|site)\b", sent, re.I):
                    for n in re.findall(r'\[(\d+)\]', sent):
                        u = str((byn.get(int(n)) or {}).get('url') or '')
                        if u and not any(g in _host(u) for g in ('indeed.', 'glassdoor.', 'linkedin.', 'facebook.', 'zoominfo', 'wikipedia')):
                            domains.add(_host(u))
        for x in byn.values():
            if _host(str(x.get('url') or '')) in domains:
                txt = page_text(str(x.get('url') or ''))
                for cty, st, z in ADDR_ZIP.findall(txt):
                    if st in US_STATES:
                        own_regions.add(st)
                        own_places.add(cty.lower())
    except Exception:
        pass
    cities |= own_places
    regions |= own_regions
    eins = {}
    try:
        import evidence as EV
        for x in EV.items(key):
            u = str(x.get('url') or '')
            dom = _host(u)
            t = ' '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))
            labelled = set(EIN_LABELLED.findall(t))
            if not labelled and any(g in dom for g in REGISTRY):
                labelled = set(EIN_BARE.findall(t))
            for e in labelled:
                eins.setdefault(e, set()).add(dom)
    except Exception:
        pass
    # an EIN counts as the employer's when two different sites give it, or one of them is the employer's own website
    ein_set = sorted(e for e, doms in eins.items() if len(doms) >= 2 or (doms & domains))
    out = {'key': key, 'name': name, 'cities': sorted(cities), 'regions': sorted(regions), 'domains': sorted(d for d in domains if d), 'eins': ein_set, 'nlocs': len(locs), 'v': 2}
    if write:
        c = _lean()
        _exec(c, 'INSERT OR REPLACE INTO identity_employer (key, name, cities, regions, domains, eins, nlocs, at) VALUES (?,?,?,?,?,?,?,?)',
                  (key, name, json.dumps(out['cities']), json.dumps(out['regions']), json.dumps(out['domains']), json.dumps(out['eins']), out['nlocs'], time.time()))
        _commit(c)
    return out


def employer(key):
    c = _lean()
    r = c.execute('SELECT name, cities, regions, domains, eins, nlocs FROM identity_employer WHERE key = ?', (key,)).fetchone()
    if not r:
        return build(key)
    return {'key': key, 'name': r[0], 'cities': json.loads(r[1] or '[]'), 'regions': json.loads(r[2] or '[]'), 'domains': json.loads(r[3] or '[]'), 'eins': json.loads(r[4] or '[]'), 'nlocs': r[5]}


def verdict_of(emp, item, text=None):
    """(verdict, reason) of one stored result against the employer's identity fields."""
    url = str(item.get('url') or '')
    dom = _host(url)
    if any(dom == d or dom.endswith('.' + d) for d in emp['domains'] if d):
        return 'ok', 'the employer\'s own website'
    text = text if text is not None else (page_text(url) or ' '.join(str(item.get(f) or '') for f in ('title', 'excerpt', 'passage')))
    low = text.lower()
    page_eins = set(EIN_LABELLED.findall(text)) or (set(EIN_BARE.findall(text[:2500])) if any(g in dom for g in REGISTRY) else set())
    if emp['eins'] and page_eins and not (page_eins & set(emp['eins'])):
        return 'mismatch_pending', f'the page is for EIN {sorted(page_eins)[0]}, the employer\'s known EIN is {emp["eins"][0]} (a registry number is strong evidence: the confirmation reader decides)'
    addrs = [(c.lower(), s) for c, s, z in ADDR_ZIP.findall(text) if s in US_STATES]
    if addrs and emp['regions'] and len(emp['regions']) <= 3:
        states = {s for _, s in addrs}
        if not (states & set(emp['regions'])) and not any(c in set(emp['cities']) for c, _ in addrs):
            return 'suspect', f'the page\'s address is in {sorted(states)[0]} ({addrs[0][0]}), the employer is in {",".join(emp["regions"])}'
    if emp['regions'] and len(emp['regions']) <= 3 and not addrs:      # v4: places printed without a ZIP (a directory profile 'based in Lincoln, Nebraska', 'facility state New Jersey', 'Lancaster, PA' twice)
        head = text[:2500]
        states = {STATE_BY_NAME.get(m.lower()) for m in STRUCT_PLACE.findall(head)}
        weak = {}
        for cty, st in CITY_ST.findall(head):
            if st in US_STATES and st not in AMBIGUOUS_ST:
                weak[st] = weak.get(st, 0) + 1
        states |= {st for st, k in weak.items() if k >= 2}
        states.discard(None)
        if states and not (states & set(emp['regions'])) and not any(c and len(c) > 3 and c in low for c in emp['cities']):
            return 'suspect', f'the page names a place in {sorted(states)[0]} (no ZIP), the employer is in {",".join(emp["regions"])}'
    if not emp['regions'] and emp['cities'] and not addrs:      # v5: an employer with no US place, a page that names a US city and state twice (Edwardsville, IL) or a structured US place
        head5 = text[:2500]
        us = {STATE_BY_NAME.get(m.lower()) for m in STRUCT_PLACE.findall(head5)}
        cnt = {}
        for cty, st in CITY_ST.findall(head5):
            if st in US_STATES and st not in AMBIGUOUS_ST:
                cnt[st] = cnt.get(st, 0) + 1
        us |= {st for st, k in cnt.items() if k >= 2}
        us.discard(None)
        if us and not any(c and len(c) > 3 and c in low for c in emp['cities']):
            return 'suspect', f'the page names a US place ({sorted(us)[0]}), the employer\'s known places are {", ".join(emp["cities"][:3])} (no US state)'
    if addrs and not emp['regions'] and emp['cities']:      # the employer's places are all outside the US (no state), yet the page prints a US address
        return 'suspect', f'the page\'s address is in the US ({addrs[0][1]}), the employer\'s known places are {", ".join(emp["cities"][:3])}'
    if any(c and len(c) > 3 and c in low for c in emp['cities']):
        return 'ok', 'the page names one of the employer\'s cities'
    return 'unknown', ''


def check(key, n, emp=None, write=True):
    import evidence as EV
    emp = emp or employer(key)
    it = next((x for x in EV.items(key) if int(x.get('n') or 0) == int(n)), None)
    if it is None:      # a citation of a result that is not (or no longer) a valid stored source: step 3's invalid-source checks own that; here it only needs a row
        if write:
            c = _lean()
            _exec(c, 'INSERT OR REPLACE INTO identity_source (key, n, url, verdict, reason, page_sig, at) VALUES (?,?,?,?,?,?,?)', (key, int(n), '', 'unknown', 'no such valid stored result', '', time.time()))
            _commit(c)
        return ('unknown', 'no such valid stored result')
    url = str(it.get('url') or '')
    text = page_text(url)
    sig = f'{len(text)}:{hash(text[:400]) & 0xffffffff:x}'
    v, why = verdict_of(emp, it, text or None)
    if write:
        c = _lean()
        old = c.execute('SELECT verdict, reason, page_sig FROM identity_source WHERE key = ? AND n = ?', (key, int(n))).fetchone()
        if old and old[0] in ('cleared', 'mismatch') and old[2] == sig:      # a reader's decision stands until the page changes
            return old[0], old[1]
        _exec(c, 'INSERT OR REPLACE INTO identity_source (key, n, url, verdict, reason, page_sig, at) VALUES (?,?,?,?,?,?,?)', (key, int(n), url, v, why, sig, time.time()))
        _commit(c)
    return v, why


def cited(summaries):
    return sorted({int(n) for s in summaries for n in re.findall(r'\[(\d+)\]', s or '')})


def visible_summaries(limit=None):
    """[(key, [impact, qol, org])] of the published (not hidden) employers that have summaries."""
    import lean_db as L
    vis = set(L.visible_grades())
    s = _server()
    rows = s.execute("SELECT employer_key, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE ai_summary != '' OR ai_impact_summary != '' OR employee_qol_summary != ''").fetchall()
    out = [(k, [a, b, c]) for k, a, b, c in rows if k in vis]
    return out[:limit] if limit else out


def backfill(limit=None, keys=None, quiet=False):
    """Fields for every employer and a verdict for every source its summaries cite (only what is missing or whose page changed)."""
    c = _lean()
    have_e = {k for (k,) in c.execute('SELECT key FROM identity_employer')}
    have_s = {(k, n): sig for k, n, sig in c.execute('SELECT key, n, page_sig FROM identity_source')}
    done_e = done_s = 0
    rows = visible_summaries()
    if keys:
        rows = [r for r in rows if r[0] in keys]
    for key, sums in rows[:limit] if limit else rows:
        emp = employer(key) if key in have_e else build(key)
        if key not in have_e:
            done_e += 1
        for n in cited(sums):
            if (key, n) not in have_s:
                check(key, n, emp)
                done_s += 1
    if not quiet:
        print(json.dumps({'employers_built': done_e, 'sources_checked': done_s}))
    return done_e, done_s


def audit(deep=False):
    """What go green step 3 asserts: every published employer has its identity fields, every source its summaries cite has a verdict, and no cited source is a mismatch (a cited mismatch is pulled by `apply`)."""
    c = _lean()
    have_e = {k for (k,) in c.execute('SELECT key FROM identity_employer')}
    have_s = {}
    stale_rows = {}
    for k, n, v, why, at in c.execute('SELECT key, n, verdict, reason, at FROM identity_source'):
        have_s[(k, n)] = (v, why)
        if v not in ('mismatch', 'mismatch_pending') and (at or 0) < V4_AT:      # a verdict made under an older model version (a reader's mismatch decision stands)
            stale_rows[(k, n)] = True
    no_fields, no_verdict, mismatch, suspect = [], [], [], []
    n_emp = n_cites = 0
    for key, sums in visible_summaries():
        n_emp += 1
        if key not in have_e:
            no_fields.append(key)
        for n in cited(sums):
            n_cites += 1
            r = have_s.get((key, n))
            if r is None:
                no_verdict.append(f'{key} [{n}]')
            elif r[0] == 'mismatch':
                mismatch.append(f'{key} [{n}]: {r[1]}')
            elif r[0] in ('suspect', 'mismatch_pending'):
                suspect.append(f'{key} [{n}]: {r[1]}')
    n_stale = sum(1 for key, sums in visible_summaries() for n in cited(sums) if (key, n) in stale_rows)
    return {'employers': n_emp, 'citations': n_cites, 'staleModel': n_stale, 'noFields': len(no_fields), 'noVerdict': len(no_verdict), 'mismatch': len(mismatch), 'suspect': len(suspect),
            'examples': {'noFields': no_fields[:5], 'noVerdict': no_verdict[:5], 'mismatch': mismatch[:8], 'suspect': suspect[:8]}}


def door_verdict(key, n):
    """The identity verdict a submission is judged by (vet.sentence_problems): the stored one, else computed now and stored. 'suspect' and 'mismatch' stop a NEW sentence that cites the source."""
    try:
        c = _lean()
        r = c.execute('SELECT verdict FROM identity_source WHERE key = ? AND n = ?', (key, int(n))).fetchone()
        if r:
            return r[0]
        return check(key, int(n))[0]
    except Exception:
        return 'unknown'      # an identity check that cannot run never blocks a submission


def unusable_numbers(key):
    """The source numbers of an employer that a NEW sentence may not cite: verdict suspect, mismatch_pending or mismatch (read from the table; never computes)."""
    try:
        c = _lean()
        return {int(n) for (n,) in c.execute("SELECT n FROM identity_source WHERE key = ? AND verdict IN ('suspect', 'mismatch_pending', 'mismatch')", (key,))}
    except Exception:
        return set()


TTL = 60 * 60


def _claims():
    c = _lean()
    c.execute('CREATE TABLE IF NOT EXISTS identity_claims (key TEXT NOT NULL, n INTEGER NOT NULL, sheet TEXT, at REAL, PRIMARY KEY (key, n))')
    return c


RELAXED_NOTE = 'Answer same=false ONLY when the page itself shows it is another organisation (a different address AND nothing linking it to this employer, a different registry number, a different parent). Answer same=true when the page is about this employer (or its own branch) or when the only difference is where jobs are posted. Give a short why naming what on the page decided it.'
STRICT_NOTE = 'Answer same=true when the page is about this employer (or its own branch or site), same=false when it is about another organisation, including a parent, group, network or umbrella body the page describes as a separate entity from this employer, and the page does NOT also show it is this employer own page. A national organisation with a headquarters in another state is still the same organisation. Give a short why naming what on the page decided it.'


def recheck_claim(worker, n=10):
    """A sheet of up to n suspect sources that a summary cites, each with the employer's identity fields and the WHOLE cached page (up to PAGE_HEAD characters), leased for TTL."""
    import evidence as EV
    c = _claims()
    now = time.time()
    busy = {(k, i) for k, i in c.execute('SELECT key, n FROM identity_claims WHERE at > ?', (now - TTL,))}
    cites = {k: set(cited(sums)) for k, sums in visible_summaries()}
    picks = [(k, i, u, why) for k, i, u, why in c.execute("SELECT key, n, url, reason FROM identity_source WHERE verdict = 'suspect' ORDER BY key, n") if (k, i) not in busy and i in cites.get(k, ())][:n]
    if not picks:
        return None
    sid = f'id{int(now)}-{worker}'
    writes = []      # the lease rows are written in ONE short transaction after the slow work (reading pages, building profiles): a claim that wrote first held the database's single write lock for a minute
    lines = ['IDENTITY CHECK. For each source below decide whether the page is about THIS employer (the one named and located in its EMPLOYER FACTS), or about ANOTHER organisation: a namesake in another place, a parent, a subsidiary, a supplier, a partner, a different registered entity. Read the page text (it is the whole cached page, not a snippet).',
             'The EMPLOYER FACTS are only a weak prior: job locations come from job postings and are often wrong or incomplete (a national organisation is hired for in many states, an employer may be listed under the wrong state). Weigh the PAGE first: its own name, address, registry number, website and what it says it does. A national organisation is still the same organisation when its page shows a headquarters in another state; a branch or sister site of a DIFFERENT organisation with the same name is not. '+ ((HERE / 'work' / 'identity_strict.on').exists() and STRICT_NOTE or RELAXED_NOTE),
             'OUTPUT: write the out file, one JSON line per source: {"key": "<key>", "n": <n>, "same": true|false, "why": "<what on the page decided it>"}. Then run the recheck-file command below.', '']
    for k, i, u, why in picks:
        emp = employer(k)
        it = next((x for x in EV.items(k) if int(x.get('n') or 0) == int(i)), {})
        writes.append(('INSERT OR REPLACE INTO identity_claims (key, n, sheet, at) VALUES (?,?,?,?)', (k, int(i), sid, now)))
        text = page_text(u) or re.sub(r'\s+', ' ', str(it.get('excerpt') or it.get('passage') or ''))
        lines.append(f"## {k} | {i}\nEMPLOYER FACTS: name {emp['name']}; job locations {', '.join(emp['cities']) or 'unknown'} ({', '.join(emp['regions']) or 'no US state'}); own website {', '.join(emp['domains']) or 'unknown'}; known EIN {', '.join(emp['eins']) or 'unknown'}\nWHY FLAGGED: {why}\nSOURCE: {u}\nTITLE: {str(it.get('title') or '')[:200]}\nPAGE: {text}\n")
    for sql, args in writes:
        _exec(c, sql, args)
    _commit(c)
    path = HERE / 'work' / f'{sid}.md'
    path.parent.mkdir(exist_ok=True)
    path.write_text('\n'.join(lines))
    out = HERE / 'work' / f'{sid}.jsonl'
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(out), 'count': len(picks),
            'file_command': f'bash python/lean/dbc.sh py lean/identity.py recheck-file {sid} {out}'}


def recheck_file(sheet, path):
    c = _claims()
    mine = {(k, int(i)) for k, i in c.execute('SELECT key, n FROM identity_claims WHERE sheet = ?', (sheet,))}
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            v = json.loads(line)
            k, i = str(v['key']), int(v['n'])
            assert (k, i) in mine, 'not on this sheet'
            assert isinstance(v['same'], bool), '"same" must be true or false'
            why = str(v.get('why') or '').strip()
            assert len(why) >= 12, '"why" must say what on the page decided it'
        except Exception as e:
            bad.append(f'{line[:60]}: {e}')
            continue
        row = c.execute('SELECT page_sig FROM identity_source WHERE key = ? AND n = ?', (k, i)).fetchone()
        _exec(c, 'UPDATE identity_source SET verdict = ?, reason = ?, at = ? WHERE key = ? AND n = ?', ('cleared' if v['same'] else 'mismatch_pending', why[:300], time.time(), k, i))      # a first reader's another-organisation answer is only pending: a second, adversarial reader must confirm it (confirm-claim)
        _exec(c, 'DELETE FROM identity_claims WHERE key = ? AND n = ?', (k, i))
        stored += 1
    _commit(c)
    left = c.execute('SELECT COUNT(*) FROM identity_claims WHERE sheet = ?', (sheet,)).fetchone()[0]
    print(f'stored {stored} decisions; {left} of the sheet still unanswered' + (f'; REJECTED: ' + ' | '.join(bad[:6]) if bad else ''))


def confirm_claim(worker, n=10):
    """A sheet of sources a first reader found to be ANOTHER organisation (mismatch_pending), for a second reader whose job is to try to show that the page IS the employer; only when that fails is the source judged not a match."""
    import evidence as EV
    c = _claims()
    now = time.time()
    busy = {(k, i) for k, i in c.execute('SELECT key, n FROM identity_claims WHERE at > ?', (now - TTL,))}
    picks = [(k, i, u, why) for k, i, u, why in c.execute("SELECT key, n, url, reason FROM identity_source WHERE verdict = 'mismatch_pending' ORDER BY key, n") if (k, i) not in busy][:n]
    if not picks:
        return None
    sid = f'ic{int(now)}-{worker}'
    writes = []      # the lease rows are written in ONE short transaction after the slow work (reading pages, building profiles): a claim that wrote first held the database's single write lock for a minute
    lines = ['CONFIRMATION. A first reader decided that each source below is about ANOTHER organisation than the employer. A wrong "another organisation" verdict removes true sentences from the site, so YOUR job is to try to show the first reader was wrong.',
             "Look for ANY link between the page and the employer: its own name, a matching address or phone, a shared registry number, the same website, a parent or subsidiary relationship, the same programme. The job locations in EMPLOYER FACTS are only a weak prior (jobs are posted all over the country, and are sometimes filed under the wrong state). You may use WebSearch to check whether the employer has a site, headquarters or branch at the page's address.",
             'Answer same=true when you find a link (say what it is), same=false ONLY when the page is clearly another organisation and nothing links the two. Do not answer same=false merely because the page is in another state.',
             'OUTPUT: write the out file, one JSON line per source: {"key": "<key>", "n": <n>, "same": true|false, "why": "<the link you found, or why there is none>"}. Then run the confirm-file command below.', '']
    for k, i, u, why in picks:
        emp = employer(k)
        it = next((x for x in EV.items(k) if int(x.get('n') or 0) == int(i)), {})
        writes.append(('INSERT OR REPLACE INTO identity_claims (key, n, sheet, at) VALUES (?,?,?,?)', (k, int(i), sid, now)))
        text = page_text(u) or re.sub(r'\s+', ' ', str(it.get('excerpt') or it.get('passage') or ''))
        lines.append(f"## {k} | {i}\nEMPLOYER FACTS: name {emp['name']}; job locations {', '.join(emp['cities']) or 'unknown'} ({', '.join(emp['regions']) or 'no US state'}); own website {', '.join(emp['domains']) or 'unknown'}; known EIN {', '.join(emp['eins']) or 'unknown'}\nFIRST READER SAID: {why}\nSOURCE: {u}\nTITLE: {str(it.get('title') or '')[:200]}\nPAGE: {text}\n")
    for sql, args in writes:
        _exec(c, sql, args)
    _commit(c)
    path = HERE / 'work' / f'{sid}.md'
    path.write_text('\n'.join(lines))
    out = HERE / 'work' / f'{sid}.jsonl'
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(out), 'count': len(picks), 'file_command': f'bash python/lean/dbc.sh py lean/identity.py confirm-file {sid} {out}'}


def confirm_file(sheet, path):
    c = _claims()
    mine = {(k, int(i)) for k, i in c.execute('SELECT key, n FROM identity_claims WHERE sheet = ?', (sheet,))}
    stored, bad, restored = 0, [], 0
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            v = json.loads(line)
            k, i = str(v['key']), int(v['n'])
            assert (k, i) in mine, 'not on this sheet'
            assert isinstance(v['same'], bool), '"same" must be true or false'
            why = str(v.get('why') or '').strip()
            assert len(why) >= 12, '"why" must say what decided it'
        except Exception as e:
            bad.append(f'{line[:60]}: {e}')
            continue
        _exec(c, 'UPDATE identity_source SET verdict = ?, reason = ?, at = ? WHERE key = ? AND n = ?', ('cleared' if v['same'] else 'mismatch', ('CONFIRMED: ' if not v['same'] else '') + why[:290], time.time(), k, i))
        _commit(c)      # item_judge writes through its OWN connection: this one must not hold an uncommitted write while it does (that was a self-deadlock that stalled every identity call)
        if v['same']:      # refuted: a source an earlier pass already judged not a match goes back to a plain match
            try:
                import item_judge as IJ
                row = c.execute('SELECT match, sheet FROM item_ratings WHERE key = ? AND n = ?', (k, i)).fetchone()
                if row and row[0] == 0 and row[1] in ('identity', 'identity-confirm'):
                    IJ.rate(k, i, True, importance=5, critical=False, sheet='identity-restore')
                    restored += 1
            except Exception:
                pass
        _exec(c, 'DELETE FROM identity_claims WHERE key = ? AND n = ?', (k, i))
        stored += 1
    _commit(c)
    left = c.execute('SELECT COUNT(*) FROM identity_claims WHERE sheet = ?', (sheet,)).fetchone()[0]
    print(f'stored {stored} confirmations ({restored} restored to a match); {left} of the sheet still unanswered' + (f'; REJECTED: ' + ' | '.join(bad[:6]) if bad else ''))


def reconfirm_existing():
    """The sources judged another organisation by ONE reader before the confirmation stage existed go back to pending, so the second reader reviews them (the ones it refutes are restored to a match)."""
    c = _lean()
    n = c.execute("UPDATE identity_source SET verdict = 'mismatch_pending' WHERE verdict = 'mismatch' AND reason NOT LIKE 'CONFIRMED:%'").rowcount
    _commit(c)
    return n


def apply(dry=False):
    """A cited source whose verdict is mismatch becomes judged NOT a match (item_judge.mark_dead): the existing pull of sentences that cite a relevant-no source then removes the sentence."""
    c = _lean()
    pairs = [(k, n) for k, n in c.execute("SELECT key, n FROM identity_source WHERE verdict = 'mismatch'")]
    if not dry and pairs:
        import item_judge as IJ
        IJ.mark_dead(pairs, sheet='identity')
    return len(pairs)


def _name_tokens(name):
    stop = {'the', 'of', 'and', 'inc', 'llc', 'ltd', 'co', 'corp', 'company', 'for', 'a', 'an', 'in', 'at', 'gmbh', 'ag', 'sa', 'sas', 'pc', 'lp', 'ab', 'as', 'oy'}
    return [t for t in re.findall(r"[a-z0-9]+", str(name or '').lower()) if t not in stop and len(t) > 1]


def analyze():
    """Mismatch rate of the reader-decided suspects by simple features (what the reader cleared vs found to be another organisation): the basis for narrowing the scripted flag and ranking the reader's work."""
    c = _lean()
    rows = c.execute("SELECT s.key, s.n, s.url, s.verdict, s.reason, e.regions, e.cities, e.nlocs, e.name FROM identity_source s JOIN identity_employer e ON e.key = s.key WHERE s.verdict IN ('cleared', 'mismatch')").fetchall()
    feats = {}
    def bump(name, val, bad):
        d = feats.setdefault(name, {}).setdefault(str(val), [0, 0])
        d[0] += 1
        d[1] += 1 if bad else 0
    for k, n, url, v, why, regions, cities, nlocs, name in rows:
        bad = v == 'mismatch'
        regs = json.loads(regions or '[]')
        text = page_text(url)
        low = text.lower()
        toks = _name_tokens(name)
        hit = sum(1 for t in toks if t in low)
        frac = (hit / len(toks)) if toks else 0
        bump('domain_type', _domain_type(url), bad)
        bump('n_regions', min(len(regs), 4), bad)
        bump('nlocs', '1-2' if nlocs <= 2 else '3-5' if nlocs <= 5 else '6+', bad)
        bump('name_tokens_in_page', 'all' if frac == 1 else 'most' if frac >= 0.6 else 'some' if frac > 0 else 'none', bad)
        bump('n_name_tokens', min(len(toks), 5), bad)
        bump('has_ein_reason', 'EIN' in str(why) or 'ein' in str(why)[:30].lower(), bad)
        bump('page_len', 'none' if not text else '<1500' if len(text) < 1500 else '<4000' if len(text) < 4000 else 'long', bad)
    out = {f: {v: {'n': a, 'mismatch': b, 'rate': round(b / a, 2)} for v, (a, b) in vals.items()} for f, vals in feats.items()}
    out['decided'] = len(rows)
    return out


V2_AT = 1797446372.0      # profiles built before this moment are version 1 (job locations only): refresh() rebuilds them with the employer's own pages


def refresh(budget=500):
    """Rebuilds every visible employer's profile with the v2 evidence (its own site's addresses), then re-evaluates the scripted verdicts of its cited sources (a reader's cleared / mismatch decision is kept). Stops after budget seconds; run again until it says done."""
    c = _lean()
    t0 = time.time()
    old = {k for (k,) in c.execute('SELECT key FROM identity_employer WHERE at < ?', (V2_AT,))}
    done = changed = 0
    for key, sums in visible_summaries():
        if key not in old:
            continue
        if time.time() - t0 > budget:
            break
        emp = build(key)
        for n in cited(sums):
            before = c.execute('SELECT verdict FROM identity_source WHERE key = ? AND n = ?', (key, n)).fetchone()
            if before and before[0] in ('cleared', 'mismatch'):
                continue
            v, _ = check(key, n, emp)
            if before and before[0] != v:
                changed += 1
        done += 1
    left = len(old) - done
    return {'rebuilt': done, 'verdictsChanged': changed, 'left': left}


V4_AT = 1797453488.0      # verdicts made before this moment are from the v1-v3 rules: reeval() recomputes them with the v4 rules (structured places, an EIN conflict)


def reeval(budget=450):
    """Recomputes the scripted verdict of every cited source whose row is older than V4_AT with the v4 rules (a reader's mismatch is kept; a source a reader CLEARED whose page names an EIN that conflicts with the employer's known EIN goes to
    the confirmation reader). Stops after budget seconds; run again until it says left 0."""
    c = _lean()
    t0 = time.time()
    rows = {}
    for k, n, v, at in c.execute('SELECT key, n, verdict, at FROM identity_source WHERE at < ?', (V4_AT,)).fetchall():
        rows.setdefault(k, {})[n] = v
    done = changed = 0
    for key, sums in visible_summaries():
        if key not in rows:
            continue
        if time.time() - t0 > budget:
            break
        emp = employer(key)
        import evidence as EV
        byn = {int(x.get('n') or 0): x for x in EV.items(key)}
        for n in cited(sums):
            old = rows[key].get(n)
            if old is None or old in ('mismatch', 'mismatch_pending'):
                continue
            it = byn.get(n)
            if it is None:      # the cited result is not (or no longer) a valid stored source: nothing to recompute, the row only needs the current model stamp
                _exec(c, 'UPDATE identity_source SET at = ? WHERE key = ? AND n = ?', (time.time(), key, n))
                continue
            if old == 'cleared':
                v, why = verdict_of(emp, it)
                if v == 'mismatch_pending':
                    _exec(c, "UPDATE identity_source SET verdict = 'mismatch_pending', reason = ?, at = ? WHERE key = ? AND n = ?", (why[:300], time.time(), key, n))
                    changed += 1
                else:
                    _exec(c, 'UPDATE identity_source SET at = ? WHERE key = ? AND n = ?', (time.time(), key, n))
                continue
            v, _ = check(key, n, emp)
            if v != old:
                changed += 1
        _commit(c)
        done += 1
    left = len({k for k in rows}) - done
    return {'employers': done, 'verdictsChanged': changed, 'left': left}


def screen_queue(n=2000, types=('rating', 'directory', 'registry'), skip_own=False, everything=False):
    """The screening stage (v5): sensitive citations whose page showed no identity evidence ('unknown') on the namesake-prone page types (rating, directory, registry pages) go to the first reader, highest risk first, n per run. A page type the readers
    find clean costs one reading; a namesake is found. The queue is capped per run so it never starves the batch pipeline."""
    c = _lean()
    rows = []
    unknown = {(k, i): u for k, i, u in c.execute("SELECT key, n, url FROM identity_source WHERE verdict = 'unknown' AND url != ''")}
    order = {t: j for j, t in enumerate(types)}
    for key, sums in visible_summaries():
        for text in sums:
            for sent in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text or ''):
                if not everything and not SENSITIVE.search(sent):
                    continue
                for nn in {int(x) for x in re.findall(r'\[(\d+)\]', sent)}:
                    u = unknown.get((key, nn))
                    if u:
                        t = _domain_type(u)
                        if t in order and skip_own:      # a parent / subsidiary / network page on a third-party site: the employer's own domains are not screened
                            doms = (employer(key).get('domains') or [])
                            if any(d and d in _host(u) for d in doms):
                                continue
                        if t in order:
                            rows.append((order[t], key, nn))
    rows = sorted(set(rows))[:n]
    for _, key, nn in rows:
        _exec(c, "UPDATE identity_source SET verdict = 'suspect', reason = 'screening: a sensitive citation on a namesake-prone page type whose page shows no identity evidence' WHERE key = ? AND n = ? AND verdict = 'unknown'", (key, nn))
    _commit(c)
    return {'queued': len(rows)}


def _stub():
    return None


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# Measurement (the owner, 2026-12-16: "optimize the health, speed, and accuracy of the new entity verification model ... catch as many real wrong citations as possible while minimizing false positives").
# audit-claim draws a stratified sample of CITED sources (flagged-then-mismatch, flagged-then-cleared, unflagged but sensitive, unflagged other) and gives each to TWO different readers (identity_audit.js) with the
# stricter answer set same = true | false | "unclear". audit-report turns the answers into precision (of the sources found to be another organisation, how many do two independent readers confirm) and
# recall (of the sources nobody flagged, how many do two independent readers find to be another organisation: the misses), per stratum and per page type.
SENSITIVE = re.compile(r'\b(lawsuit|sued|settle\w*|fined?|penalt\w+|investigat\w+|violat\w+|breach\w*|layoffs?|laid off|death|died|injur\w+|discriminat\w+|harass\w+|recall\w*|convict\w+|charged|rating|out of 5|reviews?|revenue|employees|founded|owned|accredit\w+)\b', re.I)


def _audit_tables():
    c = _lean()
    c.execute('CREATE TABLE IF NOT EXISTS identity_audit (key TEXT NOT NULL, n INTEGER NOT NULL, stratum TEXT NOT NULL, verdict_then TEXT, slot INTEGER NOT NULL, sheet TEXT, same TEXT, why TEXT, worker TEXT, at REAL, PRIMARY KEY (key, n, slot))')
    if 'model' not in [r[1] for r in c.execute('PRAGMA table_info(identity_audit)').fetchall()]:      # the model version the sampled verdict was made under (rows drawn before 2026-12-16 evening: version 2)
        _exec(c, "ALTER TABLE identity_audit ADD COLUMN model TEXT DEFAULT '2'")
        _commit(c)
    return c


def _stratified_sample(seed, sizes):
    import random
    rnd = random.Random(seed)
    c = _lean()
    verdict = {(k, n): (v, r) for k, n, v, r in c.execute('SELECT key, n, verdict, reason FROM identity_source')}
    pools = {'mismatch': [], 'cleared': [], 'sensitive_unknown': [], 'sensitive_ok': [], 'other_unknown': []}
    for key, sums in visible_summaries():
        for field, text in zip(('impact', 'qol', 'org'), sums):
            for sent in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text or ''):
                ns = re.findall(r'\[(\d+)\]', sent)
                if not ns:
                    continue
                for n in {int(x) for x in ns}:
                    v = verdict.get((key, n))
                    if not v:
                        continue
                    sens = bool(SENSITIVE.search(sent))
                    if v[0] == 'mismatch':
                        pools['mismatch'].append((key, n))
                    elif v[0] == 'cleared':
                        pools['cleared'].append((key, n))
                    elif v[0] == 'unknown':
                        pools['sensitive_unknown' if sens else 'other_unknown'].append((key, n))
                    elif v[0] == 'ok' and sens:
                        pools['sensitive_ok'].append((key, n))
    pools['mismatch'] = [(k, n) for k, n in c.execute("SELECT key, n FROM identity_source WHERE verdict = 'mismatch'")]      # the sentences that cited them are gone, so they are drawn from the table
    out = []
    for name, want in sizes.items():
        pool = sorted(set(pools[name]))
        rnd.shuffle(pool)
        out += [(k, n, name, verdict[(k, n)][0]) for k, n in pool[:want]]
    return out, {k: len(set(v)) for k, v in pools.items()}


def audit_plan(seed=7, sizes=None):
    """Draws the audit sample (each source to two readers: slots 1 and 2). Mismatch and cleared sources that are no longer cited are not drawn: the sample is of what the site shows."""
    sizes = sizes or {'mismatch': 100, 'cleared': 120, 'sensitive_unknown': 260, 'sensitive_ok': 60, 'other_unknown': 100}
    c = _audit_tables()
    picks, pop = _stratified_sample(seed, sizes)
    have = {(k, n) for k, n in c.execute('SELECT key, n FROM identity_audit')}
    added = 0
    for k, n, st, vt in picks:
        if (k, n) in have:
            continue
        for slot in (1, 2):
            _exec(c, 'INSERT OR IGNORE INTO identity_audit (key, n, stratum, verdict_then, slot, model) VALUES (?,?,?,?,?,?)', (k, n, st, vt, slot, MODEL_VERSION))
        added += 1
    _commit(c)
    return {'drawn': added, 'population': pop}


def audit_claim(worker, n=10):
    import evidence as EV
    c = _audit_tables()
    now = time.time()
    mine = {(k, i) for k, i in c.execute('SELECT key, n FROM identity_audit WHERE worker = ?', (worker,))}
    rows = c.execute("SELECT key, n, slot FROM identity_audit WHERE same IS NULL AND (sheet IS NULL OR at < ?) ORDER BY slot, key, n", (now - TTL,)).fetchall()
    picks, seen = [], set()
    for k, i, slot in rows:
        if (k, i) in mine or (k, i) in seen:      # one reader never answers both slots of a source
            continue
        other = c.execute('SELECT worker FROM identity_audit WHERE key = ? AND n = ? AND slot != ? AND worker IS NOT NULL', (k, i, slot)).fetchone()
        if other and other[0] == worker:
            continue
        picks.append((k, i, slot))
        seen.add((k, i))
        if len(picks) >= n:
            break
    if not picks:
        return None
    sid = f'ia{int(now)}-{worker}'
    writes = []      # the lease rows are written in ONE short transaction after the slow work (reading pages, building profiles): a claim that wrote first held the database's single write lock for a minute
    lines = ['IDENTITY AUDIT. For each source below decide whether the page is about THIS employer (as named and located in its EMPLOYER FACTS) or about ANOTHER organisation: a namesake in another place, a parent, a subsidiary, a supplier, a different registered entity. Read the whole page text.',
             'Answer same=true when the page is about this employer (or its own branch or site), same=false when it is about another organisation, and same="unclear" ONLY when the page really gives no way to tell. A national organisation with a headquarters in another state is still the same organisation. Give a short why naming what on the page decided it.',
             'OUTPUT: write the out file, one JSON line per source: {"key": "<key>", "n": <n>, "same": true|false|"unclear", "why": "<what on the page decided it>"}. Then run the audit-file command below.', '']
    for k, i, slot in picks:
        emp = employer(k)
        it = next((x for x in EV.items(k) if int(x.get('n') or 0) == int(i)), {})
        u = str(it.get('url') or '')
        writes.append(('UPDATE identity_audit SET sheet = ?, worker = ?, at = ? WHERE key = ? AND n = ? AND slot = ?', (sid, worker, now, k, i, slot)))
        text = page_text(u) or re.sub(r'\s+', ' ', str(it.get('excerpt') or it.get('passage') or ''))
        lines.append(f"## {k} | {i}\nEMPLOYER FACTS: name {emp['name']}; job locations {', '.join(emp['cities']) or 'unknown'} ({', '.join(emp['regions']) or 'no US state'}); own website {', '.join(emp['domains']) or 'unknown'}; known EIN {', '.join(emp['eins']) or 'unknown'}\nSOURCE: {u}\nTITLE: {str(it.get('title') or '')[:200]}\nPAGE: {text}\n")
    for sql, args in writes:
        _exec(c, sql, args)
    _commit(c)
    path = HERE / 'work' / f'{sid}.md'
    path.write_text('\n'.join(lines))
    out = HERE / 'work' / f'{sid}.jsonl'
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(out), 'count': len(picks), 'file_command': f'bash python/lean/dbc.sh py lean/identity.py audit-file {sid} {out}'}


def audit_file(sheet, path):
    c = _audit_tables()
    mine = {(k, int(i)) for k, i in c.execute('SELECT key, n FROM identity_audit WHERE sheet = ?', (sheet,))}
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            v = json.loads(line)
            k, i = str(v['key']), int(v['n'])
            assert (k, i) in mine, 'not on this sheet'
            same = v['same']
            assert same in (True, False, 'unclear'), '"same" must be true, false or "unclear"'
            why = str(v.get('why') or '').strip()
            assert len(why) >= 12, '"why" must say what on the page decided it'
        except Exception as e:
            bad.append(f'{line[:60]}: {e}')
            continue
        _exec(c, 'UPDATE identity_audit SET same = ?, why = ?, at = ? WHERE key = ? AND n = ? AND sheet = ?', ('true' if same is True else 'false' if same is False else 'unclear', why[:300], time.time(), k, i, sheet))
        stored += 1
    _commit(c)
    print(f'stored {stored} audit answers' + (f'; REJECTED: ' + ' | '.join(bad[:6]) if bad else ''))


def _domain_type(url):
    d = _host(url)
    for name, keys in (('rating', ('indeed.', 'glassdoor.', 'kununu.', 'comparably.', 'jobstore', 'ambitionbox', 'careerbliss')), ('registry', REGISTRY + ('opencorporates', 'northdata', 'companieshouse', 'sunbiz', 'bizapedia', 'pappers', 'allabolag')),
                       ('directory', ('zoominfo', 'linkedin', 'crunchbase', 'bbb.org', 'yelp', 'facebook', 'datanyze', 'tracxn', 'dnb.com', 'rocketreach', 'cbinsights', 'pitchbook'))):
        if any(k in d for k in keys):
            return name
    return 'other'


def audit_report():
    c = _audit_tables()
    rows = c.execute('SELECT a.key, a.n, a.stratum, a.verdict_then, a.slot, a.same, s.url FROM identity_audit a LEFT JOIN identity_source s ON s.key = a.key AND s.n = a.n').fetchall()
    by = {}
    for k, n, st, vt, slot, same, url in rows:
        by.setdefault((k, n), {'stratum': st, 'then': vt, 'url': url or '', 'ans': {}})['ans'][slot] = same
    strata = {}
    for (k, n), r in by.items():
        a1, a2 = r['ans'].get(1), r['ans'].get(2)
        if a1 is None or a2 is None:
            continue
        s = strata.setdefault(r['stratum'], {'n': 0, 'both_false': 0, 'both_true': 0, 'split': 0, 'unclear': 0, 'types': {}})
        s['n'] += 1
        if 'unclear' in (a1, a2):
            s['unclear'] += 1
        elif a1 == a2 == 'false':
            s['both_false'] += 1
            t = _domain_type(r['url'])
            s['types'][t] = s['types'].get(t, 0) + 1
        elif a1 == a2 == 'true':
            s['both_true'] += 1
        else:
            s['split'] += 1
    out = {'strata': strata}
    m, cl = strata.get('mismatch'), strata.get('cleared')
    if m and m['n']:
        out['precision_of_mismatch'] = round(m['both_false'] / m['n'], 3)
    if cl and cl['n']:
        out['cleared_actually_other'] = round(cl['both_false'] / cl['n'], 3)
    pop = {'unknown': 0}
    for name in ('sensitive_unknown', 'sensitive_ok', 'other_unknown'):
        s = strata.get(name)
        if s and s['n']:
            out[f'{name}_miss_rate'] = round(s['both_false'] / s['n'], 3)
    return out


MODEL_FILE = HERE / 'work' / 'identity_model.json'


def health(model=None):
    """The model's measured health (go green step 3 "identity model is measured and healthy"): the two-reader audit of the CURRENT model version. precision = of the sampled sources the model judged another organisation, the share both
    audit readers confirm; clearedMiss = of the sampled sources it cleared (or never flagged), the share both audit readers call another organisation. A version nobody has audited yet is "unmeasured" (it fails only after
    UNMEASURED_DAYS days) and a measurement older than STALE_DAYS days is "stale"; thresholds apply only to a measurement of at least MIN_N sources per stratum."""
    model = model or MODEL_VERSION
    try:
        since = json.loads(MODEL_FILE.read_text())
    except Exception:
        since = {}
    if since.get('version') != model:
        since = {'version': model, 'since': time.time()}
        try:
            MODEL_FILE.write_text(json.dumps(since))
        except OSError:
            pass
    c = _audit_tables()
    # the mismatch verdicts come from the confirmation stage, which has been the same since model 3: audits of them under models 3 to 5 count for the current model when it is 3 or later (a fresh sample of unaudited mismatches runs out: there are only a few hundred)
    pooled = ('3', '4', '5', '6', '7', '8', '9') if model >= '3' else (model,)
    rows = c.execute('SELECT key, n, stratum, slot, same, at FROM identity_audit WHERE same IS NOT NULL AND (model = ? OR (stratum = ? AND model IN (%s)))' % ','.join('?' * len(pooled)), (model, 'mismatch') + pooled).fetchall()
    by = {}
    last = 0.0
    for k, n, st, slot, same, at in rows:
        by.setdefault((k, n), {'st': st, 'a': {}})['a'][slot] = same
        last = max(last, at or 0)
    st = {}
    for (k, n), r in by.items():
        if 1 not in r['a'] or 2 not in r['a']:
            continue
        d = st.setdefault(r['st'], {'n': 0, 'false': 0, 'true': 0, 'anyTrue': 0, 'anyFalse': 0})
        d['n'] += 1
        if r['a'][1] == r['a'][2] == 'false':
            d['false'] += 1
        elif r['a'][1] == r['a'][2] == 'true':
            d['true'] += 1
        if 'true' in r['a'].values():
            d['anyTrue'] += 1
        if 'false' in r['a'].values():
            d['anyFalse'] += 1
    out = {'model': model, 'sinceDays': round((time.time() - since['since']) / 86400, 1), 'ageDays': round((time.time() - last) / 86400, 1) if last else None, 'strata': st, 'status': 'ok', 'problems': []}
    if not st:
        out['status'] = 'unmeasured'
        if out['sinceDays'] > UNMEASURED_DAYS:
            out['problems'].append(f"model {model} has not been audited in {out['sinceDays']} days: run agent/workflows/identity_audit.js after identity.py audit-plan")
        return out
    if out['ageDays'] is not None and out['ageDays'] > STALE_DAYS:
        out['problems'].append(f"the last audit of model {model} is {out['ageDays']} days old (limit {STALE_DAYS})")
    m, cl = st.get('mismatch'), st.get('cleared')
    if m and m['n'] >= MIN_N:
        out['confirmed'] = round(m['false'] / m['n'], 3)      # both audit readers agree it is another organisation (an "unclear" answer is not an error, so this is informational)
        out['precision'] = round(1 - m['anyTrue'] / m['n'], 3)      # 1 - the share any audit reader called the SAME employer: the false-positive signal
        if out['precision'] < MIN_PRECISION:
            out['problems'].append(f"precision {out['precision']}: {m['anyTrue']} of {m['n']} sources judged another organisation were called the same employer by at least one audit reader (limit {MIN_PRECISION})")
    if cl and cl['n'] >= MIN_N:
        out['clearedMiss'] = round(cl['false'] / cl['n'], 3)
        if out['clearedMiss'] > MAX_CLEARED_MISS:
            out['problems'].append(f"{out['clearedMiss']} of the sources the model cleared are another organisation (limit {MAX_CLEARED_MISS})")
    if out['problems']:
        out['status'] = 'failing'
    return out


UNMEASURED_DAYS, STALE_DAYS, MIN_N, MIN_PRECISION, MAX_CLEARED_MISS = 3, 21, 60, 0.90, 0.05


def bench(n=400):
    """Speed probe (read-only): milliseconds per scripted source check and per profile build over n cited sources of the first employers (no writes)."""
    import evidence as EV
    rows = []
    for key, sums in visible_summaries(limit=300):
        for k in cited(sums)[:3]:
            rows.append((key, k))
    rows = rows[:n]
    t0 = time.time()
    for key, k in rows:
        emp = employer(key)
        check(key, k, emp, write=False)
    dt = time.time() - t0
    t1 = time.time()
    keys = list({k for k, _ in rows})[:60]
    for k in keys:
        build(k, write=False)
    db = time.time() - t1
    return {'checks': len(rows), 'msPerCheck': round(1000 * dt / max(1, len(rows)), 1), 'builds': len(keys), 'msPerBuild': round(1000 * db / max(1, len(keys)), 1)}


def namecheck():
    """Read-only: how well 'the page does not name the employer' separates the audited wrong-entity sources (both readers false) from the right ones (both true)."""
    c = _lean()
    rows = c.execute("SELECT a.key, a.n, a.stratum, a.same FROM identity_audit a WHERE a.same IS NOT NULL AND a.model IN ('3','4','5') AND a.stratum IN ('sensitive_unknown','other_unknown','sensitive_ok')").fetchall()
    by = {}
    for k, n, st, same in rows:
        by.setdefault((k, n), []).append(str(same))
    out = {}
    for (k, n), v in by.items():
        if len(v) < 2 or len(set(v)) != 1 or v[0] not in ('true', 'false'):
            continue
        r = c.execute('SELECT url FROM identity_source WHERE key = ? AND n = ?', (k, n)).fetchone()
        e = c.execute('SELECT name FROM identity_employer WHERE key = ?', (k,)).fetchone()
        if not r or not e:
            continue
        low = page_text(r[0]).lower()
        toks = _name_tokens(e[0])
        frac = (sum(1 for t in toks if t in low) / len(toks)) if toks else 1
        b = 'none' if frac == 0 else 'partial' if frac < 1 else 'all'
        d = out.setdefault(b, {'right': 0, 'wrong': 0})
        d['right' if v[0] == 'true' else 'wrong'] += 1
    return out


def audit_promote():
    """Audit findings become corrections: a cited source that BOTH independent audit readers called another organisation, and that the model had not flagged (unknown / ok / cleared), goes to the adversarial confirmation stage (mismatch_pending). The measurement sample stops being only a measurement."""
    c = _lean()
    rows = c.execute("SELECT a.key, a.n FROM identity_audit a WHERE a.same = 'false' GROUP BY a.key, a.n HAVING COUNT(*) >= 2 AND SUM(a.same = 'false') = COUNT(*)").fetchall()
    moved = 0
    sens = set()      # (key, n) cited by a SENSITIVE sentence: the owner's standing rule (err toward dropping what cannot be verified, 2026-12-04) settles the parent / subsidiary / network-page question for these: two audit readers calling the page another organisation is enough, no confirmation stage
    wanted = {(k, n) for k, n in rows}
    for key, sums in visible_summaries():
        for text in sums:
            for sent in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text or ''):
                if SENSITIVE.search(sent):
                    for nn in {int(x) for x in re.findall(r'\[(\d+)\]', sent)}:
                        if (key, nn) in wanted:
                            sens.add((key, nn))
    direct = 0
    for k, n in rows:
        r = c.execute("SELECT verdict FROM identity_source WHERE key = ? AND n = ?", (k, n)).fetchone()
        if r and r[0] in ('unknown', 'ok', 'cleared') and (k, n) in sens:
            _exec(c, "UPDATE identity_source SET verdict = 'mismatch', reason = 'two independent audit readers called this source another organisation and a sensitive sentence cites it' WHERE key = ? AND n = ?", (k, n))
            direct += 1
            continue
        if r and r[0] in ('unknown', 'ok'):      # a 'cleared' one was already refuted by the confirmation reader: it is not sent again (only a sensitive citation above is overruled)
            _exec(c, "UPDATE identity_source SET verdict = 'mismatch_pending', reason = 'two independent audit readers called this source another organisation' WHERE key = ? AND n = ?", (k, n))
            moved += 1
    _commit(c)
    return {'bothFalse': len(rows), 'sentToConfirmation': moved, 'sensitiveMarkedDirectly': direct}


def tiebreak():
    """The disputed cases: two audit readers called the source another organisation (same=false twice) but the confirmation stage left it cleared. A third independent reader (slot 3) breaks the tie; slot 3 is read like any audit slot."""
    c = _lean()
    rows = c.execute("SELECT a.key, a.n, MAX(a.stratum) FROM identity_audit a GROUP BY a.key, a.n HAVING COUNT(*) >= 2 AND SUM(a.same = 'false') = COUNT(*)").fetchall()
    added = 0
    for k, n, st in rows:
        r = c.execute("SELECT verdict FROM identity_source WHERE key = ? AND n = ?", (k, n)).fetchone()
        have = c.execute("SELECT COUNT(*) FROM identity_audit WHERE key = ? AND n = ? AND slot = 3", (k, n)).fetchone()[0]
        if r and r[0] == 'cleared' and not have:
            _exec(c, "INSERT INTO identity_audit (key, n, stratum, slot, model) VALUES (?,?,?,?,?)", (k, n, 'tiebreak', 3, MODEL_VERSION))
            added += 1
    _commit(c)
    return {'disputed': len(rows), 'tiebreakSlotsAdded': added}


def tiebreak_apply():
    """Three independent readers (two audit readers and the tiebreak reader) all called the source another organisation while the adversarial confirmer cleared it: unanimity of three independent readings overrules the one reader that is told to look for reasons the page IS the employer."""
    c = _lean()
    rows = c.execute("SELECT key, n FROM identity_audit GROUP BY key, n HAVING COUNT(*) >= 3 AND SUM(same = 'false') = COUNT(*) AND MAX(slot) = 3").fetchall()
    moved = 0
    for k, n in rows:
        r = c.execute("SELECT verdict FROM identity_source WHERE key = ? AND n = ?", (k, n)).fetchone()
        if r and r[0] == 'cleared':
            _exec(c, "UPDATE identity_source SET verdict = 'mismatch', reason = 'three independent readers called this source another organisation (the adversarial confirmer had cleared it)' WHERE key = ? AND n = ?", (k, n))
            moved += 1
    _commit(c)
    return {'unanimous': len(rows), 'markedMismatch': moved}


def restored_audit(allc=False):
    """The sources the adversarial confirmer restored (item_ratings sheet identity-restore) and that are still cited: two fresh audit readers each (stratum 'restored'), so the confirmer's over-clearing can be measured and corrected like any other."""
    c = _lean()
    cites = {k: set(cited(sums)) for k, sums in visible_summaries()}
    rows = c.execute("SELECT r.key, r.n FROM item_ratings r WHERE r.sheet = 'identity-restore'").fetchall()
    added = 0
    for k, n in rows:
        if not allc and n not in cites.get(k, ()):      # a restored source that no summary cites now can still be cited later: allc audits those too
            continue
        if c.execute("SELECT COUNT(*) FROM identity_audit WHERE key = ? AND n = ?", (k, n)).fetchone()[0]:
            continue
        for slot in (1, 2):
            _exec(c, "INSERT INTO identity_audit (key, n, stratum, slot, model) VALUES (?,?,?,?,?)", (k, n, 'restored', slot, MODEL_VERSION))
        added += 1
    _commit(c)
    return {'restored': len(rows), 'stillCitedAndNew': added}


def selftest():
    """Problems (empty = proven): the scripted identity check flags the shapes it must and leaves the others alone. Run by guard_selftest.py (how: unit) for the step 4 check "no sentence cites a source found to be another organisation"."""
    out = []
    emp = {'key': 'x', 'name': 'St Lukes Hospital', 'cities': ['crosby'], 'regions': ['ND'], 'domains': ['stlukes-nd.org'], 'eins': ['11-1111111'], 'nlocs': 3}
    def v(url, text, e=emp):
        return verdict_of(e, {'url': url, 'title': '', 'excerpt': ''}, text)[0]
    if v('https://stlukes-nd.org/about', 'anything') != 'ok':
        out.append('a page on the employer\'s own website must be ok')
    if v('https://example.com/p', "St. Luke's Hospital, 232 S Woods Mill Rd, Chesterfield, MO 63017") != 'suspect':
        out.append('an address in another state must be suspect')
    if v('https://example.com/p', "St. Luke's Hospital, 802 2nd Ave, Crosby, ND 58730") == 'suspect':
        out.append('an address in the employer\'s own state must not be suspect')
    if v('https://projects.propublica.org/nonprofits/organizations/222222222', 'Employer Identification Number 22-2222222 St Lukes') != 'mismatch_pending':
        out.append('another EIN must go straight to the confirmation reader')
    wide = dict(emp, regions=['ND', 'MN', 'SD', 'MT'])
    if v('https://example.com/p', 'Main office, Chesterfield, MO 63017', wide) == 'suspect':
        out.append('an employer with job locations in more than three states must not be flagged on an address alone')
    emp2 = dict(emp, regions=['TX'], cities=['austin'], eins=[])
    if v('https://www.datanyze.com/companies/x', 'Crescent is a fintech platform founded in 2017 and based in Lincoln, Nebraska', emp2) != 'suspect':
        out.append('a directory profile "based in Lincoln, Nebraska" for a Texas employer must be suspect')
    if v('https://www.datanyze.com/companies/x', 'Crescent is a fintech platform based in Texas', emp2) == 'suspect':
        out.append('"based in Texas" for a Texas employer must not be suspect')
    if v('https://www.intellispect.co/x', 'UNION COMMUNITY CARE, Lancaster, PA. Founded 1990. Offices in Lancaster, PA and staff of 435', emp2) != 'suspect':
        out.append('a place named twice (Lancaster, PA) in another state must be suspect')
    if v('https://www.intellispect.co/x', 'Dr. Smith, MD works in Smith Clinic, MD', emp2) == 'suspect':
        out.append('credentials such as MD must not be read as a state')
    if v('https://projects.propublica.org/nonprofits/organizations/222222222', 'Employer Identification Number 22-2222222', emp) != 'mismatch_pending':
        out.append('a conflicting EIN must go straight to the confirmation reader')
    emp3 = dict(emp, regions=[], cities=['slimbridge'], eins=[])
    if v('https://www.indeed.com/cmp/Wwt', 'WWT reviews. An E-4 specialist in Edwardsville, IL says. Offices: Edwardsville, IL', emp3) != 'suspect':
        out.append('a page naming a US city and state twice for an employer with no US place must be suspect')
    return out


def main(a):
    if a[:1] == ['build']:
        print(json.dumps(build(a[1].replace('~', ' '))))
    elif a[:1] == ['check']:
        print(json.dumps(check(a[1].replace('~', ' '), int(a[2]))))
    elif a[:1] == ['backfill']:
        lim = int(a[a.index('--limit') + 1]) if '--limit' in a else None
        backfill(lim)
    elif a[:1] == ['audit']:
        print(json.dumps(audit('--all' in a)))
    elif a[:1] == ['screen-queue']:
        print(json.dumps(screen_queue(int(a[a.index('--n') + 1]) if '--n' in a else 2000, types=tuple(a[a.index('--types') + 1].split(',')) if '--types' in a else ('rating', 'directory', 'registry'), skip_own='--skip-own' in a, everything='--all' in a)))
    elif a[:1] == ['reeval']:
        print(json.dumps(reeval(int(a[a.index('--budget') + 1]) if '--budget' in a else 450)))
    elif a[:1] == ['refresh']:
        print(json.dumps(refresh(int(a[a.index('--budget') + 1]) if '--budget' in a else 500)))
    elif a[:1] == ['analyze']:
        print(json.dumps(analyze(), indent=1))
    elif a[:1] == ['health']:
        print(json.dumps(health()))
    elif a[:1] == ['audit-plan']:
        sizes = {k: 0 for k in ('mismatch', 'cleared', 'sensitive_unknown', 'sensitive_ok', 'other_unknown')} if '--only' in a else None
        if sizes is not None:
            sizes[a[a.index('--only') + 1]] = int(a[a.index('--size') + 1])
        print(json.dumps(audit_plan(seed=int(a[a.index('--seed') + 1]) if '--seed' in a else 7, sizes=sizes)))
    elif a[:1] == ['audit-claim']:
        r = audit_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 10)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['audit-release']:
        c = _audit_tables()
        _exec(c, 'UPDATE identity_audit SET sheet = NULL, worker = NULL WHERE sheet = ? AND same IS NULL', (a[1],))
        _commit(c)
        print('released')
    elif a[:1] == ['audit-file']:
        audit_file(a[1], a[2])
    elif a[:1] == ['audit-report']:
        print(json.dumps(audit_report(), indent=1))
    elif a[:1] == ['audit-promote']:
        print(json.dumps(audit_promote()))
    elif a[:1] == ['restored-audit']:
        print(json.dumps(restored_audit(allc='--all' in a)))
    elif a[:1] == ['tiebreak-apply']:
        print(json.dumps(tiebreak_apply()))
    elif a[:1] == ['tiebreak']:
        print(json.dumps(tiebreak()))
    elif a[:1] == ['namecheck']:
        print(json.dumps(namecheck()))
    elif a[:1] == ['bench']:
        print(json.dumps(bench()))
    elif a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    elif a[:1] == ['recheck-claim']:
        r = recheck_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 10)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['claims-reset']:      # leases of killed workers (older than 5 minutes) are dropped so their sources can be claimed again
        c = _claims()
        n = _exec(c, 'DELETE FROM identity_claims WHERE at < ?', (time.time() - 300,)).rowcount
        a2 = _exec(_audit_tables(), 'UPDATE identity_audit SET sheet = NULL, worker = NULL WHERE same IS NULL AND sheet IS NOT NULL AND at < ?', (time.time() - 300,)).rowcount
        _commit(c)
        print(json.dumps({'claims': n, 'audit': a2}))
    elif a[:1] == ['recheck-release']:
        c = _claims()
        _exec(c, 'DELETE FROM identity_claims WHERE sheet = ?', (a[1],))
        _commit(c)
        print('released')
    elif a[:1] == ['confirm-claim']:
        r = confirm_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 10)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['confirm-file']:
        confirm_file(a[1], a[2])
    elif a[:1] == ['reconfirm-existing']:
        print(json.dumps({'pending': reconfirm_existing()}))
    elif a[:1] == ['recheck-file']:
        recheck_file(a[1], a[2])
    elif a[:1] == ['reclassify']:      # one-off (2026-12-16): the first scripted pass stored "mismatch"; only a reader may say that, so those rows are suspects again
        c = _lean()
        n = c.execute("UPDATE identity_source SET verdict = 'suspect' WHERE verdict = 'mismatch' AND reason LIKE 'the page%'").rowcount
        _commit(c)
        print(json.dumps({'reclassified': n}))
    elif a[:1] == ['apply']:
        print(json.dumps({'mismatches': apply('--dry' in a), 'dry': '--dry' in a}))
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
