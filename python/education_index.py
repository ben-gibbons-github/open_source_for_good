"""Education index (experiments/2026-09-30_education_index.ipynb): how much, and how well, an employer's work educates
people, for employers whose work is education: schools and districts, early years, colleges and universities, training
providers, tutoring, education technology and education charities.

It works like the employer scorecard (scorecard.py): fixed multiple-choice questions, answered by the model from the
research evidence, with claims about the employer's own record cited as evidence numbers (a † answer without a real
number falls back to `unknown`). Unlike the scorecard it is **scored by design**, not fitted: there is no older education
score to fit to. Each answer has a goodness (0-1), the questions have weights, a score is the weighted average of the
answers the evidence settled, pulled toward neutral when few are settled, then taken down for safeguarding failures or
predatory practice.

It's its own call, not part of prompt 8.0: the scorecard's answer schema is already at Gemini's size limit."""
import re

from scorecard import L, SOURCE_SUFFIX, UNKNOWN, q

VERSION = 'e1'
NOT_EDUCATION = 'not_education'

QUESTIONS = [
    q('education_role', 'What kind of education it mainly provides.', [
        L('k12_school_or_district', None, 'a school, school district, academy trust or school network (ages 5 to 18)'),
        L('early_years', None, 'nursery, preschool or early-childhood education'),
        L('higher_education', None, 'a college or university'),
        L('vocational_training', None, 'vocational, apprenticeship or workforce training'),
        L('adult_and_community', None, 'adult, community or continuing education'),
        L('special_education', None, 'education for learners with disabilities or special needs'),
        L('tutoring_or_test_prep', None, 'tutoring, test preparation or supplementary lessons'),
        L('edtech_or_learning_materials', None, 'education technology, online courses or learning materials'),
        L('education_charity_or_support', None, 'an education charity, foundation or support service'),
        L(NOT_EDUCATION, None, 'not mainly an education provider (education is not its main work)'),
    ], kind='category'),
    q('learners_reached', 'How many learners it teaches or serves in a year.', [
        L('over_100k', 1.0, 'more than 100,000', cite=True),
        L('10k_to_100k', 0.8, '10,000 to 100,000', cite=True),
        L('1k_to_10k', 0.6, '1,000 to 10,000', cite=True),
        L('100_to_1k', 0.4, '100 to 1,000', cite=True),
        L('under_100', 0.25, 'fewer than 100', cite=True),
    ]),
    q('access_and_cost', 'What learners pay and who can attend.', [
        L('free_open', 1.0, 'free to learners and open to all who qualify (public schools, free courses)'),
        L('low_cost_or_aided', 0.8, 'low cost, or most learners get substantial aid or scholarships', cite=True),
        L('moderate', 0.5, 'moderate fees with some aid'),
        L('expensive_or_exclusive', 0.2, 'high fees or highly selective, with little aid', cite=True),
    ]),
    q('underserved_learners', 'How much its work reaches disadvantaged or underserved learners (low income, disabled, rural, '
      'first-generation, refugees, adults without qualifications).', [
        L('primarily', 1.0, 'mainly serves them', cite=True),
        L('substantially', 0.75, 'a large share of its learners', cite=True),
        L('some', 0.5, 'some'),
        L('few', 0.25, 'few: mostly advantaged learners', cite=True),
    ]),
    q('quality_rating', "Its latest external quality rating or accreditation (an inspectorate such as Ofsted, a state or "
      "national rating, an accreditor).", [
        L('outstanding', 1.0, 'the top rating, or accreditation with distinction', cite=True),
        L('good', 0.75, 'good, or fully accredited in good standing', cite=True),
        L('mixed', 0.45, 'requires improvement, mixed ratings, or accreditation with conditions', cite=True),
        L('poor', 0.1, 'inadequate or failing, special measures, or accreditation on probation or withdrawn', cite=True),
    ]),
    q('learning_outcomes', 'Published results for its learners (test results, graduation, completion, qualifications, job '
      'placement or earnings) against comparable providers.', [
        L('well_above', 1.0, 'well above comparable providers', cite=True),
        L('above', 0.75, 'above', cite=True),
        L('typical', 0.5, 'about typical', cite=True),
        L('below', 0.25, 'below', cite=True),
        L('well_below', 0.0, 'well below', cite=True),
    ]),
    q('learner_value', 'Whether learners get value for what they pay or borrow (cost and debt against completion and '
      'earnings). Mainly for providers that charge.', [
        L('free_to_learners', None, 'free to learners: not applicable'),
        L('strong', 1.0, 'strong value: affordable, with good completion or earnings', cite=True),
        L('fair', 0.6, 'fair value'),
        L('poor', 0.2, 'poor value: high cost or debt for weak completion or earnings', cite=True),
        L('predatory', 0.0, 'predatory: misleading recruitment, high debt with low completion, or enforcement for deceptive '
          'practices', cite=True),
    ]),
    q('education_first', 'Whether teaching learners is the point of the organisation.', [
        L('core_mission', 1.0, 'education is the mission (public schools, education nonprofits)'),
        L('balanced', 0.7, 'a real education mission alongside profit'),
        L('commercial', 0.45, 'an ordinary education business'),
        L('profit_first', 0.1, "profit at learners' expense", cite=True),
    ], unknown=False, fallback='commercial'),
    q('safeguarding', 'Its record on learner safety and wellbeing (abuse, neglect, restraint, bullying, safety failures).', [
        L('none_found', None, 'nothing in the evidence'),
        L('minor_or_resolved', None, 'minor or resolved concerns', cite=True),
        L('serious', None, 'serious or repeated failures, investigations or findings', cite=True),
    ], unknown=False),
]

# How much each settled answer counts (education_role, learner_value when free, and safeguarding carry no goodness:
# the role says whether the index applies, safeguarding only takes points away).
WEIGHTS = {'learners_reached': 0.10, 'access_and_cost': 0.15, 'underserved_learners': 0.15, 'quality_rating': 0.20,
           'learning_outcomes': 0.20, 'learner_value': 0.10, 'education_first': 0.10}
NEUTRAL = 50
TRUST_AT = 0.5          # a score is fully trusted once half its weight is settled by the evidence
LIMITED_BELOW = 0.3     # and labelled limited information under this
PENALTIES = [  # (question, answer, share of the score taken, label)
    ('safeguarding', 'serious', 0.40, 'serious safeguarding findings'),
    ('safeguarding', 'minor_or_resolved', 0.08, 'safeguarding concerns'),
    ('learner_value', 'predatory', 0.50, 'predatory practices'),
    ('quality_rating', 'poor', 0.15, 'failing quality rating'),
]
SUMMARY_WORDS = (80, 120)


def levels(question):
    return [name for name, _, _, _ in question['levels']] + ([UNKNOWN] if question['unknown'] else [])


def schema():
    """The answer's shape (JSON mode): identified, the education answers (cited ones with a _source), a short summary."""
    props, order = {}, []
    for question in QUESTIONS:
        props[question['key']] = {'type': 'STRING', 'enum': levels(question)}
        order.append(question['key'])
        if any(cite for _, _, _, cite in question['levels']):
            props[question['key'] + SOURCE_SUFFIX] = {'type': 'INTEGER', 'nullable': True}
            order.append(question['key'] + SOURCE_SUFFIX)
    return {
        'type': 'OBJECT',
        'properties': {'identified': {'type': 'BOOLEAN'},
                       'education': {'type': 'OBJECT', 'properties': props, 'required': order, 'propertyOrdering': order},
                       'education_summary': {'type': 'STRING'}},
        'required': ['identified', 'education', 'education_summary'],
        'propertyOrdering': ['identified', 'education', 'education_summary'],
    }


def prompt(company, location, title, evidence):
    lines = [
        f'Evaluate the educational value of the work of "{company}" ({location or "location unknown"})'
        + (f', an employer hiring for roles such as "{title}"' if title else '') + ': how much, and how well, it educates people.',
        'Use only the research evidence below (numbered) and well-established facts. Describe what sources report ("according to '
        'its latest inspection report [n]"); never state allegations as fact.',
        '',
        '## Questions (`education`)',
        "Answer every question with the level that fits best. Answer `unknown` when the evidence doesn't settle a question: don't "
        "infer from the kind of organisation or general impressions. Levels marked † are claims about this employer's own record: "
        f'give the number [n] of the evidence item that supports it in the question\'s `{SOURCE_SUFFIX}` field; a † answer without '
        'a real evidence number is not counted. Unmarked levels take a null source.',
        f'If education is not its main work, answer `education_role` = `{NOT_EDUCATION}` and `unknown` (or the first fitting level) for the rest.',
    ]
    for question in QUESTIONS:
        described = '; '.join(f'`{name}`' + ('†' if cite else '') + (f' = {text}' if text else '') for name, _, text, cite in question['levels'])
        lines.append(f"- `{question['key']}`: {question['ask']} {described}" + ('; `unknown`' if question['unknown'] else '') + '.')
    lines += [
        '',
        f'Then write `education_summary`: {SUMMARY_WORDS[0]} to {SUMMARY_WORDS[1]} words on how much and how well it educates '
        'people (who it serves, quality ratings, outcomes, cost and access, any safeguarding findings), citing evidence as [n]. '
        'Where the evidence is thin, say so.',
        'Set `identified` to false if you can\'t tell which organisation this is; then write "Employer could not be identified." as '
        'the summary.',
        '',
        '## Research evidence',
        evidence.strip(),
    ]
    return '\n'.join(lines) + '\n'


def gate(answers, evidence_count):
    """Uncited † answers become their question's fallback. Returns (answers, how many were dropped)."""
    valid = lambda source: isinstance(source, int) and 1 <= source <= evidence_count
    out, dropped = dict(answers or {}), 0
    for question in QUESTIONS:
        answer = out.get(question['key'])
        cite = {name: c for name, _, _, c in question['levels']}.get(answer, False)
        if cite and not valid(out.get(question['key'] + SOURCE_SUFFIX)):
            out[question['key']] = question['fallback']
            dropped += 1
    return out, dropped


def score(answers):
    """{'applies', 'score', 'limited', 'known', 'penalties'}: None score when the employer isn't an education provider."""
    role = (answers or {}).get('education_role')
    if role in (None, UNKNOWN, NOT_EDUCATION):
        return {'applies': False, 'score': None, 'limited': False, 'known': 0.0, 'penalties': []}
    total = sum(WEIGHTS.values())
    settled, value = 0.0, 0.0
    for question in QUESTIONS:
        weight = WEIGHTS.get(question['key'])
        goodness = {name: g for name, g, _, _ in question['levels']}.get(answers.get(question['key']))
        if weight and goodness is not None:
            settled += weight
            value += weight * goodness
    known = settled / total
    raw = 100 * value / settled if settled else NEUTRAL
    result = NEUTRAL + (raw - NEUTRAL) * min(1.0, known / TRUST_AT)
    hits, keep = [], 1.0
    for key, answer, take, label in PENALTIES:
        if answers.get(key) == answer:
            keep *= 1 - take
            hits.append(label)
    return {'applies': True, 'score': result * keep, 'limited': known < LIMITED_BELOW, 'known': known, 'penalties': hits}


def clean_citations(text, evidence_count):
    """Citation markers pointing at no evidence item removed (as the scorecard does)."""
    def keep(match):
        numbers = [n for n in (int(x) for x in re.split(r'\s*,\s*', match.group(1))) if 1 <= n <= evidence_count]
        return f"[{', '.join(map(str, numbers))}]" if numbers else ''
    return re.sub(r'\s*\[\s*\]', '', re.sub(r'\[(\d+(?:\s*,\s*\d+)*)\]', keep, text or '')).replace(' .', '.')
