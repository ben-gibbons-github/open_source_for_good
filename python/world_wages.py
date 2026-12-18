"""Pay estimates outside the US (the owner's ask, 2026-10-06: "keep expanding the estimated salary functionality until all
jobs from around the world are covered, with transparency on how those estimates are calculated").

For a job outside the US, from public data alone (no model, no training):

1. Its occupation: the title's O*NET-SOC match (salary_estimate.TitleMatcher, as for US jobs); a title O*NET doesn't
   match (most aren't in English) is matched against ESCO's occupation labels in every EU language (the European
   Commission's ESCO classification, its ISCO-08 unit group), and the unit group's commonest US occupation stands for it.
2. The occupation's ISCO-08 major group (managers, professionals, technicians, clerks, service and sales, farm, crafts,
   machine operators, elementary): BLS's ISCO-08 / SOC 2010 crosswalk, through BLS's SOC 2010 / 2018 crosswalk.
3. The country's mean monthly earnings of employees in that group (ILOSTAT, EAR_EMTA_SEX_OCU_NB, both sexes; its latest
   year since 2018, in local currency), brought to today by the country's own earnings growth (at most 4 years) and
   times 12 for a year. A country without group figures uses its skill level's (ILO: groups 1-3 are skill levels 3-4,
   groups 4-8 level 2, group 9 level 1), else its mean over all employees (EAR_EMTA_SEX_ECO_NB, all activities).
4. The occupation's pay within that group, skill level or workforce, as in the US: its OEWS median over the same set's
   employment-weighted US mean (a nurse earns more than the average technician), between 0.5 and 2.
5. The seniority's percentile, as in the US, from the occupation's OEWS spread around its median.
6. Each country's level, set by the pay its job ads on this site post: the median of posted over estimated pay among
   its ads that post pay, shrunk toward 1 by the number of ads (n / (n + 50)). National averages and job ads differ
   (Austria's ads state the collective agreement's minimum; earnings surveys count bonuses), and this corrects that.

Credits: ILOSTAT (International Labour Organization, CC BY 4.0); ESCO (European Commission, free reuse with attribution);
BLS OEWS and the SOC crosswalks (public domain); O*NET 31.0 (USDOL/ETA, CC BY 4.0).
"""
import re
import urllib.error
import urllib.request
import urllib.robotparser
import zipfile

import json
import time
import unicodedata

import numpy as np
import pandas as pd

import salary_estimate as se

VERSION = '11'   # 3: local titles (experiments/2026-10-06_world_salary_gaps.ipynb); 4: euro figures converted (2026-10-06_world_salary_currencies); 5: Taiwan (2026-10-06_world_salary_taiwan); 6: the agency's occupation in German titles (2026-10-06_world_salary_official_occupations); 7: Taiwanese titles in Chinese (2026-10-06_world_salary_taiwan_chinese); 8: Hong Kong (2026-10-06_world_salary_hong_kong); 9: Taiwan's job bank's own occupation for its ads, and forms the survey's names miss (2026-10-06_world_salary_taiwan_categories); 10: the occupation EURES's employment services coded, over the title (2026-10-06_world_salary_eures_occupations); 11: 19 more countries whose ILOSTAT figures had no currency entry (2026-10-07_world_salary_more_countries)
DATA_DIR = se.DATA_DIR
SOURCES = {
    'ilostat_earnings': ('https://rplumber.ilo.org/data/indicator/?id=EAR_EMTA_SEX_OCU_NB_A&sex=SEX_T&format=.csv', 'ilostat_EAR_EMTA_SEX_OCU_NB_A.csv'),
    'ilostat_areas': ('https://rplumber.ilo.org/metadata/dic/?var=ref_area&lang=en&format=.csv', 'ilostat_ref_area.csv'),
    'ilostat_totals': ('https://rplumber.ilo.org/data/indicator/?id=EAR_EMTA_SEX_ECO_NB_A&sex=SEX_T&classif1=ECO_AGGREGATE_TOTAL&format=.csv',
                       'ilostat_EAR_EMTA_SEX_ECO_NB_A_total.csv'),
    # Each row's currency is in its notes ("T30:395" = "Currency: SWE - Euro (EUR)"): the Nordic, Czech, Hungarian, Polish,
    # Romanian, Serbian and Icelandic rows are in euros (Eurostat's), converted at the ECB's yearly average rate.
    'ilostat_notes': ('https://rplumber.ilo.org/metadata/dic/?var=note_indicator&lang=en&format=.csv', 'ilostat_note_indicator.csv'),
    'ecb_rates': ('https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip', 'eurofxref-hist.zip'),
    # Taiwan (no ILOSTAT figures): the Ministry of Labor's Occupational Wage Survey on data.gov.tw (Open Government Data
    # License v1), one file per industry (data.gov.tw datasets 6648, 41685-41700): full-time employees and July's regular
    # monthly pay by occupation, each industry's total row code ending 000000000.
    'taiwan_wages_6648': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-020067-lEX', 'taiwan_mol_occupation_wages_6648.csv'),   # 礦業及土石採取業
    'taiwan_wages_41685': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030089-jka', 'taiwan_mol_occupation_wages_41685.csv'),   # 製造業
    'taiwan_wages_41686': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030090-LEO', 'taiwan_mol_occupation_wages_41686.csv'),   # 電力及燃氣供應業
    'taiwan_wages_41687': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030091-Fm9', 'taiwan_mol_occupation_wages_41687.csv'),   # 用水供應及污染整治業
    'taiwan_wages_41688': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030092-bB0', 'taiwan_mol_occupation_wages_41688.csv'),   # 營建工程業
    'taiwan_wages_41689': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030093-F0a', 'taiwan_mol_occupation_wages_41689.csv'),   # 批發及零售業
    'taiwan_wages_41690': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030094-xR6', 'taiwan_mol_occupation_wages_41690.csv'),   # 運輸及倉儲業
    'taiwan_wages_41691': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030095-O63', 'taiwan_mol_occupation_wages_41691.csv'),   # 住宿及餐飲業
    'taiwan_wages_41692': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030096-HbR', 'taiwan_mol_occupation_wages_41692.csv'),   # 出版影音及資通訊業
    'taiwan_wages_41693': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030097-Uz7', 'taiwan_mol_occupation_wages_41693.csv'),   # 金融及保險業
    'taiwan_wages_41694': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030098-Lwz', 'taiwan_mol_occupation_wages_41694.csv'),   # 不動產業
    'taiwan_wages_41695': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030099-AJQ', 'taiwan_mol_occupation_wages_41695.csv'),   # 專業、科學及技術服務業
    'taiwan_wages_41696': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030100-3AF', 'taiwan_mol_occupation_wages_41696.csv'),   # 支援服務業
    'taiwan_wages_41697': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030101-Q9u', 'taiwan_mol_occupation_wages_41697.csv'),   # 教育業
    'taiwan_wages_41698': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030102-fI8', 'taiwan_mol_occupation_wages_41698.csv'),   # 醫療保健及社會工作服務業
    'taiwan_wages_41699': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030103-BA5', 'taiwan_mol_occupation_wages_41699.csv'),   # 藝術、娛樂及休閒服務業
    'taiwan_wages_41700': ('https://apiservice.mol.gov.tw/OdService/download/A17000000J-030104-ZDJ', 'taiwan_mol_occupation_wages_41700.csv'),   # 其他服務業
    # Hong Kong (no ILOSTAT figures): the Census and Statistics Department's median monthly employment earnings by ISCO-08
    # major group (General Household Survey, table 210-06317, its public API; reuse with acknowledgement).
    'hk_earnings': ('https://www.censtatd.gov.hk/api/get.php?id=210-06317&lang=en&full_series=1', 'censtatd_210-06317.json'),
    'isco_soc': ('https://www.bls.gov/soc/ISCO_SOC_Crosswalk.xls', 'ISCO_SOC_Crosswalk.xls'),
    'soc_2010_2018': ('https://www.bls.gov/soc/2018/soc_2010_to_2018_crosswalk.xlsx', 'soc_2010_to_2018_crosswalk.xlsx'),
}
CREDITS = ('Pay outside the US: International Labour Organization, ILOSTAT (mean monthly earnings by occupation group, CC BY 4.0), '
           "scaled by each occupation's pay within its group from U.S. Bureau of Labor Statistics OEWS data, through BLS's "
           "occupation crosswalks; figures ILOSTAT gives in euros converted at the European Central Bank's reference rates. "
           "Taiwan: Ministry of Labor, Occupational Wage Survey (Open Government Data License, version 1). Hong Kong: Census and "
           "Statistics Department (General Household Survey; Annual Earnings and Hours Survey).")
FIRST_YEAR = 2018      # older ILOSTAT figures aren't used
MAX_UPLIFT_YEARS = 4   # a figure is brought forward at most this many years
GROUPS = {'1': 'Managers', '2': 'Professionals', '3': 'Technicians and associate professionals', '4': 'Clerical support workers',
          '5': 'Service and sales workers', '6': 'Skilled agricultural, forestry and fishery workers', '7': 'Craft and related trades workers',
          '8': 'Plant and machine operators and assemblers', '9': 'Elementary occupations', '0': 'Armed forces occupations'}
# ILO skill levels of the ISCO-08 major groups (the armed forces have none).
SKILL = {'1': 'L3-4', '2': 'L3-4', '3': 'L3-4', '4': 'L2', '5': 'L2', '6': 'L2', '7': 'L2', '8': 'L2', '9': 'L1'}
# Currencies a country's ILOSTAT figures may be in, by the year it changed: (country, before year): (old code, per euro).
EURO_CHANGEOVERS = {'HRV': (2023, 'HRK', 7.53450), 'BGR': (2026, 'BGN', 1.95583)}


def download(name, log=print):
    """A source file, downloaded once and kept in DATA_DIR; robots.txt is checked first (a site without one allows all)."""
    url, filename = SOURCES[name]
    path = DATA_DIR / filename
    if path.exists():
        return path
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = re.match(r'https://[^/]+', url).group(0)
    robots = urllib.robotparser.RobotFileParser()
    try:
        request = urllib.request.Request(f'{root}/robots.txt', headers={'User-Agent': se.user_agent()})
        robots.parse(urllib.request.urlopen(request, timeout=30).read().decode('utf-8', 'replace').splitlines())
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise PermissionError(f'{root}/robots.txt refused ({error.code})')
        robots.parse([])   # no robots.txt: everything allowed
    if not robots.can_fetch(se.CRAWLER_NAME, url):
        raise PermissionError(f'robots.txt disallows {url}')
    request = urllib.request.Request(url, headers={'User-Agent': se.user_agent()})
    path.write_bytes(urllib.request.urlopen(request, timeout=300).read())
    log(f'Downloaded {url} ({path.stat().st_size / 1e6:.1f} MB)')
    return path


# ── Occupations: SOC 2018 -> ISCO-08 major group ─────────────────────────────────────────────────
def _sheet(path, sheet, columns):
    """A crosswalk sheet from the row holding its column names on."""
    raw = pd.read_excel(path, sheet_name=sheet, header=None, dtype=str)
    start = next(i for i, row in raw.iterrows() if all(any(c.lower() in str(v).lower() for v in row.values) for c in columns))
    df = raw.iloc[start + 1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[start]]
    return df


def soc_groups():
    """{SOC 2018 code: ISCO-08 major group digit}: each SOC 2018 code's 2010 codes' ISCO codes, the commonest group."""
    isco = _sheet(download('isco_soc'), '2010 SOC to ISCO-08', ['2010 SOC Code', 'ISCO-08 Code'])
    by_2010 = {}
    for soc, code in zip(isco['2010 SOC Code'], isco['ISCO-08 Code']):
        if isinstance(soc, str) and isinstance(code, str) and code.strip()[:1].isdigit():
            by_2010.setdefault(soc.strip(), []).append(code.strip()[0])
    cross = pd.read_excel(download('soc_2010_2018'), header=None, dtype=str)
    start = next(i for i, row in cross.iterrows() if any('2010 SOC Code' in str(v) for v in row.values))
    cross = cross.iloc[start + 1:]
    header = [str(v) for v in pd.read_excel(download('soc_2010_2018'), header=None, dtype=str).iloc[start].values]
    cross.columns = header
    code2010 = next(c for c in header if '2010 SOC Code' in c)
    code2018 = next(c for c in header if '2018 SOC Code' in c)
    groups = {}
    for old, new in zip(cross[code2010], cross[code2018]):
        if isinstance(old, str) and isinstance(new, str):
            groups.setdefault(new.strip(), []).extend(by_2010.get(old.strip(), []))
    return {soc: max(set(digits), key=digits.count) for soc, digits in groups.items() if digits}


ESCO_PAGE = 50   # larger pages take ESCO ~30 s and sometimes time out
ESCO_API = 'https://ec.europa.eu/esco/api/search?language=en&type=occupation&full=true&limit={limit}&offset={page}'
ESCO_FILE = 'esco_occupations.json'


def _esco_page(limit, page):
    """One page of ESCO's occupations (the API's offset counts pages of `limit`), or None after repeated server errors."""
    request = urllib.request.Request(ESCO_API.format(limit=limit, page=page), headers={'User-Agent': se.user_agent()})
    for attempt in range(4):   # the API answers 500 now and then: a pause, then again
        try:
            return json.loads(urllib.request.urlopen(request, timeout=120).read())
        except urllib.error.HTTPError as error:
            if error.code < 500:
                raise
            time.sleep(5 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError):   # a dropped connection or timed-out handshake: again
            time.sleep(5 * (attempt + 1))
    return None


def _esco_records(start, count, log):
    """ESCO's occupations from row `start`, `count` of them: one page, or, when that page keeps failing, its rows in smaller
    pages (10, then 1; a record that never loads is skipped)."""
    for limit in (count, 10, 1):
        if limit > count or start % limit:
            continue
        pages = [_esco_page(limit, (start + i) // limit) for i in range(0, count, limit)]
        if all(pages):
            return [item for page in pages for item in page['_embedded']['results']], pages[0]['total']
        if limit == 1:
            log(f'ESCO: skipped {sum(p is None for p in pages)} record(s) from row {start}')
            return [item for page in pages if page for item in page['_embedded']['results']], next(p['total'] for p in pages if p)
    return [], None


def esco_occupations(log=print):
    """[{'isco': unit group, 'labels': {language: [preferred and alternative labels]}}] for ESCO's occupations, fetched
    once a page at a time (robots.txt allows /esco/) and kept in DATA_DIR (resumable from a partial file)."""
    path = DATA_DIR / ESCO_FILE
    partial = DATA_DIR / (ESCO_FILE + '.partial')
    if path.exists():
        return json.loads(path.read_text())
    state = json.loads(partial.read_text()) if partial.exists() else {'next': 0, 'total': None, 'items': []}
    while state['total'] is None or state['next'] < state['total']:
        items, total = _esco_records(state['next'], ESCO_PAGE, log)
        state['total'] = total if total is not None else state['total']
        for item in items:
            labels = {}
            for field in ('preferredLabel', 'alternativeLabel'):
                for language, value in (item.get(field) or {}).items():
                    labels.setdefault(language, []).extend(value if isinstance(value, list) else [value])
            code = str(item.get('code') or '').split('.')[0]
            if code.isdigit() and len(code) == 4:
                state['items'].append({'isco': code, 'labels': labels})
        state['next'] += ESCO_PAGE
        partial.write_text(json.dumps(state, ensure_ascii=False))
        time.sleep(1)
    path.write_text(json.dumps(state['items'], ensure_ascii=False))
    partial.unlink(missing_ok=True)
    log(f"ESCO: {len(state['items'])} occupations")
    return state['items']


ESCO_CODES_API = 'https://ec.europa.eu/esco/api/search?language=en&type=occupation&full=false&limit={limit}&offset={page}'
ESCO_CODES_FILE = 'esco_occupation_codes.json'


def esco_occupation_codes(log=print):
    """{ESCO occupation id (its URI's last part): [ISCO-08 unit group, English title]}: how EURES codes each ad's occupation
    (`jobCategoriesCodes`; experiments/2026-10-06_world_salary_eures_occupations). ESCO's light listing, 100 a page, kept in
    DATA_DIR."""
    path = DATA_DIR / ESCO_CODES_FILE
    if path.exists():
        return json.loads(path.read_text())
    codes, page, total = {}, 0, None
    while total is None or page * 100 < total:
        request = urllib.request.Request(ESCO_CODES_API.format(limit=100, page=page), headers={'User-Agent': se.user_agent()})
        data = json.loads(urllib.request.urlopen(request, timeout=120).read())
        total = data['total']
        for item in data['_embedded']['results']:
            unit = str(item.get('code') or '').split('.')[0]
            if unit.isdigit() and len(unit) == 4:
                codes[item['uri'].rsplit('/', 1)[-1]] = [unit, item.get('title') or '']
        page += 1
        time.sleep(1)
    path.write_text(json.dumps(codes, ensure_ascii=False))
    log(f'ESCO: {len(codes)} occupation codes')
    return codes


def coded_occupation(meta):
    """The ESCO occupation id a job's source coded it with (the first `esco_occupation` meta pair), or None."""
    return next((pair[1] for pair in meta or [] if isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] == 'esco_occupation'), None)


# The languages a country's job titles are written in (ESCO's language codes); English is tried everywhere after them.
# Norway's ESCO labels are its preferred ones only, so Danish and Swedish, close to Norwegian, follow them.
COUNTRY_LANGUAGES = {
    'FRA': ['fr'], 'DEU': ['de'], 'AUT': ['de'], 'CHE': ['de', 'fr', 'it'], 'LIE': ['de'], 'BEL': ['nl', 'fr', 'de'], 'NLD': ['nl'],
    'LUX': ['fr', 'de'], 'ESP': ['es'], 'ITA': ['it'], 'PRT': ['pt'], 'POL': ['pl'], 'CZE': ['cs'], 'SVK': ['sk'], 'HUN': ['hu'],
    'ROU': ['ro'], 'BGR': ['bg'], 'HRV': ['hr'], 'SVN': ['sl'], 'EST': ['et'], 'LVA': ['lv'], 'LTU': ['lt'], 'GRC': ['el'],
    'CYP': ['el'], 'MLT': ['mt'], 'SWE': ['sv'], 'DNK': ['da'], 'FIN': ['fi', 'sv'], 'NOR': ['no', 'da', 'sv'], 'ISL': ['is'], 'IRL': ['ga'],
    'CAN': ['fr'], 'MEX': ['es'], 'ARG': ['es'], 'CHL': ['es'], 'COL': ['es'], 'PER': ['es'], 'URY': ['es'], 'CRI': ['es'],
    'DOM': ['es'], 'GTM': ['es'], 'BRA': ['pt'], 'MAR': ['fr', 'ar'], 'EGY': ['ar'], 'ARE': ['ar'], 'SAU': ['ar'], 'QAT': ['ar'],
}


# Titles in a country's own language carry what the English cleaner (salary_estimate.normalize_title) doesn't know as noise
# (experiments/2026-10-06_world_salary_gaps.ipynb): gender endings ("Lehrer/in", "Mitarbeiter:in", "Kaufmann/-frau",
# "MitarbeiterIn"), "m/w/d" outside brackets, a share of a week ("100%", "80-100 %") or hours ("19-26 h/Wo."), Swiss
# diploma letters ("EFZ", "HF"), and a trailing phrase saying where or for whom ("für unsere Einrichtung", "gesucht",
# "till AdeoCare i Märsta", "til Våler kommune", "bij Albert Heijn"). local_title() takes them out; a title nothing
# matched is tried again as what's left, and only an exact match counts (a near match of the shorter title was wrong about
# half the time: "Pflegefachhelfer" read as a car mechanic's helper).
LOCAL_NOISE = [
    r'(?i)\b(?:[mwfdx]\s*/\s*){2,3}[mwfdx]\b', r'(?i)\b(?:all|alle)\s+(?:genders|geschlechter)\b',
    r'(?<=[a-zäöüßåæø])(?:/-?|:|\*|_)(?:in|innen|frau|mann|bursch|kraft)\b', r'(?<=[a-zäöüß])In(?:nen)?\b', r'/-\w+',
    r'\b\d{1,3}\s*(?:-\s*\d{1,3}\s*)?%', r'\b\d+(?:[.,]\d+)?(?:\s*-\s*\d+(?:[.,]\d+)?)?\s*(?:h|std|stunden|timer|tim)\b\.?(?:\s*/\s*\w+\.?)?',
    r'\b(?:EFZ|EBA|HF|FH|NDS|dipl\.?|H/F|F/H)(?=\s|$)',
]
LOCAL_CUTS = {
    'de': r'\s+(?:für\s+(?:unser\w*|die|den|das|dem|eine?n?|uns|sofort|\d)|gesucht\b|ab\s+sofort|bei\s+|in\s+(?:Voll|Teil)zeit|'
          r'im\s+Raum|in\s+(?:der\s+)?Region|(?:in\s+)?(?:Voll|Teil)zeit\b|mit\s+|\d)',
    'sv': r'\s+(?:(?:till|sökes|söker|inom|med|hos)\b|i\s+[A-ZÅÄÖ]|på\s+[A-ZÅÄÖ]|för\s+[A-ZÅÄÖ]|\d)',
    'no': r'\s+(?:(?:til|søkes|søker|ved|hos|innen)\b|i\s+[A-ZÆØÅ]|på\s+[A-ZÆØÅ]|\d)',
    'da': r'\s+(?:(?:til|søges|søger|hos|ved)\b|i\s+[A-ZÆØÅ]|\d)',
    'nl': r'\s+(?:bij\b|voor\s+(?:de|het|een|onze?)\b|in\s+[A-Z]|regio\b|\d)',
    'fr': r"\s+(?:pour\s+(?:notre|nos|la|le|les|l')|chez\b|à\s+[A-ZÉ]|en\s+(?:CDI|CDD|alternance)\b|\d)",
}


# Labels too general to name an occupation on their own ("Mitarbeiter" is filed under policy administration): a cleaned
# title matching only one of these keeps no match.
GENERIC_LABELS = {'mitarbeiter', 'mitarbeiterin', 'helfer', 'helferin', 'fachkraft', 'assistent', 'assistentin', 'medarbetare',
                  'medarbeider', 'medarbejder', 'medewerker', 'employe', 'employee', 'mann', 'frau', 'kraft', 'operator', 'sachbearbeiter',
                  'specialist', 'spezialist', 'experte', 'expert', 'berater', 'consultant', 'manager', 'leiter', 'techniker', 'tekniker',
                  'tecnico', 'tecnica', 'technicien', 'technicienne', 'tecnico a'}


# Languages that write an occupation as one compound with its head last ("Fachverkäufer", "Fältsäljare", "Bedrijfswagenmonteur"):
# a title word nothing matches is read by its ending when that ending is one of these occupation heads (ESCO's label for
# the head gives the occupation). Any ending that was a label read wrong too often ("Quereinsteiger" as a mine's
# "Steiger", "Trockenbauer" as a farmer, "Maschinenbediener" as a servant), so only these count.
# (Swedish "sekreterare" is left out: a "Socialsekreterare" is a social worker.)
COMPOUNDING = {'de', 'sv', 'no', 'da', 'nl'}
COMPOUND_HEADS = {
    'de': ['verkaufer', 'verkauferin', 'pfleger', 'pflegerin', 'monteur', 'monteurin', 'fahrer', 'fahrerin', 'erzieher', 'erzieherin',
           'tischler', 'tischlerin', 'schreiner', 'buchhalter', 'buchhalterin', 'mechatroniker', 'mechaniker', 'disponent', 'disponentin',
           'koch', 'kochin', 'schlosser', 'kellner', 'kellnerin', 'elektriker', 'elektroniker', 'lagerist', 'jurist', 'juristin', 'polizist',
           'informatiker', 'maler', 'maurer', 'installateur', 'schweisser', 'kassierer', 'kassiererin', 'lehrer', 'lehrerin', 'padagoge',
           'padagogin', 'therapeut', 'therapeutin', 'arzt', 'arztin', 'apotheker', 'gartner', 'friseur', 'backer', 'konditor', 'metzger',
           'fleischer', 'florist', 'optiker', 'akustiker', 'hausmeister', 'dachdecker', 'zimmerer', 'klempner', 'sekretar', 'sekretarin'],
    'sv': ['saljare', 'skoterska', 'pedagog', 'lakare', 'larare', 'kock', 'snickare', 'montor', 'elektriker', 'chauffor', 'forare',
           'svetsare', 'terapeut', 'frisor', 'lagerarbetare', 'vardare', 'mekaniker', 'ekonom', 'testare'],
    'no': ['selger', 'sykepleier', 'laerer', 'montor', 'elektriker', 'sjafor', 'kokk', 'snekker', 'mekaniker', 'terapeut', 'pedagog'],
    'da': ['saelger', 'sygeplejerske', 'laerer', 'montor', 'elektriker', 'chauffor', 'kok', 'tomrer', 'mekaniker', 'terapeut', 'paedagog'],
    'nl': ['monteur', 'timmerman', 'bankwerker', 'lasser', 'chauffeur', 'verkoper', 'verkoopster', 'verpleegkundige', 'beveiliger',
           'schilder', 'metselaar', 'elektricien', 'kok', 'leraar', 'therapeut', 'fysiotherapeut', 'magazijnmedewerker', 'loodgieter'],
}


def compound_head(text, exact, language):
    """For one of the title's words (in order) that ends in a COMPOUND_HEADS head of the language: its longest ending that
    is an exact one-word label, the head itself included ("Zootierpfleger" -> "tierpfleger", an animal keeper, not a care
    assistant; "Elektrogabelstaplerfahrer" -> "gabelstaplerfahrer", though "fahrer" alone has no label). None when none."""
    heads = sorted(COMPOUND_HEADS.get(language, []), key=len, reverse=True)
    for word in re.findall(r'[a-z]+', se.normalize_title(text)):
        head = next((h for h in heads if word.endswith(h) and len(word) > len(h)), None)
        if not head:
            continue
        for start in range(1, len(word) - len(head) + 1):
            ending = word[start:]
            if ending in exact and ending not in GENERIC_LABELS:
                return ending
    return None


# Germany's Federal Employment Agency adds its own name for the occupation in brackets after the employer's title (EURES's
# German ads: "Pflegefachkraft (m/w/d) (Altenpfleger/in)", "… (Fachverkäufer/in - Lebensmittelhandwerk (Bäckerei))"):
# a standard label, so it's tried first for a title nothing matched (experiments/2026-10-06_world_salary_official_occupations).
OFFICIAL_GENDER_FORM = re.compile(r'/-?[^\W\d_]*(?:in|innen|frau|mann|ärztin)\b')
OFFICIAL_NEAR = 0.7   # a near match on the label counts from this score, when every word of it is in the label


def official_occupation(title):
    """The occupation named in the title's last bracket, its gender form and specialism (" - …") taken out; '' when the
    last bracket isn't one ("(m/w/d)")."""
    text = str(title or '').rstrip()
    if not text.endswith(')'):
        return ''
    depth = 0
    for start in range(len(text) - 1, -1, -1):
        depth += (text[start] == ')') - (text[start] == '(')
        if depth == 0:
            break
    inner = text[start + 1:-1]
    if depth or not OFFICIAL_GENDER_FORM.search(inner):
        return ''
    inner = re.split(r'\s+-\s+', inner)[0]
    for pattern in LOCAL_NOISE:
        inner = re.sub(pattern, ' ', inner)
    return re.sub(r'\s+', ' ', inner).strip(' -,;:|/')


def words_held(label, text):
    """Every word of an ESCO label is one of the text's: equal to one, inside one (4+ letters), or one with a gender ending
    ("Lernbetreuerin" for "Lernbetreuer"). "IT Servicetechniker" isn't a "Servicetechniker", "Busfahrlehrer" isn't a
    "Busfahrer", and a label more specific than the text isn't it ("Webmaschineneinrichter", "Polierer" for "Polier")."""
    mine = re.findall(r'[a-z]+', text)
    return all(any(w == m or (len(w) >= 4 and w in m) or (w.startswith(m) and w[len(m):] in ('in', 'innen')) for m in mine)
               for w in re.findall(r'[a-z]+', label))


def local_title(title, area):
    """The title as the matcher reads it in a country's own languages: its local noise taken out and any trailing
    where-or-for-whom phrase cut; '' when that changes nothing."""
    text = re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', str(title or ''))
    for pattern in LOCAL_NOISE:
        text = re.sub(pattern, ' ', text)
    # Two occupations joined by a bare slash ("Verkäufer/Kassierer") are two parts.
    text = re.sub(r'(?<=\w)/(?=[A-ZÄÖÜÅÆØ])', ' - ', text)
    for language in COUNTRY_LANGUAGES.get(area, []):
        cut = LOCAL_CUTS.get(language)
        if cut:
            text = re.split(cut, text, maxsplit=1)[0]
    text = re.sub(r'\s+', ' ', text).strip(' -,;:|')
    return text if text and text.lower() != str(title or '').strip().lower() else ''


FOLDS = {'ß': 'ss', 'æ': 'ae', 'œ': 'oe', 'ø': 'o', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i'}


def fold(text):
    """Accents folded ("Infirmière diplômée d'État" -> "Infirmiere diplomee d'Etat"), as the server's searchText.foldAccents:
    the title normaliser keeps only a-z, so an accented letter would split a word."""
    text = unicodedata.normalize('NFKD', str(text or ''))
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    return ''.join(FOLDS.get(ch, FOLDS.get(ch.lower(), ch)) for ch in text)


# Cyrillic (Bulgarian) and Greek letters in Latin ones (after folding and lower-casing), for ESCO's labels and titles alike:
# the title normaliser keeps only a-z, so "Медицинска сестра" would otherwise have no words at all.
TRANSLITERATION = {
    **dict(zip('абвгдезийклмнопрстуфхцчшщъьюяёэыі', ['a', 'b', 'v', 'g', 'd', 'e', 'z', 'i', 'y', 'k', 'l', 'm', 'n', 'o', 'p', 'r', 's', 't', 'u', 'f',
                                                    'h', 'ts', 'ch', 'sh', 'sht', 'a', 'y', 'yu', 'ya', 'e', 'e', 'y', 'i'])),
    'ж': 'zh',
    **dict(zip('αβγδεζηθικλμνξοπρσςτυφχψω', ['a', 'v', 'g', 'd', 'e', 'z', 'i', 'th', 'i', 'k', 'l', 'm', 'n', 'x', 'o', 'p', 'r', 's', 's', 't', 'y', 'f',
                                             'ch', 'ps', 'o'])),
}


def latin(text):
    """A title or label as ESCO matching reads it: accents folded, lower case, Cyrillic and Greek in Latin letters."""
    return ''.join(TRANSLITERATION.get(ch, ch) for ch in fold(text).lower())


def languages(area):
    """The ESCO languages to match a country's titles in, its own first, then English."""
    return [*COUNTRY_LANGUAGES.get(area, []), 'en']


def label_forms(label):
    """A label and, when it gives two forms ("Lagerarbeiter/Lagerarbeiterin", "infirmier/infirmière"), each on its own."""
    parts = [part.strip() for part in re.split(r'\s*/\s*', label) if len(part.strip()) >= 3]
    return [label, *parts] if len(parts) > 1 else [label]


def esco_rows(occupations, codes):
    """{language: [(label, ISCO unit group)]} for the unit groups in `codes` ('en-us' labels count as English)."""
    rows = {}
    for occupation in occupations:
        if occupation['isco'] not in codes:
            continue
        for language, labels in occupation['labels'].items():
            rows.setdefault('en' if language == 'en-us' else language, []).extend(
                (latin(form), occupation['isco']) for label in labels for form in label_forms(label))
    return rows


def isco_socs():
    """{ISCO-08 unit group: [SOC 2018 codes]} through BLS's crosswalks."""
    isco = _sheet(download('isco_soc'), 'ISCO-08 to 2010 SOC', ['ISCO-08 Code', '2010 SOC Code'])
    to2010 = {}
    for code, soc in zip(isco['ISCO-08 Code'], isco['2010 SOC Code']):
        if isinstance(code, str) and isinstance(soc, str):
            to2010.setdefault(code.strip(), set()).add(soc.strip())
    raw = pd.read_excel(download('soc_2010_2018'), header=None, dtype=str)
    start = next(i for i, row in raw.iterrows() if any('2010 SOC Code' in str(v) for v in row.values))
    header = [str(v) for v in raw.iloc[start].values]
    cross = raw.iloc[start + 1:]
    cross.columns = header
    to2018 = {}
    for old, new in zip(cross[next(c for c in header if '2010 SOC Code' in c)], cross[next(c for c in header if '2018 SOC Code' in c)]):
        if isinstance(old, str) and isinstance(new, str):
            to2018.setdefault(old.strip(), set()).add(new.strip())
    return {code: sorted({new for old in socs for new in to2018.get(old, ())}) for code, socs in to2010.items()}


# ── Countries' earnings ──────────────────────────────────────────────────────────────────────────
ALIASES = {  # our country buckets' names that ILOSTAT writes otherwise
    'united kingdom': 'GBR', 'taiwan': 'TWN', 'south korea': 'KOR', 'korea': 'KOR', 'russia': 'RUS', 'vietnam': 'VNM',
    'czechia': 'CZE', 'czech republic': 'CZE', 'turkey': 'TUR', 'turkiye': 'TUR', 'iran': 'IRN', 'bolivia': 'BOL',
    'venezuela': 'VEN', 'tanzania': 'TZA', 'moldova': 'MDA', 'syria': 'SYR', 'laos': 'LAO', 'hong kong': 'HKG',
    'macau': 'MAC', 'macao': 'MAC', 'palestine': 'PSE', 'north macedonia': 'MKD', 'ivory coast': 'CIV', 'slovakia': 'SVK',
    'netherlands': 'NLD', 'united states': 'USA', 'united arab emirates': 'ARE', 'philippines': 'PHL', 'congo': 'COG',
    'democratic republic of the congo': 'COD', 'kosovo': 'KOS',
}
CURRENCIES = {  # ISO 4217 code of a country's ILOSTAT figures (today's currency)
    'AUT': 'EUR', 'BEL': 'EUR', 'CYP': 'EUR', 'DEU': 'EUR', 'EST': 'EUR', 'ESP': 'EUR', 'FIN': 'EUR', 'FRA': 'EUR', 'GRC': 'EUR',
    'HRV': 'EUR', 'IRL': 'EUR', 'ITA': 'EUR', 'LTU': 'EUR', 'LUX': 'EUR', 'LVA': 'EUR', 'MLT': 'EUR', 'NLD': 'EUR', 'PRT': 'EUR',
    'SVN': 'EUR', 'SVK': 'EUR', 'BGR': 'EUR', 'GBR': 'GBP', 'CAN': 'CAD', 'AUS': 'AUD', 'NZL': 'NZD', 'CHE': 'CHF', 'SWE': 'SEK',
    'NOR': 'NOK', 'DNK': 'DKK', 'POL': 'PLN', 'CZE': 'CZK', 'HUN': 'HUF', 'ROU': 'RON', 'ISL': 'ISK', 'JPN': 'JPY', 'CHN': 'CNY',
    'HKG': 'HKD', 'TWN': 'TWD', 'SGP': 'SGD', 'IND': 'INR', 'KOR': 'KRW', 'MEX': 'MXN', 'BRA': 'BRL', 'ZAF': 'ZAR', 'ISR': 'ILS',
    'TUR': 'TRY', 'MYS': 'MYR', 'PHL': 'PHP', 'THA': 'THB', 'IDN': 'IDR', 'ARE': 'AED', 'SAU': 'SAR', 'CHL': 'CLP', 'COL': 'COP',
    'ARG': 'ARS', 'PER': 'PEN', 'NGA': 'NGN', 'KEN': 'KES', 'EGY': 'EGP', 'VNM': 'VND', 'SRB': 'RSD', 'UKR': 'UAH', 'PAK': 'PKR',
    'BGD': 'BDT', 'LKA': 'LKR', 'CRI': 'CRC', 'URY': 'UYU', 'DOM': 'DOP', 'GTM': 'GTQ', 'MAR': 'MAD', 'GHA': 'GHS', 'QAT': 'QAR',
    # Version 11 (experiments/2026-10-07_world_salary_more_countries): countries with ILOSTAT occupation figures from 2022 on
    # and no currency collapse since. Ecuador and El Salvador use the US dollar; Panama's balboa is the dollar at par
    # (PAR_CURRENCIES) and its job ads post dollars. Left out: Tunisia, the Maldives (2019), Myanmar (2020), Russia, Belarus,
    # Uganda, Ethiopia (2021, or a currency floated since), Lebanon and Venezuela (collapsed), Macau (2018).
    'JOR': 'JOD', 'ECU': 'USD', 'PAN': 'USD', 'BIH': 'BAM', 'HND': 'HNL', 'SLV': 'USD', 'ALB': 'ALL', 'MUS': 'MUR', 'BOL': 'BOB',
    'UZB': 'UZS', 'AZE': 'AZN', 'MDA': 'MDL', 'KHM': 'KHR', 'AGO': 'AOA', 'RWA': 'RWF', 'PRY': 'PYG', 'TZA': 'TZS', 'BHS': 'BSD',
    'CIV': 'XOF',
}
# A currency pegged at par to another: its figures read as that one's (no rate is published for it).
PAR_CURRENCIES = {'PAB': 'USD'}


def country_codes():
    """{lower-case country name: ISO3} from ILOSTAT's areas, with ALIASES."""
    areas = pd.read_csv(download('ilostat_areas'), encoding='utf-8-sig')
    names = {}
    for code, label in zip(areas['ref_area'], areas['ref_area.label']):
        names[str(label).lower()] = code
        names[re.sub(r'\s*\(.*\)|,.*', '', str(label)).strip().lower()] = code
    return {**names, **ALIASES}


def ecb_yearly_rates():
    """{(currency, year): units per euro, the ECB reference rates' yearly mean}; EUR is 1."""
    with zipfile.ZipFile(download('ecb_rates')) as archive:
        rates = pd.read_csv(archive.open(archive.namelist()[0]))
    rates['year'] = pd.to_datetime(rates['Date']).dt.year
    long = rates.drop(columns=['Date']).melt(id_vars='year', var_name='currency', value_name='rate')
    long['rate'] = pd.to_numeric(long['rate'], errors='coerce')
    means = long.dropna().groupby(['currency', 'year'])['rate'].mean()
    return {(currency.strip(), int(year)): float(rate) for (currency, year), rate in means.items()}


def in_local_currency(rows):
    """ILOSTAT rows with obs_value in the country's own currency (CURRENCIES): a row whose notes give another currency
    (Eurostat's euro figures for Sweden, Poland...) is converted at that year's ECB average rate (its latest year's when the
    year has none yet); a row that can't be converted is dropped."""
    notes = pd.read_csv(download('ilostat_notes'), encoding='utf-8-sig')
    labels = dict(zip(notes['note_indicator'], notes['note_indicator.label']))
    rates = ecb_yearly_rates()
    latest = {}
    for currency, year in rates:
        latest[currency] = max(latest.get(currency, year), year)

    def rate(currency, year):
        if currency == 'EUR':
            return 1.0
        return rates.get((currency, year)) or rates.get((currency, latest.get(currency, -1)))

    def converted(row):
        local = CURRENCIES.get(row['ref_area'])
        currency = next((m.group(1) for part in str(row['note_indicator']).split('_') if part.startswith('T30:')
                         for m in [re.search(r'\(([A-Z]{3})\)\s*$', labels.get(part, ''))] if m), local)
        currency = PAR_CURRENCIES.get(currency, currency)
        if not local or currency == local:
            return row['obs_value']
        source, target = rate(currency, int(row['time'])), rate(local, int(row['time']))
        return row['obs_value'] / source * target if source and target else np.nan

    rows = rows.copy()
    rows['obs_value'] = rows.apply(converted, axis=1)
    return rows.dropna(subset=['obs_value'])


# The survey's major occupation groups (Taiwan's classification follows ISCO-08's; crafts and machine operators are one
# group in it) -> ISCO-08 major group digits.
TAIWAN_GROUPS = {'主管及監督人員': ['1'], '專業人員': ['2'], '技術員及助理專業人員': ['3'], '事務支援人員': ['4'],
                 '服務及銷售工作人員': ['5'], '技藝、機械設備操作及組裝人員': ['7', '8'], '基層技術工及勞力工': ['9']}


# The household survey's groups (its codes aren't ISCO's) -> ISCO-08 major groups. Its "Elementary occupations" (HK$6,000 a
# month) counts the live-in foreign domestic helpers, so ISCO 9 is the Annual Earnings and Hours Survey's figure for
# employees instead (it leaves them out): HK$14,300 a month in May-June 2024, the median monthly wage of elementary
# occupations, all employees (Report on Annual Earnings and Hours Survey 2024, Table 1.5, C&SD).
HK_GROUPS = {'Managers': '1', 'Professionals': '2', 'Associate professionals': '3', 'Clerical support workers': '4',
             'Services and sales workers': '5', 'Craft and related trades workers': '7', 'Plant and machine operators and assemblers': '8'}
HK_ELEMENTARY = (14300, 2024)


def hong_kong_figures():
    """{('HKG', kind, key): (annual, year, 'HKD')}: the latest year's median monthly employment earnings x 12 for each ISCO-08
    major group (HK_GROUPS; ISCO 9 from HK_ELEMENTARY) and for all employed persons (both sexes)."""
    rows = [row for row in json.loads(download('hk_earnings').read_text())['dataSet']
            if row.get('freq') == 'Y' and row.get('SEX') == '' and isinstance(row.get('figure'), (int, float))]
    year = max(int(row['period']) for row in rows)
    figures = {('HKG', 'group', '9'): (HK_ELEMENTARY[0] * 12, HK_ELEMENTARY[1], 'HKD')}
    for row in rows:
        if int(row['period']) != year:
            continue
        if row['MOCCDesc'] == 'Total':
            figures[('HKG', 'total', '')] = (row['figure'] * 12, year, 'HKD')
        elif row['MOCCDesc'] in HK_GROUPS:
            figures[('HKG', 'group', HK_GROUPS[row['MOCCDesc']])] = (row['figure'] * 12, year, 'HKD')
    return figures


def taiwan_figures():
    """{('TWN', kind, key): (annual mean, year, 'TWD')}: each group's July regular monthly pay x 12, its employees across
    every industry weighting it; a skill level's and the total's from the groups in them."""
    rows = []
    for name in sorted(n for n in SOURCES if n.startswith('taiwan_wages_')):
        frame = pd.read_csv(download(name), encoding='utf-8-sig', dtype=str)
        frame.columns = ['n', 'year', 'occupation', 'industry', 'employees', 'monthly', 'annual']
        rows.append(frame[frame['industry'].str.endswith('000000000') & frame['occupation'].isin(TAIWAN_GROUPS)])
    df = pd.concat(rows)
    df['employees'] = pd.to_numeric(df['employees'], errors='coerce')
    df['monthly'] = pd.to_numeric(df['monthly'], errors='coerce')
    df = df.dropna(subset=['employees', 'monthly'])
    year = int(df['year'].max())
    sums = {occupation: (float(part['employees'].sum()), float((part['employees'] * part['monthly']).sum()))
            for occupation, part in df.groupby('occupation')}
    def mean(digits):
        # Each survey group once (crafts and machine operators are one group for digits 7 and 8).
        groups = {occupation for occupation, its in TAIWAN_GROUPS.items() if occupation in sums and set(its) & set(digits)}
        employees = sum(sums[g][0] for g in groups)
        return sum(sums[g][1] for g in groups) / employees * 12 if employees else None
    figures = {('TWN', 'group', d): (mean([d]), year, 'TWD') for its in TAIWAN_GROUPS.values() for d in its if mean([d])}
    for level in set(SKILL.values()):
        value = mean([d for d, l in SKILL.items() if l == level])
        if value:
            figures[('TWN', 'skill', level)] = (value, year, 'TWD')
    figures[('TWN', 'total', '')] = (mean(list(GROUPS)), year, 'TWD')
    return figures


def taiwan_categories():
    """The survey's fine occupations (家庭照顧服務員 is matched to them, 健康照顧人員(含看護、月子照護)): [(name, ISCO digit of its
    major group, monthly pay)], each one's July regular monthly pay weighted by its full-time employees across the industries
    (a figure the survey withholds, "-", is left out)."""
    rows = []
    for name in sorted(n for n in SOURCES if n.startswith('taiwan_wages_')):
        frame = pd.read_csv(download(name), encoding='utf-8-sig', dtype=str)
        frame.columns = ['n', 'year', 'occupation', 'industry', 'employees', 'monthly', 'annual']
        frame = frame[frame['industry'].str.endswith('000000000')].copy()
        group, groups = None, []
        for occupation in frame['occupation']:   # each fine occupation follows its major group's row
            group = occupation if occupation in TAIWAN_GROUPS else group
            groups.append(group)
        frame['group'] = groups
        rows.append(frame[~frame['occupation'].isin(TAIWAN_GROUPS)])
    df = pd.concat(rows)
    df['employees'] = pd.to_numeric(df['employees'], errors='coerce')
    df['monthly'] = pd.to_numeric(df['monthly'], errors='coerce')
    df = df.dropna(subset=['employees', 'monthly', 'group'])
    df['pay'] = df['employees'] * df['monthly']
    out = df.groupby(['occupation', 'group']).agg(employees=('employees', 'sum'), pay=('pay', 'sum')).reset_index()
    return [(row.occupation, TAIWAN_GROUPS[row.group][0], row.pay / row.employees) for row in out.itertuples() if row.employees > 0]


# Words a Taiwanese ad adds around the occupation: the hours or contract, seniority, a hiring call.
TAIWAN_NOISE = ['正職', '兼職', '計時', '全職', '約聘', '派遣', '誠徵', '急徵', '徵才', '招募', '早班', '中班', '晚班', '夜班', '大夜班', '小夜班',
                '輪班', '日班', '假日', '資深', '高級', '儲備', '實習', '工讀生', '工讀', '學徒', '無經驗可', '可', '經驗', '歡迎', '現場', '活動']


TAIWAN_ROLES = ['工程師', '技術員', '技術工', '專業人員', '事務人員', '操作人員', '作業人員', '人員', '師', '員', '工']


# A bracket's example too general to name the occupation: "管理" in 運輸事務人員(含稽查、調度、管理、航務) made every title with
# 管理 in it (倉庫管理員, 大樓管理員, 連鎖店管理人員) a transport clerk (experiments/2026-10-06_world_salary_taiwan_categories).
TAIWAN_GENERIC_EXAMPLES = {'管理'}
# What job ads call a survey occupation that its name doesn't say, by hand (the same notebook): quality assurance (品保),
# not underwriting (核保); a warehouse keeper (倉管), a stock clerk; logistics and packing staff, labourers; a building's
# caretaker (the list's role word makes the name's own item "建築物管理員人員"); a preschool's educare staff (教保員, which
# 品保員 would otherwise take).
TAIWAN_EXTRA_FORMS = {
    '學前教育人員': ['教保員', '教保人員', '幼教老師', '幼兒園教師'],
    '品管、工管及生管工程師': ['品保工程師'],
    '品管、工管及生管技術員': ['品保人員', '品保技術員', '品保員'],
    '建築物管理員、保全及警衛人員': ['建築物管理員', '大樓管理員', '社區管理員'],
    '存貨事務人員': ['倉管人員', '倉管員', '倉儲人員', '倉庫管理員', '物管人員', '資材人員'],
    '勞力工(含理貨員、行李搬運工)': ['物流人員', '包裝人員', '包裝作業員', '包裝工'],
}


def taiwan_forms(name, extra=True):
    """The texts a survey occupation is known by: its name without the bracket, each item of a list in it with the list's
    role word ("品管、工管及生管工程師": 品管工程師, 工管工程師, 生管工程師), the examples its bracket names ("(含看護、月子照護)":
    看護, 月子照護) but TAIWAN_GENERIC_EXAMPLES, and TAIWAN_EXTRA_FORMS (`extra`: False as version 8 read them)."""
    main = re.sub(r'[(（][^)）]*[)）]', '', name).strip()
    examples = [part for inner in re.findall(r'[(（]含?([^)）]*)[)）]', name) for part in re.split(r'[、/]|及', inner) if len(part) >= 2]
    if extra:
        examples = [part for part in examples if part not in TAIWAN_GENERIC_EXAMPLES] + TAIWAN_EXTRA_FORMS.get(name, [])
    parts = [part for part in re.split(r'[、/]|及', main) if part]
    role = next((r for r in TAIWAN_ROLES if parts and parts[-1].endswith(r)), '')
    items = [part if part.endswith(role) or not role else part + role for part in parts]
    return list(dict.fromkeys(f for f in [main, *items, *examples] if len(f) >= 2))


def taiwan_title(title):
    """A Chinese job title's occupation words: outside brackets, its part (between "-", "_" or "/") with the most Chinese
    characters ("監工工程師-W1台南區": 監工工程師; "兼職-大夜班門市人員": 大夜班門市人員), without TAIWAN_NOISE, Chinese characters only."""
    text = re.sub(r'【[^】]*】|《[^》]*》|\[[^\]]*\]|[(（][^)）]*[)）]', ' ', str(title or ''))
    parts = [part for part in re.split(r'[-_－–—/／|]', text) if part.strip()] or ['']
    text = max(parts, key=lambda part: len(re.findall(r'[\u4e00-\u9fff]', part)))
    for word in sorted(TAIWAN_NOISE, key=len, reverse=True):
        text = text.replace(word, ' ')
    return ' '.join(re.findall(r'[\u4e00-\u9fff]+', text))


TAIWAN_MIN_SCORE = 0.4        # a Chinese title's match counts from this score
TAIWAN_HIGH_PAY = 60000       # an occupation paying more a month (managers, doctors, pilots, traders) needs
TAIWAN_HIGH_PAY_SCORE = 0.8   # this score: a wrong match there lands far off (experiments/2026-10-06_world_salary_taiwan_chinese)
TAIWAN_SPREAD = (0.8, 1.25)   # the survey gives one average: the range around it


class TaiwanTitles:
    """Chinese titles -> the survey's fine occupations, by character 1-2-gram TF-IDF cosine over taiwan_forms."""

    def __init__(self, extra_forms=True):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.categories = taiwan_categories()
        self.forms = [(form, i) for i, (name, _, _) in enumerate(self.categories) for form in taiwan_forms(name, extra_forms)]
        self.vectorizer = TfidfVectorizer(analyzer='char', ngram_range=(1, 2), sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform([form for form, _ in self.forms])

    def match(self, titles):
        """[(category index, matched form, score) or (None, '', 0.0)] per title; a title with no Chinese words gets none."""
        texts = [taiwan_title(t) for t in titles]
        out = [(None, '', 0.0)] * len(titles)
        todo = [i for i, text in enumerate(texts) if text]
        if not todo:
            return out
        sims = self.vectorizer.transform([texts[i] for i in todo]) @ self.matrix.T
        for row, i in enumerate(todo):
            r = sims.getrow(row)
            if r.nnz:
                j = int(r.indices[r.data == r.data.max()].min())
                out[i] = (self.forms[j][1], self.forms[j][0], float(r.data.max()))
        return out


class CountryEarnings:
    """{(ISO3, kind, key): (annual mean today, figure's year, currency)} from ILOSTAT: kind 'group' (an ISCO-08 major
    group's digit), 'skill' (an ILO skill level) or 'total' (all employees, key '')."""

    def __init__(self, today=2026, convert=True):
        """`convert`: rows in another currency converted (False: as version 3 read them, for comparison)."""
        local = in_local_currency if convert else (lambda rows: rows)
        df = local(pd.read_csv(download('ilostat_earnings'), encoding='utf-8-sig'))
        totals = local(pd.read_csv(download('ilostat_totals'), encoding='utf-8-sig'))
        df['year'] = df['time'].astype(int)
        totals['year'] = totals['time'].astype(int)
        self.total = {area: rows.sort_values('year')[['year', 'obs_value']].values for area, rows in totals.groupby('ref_area')}
        self.figures = {}
        sets = [('group', df[df['classif1'].str.startswith('OCU_ISCO08_')].assign(key=lambda d: d['classif1'].str.removeprefix('OCU_ISCO08_'))),
                ('skill', df[df['classif1'].str.startswith('OCU_SKILL_L')].assign(key=lambda d: d['classif1'].str.removeprefix('OCU_SKILL_'))),
                ('total', totals.assign(key=''))]
        for kind, rows in sets:
            for (area, key), part in rows.groupby(['ref_area', 'key']):
                if (kind == 'group' and key not in GROUPS) or area not in CURRENCIES:
                    continue
                latest = part[(part['year'] >= FIRST_YEAR) & (part['obs_value'] > 0)].sort_values('year').tail(1)   # a blank figure isn't one
                if latest.empty:
                    continue
                year, value = int(latest['year'].iloc[0]), float(latest['obs_value'].iloc[0])
                change = EURO_CHANGEOVERS.get(area)
                if change and year < change[0]:
                    value /= change[2]   # in the old currency then: to euros
                self.figures[(area, kind, key)] = (value * 12 * self.growth(area, year, today), year, CURRENCIES[area])

        # Taiwan and Hong Kong have no ILOSTAT figures: their own statistics (taiwan_figures, hong_kong_figures).
        if not any(area == 'TWN' for area, _, _ in self.figures) and 'TWN' in CURRENCIES:
            self.figures.update(taiwan_figures())
        if not any(area == 'HKG' for area, _, _ in self.figures) and 'HKG' in CURRENCIES:
            self.figures.update(hong_kong_figures())

    def best(self, area, group):
        """(kind, key, figure) for an occupation group in a country: its group's, its skill level's, else the total's."""
        for kind, key in (('group', group), ('skill', SKILL.get(group, '')), ('total', '')):
            figure = self.figures.get((area, kind, key))
            if figure:
                return kind, key, figure
        return None

    def growth(self, area, year, today):
        """The factor bringing a figure of `year` to `today`: the country's total mean earnings' yearly growth over up to 5
        years before its latest figure, compounded over at most MAX_UPLIFT_YEARS (0% to 15% a year)."""
        series = self.total.get(area)
        if series is None or len(series) < 2:
            return 1.0
        last_year, last = series[-1]
        earlier = [(y, v) for y, v in series if last_year - 5 <= y < last_year]
        if not earlier or last <= 0:
            return 1.0
        first_year, first = earlier[0]
        rate = (last / first) ** (1 / max(1, last_year - first_year)) - 1 if first > 0 else 0
        return (1 + min(0.15, max(0.0, rate))) ** min(MAX_UPLIFT_YEARS, max(0, today - 1 - year))


# ── Calibration by country ───────────────────────────────────────────────────────────────────────
CALIBRATION_SHRINK = 50   # ads: a country with 50 ads that post pay moves halfway to its own median ratio


def plausible(posted_year, country_mean):
    """Posted pay within 0.2x-5x the country's mean (a parse error otherwise: a monthly figure read as a year's)."""
    return country_mean is None or 0.2 * country_mean <= posted_year <= 5 * country_mean


def fit_calibration(rows):
    """{ISO3: factor} from (ISO3, posted yearly pay, estimated yearly pay) rows: exp of the shrunk median log ratio."""
    ratios = {}
    for area, posted, estimate in rows:
        if area and posted and estimate and posted > 0 and estimate > 0:
            ratios.setdefault(area, []).append(np.log(posted / estimate))
    return {area: float(np.exp(np.median(r) * len(r) / (len(r) + CALIBRATION_SHRINK))) for area, r in ratios.items()}


# ── The estimator ───────────────────────────────────────────────────────────────────────────────
def oews_national_means():
    """{SOC: (employment, annual mean, annual percentiles)} from the OEWS national file salary_estimate downloaded."""
    with zipfile.ZipFile(se.download('oews_national')) as z:
        member = next(m for m in z.namelist() if m.endswith('.xlsx'))
        df = pd.read_excel(z.open(member), dtype=str)
    df.columns = [c.upper() for c in df.columns]
    df = df[df['O_GROUP'].str.lower() == 'detailed']
    out = {}
    for row in df.itertuples():
        mean = se._number(row.A_MEAN, 'A')
        if mean != mean and se._number(row.H_MEAN, 'H') == se._number(row.H_MEAN, 'H'):
            mean = se._number(row.H_MEAN, 'H') * 2080
        pct = {p: se._number(getattr(row, f'A_{p}'), 'A') for p in se.PERCENTILES}
        pct = {p: (v if v == v else se._number(getattr(row, f'H_{p}'), 'H') * 2080) for p, v in pct.items()}
        out[row.OCC_CODE] = (se._number(row.TOT_EMP, 'A'), mean, pct)
    return out


class WorldEstimator:
    def __init__(self, us=None, today=2026, calibration=None, local_titles=True, convert_currency=True, official_occupations=True,
                 taiwan_categories=None, coded_occupations=None):
        """`taiwan_categories`: python/taiwan_job_bank_categories.json (WorldEstimator.taiwan), None to read titles alone.
        `coded_occupations`: how an occupation the source coded (EURES's ESCO code, `coded_occupation`) is used: 'first'
        (over the title), 'fallback' (when the title matches nothing), 'check' (the title's, when it's in the code's major
        group), or None (titles alone)."""
        self.coded_occupations = coded_occupations
        self.esco_codes = esco_occupation_codes() if coded_occupations else {}
        self.calibration = calibration or {}
        self.taiwan_categories = taiwan_categories or {}
        self.local_titles = local_titles
        self.official_occupations = official_occupations
        self.taiwan_titles = None
        self.us = us or se.Estimator()
        self.groups = soc_groups()
        self.earnings = CountryEarnings(today, convert=convert_currency)
        self.countries = country_codes()
        means = oews_national_means()
        # Each set's US employment-weighted mean (a group, a skill level, everyone).
        sums = {}
        for soc, (employment, mean, _) in means.items():
            group = self.groups.get(soc)
            if group and employment == employment and mean == mean:
                for key in (('group', group), ('skill', SKILL.get(group, '')), ('total', '')):
                    total = sums.setdefault(key, [0.0, 0.0])
                    total[0] += employment * mean
                    total[1] += employment
        self.us_mean = {key: s / n for key, (s, n) in sums.items() if n}
        # Each occupation's percentiles in proportion to its median (the median's ratio to a set's mean is its pay there).
        self.spread = {soc: {p: v / pct['MEDIAN'] for p, v in pct.items() if v == v}
                       for soc, (_, _, pct) in means.items() if pct['MEDIAN'] == pct['MEDIAN'] and pct['MEDIAN'] > 0}
        self.median = {soc: pct['MEDIAN'] for soc, (_, _, pct) in means.items() if pct['MEDIAN'] == pct['MEDIAN']}

        # Titles O*NET doesn't match: ESCO's labels in the country's languages, each to its unit group's commonest US
        # occupation (a label under several unit groups goes to the one with the most US jobs). A matcher per language,
        # built when first needed.
        employment = {soc: e for soc, (e, _, _) in means.items() if e == e}
        self.isco_soc = {code: max(socs, key=lambda soc: employment.get(soc, 0)) for code, socs in isco_socs().items()
                         if socs and any(soc in self.median for soc in socs)}
        self.isco_employment = {code: employment.get(soc, 0) for code, soc in self.isco_soc.items()}
        self.esco_rows = esco_rows(esco_occupations(), self.isco_soc)
        self.esco_matchers = {}

    def esco(self, language):
        """ESCO's matcher for one language."""
        if language not in self.esco_matchers:
            self.esco_matchers[language] = se.TitleMatcher(self.isco_employment, rows=self.esco_rows.get(language, []))
        return self.esco_matchers[language]

    def official_match(self, official):
        """(ISCO unit group, label, how) for the agency's occupation (German, folded): an exact label, else an occupation
        head, else a near one (OFFICIAL_NEAR) whose words it holds; None."""
        matcher = self.esco('de')
        label = next((c for c in se.title_candidates(official) if c in matcher.exact and c not in GENERIC_LABELS), None)
        if label:
            return matcher.exact[label], label, 'esco-official'
        head = compound_head(official, matcher.exact, 'de')
        if head:
            return matcher.exact[head], head, 'esco-official-head'
        code, label, score, _ = matcher.match([official])[0]
        if code and score >= OFFICIAL_NEAR and label not in GENERIC_LABELS and words_held(label, se.normalize_title(official)):
            return code, label, 'esco-official-near'
        return None

    def taiwan_matcher(self):
        """The Chinese-title matcher, built when first needed."""
        if self.taiwan_titles is None:
            self.taiwan_titles = TaiwanTitles()
        return self.taiwan_titles

    def taiwan(self, titles, tags=None):
        """[(occupation name, ISCO digit, monthly pay, score, how) or None] for Taiwanese titles in Chinese (TAIWAN_MIN_SCORE,
        TAIWAN_HIGH_PAY): the Ministry of Labor survey's own occupations. An ad its job bank files under one of
        `taiwan_categories` (one of its `tags`) takes the category's occupation, unless its title's is one the category's own
        ads agree with ("培訓設計師" under 美髮技術員: a hairdresser, not a product designer;
        experiments/2026-10-06_world_salary_taiwan_categories)."""
        matcher = self.taiwan_matcher()
        index_of = {name: i for i, (name, _, _) in enumerate(matcher.categories)}
        out = []
        for k, (index, form, score) in enumerate(matcher.match(titles)):
            name, digit, monthly = matcher.categories[index] if index is not None else (None, None, 0)
            ok = index is not None and score >= TAIWAN_MIN_SCORE and (monthly <= TAIWAN_HIGH_PAY or score >= TAIWAN_HIGH_PAY_SCORE)
            found = (name, digit, monthly, score, 'taiwan-survey') if ok else None
            job_tags = tags[k] if tags and isinstance(tags[k], (list, tuple)) else []
            category = next((tag for tag in job_tags if tag in self.taiwan_categories), None)
            if category and (not found or found[0] not in self.taiwan_categories[category]['agree']):
                occupation = self.taiwan_categories[category]['occupation']
                _, digit, monthly = matcher.categories[index_of[occupation]]
                found = (occupation, digit, monthly, 1.0, 'taiwan-job-bank')
            out.append(found)
        return out

    def country(self, name):
        return self.countries.get(str(name or '').strip().lower())

    def estimate(self, jobs, country_names):
        """One dict per job ({'title', 'meta', ...}) and its country's name: the occupation, its ISCO group, the figure
        used, and low / mid / high pay per year and per hour in the country's currency (None without a confident match
        or an ILOSTAT figure)."""
        titles = [j.get('title') for j in jobs]
        matches = self.us.titles.match(titles)
        # Titles O*NET doesn't match exactly try ESCO's labels in the country's languages, then English (another wording);
        # the best match wins, the first language on a tie, and it replaces O*NET's only when it scores higher.
        weak = [i for i, (soc, _, score, _) in enumerate(matches) if not soc or score < 1.0]
        best = {}
        for language in dict.fromkeys(lang for i in weak for lang in languages(self.country(country_names[i]))):
            mine = [i for i in weak if language in languages(self.country(country_names[i]))]
            for i, found in zip(mine, self.esco(language).match([latin(titles[i]) for i in mine])):
                order = languages(self.country(country_names[i])).index(language)
                if found[0] and (i not in best or found[2] > best[i][0][2] or (found[2] == best[i][0][2] and order < best[i][1])):
                    best[i] = (found, order)
        for i, ((code, label, score, how), _) in best.items():
            if score >= self.us.min_score and score > matches[i][2]:
                matches[i] = (self.isco_soc[code], f'{label} (ESCO {code})', score, f'esco-{how}')
        # Still unmatched: the agency's own occupation in the last bracket (German), then the title without its local noise,
        # in the country's own languages, an exact match only.
        if self.local_titles:
            local = {i: local_title(titles[i], self.country(country_names[i])) for i, m in enumerate(matches) if m[2] < self.us.min_score}
            for i, text in local.items():
                official = latin(official_occupation(titles[i])) if self.official_occupations and 'de' in COUNTRY_LANGUAGES.get(self.country(country_names[i]), []) else ''
                if official:
                    found = self.official_match(official)
                    if found:
                        code, label, how = found
                        matches[i] = (self.isco_soc[code], f'{label} (ESCO {code})', 1.0, how)
                        continue
                for language in COUNTRY_LANGUAGES.get(self.country(country_names[i]), []):
                    exact = self.esco(language).exact
                    label = next((c for c in se.title_candidates(latin(text or titles[i])) if c in exact), None) if text else None
                    how = 'esco-local'
                    if (not label or label in GENERIC_LABELS) and language in COMPOUNDING:
                        label, how = compound_head(latin(text or titles[i]), exact, language), 'esco-compound'
                    if label and label not in GENERIC_LABELS:
                        matches[i] = (self.isco_soc[exact[label]], f'{label} (ESCO {exact[label]})', 1.0, how)
                        break
        # An occupation the source coded (EURES's ESCO code): its unit group's commonest US occupation.
        if self.coded_occupations:
            for i, job in enumerate(jobs):
                unit, title = self.esco_codes.get(coded_occupation(job.get('meta')) or '', (None, ''))
                if unit not in self.isco_soc:
                    continue
                coded = (self.isco_soc[unit], f'{title} (ESCO {unit})', 1.0, 'esco-coded')
                soc, _, score, _ = matches[i]
                titled = bool(soc) and score >= self.us.min_score
                if (self.coded_occupations == 'first' or not titled
                        or (self.coded_occupations == 'check' and self.groups.get(soc) != self.groups.get(coded[0]))):
                    matches[i] = coded
        # Taiwanese titles in Chinese: the wage survey's own occupations and their pay (not English fragments of the title).
        # (And any ad its job bank files under a category it has an occupation for.)
        tags = [j.get('tags') if isinstance(j.get('tags'), (list, tuple)) else [] for j in jobs]
        chinese = [i for i, name in enumerate(country_names) if self.country(name) == 'TWN' and (
            len(re.findall(r'[\u4e00-\u9fff]', str(titles[i] or ''))) >= 2 or any(tag in self.taiwan_categories for tag in tags[i]))]
        taiwan = dict(zip(chinese, self.taiwan([titles[i] for i in chinese], [tags[i] for i in chinese]))) if chinese else {}
        out = []
        for i, (job, name, (soc, matched, score, how)) in enumerate(zip(jobs, country_names, matches)):
            if i in taiwan:
                found = taiwan[i]
                result = {'soc': '', 'matched_title': found[0] if found else '', 'score': found[3] if found else 0.0, 'how': found[4] if found else 'none',
                          'country': 'TWN', 'isco_group': found[1] if found else None, 'level': se.seniority(job.get('title'), job.get('meta'))}
                if found:
                    factor = self.calibration.get('TWN:zh', 1.0)
                    mid = found[2] * 12 * factor
                    low, high = mid * TAIWAN_SPREAD[0], mid * TAIWAN_SPREAD[1]
                    result.update({'currency': 'TWD', 'figure_year': self.earnings.figures[('TWN', 'total', '')][1], 'figure': 'occupation', 'calibration': factor,
                                   'occupation': found[0], 'year_low': low, 'year_mid': mid, 'year_high': high,
                                   'hour_low': low / 2080, 'hour_mid': mid / 2080, 'hour_high': high / 2080})
                out.append(result)
                continue
            area = self.country(name)
            group = self.groups.get(soc) if soc else None
            level = se.seniority(job.get('title'), job.get('meta'))
            result = {'soc': soc, 'matched_title': matched, 'score': score, 'how': how, 'country': area, 'isco_group': group, 'level': level}
            found = self.earnings.best(area, group) if group and score >= self.us.min_score else None
            mean = self.us_mean.get(found[:2]) if found else None
            if found and mean and soc in self.spread:
                kind, key, (annual, year, currency) = found
                ratio = min(2.0, max(0.5, self.median[soc] / mean))
                centre = se.MANAGEMENT_LEVELS[level] if soc.startswith('11-') and level in se.MANAGEMENT_LEVELS else se.LEVELS[level]
                low, high = se.NEIGHBOURS[centre]
                factor = self.calibration.get(area, 1.0)
                values = {p: annual * ratio * factor * self.spread[soc].get(p, 1.0) for p in (low, centre, high)}
                result.update({'currency': currency, 'figure_year': year, 'figure': kind, 'calibration': factor, 'occupation': self.us.wages.occupations.get(soc, ''),
                               'year_low': values[low], 'year_mid': values[centre], 'year_high': values[high],
                               'hour_low': values[low] / 2080, 'hour_mid': values[centre] / 2080, 'hour_high': values[high] / 2080})
            out.append(result)
        return out
