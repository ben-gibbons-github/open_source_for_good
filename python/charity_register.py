"""The Charity Commission for England and Wales's register of charities, for scorecard v6's nonprofit status, age and size
(the user's call, 2026-10-03: "take nonprofit status from IRS or Charity Commission data"). The register's daily extract is
open data under the Open Government Licence v3.0; the site's robots.txt allows every crawler. Only what's needed is kept
(name, number, registration date, latest income and employees, website), in INDEX; the raw files are deleted after.

    python3 python/charity_register.py --build      # download the extract, write the index, delete the raw files
    python3 python/charity_register.py "Barnardo's"  # what it would match

A charity counts only when one registered charity is clearly the employer: its exact name (or the only registered name
that adds just a legal form or an institution's words), and either a UK job or the charity's website on the employer's own
domain. Never a guess between charities sharing a name.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / 'data' / 'charity_raw'
INDEX = HERE / 'data' / 'charity_register.json.gz'
BASE = 'https://ccewuksprdoneregsadata1.blob.core.windows.net/data/txt/'
FILES = ('publicextract.charity.zip', 'publicextract.charity_annual_return_partb.zip')
PAGE = 'https://register-of-charities.charitycommission.gov.uk/charity-search/-/charity-details/{number}'
UK = re.compile(r'\b(?:united kingdom|england|wales|scotland|northern ireland|uk)\b', re.I)
_INDEX = None


def _rows(path):
    with zipfile.ZipFile(path) as archive, archive.open(archive.infolist()[0]) as handle:
        text = io.TextIOWrapper(handle, encoding='utf-8-sig', newline='')
        yield from csv.DictReader(text, delimiter='\t', quoting=csv.QUOTE_NONE)


def build():
    """Downloads the extract (as public_records fetches: its User-Agent with a contact), writes INDEX, deletes the raw files."""
    import public_records as pr
    import requests
    RAW.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        path = RAW / name
        if not path.exists():
            response = requests.get(BASE + name, headers={'User-Agent': pr.USER_AGENT}, timeout=600)
            response.raise_for_status()
            path.write_bytes(response.content)
    employees = {}
    for row in _rows(RAW / FILES[1]):
        if row.get('latest_fin_period_submitted_ind') == 'True' and (row.get('count_employees') or '').strip().isdigit():
            employees[row['registered_charity_number']] = int(row['count_employees'])
    index = {}
    for row in _rows(RAW / FILES[0]):
        if row.get('charity_registration_status') != 'Registered' or row.get('linked_charity_number') not in ('0', ''):
            continue
        number = row['registered_charity_number']
        try:
            income = float(row.get('latest_income') or 0)
        except ValueError:
            income = 0.0
        entry = {'number': number, 'name': row['charity_name'].strip(), 'registered': (row.get('date_of_registration') or '')[:10],
                 'income': income, 'employees': employees.get(number), 'web': (row.get('charity_contact_web') or '').strip().lower()}
        index.setdefault(pr.norm(entry['name']), []).append(entry)
    with gzip.open(INDEX, 'wt', encoding='utf-8') as out:
        json.dump(index, out)
    for name in FILES:
        (RAW / name).unlink(missing_ok=True)
    print(f'{sum(len(v) for v in index.values()):,} registered charities under {len(index):,} names; {len(employees):,} with an employee count. '
          f'Wrote {INDEX}; raw files deleted.')


def load():
    global _INDEX
    if _INDEX is None:
        _INDEX = json.loads(gzip.open(INDEX, 'rt', encoding='utf-8').read()) if INDEX.exists() else {}
    return _INDEX


def match(name, location='', domain=''):
    """The registered charity that is clearly this employer, or None."""
    import public_records as pr
    index, employer = load(), pr.norm(name)
    if not employer or not index:
        return None
    found = index.get(employer) or []
    if not found:
        prefix = employer + ' '
        longer = [entry for key, entries in index.items() if key.startswith(prefix) and set(key[len(prefix):].split()) <= pr.SAME_ENTITY_WORDS
                  for entry in entries]
        found = longer if len(longer) == 1 else []
    if len(found) != 1:
        return None
    entry = found[0]
    site = re.sub(r'^(?:https?://)?(?:www\.)?', '', entry['web']).split('/')[0]
    if (domain and site and (site == domain or site.endswith('.' + domain))) or UK.search(location or ''):
        return entry
    return None


def facts(entry, today=None):
    """[{'kind', 'level', 'text', 'url'}] for own_data: its registration (a nonprofit, at least this old) and its employees."""
    import datetime
    import own_data
    day = today or datetime.date.today()
    url, out = PAGE.format(number=entry['number']), []
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', entry['registered'] or ''):
        years = day.year - int(entry['registered'][:4])
        out.append({'kind': 'age', 'level': own_data.age_level(years), 'url': url,
                    'text': f"Charity Commission for England and Wales: {entry['name']} is registered charity {entry['number']}, registered since "
                            f"{entry['registered'][:4]}: it has operated for at least {years} years."})
    if entry.get('employees'):
        out.append({'kind': 'size', 'level': own_data.size_level(entry['employees']), 'url': url,
                    'text': f"Charity Commission for England and Wales: {entry['name']}'s latest annual return states about {entry['employees']:,} "
                            f"employees (income £{entry['income']:,.0f})."})
    return out


if __name__ == '__main__':
    if '--build' in sys.argv:
        build()
    else:
        for name in sys.argv[1:]:
            print(name, '->', match(name, 'London, England, United Kingdom'))
