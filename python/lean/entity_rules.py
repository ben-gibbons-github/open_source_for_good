"""Step 4 entity rules (2026-12-03): a lawsuit / layoff / breach / death sentence that is about another organisation than the employer, found without a reader.
Called from style_rules.findings (findings entity_other_org, entity_place_differs, entity_warn_place); the pull drops the sentence (style_rules.drop_list).
  entity_other_org      the sentence names an organisation (a capitalised phrase ending in Hospital, Health, College, Polytechnic, Medical Center ...) that shares a distinctive word with the employer but is not
                        the employer (Skagit Valley Hospital for Skagit Regional Health, Emerson Hospital for Emerson Health, Humber Polytechnic for Humber College), no cited source holds the employer's own
                        name, and the sentence states no relation (parent, subsidiary, part of ...).
  entity_place_differs  the employer's name carries a place in brackets (Johnson County Government (Kansas)) and the cited source names a different US state and never that place.
  entity_warn_place     a layoff-tracker (WARN) sentence names a US state in which no other stored source of the employer places it (the name-only matches: Ampcus in Cedar Rapids for the Chantilly firm)."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_ORG_HEAD = r"(?:Hospitals?|Health(?:care)?|Medical Center|Medical Centre|Medical|College|Polytechnic|University|Corp\.?|Corporation|Inc\.?|LLC|Group|Associates|Neurohealth|Clinic|Clinics|Center|Centre|Authority|Department|Agency|Institute|Foundation|Schools?|District|County|Plc|Ltd\.?|Systems?|Network|Partners|Services)"
_CAP = r"(?:[A-Z][\w'’.&-]*|of|and|&)"
ORG = re.compile(r"\b((?:[A-Z][\w'’.&-]*)(?:\s+" + _CAP + r"){0,5}?\s+" + _ORG_HEAD + r")\b")
STOP = {'the', 'of', 'and', '&', 'a', 'an', 'at', 'for', 'inc', 'llc', 'corp', 'corporation', 'co', 'company', 'ltd', 'plc', 'incorporated', 'limited', 'lp', 'llp', 'pllc'}
GENERIC = {'health', 'hospital', 'hospitals', 'healthcare', 'medical', 'center', 'centre', 'college', 'university', 'system', 'systems', 'group', 'county', 'department', 'authority', 'agency', 'school', 'schools', 'district', 'clinic',
           'clinics', 'institute', 'foundation', 'network', 'services', 'associates', 'partners', 'community', 'state', 'city', 'national', 'american', 'united', 'general', 'memorial', 'saint', 'st', 'new', 'north', 'south', 'east', 'west', 'us', 'usa', 'uk'}
UNIT_WORDS = {"polytechnic", "neurohealth", "urology", "physician", "physicians", "orthopedics", "cardiology", "pediatrics", "laboratories", "labs", "realty", "bank", "insurance", "capital", "holdings", "ventures", "pharmacy", "pharmaceuticals", "technologies"}
LEVEL_WORDS = {"high", "elementary", "junior", "middle", "primary", "secondary", "academy", "unified", "public", "union", "free", "independent", "joint", "separate", "special", "municipal"}
RELATION = re.compile(r"\b(parent|subsidiar\w+|division|unit of|affiliate\w*|part of|owned by|operated by|which runs|that runs|run by|campus|school of|member of|dba|doing business as|formerly|renamed|now known as|also known as|known as|trading as|sister|flagship|branch|arm of|operates|operated)\b", re.I)
US_STATES = ['Alabama', 'Alaska', 'Arizona', 'Arkansas', 'California', 'Colorado', 'Connecticut', 'Delaware', 'Florida', 'Georgia', 'Hawaii', 'Idaho', 'Illinois', 'Indiana', 'Iowa', 'Kansas', 'Kentucky', 'Louisiana', 'Maine', 'Maryland',
             'Massachusetts', 'Michigan', 'Minnesota', 'Mississippi', 'Missouri', 'Montana', 'Nebraska', 'Nevada', 'New Hampshire', 'New Jersey', 'New Mexico', 'New York', 'North Carolina', 'North Dakota', 'Ohio', 'Oklahoma', 'Oregon',
             'Pennsylvania', 'Rhode Island', 'South Carolina', 'South Dakota', 'Tennessee', 'Texas', 'Utah', 'Vermont', 'Virginia', 'Washington', 'West Virginia', 'Wisconsin', 'Wyoming']
ABBR = {'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California', 'CO': 'Colorado', 'CT': 'Connecticut', 'DE': 'Delaware', 'FL': 'Florida', 'GA': 'Georgia', 'HI': 'Hawaii', 'ID': 'Idaho', 'IL': 'Illinois',
        'IN': 'Indiana', 'IA': 'Iowa', 'KS': 'Kansas', 'KY': 'Kentucky', 'LA': 'Louisiana', 'ME': 'Maine', 'MD': 'Maryland', 'MA': 'Massachusetts', 'MI': 'Michigan', 'MN': 'Minnesota', 'MS': 'Mississippi', 'MO': 'Missouri', 'MT': 'Montana',
        'NE': 'Nebraska', 'NV': 'Nevada', 'NH': 'New Hampshire', 'NJ': 'New Jersey', 'NM': 'New Mexico', 'NY': 'New York', 'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma', 'OR': 'Oregon', 'PA': 'Pennsylvania',
        'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota', 'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah', 'VT': 'Vermont', 'VA': 'Virginia', 'WA': 'Washington', 'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming'}
_STATE_RX = re.compile(r'\b(' + '|'.join(sorted(US_STATES, key=len, reverse=True)) + r')\b')
_CITY_ST = re.compile(r"\b[A-Z][\w.'-]+(?:\s[A-Z][\w.'-]+)?,\s*(" + '|'.join(ABBR) + r")\b")
_TRACKERS = None


def _tokens(s):
    return [t for t in re.findall(r"[a-z0-9]+", s.lower().replace('’', "'").replace("'s", '')) if t not in STOP]


def _blob(srcs):
    return ' '.join(str(x.get(f) or '') for x in srcs for f in ('title', 'excerpt', 'passage', 'url'))


def _event(W, f, s):
    return W.is_lawsuit(s) or W.is_event(f, s)


def _cited(s, sources, strip_cites):
    nums = [int(x) for g in re.findall(r'\[[\d,\s\]\[]+\]', s) for x in re.findall(r'\d+', g)]
    return [sources[n] for n in nums if n in sources]


def _near(a, b):
    import difflib
    return a == b or ((a.startswith(b) or b.startswith(a))) or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def other_org_hits(sentence, name, cited_blob):
    """The organisation phrases of the sentence that are not the employer: they share the employer's distinctive words but differ by a distinctive word of their own (Humber Polytechnic for Humber College, Skagit Valley
    Hospital for Skagit Regional Health, Bancroft Neurohealth for Bancroft). A difference only in generic words (Health / Healthcare / Hospital / System) is never flagged: those are one body under two names.
    Empty when a cited page holds the employer's own name or the sentence states a relation."""
    alts = [a for a in re.split(r'\s*\|\s*', name or '') if a.strip()]
    if not alts or RELATION.search(sentence):
        return []
    blob_t = ' '.join(_tokens(cited_blob))
    out = []
    for m in ORG.finditer(sentence):
        words = m.group(1).split()
        if words and re.search(r"['’]s$", words[0]) and len(words) > 1:
            words = words[1:]      # "LayoffAlert's UnitedHealth Group page": the possessive owner is not part of the name
        ph = ' '.join(words)
        ps = set(_tokens(ph))
        hit = True
        for alt in alts:
            emp = _tokens(re.sub(r'\([^)]*\)', ' ', alt))
            es = set(emp)
            if not es:
                hit = False
                break
            if ' '.join(emp) in blob_t:
                hit = False      # a cited page holds the employer's own name: the source ties the story to the employer
                break
            ed = {t for t in es - GENERIC if len(t) > 1}
            shared = {t for t in ps - GENERIC if any(_near(t, e) for e in ed)}
            if len(shared) < min(2, max(1, len(ed))):
                hit = False      # shares too little of the employer's name to be a lookalike
                break
            extra = {t for t in ps - GENERIC - LEVEL_WORDS if not any(_near(t, e) for e in es)}
            missing = {e for e in ed if not any(_near(e, t) for t in set(_tokens(ph)))}
            if not ((extra and missing) or (extra & UNIT_WORDS)):
                hit = False      # the same name, a difference only in generic words, or a school / unit of the same body: only a substituted distinctive word (Skagit Valley for Skagit Regional) or a separate kind of body (Polytechnic, Neurohealth) is another organisation
                break
            if ps <= es:
                hit = False
                break
        if hit:
            out.append(ph)
    return out

def _bracket_place(name):
    m = re.search(r'\(([^)]+)\)', name or '')
    return m.group(1).strip() if m else ''


def place_differs(sentence, name, cited_blob):
    q = _bracket_place(name)
    if not q:
        return ''
    qs = {s for s in US_STATES if s.lower() == q.lower()} or {s for s in US_STATES if s.lower() in q.lower()}
    if not qs:
        return ''
    if q.lower() in cited_blob.lower() or any(s in cited_blob for s in qs) or any(s in sentence for s in qs):
        return ''
    other = {m for m in _STATE_RX.findall(cited_blob)} - qs
    if not other:
        return ''
    # the name's own words may be a place ("Washington" in "Washington County"): ignore states that are part of the employer's name
    other = {s for s in other if s.lower() not in re.sub(r'\([^)]*\)', '', name).lower()}
    return sorted(other)[0] if other else ''


def _trackers():
    global _TRACKERS
    if _TRACKERS is None:
        try:
            d = json.loads((HERE / 'tracker_sites.json').read_text())
            _TRACKERS = {h for k, v in d.items() if isinstance(v, list) for h in v}
        except Exception:
            _TRACKERS = set()
    return _TRACKERS


def warn_place(sentence, cited, sources):
    """The state a tracker (WARN) sentence names when no other stored source of the employer mentions that state; '' when fine."""
    tr = _trackers()
    if not cited or not any(any(h in (x.get('url') or '') for h in tr) for x in cited):
        return ''
    if not re.search(r'\bWARN\b|layoff|laid off', sentence, re.I):
        return ''
    states = set(_STATE_RX.findall(sentence)) | {ABBR[a] for a in _CITY_ST.findall(sentence)}
    if len(states) != 1:
        return ''
    st = next(iter(states))
    if re.search(r'\bD\.?C\.?\b|District of Columbia', sentence):
        return ''      # Washington, D.C. is not the state
    cited_ids = {id(x) for x in cited}
    rest = ' '.join(_blob([x]) for x in sources.values() if id(x) not in cited_ids and not any(h in (x.get('url') or '') for h in tr))
    if len(rest) < 15000:
        return ''      # too little other evidence to say the state appears nowhere
    ab = [k for k, v in ABBR.items() if v == st][0]
    if st.lower() in rest.lower() or re.search(r'\b[A-Z][a-z]+,\s*' + ab + r'\b', rest):
        return ''
    for city in re.findall(r"([A-Z][a-z]+(?: [A-Z][a-z]+)?),\s*(?:" + re.escape(st) + '|' + ab + r')\b', sentence):
        if city.lower() in rest.lower():
            return ''      # the employer's other sources place it in that city
    return st


def entity_findings(sents, sources, name, add, W, strip_cites):
    if not sources or not name:
        return
    for f, ss in sents.items():
        for s in ss:
            if not _event(W, f, s):
                continue
            cited = _cited(s, sources, strip_cites)
            if not cited:
                continue
            bare = strip_cites(s)
            blob = _blob(cited)
            hit = other_org_hits(bare, name, blob)
            if hit:
                add('entity_other_org', (f, s, hit[0]))
            pl = place_differs(bare, name, blob)
            if pl:
                add('entity_place_differs', (f, s, pl))
            wp = warn_place(bare, cited, sources)
            if wp:
                add('entity_warn_place', (f, s, wp))


def selftest():
    """Problems (empty = proven): each rule flags its shape and leaves the same-body variants alone. Run by guard_selftest.py (how: unit) and `entity_rules.py selftest`."""
    import sys
    sys.path.insert(0, str(HERE))
    import lawsuits as W
    import style_rules as SR
    bad = []

    def run(name, sentence, srcs):
        out = []
        entity_findings({'org': [sentence]}, srcs, name, lambda r, v: out.append(r), W, SR.strip_cites)
        return out
    s1 = {1: {'url': 'https://ctvnews.ca/x', 'title': 'Layoffs', 'excerpt': 'Humber Polytechnic will lay off faculty.'}}
    if 'entity_other_org' not in run('Humber College', 'Humber Polytechnic will lay off faculty and staff in March 2026, according to a CTV News page [1].', s1):
        bad.append('Humber Polytechnic for Humber College was not flagged')
    if run('Sentara Healthcare', 'Sentara Health laid off 220 employees in October 2025, according to a WAVY report [1].', s1):
        bad.append('Sentara Health for Sentara Healthcare (one body, generic words) was flagged')
    s2 = {1: {'url': 'https://ctvnews.ca/x', 'title': 'Layoffs', 'excerpt': 'Humber College and Humber Polytechnic: layoffs.'}}
    if run('Humber College', 'Humber Polytechnic will lay off faculty and staff in March 2026, according to a CTV News page [1].', s2):
        bad.append('a page holding the employer\'s own name was still flagged')
    s3 = {1: {'url': 'https://example.com/a', 'title': 'Inmate death', 'excerpt': 'The estate sued Johnson County, Iowa over a jail death in 2024.'}}
    if 'entity_place_differs' not in run('Johnson County Government (Kansas)', 'The estate of a jail inmate sued Johnson County over a 2024 death, according to a news report [1].', s3):
        bad.append('Johnson County, Iowa for Johnson County (Kansas) was not flagged')
    filler = 'The company runs offices and plants in Virginia and Texas. ' * 400
    s4 = {1: {'url': 'https://warntracker.com/x', 'title': 'Ampcus Lays Off 3 Workers', 'excerpt': 'Cedar Rapids, IA WARN Notice'}, 2: {'url': 'https://example.com/b', 'title': 'About', 'excerpt': filler}}
    if 'entity_warn_place' not in run('Ampcus', 'A warntracker.com layoff tracker records that Ampcus laid off 3 workers in Cedar Rapids, Iowa, in 2022 [1].', s4):
        bad.append('a WARN notice in a state no other source places the employer in was not flagged')
    return bad


if __name__ == '__main__' and sys.argv[1:2] == ['selftest']:
    print(json.dumps(selftest()))
    sys.stdout.flush()
    sys.exit(0)


if __name__ == '__main__':      # audit [--n N]: every employer's stored summaries run through the three rules (counts and examples); read-only
    import sqlite3
    import sys
    sys.path.insert(0, str(HERE))
    import lean_db as L
    import lawsuits as W
    import style_rules as SR
    a = sys.argv[1:]
    lim = int(a[a.index('--n') + 1]) if '--n' in a else 12
    c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    counts, ex, emp = {}, {}, {}
    for key, name, o, i, q in c.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL'):
        texts = {'org': o or '', 'impact': i or '', 'qol': q or ''}
        out = {}
        sents = {f: L.split_sentences(t) for f, t in texts.items()}
        entity_findings(sents, SR.sources_of(key), name or '', lambda r, v: out.setdefault(r, []).append(v), W, SR.strip_cites)
        for r, v in out.items():
            counts[r] = counts.get(r, 0) + len(v)
            emp.setdefault(r, set()).add(key)
            for f, s, why in v:
                if len(ex.setdefault(r, [])) < lim:
                    ex[r].append(f'{key} | {name} | [{why}] {s[:230]}')
    print(json.dumps({'sentences': counts, 'employers': {r: len(v) for r, v in emp.items()}}))
    for r, v in ex.items():
        print('\n' + r)
        for x in v:
            print('  ' + x)
    sys.stdout.flush()
