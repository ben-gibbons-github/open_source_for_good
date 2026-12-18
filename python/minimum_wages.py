"""Each country's statutory minimum wage, for leaving out full-time jobs whose posted pay is far below it (the owner's ask,
2026-10-08: "Hide full time jobs that have unrealistic below minimum wage salaries for that country. (like a US job that
pays 400 / month for full time work)").

ILOSTAT's monthly minimum wage in local currency (EAR_INEE_NOC_NB_A, the statutory nominal gross figure): each country's latest
year, in today's currency (Croatia's kuna and Bulgaria's lev figures converted to euros at their fixed rates). Countries
with no national minimum (Denmark, Sweden, Italy, Singapore, Switzerland...) have no figure, nor do sectoral or
occupational rates (NATIONAL_TYPES), and their jobs' pay is never questioned. The figure is the national floor: a state's
or a province's higher minimum doesn't count, and an older year's lower figure only makes the rule stricter.

    python3 python/minimum_wages.py     # writes server/data/minimum_wages.json

Credit: ILOSTAT (International Labour Organization), CC BY 4.0.
"""
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
import json
from pathlib import Path

import pandas as pd

import world_wages as ww

world_wages_sources = ww.SOURCES
world_wages_sources['ilostat_minimum_wage'] = (
    'https://rplumber.ilo.org/data/indicator/?id=EAR_INEE_NOC_NB_A&format=.csv',
    'ilostat_EAR_INEE_NOC_NB_A.csv',
)
OUT = Path(__file__).resolve().parent.parent / 'server' / 'data' / 'minimum_wages.json'
# Currencies world_wages doesn't list (its estimates are for jobs outside the US).
MORE_CURRENCIES = {'USA': 'USD'}
# The oldest year a figure may be from: older ones say little about today's floor.
OLDEST_YEAR = 2019
# ILOSTAT's note on each figure says what kind of minimum it is. Kept: a national floor (one national rate, a national
# floor, the SMIG, the adult rate, the lowest provincial rate), and regional rates where they cover the whole country
# (Canada's, China's, Japan's, Indonesia's and Vietnam's provinces each have one). Left out: sectoral and occupational
# rates (Hong Kong's "monthly" figure is its hourly rate), Switzerland (cantonal minimums, most cantons have none), and
# figures without a type note except where the country has one statutory national rate (UNTYPED_NATIONAL).
NATIONAL_TYPES = {'Singular national minimum wage', 'National floor', 'Rate of the SMIG when SMIG/SMAG system', 'For adults',
                  'National floor for adults', 'Regional (lowest provincial rate in non-agriculture)', 'Regional'}
NOT_NATIONAL = {'CHE'}
UNTYPED_NATIONAL = {'CYP', 'MYS', 'TWN', 'THA', 'UKR', 'MDA'}


def latest(log=print):
    """{ISO3: (monthly minimum, year, currency)}: each country's latest figure since OLDEST_YEAR, in today's currency."""
    rows = pd.read_csv(ww.download('ilostat_minimum_wage', log), encoding='utf-8-sig')
    rows = rows[rows['time'] >= OLDEST_YEAR].dropna(subset=['obs_value'])
    notes = pd.read_csv(ww.download('ilostat_notes', log), encoding='utf-8-sig')
    labels = dict(zip(notes['note_indicator'], notes['note_indicator.label']))
    out = {}
    for area, group in rows.groupby('ref_area'):
        row = group.sort_values('time').iloc[-1]
        kind = next((labels.get(part, '') for part in str(row['note_indicator']).split('_') if part.startswith('I19:')), '')
        kind = kind.removeprefix('Type of minimum wage: ')
        if area in NOT_NATIONAL or (kind not in NATIONAL_TYPES if kind else area not in UNTYPED_NATIONAL):
            continue
        currency = ww.CURRENCIES.get(area) or MORE_CURRENCIES.get(area)
        if not currency:
            continue
        value, year = float(row['obs_value']), int(row['time'])
        changeover = ww.EURO_CHANGEOVERS.get(area)
        if changeover and year < changeover[0]:
            value /= changeover[2]   # kuna / lev -> euro at the fixed rate
        if value > 0:
            out[area] = (value, year, currency)
    return out


def write(log=print):
    """server/data/minimum_wages.json: {country name as the server spells it: {monthly, currency, year, iso3}}."""
    figures = latest(log)
    names = ww.country_codes()
    table = {}
    for name, iso3 in sorted(names.items()):
        if iso3 in figures and name:
            monthly, year, currency = figures[iso3]
            table[name] = {'monthly': round(monthly, 2), 'currency': currency, 'year': year, 'iso3': iso3}
    OUT.write_text(json.dumps({
        '_source': 'ILOSTAT, monthly minimum wage in local currency (EAR_INEE_NOC_NB_A); CC BY 4.0. '
                   'Written by python/minimum_wages.py.',
        'countries': table,
    }, indent=1, ensure_ascii=False) + '\n')
    log(f'{len(figures)} countries with a minimum wage, {len(table)} names -> {OUT}')
    return table


if __name__ == '__main__':
    write()
