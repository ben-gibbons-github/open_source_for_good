"""Scorecard v11's impact call (candidate, 2026-10-07; the owner's redesign, scorecard_v11.py): the medal categories asked in a
call of their own, from a focused evidence set, as the top tiers are (top_tiers.py).

- Eight searches of its own (V11_QUERIES, one request each, $0.008 an employer), numbered after the main evidence: measured
  results and the people served; workforce, accessibility and sourcing practices; governance, pay and ownership; research,
  technology, climate and giving; independent ratings and evaluations (added 2026-10-07, 2026-10-07_v11_ratings_search);
  and, since 9.34.0, quality of results and affordability; climate results, donation and transplant; and institutions'
  sustainability, data security, purchasing and new capacity.
- It reads the employer's identity, the public records and this site's measures, the impact and strengths searches, and its
  own eight; never the reviews or the risk searches (Safety's and the environment's lower levels stay in the main call).
- Every answer gives the highest medal whose threshold an item shows, that item's number, and the counted fact (`_fact`, a
  few words: "CMS 5 stars", "12,400 patients a year") so the medal can be checked and shown.
- `merge` puts the medals on the main answer: the Impact categories, Executive Compensation (Org Health) and Worker
  Ownership (Quality of Life); Safety's and the environment's Platinum and Titanium only over the main answer's `none_found`.
"""
from __future__ import annotations

import json
import re

import scorecard_v11 as v11

SOURCE = '_source'
FACT = '_fact'
NOT_SHOWN = 'not_shown'

V11_QUERIES = {
    'outcomes': ['{name} impact report people served results', '{name} patients students clients served a year statistics',
                 '{name} low-income children seniors disabled served program outcomes'],
    'practices': ['{name} second chance hiring apprenticeship living wage', '{name} accessibility WCAG VPAT Disability Equality Index',
                  '{name} supplier code of conduct audits fair trade conflict minerals'],
    'governance_pay': ['{name} CEO pay ratio median employee', '{name} board of directors independent ethics whistleblower',
                       '{name} employee owned ESOP profit sharing pay equity'],
    'research_giving': ['{name} research and development spending patents', '{name} emissions reduction science based targets CDP renewable',
                        '{name} donations grants foundation nonprofit 501(c)(3)', '{name} privacy security certification ISO 27001'],
    # 2026-10-07 (the labelled set's R10): charities and hospitals lost medals for want of an outside rating in their evidence.
    'ratings': ['{name} Charity Navigator rating', '{name} CMS star rating Leapfrog hospital safety grade',
                '{name} independent rating ranking accreditation evaluation'],
    # 9.34.0 (the owner, 2026-10-12: "It's ok to increase search cost"): three searches for the medals of that version, which
    # the five above brought little for: Quality of Outcomes and Affordability & Free Access; Climate Solutions Delivered
    # and Donation & Transplant; and the four medals few answers held (the environment's upper levels, Tech Safety, Ethical
    # Supply Chain, Investment in Future Impact) as institutions earn them.
    'quality_affordability': ['{name} quality outcomes Magnet designation graduation rate test scores inspection rating',
                              '{name} charity care financial assistance sliding fee scale free services uninsured',
                              '{name} scholarships financial aid Pell low-income students tuition free net price'],
    'climate_donation': ['{name} megawatts installed emissions avoided tonnes CO2 homes retrofitted weatherized',
                         '{name} carbon removal verified tonnes delivered renewable capacity operating',
                         '{name} blood donations units collected organ transplants performed donors registered'],
    'institution_practices': ['{name} AASHE STARS Practice Greenhealth LEED emissions reduction sustainability rating',
                              '{name} HITRUST SOC 2 ISO 27001 certification patient student data security',
                              '{name} local sustainable fair trade purchasing supplier diversity spend',
                              '{name} new facility expansion funded groundbreaking beds homes capacity opening'],
}
V11_OBJECTIVES = {
    'outcomes': ('Measured results of the work of "{name}": how many people it serves or helps a year (patients, students, clients, '
                 'meals, households, customers), who they are (children, older people, people on low incomes, disabled people, '
                 'marginalised groups), outcome figures, accreditations, quality ratings and rankings, independent evaluations, and '
                 'where it works (towns, counties, states, countries).'),
    'practices': ('Concrete practices of "{name}": programmes hiring people facing barriers (second-chance, disability, veterans, '
                  'refugees, apprenticeships) and how many they hire, living-wage commitments, digital and physical accessibility '
                  '(WCAG statements, VPAT reports, Disability Equality Index), and its supply chain (supplier codes and audits, '
                  'certified raw materials, fair trade, conflict minerals, supplier lists).'),
    'governance_pay': ('How "{name}" is governed and pays: its board (independent members), code of ethics, anti-corruption and '
                       'whistleblower policies, governance ratings or certifications, the ratio of its chief executive\'s pay to its '
                       'median worker\'s, pay equity audits or pay-gap reports, salary bands, profit sharing and employee ownership '
                       '(ESOP, employee ownership trust, cooperative).'),
    'research_giving': ('The research and development of "{name}" (spending, patents, regulator approvals, open-source work), the '
                        "safety and privacy of its technology (security certifications, audits, data-selling policies), its climate "
                        'action (emissions figures, Science Based Targets, CDP scores, renewable energy), and its giving (grants and '
                        'donations with amounts, its foundation, nonprofit or charity status).'),
    'ratings': ('Independent ratings of "{name}" and its results: charity ratings (Charity Navigator, CharityWatch, Candid seals, BBB '
                'Wise Giving), hospital and care quality ratings (CMS star ratings, Leapfrog safety grades, US News rankings, '
                "inspectors' ratings), school and college results (government data, rankings), accreditations, and independent "
                'evaluations of its programmes, with the rating and its year.'),
    'quality_affordability': ('How well "{name}" does its care or teaching and what it costs the people it serves: quality ratings and '
                              'designations (CMS stars, Leapfrog grades, Magnet, inspection grades, trauma, stroke or cancer centre '
                              'certifications), published outcome figures (readmissions, graduation and completion rates, test-score '
                              'growth), and affordability (charity care amounts and share of spending, financial-assistance and '
                              'sliding-fee policies with income limits, free services, the share of patients uninsured or on Medicaid, '
                              'the share of students on Pell grants or free school meals, scholarships, net price, tuition-free '
                              'programmes, medical-debt collection practices).'),
    'climate_donation': ('Counted results of the climate work of "{name}" (megawatts of renewable or carbon-free power built or '
                         'operating, megawatt-hours generated or stored, tonnes of CO2 avoided or removed and verified, homes and '
                         'buildings retrofitted or weatherised, electric vehicles, chargers or heat pumps deployed), and of its '
                         'donation and transplant work (units of blood collected or supplied, organs recovered or transplanted, '
                         'tissue, cornea, marrow or milk donations, donors registered, transplant outcomes, accreditations for it).'),
    'institution_practices': ('How "{name}" runs itself as an institution: sustainability ratings and measured emissions cuts (AASHE '
                              'STARS, Practice Greenhealth, LEED, CDP, Science Based Targets), security certifications for the '
                              'records it holds on patients, students or clients (HITRUST, SOC 2, ISO 27001), what it buys (shares '
                              'of food or spending from local, certified, fair-trade, diverse-owned or social-enterprise suppliers, '
                              'Fair Trade designations, Worker Rights Consortium affiliation), and new capacity it is building with '
                              'its funding and what it will add (beds, clinics, school places, homes, megawatts).'),
}
V11_TITLES = {'outcomes': 'Measured results and people served', 'practices': 'Workforce, access and sourcing practices',
              'governance_pay': 'Governance, pay and ownership', 'research_giving': 'Research, technology, climate and giving',
              'ratings': 'Independent ratings and evaluations',
              'quality_affordability': 'Quality of results and affordability', 'climate_donation': 'Climate results, donation and transplant',
              'institution_practices': 'Sustainability, data security, purchasing and new capacity'}
# The evidence sections this call reads, by title (prefix), besides its own.
READS = ('What the employer is', 'Public records', "This site's measures and official filings", 'Mission and real-world impact',
         'Recognition, certifications and staff programmes', 'Education quality and reach')

EVIDENCE_LINE = re.compile(r'^\[(\d+)\]\s', re.M)
URL = re.compile(r'<(https?://[^>]+)>\s*$')


def add_v11_evidence(researcher, prompt, name, key, facets=None):
    """(the prompt with the searches' results as the last sections of its research evidence, numbered after its last item,
    pages already in it left out; items kept; new search cost). Only the facets (default: all of V11_QUERIES) whose section
    the prompt doesn't have yet. researcher: a search_first.Researcher."""
    import search_first
    facets = [facet for facet in (facets or V11_QUERIES) if f'### {V11_TITLES[facet]}\n' not in prompt]
    if not facets or '## Research evidence' not in prompt:
        return prompt, 0, 0.0
    settings = {**researcher.settings, 'facet_objectives': {**(researcher.settings.get('facet_objectives') or {}), **V11_OBJECTIVES}}
    record = researcher.record_for(prompt, name, key)
    first = max((int(n) for n in EVIDENCE_LINE.findall(prompt)), default=0) + 1
    sections, kept_count, cost = [], 0, 0.0
    for facet in facets:
        queries = V11_QUERIES[facet]
        evidence, stats = search_first.gather(record, researcher.provider, {facet: queries}, researcher.search_cache, researcher.robots, settings)
        cost += stats.get('search_cost', 0.0)
        kept = []
        for line in evidence.splitlines()[1:]:
            url = URL.search(line)
            if not line.startswith('[') or (url and (url.group(1) in prompt or any(url.group(1) in k for k in sections))):
                continue
            kept.append(re.sub(r'^\[\d+\]', f'[{first + kept_count + len(kept)}]', line))
        kept_count += len(kept)
        sections.append('\n'.join([f'### {V11_TITLES[facet]}'] + (kept or ['(no relevant public results found)'])))
    start = prompt.index('## Research evidence')
    later = re.search(r'\n## (?!Research evidence)', prompt[start:])
    at = start + later.start() if later else len(prompt)
    return prompt[:at].rstrip('\n') + '\n\n' + '\n\n'.join(sections) + '\n' + prompt[at:], kept_count, cost


def main_prompt(prompt):
    """A prompt without the impact call's sections: what the main call reads (the impact call's searches are its own)."""
    for title in V11_TITLES.values():
        start = prompt.find(f'\n### {title}\n')
        if start >= 0:
            end = re.search(r'\n(?=### |## )', prompt[start + 1:])
            prompt = prompt[:start] + (prompt[start + 1 + end.start():] if end else '\n')
    return prompt


def evidence_sections(prompt):
    """[(title, body)] of a prompt's research evidence sections."""
    start = prompt.find('## Research evidence')
    if start < 0:
        return []
    tail = prompt[start:]
    later = re.search(r'\n## (?!Research evidence)', tail)
    tail = tail[:later.start()] if later else tail
    out = []
    for block in re.split(r'\n(?=### )', tail)[1:]:
        title, _, body = block.partition('\n')
        out.append((title.removeprefix('### ').strip(), body.rstrip('\n')))
    return out


INSTRUCTIONS = """You are finding the measured good an employer does, from the evidence below and only there.

{role}
For each question, read every evidence item (the one that meets the highest level is often late in the list), then give the
highest level whose threshold an evidence item shows, the number of that item (`<key>_source`),
and the fact in the item that meets the threshold in at most 15 words (`<key>_fact`, e.g. "CMS 5-star rating", "12,400 patients
a year", "R&D 18% of revenue in 2025"); or `none_found` (`not_shown` for the last two questions) with a null source and fact.
- {evidence_rule}
- A number must be stated in the item: never estimate, add up or infer one. A level that says "a year" needs a yearly figure
  (or one for a stated year).
- Read the item for exactly what it says: a plan, target or pilot isn't a result; one site's certification isn't the whole
  employer's; an award the employer gives to others isn't its own; another organisation of a similar name isn't this one.
- Whether the employer has problems (lawsuits, fines, breaches, layoffs) is judged elsewhere, except where a level says "no
  ... found": answer only whether the evidence shows what the level describes.
- Reach counts the people reached by the work you gave a medal in {people}, not its customers in general.

### Questions
{questions}

{summary}Return ONLY valid JSON: {{"medals": {{"<key>": "<level>", "<key>_source": <number or null>, "<key>_fact": "<fact or empty>", ...}}{summary_key}}}
with every key above.

## Research evidence
{evidence}
"""


# The Impact summary written here (candidate, 2026-10-07_v11_impact_summary): from the facts behind the medals, under the
# main call's summary rules (scorecard.summary_instructions), so the claim checks apply unchanged.
SUMMARY_INSTRUCTIONS = """### Summary (`impactSummary`)
Also write `impactSummary`: what the employer measurably does for people and the planet, from the facts behind the medals you
gave and the items they cite, in 4-6 sentences and 100-160 words; never under 80 words (when little was found, say what was
and wasn't found). Cite evidence inline as [n] right after each claim it supports. Every sentence cites the item that states
it, except a plain line saying what the web search didn't find, which names the search as its subject and cites nothing
(e.g. "Web search found no independent rating of its care."). Name the counted facts (people served, ratings, amounts);
never its goals, pledges, values, mission statements or slogans, and no closing verdict, overall assessment or advice to
applicants. Add nothing from your own knowledge: every name, date, figure and cause in a sentence must be in an item it
cites. Write in your own words: never copy a sentence, or more than a few words in a row, from an evidence item.

"""


def questions():
    """[(key, label, ask, [(level, threshold)], nothing)] in the order asked: the medal categories, then Safety's and the
    environment's top two levels."""
    out = [(key, label, ask, [(level, text) for level, _, text in levels], v11.NONE_FOUND)
           for key, score, label, ask, levels in v11.CATEGORIES if key not in v11.MERGED_INTO]
    for key, label, ask, levels in (v11.SAFETY, v11.ENVIRONMENT):
        upper = v11.UPPER[key]
        out.append((key, label, ask, [(level, text) for level, _, _, text in levels if level in upper], NOT_SHOWN))
    return out


def questions_text():
    lines = []
    for key, label, ask, levels, nothing in questions():
        options = '; '.join(f'`{level}` = {text.rstrip(".")}' for level, text in levels)
        part = {'audit': ', Org Health', 'qualityOfLife': ', Quality of Life'}.get(v11.BY_KEY.get(key, ('impact',))[0], '')
        lines.append(f'- `{key}` ({label}{part}): {ask} {options}; `{nothing}` = no item shows any of these.')
    return '\n'.join(lines)


def schema(summary=False):
    properties, order = {}, []
    for key, _, _, levels, nothing in questions():
        properties[key] = {'type': 'STRING', 'enum': [level for level, _ in levels] + [nothing]}
        properties[f'{key}{SOURCE}'] = {'type': 'INTEGER', 'nullable': True}
        properties[f'{key}{FACT}'] = {'type': 'STRING', 'nullable': True}
        order += [key, f'{key}{SOURCE}', f'{key}{FACT}']
    out = {'type': 'OBJECT', 'properties': {'medals': {'type': 'OBJECT', 'properties': properties, 'required': order, 'propertyOrdering': order}},
           'required': ['medals']}
    if summary:
        out['properties']['impactSummary'] = {'type': 'STRING'}
        out['required'].append('impactSummary')
    return out


def prompt(full_prompt, role_block, summary=False):
    """The impact call's prompt from a prompt holding the main evidence and the v11 searches' sections; with `summary`, it
    writes the Impact summary too (SUMMARY_INSTRUCTIONS)."""
    reads = READS + tuple(V11_TITLES.values())
    kept = [f'### {title}\n{body}' for title, body in evidence_sections(full_prompt) if title.startswith(reads)]
    people = ', '.join(f'`{key}`' for key in v11.PEOPLE_KEYS[:-1]) + f' or `{v11.PEOPLE_KEYS[-1]}`'
    return INSTRUCTIONS.format(role=role_block.strip() + '\n', evidence_rule=v11.EVIDENCE_RULE, questions=questions_text(),
                               people=people, evidence='\n'.join(kept), summary=SUMMARY_INSTRUCTIONS if summary else '',
                               summary_key=', "impactSummary": "<summary>"' if summary else '')


def parse(text):
    """{key: (level, source, fact)} from an answer; levels not offered count as nothing found."""
    try:
        medals = (json.loads(text or '{}') or {}).get('medals') or {}
    except (TypeError, ValueError):
        return {}
    out = {}
    for key, _, _, levels, nothing in questions():
        level = medals.get(key)
        source = medals.get(f'{key}{SOURCE}')
        if level not in {name for name, _ in levels} or not isinstance(source, int):
            level, source = nothing, None
        out[key] = (level, source, (medals.get(f'{key}{FACT}') or '').strip() if source else '')
    return out


HARM_SENTENCES = 2   # the main summary's cited sentences about harm the merged Impact summary keeps


def merged_summary(main_summary, impact_summary):
    """The Impact summary: the impact call's (the measured good, from the facts behind its medals) and the main summary's
    cited sentences about harm (at most HARM_SENTENCES: findings against the employer are the main call's, from the risk
    searches the impact call doesn't read)."""
    import claim_check
    import negative_gate
    harms = [sentence.strip() for sentence in claim_check.sentences(main_summary or '')
             if negative_gate.NEGATIVE_WORDS.search(sentence) and claim_check.CITATION.search(sentence)][:HARM_SENTENCES]
    return ' '.join([(impact_summary or '').strip(), *harms]).strip()


def merge(main_text, impact_text, summary=False):
    """(the main answer with the impact call's medals, [what changed]). Safety's and the environment's upper levels stand only
    over the main answer's `none_found`."""
    try:
        main = json.loads(main_text)
    except (TypeError, ValueError):
        return main_text, []
    rubric = main.get('rubric')
    if not isinstance(rubric, dict):
        return main_text, []
    changed = []
    if summary:
        try:
            written = ((json.loads(impact_text or '{}') or {}).get('impactSummary') or '').strip()
        except (TypeError, ValueError):
            written = ''
        if written:
            impact = main.setdefault('impact', {})
            impact['impactSummary'] = merged_summary(impact.get('impactSummary'), written)
            changed.append('impactSummary: from the impact call')
    for key, (level, source, fact) in parse(impact_text).items():
        if key in v11.SUBTRACTING:
            part = rubric.setdefault('impact', {})
            if level == NOT_SHOWN or part.get(key) != v11.NONE_FOUND:
                continue
        else:
            part = rubric.setdefault(v11.BY_KEY[key][0], {})
        if not isinstance(part, dict):
            continue
        part[key], part[f'{key}{SOURCE}'] = level, source
        if fact:
            part[f'{key}{FACT}'] = fact
        if source is not None:
            changed.append(f'{key}: {level} [{source}]')
    return json.dumps(main, ensure_ascii=False), changed
