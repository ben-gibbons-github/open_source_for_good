"""Research milestones from public records, for Impact Research & Innovation (the owner's ask, 2026-10-08: "we need something
that scores small companies / startups who are putting all their resources into social impact / climate / healthcare R&D
... Otherwise, our current impact metrics system will greatly favor large companies").

v11's medals count people, money and tonnes, which grow with an employer's size; a ten-person company developing a cancer
treatment has none of them. What it has is milestones that someone else checked and dated, whatever its size:

- **Clinical trials** it sponsors (ClinicalTrials.gov, the US National Library of Medicine's registry; its API v2): the
  trials whose lead sponsor is the employer, with their phases and start dates.
- **Research grants** it won in open competition (NIH RePORTER; the NSF award search): awards to the employer, their
  amounts and years.

Each becomes an evidence line in the filings section (own_data.SECTION), read by the impact call like any item, and sets a
floor under the Research & Innovation answer (own_data.research_from_records): records outrank the model. SBIR.gov is not
used: its robots.txt answers 403, which this repo reads as a refusal. Names match as public_records matches them (the
name, or the name and a legal form or site label); only records since SINCE count, so an old award to another company of
the same name (Mercor's 2000s NIH grants, experiments/2026-10-08_startup_impact_rd.ipynb) doesn't.

Credits: ClinicalTrials.gov (U.S. National Library of Medicine), NIH RePORTER (National Institutes of Health), NSF Award
Search (U.S. National Science Foundation): US government works, public domain.
"""
from __future__ import annotations

import re

import requests

import public_records as pr

TRIALS_API = 'https://clinicaltrials.gov/api/v2/studies'
NIH_API = 'https://api.reporter.nih.gov/v2/projects/search'
NSF_API = 'https://api.nsf.gov/services/v1/awards.json'
for _name in ('ctgov', 'nih', 'nsf'):
    pr.PACERS.setdefault(_name, pr.Pacer(1.0))   # one request a second to each

# Records from this year on count (a decade of work; older ones are a different company as often as an earlier one).
SINCE = 2016
LATE_PHASES = {'PHASE2': 'Phase 2', 'PHASE3': 'Phase 3', 'PHASE4': 'Phase 4'}
# The levels records set (the ladder; scorecard_v11's Research & Innovation thresholds name them too), at most Gold: a regulator's
# approval is Gold there already, and Platinum asks for a breakthrough the records don't show. Trials: a registered trial
# Silver, Phase 2 or later Gold. Grants won in open competition, in all since SINCE: any Bronze, $250,000 Silver,
# $1,000,000 Gold (an SBIR Phase II or an NIH R01 is about $1M-2M).
TRIAL_LEVELS = [('PHASE2', 'gold'), ('PHASE3', 'gold'), ('PHASE4', 'gold')]
GRANT_LEVELS = [(1_000_000, 'gold'), (250_000, 'silver'), (1, 'bronze')]
ORDER = ['none_found', 'bronze', 'silver', 'gold', 'platinum', 'titanium']


# A record is the employer's when it names the employer and at most a legal form or a country marker after it ("Revolution
# Medicines, Inc.", "Immatics US, Inc."). Stricter than public_records.name_matches, which also reads a site after a dash or
# slash: NIH's "TRAVELERS/IMMIGRANTS AID'S/HEARTLND ALLI" (Heartland Alliance) had matched Travelers, an insurer.
LEGAL_FORMS = {'LLC', 'INC', 'INCORPORATED', 'CORP', 'CORPORATION', 'CO', 'COMPANY', 'LTD', 'LIMITED', 'LP', 'LLP', 'PC', 'PLLC', 'THE',
               'PLC', 'GMBH', 'AG', 'SA', 'SE', 'NV', 'BV', 'AB', 'AS', 'OY', 'SPA', 'SRL', 'SAS', 'KG'}


def same_name(record_name, target):
    """Whether a record's name is the employer's (target: public_records.norm of its name)."""
    candidate = re.sub(r'^THE ', '', pr.norm(pr.DOTTED.sub(r'\1', str(record_name or ''))))
    target = re.sub(r'^THE ', '', target)
    if candidate == target:
        return True
    if not candidate.startswith(target + ' '):
        return False
    return all(word in LEGAL_FORMS or word in pr.COUNTRY_WORDS for word in candidate[len(target):].split())


def year_of(text):
    match = re.match(r'(\d{4})', str(text or ''))
    return int(match.group(1)) if match else None


def trials(employer, cache):
    """[{'nct', 'phases', 'status', 'start', 'sponsor'}]: registered trials whose lead sponsor is the employer."""
    def fetch():
        out, token = [], None
        for _ in range(10):
            params = {'query.lead': employer, 'pageSize': 100, 'fields': 'NCTId,Phase,OverallStatus,LeadSponsorName,StartDate'}
            if token:
                params['pageToken'] = token
            data = pr._get(TRIALS_API, params=params, pacer='ctgov') or {}
            for study in data.get('studies', []):
                p = study.get('protocolSection', {})
                out.append({'nct': p.get('identificationModule', {}).get('nctId'),
                            'phases': p.get('designModule', {}).get('phases') or [],
                            'status': p.get('statusModule', {}).get('overallStatus'),
                            'start': (p.get('statusModule', {}).get('startDateStruct') or {}).get('date'),
                            'sponsor': p.get('sponsorCollaboratorsModule', {}).get('leadSponsor', {}).get('name')})
            token = data.get('nextPageToken')
            if not token:
                break
        return out
    target = pr.norm(employer)
    return [t for t in cache.get_or(['ctgov-lead-v1', employer], fetch) if same_name(t['sponsor'], target)]


def nih(employer, cache):
    """[{'org', 'year', 'amount', 'activity', 'title', 'id'}]: NIH projects awarded to the employer."""
    def fetch():
        pr.PACERS['nih'].wait()
        body = {'criteria': {'org_names': [employer]}, 'offset': 0, 'limit': 500,
                'include_fields': ['ApplId', 'ProjectNum', 'FiscalYear', 'AwardAmount', 'Organization', 'ProjectTitle', 'ActivityCode']}
        response = requests.post(NIH_API, json=body, headers={'User-Agent': pr.USER_AGENT}, timeout=90)
        if response.status_code == 400:   # a name its search can't take (some punctuation): nothing found under it
            return []
        response.raise_for_status()
        return [{'org': (p.get('organization') or {}).get('org_name'), 'year': p.get('fiscal_year'), 'amount': p.get('award_amount') or 0,
                 'activity': p.get('activity_code'), 'title': p.get('project_title'), 'id': p.get('appl_id')}
                for p in response.json().get('results', [])]
    target = pr.norm(employer)
    return [g for g in cache.get_or(['nih-org-v2', employer], fetch) if same_name(g['org'], target)]


def nsf(employer, cache):
    """[{'org', 'amount', 'start', 'program', 'title', 'id'}]: NSF awards to the employer."""
    def fetch():
        out = []
        for offset in range(1, 201, 25):
            data = pr._get(NSF_API, params={'awardeeName': f'"{employer}"', 'rpp': 25, 'offset': offset,
                                            'printFields': 'id,title,awardeeName,fundsObligatedAmt,startDate,fundProgramName'}, pacer='nsf') or {}
            awards = (data.get('response') or {}).get('award') or []
            out += [{'org': a.get('awardeeName'), 'amount': float(a.get('fundsObligatedAmt') or 0), 'start': a.get('startDate'),
                     'program': a.get('fundProgramName'), 'title': a.get('title'), 'id': a.get('id')} for a in awards]
            if len(awards) < 25:
                break
        return out
    target = pr.norm(employer)
    return [a for a in cache.get_or(['nsf-awardee-v2', employer], fetch) if same_name(a['org'], target)]


# NIH funds health research only; NSF funds every field, so an NSF award counts when its title or programme names one of
# Research & Innovation's fields (health, climate and clean energy, food and water, safety, education or accessibility).
IMPACT_FIELD = re.compile(r'health|medic|clinic|disease|cancer|therap|diagnos|vaccin|patient|climate|carbon|emission|energy|solar|wind|'
                          r'battery|batteries|hydrogen|geothermal|nuclear|grid|renewable|sustainab|environment|water|food|agricultur|'
                          r'crop|safety|educat|learning|STEM|student|teach|accessib|disabilit|assistive', re.I)


def nsf_year(award):
    """An NSF award's start year (its dates read MM/DD/YYYY)."""
    match = re.search(r'(\d{4})$', str(award.get('start') or ''))
    return int(match.group(1)) if match else None


def trial_level(found):
    """The medal a list of trials (since SINCE) shows: Silver for any, Gold for Phase 2 or later."""
    if not found:
        return 'none_found'
    phases = {phase for trial in found for phase in trial['phases']}
    return next((level for phase, level in TRIAL_LEVELS if phase in phases), 'silver')


def grant_level(total):
    return next((level for floor, level in GRANT_LEVELS if total >= floor), 'none_found')


def facts(name, cache):
    """Evidence facts ({'kind', 'level', 'url', 'text'}) from the employer's trials and grants since SINCE; [] without any."""
    out = []
    recent = [t for t in trials(name, cache) if (year_of(t['start']) or 0) >= SINCE]
    if recent:
        latest = max(recent, key=lambda t: str(t['start'] or ''))
        late = sorted({LATE_PHASES[p] for t in recent for p in t['phases'] if p in LATE_PHASES})
        counts = ', '.join(f"{sum(LATE_PHASES.get(p) == phase for t in recent for p in t['phases'])} in {phase}" for phase in late)
        out.append({'kind': 'trials', 'level': trial_level(recent), 'url': f"https://clinicaltrials.gov/study/{latest['nct']}",
                    'text': f"ClinicalTrials.gov: {latest['sponsor']} is the lead sponsor of {len(recent)} registered clinical "
                            f"{'trial' if len(recent) == 1 else 'trials'} started since {SINCE}{f' ({counts})' if counts else ''}; the "
                            f"latest, {latest['nct']}, started {latest['start']}."})
    awards = [(g['amount'], g['year'], g['title'], f"https://reporter.nih.gov/project-details/{g['id']}", g['org'])
              for g in nih(name, cache) if (g['year'] or 0) >= SINCE and g['amount'] and g['id']]
    awards += [(a['amount'], nsf_year(a), a['title'], f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={a['id']}", a['org'])
               for a in nsf(name, cache) if (nsf_year(a) or 0) >= SINCE and a['amount'] and a['id']
               and IMPACT_FIELD.search(f"{a.get('title') or ''} {a.get('program') or ''}")]
    if awards:
        total = sum(amount for amount, *_ in awards)
        amount, year, title, url, org = max(awards)
        out.append({'kind': 'grants', 'level': grant_level(total), 'url': url,
                    'text': f"NIH and NSF award records: {org} won {len(awards)} research "
                            f"{'grant' if len(awards) == 1 else 'grants'} since {SINCE}, ${total:,.0f} in all; the largest, "
                            f"\"{title}\" ({year}), ${amount:,.0f}."})
    return out


TRIALS_ITEM = re.compile(r'^ClinicalTrials\.gov: .+? is the lead sponsor of (\d+) registered clinical trials? started since (\d{4})(?: \(([^)]*)\))?;')
GRANTS_ITEM = re.compile(r'^NIH and NSF award records: .+? won (\d+) research grants? since (\d{4}), \$([\d,]+) in all;')


def item_level(text):
    """The level an evidence line of ours shows (facts' text), or None when the line isn't one."""
    trial = TRIALS_ITEM.match(text or '')
    if trial:
        phases = trial.group(3) or ''
        return 'gold' if re.search(r'Phase [234]', phases) else 'silver'
    grant = GRANTS_ITEM.match(text or '')
    if grant:
        return grant_level(int(grant.group(3).replace(',', '')))
    return None
