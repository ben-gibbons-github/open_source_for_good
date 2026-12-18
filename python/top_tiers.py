"""The top tiers asked apart (the owner's go-ahead, 2026-10-05: "let's try this!").

Every top tier (8.26.0-8.33.0: Titanium, Platinum and the Golds above "nothing found") is asked in its own small call, not in
the main prompt. On the hand-scored benchmark the tiers' text in the main prompt moved the model's other answers off the
sheets (experiments/2026-10-05_tiers_833_benchmark), and a search for strengths placed there made it call reputations
strong from the employers' own award pages (experiments/2026-10-05_strengths_research). So:

- the main call asks scorecard v9b: v9's questions without their tier levels;
- this call asks only the tiers, from a short evidence set: the employer's identity, our public records, and the strengths
  search (search_first's `strengths` facet), numbered after the main evidence so the merged answer cites one evidence list;
- `merge` puts a tier on the main answer only where the main answer allows it (a regulatory tier over "nothing found", not
  over a fine), and the merged answer then goes through the usual checks (an outside source for most tiers,
  `scorecard.INDEPENDENT_ONLY`; records lowering them, `completeness`).
"""
from __future__ import annotations

import json
import re

import scorecard

SC = scorecard.version('v9')
SOURCE = SC.SOURCE_SUFFIX
NOT_SHOWN = 'not_shown'
STRENGTHS_TITLE = 'Recognition, certifications and staff programmes'
# The evidence sections this call reads (by title), besides the strengths search.
SECTIONS = ('What the employer is', 'Public records')
# The main answers a tier may stand on. None: a fact that stands whatever the rating (8.30.0, 8.31.0).
PRECONDITION = {
    'product_service_health': {'strong_reputation', 'normal'},
    'worker_protection': {'none_found'},
    'regulatory_enforcement': {'none_found'},
    'public_controversies': {'none_found'},
    'ownership_changes': {'stable'},
    'layoffs': {'none_found'},
    'data_breaches': {'none_found'},
    'leadership': {'steady'},
    'financial_health': {'strong', 'stable'},
    'transparency': {'high'},
    'work_life_balance': None,
    'career_growth': None,
    'physical_safety': {'low_risk'},
    'depth_of_need': {'critical', 'high'},
    'harm': {'none'},
    'harm_to_people_served': {'precautionary', 'none_found'},
}
OWNER = {question['key']: score for score, questions in SC.RUBRIC.items() for question in questions}
BASE_TIERS = {key: [(name, description) for name, _, description in levels] for key, levels in scorecard.TOP_TIERS.items()}


def with_thresholds(levels_by_key):
    """{key: [(level, definition)]} with each level's explicit threshold (scorecard.MEDAL_THRESHOLDS) where it has one."""
    return {key: [(name, scorecard.as_definition(scorecard.MEDAL_THRESHOLDS[key][name]) if name in scorecard.MEDAL_THRESHOLDS.get(key, {}) else text)
                  for name, text in levels] for key, levels in levels_by_key.items()}


# The tier call states the explicit thresholds, as the main call does since 8.47.0 (8.48.0,
# experiments/2026-10-06_tier_thresholds.ipynb: weak tiers dropped, run-to-run agreement 0.989 -> 0.993).
USE_THRESHOLDS = True
TIERS = with_thresholds(BASE_TIERS) if USE_THRESHOLDS else BASE_TIERS
NONE_FOUND = 'none_found'
IMPACT_SECTION = 'Mission and real-world impact'


def impact_questions(version=None, thresholds=None):
    """v10's two Impact questions (harm reduced, customers empowered; the owner's ask, approved to ride in this call,
    2026-10-05): [(key, ask, [(level, description)])], asked here once the exported scorecard (or `version`) has them; with
    `thresholds` (USE_THRESHOLDS unless given), each level's explicit threshold as its description."""
    import export_scorecard
    keys = {question['key'] for question in scorecard.version(version or export_scorecard.SCORECARD_VERSION).RUBRIC['impact']}
    questions = [(key, ask, [(name, text) for name, _, text in levels]) for key, ask, levels in scorecard.NEW_IMPACT if key in keys]
    if USE_THRESHOLDS if thresholds is None else thresholds:
        defined = with_thresholds({key: levels for key, _, levels in questions})
        questions = [(key, ask, defined[key]) for key, ask, _ in questions]
    return questions


# Scorecard v11 (scorecard_v11.py): Governance's two top levels in Openness's place; Impact's top levels are the impact call's
# (impact_call.py), as are v10's two Impact questions that rode here.
V11_DROPPED = ('transparency', 'harm', 'harm_to_people_served', 'depth_of_need')
V11_LABELS = {}


def v11_tiers(tiers, precondition):
    """(tiers, preconditions) under scorecard v11, from v10's."""
    import scorecard_v11
    key, label, _, levels = scorecard_v11.GOVERNANCE
    V11_LABELS[key] = label
    kept = {name: value for name, value in tiers.items() if name not in V11_DROPPED}
    kept[key] = [(name, scorecard.as_definition(text)) for name, _, _, text in levels if name in scorecard_v11.GOVERNANCE_TIERS]
    allowed = {name: value for name, value in precondition.items() if name not in V11_DROPPED}
    allowed[key] = {'oversight', 'reports'}
    return kept, allowed


def _v11_adopted():
    import scorecard_v11
    return scorecard_v11.ADOPTED


if _v11_adopted():
    TIERS, PRECONDITION = v11_tiers(TIERS, PRECONDITION)
    OWNER['governance'] = 'audit'
IMPACT = [] if _v11_adopted() else impact_questions()
_RUBRIC = scorecard.version('v11m').RUBRIC if _v11_adopted() else SC.RUBRIC
assert set(PRECONDITION) == set(TIERS), set(PRECONDITION) ^ set(TIERS)
for _key, _allowed in PRECONDITION.items():
    _levels = {level[0] for question in _RUBRIC[OWNER[_key]] if question['key'] == _key for level in question['levels']}
    assert _allowed is None or _allowed <= _levels, (_key, _allowed - _levels)

INSTRUCTIONS = """You are looking for an employer's exceptional strengths in the evidence below, and only there.

{role}
For each question, give the highest level the evidence shows, with the number of the item that shows it (`<key>_source`),
or `not_shown` with a null source when no item shows it. Whether the employer has problems (lawsuits, fines, breaches,
layoffs, controversies) is judged elsewhere: answer only whether the evidence shows the strength the level describes.
- A level needs an outside source: news, the ranking or certifying body, a regulator, a rating agency, an independent review
  or data site, or the public records. The employer's own website, careers pages, job ads and press releases can't show
  one, except the facts a level says its own pages may state (family ownership, a stated no-layoff policy, named
  tuition, training or certification programmes, its working week).
- Read the item for exactly what it says: one award or a "best of" list isn't a top national ranking, a certification of
  one site isn't the whole employer's, and an award the employer gives to others isn't its own.
- Make sure the item is about this employer, not another organisation with a similar name.{impact_note}

### Questions
{questions}

Return ONLY valid JSON: {{"tiers": {{"<key>": "<level or not_shown>", "<key>_source": <number or null>, ...}}}} with every key above.

## Research evidence
{evidence}
"""


IMPACT_NOTE = ("\n- The Impact questions at the end ask what its work does for others: the harm it reduces beyond its own operations, "
               "and how much it leaves the people it serves more capable. Give the level the evidence shows, or `none_found`. "
               "Their two highest levels need an outside source too.")
# The note asked (8.37.0): the first version's answers cited shop pages, job ads and staff volunteering (68 answers, many
# showing nothing of the kind); this one keeps 15, 13 right on a hand read (experiments/2026-10-05_impact_questions_strict).
IMPACT_NOTE_STRICT = IMPACT_NOTE + ("\n- Every Impact level needs an item describing a programme, product or service that does this for the people it serves "
                                    "(its customers, students, patients or clients), or that reduces this harm, and what it does. A list of its "
                                    "products or services, a store, home or careers page, a job ad, its staff's volunteering or its rankings "
                                    "isn't one: answer `none_found` unless an item says what the programme does.")


def questions_text(impact=None, tiers=None):
    """The tier questions, one line each: the question's tray name, its levels from the highest, and `not_shown`; then the
    Impact questions riding along, with `none_found`."""
    import export_scorecard
    impact = IMPACT if impact is None else impact
    lines = []
    for key, levels in (TIERS if tiers is None else tiers).items():
        label = export_scorecard.DISPLAY.get(key, {}).get('label') or V11_LABELS.get(key, key)
        options = '; '.join(f'`{name}` = {description}' for name, description in levels)
        lines.append(f'- `{key}` ({label}): {options}; `{NOT_SHOWN}` = no item shows any of these.')
    for key, ask, levels in impact:
        label = export_scorecard.DISPLAY.get(key, {}).get('label', key)
        options = '; '.join(f'`{name}` = {description}' for name, description in levels)
        lines.append(f'- `{key}` ({label}, Impact): {ask} {options}; `{NONE_FOUND}` = nothing in the evidence.')
    return '\n'.join(lines)


def schema(impact=None):
    impact = IMPACT if impact is None else impact
    properties = {}
    for key, levels in TIERS.items():
        properties[key] = {'type': 'STRING', 'enum': [name for name, _ in levels] + [NOT_SHOWN]}
        properties[f'{key}{SOURCE}'] = {'type': 'INTEGER', 'nullable': True}
    for key, _, levels in impact:
        properties[key] = {'type': 'STRING', 'enum': [name for name, _ in levels] + [NONE_FOUND]}
        properties[f'{key}{SOURCE}'] = {'type': 'INTEGER', 'nullable': True}
    order = [name for key in [*TIERS, *(key for key, _, _ in impact)] for name in (key, f'{key}{SOURCE}')]
    return {'type': 'OBJECT', 'properties': {'tiers': {'type': 'OBJECT', 'properties': properties, 'required': order, 'propertyOrdering': order}},
            'required': ['tiers']}


def evidence_sections(prompt):
    """[(title, body)] of a combined prompt's evidence sections (the main evidence with the strengths section after it)."""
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


def prompt(combined_prompt, role_block, impact=None, note=None, tiers=None):
    """The tier call's prompt from a combined prompt (main evidence plus the strengths section) and its role block; with
    the Impact questions, their evidence section too."""
    impact = IMPACT if impact is None else impact
    sections = SECTIONS + ((IMPACT_SECTION,) if impact else ())
    kept = [f'### {title}\n{body}' for title, body in evidence_sections(combined_prompt)
            if title.startswith(sections) or title == STRENGTHS_TITLE]
    return INSTRUCTIONS.format(role=role_block.strip() + '\n', questions=questions_text(impact, tiers), evidence='\n'.join(kept),
                               impact_note=(note or IMPACT_NOTE_STRICT) if impact else '')


EVIDENCE_LINE = re.compile(r'^\[(\d+)\]\s', re.M)
URL = re.compile(r'<(https?://[^>]+)>\s*$')


def add_strengths(researcher, prompt, name, key):
    """(the prompt with the strengths search's results as the last section of its research evidence, numbered after its
    last item, pages already in it left out; items kept; new search cost). researcher: a search_first.Researcher whose
    search cache and robots signals it shares."""
    import search_first
    if f'### {STRENGTHS_TITLE}\n' in prompt or '## Research evidence' not in prompt:
        return prompt, 0, 0.0
    settings = {**researcher.settings, 'facet_objectives': {**(researcher.settings.get('facet_objectives') or {}),
                                                            'strengths': search_first.STRENGTHS_OBJECTIVE}}
    record = researcher.record_for(prompt, name, key)
    evidence, stats = search_first.gather(record, researcher.provider, {'strengths': search_first.STRENGTHS_QUERIES},
                                          researcher.search_cache, researcher.robots, settings)
    first = max((int(n) for n in EVIDENCE_LINE.findall(prompt)), default=0) + 1
    kept = []
    for line in evidence.splitlines()[1:]:
        url = URL.search(line)
        if not line.startswith('[') or (url and url.group(1) in prompt):
            continue
        kept.append(re.sub(r'^\[\d+\]', f'[{first + len(kept)}]', line))
    section = '\n'.join([f'### {STRENGTHS_TITLE}'] + (kept or ['(no relevant public results found)']))
    start = prompt.index('## Research evidence')
    later = re.search(r'\n## (?!Research evidence)', prompt[start:])
    at = start + later.start() if later else len(prompt)
    return prompt[:at].rstrip('\n') + '\n\n' + section + '\n' + prompt[at:], len(kept), stats.get('search_cost', 0.0)


def main_prompt(prompt):
    """The main call's prompt: the stored prompt without the strengths section (the main answer never sees it)."""
    start = prompt.find(f'\n### {STRENGTHS_TITLE}\n')
    if start < 0:
        return prompt
    end = re.search(r'\n(?=### |## )', prompt[start + 1:])
    return prompt[:start] + (prompt[start + 1 + end.start():] if end else '\n')


def merge(main_text, tier_text, impact=None):
    """(the main answer with the tiers its answers allow, [what changed]). The merged answer still goes through the checks."""
    try:
        main = json.loads(main_text)
        tiers = (json.loads(tier_text or '{}') or {}).get('tiers') or {}
    except (TypeError, ValueError):
        return main_text, []
    rubric = main.get('rubric')
    if not isinstance(rubric, dict):
        return main_text, []
    changed = []
    for key, allowed in PRECONDITION.items():
        level, source = tiers.get(key), tiers.get(f'{key}{SOURCE}')
        if level not in {name for name, _ in TIERS[key]} or not isinstance(source, int):
            continue
        part = rubric.get(OWNER[key])
        if not isinstance(part, dict) or (allowed is not None and part.get(key) not in allowed):
            continue
        changed.append(f'{key}: {part.get(key)} -> {level} [{source}]')
        part[key], part[f'{key}{SOURCE}'] = level, source
    for key, _, levels in (IMPACT if impact is None else impact):
        level, source = tiers.get(key), tiers.get(f'{key}{SOURCE}')
        if level not in {name for name, _ in levels} or not isinstance(source, int):
            continue
        part = rubric.setdefault('impact', {})
        if isinstance(part, dict):
            changed.append(f'{key}: {level} [{source}]')
            part[key], part[f'{key}{SOURCE}'] = level, source
    return (json.dumps(main, ensure_ascii=False) if changed else main_text), changed
