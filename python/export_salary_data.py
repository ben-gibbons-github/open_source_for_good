"""Exports what the server's salary estimator (server/src/salary/SalaryEstimator.ts) needs from python/salary_estimate.py:
the O*NET title index (normalised title -> occupation, ties already given to the occupation with the most US jobs) and
the BLS wage percentiles by occupation, nationally and by state. Python stays the one definition; the server ports its
title normalisation, matching, state parsing and seniority rules, and a parity fixture checks the port.

    python3 python/export_salary_data.py [--out server/data/salary/salary_data.json.gz] [--fixture server/src/salary/salary_parity.json]

Sources (credit them where estimates are shown): U.S. Bureau of Labor Statistics, Occupational Employment and Wage
Statistics, May 2025 (public domain); O*NET 31.0 Database by the U.S. Department of Labor, Employment and Training
Administration (USDOL/ETA), used under the CC BY 4.0 license.
"""
import argparse
import datetime
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import salary_estimate as se  # noqa: E402
import world_wages as ww  # noqa: E402

# Each country's level from its own job ads (world_wages.fit_calibration), written by
# experiments/2026-10-06_world_salary_estimates.ipynb.
WORLD_CALIBRATION = HERE / 'world_calibration.json'
# Taiwan's job bank's categories and the survey occupation each stands for (world_wages.WorldEstimator.taiwan), written by
# experiments/2026-10-06_world_salary_taiwan_categories.ipynb.
TAIWAN_CATEGORIES = HERE / 'taiwan_job_bank_categories.json'
WORLD_SAMPLE = HERE / 'experiments' / 'cache' / 'world_posted.json'
# Titles that exercise world_wages.local_title's every rule, and some it must leave alone.
LOCAL_PARITY_TITLES = [
    ('Verkäufer/Kassierer (m/w/d) (19-26 h/Wo.) optional stellv. Filialleitung', 'germany'), ('Koch m/w/D in Vollzeit', 'germany'),
    ('Pflegefachmann/-frau für unsere Station', 'germany'), ('MitarbeiterIn im Verkauf', 'austria'), ('Lehrer:in Mathematik', 'germany'),
    ('Zimmermädchen/-bursch', 'austria'), ('Fachverkäufer Bäckerei gesucht', 'germany'), ('Kreditorenbuchhalter SAP (m/w/d)', 'germany'),
    ('Mitarbeiter_in Küche (m/w/d) in Teilzeit', 'austria'), ('Quereinsteiger als IT-Servicetechniker (m/w/d) gesucht', 'germany'),
    ('Gärtner 100%', 'switzerland'), ('Fachmann Gesundheit EFZ 80-100% in der Region Willisau', 'switzerland'),
    ('Undersköterska till AdeoCare i Märsta', 'sweden'), ('Kundtjänst medarbetare', 'sweden'), ('Fältsäljare till Goa Gubbar Fisk', 'sweden'),
    ('Sykepleier søkes til Våler kommune', 'norway'), ('Bedrijfswagenmonteur (APK 1)', 'netherlands'), ('Medewerker bijbaan', 'netherlands'),
    ('Bezorger bij Albert Heijn', 'netherlands'), ('Vendeur H/F pour notre magasin', 'france'), ('TÉCNICO/A HELPDESK- SOPORTE A REDES', 'spain'),
    # The agency's occupation in the last bracket (world_wages.official_occupation): exact, head, near, and near ones refused.
    ('Pflegefachkraft (m/w/d) (Altenpfleger/in)', 'germany'), ('Teamleitung (m/w/d) (Wirtschaftsprüfer/in)', 'germany'),
    ('Mitarbeiter (m/w/d) (Fachinformatiker/in - Systemintegration)', 'germany'), ('Polier Hochbau (m/w/d) (Polier/in)', 'germany'),
    ('Einrichter (m/w/d) (Maschineneinrichter/in (Zerspanungstechnik))', 'germany'), ('Fahrer (m/w/d) (Busfahrer/in)', 'germany'),
    ('Techniker (m/w/d) (Servicetechniker/in)', 'germany'), ('Senior Specialist (x/f/m)', 'germany'),
    # Taiwanese titles in Chinese (world_wages.TaiwanTitles): matched, refused by the high-pay guard, and an English title.
    ('家庭照顧服務員', 'taiwan'), ('兼職-大夜班門市人員【7-11吉川門市】', 'taiwan'), ('會計人員', 'taiwan'), ('駕駛員(貨車司機/物流士)', 'taiwan'),
    ('M10730 工安工程師', 'taiwan'), ('倉管人員', 'taiwan'), ('品管人員', 'taiwan'), ('Senior Engineer', 'taiwan'), ('CNC銑床作業員_夜班', 'taiwan'),
    ('品保人員', 'taiwan'), ('大樓管理員', 'taiwan'), ('教保員', 'taiwan'),
]
# EURES ads with the occupation their employment service coded (world_wages.coded_occupation): a code over a matched title,
# a code where the title matches nothing, and an id ESCO's listing doesn't know (the title then).
CODED_PARITY = [
    ('Hiker', 'netherlands', '0c408028-c48f-4df8-ba5d-c3d3be15f5a2'), ('Bezorger', 'netherlands', '3a959644-beed-4afc-8e57-d5068ae6a43e'),
    ('Mitarbeiterin (m/w/d) - Imbissverkauf (Kiosk-/Imbissverkäufer/in)', 'germany', 'e1cf6897-158d-4b48-a39e-2a3a8cac216c'),
    ('Endlich Zeit für das, was zählt: Echte Pflege mit Herz.', 'germany', '8d3e8aaa-791b-4c75-a465-f3f827028f50'),
    ('Senior Bilanzbuchhalter:in - 1210 Wien', 'austria', 'c3aae59e-1441-4b3e-bdd1-6da50dc7cf42'), ('CDI TEMPS PLEIN - TRAITEUR - CHARCUTIER.E (H/F)', 'france', 'd35f9e79-5778-43b4-8667-0e3ba1fcb19a'),
    ('Infirmier H/F', 'france', '00000000-0000-0000-0000-000000000000'),
]
# Taiwanese ads with the job bank's category in their tags (world_wages.WorldEstimator.taiwan): a title the category's ads
# agree with, one they don't (the salon's 設計師), no title match, an English title, and a category with no occupation.
TAIWAN_TAGGED_PARITY = [
    ('美髮設計師', ['TaiwanJobs', 'TW', '醫療／美容／保健', '美髮技術員']), ('培訓設計師', ['TaiwanJobs', 'TW', '醫療／美容／保健', '美髮技術員']),
    ('作業員', ['TaiwanJobs', 'TW', '製造／品管／環安', '包裝作業員']), ('Warehouse Staff', ['TaiwanJobs', 'TW', '物流／倉儲', '倉管人員']),
    ('家庭照顧服務員', ['TaiwanJobs', 'TW', '醫療／美容／保健', '照顧服務員']), ('兼職人員', ['TaiwanJobs', 'TW', '其他', '兼職人員']),
]

PERCENTILES = list(se.PERCENTILES)


def number(value):
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else round(float(value), 4)


def wage_row(row):
    return {'H': [number(getattr(row, f'H_{p}')) for p in PERCENTILES], 'A': [number(getattr(row, f'A_{p}')) for p in PERCENTILES]}


def export(out_path, fixture_path, fixture_size):
    estimator = se.Estimator()
    wages, titles = estimator.wages, estimator.titles
    data = {
        'version': se.VERSION,
        'exportedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'credits': se.CREDITS,
        'minScore': estimator.min_score,
        'percentiles': PERCENTILES,
        # In the order python/salary_estimate.TitleMatcher indexes them (it breaks similarity ties by this order).
        'titles': [[title, titles.exact[title]] for title in titles.keys],
        'national': {soc: {'occupation': row.occupation, 'employment': number(row.employment), **wage_row(row)} for soc, row in wages.national.items()},
        'state': {f'{state}|{soc}': wage_row(row) for (state, soc), row in wages.state.items()},
    }
    # Outside the US (world_wages.py): what SalaryEstimator.estimateWorld reads.
    calibration = json.loads(WORLD_CALIBRATION.read_text()) if WORLD_CALIBRATION.exists() else {}
    taiwan_categories = json.loads(TAIWAN_CATEGORIES.read_text(encoding='utf-8')) if TAIWAN_CATEGORIES.exists() else {}
    world = ww.WorldEstimator(us=estimator, calibration=calibration, taiwan_categories=taiwan_categories, coded_occupations='first')
    occupation_index = {name: i for i, (name, _, _) in enumerate(world.taiwan_matcher().categories)}
    areas = {area for area, _, _ in world.earnings.figures}
    data['world'] = {
        'version': ww.VERSION,
        'socGroups': world.groups,
        'usMean': {f'{kind}|{key}': round(value, 4) for (kind, key), value in world.us_mean.items()},
        'figures': {f'{area}|{kind}|{key}': [round(value, 4), year, currency] for (area, kind, key), (value, year, currency) in world.earnings.figures.items()},
        'countries': {name: code for name, code in world.countries.items() if code in areas},
        'calibration': {area: round(factor, 4) for area, factor in calibration.items()},
        'iscoSoc': world.isco_soc,
        # Per language, in the order its ESCO TitleMatcher indexes them (it breaks similarity ties by this order); only the
        # languages of countries with figures.
        'escoTitles': {language: [[title, world.esco(language).exact[title]] for title in world.esco(language).keys]
                       for language in sorted({lang for area in areas for lang in ww.languages(area)})},
        'countryLanguages': {area: ww.COUNTRY_LANGUAGES[area] for area in sorted(areas) if area in ww.COUNTRY_LANGUAGES},
        # A title nothing matched, cleaned of its local noise (world_wages.local_title, ported to SalaryEstimator.ts): the
        # labels too general to count, and the occupation heads a compound word may end in.
        'genericLabels': sorted(ww.GENERIC_LABELS),
        # The occupation a source coded (EURES's ESCO id, a job's `esco_occupation` meta): [ISCO unit group, ESCO's title],
        # over the title (world_wages.WorldEstimator, coded_occupations='first'); unit groups with no US occupation left out.
        'escoCodes': {key: value for key, value in sorted(world.esco_codes.items()) if value[0] in world.isco_soc},
        'compoundHeads': ww.COMPOUND_HEADS,
        # Taiwanese titles in Chinese (world_wages.TaiwanTitles, WorldEstimator.taiwan): the survey's occupations, the texts
        # each is matched by, and the rules.
        'taiwan': {'categories': [[name, digit, round(monthly, 2)] for name, digit, monthly in world.taiwan_matcher().categories],
                   'forms': [[form, index] for form, index in world.taiwan_matcher().forms], 'noise': ww.TAIWAN_NOISE,
                   'minScore': ww.TAIWAN_MIN_SCORE, 'highPay': ww.TAIWAN_HIGH_PAY, 'highPayScore': ww.TAIWAN_HIGH_PAY_SCORE,
                   'spread': list(ww.TAIWAN_SPREAD),
                   # The job bank's categories: [the occupation's index, the indexes of those its ads' titles agree with].
                   'jobBankCategories': {category: [occupation_index[entry['occupation']], [occupation_index[name] for name in entry['agree']]]
                                         for category, entry in sorted(taiwan_categories.items())}},
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, separators=(',', ':'))
    if out_path.suffix == '.gz':
        import gzip
        out_path.write_bytes(gzip.compress(text.encode('utf-8'), mtime=0))
    else:
        out_path.write_text(text)

    cases = []
    sample_file = HERE / 'salary_results' / 'test_jobs.json'
    if fixture_path and sample_file.exists():
        jobs = json.loads(sample_file.read_text())[:fixture_size]
        for job, est in zip(jobs, estimator.estimate(jobs)):
            cases.append({'title': job['title'], 'location': job['location'],
                          'meta': [pair for pair in job.get('meta') or [] if isinstance(pair, list) and pair and pair[0] == 'seniority'],
                          'expected': {'soc': est['soc'], 'score': est['score'], 'how': est['how'], 'state': est['state'], 'us': est['us'],
                                       'level': est['level'], 'area': est.get('area'), 'hour_mid': est.get('hour_mid'),
                                       'hour_low': est.get('hour_low'), 'hour_high': est.get('hour_high'), 'year_mid': est.get('year_mid')}})
        # Jobs outside the US with their countries (the world check's sample), estimated the same way.
        world_cases = []
        if WORLD_SAMPLE.exists():
            everything = [job for job in json.loads(WORLD_SAMPLE.read_text()) if job.get('country')]
            sample = everything[::97][:fixture_size // 2]
            # And titles only the local pass matches (world_wages.local_title: noise, cuts, compound heads), plus ones it
            # must leave alone, so the port's regular expressions are checked too.
            hows = world.estimate(everything, [job['country'] for job in everything])
            local = [job for job, est in zip(everything, hows) if str(est['how']).startswith(('esco-local', 'esco-compound', 'esco-official', 'taiwan'))]
            sample += local[::max(1, len(local) // 60)][:60] + [{'title': title, 'country': country} for title, country in LOCAL_PARITY_TITLES]
            sample += [{'title': title, 'country': 'taiwan', 'tags': tags} for title, tags in TAIWAN_TAGGED_PARITY]
            sample += [{'title': title, 'country': country, 'meta': [['esco_occupation', code]]} for title, country, code in CODED_PARITY]
            for job, est in zip(sample, world.estimate(sample, [job['country'] for job in sample])):
                world_cases.append({'title': job['title'], 'country': job['country'], **({'tags': job['tags']} if job.get('tags') else {}),
                                    'meta': [pair for pair in job.get('meta') or [] if isinstance(pair, list) and pair and pair[0] in ('seniority', 'esco_occupation')],
                                    'expected': {k: est.get(k) for k in ('soc', 'score', 'how', 'country', 'level', 'currency', 'figure', 'year_low', 'year_mid', 'year_high')}})
        Path(fixture_path).parent.mkdir(parents=True, exist_ok=True)
        Path(fixture_path).write_text(json.dumps({'version': se.VERSION, 'cases': cases, 'worldVersion': ww.VERSION, 'worldCases': world_cases}, indent=1))
    print(f'Wrote {out_path} (pay estimates version {se.VERSION}; {out_path.stat().st_size / 1e6:.1f} MB: {len(data["titles"]):,} titles, {len(data["national"])} occupations, '
          f'{len(data["state"]):,} occupation-state rows)' + (f'; {len(cases)} parity cases to {fixture_path}' if cases else ''))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default=str(HERE.parent / 'server' / 'data' / 'salary' / 'salary_data.json.gz'))
    parser.add_argument('--fixture', default=str(HERE.parent / 'server' / 'src' / 'salary' / 'salary_parity.json'))
    parser.add_argument('--fixture-size', type=int, default=400)
    args = parser.parse_args()
    export(args.out, args.fixture, args.fixture_size)
