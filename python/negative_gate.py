"""The negative-findings gate (the user's call, 2026-10-03: "any time we say anything negative / serious about a company,
or any time we award them a negative score around a serious category, we need to be really sure we get it right"; the
gate chosen: "two-model gate, gravest to me").

An employer whose answer publishes a negative finding (findings: an answer at a level the scorecard counts against it, or
a serious complaint theme, after the citation gate) gets the large employers' checks (python/ai_batch.py send_checks):
every cited claim checked by the stronger model, and a second model's answer to the same prompt. Then consensus() decides:

- a negative answer the second model also gives (at any level against the employer) is published at the less serious of
  the two levels: two independent answers agreeing is the strongest sign, since the claim check's "not supported" often
  means only that one item doesn't state the whole level, and its "contradicted" that the answer understates the matter
  (Emerson's enforcement, GDIT's controversies, in the large employers' reviews);
- a negative answer only this model gave is dropped (back to nothing found) when its check doesn't uphold it, and settled by
  a person when it does; one the check finds is about someone else's matter is always dropped;
- any other answer that fails a rule needing no model, or rests on another organisation's record, is dropped, as from every
  standard answer (8.25.6);
- a serious theme the check fails, or the second model doesn't report, is dropped; summary sentences the check doesn't
  uphold are dropped, and so are negative ones it only partly upholds (a summary cut too far is written again by the
  runner, as every answer's is);
- what's left is published (an automatic release, its note saying what changed), unless a person has to settle it: a
  grave finding (GRAVEST: severe legal matters, harassment or abuse, deaths, systemic harm, a scam, misconduct naming a
  leader); a finding the check upholds but the second model didn't report at all (dropping a checked finding would leave
  its checked summary sentence contradicting the scorecard), or one it couldn't check; a finding that hides the employer
  on the live site whose check fails it, though both models gave it (9.2.10); or (9.2.9, the runner's
  settle_negative) a matter alleging a death or abuse in its evidence that its legal answers don't cite and that would
  hide the employer if they did (ai_batch.uncited_grave_matters).
  Those stay held for Claude's read-through (CLAUDE.md), as large employers' answers are.
"""
from __future__ import annotations

import json
import re

import live_site

# Levels counted against the employer, least serious first (v7's questions, and v6's for answers given before).
NEGATIVE = {
    ('audit', 'legal_severity'): ['minor', 'moderate', 'serious', 'severe'],
    ('audit', 'regulatory_enforcement'): ['minor', 'significant', 'severe'],
    ('audit', 'worker_protection'): ['minor', 'notable', 'serious'],
    ('audit', 'public_controversies'): ['minor', 'major'],
    ('audit', 'legal_pattern'): ['isolated', 'several', 'recurring'],   # a count, uncited: only the second model's level applies
    ('audit', 'leadership'): ['some_concerns', 'serious_concerns'],
    ('audit', 'data_breaches'): ['minor', 'major'],
    ('audit', 'product_service_health'): ['some_problems', 'serious_problems'],
    ('audit', 'financial_health'): ['uncertain', 'distressed', 'closing'],
    ('audit', 'layoffs'): ['repeated_or_mass'],
    ('audit', 'posting_legitimacy'): ['likely_ghost_or_stale', 'likely_scam'],
    ('audit', 'identity'): ['doubtful'],
    ('audit', 'hiring_model'): ['some_red_flags', 'mlm_or_pay_to_work'],
    ('qualityOfLife', 'treatment'): ['poor', 'hostile', 'harassment_or_discrimination'],
    ('qualityOfLife', 'culture'): ['toxic', 'harassment_or_discrimination'],
    ('qualityOfLife', 'management'): ['poor', 'abusive'],
    ('qualityOfLife', 'physical_safety'): ['some_concerns', 'serious_concerns'],
    ('qualityOfLife', 'compensation'): ['exploitative'],
    ('qualityOfLife', 'work_life_balance'): ['burnout'],
    ('impact', 'harm'): ['significant', 'severe'],
    ('impact', 'harm_to_people_served'): ['isolated', 'serious', 'systemic'],
    ('impact', 'impact_washing'): ['significant', 'deceptive'],
    ('impact', 'mission_first'): ['profit_heavy', 'exploitative'],
    # Scorecard v11 (scorecard_v11.py): the environment's findings and a harmful business (no v10 answer has these keys).
    ('impact', 'environment'): ['minor', 'significant', 'major', 'severe'],
    ('impact', 'harmful_business'): ['ties', 'core'],
}
# Complaint themes that accuse it of mistreatment or danger.
SERIOUS_THEMES = {'harassment_or_discrimination', 'retaliation', 'unsafe_conditions', 'unpaid_overtime'}
# Held for a person's read-through whatever the checks say.
GRAVEST = {
    ('audit', 'legal_severity'): {'severe'}, ('audit', 'regulatory_enforcement'): {'severe'}, ('audit', 'leadership'): {'serious_concerns'},
    ('audit', 'posting_legitimacy'): {'likely_scam'}, ('audit', 'hiring_model'): {'mlm_or_pay_to_work'},
    ('qualityOfLife', 'treatment'): {'hostile', 'harassment_or_discrimination'}, ('qualityOfLife', 'culture'): {'toxic', 'harassment_or_discrimination'},
    ('qualityOfLife', 'management'): {'abusive'}, ('qualityOfLife', 'physical_safety'): {'serious_concerns'},
    ('impact', 'harm_to_people_served'): {'systemic'}, ('impact', 'impact_washing'): {'deceptive'}, ('impact', 'mission_first'): {'exploitative'},
    ('impact', 'harmful_business'): {'core'},
}
GRAVEST_THEMES = {'harassment_or_discrimination', 'retaliation'}
# The answers that hide the employer on the live site (live_site.HIDE_RULES), by question: levels each.
HIDES = {(part, key): set(levels) for part, key, levels in live_site.HIDE_RULES}
GRAVE_MATTER = 'grave'   # the Seriousness of the most serious legal matter: deaths, abuse, forced labour, endangering the public
FAILED = {'not_supported', 'contradicted', 'wrong_entity', 'unchecked'}
# A summary sentence that says something against the employer.
NEGATIVE_WORDS = re.compile(r'\b(?:lawsuits?|sued|suits?|settle\w*|fined|fines?|penalt\w+|violat\w+|citations?|cited|harass\w*|discriminat\w*|'
                            r'retaliat\w*|unsafe|injur\w*|deaths?|died|recall\w*|breach\w*|controvers\w*|scandal\w*|investigat\w*|misconduct|'
                            r'fraud\w*|class[- ]action|alleg\w*|accus\w*|charged|indict\w*|convict\w*|bullying|toxic|hostile|exploit\w*|'
                            r'deceptive|overcharg\w*|burnout|layoffs?|scam)\b', re.I)


def gated(answer_text, prompt, name=''):
    import ai_batch
    return ai_batch.gated_answers(answer_text, prompt, name)


def current():
    """{question key: question} of the scorecard version the checks read (an older question is read through its fold)."""
    import claim_check
    return {q['key']: q for qs in claim_check.SC.RUBRIC.values() for q in qs}


def cited_level(question, level):
    return any(name == level and cite for name, _, _, cite in (question or {}).get('levels') or [])


def findings(answer_text, prompt, name=''):
    """{'negative': ['score.question: level', ...], 'gravest': [...]}: what the answer publishes against the employer,
    after the citation gate. Empty lists when nothing (or an unreadable answer)."""
    try:
        answers = gated(answer_text, prompt, name)
    except (TypeError, ValueError):
        return {'negative': [], 'gravest': []}
    negative, gravest = [], []
    questions = current()
    for (score, key), levels in NEGATIVE.items():
        level = (answers.get(score) or {}).get(key)
        if key in questions and level in levels and not (key == 'legal_pattern' and level == 'isolated'):
            negative.append(f'{score}.{key}: {level}')
            if level in GRAVEST.get((score, key), ()):
                gravest.append(f'{score}.{key}: {level}')
    for theme in (answers.get('qualityOfLife') or {}).get('complaint_themes') or []:
        if isinstance(theme, dict) and theme.get('item') in SERIOUS_THEMES:
            negative.append(f"qualityOfLife.complaint_themes: {theme['item']}")
            if theme['item'] in GRAVEST_THEMES:
                gravest.append(f"qualityOfLife.complaint_themes: {theme['item']}")
    if negative and (answers.get('audit') or {}).get('allegation_gravity') == GRAVE_MATTER:
        gravest.append('audit.allegation_gravity: grave')
    return {'negative': negative, 'gravest': gravest}


def with_code_rules(answer_text, prompt, name=''):
    """The second opinion with the answers code sets on every answer (our own data and filings, the completeness rules),
    as the first answer has them: a finding set from a record isn't one model's alone."""
    import claim_check
    import completeness
    import own_data
    text, _ = own_data.apply(answer_text, prompt)
    text, _ = completeness.apply(text, prompt, claim_check.own_site(prompt)[0] or name)
    return text


def verdict_of(claim):
    verdict = claim.get('verdict')
    return verdict.get('verdict') if isinstance(verdict, dict) else verdict


def consensus(answer_text, claims, second_text, prompt, name=''):
    """The answer as the gate publishes it, once its claims are checked and the second opinion is in: (answer text,
    [what changed], [why a person must settle it]). An empty third list: it can be published as it is now."""
    import claim_check
    answer = json.loads(answer_text)
    rubric = answer.setdefault('rubric', {})
    primary = gated(answer_text, prompt, name)
    try:
        second = gated(with_code_rules(second_text, prompt, name), prompt, name) if second_text else {}
    except (TypeError, ValueError):
        second = {}
    found = findings(answer_text, prompt, name)
    hold = [f'grave: {item}' for item in found['gravest']]
    if not second:
        hold.append('no readable second opinion')
    by_key = {}
    for claim in claims or []:
        if claim.get('kind') == 'answer':
            by_key[(claim.get('score'), claim.get('key'))] = claim
    questions = current()
    changes, drops = [], []
    for (score, key), levels in NEGATIVE.items():
        level = (primary.get(score) or {}).get(key)
        if key not in questions or level not in levels or (key == 'legal_pattern' and level == 'isolated'):
            continue
        claim = by_key.get((score, key))
        # A level that takes no citation (how many matters) has no claim to check: the second model's level decides.
        word = verdict_of(claim) if claim else 'unchecked' if cited_level(questions[key], level) else 'uncited'
        theirs = (second.get(score) or {}).get(key)
        agrees = theirs in levels
        # A finding not checked because the answer hides the employer for another reason (live_site, 2026-10-06) counts as one
        # its check doesn't uphold: kept when both models give it, else nothing found.
        if word == 'wrong_entity' or ((word in FAILED - {'unchecked'} or word == 'skipped') and second and not agrees):
            # Someone else's matter, or a finding only this model made that its check doesn't uphold: nothing found.
            drops.append({'kind': 'answer', 'score': score, 'key': key, 'claim': f'{key}: {level}'})
            changes.append(f'{score}.{key}: {level} -> nothing found (the check: {word}' + ('' if word == 'wrong_entity' else f'; the second model: {theirs}') + ')')
            continue
        if not agrees and second:
            # Only this model found it: a person settles a finding its check upholds (or couldn't check).
            hold.append(f'{score}.{key}: {level} ' + ('upheld by the check, but' if word not in FAILED else f'(the check: {word});')
                        + f' the second model found nothing ({theirs})')
            continue
        # Both models found it: the less serious of their two levels.
        target = theirs if agrees and levels.index(theirs) < levels.index(level) else level
        # One that hides the employer is published on two models' word only when its check didn't fail it (9.2.10: Ledcor
        # hid on "ties to defence, crypto or gambling" from a ZoomInfo sector list its check found didn't support it).
        if target in HIDES.get((score, key), ()) and word in FAILED - {'unchecked'}:
            hold.append(f'{score}.{key}: {target} would hide the employer, but its check found it {word} (both models gave it)')
        if target != level:
            part = rubric.setdefault(score, {})
            part[key] = target
            if isinstance((second.get(score) or {}).get(f'{key}_source'), int):
                part[f'{key}_source'] = second[score][f'{key}_source']
            changes.append(f'{score}.{key}: {level} -> {target} (the second model\'s level)')
    second_themes = {t.get('item') for t in (second.get('qualityOfLife') or {}).get('complaint_themes') or [] if isinstance(t, dict)}
    for theme in (primary.get('qualityOfLife') or {}).get('complaint_themes') or []:
        item = theme.get('item') if isinstance(theme, dict) else None
        if item not in SERIOUS_THEMES:
            continue
        claim = by_key.get(('qualityOfLife', f'complaint_themes:{item}'))
        word = verdict_of(claim) if claim else 'unchecked'
        if word in FAILED or (second and item not in second_themes):
            drops.append({'kind': 'answer', 'score': 'qualityOfLife', 'key': f'complaint_themes:{item}', 'claim': f'complaint_themes: {item}'})
            changes.append(f'complaint theme {item} dropped (' + (f'the check: {word}' if word in FAILED else 'the second model doesn\'t report it') + ')')
    # Every other answer that fails a rule needing no model, or rests on another organisation's record, goes as it does from
    # every standard answer (claim_check.failed; 2026-10-05: 80 such claims stood in 136 gate-published answers: themes one
    # review states, `positive` interviews with no share of positive ones, job freedom from the employer's own pages). A
    # favourable answer the check only finds unsupported or contradicted stays, as a large employer's does.
    dropped = set()
    for claim in claims or []:
        if claim.get('kind') != 'answer':
            continue
        score, key = claim.get('score'), claim.get('key') or ''
        base, _, item = key.partition(':')
        if ((score, base) in NEGATIVE and (primary.get(score) or {}).get(base) in NEGATIVE[(score, base)]) or item in SERIOUS_THEMES:
            continue   # settled above
        word = verdict_of(claim)
        if (score, key) not in dropped and (word == 'wrong_entity' or (claim.get('mode') == 'rule' and claim_check.failed({**claim, 'verdict': {'verdict': word}}))):
            dropped.add((score, key))
            drops.append({'kind': 'answer', 'score': score, 'key': key, 'claim': claim.get('claim'), 'lower_to': claim.get('lower_to')})
            changes.append(f"{score}.{key} dropped (" + ("another organisation's record" if word == 'wrong_entity' else
                                                          f"a rule: {(claim.get('reason') or '')[:70]}") + ')')
    for claim in claims or []:
        if claim.get('kind') != 'summary':
            continue
        word = verdict_of(claim)
        failing = claim_check.failed({**claim, 'verdict': {'verdict': word}})
        if failing or (word == 'partly_supported' and NEGATIVE_WORDS.search(claim.get('claim') or '')):
            drops.append({'kind': 'summary', 'score': claim['score'], 'claim': (claim.get('claim') or '').strip()})
            changes.append(f"summary sentence dropped ({word}): {(claim.get('claim') or '')[:90]}")
    new = claim_check.drop_claims(json.dumps(answer, ensure_ascii=False), drops) if drops else json.dumps(answer, ensure_ascii=False)
    # The research records' floor stands whatever the checks dropped (own_data.research_floor).
    import own_data
    new, floored = own_data.research_floor(new, prompt)
    return new, changes + floored, hold
