"""Free US federal quality and affordability data for the Quality of Outcomes and Affordability & Free Access medals
(pipeline 9.34.0; the owner, 2026-10-12: "It's ok to increase search cost & weave in free federal data"):

- CMS Care Compare, Hospital General Information: each hospital's overall star rating (1 to 5).
- CMS Care Compare, Nursing Home Provider Information: each home's overall, health-inspection and staffing stars, its
  abuse and special-focus marks, and its chain's average.
- CMS Care Compare, Home Health Care Agencies (pipeline 9.98.0): each agency's quality of patient care star rating (1 to 5
  in half stars), the CMS measure of how its patients fare (timely care, getting better at walking, bathing and breathing,
  hospital admissions); about a third of agencies too small or too new are not rated.
- The Department of Education's College Scorecard, most recent institution file: graduation rate, share of students on
  Pell grants, average net price, median debt.

All four are works of the US government in the public domain, published as bulk files for reuse; no key. Fetched as
public_records fetches (its User-Agent with a contact), a few files a build, never a page per employer. Only what's needed
is kept, in INDEX; the raw files are deleted after.

    python3 python/federal_quality.py --build            # download the four files, write the index, delete the raw files
    python3 python/federal_quality.py --build-home-health   # add (or refresh) only the home-health table in the index
    python3 python/federal_quality.py --add-degrees [ZIP]   # 9.99.2: each college's predominant degree and the medians by it
    python3 python/federal_quality.py "Mayo Clinic" MN   # what it would match (name, then the state)

A record counts only when its name is the employer's: the same name (in the employer's state when several share it), or,
in the employer's state, the name followed by a site ("X Hospital - North"). Each line names the facility and its town, so
a reader can see what was matched; a system whose hospitals carry other names gets nothing rather than a guess.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import re
import statistics
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / 'data' / 'federal_quality_raw'
INDEX = HERE / 'data' / 'federal_quality.json.gz'
CATALOGUE = 'https://data.cms.gov/provider-data/api/1/metastore/schemas/dataset/items/{id}'
CMS_DATASETS = {'hospitals': 'xubh-q36u', 'nursing_homes': '4pq5-n9py', 'home_health': '6jpm-sxkc'}
# AHRQ's Compendium of US Health Systems, hospital linkage file (public domain): which health system each hospital belongs to,
# and its uncompensated-care burden. With it a system whose hospitals carry other names gets its hospitals' stars (9.37.0:
# 18 of the day's 127 hospital and health-system employers had matched by name).
LINKAGE = 'https://www.ahrq.gov/sites/default/files/wysiwyg/chsp/compendium/chsp-hospital-linkage-2023.csv'
SCORECARD = 'https://ed-public-download.scorecard.network/downloads/Most-Recent-Cohorts-Institution_05192025.zip'
PAGES = {'hospitals': 'https://www.medicare.gov/care-compare/details/hospital/{id}',
         'nursing_homes': 'https://www.medicare.gov/care-compare/details/nursing-home/{id}',
         'home_health': 'https://www.medicare.gov/care-compare/details/home-health/{id}',
         'colleges': 'https://collegescorecard.ed.gov/school/?{id}'}
LISTED = 8   # facilities named in one employer's lines
_INDEX = None


def _number(value, kind=float):
    try:
        return kind(float(value))
    except (TypeError, ValueError):
        return None


def _download(url, path):
    import public_records as pr
    import requests
    if not path.exists():
        response = requests.get(url, headers={'User-Agent': pr.USER_AGENT}, timeout=900)
        response.raise_for_status()
        path.write_bytes(response.content)
    return path


def _cms_rows(kind):
    import public_records as pr
    meta = pr._get(CATALOGUE.format(id=CMS_DATASETS[kind]))
    path = _download(meta['distribution'][0]['downloadURL'], RAW / f'{kind}.csv')
    with path.open(encoding='utf-8-sig', newline='') as handle:
        yield from csv.DictReader(handle)
    return meta.get('modified')


def _site(url):
    return re.sub(r'^(?:https?://)?(?:www\.)?', '', (url or '').strip().lower()).split('/')[0]


def build():
    import datetime
    import public_records as pr
    RAW.mkdir(parents=True, exist_ok=True)
    index = {'built': datetime.date.today().isoformat(), 'hospitals': {}, 'nursing_homes': {}, 'chains': {}, 'colleges': {}, 'college_sites': {},
             'systems': {}, 'uncompensated': {}}
    with _download(LINKAGE, RAW / 'linkage.csv').open(encoding='latin-1', newline='') as handle:
        for row in csv.DictReader(handle):
            share = _number(row.get('hos_ucburden'))
            if share is not None:
                index['uncompensated'][row['ccn']] = round(share, 4)
            for name in {row.get('health_sys_name') or '', row.get('corp_parent_name') or ''}:
                if name.strip():
                    entry = index['systems'].setdefault(pr.norm(name), {'name': (row.get('health_sys_name') or name).strip(), 'ccns': []})
                    if row['ccn'] not in entry['ccns']:
                        entry['ccns'].append(row['ccn'])
    for row in _cms_rows('hospitals'):
        entry = {'id': row['Facility ID'], 'name': row['Facility Name'].strip(), 'city': row['City/Town'].title(), 'state': row['State'],
                 'kind': row['Hospital Type'], 'stars': _number(row['Hospital overall rating'], int)}
        index['hospitals'].setdefault(pr.norm(entry['name']), []).append(entry)
    for row in _cms_rows('nursing_homes'):
        entry = {'id': row['CMS Certification Number (CCN)'], 'name': row['Provider Name'].strip(), 'city': row['City/Town'].title(),
                 'state': row['State'], 'stars': _number(row['Overall Rating'], int), 'inspection': _number(row['Health Inspection Rating'], int),
                 'staffing': _number(row['Staffing Rating'], int), 'beds': _number(row['Number of Certified Beds'], int),
                 'abuse': row.get('Abuse Icon') == 'Y', 'special_focus': (row.get('Special Focus Status') or '').strip()}
        index['nursing_homes'].setdefault(pr.norm(entry['name']), []).append(entry)
        chain = (row.get('Chain Name') or '').strip()
        if chain and pr.norm(chain) not in index['chains']:
            index['chains'][pr.norm(chain)] = {'name': chain, 'homes': _number(row['Number of Facilities in Chain'], int),
                                               'stars': _number(row['Chain Average Overall 5-star Rating']),
                                               'staffing': _number(row['Chain Average Staffing Rating'])}
    with zipfile.ZipFile(_download(SCORECARD, RAW / 'scorecard.zip')) as archive, archive.open(archive.infolist()[0]) as handle:
        for row in csv.DictReader(io.TextIOWrapper(handle, encoding='utf-8-sig', newline='')):
            if row.get('CURROPER') != '1' or row.get('MAIN') != '1':
                continue
            entry = {'id': row['UNITID'], 'name': row['INSTNM'].strip(), 'city': row['CITY'], 'state': row['STABBR'],
                     'control': {'1': 'public', '2': 'private nonprofit', '3': 'private for-profit'}.get(row['CONTROL'], ''),
                     'four_year': row.get('ICLEVEL') == '1', 'students': _number(row['UGDS'], int), 'pell': _number(row['PCTPELL']),
                     'graduation': _number(row['C150_4']) if row.get('ICLEVEL') == '1' else _number(row['C150_L4']),
                     'degree': DEGREE_KIND.get(row.get('PREDDEG') or ''),
                     'net_price': _number(row['NPT4_PUB'], int) or _number(row['NPT4_PRIV'], int),
                     'net_price_low_income': _number(row['NPT41_PUB'], int) or _number(row['NPT41_PRIV'], int),
                     'debt': _number(row['GRAD_DEBT_MDN'], int)}
            index['colleges'].setdefault(pr.norm(entry['name']), []).append(entry)
            if _site(row.get('INSTURL')):
                index['college_sites'].setdefault(_site(row['INSTURL']), []).append(pr.norm(entry['name']))
    index['home_health'] = _home_health_table()
    colleges = [entry for entries in index['colleges'].values() for entry in entries]
    index['medians'] = college_medians(colleges)
    with gzip.open(INDEX, 'wt', encoding='utf-8') as out:
        json.dump(index, out)
    for path in RAW.iterdir():
        path.unlink()
    print(f"{sum(map(len, index['hospitals'].values())):,} hospitals, {sum(map(len, index['nursing_homes'].values())):,} nursing homes "
          f"({len(index['chains']):,} chains), {sum(map(len, index['home_health'].values())):,} home-health agencies, {len(colleges):,} colleges; medians {index['medians']}. Wrote {INDEX}; raw files deleted.")


def _home_health_table():
    import public_records as pr
    table = {}
    for row in _cms_rows('home_health'):
        entry = {'id': row['CMS Certification Number (CCN)'].strip(), 'name': row['Provider Name'].strip(), 'city': row['City/Town'].title(),
                 'state': row['State'], 'ownership': (row.get('Type of Ownership') or '').strip().lower(),
                 'stars': _number(row['Quality of patient care star rating']),
                 'phone': re.sub(r'\D', '', row.get('Telephone Number') or '')[-10:]}
        table.setdefault(pr.norm(entry['name']), []).append(entry)
    return table


# 9.99.2 (the coordinator, 2026-10-21, from chief a's worker on Hudson Valley Community College): a college is compared
# with the colleges that award mostly the same degree, as the College Scorecard's own midpoints are (PREDDEG: certificate,
# associate's, bachelor's). Until 9.99.2 every college that is not a four-year institution (ICLEVEL) was compared with one
# median of 60.7%, which the 1,952 certificate schools (cosmetology, trades; median 69.1%) set, so a community college at the
# associate's median (33%) read 28 points under its kind, and 9.97.0's rule marked it down. Four-year institutions that award
# mostly associate's degrees (268, median 38%) were compared with the bachelor's colleges' 53.5% the same way.
DEGREE_KIND = {'1': 'certificate', '2': 'associate', '3': 'bachelor'}
KIND_LABEL = {'certificate': 'certificate', 'associate': "two-year (associate's)", 'bachelor': 'four-year',
              'four_year': 'four-year', 'shorter': 'two-year or shorter'}


def degree_kind(entry):
    """The group a college's rates are compared within: its predominant degree, else (an index built before 9.99.2, or a
    college awarding mostly graduate degrees) four-year or shorter by its level."""
    return entry.get('degree') or ('four_year' if entry['four_year'] else 'shorter')


def college_medians(colleges):
    out = {}
    for field in ('graduation', 'pell'):
        for kind in ('four_year', 'shorter', 'certificate', 'associate', 'bachelor'):
            values = [e[field] for e in colleges if e[field] is not None and
                      (e.get('degree') == kind if kind in DEGREE_KIND.values() else e['four_year'] == (kind == 'four_year'))]
            if values:
                out[f'{field}_{kind}'] = round(statistics.median(values), 3)
    return out


def add_degrees(path=None):
    """9.99.2: the predominant degree of every college already in the index (from the same Scorecard file, by UNITID) and the
    medians by it, without rebuilding the CMS tables."""
    index = load()
    path = Path(path) if path else _download(SCORECARD, RAW / 'scorecard.zip')
    with zipfile.ZipFile(path) as archive, archive.open(archive.infolist()[0]) as handle:
        pred = {row['UNITID']: row.get('PREDDEG') or '' for row in csv.DictReader(io.TextIOWrapper(handle, encoding='utf-8-sig', newline=''))}
    colleges = [entry for entries in index['colleges'].values() for entry in entries]
    for entry in colleges:
        entry['degree'] = DEGREE_KIND.get(pred.get(entry['id'], ''))
    index['medians'] = college_medians(colleges)
    with gzip.open(INDEX, 'wt', encoding='utf-8') as out:
        json.dump(index, out)
    if path.parent == RAW:
        path.unlink()
    print(f"{sum(1 for e in colleges if e['degree'])} of {len(colleges)} colleges given their predominant degree; medians {index['medians']}")


# A College Scorecard line as college_lines writes it (stored evidence keeps the text it was written with).
SCORECARD_LINE = re.compile(r'College Scorecard \(US Department of Education\): (.+?) \(([^,()]+), ([A-Z]{2}); [^)]*\): graduation rate '
                            r'(\d+)% \(the median [^:]+: (\d+)%\); (\d+)% of undergraduates receive Pell grants[^(]*\(median (\d+)%\)')


def line_gaps(text):
    """[(graduation rate minus its kind's median, Pell share minus its kind's median), ...] in points, for every College
    Scorecard line in text. 9.99.2: the medians are those of the college's own predominant degree, from the index, whatever
    median the stored line printed (lines written before 9.99.2 printed one median for every college that is not four-year);
    a college the index can't find keeps the line's own medians."""
    import public_records as pr
    medians, out = load().get('medians') or {}, []
    for m in SCORECARD_LINE.finditer(text or ''):
        name, city, state = m.group(1), m.group(2).strip(), m.group(3)
        rate, median, pell, pell_median = (int(m.group(i)) for i in (4, 5, 6, 7))
        found = [e for e in (load().get('colleges') or {}).get(pr.norm(name), []) if e['state'] == state and e['city'] == city]
        kind = degree_kind(found[0]) if len(found) == 1 else None
        if kind in DEGREE_KIND.values() and f'graduation_{kind}' in medians:
            median, pell_median = round(medians[f'graduation_{kind}'] * 100), round(medians[f'pell_{kind}'] * 100)
        out.append((rate - median, pell - pell_median))
    return out


def build_home_health():
    """Add (or refresh) only the home-health table in the existing index (9.98.0), then delete the raw file."""
    RAW.mkdir(parents=True, exist_ok=True)
    index = json.loads(gzip.open(INDEX, 'rt', encoding='utf-8').read())
    index['home_health'] = _home_health_table()
    with gzip.open(INDEX, 'wt', encoding='utf-8') as out:
        json.dump(index, out)
    (RAW / 'home_health.csv').unlink(missing_ok=True)
    rated = [e['stars'] for es in index['home_health'].values() for e in es if e['stars']]
    print(f"{sum(map(len, index['home_health'].values())):,} home-health agencies, {len(rated):,} rated "
          f"({sum(1 for s in rated if s <= 2):,} with 2 stars or fewer). Wrote {INDEX}; raw file deleted.")


def load():
    global _INDEX
    if _INDEX is None:
        _INDEX = json.loads(gzip.open(INDEX, 'rt', encoding='utf-8').read()) if INDEX.exists() else {}
    return _INDEX


def matches(kind, name, state='', sites=False):
    """See _matches. Home-health agencies (9.98.0) are strict: an employer takes only agencies in its own state, even
    under a name one agency holds (agencies' names repeat across states: "Best Home Health" is several businesses)."""
    found = _matches(kind, name, state, sites)
    if kind == 'home_health':   # no state (an employer outside the US, or one whose location gives none): nothing
        return [e for e in found if e['state'] == state] if state else []
    return found


def _matches(kind, name, state='', sites=False):
    """The records of one kind that are this employer: its exact name (the ones in its state when several share it and it
    has a state; all of them when the name is one of a kind), else, in its state, its name followed by a site. With
    `sites`, any in-state record whose name begins with the employer's (a system's hospitals: "Baptist Health" and
    "Baptist Health Medical Center-Little Rock")."""
    import public_records as pr
    table, employer = load().get(kind) or {}, pr.norm(name)
    if not employer or not table:
        return []
    exact = table.get(employer) or []
    if exact:
        local = [entry for entry in exact if state and entry['state'] == state]
        return local or (exact if len(exact) == 1 and not (state and pr.needs_state(employer)) else [])
    if not state or pr.needs_state(employer):
        return []
    return [entry for key, entries in table.items() if key.startswith(employer + ' ')
            for entry in entries if entry['state'] == state and (sites or pr.name_matches(entry['name'], employer))]


def system(name):
    """(the health system's name, its hospitals) when AHRQ's Compendium lists a system or corporate parent under the
    employer's exact name, else (None, [])."""
    import public_records as pr
    entry = (load().get('systems') or {}).get(pr.norm(name))
    if not entry:
        return None, []
    by_id = {e['id']: e for entries in (load().get('hospitals') or {}).values() for e in entries}
    return entry['name'], [by_id[ccn] for ccn in entry['ccns'] if ccn in by_id]


def system_lines(name, found):
    """A health system's hospitals as one line of stars and one of uncompensated care (never a line a hospital)."""
    import statistics as st
    rated = [e['stars'] for e in found if e['stars']]
    lines = []
    if rated:
        lines.append(f"CMS Care Compare ({load().get('built', '')[:4]}), by AHRQ's Compendium of US Health Systems: {name} has {len(found)} hospitals, "
                     f"{len(rated)} rated: average {sum(rated) / len(rated):.1f} of 5 stars ({sum(1 for s in rated if s == 5)} with 5, "
                     f"{sum(1 for s in rated if s == 4)} with 4, {sum(1 for s in rated if s == 3)} with 3, {sum(1 for s in rated if s <= 2)} with 1 or 2).")
    shares = [load()['uncompensated'][e['id']] for e in found if e['id'] in (load().get('uncompensated') or {})]
    if shares:
        lines.append(f"AHRQ Compendium of US Health Systems (2023): uncompensated care (charity care and unpaid bills) is a median "
                     f"{st.median(shares) * 100:.1f}% of operating expenses across {len(shares)} of {name}'s hospitals.")
    return lines


# 9.98.0 (the coordinator, 2026-10-21, chief a run 81): a school district's own College Scorecard record covers only its adult
# programmes (Morris County Vocational School District's: 32 undergraduates against 1,312 high school students; a BOCES's
# practical nursing programme), and a hospital's school of nursing or imaging isn't the hospital. Such a record is never the
# employer's line: a K-12 body (by its name or the employer's), or a programme of another body (its name past the employer's).
K12_NAME = re.compile(r'\b(?:SCHOOL DISTRICT|SCHOOLS? DIST|PUBLIC SCHOOLS|CITY SCHOOLS|COUNTY SCHOOLS|BOCES|BOARD OF EDUCATION|'
                      r'UNIFIED SCHOOL|INDEPENDENT SCHOOL DISTRICT|ISD|USD|VOCATIONAL SCHOOL|EDUCATIONAL SERVICE)\b')
PROGRAMME_NAME = re.compile(r'\b(?:PROGRAMS?|SCHOOL OF (?:NURSING|DIAGNOSTIC|RADIOLOG|RESPIRATORY|MEDICAL|HEALTH|ALLIED|SURGICAL|CARDIO)\w*)\b')


def _not_k12_or_programme(entry, employer):
    import public_records as pr
    own = pr.norm(entry['name'])
    if K12_NAME.search(own) or K12_NAME.search(employer):
        return False
    return own == employer or not PROGRAMME_NAME.search(own[len(employer):] if own.startswith(employer) else own)


def college(name, state='', domain=''):
    """The colleges that are this employer: by name (matches), else the one main campus on the employer's own domain; never a
    school district's adult programme or another body's school of nursing (K12_NAME, PROGRAMME_NAME)."""
    import public_records as pr
    found, employer = _college(name, state, domain), pr.norm(name)
    return [entry for entry in found if _not_k12_or_programme(entry, employer)]


def _college(name, state='', domain=''):
    import public_records as pr
    found, employer = matches('colleges', name, state), pr.norm(name)
    if not found and state and not pr.needs_state(employer):   # a university system by its campuses ("University of X" + a town)
        found = [entry for key, entries in (load().get('colleges') or {}).items() if key.startswith(employer + ' ')
                 for entry in entries if entry['state'] == state]
    if not found and domain:
        names = (load().get('college_sites') or {}).get(domain) or []
        if len(names) == 1:
            found = [entry for entry in load()['colleges'][names[0]]][:1]
    return found


def _title(name):
    return re.sub(r"(?<=[A-Za-z])'S\b", "'s", name.title())


def _stars(value):
    return f'{value} of 5 stars' if value else 'not rated'


def _pct(value):
    return f'{value * 100:.0f}%'


def hospital_lines(found):
    # An unrated hospital says nothing (CMS rates no children's, psychiatric or veterans' hospital).
    rated = [e['stars'] for e in found if e['stars']]
    lines = [f"CMS Care Compare ({load().get('built', '')[:4]}): {_title(e['name'])} ({e['city']}, {e['state']}; {e['kind'].lower()}): overall hospital "
             f"quality rating {_stars(e['stars'])}." for e in [e for e in found if e['stars']][:LISTED]]
    if len(found) > 1 and rated:
        lines.insert(0, f"CMS Care Compare: {len(found)} hospitals under this name in its state, {len(rated)} rated: average "
                        f"{sum(rated) / len(rated):.1f} of 5 stars ({sum(1 for s in rated if s >= 4)} with 4 or 5, {sum(1 for s in rated if s <= 2)} with 1 or 2).")
    return lines


def nursing_home_lines(found, chain=None):
    lines = []
    if chain:
        lines.append(f"CMS Care Compare: the nursing-home chain {_title(chain['name'])} has {chain['homes']} homes; chain average overall rating "
                     f"{chain['stars']} of 5 stars, staffing {chain['staffing']} of 5.")
    rated = [e['stars'] for e in found if e['stars']]
    if len(found) > 1 and rated:
        lines.append(f"CMS Care Compare: {len(found)} nursing homes under this name in its state, {len(rated)} rated: average "
                     f"{sum(rated) / len(rated):.1f} of 5 stars overall.")
    for e in found[:LISTED]:
        marks = ('; CMS marks it for a citation of abuse' if e['abuse'] else '') + \
                (f"; special focus status: {e['special_focus']}" if e['special_focus'] else '')
        lines.append(f"CMS Care Compare: {_title(e['name'])} ({e['city']}, {e['state']}; {e['beds'] or '?'} certified beds): overall "
                     f"{_stars(e['stars'])}, health inspections {_stars(e['inspection'])}, staffing {_stars(e['staffing'])}{marks}.")
    return lines


def _half(value):
    return f'{value:g} of 5 stars' if value else 'not rated'


def home_health_lines(found):
    """9.98.0: a home-health agency's CMS quality of patient care star rating (an unrated agency says nothing; several
    agencies under the name in its state: their average first)."""
    rated = [e for e in found if e['stars']]
    lines = [f"CMS Care Compare ({load().get('built', '')[:4]}), home health: {_title(e['name'])} ({e['city']}, {e['state']}; CCN {e['id']}; "
             f"{e['ownership'] or 'ownership not stated'}): quality of patient care rating {_half(e['stars'])}." for e in rated[:LISTED]]
    if len(rated) > 1:
        stars = [e['stars'] for e in rated]
        lines.insert(0, f"CMS Care Compare, home health: {len(found)} agencies under this name in its state, {len(rated)} rated: average "
                        f"{sum(stars) / len(stars):.1f} of 5 stars for quality of patient care ({sum(1 for s in stars if s >= 4)} with 4 or more, "
                        f"{sum(1 for s in stars if s <= 2)} with 2 or fewer).")
    return lines


def college_lines(found):
    medians, lines = load().get('medians') or {}, []
    for e in found[:LISTED]:
        level = degree_kind(e)
        if f'graduation_{level}' not in medians:   # an index built before 9.99.2
            level = 'four_year' if e['four_year'] else 'shorter'
        kind = KIND_LABEL[level]
        parts = []
        if e['graduation'] is not None:
            parts.append(f"graduation rate {_pct(e['graduation'])} (the median {kind} college: {_pct(medians[f'graduation_{level}'])})")
        if e['pell'] is not None:
            parts.append(f"{_pct(e['pell'])} of undergraduates receive Pell grants, federal aid for low-income students (median {_pct(medians[f'pell_{level}'])})")
        if e['net_price'] is not None:
            parts.append(f"average net price ${max(e['net_price'], 0):,} a year"
                         + (f" (${max(e['net_price_low_income'], 0):,} for families earning under $30,000)" if e['net_price_low_income'] is not None else ''))
        if e['debt'] is not None:
            parts.append(f"median federal debt of graduates ${e['debt']:,}")
        if parts:
            lines.append(f"College Scorecard (US Department of Education): {e['name']} ({e['city']}, {e['state']}; {e['control']}, "
                         f"{format(e['students'], ',') if e['students'] else '?'} undergraduates): " + '; '.join(parts) + '.')
    return lines


if __name__ == '__main__':
    if '--build' in sys.argv:
        build()
    elif '--build-home-health' in sys.argv:
        build_home_health()
    elif '--add-degrees' in sys.argv:
        add_degrees(next((a for a in sys.argv[2:] if not a.startswith('--')), None))
    else:
        name, state = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else '')
        import public_records as pr
        for line in (hospital_lines(matches('hospitals', name, state, sites=True)) + system_lines(*system(name)) + college_lines(college(name, state))
                     + nursing_home_lines(matches('nursing_homes', name, state), (load().get('chains') or {}).get(pr.norm(name)))
                     + home_health_lines(matches('home_health', name, state))):
            print(line)
