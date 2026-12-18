"""Finds the intense claims the site publishes about employers and checks them against their cited evidence.

    python3 python/claim_check.py                          # scan every scored employer (free): report the intense claims
    python3 python/claim_check.py --employers kyndryl,philips --verify   # and have the model check each against its sources
    python3 python/claim_check.py --verify --max-cost 2    # every employer, refusing to spend more than $2 on checks

Intense claims are (1) scorecard answers at levels that accuse or alarm (INTENSE_ANSWERS: a serious legal matter, a
criminal conviction, signs of a scam, harassment, a high social or environmental cost...) and (2) summary sentences
with intense words (INTENSE_TERMS: lawsuits, fraud, crime, deaths, harassment...). Each gets free checks: does it cite
evidence, is the cited text on file, is the source older than the question's window. With --verify, Gemini (temperature
0) reads only the cited evidence and says whether it supports the claim about this employer, quoting the words that do;
verdicts are cached (claim_checks/verdicts.jsonl), so a run pays only for claims it hasn't checked before.

Reads the server's database (read-only): each employer's published scorecard and summaries, and the prompt its answer
came from (the evidence the model saw). Writes claim_checks/<date-time>.md (flagged claims first) and .jsonl.
To extend: add levels to INTENSE_ANSWERS, words to INTENSE_TERMS, or tighten VERIFY_PROMPT (its version is part of the
cache key, so a changed prompt checks everything again).
"""
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
import argparse
import datetime
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import employer_ai as ea  # noqa: E402
import export_scorecard  # noqa: E402
import evidence_meta  # noqa: E402
import scorecard  # noqa: E402

SERVER = HERE.parent / 'server'
DB = SERVER / 'cache' / 'scraped_jobs.sqlite'
OUT = HERE / 'claim_checks'
SC = scorecard.version(export_scorecard.SCORECARD_VERSION)
MODEL = 'gemini-3.5-flash-lite'

# ── What counts as intense ───────────────────────────────────────────────────────────────────────
# Scorecard answers: {question: {level: severity}}. 'high': an accusation of wrongdoing or danger; 'medium': a notable
# negative finding.
INTENSE_ANSWERS = {
    'legal_severity': {'serious': 'high', 'severe': 'high', 'moderate': 'medium'},
    'legal_status': {'criminal_conviction': 'high', 'ruled_against_or_penalised': 'medium'},
    'legal_pattern': {'recurring': 'high'},
    'worker_protection': {'serious': 'high', 'notable': 'medium'},
    'regulatory_enforcement': {'severe': 'high', 'significant': 'medium'},
    'public_controversies': {'major': 'high'},
    'data_breaches': {'major': 'medium'},
    'posting_legitimacy': {'likely_scam': 'high', 'likely_ghost_or_stale': 'medium'},
    'identity': {'doubtful': 'high'},
    'hiring_model': {'mlm_or_pay_to_work': 'high', 'some_red_flags': 'medium'},
    'leadership': {'serious_concerns': 'high'},
    'product_service_health': {'serious_problems': 'high'},
    'financial_health': {'closing': 'high', 'distressed': 'high'},
    'culture': {'harassment_or_discrimination': 'high', 'toxic': 'medium'},
    'management': {'abusive': 'high'},
    'compensation': {'exploitative': 'high'},
    'physical_safety': {'serious_concerns': 'high'},
    'harm': {'severe': 'high', 'significant': 'high'},
    'harm_to_people_served': {'systemic': 'high', 'serious': 'high', 'isolated': 'medium'},
    'impact_area': {'harmful_industry': 'high', 'harmful_ties': 'high'},
    'impact_washing': {'deceptive': 'high', 'significant': 'medium'},
    'mission_first': {'exploitative': 'high', 'profit_heavy': 'medium'},
    # Scorecard v11: the environment's findings and a harmful business.
    'environment': {'severe': 'high', 'major': 'high', 'significant': 'high', 'minor': 'medium'},
    'harmful_business': {'core': 'high', 'ties': 'high'},
}
# List items that accuse: {list: {item: severity}}.
INTENSE_ITEMS = {'complaint_themes': {'harassment_or_discrimination': 'high', 'retaliation': 'high', 'unsafe_conditions': 'high'}}
# Summary words, by category: (severity, pattern). A sentence matching any is checked.
INTENSE_TERMS = {
    'crime': ('high', r'\b(criminal|crimes?|convict(ed|ion)|indict(ed|ment)|guilty|felony|fraud\w*|embezzl\w+|brib\w+|money laundering|manslaughter|charged with)\b'),
    'abuse': ('high', r'\b(harass\w+|discriminat\w+|abus(e|ed|ive)|assault\w*|retaliat\w+|bully\w*|exploit\w+)\b'),
    'deception': ('high', r'\b(scams?|deceptive|deceiv\w+|misleading|false advertising|greenwash\w*|impact[- ]washing|ponzi|pyramid scheme)\b'),
    'safety': ('high', r'\b(deaths?|fatal\w*|killed|died|serious injur\w+)\b'),
    'legal': ('medium', r'\b(lawsuits?|sued|suing|class[- ]action|settle(d|ment)s?|litigation|verdict|judgment|court ruling)\b'),
    'regulatory': ('medium', r'\b(fined|fines?|penalt(y|ies)|violations?|osha|eeoc|nlrb|consent order|enforcement action|investigat\w+|probe|subpoena\w*|sanction\w*)\b'),
    'financial': ('medium', r'\b(bankrupt\w*|insolven\w+|default(ed)?|recalls?)\b'),
}
# A summary word preceded within a few words by one of these is a denial, not a claim ("no indications of greenwashing",
# "free from reported bullying").
NEGATIONS = r'\b(no|not|never|without|none|nor|free (from|of)|absence of|lack of|zero|neither)\b'
NEGATION_WINDOW = 6  # words before the intense word
# ...or followed within a few words by one of these ("impact-washing indicators were not found").
NEGATIONS_AFTER = r'\b(not (found|identified|reported|observed|evident)|were not|was not|is not|are not|absent|none)\b'
NEGATION_AFTER_WINDOW = 5
# ...or by a negation earlier in the same clause (2026-10-02): an absence statement often lists several things after one
# "no" ("shows no record of major legal penalties, fraud convictions, or significant enforcement actions"), past the word
# window, and half of 100 answers were sent back over such sentences. A contrast starts a new clause, so "Aside from this
# major litigation, records do not indicate enforcement" still checks the litigation.
CLAUSE_BREAKS = re.compile(r'[;:—]|\b(but|however|although|though|except|aside from|apart from|beyond|other than|besides|while|whereas|yet)\b', re.I)
NOT_NEGATIONS = re.compile(r'\b(not only|not just|no shortage of|no stranger to|nothing short of|no doubt)\b', re.I)
VERIFY_PROMPT_VERSION = 2  # 2 (2026-10-02): a franchisee's or independent operator's matter is another organisation's
VERIFY_PROMPT = """You check what a website says about an employer against the evidence it cites.

Employer: {employer}
What the website says: "{claim}"

The cited evidence (the only text you may use):
{evidence}

Does this evidence support what the website says, about this employer? Answer:
- "supported": the evidence says this about this employer.
- "partly_supported": the evidence supports part of it, or something weaker (an allegation stated as fact, a smaller
  matter, an older one, a different time or place).
- "not_supported": the evidence doesn't say this.
- "wrong_entity": the evidence is about a different organisation or person (a similar name, a former owner, a
  different branch, or a franchisee, dealer or independently owned location rather than the brand itself).
Judge only from the evidence text above, not from what you know. Quote the words that support it (empty if none)."""
VERIFY_SCHEMA = {'type': 'OBJECT', 'properties': {
    'verdict': {'type': 'STRING', 'enum': ['supported', 'partly_supported', 'not_supported', 'wrong_entity']},
    'reason': {'type': 'STRING'}, 'quote': {'type': 'STRING'}},
    'required': ['verdict', 'reason', 'quote'], 'propertyOrdering': ['verdict', 'reason', 'quote']}
# Large employers' every cited claim (thorough): the same check, with a fifth verdict, so an ordinary answer ("none found",
# "normal") fails only when the evidence contradicts it, and a favourable one only when it's contradicted (unconfirmed ones go
# to the person's review: python/ai_batch.py review).
THOROUGH_PROMPT_VERSION = 2  # 2: the question's date window in the claim, and today's date
THOROUGH_VERIFY_PROMPT = VERIFY_PROMPT.replace(
    'Does this evidence support what the website says, about this employer? Answer:',
    'Today is ' + datetime.date.today().isoformat() + '. A claim limited to a period ("in the 5 years before ...") is only about that '
    'period: a matter dated before it neither supports nor contradicts it.\n\nDoes this evidence support what the website says, about '
    'this employer? Answer:').replace(
    '- "wrong_entity": the evidence is about a different organisation or person',
    '- "contradicted": the evidence says something incompatible with it (a breach when the website says none was found, poor\n'
    '  benefits when it says generous).\n- "wrong_entity": the evidence is about a different organisation or person')
THOROUGH_SCHEMA = {**VERIFY_SCHEMA, 'properties': {**VERIFY_SCHEMA['properties'], 'verdict': {
    'type': 'STRING', 'enum': ['supported', 'partly_supported', 'not_supported', 'contradicted', 'wrong_entity']}}}
assert THOROUGH_VERIFY_PROMPT != VERIFY_PROMPT
PRICE_PER_CHECK = 0.0015  # about 2,500 prompt and 250 output tokens at Flash-Lite's live price

EVIDENCE_LINE = re.compile(r'^\[(\d+)\]\s+(\S+?)(?:,\s*(\d{4}-\d{2}-\d{2}))?:\s*(.*?)(?:\s+<(https?://[^>\s]+)>)?$')
CITATION = re.compile(r'\[(\d+(?:\s*,\s*\d+)*)\]')
SUMMARY_FIELDS = {'audit': 'ai_summary', 'impact': 'ai_impact_summary', 'qualityOfLife': 'employee_qol_summary'}


# ── Reading what the site publishes ──────────────────────────────────────────────────────────────
def evidence_items(prompt):
    """{n: {'domain', 'date', 'text', 'url', 'section'}}: the numbered evidence in a prompt."""
    start = prompt.find('## Research evidence')
    items, section = {}, ''
    for line in prompt[start:].split('\n') if start >= 0 else []:
        heading = re.match(r'^###\s+(.*)', line)
        if heading:
            section = heading.group(1).strip()
            continue
        match = EVIDENCE_LINE.match(line)
        if match:
            n, domain, date, text, url = match.groups()
            items[int(n)] = {'domain': domain, 'date': date or '', 'text': text, 'url': url or '', 'section': section,
                             'review_kind': evidence_meta.review_kind(domain, url or '', text.split(' — ')[0])}
    return items


def employers(db, keys=None):
    """Each scored employer: name, published scorecard answers, summaries, and the prompt its answer came from."""
    rows = db.execute("SELECT employer_key, name, scorecard_json, ai_summary, ai_impact_summary, employee_qol_summary "
                      "FROM scraped_employer_cache WHERE scorecard_json != ''").fetchall()
    for key, name, scorecard_json, *summaries in rows:
        if keys and key not in keys:
            continue
        prompt = db.execute("SELECT prompt FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND answer IS NOT NULL "
                            "ORDER BY answered_at_ms DESC LIMIT 1", (key,)).fetchone()
        yield {'key': key, 'name': name, 'answers': json.loads(scorecard_json).get('answers') or {},
               'summaries': dict(zip(SUMMARY_FIELDS, summaries)), 'evidence': evidence_items(prompt[0]) if prompt else {}}


def claim_labels():
    """Each answer in the prompt's own words, for phrasing claims: what the model asserted ("Legal severity: serious
    (major enforcement, class actions...)"). Never the UI's display labels: those name what a level guarantees in
    positive words ("No major legal matters found"), so checking them against the evidence would test the wrong claim,
    and dropping them would drop the finding (2026-10-01)."""
    humanize = lambda key: key.replace('_', ' ').capitalize()
    questions = {q['key']: {'label': humanize(q['key']), 'names': {name: name.replace('_', ' ') for name, *_ in q['levels']},
                            'levels': {name: description or name.replace('_', ' ') for name, _, description, _ in q['levels']}}
                 for items in SC.RUBRIC.values() for q in items}
    lists = {key: {'label': humanize(key)} for entries in SC.LISTS.values() for key, *_ in entries}
    # Scorecard v11's questions v10 hasn't (scorecard_v11.py): the medals, the environment, a harmful business and Governance,
    # each level by what it takes.
    import scorecard_v11
    v11 = {q['key']: {'label': q['label'], 'names': {l['name']: l['name'].replace('_', ' ') for l in q['levels']},
                      'levels': {l['name']: l['takes'] for l in q['levels']}} for q in scorecard_v11.medal_questions()}
    key, levels = scorecard_v11.HARMFUL_BUSINESS
    v11[key] = {'label': 'Harmful business', 'names': {name: name for name, _ in levels}, 'levels': dict(levels)}
    key, label, _, levels = scorecard_v11.GOVERNANCE
    v11[key] = {'label': label, 'names': {name: name for name, *_ in levels}, 'levels': {name: text for name, _, _, text in levels}}
    for key, words in v11.items():
        if key not in questions:
            questions[key] = words
        else:   # a level v10's question hasn't (Safety's harm-reduction levels)
            questions[key] = {**words, 'names': {**words['names'], **questions[key]['names']}, 'levels': {**words['levels'], **questions[key]['levels']}}
    return {'questions': questions, 'lists': lists}


def claims_for(employer, labels, thorough=False):
    """The employer's intense claims: answers at intense levels and summary sentences with intense words. thorough (large
    employers, 2026-10-02): every answer that cites a source and every summary sentence that cites one, favourable or not."""
    answers, out = employer['answers'], []
    questions = {q['key'] for items in SC.RUBRIC.values() for q in items}
    fallbacks = {q['key']: q.get('fallback') for items in SC.RUBRIC.values() for q in items}
    levels_of = {q['key']: {level[0] for level in q['levels']} for items in SC.RUBRIC.values() for q in items}
    if thorough:
        out += medal_claims(answers)
    for score in ('audit', 'qualityOfLife', 'impact'):
        part = answers.get(score) or {}
        if thorough:
            for key in sorted(questions):
                value, source = part.get(key), part.get(f'{key}_source')
                if key in INTENSE_ANSWERS and value in INTENSE_ANSWERS[key] or not isinstance(source, int) or value in (None, 'unknown'):
                    continue
                if value not in levels_of.get(key, ()):   # a v11 level of a v10 question: medal_claims has it
                    continue
                words = labels['questions'].get(key, {})
                # An ordinary answer (the question's reference or fallback level, often an absence: "none found") isn't
                # a claim the evidence can state; it fails only when the evidence contradicts it (Capital One's "no data
                # breaches" citing its $80M breach fine). Any other level asserts something better or worse than usual.
                ordinary = value in (SC.REFERENCE.get(key), fallbacks.get(key))
                window = SC.DATE_WINDOWS.get(key)
                # The question's window is part of the claim: a 2019 breach doesn't contradict "no data breaches in the last 5 years".
                within = f' in the {window} years before {datetime.date.today().isoformat()}' if window else ''
                out.append({'kind': 'answer', 'score': score, 'key': key, 'severity': 'low', 'mode': 'ordinary' if ordinary else 'assertive',
                            'claim': f"{words.get('label', key)}{within}: {words.get('names', {}).get(value, value)} ({words.get('levels', {}).get(value, value)})",
                            'cited': [source], 'window': window})
        for key, levels in INTENSE_ANSWERS.items():
            value = part.get(key)
            if value in levels:
                words = labels['questions'].get(key, {})
                source_key = 'legal_severity' if key in ('legal_status', 'legal_pattern') else key
                source = part.get(f'{source_key}_source')
                out.append({'kind': 'answer', 'score': score, 'key': key, 'severity': levels[value],
                            'claim': f"{words.get('label', key)}: {words.get('names', {}).get(value, value)} ({words.get('levels', {}).get(value, value)})",
                            'cited': [source] if isinstance(source, int) else [], 'window': SC.DATE_WINDOWS.get(source_key)})
        for key, items in INTENSE_ITEMS.items():
            for entry in part.get(key) or []:
                if entry.get('item') in items:
                    out.append({'kind': 'answer', 'score': score, 'key': f"{key}:{entry['item']}", 'severity': items[entry['item']],
                                'claim': f"{labels['lists'].get(key, {}).get('label', key)}: {entry['item'].replace('_', ' ')}",
                                'cited': [entry['source']] if isinstance(entry.get('source'), int) else [], 'window': None})
    for score, text in employer['summaries'].items():
        out += summary_claims(score, text, thorough)
    return out


def medal_claim_text(label, medal, takes, fact='', legacy=False):
    """A medal as a claim the checker can judge (9.2.1): the medal named as this website's own, then what its item must show.
    Worded "Reach: Platinum: 100,000 or more people a year ...", the checker looked for the medal's name in the source and
    called 22 of 34 partly supported medals so (experiments/2026-10-07_medal_claim_checks and _medal_claim_wording: upheld
    71% -> 83%, the rest now on the threshold itself). legacy: that old wording, under which earlier verdicts are cached
    (claim_quotes.quotes_for)."""
    stated = f' The item states: {fact}.' if fact else ''
    if legacy:
        return f'{label}: {medal}: {takes}{stated}'
    shows = takes.rstrip('.')
    shows = shows[:1].lower() + shows[1:] if shows[1:2].islower() else shows
    return f"{label} {medal} (this website's medal; the evidence needn't name it): the evidence shows {shows}.{stated}"


def medal_claims(answers):
    """Scorecard v11's medals as claims (scorecard_v11.py): each cited medal, that its item shows the medal's threshold, and the
    counted fact the answer says meets it. Nothing found, an uncited answer, and a harm (the negative checks take those) aren't."""
    import scorecard_v11
    out = []
    for question in scorecard_v11.medal_questions():
        part = answers.get(question['owner']) or {}
        value, source = part.get(question['key']), part.get(f"{question['key']}_source")
        level = next((l for l in question['levels'] if l['name'] == value), None)
        if not level or level['name'] == scorecard_v11.NONE_FOUND or level['points'] <= 0 or not isinstance(source, int):
            continue
        fact = str(part.get(f"{question['key']}_fact") or '').strip()
        medal = scorecard_v11.MEDAL_NAMES[level['medal']]
        out.append({'kind': 'answer', 'score': question['owner'], 'key': question['key'], 'severity': 'low', 'mode': 'assertive',
                    'claim': medal_claim_text(question['label'], medal, level['takes'], fact),
                    'legacy_claim': medal_claim_text(question['label'], medal, level['takes'], fact, legacy=True),
                    'cited': [source], 'window': None})
    return out


# A full stop that ends an abbreviation, not a sentence ("Lilya v. Aegis Therapies", "the U.S. Department of Labor"):
# split there, a sentence's citation landed in the next piece and the first was checked, or dropped, alone (2026-10-02).
# Initials ("David E. Constable", "B.G. Staffing") and company suffixes ("Averis Sdn. Bhd.") too: split there, dropping one
# half of a sentence left the other in the summary ("Jones III [11]."; the v7 pilot, 2026-10-03).
ABBREVIATION_END = re.compile(r'\b(?:v|vs|St|Inc|Co|Corp|Ltd|No|Dr|Mr|Mrs|Ms|Jr|Sr|Mt|Ft|e\.g|i\.e|approx|Sdn|Bhd|Pty|Pvt|Plc|Bros|'
                              r'Assn|Dept|Univ|Prof|Hon|Rev|Gen|Col|Capt|Lt|Sgt|Ave|Blvd|Rd|(?:[A-Z]\.)*[A-Z])\.$')


def sentences(text):
    """A summary's sentences, as the checks split them."""
    out = []
    for piece in re.split(r'(?<=[.!?])\s+(?=[A-Z])', text or ''):
        if out and ABBREVIATION_END.search(out[-1]):
            out[-1] += ' ' + piece
        else:
            out.append(piece)
    return [sentence for sentence in out if sentence.strip()]


def summary_claims(score, text, thorough=False):
    """A summary's intense sentences (with thorough, every sentence that cites a source)."""
    out = []
    for sentence in sentences(text):
        hits = [(category, severity) for category, (severity, pattern) in INTENSE_TERMS.items() if asserted(pattern, sentence)]
        cited = sorted({int(n) for group in CITATION.findall(sentence) for n in group.split(',')})
        if hits:
            out.append({'kind': 'summary', 'score': score, 'key': '/'.join(category for category, _ in hits),
                        'severity': 'high' if any(severity == 'high' for _, severity in hits) else 'medium',
                        'claim': sentence.strip(), 'cited': cited, 'window': None})
        elif thorough and cited:
            out.append({'kind': 'summary', 'score': score, 'key': 'cited', 'severity': 'low', 'mode': 'summary', 'claim': sentence.strip(),
                        'cited': cited, 'window': None})
    return out


def negated_in_clause(sentence, start):
    """Whether a negation comes earlier in the clause holding the word at `start` (\"no ... penalties, fraud convictions\")."""
    before = sentence[:start]
    breaks = [m.end() for m in CLAUSE_BREAKS.finditer(before)]
    clause = NOT_NEGATIONS.sub(' ', before[breaks[-1]:] if breaks else before)
    return bool(re.search(NEGATIONS, clause, re.I) or re.search(r'\blacking\b', clause, re.I))


def asserted(pattern, sentence):
    """Whether the sentence uses an intense word as a claim: some use of it isn't negated (just before or after it, or
    earlier in its clause)."""
    for match in re.finditer(pattern, sentence, re.I):
        before = NOT_NEGATIONS.sub(' ', ' '.join(sentence[:match.start()].split()[-NEGATION_WINDOW:]))
        after = ' '.join(sentence[match.end():].split()[:NEGATION_AFTER_WINDOW])
        if not re.search(NEGATIONS, before, re.I) and not re.search(NEGATIONS_AFTER, after, re.I) and not negated_in_clause(sentence, match.start()):
            return True
    return False


def free_checks(claim, evidence, today):
    """Problems visible without a model: no citation, cited text not on file, a source older than the window."""
    flags = []
    if not claim['cited']:
        flags.append('no citation')
    missing = [n for n in claim['cited'] if n not in evidence]
    if missing:
        flags.append(f"cited [{', '.join(map(str, missing))}] not in the evidence")
    if claim['window']:
        for n in claim['cited']:
            date = evidence.get(n, {}).get('date')
            if date and datetime.date.fromisoformat(date) < today - datetime.timedelta(days=365 * claim['window']):
                flags.append(f'[{n}] dated {date}, before the {claim["window"]}-year window')
    return flags


# ── The model's check ────────────────────────────────────────────────────────────────────────────
def cache_key(employer, claim, evidence_text, model=MODEL, thorough=False):
    version = [VERIFY_PROMPT_VERSION] + (['thorough', THOROUGH_PROMPT_VERSION] if thorough else [])
    return hashlib.sha256(json.dumps([*version, model, employer, claim, evidence_text]).encode()).hexdigest()[:24]


# ── The most serious legal matter (2026-10-03, the user's calls) ─────────────────────────────────
# Its check also says whether the employer is the one accused ("Companies should only lose points when they're the ones
# accused of misconduct") and how serious the matter is (scorecard.GRAVITY: "there's no measure of how serious the
# allegations were"). A matter it brought or suffered fails ('not_accused'); the seriousness is stored with the answer
# (with_gravity) and weighs that matter's answers. The scorecard prompt can't ask it: Gemini's schema has no room.
LEGAL_KEY = 'legal_severity'
LEGAL_CHECK_VERSION = 2   # 2 (2026-10-03): technical and harm-to-people worded apart (scorecard.GRAVITY)
# The legal check runs on 3.8 Flash for every employer (2026-10-03): on 21 labelled matters it was right every time under
# both wordings, while Flash-Lite, with wording 2, called OSHA safety citations technical (a quarter of their weight).
LEGAL_MODEL = 'gemini-3.8-flash'
LEGAL_PRICE_PER_CHECK = 0.005
LEGAL_CHECK = """

This claim is about the employer's most serious legal matter. Also answer, from the same evidence:
- "accused": true when the employer is the one accused in it (sued, charged, cited, investigated or penalised); false when
  it brought the case or complaint against someone else, or was the victim. Misconduct by its own officers or staff in
  their jobs counts as the employer's, even if it later sued them.
- "gravity": what the matter accuses the employer of, whatever the kind of case: {levels}."""


def is_legal_claim(claim):
    return bool(SC.GRAVITY) and claim.get('kind') == 'answer' and claim.get('key') == LEGAL_KEY


def legal_schema(schema):
    """A check's response schema with the legal check's two answers."""
    levels = [name for name, _ in SC.GRAVITY['levels']]
    return {**schema, 'properties': {**schema['properties'], 'accused': {'type': 'BOOLEAN'}, 'gravity': {'type': 'STRING', 'enum': levels}},
            'required': schema['required'] + ['accused', 'gravity'], 'propertyOrdering': schema['propertyOrdering'] + ['accused', 'gravity']}


def settle_legal(claim, verdict):
    """A check's verdict as the scorecard reads it: the legal check of a matter the employer isn't accused in fails."""
    if is_legal_claim(claim) and verdict.get('accused') is False and verdict.get('verdict') in ('supported', 'partly_supported'):
        return {**verdict, 'verdict': 'not_accused', 'reason': 'It is not the one accused in this matter: ' + (verdict.get('reason') or '')}
    return verdict


def legal_gravity(claims):
    """The seriousness the legal check gave the most serious legal matter when it upheld it (the employer accused), else None.
    Takes checked claims ({'verdict': {...}}) or a review row's flattened ones ({'verdict': 'supported', 'gravity': ...})."""
    levels = {name for name, _ in SC.GRAVITY['levels']} if SC.GRAVITY else set()
    for claim in claims or []:
        verdict = claim.get('verdict')
        verdict = verdict if isinstance(verdict, dict) else {'verdict': verdict, 'accused': claim.get('accused'), 'gravity': claim.get('gravity')}
        if is_legal_claim(claim) and verdict.get('verdict') in ('supported', 'partly_supported') and verdict.get('accused') is not False \
                and verdict.get('gravity') in levels:
            return verdict['gravity']
    return None


def with_gravity(answer_text, level):
    """The answer with the seriousness of its most serious legal matter stored (scorecard.GRAVITY), or as it was."""
    if not level or not SC.GRAVITY or not answer_text:
        return answer_text
    answer = json.loads(answer_text)
    audit = (answer.get('rubric') or {}).get('audit')
    if not isinstance(audit, dict) or audit.get(SC.GRAVITY['question']) == level:
        return answer_text
    audit[SC.GRAVITY['question']] = level
    return json.dumps(answer, ensure_ascii=False)


def verification_request(employer_name, claim, evidence, model=MODEL):
    """What checking a claim asks the model: (cache key, prompt, response schema). Asked live by verify, or in a Batch API
    job by python/ai_batch.py (large employers' claims). The most serious legal matter's check also asks whether the
    employer is the one accused and how serious the matter is (LEGAL_CHECK)."""
    cited = [n for n in claim['cited'] if n in evidence]
    evidence_text = '\n'.join(f"[{n}] {evidence[n]['domain']}{', ' + evidence[n]['date'] if evidence[n]['date'] else ''}: {evidence[n]['text']}" for n in cited)
    thorough = claim.get('mode') in ('ordinary', 'assertive', 'summary', 'strict')
    prompt = (THOROUGH_VERIFY_PROMPT if thorough else VERIFY_PROMPT).format(employer=employer_name, claim=claim['claim'], evidence=evidence_text)
    schema = THOROUGH_SCHEMA if thorough else VERIFY_SCHEMA
    checked = claim['claim']
    if is_legal_claim(claim):
        prompt += LEGAL_CHECK.format(levels=', '.join(f'"{name}" ({description})' for name, description in SC.GRAVITY['levels']))
        schema, checked = legal_schema(schema), f"{checked} [legal check {LEGAL_CHECK_VERSION}]"
    return cache_key(employer_name, checked, evidence_text, model, thorough), prompt, schema


def load_cache(cache_path=None):
    """The verdicts checked before: {cache key: verdict} (claim_checks/verdicts.jsonl)."""
    cache_path = cache_path or OUT / 'verdicts.jsonl'
    return {row['key']: row for row in map(json.loads, cache_path.read_text().splitlines())} if cache_path.exists() else {}


def remember(cache, cache_path, key, verdict):
    """Adds a verdict to the cache, in memory and on file."""
    cache[key] = verdict
    with cache_path.open('a') as out:
        out.write(json.dumps({'key': key, **verdict}) + '\n')


def verify(client, employer_name, claim, evidence, cache, cache_path, model=MODEL):
    key, prompt, schema = verification_request(employer_name, claim, evidence, model)
    if key in cache:
        return cache[key]
    answer = ea.ask(client, model, prompt, None, False, response_schema=schema, temperature=0)
    verdict = settle_legal(claim, json.loads(answer['text'], strict=False))   # a raw tab or newline inside a string happens
    verdict['cost'] = ea.call_cost({**answer, 'model': model})
    remember(cache, cache_path, key, verdict)
    return verdict


# ── Checking a new answer (the batch notebook) ──────────────────────────────────────────────────
ANSWER_SUMMARIES = {'audit': ('audit', 'summary'), 'impact': ('impact', 'impactSummary'),
                    'qualityOfLife': ('qualityOfLife', 'employeeQualityOfLifeSummary')}
FAILING = ('not_supported', 'wrong_entity', 'not_accused')
# A summary whose every sentence was dropped (2026-10-02: an empty one made the server refuse the whole answer).
EMPTIED_SUMMARIES = {
    'audit': "The research found too little about this employer's organisation that its sources back to summarise.",
    'impact': "The research found too little about this employer's impact that its sources back to summarise.",
    'qualityOfLife': 'The research found too little about working here that its sources back to summarise.',
}
RETRY_MARKER = '## Second attempt: only what the evidence states'
STRICT_PROMPT = RETRY_MARKER + """
An earlier answer for this employer made claims that its cited evidence doesn't support:
{failures}
This time, be strict:
- Give a level that accuses or alarms (a legal matter, government enforcement, misconduct, harm, a scam, abuse, unsafe
  work) only when a cited evidence item states it about this employer, and grade it by what that item reports: an
  investigation announced by a law firm isn't a class action or a penalty, an inquiry isn't enforcement, a product
  recall isn't environmental harm, a similarly named organisation isn't this employer.
- When the evidence doesn't settle a question, answer `unknown` or the level that needs no evidence number.
- In the summaries, state only findings that a cited item states about this employer, each followed by its [n] and
  attributed to its source ("court records show...", "reviewers report...")."""


def answer_claims(employer_name, answer_text, prompt, today=None, thorough=False):
    """The intense claims an answer would publish (with thorough, every cited claim): its scorecard answers after the
    citation gate (as the server applies them) and its summaries, with the free checks. ([claims], evidence)."""
    import evidence_meta
    import pay_level
    answer = json.loads(answer_text)
    evidence = evidence_items(prompt)
    # As the server gates it (scorecard v6: the evidence's rules, and whether it's a staffing agency or job board).
    gated, _ = SC.gate(answer.get('rubric') or {}, max(evidence, default=0), today=today, evidence=evidence_meta.prompt_evidence(prompt, today),
                       context={'agency': pay_level.is_middleman(employer_name)} if employer_name else None)
    summaries = {score: (answer.get(part) or {}).get(field, '') for score, (part, field) in ANSWER_SUMMARIES.items()}
    employer = {'name': employer_name, 'answers': gated, 'summaries': summaries, 'evidence': evidence}
    claims = claims_for(employer, claim_labels(), thorough)
    for claim in claims:
        claim['flags'] = free_checks(claim, evidence, today or datetime.date.today())
    claims = pay_attribution(claims, summaries, evidence)
    return rule_checks(claims, summaries, evidence, gated, own_site(prompt)), evidence


# ── Rules that need no model ────────────────────────────────────────────────────────────────────
# The user's go-ahead (2026-10-03) after reading 122 large employers' answers: three kinds of claim fail without a model call,
# as the pay attribution does. Their verdicts carry 'free': drop_claims and the review treat them as any failed claim.
RULE_FAIL = {'verdict': 'not_supported', 'quote': '', 'cost': 0.0, 'free': True}
# 1. An uncited closing line or judgement ("Overall, the institution presents low organisational risk", "Applicants should
#    expect..."): the summary's last sentence, or one that concludes, advises or interprets, with no citation. A line that
#    only says what the research didn't find, the way the summary rules ask, is fine.
JUDGEMENT_WORDS = re.compile(r"\b(?:overall|in summary|in short|on balance|altogether|taken together|all in all|consequently|therefore|thus|"
                             r"as a result|prospective|applicants?|candidates?|job ?seekers?|should|suggests?|indicat(?:es?|ing)|impl(?:y|ies)|"
                             r"appears?|seems?|likely|typical(?:ly)?|demonstrat(?:es?|ing)|reflects?|warrants?|recommend\w*|advis\w*|"
                             r"consider|expect|anticipate)\b", re.I)
SEARCH_SUBJECT = (r"(?:Web search(?:es)?|(?:Public )?searches|(?:A|The) (?:web )?search(?:es)?|Search results|The research|This research|Research|(?:The |This )?(?:available |research |collected )?evidence)")
_LEAD = r"^(?:(?:Furthermore|Additionally|In addition|Moreover|Also|Finally|Likewise|Similarly),\s+)?"
# 2026-10-05 (8.25.1): up to three words naming where or how we searched before the search noun, as the model also
# words it ("Online search identified no ...", "Media searches ...", "Review platform searches ...", "General news inquiries
# ..."): 8 of the 24 uncited lines the 1,000-employer run's first job dropped. A word naming a source we didn't search
# ("Legal database searches", "Regulatory filing searches") still fails (experiments/2026-10-05_not_found_search_words).
_SEARCH_WORDS = (r"(?:independent|public|further|additional|our|targeted|broader|general|web|online|internet|news|media|"
                 r"review|site|platform|employee|workplace|sentiment|legal|regulatory|records|search)")
_QUALIFIED_SEARCH = (r"(?:" + _SEARCH_WORDS + r"\s+){0,3}"
                     r"(?:search(?:es|ing)?|research(?:ers)?|inquiries|queries)(?:\s+(?:records|results))?")
SEARCH_ABSENCE = re.compile(
    r"^" + SEARCH_SUBJECT + r"\b[^.]*\b(?:found|identified|located|returned|turned up|showed|revealed|surfaced|uncovered|identify|find|show|reveal)"
    r"\s+(?:no|nothing|too little)\b"
    r"|^" + SEARCH_SUBJECT + r"\b[^.]*\b(?:contains|includes|has|provides|offers|lists)\s+no\b"
    r"|^" + SEARCH_SUBJECT + r"\b[^.]*\b(?:did not|didn't)\s+(?:find|identify|locate|turn up|show|reveal)\b"
    r"|^No\b[^.]*\b(?:noted|found|identified|reported|documented|available) in (?:web search|the research|search results|the (?:available |research )?evidence)\b"
    r"|\b(?:is|are|was|were) (?:not|un)\s?(?:currently )?(?:available|found|reported) in (?:web search|the research|search results|the (?:available |research )?evidence)\b"
    # 2026-10-04 (agent cycle c19, adopted in the owner's /goal session): the same line after a connective ("Furthermore,
    # web research found no ...") or with a qualified search subject ("Independent research identified no ...", "Public
    # search records revealed no ...", "Public records search found no ..."). On the development set it keeps 24 such lines
    # and drops nothing new; world-subject denials ("Public records show no ...") still fail.
    r"|" + _LEAD + r"(?:" + _QUALIFIED_SEARCH + r")\b[^.]*?\b(?:found|identified|located|returned|turned up|showed|revealed|surfaced|uncovered|yielded|identifies|finds|reveals)"
    r"\s+(?:no|nothing|too little)\b"
    r"|" + _LEAD + SEARCH_SUBJECT + r"\b[^.]*\b(?:found|identified|located|returned|turned up|showed|revealed|surfaced|uncovered)\s+(?:no|nothing|too little)\b", re.I)
# 2. A cited sentence that says something doesn't exist: a source can show what happened, not that nothing did
#    ("Public legal disclosures show no major regulatory enforcement actions [37]", where [37] is a trademark case).
CITED_DENIAL = re.compile(
    r"\b(?:no|without)\s+(?:\w+\s+){0,2}?(?:evidence|records?|reports?|indications?|mentions?|signs?|documentation)\s+(?:of|that|suggest\w*)\b"
    r"|\b(?:do|does|did)\s+not\s+(?:document|identify|show|indicate|mention|reflect|record|reveal|report|list)\b"
    r"|\b(?:records?|filings?|reporting|reports|disclosures?|sources?|searches|research|coverage|documentation)\s+"
    r"(?:shows?|reflects?|indicates?|confirms?|reveals?|lists?|contains?)\s+no\b"
    r"|^(?:no|none)\b[^.]*\b(?:were|was|have been|has been|are|is)\s+(?:identified|found|documented|reported|noted|recorded)\b"
    # 2026-10-03, from 120 hand-labelled sentences the summary check kept: "public records ... remain virtually nonexistent",
    # "remain unverified due to the absence of public employee review metrics".
    r"|\bremain(?:s|ed)?\s+(?:virtually\s+|largely\s+|entirely\s+|mostly\s+)?(?:nonexistent|non-existent|unverified|unavailable|absent|undocumented)\b"
    r"|\b(?:due to|given|because of)\s+(?:the\s+)?(?:absence|lack)\s+of\b", re.I)
# 5. A denial of a qualified grave accusation nothing raised (8.40.0, the owner's legal audit of 2026-10-06): "no systemic
#    fraudulent practices or severe criminal convictions tied directly to the parent enterprise" (NESCO), "no evidence of
#    unresolved criminal convictions against current corporate leadership" (US Foods), "no major open criminal convictions"
#    (Docker). The qualifier suggests a lesser one exists, which no source says: 102 sentences in 100 published answers.
#    Review sentiment ("no widespread reports of abusive management") isn't among the accusations: reviews do say such things.
GRAVE_ACCUSATION = r"(?:fraud\w*|criminal\w*|convictions?|money[- ]laundering|brib\w*|embezzl\w*|corrupt\w*|scams?|wrongdoing|misconduct)"
DENIAL_QUALIFIER = (r"(?:major|severe|systemic|systematic|significant|widespread|ongoing|active|open|serious|direct(?:ly)?|egregious|"
                    r"large[- ]scale|substantial|material|pervasive|recent|current|unresolved|notable|high[- ]profile|formal|documented|"
                    r"verified|confirmed|proven|specifically)")
QUALIFIED_DENIAL = re.compile(r"\b(?:no|without|not|neither|nor|absence of|free of|lacks?|devoid of)\b[^.;]{0,60}?\b" + DENIAL_QUALIFIER +
                              r"\b[^.;]{0,50}?\b" + GRAVE_ACCUSATION + r"\b", re.I)
# A sentence that also states a finding keeps it ("settled fraud charges in 2019, though no major criminal convictions
# resulted"): the summary's finding matters more than the qualifier.
QUALIFIED_DENIAL_REASON = ("it denies a qualified grave accusation nothing in the evidence raised ('no major fraud', 'no unresolved "
                           "convictions'), which suggests a lesser one exists")
AFFIRMED_FINDING = re.compile(r"\b(?:settled|paid|pays|fined|pleaded|(?:was|were|been)\s+charged|charged\s+with|convicted|sued|"
                              r"agreed to pay|penali[sz]ed|indicted|found guilty)\b", re.I)
# 6. A medal that needs an outside rating, cited to the employer's own words about one (scoringGuide.md 10.21, 2026-10-08:
#    Tufts Medicine's, Vitruvian Health's and VCU Health's Leapfrog grades and Shriners' U.S. News ranking were on their own
#    news pages only): falls to the level its own page can show, a medal or nothing found. An externally assured report on its
#    site is the assurer's check (Kyndryl), and a government page is never its own.
OWN_RATING_LEVELS = {('impact', 'essential_needs'): ({'gold', 'platinum', 'titanium'}, 'bronze'),
                     ('impact', 'impact_measurement'): ({'gold'}, 'bronze'),
                     ('impact', 'accessibility'): ({'gold', 'titanium'}, 'none_found'),
                     ('impact', 'harm_to_people_served'): ({'leads_harm_reduction'}, 'none_found')}
ASSURED = re.compile(r'\bassur(?:ed|ance)\b|\bverified by\b|\bindependently verified\b', re.I)
OWN_RATING_REASON = ("it cites the employer's own words about an outside rating or ranking (its site, annual report or press release); "
                     "the level needs the rater's own list, the regulator's data or a news report")
# 7. (9.4.1, experiments/2026-10-08_rules_for_hand_fixes.ipynb: the fixes made most often by hand that no check flagged.)
#    The questions whose outside-source levels a press release can't set either: a reputation it announces is its own word
#    (scorecard.INDEPENDENT_ONLY; a certification it states stays a fact it can state, so the other questions keep wires).
WIRE_IS_OWN = {'product_service_health'}
#    Glassdoor's interview label: no share and no praise.
MOSTLY_POSITIVE_LABEL = re.compile(r'\bmostly positive interview experience\b', re.I)
#    A Violation Tracker page with no record row (a year and an agency) and no kind of offence with its amount: a total only.
VIOLATION_TRACKER = re.compile(r'(?:^|\.)violationtracker(?:uk)?\.goodjobsfirst\.org$', re.I)
VIOLATION_TRACKER_ROW = re.compile(r'\|\s*(?:19|20)\d{2}\s*\|\s*[A-Za-z]|(?:violation|offen[cs]es?)\s*\|\s*[£$€]', re.I)
VIOLATION_TRACKER_TOTAL_REASON = ("it cites a Violation Tracker page that shows only a penalty total: no record's kind, year or agency, and "
                                  "private suits count in the total, so it names no matter")


def violation_tracker_total(item):
    """Whether an evidence item is a Violation Tracker page showing only a total (the guide's Main Line Health line)."""
    host = (item.get('domain') or '').lower().removeprefix('www.')
    return bool(VIOLATION_TRACKER.search(host)) and not VIOLATION_TRACKER_ROW.search(item.get('text') or '')
# 4. Strong finances cited to items stating no profit, cash or credit rating (scorecard v6's `strong`; the user's call,
#    2026-10-03): "a strong overall financial position" from revenue and headcount alone.
STRONG_FINANCES = re.compile(r"\bstrong\s+(?:overall\s+)?(?:financial|commercial|fiscal|balance sheet)\b|\bfinancially\s+strong\b|\bfinancial\s+(?:position|health|footing|standing)\s+(?:is|remains|appears)\s+strong\b", re.I)
SHOWS_STRENGTH = re.compile(r"\b(?:profit\w*|net income|earnings|surplus|cash (?:reserves|flow|position)|credit rating|investment[- ]grade|NPAT|"
                            r"record (?:years? of )?(?:FY ?\d{2,4} |fiscal (?:year )?\d{2,4} )?(?:financial )?(?:performance|results?)|free cash|"
                            r"чистая прибыль|bénéfice net|résultat net|Jahresüberschuss|Nettogewinn|beneficio neto|utilidad neta|utile netto|"
                            r"lucro líquido|nettowinst|nettoresultaat)\b", re.I)
# Our own IRS 990 item states revenue and expenses, not the word "surplus": revenue over expenses is the reported surplus the
# owner's rule for `strong` asks for (8.33.1; Loyola Marymount's 990 shows $79.8M over $679.8M of revenue).
IRS_FIGURES = re.compile(r'IRS 990 \(via ProPublica\)[^\n]*?revenue \$([\d,]+), expenses \$([\d,]+)')


def irs_surplus(text):
    """Revenue less expenses on our IRS 990 item, or None when the text isn't one."""
    match = IRS_FIGURES.search(text or '')
    return int(match.group(1).replace(',', '')) - int(match.group(2).replace(',', '')) if match else None


# A strong grade from a named rating agency, as items write it: "rated A+ by both A.M. Best and Standard & Poor's" (8.42.14:
# Nationwide's `strong` had been lowered for want of the words "credit rating"). Case-sensitive, so an article "a" isn't a
# grade; a bare "A" counts only quoted or as "A rating", and junk grades (BBB and below, Moody's Baa and below) don't.
STRONG_GRADE = r"(?:AAA|AA[+\-−]?|A[+\-−]|Aaa|Aa[1-3]|A[1-3]|'A'|\"A\"|A rating)(?![\w+\-−])"
AGENCY = r"(?:A\.\s?M\.\s?Best|AM Best|Standard (?:&|and) Poor'?s|S&P|Moody'?s|Fitch)"
# The grade after the agency ("Fitch affirmed its AA- rating") or before it ("an upgraded AA- bond rating ... from Fitch").
STRONG_RATING = re.compile(r"\b[Rr]ated\s+" + STRONG_GRADE + r"|" + AGENCY + r"\b[^.]{0,60}?(?<![\w'])" + STRONG_GRADE
                           + r"|(?<![\w'])" + STRONG_GRADE + r"[^.]{0,60}?\b(?:from|by)\s+" + AGENCY)


def shows_strength(text):
    """Whether an item states a profit, surplus, cash or credit rating (a strong agency grade included), or is our 990 item
    showing a surplus."""
    return bool(SHOWS_STRENGTH.search(text or '') or STRONG_RATING.search(text or '')) or (irs_surplus(text) or 0) > 0
# 3. How an employer treats its staff, from its own description of itself: its own site, its careers pages and job ads
#    can't set these answers (Louisville's "supportive culture", Vetco's job ad as work-life balance). Facts its ads state
#    (benefits listed, shift rules, pay ranges, named training programmes) still can.
# Only a favourable level (better than the question's ordinary one): an employer's own ad saying the work is scripted or
# the hours rigid is believable.
UNIDENTIFIED_SUMMARY = 'Employer could not be identified.'   # what an unidentified answer's summaries say (search_first)
JUDGEMENT_ANSWERS = {'culture', 'creative_agency', 'job_freedom', 'work_life_balance', 'job_security', 'interview_experience', 'management',
                     'overall_sentiment', 'leadership_opportunity', 'employment_duration', 'treatment', 'career_growth'}
JUDGEMENT_LISTS = {'praise_themes'}
ATS_HOST = re.compile(r'(?:^|\.)(?:myworkdayjobs\.com|greenhouse\.io|lever\.co|ashbyhq\.com|applicantpro\.com|icims\.com|jobvite\.com|'
                      r'smartrecruiters\.com|taleo\.net|successfactors\.(?:com|eu)|workable\.com|bamboohr\.com|recruitee\.com|teamtailor\.com|'
                      r'breezy\.hr|paylocity\.com|ultipro\.com|ukg\.net|workforcenow\.adp\.com|jazzhr\.com|applytojob\.com|firststage\.co|'
                      r'pinpointhq\.com|dayforcehcm\.com|oraclecloud\.com|avature\.net)$', re.I)
# Job boards whose pages are an employer's ads or profile (seen in evidence, 2026-10-03), whatever the path.
JOB_BOARD_HOST = re.compile(r'(?:^|\.)(?:talents\.vaia\.com|startup\.jobs|ziprecruiter\.com|himalayas\.app|jobleads\.com|jobgether\.com|'
                            r'reqhunt\.com|remotive\.com|migratemate\.co|snagajob\.com|simplyhired\.com|monster\.com|careerbuilder\.com|'
                            # The Muse's company profiles are the employer's own words ("we are ... have avoided layoffs", Publix, 8.31.0).
                            r'jooble\.org|talent\.com|lensa\.com|jobright\.ai|tealhq\.com|dice\.com|wellfound\.com|themuse\.com)$', re.I)
JOB_AD_PATH = re.compile(r'/(?:jobs?|job-listing|careers?|vacanc(?:y|ies)|viewjob|job-detail|positions?|find-jobs)(?:/|$|\?)|-jobs\.html', re.I)
ROLE_LINE = re.compile(r"^- (Company|Employer's website): (.+)$", re.M)


def own_site(prompt):
    """(company name, website domain) from a prompt's role details: what tells the employer's own pages apart."""
    lines = dict(ROLE_LINE.findall(prompt or ''))
    domain = re.sub(r'^(?:https?://)?(?:www\.)?', '', lines.get("Employer's website", '').strip()).split('/')[0].lower()
    return lines.get('Company', '').strip(), domain


OWN_SITE_SUFFIX = r'(?:industries|group|inc|corp|corporation|company|global|international|holdings?|usa|us|uk|careers?|jobs|systems|technologies|tech|solutions|services|hq|official)+'


# Craft.co's human-capital pages show the same "Employee ratings 4.6 | 600 ratings" block (career 4.3, pay 4.7, culture
# 4.4, management 4.1, work-life 4) on every company's page: a template, not reviews (9.1.4: Minor International, Texas A&M
# University System, ACCO Engineered Systems and Milton CAT had cited it).
CRAFT_TEMPLATE = re.compile(r'Employee ratings 4\.6 \| 600 ratings')
CRAFT_TEMPLATE_REASON = ("it cites Craft.co's human-capital page, whose employee-ratings block is the same template on every "
                         "company's page (4.6 from 600 ratings), not reviews")


def craft_template(item):
    """Whether an evidence item is a Craft.co human-capital page carrying its template employee ratings."""
    return bool(item) and 'craft.co' in (item.get('domain') or '').lower() and bool(CRAFT_TEMPLATE.search(item.get('text') or ''))


def self_description(item, company, domain):
    """Whether an evidence item is the employer describing itself: its own site, a careers site named for it, an
    applicant-tracking page or a job ad."""
    host = (item.get('domain') or '').lower().removeprefix('www.')
    name = re.sub(r'[^a-z0-9]', '', company.lower())
    if domain and (host == domain or host.endswith('.' + domain)):
        return True
    # Its own name as the site's name, on any country or brand domain (velux.com for a job ad that gave velux.nl),
    # hyphenated or with a corporate word after it (ohm-advisors.com, accelleron-industries.com; 2026-10-04).
    labels = [label.replace('-', '') for label in host.split('.')[:-1]]
    if len(name) >= 4 and (name in labels or any(re.fullmatch(re.escape(name) + OWN_SITE_SUFFIX, label) for label in labels)):
        return True
    if len(name) >= 4 and name in re.sub(r'[^a-z0-9]', '', host) and re.search(r'career|jobs|recruit|talent|^hr\.', host):
        return True
    if ATS_HOST.search(host) or JOB_BOARD_HOST.search(host):
        return True
    return bool(JOB_AD_PATH.search(urlparse(item.get('url') or '').path))


# 4. Being bought, cited to an item where the employer is the buyer (the user's call, 2026-10-03, after "Mavis Tire acquires
#    Midas" and GI Group buying Kelly's European business were answered as the employer being acquired).
BUYER = (r"(?:acquires|acquired(?!\s+by)|has acquired|to acquire|will acquire|agreed to (?:buy|acquire)|completes?(?: the| its)? acquisition of|"
         r"completed(?: the| its)? acquisition of|buys|bought(?!\s+by)|purchases|purchased(?!\s+by)|takes over|took over)")
BOUGHT = (r"(?:was|is|has been|had been|will be|to be|being|were)\s+(?:acquired|bought|purchased|taken over|sold)")
LEGAL_FORMS = {'s', 'p', 'a', 'spa', 'bv', 'b', 'v', 'nv', 'n', 'gmbh', 'ag', 'sa', 'sas', 'srl', 'ltd', 'limited', 'plc', 'inc', 'llc', 'corp',
               'co', 'holding', 'holdings', 'se', 'oy', 'ab', 'as', 'asa', 'kg'}
GENERIC_FIRST_WORDS = {'american', 'national', 'general', 'united', 'international', 'global', 'first', 'great', 'north', 'south', 'western',
                       'eastern', 'central', 'community', 'health', 'county', 'state', 'city', 'royal', 'saint', 'trinity'}


def employer_is_buyer(text, company):
    """Whether an item shows the employer buying another company and nowhere being bought itself."""
    from search_first import clean_name, fold
    name = fold(clean_name(company)).strip()
    words = name.replace('.', ' ').split()
    while len(words) > 1 and words[-1] in LEGAL_FORMS:   # "GI GROUP S.P.A." is "Gi Group" in the news
        words.pop()
    name = ' '.join(words)
    if len(name) < 3:
        return False
    first = name.split()[0]
    names = [re.escape(name)] + ([re.escape(first)] if len(first) >= 5 and first not in GENERIC_FIRST_WORDS and first != name else [])
    who = r'(?:' + '|'.join(names) + r')'
    body = fold(text)
    buyer = re.search(r'\b' + who + r'\b[^.]{0,60}?\b' + BUYER + r'\b', body) or re.search(r'\b(?:acquired|bought|purchased)\s+by\s+(?:the\s+)?' + who + r'\b', body)
    bought = (re.search(r'\b' + who + r'\b[^.]{0,30}?\b' + BOUGHT + r'\b', body)
              or re.search(r'\b(?:acquisition|purchase|takeover|buyout|sale) of (?:the\s+)?' + who + r'\b', body)
              or re.search(r'\b(?:acquires|acquired|to acquire|buys|bought|agreed to (?:buy|acquire)|completes?(?: the)? acquisition of)\s+(?:the\s+)?' + who + r'\b', body))
    return bool(buyer) and not bought


# 5. A complaint or praise theme must recur (guide 6.5): a review site's own summary of its reviews states it, or two or
#    more separate reviews on the review page it cites do. One review, or a sub-rating ("4.1 out of 5 stars for Work-life
#    balance", "highly rated for Job security with 3.6/5"), isn't a theme. The model gave 96 themes over the development
#    set's 135 runs, 59 the hand sheets leave out; of the 46 this drops, 45 are among those, and the 46th rests on one
#    Glassdoor headline (2026-10-04, experiments/2026-10-04_theme_support). The words are broad (a mention of pay counts
#    for both pay themes), so it errs toward keeping a theme. Themes from a workers' class action aren't on a review page.
THEME_WORDS = {
    'harassment_or_discrimination': r'harass|discriminat|racis|sexis|bully|bullie|hostile',
    'retaliation': r'retaliat|reprisal|punish|whistle',
    'unsafe_conditions': r'unsafe|danger|injur|hazard|safety',
    'unpaid_overtime': r'unpaid|off the clock|not paid for|without pay|wage theft',
    'low_pay': r'underpaid|under paid|low pay|poor pay|bad pay|low wage|not paid enough|pay\b|wage|salar|compensat',
    'poor_management': r'manag|boss|supervis|leader|\bETL\b|\bTL\b|executive',
    'long_hours': r'long hours|overtime|hours|weekends|overwork|late nights?|12[- ]hour|no life',
    'understaffing': r'understaff|short[- ]?staff|short[- ]?handed|not enough (?:staff|people|workers|help)|overwork|stretched thin|skeleton crew|staffing',
    'job_insecurity': r'layoff|laid off|lay off|job security|insecur|restructur|cuts\b|let go|instabil|unstable|uncertain|stability',
    'high_pressure_targets': r'quota|target|metric|pressure|\bKPIs?\b|numbers|unrealistic expectations',
    'favouritism': r'favou?rit|nepotis|clique|double standard',
    'poor_training': r'train|onboard',
    'disorganisation': r'disorgani|unorgani|chao|\bmess|all over the place|unclear|confus',
    'poor_communication': r'communicat|kept in the dark|no one tells|transparen|unclear|information',
    'high_turnover': r'turnover|churn|people leave|quit|revolving door|leaving',
    'supportive_team': r'co-?workers?|teammates?|\bteams?\b|colleagues?|people (?:are|were)|crew|teamwork|supportive',
    'good_pay': r'pay|salar|wage|compensat',
    'good_benefits': r'benefit|insurance|401|pension|discount|\bPTO\b|vacation|paid (?:time|leave)|health',
    'flexibility': r'flexib|remote|hybrid|work from home|schedul',
    'meaningful_work': r'meaning|mission|purpose|impact|rewarding|difference|fulfil',
    'training_and_growth': r'train|growth|grow|learn|career|develop|promot|advance',
    'work_life_balance': r'work[- ]?life|balance|personal life|family time',
    'good_management': r'manag|boss|supervis|leader',
    'job_security': r'secur|stable|stability',
    'inclusive_culture': r'inclusi|divers|welcom|accept|belong',
    'long_tenure': r'tenure|years|stay(?:ed)? (?:for|long)',
}
SUBRATING = re.compile(r'(?:\b[A-Za-z][A-Za-z&/ -]{1,40}\s)?\d(?:\.\d)?\s*(?:\d(?:\.\d)?\s*)?(?:out of 5|/\s?5)(?: stars)?(?: for [A-Za-z&/ -]{2,40})?'
                       r'|\brated\b[^.]{0,60}?\bfor [A-Za-z&/ -]{2,40}?\bwith \d(?:\.\d)?(?:/5)?', re.I)
REVIEW_PAGE_PARTS = re.compile(r'About Reviews Pay (?:&|and) benefits Jobs Interviews|\bOverview\b(?:\s*\*\s*[A-Z][\w ]{1,20}){2,}|'
                               r'To read reviews specifically about [^.]*\.?|Reviews by job title|Sort by most recent|Ratings by demographic groups|'
                               r'Add a review|Engaged employer|'
                               # The page's title: the employer's name only up to a "|" or "—" close by (8.42.4: with neither,
                               # it had taken GEICO's whole review summary).
                               r'Pros (?:&|and) Cons of Working (?:At|at) [^|—]{0,80}?(?=\s*[|—])|Pros (?:&|and) Cons of Working (?:At|at)\b', re.I)
REVIEW_PASSAGE = re.compile(r'(?<=[.!?])\s+|\s\*\s|Report this review|Read more|\n|\s·\s')
SUMS_UP_REVIEWS = re.compile(r'\b(?:employees|reviewers|workers|staff|people|many)\b[^.]{0,40}?\b(?:express|appreciat|prais|not(?:e|ing)|mention|report|'
                             r'highlight|describ|valu|cit(?:e|ing)|complain|say|feel|find|like|dislike|enjoy|criticis|criticiz|rais|concern|point)'
                             r'|There are concerns|What people (?:like|dislike|are saying)|\bcommon(?:ly)? (?:complaint|concern|praise|theme|cited|mentioned)|'
                             r'Summari[sz]ed by', re.I)


# 6. An interview experience above `mixed` needs its source to show one (v7's wording: "about 70% or more of candidates
#    positive, or respectful, clear and timely"): a share of positive experiences, or praise of the process. Glassdoor
#    interview pages that only describe the format ("structured, multiple stages", "three rounds", "the STAR method") don't;
#    on both hand-scored sets the model's answers moved closer to the sheets without them (2026-10-04,
#    experiments/2026-10-04_unrated_cap_more).
# Glassdoor's own wording counts too: "73% of job seekers rate their interview experience at X as positive" (8.42.3: the rule
# had dropped Fairfax County Public Schools' positive interviews, cited to exactly that).
POSITIVE_SHARE = re.compile(r'\b\d{1,3}\s?%\s*(?:of (?:candidates|job seekers|applicants|interviewees)\s*)?(?:positive|had a positive|rated|described'
                            r'|(?:rate|rated|describe|described|say|said)\b[^.%]{0,90}?\bpositive)|positive[^.]{0,30}?\b\d{1,3}\s?%', re.I)
PROCESS_PRAISE = re.compile(r'\b(?:respectful|smooth|friendly|pleasant|welcoming|professional|quick|timely|prompt|transparent|well[- ]organi[sz]ed|'
                            r'clear (?:communication|expectations|process)|(?:positive|good|great|excellent) (?:interview )?experience)\b', re.I)

# 7. An opioid suit or settlement is harm to the people served (guide 4.4; completeness sets it `systemic`). It isn't what
#    the employer's industry does (`harm`), nor a practice of deceiving or overcharging its customers (`mission_first:
#    profit_heavy`, guide 5.8). An answer citing one for either fails and falls back to `none` or `ordinary_business`. The model
#    had cited Walgreens' and CVS's opioid settlements for both; every hand sheet says `none` and `ordinary_business`
#    (2026-10-04, experiments/2026-10-04_harm_against_guide_rules).
OPIOID_ANSWERS = {'harm': ('minor', 'significant', 'severe'), 'mission_first': ('profit_heavy',)}

# 8. Safety at work is `low_risk` for low-hazard work or a good record. Hospital or care work with no safety record either
#    way is `unknown` (guide 6.7, Virtua): an uncited `low_risk` at an employer answered as a care provider (CARE_AREAS)
#    fails and falls back to `unknown`. Every such sheet on both hand-scored sets is `unknown` (2026-10-04,
#    experiments/2026-10-04_agency_safety_unknown). Staffing agencies were left out: office recruiters and job boards are
#    `low_risk` on the sheets, temp agencies `unknown`, and nothing in the answers tells them apart.
CARE_AREAS = ('health_and_medical', 'mental_health', 'child_protection', 'disability_and_accessibility')

def review_passages(text):
    """A review page's snippet (its title cut, sub-ratings and the page's navigation removed) in passages: one review,
    or one sentence of a summary."""
    body = text.split(' — ', 1)[1] if ' — ' in text else text
    body = REVIEW_PAGE_PARTS.sub(' ', SUBRATING.sub(' ', body))
    return [part.strip() for part in REVIEW_PASSAGE.split(body) if part and part.strip()]


def theme_recurs(text, item):
    """Whether a review page's snippet shows a theme recurring: a passage summing up reviews mentions it, or two do."""
    words = THEME_WORDS.get(item)
    if not words:
        return True
    hits = [part for part in review_passages(text) if re.search(words, part, re.I)]
    return any(SUMS_UP_REVIEWS.search(part) for part in hits) or len(hits) >= 2


def rule_checks(claims, summaries, evidence, answers, site):
    """Gives the failing verdict (RULE_FAIL) to what fails a rule: an uncited summary sentence that isn't a search-found-
    nothing line, a cited sentence that denies something exists, and a judgement about how it treats staff cited to the
    employer's own description (a list item no claim covered gets a claim of its own). Returns the claims."""
    covered = {(claim['score'], claim['claim']): claim for claim in claims if claim['kind'] == 'summary'}
    emptied = set(EMPTIED_SUMMARIES.values()) | {UNIDENTIFIED_SUMMARY}
    for score, text in summaries.items():
        parts = sentences(text or '')
        for index, sentence in enumerate(parts):
            sentence = sentence.strip()
            cited = sorted({int(n) for group in CITATION.findall(sentence) for n in group.split(',')})
            plain = CITATION.sub('', sentence).strip()
            if QUALIFIED_DENIAL.search(plain) and not AFFIRMED_FINDING.search(plain):
                reason = QUALIFIED_DENIAL_REASON
            elif not cited:
                if sentence in emptied or SEARCH_ABSENCE.search(plain) or not (index == len(parts) - 1 or JUDGEMENT_WORDS.search(plain)):
                    continue
                reason = 'an uncited closing line or judgement: no evidence item backs it'
            elif CITED_DENIAL.search(plain):
                reason = "it cites sources for something not existing: a source shows what happened, not that nothing did"
            elif all((evidence.get(n) or {}).get('review_kind') in evidence_meta.NARROW_KINDS for n in cited if n in evidence) and \
                    any(n in evidence for n in cited):
                reason = 'it cites only a single review or reviews filtered by a word, job title or place, which stand for no one else'
            elif STRONG_FINANCES.search(plain) and not any(shows_strength((evidence.get(n) or {}).get('text') or '') for n in cited):
                reason = 'it calls the finances strong, but its sources state no profit, cash or credit rating (revenue or size alone is stable)'
            elif all(craft_template(evidence.get(n)) for n in cited if n in evidence) and any(n in evidence for n in cited):
                reason = CRAFT_TEMPLATE_REASON
            else:
                continue
            claim = covered.get((score, sentence))
            if claim is None:
                claim = {'kind': 'summary', 'score': score, 'key': 'rule', 'severity': 'low', 'mode': 'summary', 'claim': sentence,
                         'cited': cited, 'window': None, 'flags': []}
                claims.append(claim)
                covered[(score, sentence)] = claim
            if not (claim.get('verdict') or {}).get('free'):
                claim['verdict'] = {**RULE_FAIL, 'reason': reason}
    company, domain = site
    part = answers.get('qualityOfLife') or {}
    own = lambda n: isinstance(n, int) and n in evidence and self_description(evidence[n], company, domain)
    reason = "it cites the employer's own description of itself (its site, careers pages or a job ad), which can't show how it treats staff"
    by_key = {(claim['score'], claim['key']): claim for claim in claims if claim['kind'] == 'answer'}
    questions = {q['key']: q for q in SC.RUBRIC['qualityOfLife']}
    goodness = lambda key, level: next((g for name, g, _, _ in questions[key]['levels'] if name == level), None) if key in questions else None
    for key in sorted(JUDGEMENT_ANSWERS):
        value, source = part.get(key), part.get(f'{key}{SC.SOURCE_SUFFIX}')
        mine, ordinary = goodness(key, value), goodness(key, (SC.REFERENCE or {}).get(key))
        if value in (None, 'unknown') or not own(source) or mine is None or ordinary is None or mine <= ordinary:
            continue
        if (key, value) in getattr(SC, 'OWN_FACT_LEVELS', ()):   # a fact its own pages may state (a four-day week)
            continue
        claim = by_key.get(('qualityOfLife', key))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'qualityOfLife', 'key': key, 'severity': 'low', 'claim': f'{key}: {value}', 'cited': [source],
                     'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': reason}
    for key in sorted(k for k in part if k.endswith(SC.SOURCE_SUFFIX)):
        key = key[:-len(SC.SOURCE_SUFFIX)]
        value, source = part.get(key), part.get(f'{key}{SC.SOURCE_SUFFIX}')
        if value in (None, 'unknown') or not (isinstance(source, int) and craft_template(evidence.get(source))):
            continue
        claim = by_key.get(('qualityOfLife', key))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'qualityOfLife', 'key': key, 'severity': 'low', 'claim': f'{key}: {value}', 'cited': [source],
                     'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': CRAFT_TEMPLATE_REASON}
    for (score, key), (levels, lower) in OWN_RATING_LEVELS.items():
        owned = answers.get(score) or {}
        value, source = owned.get(key), owned.get(f'{key}{SC.SOURCE_SUFFIX}')
        item = evidence.get(source) if isinstance(source, int) else None
        if value not in levels or not item or not (own(source) or evidence_meta.press_release(item.get('domain'))) \
                or evidence_meta.official(item.get('domain') or '') or (key == 'impact_measurement' and ASSURED.search(item.get('text') or '')):
            continue
        claim = by_key.get((score, key))
        if claim is None:
            claim = {'kind': 'answer', 'score': score, 'key': key, 'severity': 'low', 'claim': f'{key}: {value}', 'cited': [source],
                     'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'], claim['lower_to'] = 'rule', {**RULE_FAIL, 'reason': OWN_RATING_REASON}, lower
    # v9's new top tiers need an outside source: its own pages can't show it is among the best (scorecard.INDEPENDENT_ONLY);
    # so do v10's Gold and Platinum Impact levels (harm reduced, customers empowered).
    owners = {question['key']: score for score, questions in SC.RUBRIC.items() for question in questions}
    for key, levels in sorted(getattr(SC, 'INDEPENDENT_ONLY', {}).items()):
        score = owners.get(key, 'audit')
        owned = answers.get(score) or {}
        value, source = owned.get(key), owned.get(f'{key}{SC.SOURCE_SUFFIX}')
        # A reputation announced on a press-release wire is its own word too (9.4.1; the guide's 10.21 line).
        item = evidence.get(source) if isinstance(source, int) else None
        wire = key in WIRE_IS_OWN and bool(item) and evidence_meta.press_release(item.get('domain')) \
            and not evidence_meta.official(item.get('domain') or '')
        if value not in levels or not (own(source) or wire):
            continue
        claim = by_key.get((score, key))
        if claim is None:
            claim = {'kind': 'answer', 'score': score, 'key': key, 'severity': 'low', 'claim': f'{key}: {value}', 'cited': [source],
                     'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': "it cites the employer's own description of itself (its site, "
                                                   "careers pages, a job ad or its press release), which can't set this level: an outside "
                                                   "source must"}
    # A Violation Tracker page showing only a total names no matter (the guide's Main Line Health line; 9.4.1): private suits
    # count there too, and no record's kind, year or agency is shown.
    audit = answers.get('audit') or {}
    for key in ('legal_severity', 'regulatory_enforcement', 'worker_protection'):
        value, source = audit.get(key), audit.get(f'{key}{SC.SOURCE_SUFFIX}')
        item = evidence.get(source) if isinstance(source, int) else None
        if value in (None, 'none_found', 'unknown') or not item or not violation_tracker_total(item):
            continue
        claim = by_key.get(('audit', key))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'audit', 'key': key, 'severity': 'low', 'claim': f'{key}: {value}', 'cited': [source],
                     'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': VIOLATION_TRACKER_TOTAL_REASON}
    for key in sorted(JUDGEMENT_LISTS):
        for entry in part.get(key) or []:
            if own(entry.get('source')):
                claims.append({'kind': 'answer', 'score': 'qualityOfLife', 'key': f"{key}:{entry.get('item')}", 'severity': 'low', 'mode': 'rule',
                               'claim': f"{key}: {entry.get('item')}", 'cited': [entry['source']], 'window': None, 'flags': [],
                               'verdict': {**RULE_FAIL, 'reason': reason}})
    reason = ("it isn't shown to recur: the review page it cites states it in one review at most, or as a sub-rating, and no summary of "
              "its reviews mentions it (one review isn't a theme)")
    for key in ('complaint_themes', 'praise_themes'):
        for entry in part.get(key) or []:
            item, source = entry.get('item'), entry.get('source')
            if not (isinstance(source, int) and (evidence.get(source) or {}).get('review_kind') == 'main') \
                    or theme_recurs(evidence[source]['text'], item):
                continue
            # The claim the model would check (an accusing theme), or one of its own.
            claim = by_key.get(('qualityOfLife', f'{key}:{item}'))
            if claim is None:
                claim = {'kind': 'answer', 'score': 'qualityOfLife', 'key': f'{key}:{item}', 'severity': 'low', 'claim': f'{key}: {item}',
                         'cited': [source], 'window': None, 'flags': []}
                claims.append(claim)
            claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': reason}
    level, source = part.get('interview_experience'), part.get(f'interview_experience{SC.SOURCE_SUFFIX}')
    # Glassdoor's label "Mostly positive interview experience" is no share and no praise (9.4.1: F5's, and 42 stored answers):
    # with nothing else, the answer comes down to `mixed` on the same page (the guide's Arcis Golf line: most candidates positive).
    text = evidence[source]['text'] if isinstance(source, int) and source in evidence else ''
    plain = MOSTLY_POSITIVE_LABEL.sub(' ', text)
    if level in ('positive', 'exceptional') and text and not (POSITIVE_SHARE.search(plain) or PROCESS_PRAISE.search(plain)):
        claim = by_key.get(('qualityOfLife', 'interview_experience'))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'qualityOfLife', 'key': 'interview_experience', 'severity': 'low',
                     'claim': f'interview_experience: {level}', 'cited': [source], 'window': None, 'flags': []}
            claims.append(claim)
        labelled = plain != text
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': (
            "its source's only praise is Glassdoor's label \"Mostly positive interview experience\", which gives no share: `mixed`" if labelled
            else 'its source states no share of positive interviews and no praise of the process (a description of the format shows neither)')}
        if labelled:
            claim['lower_to'] = 'mixed'
    impact = answers.get('impact') or {}
    if part.get('physical_safety') == 'low_risk' and part.get(f'physical_safety{SC.SOURCE_SUFFIX}') is None \
            and impact.get('impact_area') in CARE_AREAS:
        claim = by_key.get(('qualityOfLife', 'physical_safety'))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'qualityOfLife', 'key': 'physical_safety', 'severity': 'low', 'claim': 'physical_safety: low_risk',
                     'cited': [], 'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': 'it calls hospital or care work low-risk with no safety record either '
                                                    'way, which is unknown'}
    import completeness
    for key, levels in OPIOID_ANSWERS.items():
        level, source = impact.get(key), impact.get(f'{key}{SC.SOURCE_SUFFIX}')
        if level not in levels or not (isinstance(source, int) and source in evidence) \
                or not (completeness.OPIOID.search(evidence[source]['text']) and completeness.OPIOID_MATTER.search(evidence[source]['text'])):
            continue
        claim = by_key.get(('impact', key))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'impact', 'key': key, 'severity': 'low', 'claim': f'{key}: {level}', 'cited': [source],
                     'window': None, 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': 'it cites an opioid suit or settlement, which counts as harm to the '
                                                    'people served, not as harm its industry does or a practice of deceiving customers'}
    audit = answers.get('audit') or {}
    level, source = audit.get('ownership_changes'), audit.get(f'ownership_changes{SC.SOURCE_SUFFIX}')
    if level in ('bought_by_another_company', 'acquired_or_merged') and isinstance(source, int) and source in evidence \
            and employer_is_buyer(evidence[source]['text'], company):
        claim = by_key.get(('audit', 'ownership_changes'))
        if claim is None:
            claim = {'kind': 'answer', 'score': 'audit', 'key': 'ownership_changes', 'severity': 'low', 'claim': f'ownership_changes: {level}',
                     'cited': [source], 'window': SC.DATE_WINDOWS.get('ownership_changes'), 'flags': []}
            claims.append(claim)
        claim['mode'], claim['verdict'] = 'rule', {**RULE_FAIL, 'reason': 'it cites the employer buying another company: only being bought or merged into another counts'}
    return claims


def rule_failures(answer_text, prompt):
    """The claims of an answer that fail a rule needing no model (the pay attribution included): for answers checked
    before the rules, in the review and at release."""
    claims, _ = answer_claims('', answer_text, prompt, thorough=True)
    return [claim for claim in claims if (claim.get('verdict') or {}).get('free') and failed(claim)]


# ── Time windows ──────────────────────────────────────────────────────────────────────────────────
# The user's go-ahead (2026-10-03): when the citation gate would drop a legal answer for citing a source older than its
# window, the employer is asked once more, told the window (Woodforest's first answer graded a 2010 OCC action, the gate
# dropped it, and a 2026 collective action in the same evidence went ungraded).
WINDOW_REASK_QUESTIONS = ('legal_severity', 'regulatory_enforcement')
WINDOW_MARKER = "## Second attempt: the legal record's time windows"
WINDOW_PROMPT = WINDOW_MARKER + """
An earlier answer graded the legal record from sources older than the questions look back:
{stale}
Today is {today}. `legal_severity` and `regulatory_enforcement` cover only the 10 years before it, and `legal_status` and
`issue_recency` describe the matter `legal_severity` names. Grade them from the matters inside that window, citing the
evidence item about each; when the evidence has none, answer `none_found` (and `no_issue`). Older matters still count for
`legal_pattern`, `public_controversies` and `worker_protection`, which have no window, and a summary may mention them as
history."""


def window_drops(answer_text, prompt, today=None):
    """[(question, evidence number, its date, years)]: legal answers citing a source dated before their window."""
    evidence = evidence_items(prompt)
    part = (json.loads(answer_text).get('rubric') or {}).get('audit') or {}
    day = today or datetime.date.today()
    cites = {q['key']: {name for name, _, _, cite in q['levels'] if cite} for q in SC.RUBRIC['audit']}
    out = []
    for key in WINDOW_REASK_QUESTIONS:
        source, years = part.get(f'{key}{SC.SOURCE_SUFFIX}'), SC.DATE_WINDOWS.get(key)
        date = evidence.get(source, {}).get('date') if isinstance(source, int) else ''
        if part.get(key) in cites.get(key, ()) and years and date and \
                datetime.date.fromisoformat(date) < day - datetime.timedelta(days=365 * years):
            out.append((key, source, date, years))
    return out


def window_prompt(prompt, stale, today=None):
    lines = [f'- `{key}` cited [{n}], dated {date}, older than its {years}-year window' for key, n, date, years in stale]
    return prompt.rstrip() + '\n\n' + WINDOW_PROMPT.format(stale='\n'.join(lines), today=(today or datetime.date.today()).isoformat()) + '\n'


def undated_windowed(answer_text, prompt):
    """[(question, evidence number, years)]: windowed answers citing a source with no date (for the reviewer)."""
    evidence = evidence_items(prompt)
    rubric = json.loads(answer_text).get('rubric') or {}
    out = []
    for score, questions in SC.RUBRIC.items():
        part = rubric.get(score) or {}
        for question in questions:
            key, years = question['key'], SC.DATE_WINDOWS.get(question['key'])
            cite = {name for name, _, _, c in question['levels'] if c}
            source = part.get(f'{key}{SC.SOURCE_SUFFIX}')
            if years and part.get(key) in cite and isinstance(source, int) and source in evidence and not evidence[source]['date']:
                out.append((key, source, years))
    return out


# This site's own pay measure (python/pay_level.py) is an evidence item of its own, and a summary sentence citing it must
# credit this site: on 2026-10-02 five large employers' summaries called it an 'independent', 'objective' or 'external'
# benchmark, one of them after a reviewer's note said not to. Such a sentence fails without a model call.
PAY_SECTION = 'Pay data (measured by this site'
CREDITS_THIS_SITE = re.compile(r"\bthis site\b|jobsearchforgood", re.I)
PAY_ATTRIBUTION = {'verdict': 'not_supported', 'quote': '', 'cost': 0.0, 'free': True,
                   'reason': "it cites this site's own pay measure without crediting this site's comparison"}


def pay_attribution(claims, summaries, evidence):
    """Gives the failing verdict to each summary sentence that cites this site's pay measure without crediting this site
    (a sentence no claim covered gets a claim of its own). summaries: {score: text}. Returns the claims."""
    pay = {n for n, item in evidence.items() if item['section'].startswith(PAY_SECTION)}
    if not pay:
        return claims
    covered = {(claim['score'], claim['claim']): claim for claim in claims if claim['kind'] == 'summary'}
    for score, text in summaries.items():
        for sentence in sentences(text or ''):
            cited = sorted({int(n) for group in CITATION.findall(sentence) for n in group.split(',')})
            if not pay & set(cited) or CREDITS_THIS_SITE.search(sentence):
                continue
            claim = covered.get((score, sentence.strip()))
            if claim is None:
                claim = {'kind': 'summary', 'score': score, 'key': 'pay attribution', 'severity': 'medium', 'mode': 'summary',
                         'claim': sentence.strip(), 'cited': cited, 'window': None, 'flags': []}
                claims.append(claim)
            claim['verdict'] = dict(PAY_ATTRIBUTION)
    return claims


def failed(claim):
    """A claim the answer can't publish: the cited evidence doesn't support it (or is about someone else), or a summary
    sentence makes it with no citation at all. A large employer's ordinary or favourable answer fails only when the evidence
    contradicts it; a cited summary sentence of theirs, when its evidence doesn't support it. A `strict` claim (the pay
    double check, python/pay_level.py) fails unless its evidence fully supports it."""
    verdict = (claim.get('verdict') or {}).get('verdict')
    mode = claim.get('mode')
    if mode == 'rule':   # failed a rule that needs no model (rule_checks)
        return verdict in FAILING
    if mode in ('ordinary', 'assertive'):
        return verdict == 'contradicted'
    if mode == 'strict':
        return verdict in ('not_supported', 'contradicted', 'wrong_entity', 'partly_supported')
    if mode == 'summary':
        return verdict in ('not_supported', 'contradicted', 'wrong_entity') or one_review_as_many(claim, verdict)
    return verdict in FAILING or (claim['kind'] == 'summary' and not claim['cited']) or one_review_as_many(claim, verdict)


# A summary sentence turning one review into many ("Reviewers frequently praise...", "Multiple reviewers mention...") fails
# when its check finds a single review behind it (8.25.10; the guide: one review isn't a theme, "frequently" needs
# recurrence). 43 such sentences stood in released answers, 11 the gate had published on its own.
MANY = re.compile(r'\b(?:frequently|consistently|multiple|many|most|numerous|several|widely|commonly|regularly|often|repeatedly|routinely|'
                  r'overwhelmingly|majority)\b', re.I)
ONE_REVIEW = re.compile(r'\b(?:single|one|only one|an individual|one individual)\s+(?:review|reviewer|employee|testimonial|account|post|comment)', re.I)


def one_review_as_many(claim, verdict):
    if claim.get('kind') != 'summary' or verdict != 'partly_supported':
        return False
    stated = claim.get('verdict')
    reason = (stated.get('reason') if isinstance(stated, dict) else None) or claim.get('reason') or ''
    return bool(MANY.search(claim.get('claim') or '') and ONE_REVIEW.search(reason))


def check_answers(client, items, cache_path=None, workers=8, log=print, thorough=(), thorough_model=None, claims_out=None):
    """Checks new answers' intense claims against their cited evidence. items: [(key, employer name, answer text, prompt)].
    Keys in `thorough` (large employers) have every cited claim checked, by `thorough_model` when given. Returns {key:
    [failed claims]} (empty list: nothing failed); claims_out, when given, receives every checked claim by key. Verdicts
    are cached as in a report run."""
    import concurrent.futures
    cache_path = cache_path or OUT / 'verdicts.jsonl'
    OUT.mkdir(exist_ok=True)
    cache = load_cache(cache_path)
    jobs, out = [], {}
    for key, name, text, prompt in items:
        try:
            claims, evidence = answer_claims(name, text, prompt, thorough=key in thorough)
        except (ValueError, TypeError) as error:  # unparseable: the server reports it when it applies the answer
            log(f'  {name}: not checked ({str(error)[:80]})')
            out[key] = []
            continue
        out[key] = claims
        model = (thorough_model or MODEL) if key in thorough else MODEL
        jobs += [(name, claim, evidence, LEGAL_MODEL if is_legal_claim(claim) else model) for claim in claims
                 if claim['cited'] and any(n in evidence for n in claim['cited']) and 'verdict' not in claim]   # a free verdict needs no model
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        verdicts = pool.map(lambda job: verify(client, job[0], job[1], job[2], cache, cache_path, job[3]), jobs)
        for (_, claim, _, _), verdict in zip(jobs, verdicts):
            claim['verdict'] = verdict
    if claims_out is not None:
        claims_out.update(out)
    # What fails a rule needing no model (rule_checks, the pay attribution) isn't worth a stricter second attempt: the
    # summary check drops it (ai_batch.finish_summaries).
    return {key: [claim for claim in claims if failed(claim) and not (claim.get('verdict') or {}).get('free')] for key, claims in out.items()}


def strict_prompt(prompt, failures):
    """The prompt for a second attempt: the same evidence, then what failed and the stricter rules."""
    lines = [f"- {claim['claim'][:300]}: {((claim.get('verdict') or {}).get('reason') or 'no evidence number given')[:200]}" for claim in failures]
    return prompt.rstrip() + '\n\n' + STRICT_PROMPT.format(failures='\n'.join(lines)) + '\n'


# A not-found line given citations (2026-10-04, owner's /goal session): "Research found no evidence of insolvency
# proceedings [1, 2]", citing company profiles, fails as a cited denial, though without its citations it is the plain
# line the summary rules allow. Its citations are removed before the checks, when the whole sentence is that line: no
# contrast (", but reviewers report ...") and no number, either of which would be a finding needing its citation.
# A full stop followed by a capital inside it is two sentences the splitter joined ("... for Gi Group S.p.A. Company
# publications outline ..."), the second a finding.
NOT_FOUND_EXTRA = re.compile(r'\b(?:but|however|although|though|while|whereas|yet|except|aside from|apart from|other than|beyond|despite)\b|\d|\.\s+[A-Z]', re.I)


def uncite_not_found(answer_text):
    """(answer text, [sentences changed]): each summary sentence that only says what our search didn't find, without
    the citations the model gave it."""
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, []
    changed = []
    for score, (part, field) in ANSWER_SUMMARIES.items():
        summary = (answer.get(part) or {}).get(field)
        if not isinstance(summary, str) or not CITATION.search(summary):
            continue
        out = summary
        for sentence in sentences(summary):
            plain = ' '.join(CITATION.sub('', sentence).split()).replace(' .', '.').replace(' ,', ',')
            if CITATION.search(sentence) and SEARCH_ABSENCE.search(plain) and not NOT_FOUND_EXTRA.search(plain):
                out = out.replace(sentence.strip(), plain)
                changed.append(plain)
        if out != summary:
            answer[part][field] = out
    return (json.dumps(answer, ensure_ascii=False) if changed else answer_text), changed


def drop_claims(answer_text, failures):
    """The answer without the claims that failed twice: an answer back to its question's fallback (an uncited legal
    matter takes its status and recency with it), a list item removed, a summary sentence removed."""
    answer = json.loads(answer_text)
    rubric = answer.setdefault('rubric', {})
    questions = {q['key']: q for qs in SC.RUBRIC.values() for q in qs}
    for claim in failures:
        if claim['kind'] == 'answer':
            part = rubric.setdefault(claim['score'], {})
            if ':' in claim['key']:
                key, item = claim['key'].split(':', 1)
                part[key] = [entry for entry in part.get(key) or [] if entry.get('item') != item]
            elif claim.get('lower_to') and claim['lower_to'] != 'none_found':
                # A level its cited item can still show (rule 6): kept on that item, its fact (about the rating) cleared.
                part[claim['key']] = claim['lower_to']
                part.pop(f"{claim['key']}_fact", None)
            else:
                key = claim['key']
                part[key] = claim.get('lower_to') or (questions[key]['fallback'] if key in questions else None)
                part[f'{key}{SC.SOURCE_SUFFIX}'] = None
                part.pop(f'{key}_fact', None)
                if key == 'legal_severity':
                    part.update(SC.LEGAL_RESET)
        else:
            part, field = ANSWER_SUMMARIES[claim['score']]
            section = answer.setdefault(part, {})
            section[field] = ' '.join(section.get(field, '').replace(claim['claim'], '').split())
            # Never an empty summary (the server refuses the answer): a line saying there was too little to go on.
            if not section[field].strip():
                section[field] = EMPTIED_SUMMARIES[claim['score']]
    return json.dumps(answer, ensure_ascii=False)


# ── Sources named as they are ─────────────────────────────────────────────────────────────────────────────────
# The owner's note on Wikimedia Foundation (2026-10-04): name the record as it is. Summaries open sentences with record-type
# phrases ("Court records document", "Regulatory filings show", "Corporate registry records confirm") while citing news,
# company pages or business databases: about half of such openings on the benchmark (217 of 433). A prompt line cut them only
# 27 -> 23 and moved answers (experiments/2026-10-04_source_naming_prompt_rule). So code renames the phrase when none of its
# cited items is of the kind it names: the employer's own pages, review sites or business databases when every cited item is
# one, else "Reports" (experiments/2026-10-04_source_phrases). A phrase naming a cited site ("Glassdoor data") stays.
SOURCE_OPENER = re.compile(r'^(?:(?:Additionally|Furthermore|Moreover|However|Separately|Similarly|In addition|Meanwhile|Notably|Specifically|'
                           r'Also|Finally),?\s+)', re.I)
RECORD_NOUN = re.compile(r'^(?:records?|filings?|dockets?|documents?|disclosures?|documentation|databases?|registr(?:y|ies)|entries|listings?|'
                         r'details|data|profiles?)$', re.I)
SOURCE_VERBS = set('show shows indicate indicates reveal reveals confirm confirms establish establishes reflect reflects describe describes say says '
                   'detail details note notes document documents record records state states report reports list lists cite cites outline outlines '
                   'identify identifies highlight highlights'.split())
SOURCE_ADVERBS = {'also', 'further', 'additionally', 'similarly', 'likewise'}
NOT_A_SOURCE = re.compile(r',|^(?:In|According|Per|From|Based|Under|Through|Across|At|On|By|For|With|As)\b|\b(?:the company|it|its|they|their)\b', re.I)
COURT_SITE = re.compile(r'justia\.com|courtlistener|pacermonitor|unicourt|trellis\.law|casetext|uscourts|supremecourt|courts?\.(?:\w+\.)*(?:gov|us)|'
                        r'leagle|casemine|anylaw|docketbird|law\.cornell|plainsite|judyrecords', re.I)
GOVERNMENT_SITE = re.compile(r'(?:^|\.)(?:gov|mil)(?:\.[a-z]{2})?$|\.gc\.ca$|\.gouv\.fr$|europa\.eu$|\.state\.[a-z]{2}\.us$|violationtracker', re.I)
FILING_SITE = re.compile(r'sec\.gov|q4cdn\.com|annualreports\.com|propublica\.org|opencorporates|sunbiz\.org|company-information\.service\.gov\.uk|'
                         r'northdata|bizapedia|societe\.com|pappers\.fr|infogreffe|kvk\.nl|handelsregister|zefix|corporationwiki|opengovus|'
                         r'/investors?/|/ir/|//investors?\.|//ir\.|annual[-_]report|sec[-_]filings', re.I)
DATABASE_SITE = re.compile(r'tracxn|zoominfo|crunchbase|dnb\.com|owler|craft\.co|cbinsights|pitchbook|rocketreach|apollo\.io|leadiq|signalhire|'
                           r'growjo|globaldata|linkedin\.com', re.I)
SOURCE_CLASSES = [  # (class, the phrase words that name it, the kinds of cited item it may stand for); the first that matches
    ('court', re.compile(r'court|docket|judicial|litigation|legal (?:filing|record|document|database)|case (?:record|filing)', re.I), {'court', 'government'}),
    ('regulatory', re.compile(r'regulat|government|enforcement|agency|federal|official|inspection|osha|eeoc|municipal|state records|health records', re.I),
     {'government', 'court', 'filing'}),
    ('filings', re.compile(r'filing|registr|securities|annual report', re.I), {'filing', 'government'}),
    ('reviews', re.compile(r'review|rating|sentiment|survey|glassdoor|indeed|employee (?:data|feedback)', re.I), {'reviews'}),
    ('database', re.compile(r'database|tracxn|zoominfo|crunchbase|profile|directory|intelligence|market data|tracking|listing', re.I),
     {'database', 'filing', 'government'}),
    ('disclosures', re.compile(r'disclosure|documentation|document', re.I), {'own', 'filing', 'government'}),
]
SOURCE_SUBJECTS = {'own': ("The company's own site", "The company's own materials"), 'reviews': ('A review site', 'Review sites'),
                   'database': ('A business database', 'Business databases'), 'other': ('A report', 'Reports')}


def source_kind(item, company, domain):
    """What kind of source an evidence item is: court, government, filing, reviews, own, database or other."""
    where = f"{item['domain']} {item.get('url') or ''}"
    if COURT_SITE.search(where):
        return 'court'
    if FILING_SITE.search(where):
        return 'filing'
    if GOVERNMENT_SITE.search(item['domain']):
        return 'government'
    if item.get('review_kind'):
        return 'reviews'
    if self_description(item, company, domain):
        return 'own'
    return 'database' if DATABASE_SITE.search(item['domain']) else 'other'


def source_opening(sentence):
    """(opener, phrase, adverb, verb, rest) when a sentence opens with a noun phrase of at most six words ending on a record
    noun ("Court records", "Public business database entries") and its verb; the last such split wins, as a verb can also be
    a noun ("Commercial database records indicate"). None otherwise."""
    text = sentence.strip()
    opener = SOURCE_OPENER.match(text)
    words = (text[opener.end():] if opener else text).split(' ')
    best = None
    for i in range(min(6, len(words))):
        if not RECORD_NOUN.match(re.sub(r'[^\w-]', '', words[i])):
            continue
        j, adverb = i + 1, ''
        if j < len(words) and words[j].lower() in SOURCE_ADVERBS:
            adverb, j = words[j], j + 1
        # A "verb" followed by another is a noun of the phrase ("listing details confirm").
        if j < len(words) and words[j].lower() in SOURCE_VERBS and not (j + 1 < len(words) and words[j + 1].lower() in SOURCE_VERBS):
            best = (' '.join(words[:i + 1]), adverb, words[j], ' '.join(words[j + 1:]))
    if not best or not (opener or best[0][:1].isupper()) or NOT_A_SOURCE.search(best[0]):
        return None
    return ((opener.group(0) if opener else ''),) + best


def named_source(sentence, evidence, company, domain):
    """The sentence with its opening source phrase renamed when none of its cited items is of the kind the phrase names,
    else None."""
    opening = source_opening(sentence)
    cited = sorted({int(n) for group in CITATION.findall(sentence) for n in group.split(',')})
    items = [evidence[n] for n in cited if n in evidence]
    if not (opening and items):
        return None
    opener, phrase, adverb, verb, rest = opening
    # A phrase naming a cited site ("Glassdoor data", "Tracxn records") names it as it is.
    labels = {label for item in items for label in item['domain'].lower().split('.') if len(label) >= 5 and label not in ('platform', 'search')}
    if any(label in phrase.lower().replace(' ', '') for label in labels):
        return None
    allowed = next((kinds for _, words, kinds in SOURCE_CLASSES if words.search(phrase)), {'court', 'government', 'filing'})
    kinds = {source_kind(item, company, domain) for item in items}
    if kinds & allowed:
        return None
    one = kinds.pop() if len(kinds) == 1 else 'other'
    singular = verb.lower().endswith('s') and not verb.lower().endswith('ss')
    subject = SOURCE_SUBJECTS[one if one in SOURCE_SUBJECTS else 'other'][0 if singular else 1]
    if subject in ('A report', 'Reports') and verb.lower().startswith('report'):
        subject = 'A source' if singular else 'Sources'
    if opener:
        subject = subject[0].lower() + subject[1:]
    return f"{opener}{subject}{(' ' + adverb) if adverb else ''} {verb} {rest}".rstrip()


# This site named as if it were an outside source (the owner's catch, 2026-10-05: "a review that referenced
# jobsearchforgood.com as a source ... we should definitely block that since that's our own URL"): summaries citing our own
# pay measures wrote "according to data collected by JobSearchForGood [26]" (6 of 1,662 stored answers). It reads "this
# site" instead, as the pay rule's wording does.
OUR_SITE = re.compile(r"\b(?:the\s+)?(?:job\s*search\s*for\s*good|jsfg)(?:\.com)?(?:\s+(?:website|site|platform))?('s)?(?=\W|$)", re.I)


def our_site_unnamed(sentence):
    """The sentence with this site's name as a source read "this site", or None when it doesn't name it."""
    if not OUR_SITE.search(sentence):
        return None
    new = OUR_SITE.sub(lambda m: "this site's" if m.group(1) else 'this site', sentence)
    return new[0].upper() + new[1:] if new[:9] in ('this site', "this site'") else new


def named_sources(answer_text, prompt, name=''):
    """The answer with each summary sentence's opening source phrase named as its citations are, and this site never named
    as a source (our_site_unnamed): (text, [(old, new)])."""
    try:
        answer = json.loads(answer_text)
    except (TypeError, ValueError):
        return answer_text, []
    evidence = evidence_items(prompt)
    company, domain = own_site(prompt)
    changes = []
    for part, field in ANSWER_SUMMARIES.values():
        section = answer.get(part)
        text = (section or {}).get(field) if isinstance(section, dict) else None
        if not text:
            continue
        for sentence in sentences(text):
            ours = our_site_unnamed(sentence)
            if ours and sentence in text:
                text = text.replace(sentence, ours, 1)
                changes.append((sentence, ours))
                sentence = ours
            new = named_source(sentence, evidence, company or name, domain)
            if new and new != sentence and sentence in text:
                text = text.replace(sentence, new, 1)
                changes.append((sentence, new))
        section[field] = text
    return (json.dumps(answer, ensure_ascii=False) if changes else answer_text), changes


# ── Summaries cut too far ────────────────────────────────────────────────────────────────────────
# The user's ask (2026-10-02): State of Illinois's Org Health summary went from 117 words to 39 when the summary check
# dropped 4 of its 6 sentences. A summary that loses half its sentences or more, or is left under REWRITE_UNDER_WORDS, is
# written again from the same evidence (python/ai_batch.py), and the new sentences are checked as the first ones were.
REWRITE_UNDER_WORDS = 80
SUMMARY_TITLES = {'audit': 'Org Health', 'impact': 'impact', 'qualityOfLife': 'quality-of-life'}
REWRITE_PROMPT = """The {title} summary below, about the employer "{name}", lost sentences that the evidence they cite doesn't support,
and is now too short ({words} words). These were removed:
{removed}

Write the summary again: 5-7 sentences and 120-180 words, on its topic ({topic}). Keep every finding and every [n] citation
that remains. Add only on-topic detail that a numbered evidence item below states about this employer, citing it by its number
(1 to {count}) right after the claim it supports. Don't bring back what was removed, in these words or others. Where the
evidence has nothing more on this topic, say what the research did and didn't find, in plain words and without a citation
(e.g. "Web search found no reports of layoffs."); don't pad, don't give a verdict that no item states, and don't bring in other
topics. Never say a kind of matter wasn't found when an evidence item, or one of the employer's scorecard answers below (from
the same evidence), reports one. Follow these rules:

{rules}
## The employer's scorecard answers that report something
{findings}

## Summary
{summary}

{evidence}"""


# ── Copying ──────────────────────────────────────────────────────────────────────────────────────
# The owner's condition (2026-10-03) for using search snippets from sites whose terms don't allow our use: "make sure our
# llm isn't quoting pages directly & is summarizing + linking back to the original sources". A summary sentence sharing
# COPIED_WORDS or more words in a row with one evidence item (citation markers left out) copies it: on the 648 published
# answers, 98% of sentences shared under 8 and none quoted, but 8 answers had a sentence of 12 or more (an agency's mission
# statement, a company's self-description, a news sentence; experiments/2026-10-03_summary_quoting.ipynb).
COPIED_WORDS = 12
COPY_WORD = re.compile(r"[a-z0-9$%][a-z0-9$%.,'-]*")


def copy_words(text):
    text = CITATION.sub(' ', (text or '').lower())
    return [w.strip(".,'-") for w in COPY_WORD.findall(text) if w.strip(".,'-")]


def longest_copied(sentence, item_text):
    """(how many words in a row the sentence shares with the item, those words)."""
    s, item = copy_words(sentence), ' ' + ' '.join(copy_words(item_text)) + ' '
    best = (0, '')
    for i in range(len(s)):
        j = i
        while j < len(s) and f" {' '.join(s[i:j + 1])} " in item:
            j += 1
        if j - i > best[0]:
            best = (j - i, ' '.join(s[i:j]))
    return best


def copying(answer_text, prompt, min_words=COPIED_WORDS):
    """{score: [{'sentence', 'words', 'source', 'copied'}]} for the summary sentences that copy an evidence item.
    2026-10-31: each item's words are prepared once, and an item is measured in full only when some min_words-long window of the
    sentence occurs in it (a shorter run can never reach min_words, and the result keeps only runs of min_words or more). It
    re-tokenised the sentence for every item and the item for every sentence, then grew runs by repeated joins: 0.24 s of the 0.33 s
    of a section's dry check."""
    evidence = evidence_items(prompt)
    padded = {n: ' ' + ' '.join(copy_words(item.get('text', ''))) + ' ' for n, item in evidence.items()}
    data = json.loads(answer_text) if isinstance(answer_text, str) else (answer_text or {})
    out = {}
    for score, (part, field) in ANSWER_SUMMARIES.items():
        for sentence in sentences((data.get(part) or {}).get(field, '')):
            words = copy_words(sentence)
            if len(words) < min_words:
                continue
            windows = [' ' + ' '.join(words[i:i + min_words]) + ' ' for i in range(len(words) - min_words + 1)]
            candidates = [n for n, text in padded.items() if any(w in text for w in windows)]
            found = max(((longest_copied(sentence, evidence[n].get('text', '')), n) for n in candidates), default=((0, ''), None))
            (count, copied), n = found
            if count >= min_words:
                out.setdefault(score, []).append({'sentence': sentence, 'words': count, 'source': n, 'copied': copied})
    return out


OWN_WORDS_PROMPT = """The {title} summary below, about the employer "{name}", copies its sources' wording in these sentences:
{copied}

Write the summary again with those sentences in your own words. Keep every fact, finding, figure and [n] citation as it is;
change only the wording, and leave the other sentences as they are. Never copy more than a few words in a row from a source
and never quote one. Return the whole summary.

## Summary
{summary}"""


def own_words_request(name, score, summary, copied):
    lines = '\n'.join(f'- {c["sentence"][:400]} (copies "{c["copied"][:200]}" from source [{c["source"]}])' for c in copied)
    return OWN_WORDS_PROMPT.format(title=SUMMARY_TITLES[score], name=name, copied=lines, summary=summary)


def without_copying(summary, prompt, min_words=COPIED_WORDS):
    """The summary without the sentences that still copy an evidence item."""
    evidence = evidence_items(prompt)
    kept = []
    for sentence in sentences(summary):
        if max((longest_copied(sentence, item.get('text', ''))[0] for item in evidence.values()), default=0) < min_words:
            kept.append(sentence)
    return ' '.join(kept)


def cut_too_far(before_text, after_text, failures):
    """{score: (summary before, summary after, the claims removed from it)} for the summaries that dropping `failures` cut
    too far: half or more of their sentences gone, or fewer than REWRITE_UNDER_WORDS words left."""
    before, after = json.loads(before_text), json.loads(after_text)
    out = {}
    for score, (part, field) in ANSWER_SUMMARIES.items():
        removed = [claim for claim in failures if claim['kind'] == 'summary' and claim['score'] == score]
        if not removed:
            continue
        old, new = (before.get(part) or {}).get(field, ''), (after.get(part) or {}).get(field, '')
        if 2 * len(removed) >= len(sentences(old)) or scorecard.word_count(new) < REWRITE_UNDER_WORDS:
            out[score] = (old, new, removed)
    return out


def findings(answer_text, prompt):
    """The answer's scorecard answers that report something (after the citation gate: any cited answer other than its
    question's ordinary level, unknown or nothing found), in the prompt's own words: what a rewritten summary must not deny."""
    evidence = evidence_items(prompt)
    gated, _ = SC.gate(json.loads(answer_text).get('rubric') or {}, max(evidence, default=0),
                       {n: item['date'] for n, item in evidence.items() if item['date']})
    labels, lines = claim_labels(), []
    for score in ('audit', 'qualityOfLife', 'impact'):
        part = gated.get(score) or {}
        for key, value in part.items():
            source = part.get(f'{key}{SC.SOURCE_SUFFIX}')
            words = labels['questions'].get(key)
            if (not words or not isinstance(source, int) or not isinstance(value, str)
                    or value in ('unknown', 'none_found', 'none', SC.REFERENCE.get(key))):
                continue
            lines.append(f"- {words['label']}: {words['names'].get(value, value)} ({words['levels'].get(value, value)}) [{source}]")
    return lines


DENIAL_PROMPT = """An employer's scorecard reports these findings, each from a cited source:
{findings}

These sentences are from a summary about the same employer:
{sentences}

Which sentences say or imply that something wasn't found, or doesn't exist, when one of the findings reports it? A sentence
that rules out only something bigger than what a finding reports ("no major lawsuits" beside a minor one, "no mass layoffs"
beside a small round) doesn't count. Answer with the numbers of those sentences, or none."""
DENIAL_SCHEMA = {'type': 'OBJECT', 'properties': {'deny': {'type': 'ARRAY', 'items': {'type': 'INTEGER'}}}, 'required': ['deny']}


def denials(client, sentences_, reported, model=MODEL):
    """(the sentences that deny one of the reported findings, the call's cost): for a rewritten summary's new sentences
    that cite nothing (what the research didn't find), which the summary check can't check against a source."""
    if not sentences_ or not reported:
        return [], 0.0
    prompt = DENIAL_PROMPT.format(findings='\n'.join(reported), sentences='\n'.join(f'{i}. {s}' for i, s in enumerate(sentences_, 1)))
    answer = ea.ask(client, model, prompt, None, False, response_schema=DENIAL_SCHEMA, temperature=0)
    picked = json.loads(answer['text'], strict=False).get('deny') or []
    return [sentences_[i - 1] for i in picked if isinstance(i, int) and 1 <= i <= len(sentences_)], ea.call_cost({**answer, 'model': model}) or 0.0


def rewrite_request(employer_name, score, summary, removed, prompt, answer_text=None):
    """The prompt that writes a cut summary again from its answer's own evidence, its scorecard answers' findings and the
    prompt's legal rules."""
    base = prompt.split('\n' + RETRY_MARKER)[0].split("\n## A reviewer's note on an earlier answer")[0]
    start = base.find('## Research evidence')
    reasons = [f"- {claim['claim'][:300]} ({((claim.get('verdict') or {}).get('reason') or 'its source does not state it')[:200]})" for claim in removed]
    words = 0 if summary in EMPTIED_SUMMARIES.values() else scorecard.word_count(summary)
    reported = findings(answer_text, base) if answer_text else []
    return REWRITE_PROMPT.format(title=SUMMARY_TITLES[score], name=employer_name, words=words, removed='\n'.join(reasons),
                                 topic=scorecard.SUMMARY_TOPICS[score], count=max(evidence_items(base), default=0),
                                 rules=scorecard.legal_rules(base), findings='\n'.join(reported) or '(none)',
                                 summary='' if words == 0 else summary, evidence=base[start:].strip() if start >= 0 else '')


# ── The run ──────────────────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--employers', help='comma-separated employer keys (default: every scored employer)')
    parser.add_argument('--verify', action='store_true', help="have the model check each claim against its cited evidence (paid)")
    parser.add_argument('--max-cost', type=float, default=1.0, help='refuse to verify when the new checks would cost more (USD)')
    parser.add_argument('--severity', choices=['high', 'medium'], default='medium', help="'high': only accusations of wrongdoing or danger")
    args = parser.parse_args()

    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=30)
    keys = {k.strip().lower() for k in args.employers.split(',')} if args.employers else None
    labels = claim_labels()
    today = datetime.date.today()
    OUT.mkdir(exist_ok=True)
    cache_path = OUT / 'verdicts.jsonl'
    cache = {row['key']: row for row in map(json.loads, cache_path.read_text().splitlines())} if cache_path.exists() else {}

    found = []
    for employer in employers(db, keys):
        for claim in claims_for(employer, labels):
            if args.severity == 'high' and claim['severity'] != 'high':
                continue
            claim.update(employer=employer['name'], flags=free_checks(claim, employer['evidence'], today))
            found.append((employer, claim))
    print(f'{len(found)} intense claims about {len({e["key"] for e, _ in found})} employers '
          f'({sum(c["severity"] == "high" for _, c in found)} high); {sum(bool(c["flags"]) for _, c in found)} fail a free check')

    if args.verify:
        todo = [(e, c) for e, c in found if c['cited'] and any(n in e['evidence'] for n in c['cited'])]
        new = [(e, c) for e, c in todo if cache_key(e['name'], c['claim'], '\n'.join(
            f"[{n}] {e['evidence'][n]['domain']}{', ' + e['evidence'][n]['date'] if e['evidence'][n]['date'] else ''}: {e['evidence'][n]['text']}"
            for n in c['cited'] if n in e['evidence'])) not in cache]
        estimate = len(new) * PRICE_PER_CHECK
        print(f'Verifying {len(todo)} cited claims: {len(new)} not checked before, about ${estimate:.2f}')
        if estimate > args.max_cost:
            sys.exit(f'Stopping: about ${estimate:.2f} is over --max-cost ${args.max_cost:.2f} (narrow with --employers or --severity high)')
        from google import genai
        client = genai.Client(api_key=ea.read_api_key())
        for employer, claim in todo:
            try:
                claim['verdict'] = verify(client, employer['name'], claim, employer['evidence'], cache, cache_path)
            except ea.CreditsExhausted:
                sys.exit('Gemini credits are used up: stopping (the verdicts so far are cached)')

    # Flagged first: a failed free check or a verdict short of supported; then by severity.
    def flagged(claim):
        verdict = (claim.get('verdict') or {}).get('verdict')
        return bool(claim['flags']) or verdict in ('not_supported', 'wrong_entity', 'partly_supported')
    order = sorted(found, key=lambda ec: (not flagged(ec[1]), ec[1]['severity'] != 'high', ec[0]['name'], ec[1]['kind']))
    stamp = datetime.datetime.now().strftime('%Y-%m-%d-%H%M')
    with (OUT / f'{stamp}.jsonl').open('w') as out:
        for employer, claim in order:
            out.write(json.dumps({**claim, 'evidence': {n: employer['evidence'].get(n) for n in claim['cited']}}, ensure_ascii=False) + '\n')
    verdicts = [c.get('verdict', {}).get('verdict') for _, c in found if c.get('verdict')]
    lines = [f'# Intense-claim check {stamp}', '',
             f"{len(found)} claims about {len({e['key'] for e, _ in found})} employers; {sum(flagged(c) for _, c in found)} flagged.",
             '', 'Verdicts: ' + (', '.join(f'{v} {verdicts.count(v)}' for v in ('supported', 'partly_supported', 'not_supported', 'wrong_entity')) if verdicts else 'not verified (run with --verify)'),
             '', '| | Employer | Severity | Where | Claim | Cited | Checks | Verdict |', '|---|---|---|---|---|---|---|---|']
    for employer, claim in order:
        verdict = claim.get('verdict') or {}
        cited = ', '.join(f"[{n}] {employer['evidence'].get(n, {}).get('domain', '?')}" for n in claim['cited']) or '—'
        detail = verdict.get('verdict', '') + (f": {verdict.get('reason', '')}" if verdict else '')
        cell = lambda text: str(text).replace('|', '/').replace('\n', ' ')
        lines.append(f"| {'⚑' if flagged(claim) else ''} | {cell(employer['name'])} | {claim['severity']} | {claim['score']} {claim['kind']}: {cell(claim['key'])} "
                     f"| {cell(claim['claim'][:240])} | {cell(cited)} | {cell('; '.join(claim['flags']))} | {cell(detail)} |")
    (OUT / f'{stamp}.md').write_text('\n'.join(lines) + '\n')
    if verdicts:
        print('Verdicts: ' + ', '.join(f'{v} {verdicts.count(v)}' for v in ('supported', 'partly_supported', 'not_supported', 'wrong_entity')))
    print(f'Report: {OUT / f"{stamp}.md"}')


if __name__ == '__main__':
    main()
