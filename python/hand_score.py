"""Employer answers written by hand (by Claude, reading the evidence the pipeline gathers), recorded and applied as the
model's are: the owner, 2026-10-10, "manually score yourself according to the pipeline, every [employer] that hasn't been
scored using the new pipeline ... then go out & score every employer on the site using our evidence" (Gemini's credits are
out; earlier: "search & score yourself by hand").

The pipeline as `ai_batch.py send` runs it, with a person in the model's place:
- `prepare`: the research (ai_batch.Run.research: the search-first evidence, the deep searches, our pay measure, own data and
  filings, the tier and v11 impact searches), the prompt kept under ai_test_results/hand_score/ (a cache). An employer
  scored by an older pipeline (scorecard v10, v5) is asked again from its published role details; a new one comes from the
  server's queue (most open roles first).
- `view`: its evidence, compact (each item cut short), to read; the instructions are the main prompt's and the impact call's
  (`view --instructions` once).
- `add`: the hand answer in a compact form (below), checked (levels, cited items, copying), built into the main call's and
  the impact call's answers and merged (impact_call.merge), the code rules applied (the pay rule, own data, uncited
  not-found lines), and recorded in ai_batch_items (local_id hand-<date>, model claude-hand, the pipeline version): the
  server applies it within a minute. A large employer's answer, and one with the negative gate's gravest findings, is held
  whoever wrote it (9.100.2); a reviewing session releases it (`ai_batch.py release`, CLAUDE.md).

The compact form (fields not given take the level that means nothing found or ordinary: DEFAULTS):

    loc: City, Region, Country
    audit: id=verified@3 hist=over size=large fin=strong@29 aud=some@12 legal=serious@51 grav=harm status=settled pat=isolated ...
    qol: rate=3.7 rec=69 ceo=74 nsrc=66 sent=positive@66 ben=standard@66 wlb=busy@66 treat=mixed@66
    impact: type=medical_devices@1 harm=none env=none harmful=none
    medals: essential_needs=bronze@12"essential goods it makes" reach=bronze@12"over 100 countries"
    helped: 12400 people@12"patients treated in 2025"       (internal: people a year its people-serving work reaches; or unknown, none)
    x: purpose_manufacturing_or_industrial=clean@4        (the layer's hand-read level for its kind of work, cited)
    tags: unionised@9
    complain: low_pay@66 long_hours@66
    praise: good_benefits@66
    ## audit
    The organisation summary...
    ## impact
    The Impact summary...
    ## qol
    The quality-of-life summary...

    python3 python/hand_score.py levels                       # every question, level, default, medal and type question
    python3 python/hand_score.py next --who NAME              # claim the next employer and print its evidence
    python3 python/hand_score.py view KEY [--items 3,14 --chars 900] [--local-id ID] [--instructions]   # a model answer: its own prompt's items
    python3 python/hand_score.py search KEY "query" ["query" ...] [--basic] --session S   # your own searches (budgeted by role: guardrails.md)
    python3 python/hand_score.py add KEY FILE --who NAME --session S [--note "what was checked"] [--dry-run]
    python3 python/hand_score.py status
    python3 python/hand_score.py helped [--who NAME]           # the people-helped lines on record (internal) and who lacks one
    python3 python/hand_score.py prepare --old | --next 50 --max-spend 2 | "key" ...

The whole workflow, for a new reader: howToGradeEvidenceBased.md section 0.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import collections
import contextlib
import datetime
import hashlib
import json
import os
import re
import sys
import threading
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ai_batch as ab  # noqa: E402
import coordinator_auth  # noqa: E402  (2026-10-27: the coordinator's token and log)
import audits  # noqa: E402  (2026-10-27: random audits and the hold-all rate)
import claim_check  # noqa: E402
import item_rules  # noqa: E402  (9.127.0: DPA and accolade word rules, scoringGuide 10.80)
import impact_call  # noqa: E402
import hand_questions  # noqa: E402
import own_data  # noqa: E402
import product_kinds  # noqa: E402
import chips as chips_mod  # noqa: E402
import type_facts  # noqa: E402
import scorecard_v11 as v11  # noqa: E402

WORK = ab.BATCH_DIR / 'hand_score'
PROMPTS = WORK / 'prompts'
TRACKED = HERE / 'experiments' / 'hand_answers' / 'pipeline_hand.jsonl'   # the answers as written (tracked: the work)
SCHEMA_FILE = ab.SERVER_DIR / 'prompts' / 'company_ai_v8' / 'schema.json'
TEMPLATE_FILE = ab.SERVER_DIR / 'prompts' / 'company_ai_v8' / 'prompt.txt'
# The scorecard's top levels (8.26.0-8.33.0's tiers and v11's governance levels), in hand answers since 9.30.0. The model
# pipeline asks them in its own tier call (top_tiers.py), so the main call's schema, which this tool reads its levels from,
# leaves them out: until 9.30.0 no hand answer could hold one (35 of 538 model answers did, 0 of 1,813 hand answers; 52644d,
# 2026-10-11). `add` takes them from the live scorecard with the tier call's safeguards: the levels
# scorecard.INDEPENDENT_ONLY names need an outside item (build refuses the employer's own page, job ad or press release),
# and the own-data rules lower a top level on a record as they lower `none_found` (completeness). The hand layer reads each
# as its question's best ordinary level and adds the scorecard's own points (1ac597, b96dd0bfe).
TOP_LEVELS_ON = True
# 9.128.1 (scoringGuide 10.81): the programme medals that need a stated count for a level above Baseline.
COUNT_MEDALS = ('essential_needs', 'affordable_access', 'customers_empowered', 'quality_outcomes')
SUPPORT_REFUSES = True   # 9.128.0: the support-span check (hand_claim_checks.support_problems) refuses at add; coordinator 2026-10-27: on for dry batch 2 to measure real workers (False warns)
LIVE_SCORECARD_FILE = ab.SERVER_DIR / 'prompts' / 'company_ai_v8' / 'scorecard.json'
MODEL = 'claude-hand'
# coordinator 2026-10-26: spot check found 37.5% of published-at-add answers wrong. Every worker hand answer is HELD for review
# at add (no publish at add) until a fresh sample shows under 10% wrong; the employer keeps its previous live answer meanwhile.
# 2026-10-27 (the owner: "random audits chosen by code", "hold every new answer until a sample is under 10% wrong"): None lets the
# data decide (audits.hold_all_state: ON while the rolling error rate of the last 50 audits is at least hold_all_error_rate, or
# fewer than 30 audits exist). True or False is the coordinator's override (the flag the owner can set by hand).
# 2026-10-28 (the owner: "failure rate is *after* the multiple review passes"): the review passes are part of the pipeline, so every
# hand answer is held for them, whatever the rolling audit rate (it fell to 4% and had turned hold-all off, so 21 answers of rr-lane111..115
# went live with no review); the failure line is measured on a sample after both passes (run_report --quality)
HOLD_ALL_HAND_ANSWERS = True

ALIASES = {
    'audit': {'id': 'identity', 'hist': 'operating_history', 'size': 'organisation_size', 'fin': 'financial_health',
              'aud': 'third_party_auditing', 'prod': 'product_service_health', 'lay': 'layoffs', 'legal': 'legal_severity',
              'grav': 'allegation_gravity', 'status': 'legal_status', 'pat': 'legal_pattern', 'workers': 'worker_protection',
              'post': 'posting_legitimacy', 'gov': 'governance', 'lead': 'leadership', 'enf': 'regulatory_enforcement',
              'press': 'public_controversies', 'breach': 'data_breaches', 'owners': 'ownership_changes', 'hiring': 'hiring_model',
              'own': 'ownership_structure'},
    'qualityOfLife': {'rate': 'review_rating', 'wlbr': 'rating_work_life_balance', 'payr': 'rating_pay_benefits',
                      'secr': 'rating_job_security', 'mgmtr': 'rating_management', 'cultr': 'rating_culture', 'carr': 'rating_career',
                      'rec': 'recommend_pct', 'ceo': 'ceo_approval_pct', 'nsrc': 'review_numbers_source', 'sent': 'overall_sentiment',
                      'subsrc': 'sub_ratings_source',   # 9.92.0: the category ratings' own page, when the most-reviewed page states none
                      'comp': 'compensation', 'ben': 'benefits', 'wlb': 'work_life_balance', 'free': 'job_freedom',
                      'career': 'career_growth', 'treat': 'treatment', 'safety': 'physical_safety', 'interview': 'interview_experience'},
    'impact': {'harm': 'harm_to_people_served', 'env': 'environment', 'harmful': 'harmful_business', 'type': 'organisation_type'},
}
DEFAULTS = {
    'audit': {'identity': 'consistent', 'operating_history': 'unknown', 'organisation_size': 'unknown', 'financial_health': 'stable',
              'third_party_auditing': 'none_found', 'product_service_health': 'normal', 'layoffs': 'none_found',
              'legal_severity': 'none_found', 'allegation_gravity': 'unknown', 'legal_status': 'no_issue', 'legal_pattern': 'none',
              'worker_protection': 'none_found', 'posting_legitimacy': 'consistent', 'governance': 'unknown', 'leadership': 'steady',
              'regulatory_enforcement': 'none_found', 'public_controversies': 'none_found', 'data_breaches': 'none_found',
              'ownership_changes': 'unknown', 'hiring_model': 'normal', 'ownership_structure': 'unknown'},
    'qualityOfLife': {'overall_sentiment': 'unknown', 'compensation': 'unknown', 'benefits': 'unknown', 'work_life_balance': 'unknown',
                      'job_freedom': 'some', 'career_growth': 'some', 'treatment': 'unknown', 'physical_safety': 'unknown',
                      'interview_experience': 'unknown'},
    'impact': {'harm_to_people_served': 'none_found', 'environment': 'none_found', 'harmful_business': 'none', 'organisation_type': 'other'},
}
NUMBERS = {'review_rating', 'rating_work_life_balance', 'rating_pay_benefits', 'rating_job_security', 'rating_management',
           'rating_culture', 'rating_career', 'recommend_pct', 'ceo_approval_pct'}
LAYER_FIELDS = ('staffing_placement', 'worker_pathways', 'agency_standing', 'product_purpose', 'purpose_customers', 'purpose_hospital_or_health_system',
                'purpose_manufacturing_or_industrial', 'purpose_construction_or_real_estate', 'purpose_consumer_products',
                'purpose_military_or_defence', 'purpose_insurer', 'purpose_university_or_college',
                'purpose_investment_or_financial_services', 'purpose_logistics_or_transport', 'purpose_hospitality_or_travel',
                'purpose_retail_or_grocery', 'purpose_professional_services', 'matter_tie', 'entity_kind',
                # 9.35.0: a product tier list for every other type (product_kinds.py), and two questions asked of every employer.
                *(product_kinds.field(t) for t in product_kinds.PRODUCTS), 'job_kind', 'labour_relations', 'depth_of_need',
                *type_facts.x_levels())   # 9.42.0


def slug(key):
    return re.sub(r'[^a-z0-9]+', '-', key.lower()).strip('-')[:60] + '-' + hashlib.sha1(key.encode()).hexdigest()[:8]


def work_file(key):
    return PROMPTS / f'{slug(key)}.json'


def hand_local_id(key):
    """The local_id of the key's latest hand answer on record ('' when none)."""
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    try:
        row = db.execute("SELECT local_id FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND local_id LIKE 'hand-%' "
                         "AND answer IS NOT NULL ORDER BY answered_at_ms DESC LIMIT 1", (key,)).fetchone()
    finally:
        db.close()
    return row[0] if row else ''


def view_prompt(key, local_id=''):
    """(prompt, header) for `view`: the hand evidence pack, the one `add` and `update` validate against (2026-10-26: view showed a
    MODEL answer's own stored prompt whenever the key had one, so workers cited item numbers of another list: LDS [151] was not
    in the pack). `--local-id` still shows a model answer's stored prompt, for reading only: its numbers are not the pack's."""
    if local_id:
        db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
        try:
            row = db.execute("SELECT prompt, employer_name, pipeline_version FROM ai_batch_items WHERE task = 'company-ai' AND key = ? "
                             "AND local_id = ? AND answer IS NOT NULL", (key, local_id)).fetchone()
        finally:
            db.close()
        if row is None:
            raise SystemExit(f'{key}: no answer {local_id!r} (view lists none with --local-id; see the answers on record)')
        return row[0], (f"# {row[1] or key} ({key})\n# pack: a MODEL answer's own stored prompt ({local_id}, {row[2] or 'no version'}); "
                        f"NOT the pack add validates against: its item numbers are not the hand pack's")
    work = load_work(key)
    large = ' LARGE ' + json.dumps(work['large']) if work.get('large') else ''
    return work['prompt'], (f"# {work['name']} ({key}){large}\n# pack: the hand evidence pack, the one add and update "
                            f"validate against; the key's latest hand answer: {hand_local_id(key) or 'none yet'}")


def load_work(key):
    f = work_file(key)
    if not f.exists():
        raise SystemExit(f'{key}: not prepared (hand_score.py prepare).')
    return json.loads(f.read_text())


def add_problems(key, compact, note='', staff=0):
    """The problems `add` would refuse this compact for, as its lines ([] when it passes). The checks are record()'s: build with
    require_helped and require_chips, the size an update carries from the answer it replaces, and the chips an update derives
    when absent. Nothing is written (2026-10-26: update and update-check ran fewer checks than add, so 17 updates passed and then
    failed at add)."""
    work = load_work(key)
    prompt = without_items(work['prompt'], notme_numbers(compact)[0])
    update = (note or '').strip().lower().startswith('update')
    with deriving_chips_when(update):
        db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
        try:
            earlier = 0 if staff else previous_staff(db, key)
        finally:
            db.close()
        sizes = ([earlier] if earlier and update else []) + [staff]
        problems = []
        for size in sizes:
            try:
                build(key, compact, prompt, require_helped=True, staff=size, require_chips=True)
                return []
            except SystemExit as e:
                problems = [x.strip() for x in str(e).split('\n')[1:] if x.strip()] or [str(e)]
        return problems


def pack_check(keys):
    """Dry: for each key, whether every item its latest hand answer cites (@N in its head lines, [N] in its summaries) is in the
    pack `add` validates against. A missing item means the answer was cited against another pack (2026-10-26)."""
    sys.path.insert(0, str(HERE / 'experiments' / 'version_align_2026_10_24'))
    import census
    import claim_check
    bad = 0
    for key in keys:
        lid = hand_local_id(key)
        if not lid:
            print(f'{key}: no hand answer on record')
            continue
        comp = census.tracked_compacts({(lid, key)}).get((lid, key))
        if not comp:
            print(f'{key}: {lid}: no compact kept (its citations cannot be checked)')
            continue
        try:
            work = load_work(key)
        except SystemExit as e:
            print(f'{key}: {e}')
            continue
        notme = notme_numbers(comp)[0]
        pack = claim_check.evidence_items(without_items(work['prompt'], notme))
        head, _, summaries = comp.partition('\n## ')
        cited = ({int(n) for n in re.findall(r'@(\d+)', head)} | {int(n) for n in re.findall(r'\[(\d+)\]', summaries)}) - notme - {0}
        missing = sorted(cited - set(pack))
        bad += bool(missing)
        verdict = (f"MISSING {', '.join(map(str, missing))}: not in the pack add validates against (cited against another pack?)"
                   if missing else 'ok')
        print(f'{key}: {lid}: {verdict} [cites {len(cited)} items; the pack has {len(pack)}]')
    print(f'{bad} of {len(keys)} keys cite items their pack does not hold')


# ── The rubric's levels and which need a cited item (the prompt's † marks) ─────────────────────────────────────────────────
def top_levels(enums):
    """{(part, question): [the live scorecard's levels ranked above every level the main schema offers, best first]}."""
    live = json.loads(LIVE_SCORECARD_FILE.read_text())
    out = {}
    for part, questions in live['questions'].items():
        for question in questions:
            have = enums.get((part, question['key']))
            if have is None or question.get('kind') == 'medal':
                continue
            goodness = {level['name']: level.get('goodness') or 0 for level in question['levels']}
            best = max((goodness.get(name, 0) for name in have), default=0)
            extra = [level['name'] for level in question['levels'] if level['name'] not in have and goodness[level['name']] > best]
            if extra:
                out[(part, question['key'])] = extra
    return out


def schema_enums(tops=None):
    """The main schema's questions and levels; with the scorecard's top levels first when TOP_LEVELS_ON (tops=False: without)."""
    schema = json.loads(SCHEMA_FILE.read_text())
    rubric = schema['properties']['rubric']['properties']
    out = {}
    for part in ('audit', 'qualityOfLife', 'impact'):
        for key, spec in rubric[part]['properties'].items():
            if 'enum' in spec:
                out[(part, key)] = spec['enum']
    lists = {}
    for key in ('complaint_themes', 'praise_themes'):
        items = rubric['qualityOfLife']['properties'][key]['items']['properties']['item']
        lists[key] = items.get('enum', [])
    tags = rubric['tags']['items']['properties']['tag'].get('enum', []) if 'tags' in rubric else []
    if TOP_LEVELS_ON if tops is None else tops:
        for question, extra in top_levels(out).items():
            out[question] = extra + list(out[question])
    return out, lists, tags


def daggered():
    """{question: {levels marked †}} from the main prompt's rubric."""
    text = TEMPLATE_FILE.read_text()
    out = {}
    for line in text.split('\n'):
        m = re.match(r'- `([a-z_]+)`:', line)
        if m:
            out[m.group(1)] = set(re.findall(r'`([a-z0-9_]+)`†', line))
    return out


_LIVE_LEVELS = None


def live_medal_levels(key):
    """The levels the live exported scorecard holds for a medal question (all levels if it isn't a medal question there)."""
    global _LIVE_LEVELS
    if _LIVE_LEVELS is None:
        config = json.loads((ab.SERVER_DIR / 'prompts' / 'company_ai_v8' / 'scorecard.json').read_text())
        _LIVE_LEVELS = {q['key']: {l['name'] for l in q['levels']} for q in config.get('medals', {}).get('questions', [])}
    return _LIVE_LEVELS.get(key)


# 2.1.0-prep (packets.dry_report, `add --dry-run --all-problems`): while a list is set here, resolve() records its refusal in the list and
# returns the value, so build goes on and reports every problem at once; unset (the default), resolve stops the check as it always did.
# 2026-10-30: kept per THREAD (collecting_problems() below), not as a bare module global that packets.py set directly
# (hs.COLLECT_PROBLEMS = [] / = None) -- that external-module write needs no 'global' keyword, so it was invisible to a
# grep of this file for 'global', and under the daemon's shared threads one caller's collected list could be read or wiped
# by an unrelated concurrent call (found auditing this module for the same daemon safety work as DERIVE_CHIPS_WHEN_ABSENT).
COLLECT_PROBLEMS = None
_collect_problems_local = threading.local()


def _collect_problems():
    """The calling thread's problem-collector list, or None (meaning resolve() raises as normal)."""
    return getattr(_collect_problems_local, 'value', COLLECT_PROBLEMS)


@contextlib.contextmanager
def collecting_problems():
    """Collects every resolve() problem instead of raising at the first one, for THIS THREAD ONLY, for the life of the
    block (packets.dry_report/section_dry_report: 'add --dry-run --all-problems'). Yields the list, built up as the
    block runs; restores the thread's prior state after, even on an exception."""
    had_override = hasattr(_collect_problems_local, 'value')
    saved = getattr(_collect_problems_local, 'value', None)
    collected = []
    _collect_problems_local.value = collected
    try:
        yield collected
    finally:
        if had_override:
            _collect_problems_local.value = saved
        else:
            del _collect_problems_local.value


def resolve(value, allowed, what):
    if value in allowed:
        return value
    hits = [a for a in allowed if a.startswith(value)]
    if len(hits) == 1:
        return hits[0]
    message = f'{what}: "{value}" is none of {allowed}' if not hits else f'{what}: "{value}" could be {hits}'
    collected = _collect_problems()
    if collected is not None:
        collected.append(message)
        return value
    raise SystemExit(message)


# ── Reading ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
JOB_AD = re.compile(r'Job Application for|\bis hiring\b|\bhiring\b.*\bJob\b|Jobs? (?:and|&) Careers|Careers \d{4}|Jobs?, Employment|'
                    r'open roles|Apply for this Job|Back to jobs|Job Description|career page|\bJobs in\b|- (?:Registered Nurse|Certified|'
                    r'Weekend|Home Health|Clinical)|\(source: ', re.I)
JOB_HOSTS = ('jobs.lever.co', 'job-boards.greenhouse.io', 'boards.greenhouse.io', 'recruiting.paylocity.com', 'tealhq.com', 'nyjobzone.org',
             'jobleads.com', 'myworkdayjobs.com', 'applicora.com', 'reqhunt.com', 'scoutify.com', 'jobs.ashbyhq.com', 'icims.com',
             'smartrecruiters.com', 'ultipro.com', 'workable.com', 'bamboohr.com', 'jazzhr.com', 'talentify', 'ziprecruiter.com/c/',
             'simplyhired.com', 'builtin.com/job', 'careerbuilder', 'monster.com', 'snagajob', 'adzuna', 'jooble', 'talent.com')
NAV = re.compile(r'\*\s*(?:Home|Company reviews|Find salaries|Sign in|Sign up|Log ?In|Post Job|Employers|Jobs|Companies|Salaries|'
                 r'Community|For Employers|Notifications|Close)\b|Skip to (?:main )?content|Start of main content|1 new update|🇺🇸 En|'
                 r'Toggle navigation|Search Tips|Advanced Filters|Breadcrumb|Add a review|Is this your company\?')
DIRECTORY = ('rocketreach', 'datanyze', 'signalhire', 'zoominfo', 'crunchbase', 'cbinsights', 'tracxn', 'linkedin', 'theorg.com',
             'npidb', 'bbb.org', 'dnb.com', 'owler', 'craft.co', 'leadiq', 'apollo.io', 'pitchbook', 'growjo', 'contactout', 'lusha',
             'wegamans', 'kiwi.itspektar', 'instagram', 'facebook', 'twitter', 'x.com', 'youtube', 'tiktok', 'pinterest')
HOT = re.compile(r'lawsuit|class action|settle|\bfine[ds]?\b|penalt|violation|citation|OSHA|\bEPA\b|\bsued\b|\bv\.\s|\bvs\.|indict|convict|'
                 r'guilty|fraud|death|died|killed|fatal|abuse|neglect|harass|discriminat|layoff|\bWARN\b|breach|recall|investigat|'
                 r'consent order|\bstrike|\bunion|warning letter|sanction|bankrupt|scandal|criminal', re.I)
GRAVE = re.compile(r'\b(?:died|killed|fatal(?:ity|ly)?|death|deaths|dead|abuse[ds]?|sexual|manslaughter|homicide|trafficking|'
                   r'criminal charges?|convicted|pleaded guilty|amputat\w*|hospitali[sz]ed)\b', re.I)
PENALTY = re.compile(r'(?:Current )?Penalty \| \$[\d,]+|\$[\d,.]+ (?:million|billion|settlement|penalty|fine)', re.I)
FACTS = [(re.compile(p, re.I), label) for p, label in (
    (r'(?<![\d.])([1-5]\.\d)\s*(?:★|out of 5|stars?\b|based on|\(\s*\d+|rating)', 'rating {}'),
    (r'(?:Rating|Calificación|reviews)\s*(?:overview\s*)?([1-5]\.\d)\b', 'rating {}'),
    (r'(\d{1,3})% would recommend', '{}% recommend'),
    (r'(\d{1,3})% (?:CEO approval|approve of CEO)', 'CEO {}%'),
    (r'(\d[\d,]*) (?:total )?reviews', '{} reviews'),
    (r'(?:Founded|Founded In|founded in)\s*(\d{4})', 'founded {}'),
    (r'(\d[\d,]* (?:to|-) \d[\d,]*|\d[\d,]*\+?) (?:Employees|employees)', '{} employees'),
    (r'Revenue\s*\|?\s*(\$[\d.,]+ ?(?:[MBK]|million|billion)?)', 'revenue {}'),
    (r'(\d[\d,]*) (?:open roles|open positions|roles open)', '{} open roles'))]


def item_facts(text):
    found = []
    for rx, label in FACTS:
        for m in rx.finditer(text):
            fact = label.format(m.group(1))
            if fact not in found:
                found.append(fact)
            if len(found) > 8:
                break
    return found


def compact_view(prompt, chars=110, hot_chars=280):
    """The role block, then the evidence by section: job ads collapsed to one line, repeated titles dropped, navigation text cut,
    items with a legal, safety or layoff word kept to `hot_chars`, the rest to `chars`; a facts line (ratings, size, founding)
    pulled from each item's full text. URLs left out."""
    role = re.search(r'## Role Details\n(.*?)(?:\n\n|$)', prompt, re.S)
    out = [role.group(1).strip() if role else '']
    at = prompt.find('## Research evidence')
    section, seen, titles, ads, facts, bodies = '', set(), set(), [], [], {}
    for line in prompt[at:].split('\n') if at >= 0 else []:
        if line.startswith('### '):
            section = line[4:].strip()
            out.append(f'## {section}')
            continue
        m = re.match(r'^\[(\d+)\]\s+(.*)$', line)
        if not m:
            if line.strip() and not line.startswith('## ') and section.startswith("This site's measures") and not line.strip().startswith('These items'):
                out.append('  ' + line.strip()[:chars])
            continue
        n, rest = m.group(1), re.sub(r'\s*<https?://[^>]+>\s*$', '', m.group(2))
        if n in seen:
            continue
        seen.add(n)
        head, _, text = rest.partition(' — ')
        host = head.split(':')[0].split(',')[0].strip()
        if any(h in head for h in JOB_HOSTS) or JOB_AD.search(head):
            ads.append(n)
            continue
        title = re.sub(r'\W+', ' ', head.split(':', 1)[-1]).strip().lower()[:60]
        if title in titles and not HOT.search(text):
            continue
        titles.add(title)
        f = item_facts(text)
        if f:
            facts.append(f'[{n}] ' + ', '.join(f))
        if any(d in host for d in DIRECTORY) and not HOT.search(text):
            out.append(f'[{n}] {head[:90]}')
            continue
        text = re.sub(r'\s+', ' ', NAV.sub(' ', text)).strip()
        # The same page body under another title (a careers site's boilerplate on every role page) is shown once.
        body = re.sub(r'\W+', ' ', text[:160]).lower()
        if len(body) >= 40 and body in bodies and not HOT.search(text) and not section.startswith(("This site's", 'Public records')):
            out.append(f'[{n}] {head[:90]} (same text as [{bodies[body]}])')
            continue
        bodies.setdefault(body, n)
        shown = text[:hot_chars if HOT.search(text[:600]) else chars]
        # A grave word past the cut is shown in its sentence (OSHA abstracts put the death after the inspection header).
        g = GRAVE.search(text, len(shown))
        cut = len(shown)
        if g:
            shown += f' …{text[max(cut, g.start() - 120):g.end() + 160]}'
        p_ = PENALTY.search(text, cut)
        if p_ and (g or 'osha' in host or HOT.search(text[:600])):
            shown += f' …{text[p_.start():p_.end() + 60]}'
        out.append(f'[{n}] {head}: {shown}')
    if ads:
        out.append(f'## Job ads ({len(ads)}): ' + ','.join(ads))
    if facts:
        out.append('## Facts\n' + '\n'.join(facts))
    return '\n'.join(out)

VIEW_HEADER = "Every item below is printed whole; cite only what an item's own text states."


def cited_numbers(text):
    """The evidence item numbers a line or sentence cites: `@N` in a token, `[N]` in a sentence (0 is never an item)."""
    return sorted({int(n) for n in re.findall(r'@(\d+)', text) + re.findall(r'\[(\d+)\]', text)} - {0})


def whole_view(prompt):
    """The role block, then every evidence item printed whole (2026-10-26: 110-character previews made workers cite claims their
    item doesn't state, about 40% of answers in the spot checks). An item's wrapped lines are joined to it; its URL is left out.
    Preamble and 'nothing found' lines stay as they are. The facts line (ratings, size, founding) is pulled from the items' text."""
    role = re.search(r'## Role Details\n(.*?)(?:\n\n|$)', prompt, re.S)
    out = [role.group(1).strip() if role else '']
    at = prompt.find('## Research evidence')
    facts, current = [], None
    for line in prompt[at:].split('\n') if at >= 0 else []:
        if line.startswith('### '):
            current = None
            out.append(f'## {line[4:].strip()}')
            continue
        if line.startswith('## ') or not line.strip():
            continue
        m = re.match(r'^\[(\d+)\]\s+(.*)$', line)
        if m:
            rest = re.sub(r'\s*<https?://[^>]+>\s*$', '', m.group(2))
            out.append(f'[{m.group(1)}] ' + ' '.join(rest.split()))
            current = len(out) - 1
            f = item_facts(rest.partition(' — ')[2])
            if f:
                facts.append(f'[{m.group(1)}] ' + ', '.join(f))
            continue
        if current is not None:
            out[current] += ' ' + ' '.join(re.sub(r'\s*<https?://[^>]+>\s*$', '', line).split())   # a wrapped line of the item above
        else:
            out.append('  ' + line.strip())
    if facts:
        out.append('## Facts\n' + '\n'.join(facts))
    return '\n'.join(out)


# ── The answer ────────────────────────────────────────────────────────────────────────────────────────────────────────────
TOKEN = re.compile(r'([a-z_]+)=([a-z0-9_.\-]+)(?:@(\d+))?(?:"([^"]*)")?')
ITEM = re.compile(r'([a-z_]+)@(\d+)')


# 2026-10-27 (rr-lane51..55): the section manual asks for "one summary sentence per line, numbered S1, S2, ...", and nothing took the
# numbers off: 273 stored hand answers (72 live) showed "S1 ... S2 ..." in their summaries. A block whose first line is labelled S1 has
# its line labels dropped; a citation written first ("S1 [2] The fund ...") goes to the sentence's end.
SENTENCE_LABEL = re.compile(r'^S(\d{1,2})(?::|\.|\s)\s*')
LEADING_CITE = re.compile(r'^((?:\[\d+(?:\s*[,;]\s*\d+)*\]\s*)+)(?![\[\s])(.+?)([.!?]?)$')


# 2026-10-27 (rr-lane81: Prysmian's qol and Shepherd of the Valley's audit writers failed twice): a citation written after the full stop
# ("... to a friend. [15]") is read by the sentence split as the start of the next sentence, so every check, and the support-sync `add` runs,
# paired each sentence with the line before's item. It goes before the stop.
CITE_AFTER_STOP = re.compile(r'^(.*?\S)\s*([.!?])\s+((?:\[\d+(?:\s*[,;\u2013-]\s*\d+)*\]\s*)+)$')


def cite_inside(line):
    m = CITE_AFTER_STOP.match(line.rstrip())
    return f'{m.group(1)} {m.group(3).strip()}{m.group(2)}' if m else line


def unlabel(lines):
    """A summary block's lines with their S# labels dropped (when its first line is labelled: from S1, or two or more rising labels),
    and a leading citation moved to the end of its sentence."""
    numbers = [int(m.group(1)) for m in (SENTENCE_LABEL.match(line.strip()) for line in lines if line.strip()) if m]
    first = next((line for line in lines if line.strip()), '')
    # labelled from S1, or (one numbering across the three summaries: qol from S14) two or more rising labels; "S3 Group ..." alone is a name
    if not SENTENCE_LABEL.match(first.strip()) or not (numbers[0] == 1 or (len(numbers) >= 2 and numbers == sorted(set(numbers)))):
        return lines
    out = []
    for line in lines:
        stripped = SENTENCE_LABEL.sub('', line.strip(), count=1) if SENTENCE_LABEL.match(line.strip()) else line
        c = LEADING_CITE.match(stripped.strip())
        out.append(f'{c.group(2)} {c.group(1).replace(" ", "")}{c.group(3)}' if c and c.group(2) else stripped)
    return out


def normalize_layout(text):
    """(text, [what changed]) for a written answer file (2026-10-27: 2,000 of rr-lane51..55's section dry-check problems were layout,
    not content): `support:` lines written among the summary sentences go up to the head, before the first `## ` heading, and the
    summary lines lose their S# labels (unlabel). Nothing else changes."""
    lines = text.split('\n')
    first = next((i for i, line in enumerate(lines) if line.startswith('## ')), None)
    if first is None:
        return text, []
    head, body = lines[:first], lines[first:]
    moved = [line.strip() for line in body if line.strip().startswith('support:')]
    body = [line for line in body if not line.strip().startswith('support:')]
    blocks, current = [], []
    for line in body:
        if line.startswith('## ') and current:
            blocks.append(current)
            current = []
        current.append(line)
    if current:
        blocks.append(current)
    new_body = []
    labelled = 0
    for block in blocks:
        rest = [cite_inside(line) for line in unlabel(block[1:])]
        labelled += sum(1 for a, b in zip(block[1:], rest) if a != b)
        new_body += [block[0]] + rest
    while head and not head[-1].strip():
        head.pop()
    out = '\n'.join(head + moved + new_body)
    if text.endswith('\n') and not out.endswith('\n'):
        out += '\n'
    changes = ([f'{len(moved)} support line(s) moved up from the summaries to the head'] if moved else []) + \
              ([f'{labelled} summary line(s) put right (S# label, or a citation moved before the full stop)'] if labelled else [])
    return (out, changes) if changes else (text, [])


def type_from_purpose(text):
    """(text, [what changed]): an answer whose `x:` line answers one type's purpose question (`purpose_retail_or_grocery=...@7`) and
    whose impact line gives no `type=` gets `type=retail_or_grocery@7`, the item that answer cites (2026-10-27, rr-lane61..65: 80 dry
    checks refused "the impact line gives no type=" beside that type's own purpose answer). Anything else is left for the check."""
    import scorecard_v11
    head, sep, body = text.partition('\n## ')
    lines = head.split('\n')
    if any(line.startswith('impact:') and re.search(r'(?<![a-z_])type=', line) for line in lines):
        return text, []
    found = {(m.group(1), m.group(2)) for line in lines if line.startswith('x:')
             for m in re.finditer(r'(?<![a-z_])purpose_([a-z_]+)=[a-z_]+@(\d+)', line)}
    types = {t for t, _n in found}
    known = {name for name, *_ in scorecard_v11.ORG_TYPES} - {'other'}
    if len(types) != 1 or not types <= known:
        return text, []
    org_type, n = sorted(found)[0]
    hit = next((i for i, line in enumerate(lines) if line.startswith('impact:')), None)
    if hit is None:
        at = next((i for i, line in enumerate(lines) if line.startswith('x:')), len(lines))
        lines.insert(at, f'impact: type={org_type}@{n}')
    else:
        lines[hit] = lines[hit].rstrip() + f' type={org_type}@{n}'
    return '\n'.join(lines) + sep + body, [f'type={org_type}@{n} added from its purpose_{org_type} answer']


def parse_compact(text):
    head, _, body = text.partition('\n## ')
    summaries = {}
    for block in ('## ' + body).split('\n## ')[0:] if body else []:
        name, _, rest = block.lstrip('# ').partition('\n')
        summaries[name.strip()] = ' '.join(' '.join(cite_inside(line) for line in unlabel(rest.split('\n'))).split())
    fields = {}
    for line in head.split('\n'):
        if ':' not in line or not line.strip():
            continue
        tag, _, rest = line.partition(':')
        fields.setdefault(tag.strip(), []).append(rest.strip())
    return fields, summaries


def sync_support(text):
    """2026-10-27 (the owner's 20-cent line; lane 3: a writer's first draft had 62 problems, about 50 of them support lines numbered for
    a sentence that does not cite their item, after the sentences moved): (new text, moves). A support line whose sentence does not cite
    its item is moved to a sentence that does cite it and has no support line for it yet; of several, the one sharing the most words with
    the excerpt, then the nearest. Nothing else changes: no excerpt is written, copied or dropped, and a line with no such sentence stays
    for the dry check to name. The figure, name and qualifier checks still hold each sentence to its own excerpts."""
    import hand_claim_checks as hcc
    _fields, summaries = parse_compact(text)
    numbered = hcc.numbered_sentences(summaries)
    cites = {s: set(c) for s, _name, _sentence, c in numbered}
    words = {s: set(re.findall(r'[a-z0-9]+', sentence.lower())) for s, _name, sentence, _c in numbered}
    lines = text.split('\n')
    head_end = next((i for i, line in enumerate(lines) if line.startswith('## ')), len(lines))
    parsed = {}
    for i in range(head_end):
        if lines[i].startswith('support:'):
            m = hcc.SUPPORT_LINE.match(lines[i].partition(':')[2].strip())
            if m:
                parsed[i] = (int(m.group(1)), int(m.group(2)), m.group(3))
    have = {(s, n) for s, n, _e in parsed.values() if n in cites.get(s, ())}
    moves = []
    for i, (s, n, excerpt) in sorted(parsed.items()):
        if n in cites.get(s, ()):
            continue
        open_ = [t for t in sorted(cites) if n in cites[t] and (t, n) not in have]
        if not open_:
            continue
        ex = set(re.findall(r'[a-z0-9]+', excerpt.lower()))
        t = max(open_, key=lambda t: (len(ex & words[t]), -abs(t - s)))
        lines[i] = f'support: S{t} [{n}] "{excerpt}"'
        have.add((t, n))
        moves.append((s, t, n))
    return '\n'.join(lines), moves


# ── People helped (internal) ─────────────────────────────────────────────────────────────────────────────────────────────
# The owner, 2026-10-11: "you should have a per employer field that's an evidence based number of how many people they
# help. Keep it internal, but then use it as part of fuelling reach & other grades. I just notice that sometimes, reach is
# a bit lacking, so make sure it keeps up with other medals." One `helped:` line per answer (howToGradeEvidenceBased.md
# 0.4.1). It stays in the tracked row (pipeline_hand.jsonl) and never enters the stored answer, so neither the server nor
# the site holds it; what it sets (Reach, Impact Measurement's Bronze) is recorded as any medal is, with its item and fact.
HELPED = re.compile(r'(none|unknown)|(\d[\d,]*)\s+([a-z_]+)@(\d+)\s*(?:"([^"]*)")?(?:\s*scope=(whole|part))?')
# 9.94.1 (the coordinator, 2026-10-20): `scope=whole` (the employer's own total of people served a year) sets Reach both ways;
# `scope=part` (one programme, site, service line or region) only raises it above the place clause and the other medals.
# A count of events isn't a count of people (scoringGuide Impact 12: Tenet's 8.5M encounters), but it shows people were
# reached, so it stands for fewer of them: a tenth for what a person does a few times a year (visits, admissions, calls,
# cases, prescriptions), a hundredth for what a person does most days (meals, rides, nights, sessions). A total over
# several years ("1 million women since 2007", "to date") isn't a yearly figure either: a tenth.
# 9.84.0: one whose span its quote and item state ("since 1980", "over 20 years") counts as total / years (with_span).
# The two compound: a total of visits over years a hundredth, a total of meals over years a thousandth (Sysco's 159 million
# meals since 2018 are about 20 million a year).
# 9.127.0 (the owner's rulings of 2026-10-27, scoringGuide 10.80): visits, admissions, encounters, meals, rides and other events
# never count as people helped, so their units are refused at add (EVENT_UNITS). Enrolment counts in full as people a year
# (`people`, with its scope); a total over N stated years counts as total / N a year (with_span); an undated total at a tenth.
HELPED_UNITS = {'people': 1, 'total': 10}
EVENT_UNITS = ('visits', 'uses', 'visits_total', 'uses_total')
REACH_FLOORS = (('titanium', 1_000_000), ('platinum', 100_000), ('gold', 10_000), ('silver', 1_000), ('bronze', 100))   # Reach's own levels (scorecard_v11)
REACH_PLACES = 'one site or town bronze; a city or county silver; several counties, a state or a province gold; several states or countries platinum'
# The people-serving categories whose work is delivered to a public somewhere, so Reach's place clause can answer for them
# when no count is found. The other three (inclusive workforce, accessibility, tech safety) reach its own staff or its
# customers in general, so they feed Reach only through a stated count (apprentices trained, workers covered).
REACH_BY_PLACE = ('essential_needs', 'serving_vulnerable', 'customers_empowered', 'human_rights', 'civic_infrastructure')


def parse_helped(lines):
    """(None when the answer has no `helped:` line, else {'state': 'none' | 'unknown' | 'counted', and for a count its
    'count', 'unit', 'item', 'what' and 'people' (the count over its unit's divisor; with_span reads a total's span)}, [problems])."""
    if not lines:
        return None, []
    if len(lines) > 1:
        return None, ['helped: one line (its largest yearly count of people reached by its people-serving work)']
    m = HELPED.fullmatch(lines[0].strip())
    if not m:
        return None, [f'helped: "{lines[0][:60]}" isn\'t `helped: N UNIT@ITEM"what is counted"` (UNIT: {" ".join(HELPED_UNITS)}), '
                      f'`helped: unknown` or `helped: none`']
    if m.group(1):
        return {'state': m.group(1)}, []
    count, unit = int(m.group(2).replace(',', '')), m.group(3)
    if unit in EVENT_UNITS:
        return None, [f'helped: unit {unit} is an event count (visits, admissions, encounters, meals, rides): events never count as '
                      f'people helped (9.127.0). Give the distinct people reached a year (people, e.g. enrolment), or the people over '
                      f'several years (total, a tenth a year, or over its stated years), or `helped: unknown`']
    if unit not in HELPED_UNITS:
        return None, [f'helped: unit {unit} isn\'t one of {" ".join(HELPED_UNITS)} (people: distinct people or households in a year; '
                      f'total: people over several years, a tenth or over its stated years)']
    return {'state': 'counted', 'count': count, 'unit': unit, 'item': int(m.group(4)), 'what': (m.group(5) or '').strip(),
            'people': count // HELPED_UNITS[unit], **({'scope': m.group(6)} if m.group(6) else {})}, []


def with_span(helped, item_text, year=None):
    """9.84.0 (the coordinator's decision of 2026-10-19, on MADD's and NACA's totals): a total whose span is stated ("since
    1980", "over 45 years", "2017-2025") counts as total / years in place of the flat tenth (a visits or uses total, over
    years and its event divisor). The span is the item's: stated in the line's `what` and in the item too (its start
    year, both years of a range, or the same words, "over 20 years"). A total stating no span keeps the tenth. Returns
    the line with 'years' and 'people' set."""
    if not helped or helped.get('state') != 'counted' or not helped['unit'].endswith('total'):
        return helped
    years = helped_span(helped['what'], item_text, year) if item_text is not None else None
    if not years:
        return helped
    return {**helped, 'years': years, 'people': helped['count'] // (years * (HELPED_UNITS[helped['unit']] // 10))}


# 9.84.0: the span a total states, in years (None when it states none). "since 1980" runs to the year of the count (an
# end year the line states, "through 2024", else this year); a range ("2017-2025", "2019 to 2024", "in 2021 and 2022")
# counts both its ends; "over 45 years", "in nine years", "three decades", "a 105-year history" count as said.
_SPAN_SINCE = re.compile(r'\bsince\s+(?:(?:[A-Za-z]+\s+){0,4}(?:\d{1,2},?\s+)?)?((?:18|19|20)\d\d)\b', re.I)
_SPAN_RANGE = re.compile(r'(?<!its )(?<!the )\b((?:19|20)\d\d)\s*(?:-|–|to|and|through)\s*((?:19|20)\d\d)\b(?!\s+(?:report|annual|impact|key facts|year\b|fiscal|press))', re.I)
_SPAN_END = re.compile(r'\b(?:through|to|until|till|as of|in)\s+(?:[A-Za-z]+\s+)?((?:19|20)\d\d)\b', re.I)
_SPAN_YEARS = re.compile(r'\b(\d{1,3}|' + '|'.join(['a', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven',
                                                       'twelve', 'fifteen', 'twenty', 'thirty', 'forty', 'fifty']) +
                         r')[- ](years?|decades?)(?:[- ]long)?\b(?![- ]old)', re.I)
_SPAN_CUE = re.compile(r'\b(?:over|in|across|during|for|within)\s+(?:the\s+)?(?:past\s+|last\s+|its\s+|rolling\s+)?$|\b(?:its|our|a)\s+$|\brolling\s+$', re.I)


def helped_span(what, item_text=None, year=None):
    """The years a total's `what` states it covers (None when it states no span, or when `item_text` is given and doesn't
    state it: the span, like the count, must be the item's)."""
    year = year or datetime.date.today().year
    supported = (lambda *words: item_text is None or all(re.search(rf'\b{re.escape(str(w))}\b', item_text, re.I) for w in words))
    m = _SPAN_RANGE.search(what)
    if m and int(m.group(1)) <= int(m.group(2)) and supported(m.group(1), m.group(2)):
        return int(m.group(2)) - int(m.group(1)) + 1
    m = _SPAN_SINCE.search(what)
    if m and supported(m.group(1)):
        start = int(m.group(1))
        end = next((int(e.group(1)) for e in _SPAN_END.finditer(what[m.end():]) if int(e.group(1)) >= start), year)
        return max(1, min(end, year) - start)
    for m in _SPAN_YEARS.finditer(what):
        if not _SPAN_CUE.search(what[max(0, m.start() - 30):m.start()]) and not re.search(r'-year history|history', what[m.end():m.end() + 10], re.I):
            continue
        word = m.group(1).lower()
        n = int(word) if word.isdigit() else WORD_NUMBERS.get(word, 0)
        n *= 10 if m.group(2).lower().startswith('decade') else 1
        if n and (item_text is None or re.search(re.escape(m.group(0)).replace(r'\-', '[- ]').replace(r'\ ', '[- ]'), item_text, re.I)):
            return n
    return None


def reach_from_people(people):
    """Reach's level for that many people a year, None under 100."""
    return next((level for level, floor in REACH_FLOORS if people >= floor), None)


WORD_NUMBERS = {'a': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
                'eleven': 11, 'twelve': 12, 'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'hundred': 100}


_MONEY = re.compile(r'(US\$|A\$|C\$|NZ\$|S\$|\$|£|€|USD ?|EUR ?|GBP ?)\s?(\d[\d,]*(?:\.\d+)?)\s*(billion|bn|million|mn|m|thousand|k|[BMK])?\b', re.I)
_TO_USD = {'£': 1.27, 'gbp': 1.27, '€': 1.08, 'eur': 1.08, 'a$': 0.66, 'c$': 0.73, 'nz$': 0.6, 's$': 0.74}
_ROUTED = re.compile(r'raised|routed|processed|through (?:its|the) platform|facilitat|distribut|donors\b|on behalf|crowdfund|fundrais|'
                     r'donor-advised|matching gifts?|checkout|round-?up|platform|campaigns? for', re.I)
_TOTAL = re.compile(r'since\s+((?:19|20)\d\d)|over\s+(\d+)\s+years|to date|in total|cumulative|lifetime|all[- ]time', re.I)
# A yearly figure says so: "a year", "annual", "in 2025", "in its 2023-24 year", "last year".
_YEARLY = re.compile(r'\b(?:a|per|each|every|last|this|one|its) (?:fiscal |financial )?year\b|\bannual(?:ly)?\b|\byearly\b|'
                     r'\b(?:in|for|during) (?:fy ?|fiscal |its )?(?:19|20)\d\d\b|\b(?:19|20)\d\d[-/](?:\d\d)\b', re.I)


def giving_reading(fact):
    """9.71.0: (level, how it was read) for a Philanthropy fact stating an amount of money, else None. The amount in US
    dollars a year (a total over years divided by them when 'since YYYY' or 'over N years' says so; a total, or an amount
    whose fact states no year or period, a tenth of it), at a tenth when the money is raised or routed for causes, against
    the giving lines (scorecard_v11)."""
    if not isinstance(fact, str):
        return None
    best = None
    for cur, number, scale in _MONEY.findall(fact):
        value = float(number.replace(',', ''))
        value *= {'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'million': 1e6, 'mn': 1e6, 'm': 1e6, 'thousand': 1e3, 'k': 1e3}.get(scale.lower(), 1)
        value *= _TO_USD.get(cur.strip().lower(), 1.0)
        best = max(best or 0, value)
    if not best:
        return None
    how, total = f'${best:,.0f}', _TOTAL.search(fact)
    if total:
        years = (datetime.date.today().year - int(total.group(1))) if total.group(1) else int(total.group(2)) if total.group(2) else 10
        years = max(1, years)
        best /= years
        how += f' over {years} years' if (total.group(1) or total.group(2)) else ' in total (a tenth a year)'
    elif not _YEARLY.search(fact):   # no period stated: read as a total, a tenth a year, until the fact says it is yearly
        best /= 10
        how += ' with no period stated (a tenth a year)'
    if _ROUTED.search(fact):
        best /= 10
        how += ', raised or routed (a tenth)'
    level = ('titanium' if best >= 100e6 else 'platinum' if best >= 10e6 else 'gold' if best >= 5e6 else 'silver' if best >= 1e6
             else 'bronze')
    return level, how + f': ${best:,.0f} a year of giving'


# ── Intake checks (9.73.1; reviewers R1-R3, 2026-10-17: none of their first 80 held worker answers was released
# unchanged). Mechanical mistakes stop at `add`: refused where the rule is exact, warned where a parse can be wrong. ────────

def sentiment_band(rating):
    """overall_sentiment's level for a rating out of 5 (scorecard.py's bands: around 4.2 or better very_positive, 3.6-4.1
    positive, 3.0-3.5 mixed, 2.4-2.9 negative, below 2.4 very_negative), else None."""
    if not isinstance(rating, (int, float)) or not 0 < rating <= 5:
        return None
    r = round(float(rating), 1)
    return ('very_positive' if r >= 4.2 else 'positive' if r >= 3.6 else 'mixed' if r >= 3.0 else 'negative' if r >= 2.4
            else 'very_negative')


NARROW_REVIEW = ('single', 'filtered', 'role', 'place')   # evidence_meta.review_kind: never counted (a country page is 'main')
META = re.compile(r'\b(?:(?:titanium|platinum|gold|silver|bronze) medal|medals? (?:for|in|under)\b|earns? (?:a |an |the )?\w+ medal|'
                  r'graded (?:minor|moderate|serious|severe|systemic|isolated|none)|is set at|set at (?:the )?\w+ (?:level|for this)|'
                  r'the (?:rules?|code) (?:counts?|records?|sets?)\b|the count rule|helped:|which is why it is|'
                  r'(?:this|the) (?:scorecard|rubric)\b|'
                  r'recorded (?:at|as) the \w+ level|counts? as (?:a|an) \w+ level)', re.I)
SETTLED = re.compile(r'settle|penalt|\bfine[sd]?\b|judgment|verdict|award|paid|pay(?:s|ing)?\b|agreed to|resolv|restitution|damages', re.I)
# 9.101.1: an FLSA or ERISA suit is a class or collective action only when its item says so (LBAPS: one worker's FLSA suit
# "on behalf of Plaintiff" had warned as a class action); "collectively" (a pleading's defined term) is never one.
CLASS = re.compile(r'class[- ]actions?\b|\bcollective actions?\b|\bPAGA\b|class settlement|on behalf of (?:a |the )?class|putative class|'
                   r'\bclass members?\b|similarly situated|on behalf of (?:him|her|them)sel(?:f|ves),? and (?:all )?others', re.I)
BODILY = re.compile(r'injur|death|\bdied\b|\bdies\b|kill|abus|neglect|assault|harm(?:ed)? (?:to )?(?:patients|residents|children|clients)|'
                    r'patient safety|unsafe|hurt|wound|illness|sick|overdose|suicide|bedsore|pressure ulcer|malpractice|wrongful[- ]death', re.I)   # 2026-10-26: a bare 'wrongful' is a termination or discrimination suit, not harm
FINANCIAL = re.compile(r'fraud|billing|false claims|kickback|theft|embezzl|overcharg|price[- ]fixing|\bwage|overtime|discriminat|'
                       r'retaliat|securities|antitrust|misuse of funds|misappropriat|consumer financ|\bloans?\b|lending|debt collect|'
                       r'overdraft|\bCFPB\b|credit report|junk fees?', re.I)
PRIVACY = re.compile(r'data breach|breach of (?:patient |personal )?data|cyber|ransomware|hack|privacy|pixel|tracking (?:pixel|code)|HIPAA', re.I)
GRAVE_HARM = 'saves_lives_or_prevents_grave_harm'   # 9.75.0: product_purpose's Titanium level
WIRE = re.compile(r'prnewswire|businesswire|globenewswire|accesswire|einpresswire|newswire|prweb', re.I)
# The people-serving medal a type's main work usually earns (the brief: "Medals are not optional").
USUAL_MEDAL = {**{t: 'essential_needs' for t in ('home_or_disability_care', 'senior_or_long_term_care', 'hospital_or_health_system',
                                                   'childrens_hospital', 'community_health_or_clinic', 'mental_health_services',
                                                   'emergency_medical_or_rescue_services')},   # 9.109.0
               **{t: 'customers_empowered' for t in ('school_or_district', 'university_or_college', 'childcare_or_early_education')}}


def settlement_usd(text):
    """The largest dollar amount a text states beside a settlement, penalty, fine, judgment or payment (US dollars, rough
    rates for other currencies), else None."""
    if not isinstance(text, str):
        return None
    best = None
    for m in _MONEY.finditer(text):
        window = text[max(0, m.start() - 120):m.end() + 120]
        if not SETTLED.search(window):
            continue
        cur, number, scale = m.groups()
        value = float(number.replace(',', ''))
        value *= {'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'million': 1e6, 'mn': 1e6, 'm': 1e6, 'thousand': 1e3, 'k': 1e3}.get((scale or '').lower(), 1)
        value *= _TO_USD.get(cur.strip().lower(), 1.0)
        best = max(best or 0, value)
    return best


# 9.101.1: money a government paid or lent toward wages (JobKeeper, furlough schemes, the PPP, Kurzarbeit) is no worker matter
# (Harvey Norman's A$22 million of JobKeeper subsidies had warned as one).
WAGE_AID = re.compile(r'\bsubsid(?:y|ies)\b|subsidi[sz]ed|JobKeeper|JobSaver|furlough scheme|job retention scheme|Kurzarbeit|'
                      r'Paycheck Protection|\bPPP\b|wage support|CEWS|emergency wage', re.I)


def worker_million_clause(said):
    """The first clause of the summaries that states a $1M+ worker matter (wages, discrimination, staff benefit plans), or None.
    Each sum is read with the words of its own clause: "a $14.5 million privacy settlement, two wage and hour penalties
    totalling $512,617" pairs no $1M+ sum with wages (1d914e's AEO, 2026-10-11)."""
    clauses = [c for s in re.split(r'(?<=[.])\s+', said) for c in re.split(r'[,;]|\band\b(?= \w+ (?:paid|settled|agreed))', s)]
    for s in clauses:
        if (re.search(r'\$\s?[\d.]+\s*(?:million|billion)', s)
                and re.search(r'wage|overtime|discriminat|harass|back (?:pay|wages)|misclassif|401\(k\)|403\(b\)|pension|retirement plan|EEOC', s, re.I)
                and not re.search(r'revenue|fund|customer|patient|shareholder|investor|securities|salaries and wages|sued it for|sought|seek|demand|proposed|privacy|filed an? \$', s, re.I)
                and not WAGE_AID.search(s)):
            return s
    return None


def legal_amount_warning(question, level, text):
    """A warning when a legal or enforcement level reads against its cited item's amount (scorecard.matter_severity's
    lines: $1M serious, $100,000 moderate; enforcement significant from $100,000; a class or collective action serious)."""
    amount = settlement_usd(text)
    if question == 'legal_severity':
        if level in ('minor', 'moderate') and CLASS.search(text or ''):
            return (f'legal={level}: its item names a class or collective action (ERISA, FLSA, wage), which is `serious` by the '
                    f'rubric\'s class-action line, settled or pending')
        if amount is None:
            return None
        want = 'serious' if amount >= 1_000_000 else 'moderate' if amount >= 100_000 else 'minor'
        order = ['minor', 'moderate', 'serious', 'severe']
        if level in order and order.index(level) < order.index(want):
            return f'legal={level}: its item states ${amount:,.0f} paid or owed, which is `{want}` by the $1M / $100,000 lines'
    if question == 'regulatory_enforcement' and amount is not None:
        if level == 'minor' and amount >= 100_000:
            return f'enf=minor: its item states a ${amount:,.0f} penalty or settlement, which is `significant` (from $100,000)'
        if level == 'significant' and amount < 100_000:
            return f'enf=significant: its item states ${amount:,.0f}, under the $100,000 line for `significant` (unless another matter sets it)'
    return None


def harm_cited_warning(text):
    """A warning when a harm level rests on an item about money or privacy with nothing bodily in it."""
    text = text or ''
    if BODILY.search(text):
        return None
    if PRIVACY.search(text):
        return 'harm: its item is a data breach or privacy case, which belongs in `breach=`, never in harm (bodily or health harm)'
    if FINANCIAL.search(text):
        return 'harm: its item is about money (fraud, billing, theft, wages, discrimination) with no injury or death: harm is bodily or health harm'
    return None


# Outside bodies whose own awards are called medals or levels (EcoVadis' gold medal, Candid's Platinum level).
OUTSIDE_MEDALS = re.compile(r'EcoVadis|Candid|GuideStar|LEED|Olympic|Paralympic|Chamber|\bawarded\b|\bwon\b', re.I)


def meta_sentences(text):
    """Summary sentences that narrate the scoring instead of describing the employer."""
    return [s for s in re.split(r'(?<=[.!?])\s+', text or '') if META.search(s) and not OUTSIDE_MEDALS.search(s)]


def intake_checks(rubric, sources, medals, summaries, all_items, company='', domain=''):
    """(problems, warnings) of the reviewers' mechanical rules (9.73.1)."""
    problems, warnings = [], []
    q = rubric['qualityOfLife']
    rating, sent = q.get('review_rating'), q.get('overall_sentiment')
    want = sentiment_band(rating)
    if want and sent in (None, 'unknown'):
        problems.append(f'qol: rate={rating} needs sent={want}@ITEM (the rating\'s band: 4.2+ very_positive, 3.6-4.1 positive, '
                        f'3.0-3.5 mixed, 2.4-2.9 negative, under 2.4 very_negative)')
    elif want and sent != want:
        problems.append(f'qol: sent={sent} beside rate={rating}: the rating\'s band is {want} (4.2+ very_positive, 3.6-4.1 positive, '
                        f'3.0-3.5 mixed, 2.4-2.9 negative, under 2.4 very_negative)')
    # Review numbers, levels and themes from a page filtered by a word, a title or a place, or from one review.
    def narrow(n):
        item = all_items.get(n) if isinstance(n, int) else None
        return item and item.get('review_kind') in NARROW_REVIEW
    cited = [('nsrc', q.get('review_numbers_source'))] + [(k, n) for k, n in sources['qualityOfLife'].items()]
    cited += [(t['item'], t['source']) for key in ('complaint_themes', 'praise_themes') for t in q.get(key) or []]
    for what, n in cited:
        if narrow(n):
            item = all_items[n]
            problems.append(f'qol: {what}@{n} cites a {item["review_kind"]} review page ({item["url"][:90]}): review numbers, levels '
                            f'and themes come from the employer\'s main page only (a single review, or a page filtered by a word, a job '
                            f'title, a city or a state, never counts; a country page does)')
    for sentence in re.split(r'(?<=[.!?])\s+', summaries.get('qol', '')):
        ns = [int(x) for g in re.findall(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]', sentence) for x in re.findall(r'\d+', g)]
        if ns and all(narrow(n) for n in ns):
            problems.append(f'qol summary: a sentence rests only on a single review or a filtered review page: "{sentence[:90]}"')
    for name in ('audit', 'impact', 'qol'):
        for sentence in meta_sentences(summaries.get(name, '')):
            problems.append(f'{name} summary narrates the scoring (medals, levels, rules, helped:); say what the employer did: "{sentence[:90]}"')
    if re.match(r'\s*It\b', summaries.get('impact', '')):
        problems.append('impact summary: it opens with "It"; open with the employer\'s name')
    a = rubric['audit']
    for question in ('legal_severity', 'regulatory_enforcement'):
        n = sources['audit'].get(question)
        if isinstance(n, int) and n in all_items:
            w = legal_amount_warning(question, a.get(question), all_items[n].get('text'))
            if w:
                warnings.append(w + f' [{n}]')
    # Gravity and status describe the matter legal_severity names: refused when they cite another item and legal's item is a
    # death or bodily-harm matter theirs is not; else warned.
    legal_n = sources['audit'].get('legal_severity')
    for question in ('allegation_gravity', 'legal_status'):
        other = sources['audit'].get(question)
        if isinstance(legal_n, int) and isinstance(other, int) and other != legal_n and legal_n in all_items and other in all_items:
            lt, ot = all_items[legal_n].get('text') or '', all_items[other].get('text') or ''
            if BODILY.search(lt) and not BODILY.search(ot):
                problems.append(f'audit.{question}@{other} cites another matter than legal@{legal_n}, whose item is a death or bodily-harm '
                                f'matter: gravity and status describe the matter legal names (deaths first)')
            else:
                warnings.append(f'audit.{question}@{other} and legal@{legal_n} cite different items: gravity and status describe the '
                                f'matter legal names; cite the same matter unless the items are two reports of it')
    # 9.127.0 (scoringGuide 10.80): a deferred or non-prosecution agreement is ruled_against_or_penalised, never criminal_conviction.
    n_status = sources['audit'].get('legal_status')
    if rubric['audit'].get('legal_status') == 'criminal_conviction' and isinstance(n_status, int) and n_status in all_items \
            and item_rules.dpa_only(all_items[n_status].get('text')):
        problems.append(f'audit.legal_status=criminal_conviction@{n_status}: that item names a deferred or non-prosecution agreement and no '
                        f'plea or conviction: a DPA is ruled_against_or_penalised, never criminal_conviction (scoringGuide 10.80)')
    harm, n = rubric['impact'].get('harm_to_people_served'), sources['impact'].get('harm_to_people_served')
    if harm not in (None, 'none', 'none_found', 'unknown', 'reduces_harm', 'leads_harm_reduction') and isinstance(n, int) and n in all_items:
        w = harm_cited_warning(all_items[n].get('text'))
        if w:
            warnings.append(w + f' [{n}]')
    # Outside ratings on the employer's own pages or a wire (guide 10.21).
    def own(n):
        item = all_items.get(n) if isinstance(n, int) else None
        if not item:
            return False
        host = (item.get('domain') or '').lower()
        return claim_check.self_description(item, company, domain) or bool(WIRE.search(host + ' ' + (item.get('url') or '')))
    checks = [('quality_outcomes', medals.get('quality_outcomes'), medals.get('quality_outcomes_source'))]
    if medals.get('essential_needs') in ('gold', 'platinum', 'titanium'):
        checks.append(('essential_needs', medals['essential_needs'], medals.get('essential_needs_source')))
    for k in ('tech_safety',):
        if medals.get(k) in ('bronze', 'silver', 'gold', 'platinum', 'titanium'):
            checks.append((k, medals[k], medals.get(f'{k}_source')))
    if medals.get('environment') in ('stewardship', 'climate_leader'):
        checks.append(('environment', medals['environment'], medals.get('environment_source')))
    if a.get('product_service_health') in ('exceptional_reputation', 'world_class_reputation'):
        checks.append(('prod', a['product_service_health'], sources['audit'].get('product_service_health')))
    for what, level, n in checks:
        if level and level not in ('none_found', 'not_shown') and own(n):
            warnings.append(f'{what}={level}@{n}: item {n} is its own page or a press wire; a rating or certification it reports '
                            f'(Leapfrog, CMS, Magnet, US News, AASHE STARS, EcoVadis, Practice Greenhealth, ISO, SOC) counts from the '
                            f'rater\'s page or an outside report (scoringGuide 10.21), and one site\'s rating is not a whole system\'s')
    # 9.127.0 (the owner's rulings of 2026-10-27, scoringGuide 10.80): no medal from a ranking, an accreditation or a certification,
    # in any category. The medal's only cited support is its one item (its `_source`); refused when that item's head names one.
    for k, _, _, _, _nothing in impact_call.questions():
        n_medal = medals.get(f'{k}_source')
        if medals.get(k) in v11.MEDALS and isinstance(n_medal, int) and n_medal in all_items \
                and item_rules.accolade_item(all_items[n_medal].get('text')):
            problems.append(f'medals: {k}={medals[k]}@{n_medal}: item {n_medal} is a ranking, an accreditation or a certification, and '
                            f'that is the only support the medal cites: no medal earns from one (scoringGuide 10.80). Cite the measured '
                            f'outcome or count the medal needs instead, or give {k} its Baseline')
    # 9.128.1 (the coordinator's ruling, 2026-10-27; scoringGuide 10.81): a non-default programme medal states its count. The medal's own
    # cited item must state a count, an amount or a measured outcome (item_rules.states_count); a bare listing or a programme
    # described with no figure earns no level above Baseline.
    for k in COUNT_MEDALS:
        n_medal = medals.get(f'{k}_source')
        if medals.get(k) in v11.MEDALS and isinstance(n_medal, int) and n_medal in all_items \
                and not item_rules.states_count(all_items[n_medal].get('text')):
            problems.append(f'medals: {k}={medals[k]}@{n_medal}: item {n_medal} states no count, amount or measured outcome (a number '
                            f'with a unit: patients, students, $, %). A bare listing or a programme with no figure earns no level above '
                            f'Baseline: cite the item that states its count, or give {k} its Baseline (scoringGuide 10.81)')
    # 9.75.0 (the owner, 2026-10-18; scoringGuide 10.55): the Titanium purpose needs an outside source showing the tool in use for
    # saving lives or preventing grave harm. Refused unless a medal that counts that use (the people-serving medals, Reach,
    # Impact Measurement, Human Rights, Civic Infrastructure) cites an item that is not its own page or a press wire.
    if rubric['impact'].get('product_purpose') == GRAVE_HARM:
        use_medals = ('serving_vulnerable', 'essential_needs', 'human_rights', 'civic_infrastructure', 'tech_safety', 'reach',
                      'impact_measurement', 'customers_empowered')
        outside = [k for k in use_medals if medals.get(k) in ('bronze', 'silver', 'gold', 'platinum', 'titanium')
                   and isinstance(medals.get(f'{k}_source'), int) and medals[f'{k}_source'] in all_items and not own(medals[f'{k}_source'])]
        if not outside:
            problems.append(f'x: product_purpose={GRAVE_HARM} needs an outside source (not its own pages or a press wire) showing '
                            f'the tool in use for it: cite that item on a medal that counts the use (serving_vulnerable, reach, '
                            f'impact_measurement, human_rights, civic_infrastructure: cases, victims identified, calls answered, '
                            f'people warned, or a partnership with law enforcement, a public body or an emergency service). '
                            f'Without one it is serves_public_good (scoringGuide 10.55)')
    if q.get('physical_safety') == 'low_risk' and not isinstance(sources['qualityOfLife'].get('physical_safety'), int):
        problems.append('qol: safety=low_risk needs the item that shows it; never a judgement from the kind of work alone (leave it '
                        'at its default with no item)')
    for part, label in (('audit', 'audit'), ('qualityOfLife', 'qol')):
        for question, n in sources[part].items():
            item = all_items.get(n) if isinstance(n, int) else None
            if item and len((item.get('text') or '').split()) <= 12 and question not in ('organisation_size', 'identity', 'operating_history'):
                warnings.append(f'{label}.{question}@{n}: item {n} is a headline only ("{(item.get("text") or "")[:60]}"): a fact needs an '
                                f'item whose text states it')
    otype = rubric['impact'].get('organisation_type')
    if otype in USUAL_MEDAL and not any(medals.get(k) in ('bronze', 'silver', 'gold', 'platinum', 'titanium')
                                        for k in ('essential_needs', 'serving_vulnerable', 'customers_empowered', 'human_rights',
                                                  'civic_infrastructure')):
        warnings.append(f'medals: a {otype.replace("_", " ")} holds no people-serving medal: its main work usually earns '
                        f'{USUAL_MEDAL[otype]} (Bronze when the evidence names the service)')
    return problems, warnings


# ── Numbers first (9.92.0; the owner, 2026-10-20: "the numbers don't quite line up with the cited facts. We should have those
# numbers hard coded into the medals matrix & then the medal is derived from the number"). A level that rests on a number
# stores the number, the level follows it by fixed bands (python/number_levels.py), and `add` refuses an answer whose level
# and figure disagree, or that leaves out a number its cited page states, naming the exact tokens to give. ────────────────
SIZE_ORDER = ('micro_under_10', 'small_10_to_99', 'medium_100_to_999', 'large_1000_plus')


def _num(value):
    return f'{value:g}' if isinstance(value, float) else str(value)


def number_checks(rubric, sources, all_items, summaries, staff=0, company=''):
    """(problems, warnings): each review number its cited page states recorded as stated, the category ratings from their own
    page (`subsrc=N`) when the page with the most reviews states none and a cited main review page does, the banded review
    levels at their ratings' band, compensation at the level its pay item measures (its figure stored beside it), and the
    size at least the level of the most staff an item states."""
    import number_levels as nl
    import pay_level
    import review_numbers
    problems, warnings = [], []
    q, alias = rubric['qualityOfLife'], {v: k for k, v in ALIASES['qualityOfLife'].items()}
    tok = lambda k, v: f'{alias[k]}={_num(v)}'   # noqa: E731
    nsrc, sub = q.get('review_numbers_source'), q.get('sub_ratings_source')
    page = all_items.get(nsrc) if isinstance(nsrc, int) else None
    if page and nl.narrow_page(page.get('url')):
        problems.append(f'qol: nsrc={nsrc} is a review page for one place, job family, topic or title ({(page.get("url") or "")[:90]}): '
                        f'the review numbers come from the employer\'s main page (or a country page) only')
        page = None
    stated = nl.stated_numbers(page['text'], page.get('domain')) if page else {}
    page_subs = {k: v for k, v in stated.items() if k in nl.SUB_RATINGS}
    subpage = all_items.get(sub) if isinstance(sub, int) else None
    sub_stated = {}
    if subpage:
        sub_stated = {k: v for k, v in nl.stated_numbers(subpage['text'], subpage.get('domain')).items() if k in nl.SUB_RATINGS}
        if subpage.get('review_kind') != 'main' or nl.narrow_page(subpage.get('url')):
            problems.append(f'qol: subsrc={sub} is not an employer\'s main review page: the category ratings come from a main page only')
        if page_subs:
            problems.append(f'qol: subsrc={sub}, but the overall page [{nsrc}] states its own category ratings ({" ".join(tok(k, v) for k, v in page_subs.items())}): '
                            f'take them from it and leave subsrc out')
        elif not sub_stated:
            problems.append(f'qol: subsrc={sub} states no category ratings: leave it out')
    elif sub is not None and not isinstance(nsrc, int):
        problems.append('qol: subsrc=N needs nsrc=N, the page with the most reviews, beside it')
    want = {k: v for k, v in stated.items() if k in ('review_rating', 'recommend_pct', 'ceo_approval_pct') or (k in nl.SUB_RATINGS and not subpage)}
    want.update(sub_stated if not page_subs else {})
    missing = [(k, v) for k, v in want.items() if q.get(k) is None]
    wrong = [(k, q[k], v) for k, v in want.items() if isinstance(q.get(k), (int, float)) and abs(q[k] - v) > 0.05]
    if missing:
        problems.append(f'qol: the review page{"s" if subpage else ""} cited for the numbers state{"" if subpage else "s"} '
                        f'{" ".join(tok(k, v) for k, v in missing)}: give {"them" if len(missing) > 1 else "it"} (9.92.0: every number the '
                        f'cited page states is recorded, and the levels follow them)')
    for k, given, v in wrong:
        problems.append(f'qol: {alias[k]}={_num(given)}, but its page states {_num(v)}: give {tok(k, v)}')
    # Category ratings recorded on a page that doesn't state them (another page's, or one review's stars).
    recorded = [k for k in nl.SUB_RATINGS if isinstance(q.get(k), (int, float))]
    holder = subpage or page
    if recorded and holder and not (sub_stated or page_subs):
        site = review_numbers.site_of(holder.get('domain'))
        loose = [k for k in recorded if not review_numbers.stated(holder.get('text') or '', k, q[k], site)]
        if loose:
            warnings.append(f'qol: {" ".join(tok(k, q[k]) for k in loose)} not found as the page\'s own category ratings in '
                            f'[{sub if subpage else nsrc}]: record only the ratings its page states (subsrc=N for another main page)')
    # The page with the most reviews states no category ratings, and a cited main review page does (Tesla, 2026-10-20).
    if page and not subpage and not page_subs:
        cited = {n for n in sources['qualityOfLife'].values() if isinstance(n, int)}
        cited |= {int(x) for g in re.findall(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]', summaries.get('qol', '')) for x in re.findall(r'\d+', g)}
        found = []
        for n in sorted(cited - {nsrc}):
            other = all_items.get(n)
            if other and other.get('review_kind') == 'main' and not nl.narrow_page(other.get('url')) and \
                    nl.same_employer_page(other.get('text'), (nl.title_company(page.get('text')), company)):
                said = nl.stated_numbers(other.get('text') or '', other.get('domain'))
                subs = {k: v for k, v in said.items() if k in nl.SUB_RATINGS}
                if subs and (said.get('reviews') or 0) >= 10:   # 9.28.0's floor: a page of a handful of reviews isn't asked for
                    found.append((said.get('reviews') or 0, n, subs))
        if found:
            _, n, subs = max(found)
            problems.append(f'qol: the page with the most reviews [{nsrc}] states no category ratings, and [{n}], a main review page '
                            f'the answer cites, does: give subsrc={n} {" ".join(tok(k, v) for k, v in subs.items())} (9.92.0: the levels '
                            f'they set follow them)')
    # The banded review levels (work-life balance, treatment, career growth) at their ratings' band.
    for question, short in (('work_life_balance', 'wlb'), ('treatment', 'treat'), ('career_growth', 'career')):
        level, mean = nl.review_band(question, q)
        given = q.get(question)
        floor = question == 'treatment' and isinstance(sources['qualityOfLife'].get(question), int) and \
            sources['qualityOfLife'].get(question) not in (nsrc, sub) and given in nl.TREATMENT_ORDER and level in nl.TREATMENT_ORDER and \
            nl.TREATMENT_ORDER.index(given) > nl.TREATMENT_ORDER.index(level)   # 9.94.0: a matter's floor stands (10.41)
        if level and given not in (None, 'unknown') and given != level and not floor and not nl.review_band_kept(question, given, level):
            n = sub if isinstance(sub, int) else nsrc
            problems.append(f'qol: {short}={given}, but its rating{"s" if question == "treatment" else ""} ({mean:.1f} out of 5) '
                            f'set {level} ({nl.band_text(question, level)}): give {short}={level}@{n}, or leave it out (the code sets it)')
    # Compensation from this site's pay measure: the item's level, with its figure.
    n = sources['qualityOfLife'].get('compensation')
    item = all_items.get(n) if isinstance(n, int) else None
    if item and item.get('section') == pay_level.SECTION:
        pct = nl.pay_percent_stated(item.get('text') or '')
        said = (item.get('text') or '').split(' — ')[0].removeprefix('Pay against the market: ')
        level = next((name for name, words in pay_level.LEVEL_WORDS.items() if words == said), None) or (nl.pay_level_for(pct) if pct is not None else None)
        if level and q.get('compensation') != level:
            problems.append(f'qol: comp={q.get("compensation")}@{n}, but item {n} measures its median posted pay at {nl.pay_words(pct) if pct is not None else said}, '
                            f'which is {level} ({nl.pay_band_text(level)}): give comp={level}@{n}, or cite an outside source that compares its pay')
        if pct is not None:
            q['pay_vs_market_pct'] = pct
    # Size from the most staff an item states (add --staff N).
    a = rubric['audit']
    if staff and staff > 0:
        want_size, given = nl.size_for(staff), a.get('organisation_size')
        if given in SIZE_ORDER and SIZE_ORDER.index(given) < SIZE_ORDER.index(want_size):
            problems.append(f'audit: size={given}, but --staff {staff:,} (the most staff an item states) is {want_size} '
                            f'({nl.SIZE_TEXT[want_size]}): give size={want_size}@ITEM, the item that states it')
        elif given in SIZE_ORDER and SIZE_ORDER.index(given) > SIZE_ORDER.index(want_size):
            warnings.append(f'audit: size={given} stands above --staff {staff:,} ({nl.SIZE_TEXT[want_size]}): right only if an item states '
                            f'more staff (a filing, a directory band\'s lower bound)')
        n = sources['audit'].get('organisation_size')
        if isinstance(n, int) and n in all_items and number_stated(staff, all_items[n].get('text') or ''):
            a['staff_count'] = staff
    return problems, warnings


def helped_stated(helped):
    """The fact a `helped:` count writes into the Reach and Impact Measurement medals it sets: the count and what it counts,
    or the quote alone when the quote already states the count (9.101.1: "more than 70,000 people" was written
    "70,000 more than 70,000 people")."""
    what = (helped.get('what') or '').strip()
    if what and number_stated(helped['count'], what):
        return what
    return f"{helped['count']:,} {what or helped['unit']}"


def number_stated(count, text):
    """Whether the item's text states the count in some usual form (80,206; 80 206; 80.206; 1.2 million; 350K; eight million)."""
    import evidence_meta
    text = evidence_meta.plain_numbers(text)   # 9.99.1: "1\\,234", "5\\.0"
    text = re.sub(r'\b(' + '|'.join(WORD_NUMBERS) + r')(?=[ -](?:million|billion|thousand)\b)', lambda m: str(WORD_NUMBERS[m.group(1).lower()]), text, flags=re.I)
    # Join only real digit groups ("80,206", "80 206": one to three digits, then groups of three), so a year beside a
    # number ("in 2019 120 staff") is never glued into one (2026-10-16, a worker's report).
    # Swiss figures group with an apostrophe (609’000, 609'000; 2026-10-20, Hôpital du Valais).
    # a thin space too (U+2009: rr-lane104, Region Dalarna's "almost 9 000 employees")
    flat = re.sub(r"(?<![\d.,])\d{1,3}(?:[,.\u00a0\u202f\u2009 '\u2019]\d{3})+(?![\d])", lambda m: re.sub(r"[,.\u00a0\u202f\u2009 '\u2019]", '', m.group(0)), text)
    if re.search(rf'(?<![\d.]){count}(?![\d])', flat):
        return True
    for size, words in ((1_000_000_000, r'billion|bn\b'), (1_000_000, r'million|mio\b|m\b|mn\b'), (1_000, r'thousand|k\b')):
        if count >= size and count % (size // 100) == 0:
            value = f'{count / size:.2f}'.rstrip('0').rstrip('.')
            if re.search(rf'(?<![\d.,]){re.escape(value)}(?:0*)\s*(?:{words})', text.replace(',', '.'), re.I):
                return True
    return False


NOT_FOUND = {'none_found', 'none', 'unknown', 'no_issue', 'normal', 'consistent', 'steady', 'stable', 'other', 'some', 'standard', 'low_risk'}
ABBREV = re.compile(r'(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Bros|Mfg|Intl|Assn|Assoc|Natl|Hldgs|Pty|Pte|Bhd|Sdn|Mr|Mrs|Ms|Dr|Jr|Sr|No|vs|v|Calif|Mass|Penn|Ft|Mt|Ave|Blvd|Dept|Gov|Univ|approx)|\b[A-Z](?:\.[A-Z])*|e\.g|i\.e)\.$|\w!$')   # a name's own '!' (YUM! Brands, Yahoo!) ends no sentence


def uncited_sentences(text):
    """The sentences of a summary that cite no evidence item and aren't a "Web search found no ..." line."""
    parts, sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z"“(])', text.strip()), []
    for part in parts:
        if sentences and ABBREV.search(sentences[-1]):
            sentences[-1] += ' ' + part
        else:
            sentences.append(part)
    return [x for x in sentences if x and not re.search(r'\[\d+(?:\s*[,;–-]\s*\d+)*\]', x) and not re.match(r'(?:Web search|It also|Nor did web search) found no', x)
            and 'found no ' not in x[:60]]


TYPE_QUESTIONS = {t: ('product_purpose',) for t in ('software_or_internet', 'it_services_or_consulting', 'business_services')}
TYPE_QUESTIONS.update({'staffing_or_recruiting': ('staffing_placement', 'worker_pathways'),
                       **{t: (f'purpose_{t}',) for t in ('hospital_or_health_system', 'manufacturing_or_industrial', 'construction_or_real_estate',
                                                         'consumer_products', 'military_or_defence', 'insurer', 'university_or_college',
                                                         'investment_or_financial_services', 'logistics_or_transport', 'hospitality_or_travel',
                                                         'retail_or_grocery', 'professional_services')}})
TYPE_QUESTIONS.update({t: (product_kinds.field(t),) for t in product_kinds.PRODUCTS})   # 9.35.0
# 9.42.0: type facts (type_facts.py): questions of fact that sort employers inside a type, asked beside the type's own.
for _t, _keys in type_facts.asked_of().items():
    TYPE_QUESTIONS[_t] = tuple(TYPE_QUESTIONS.get(_t, ())) + _keys
# Levels checked where a typo would otherwise read as no level at all (the retail question, 2026-10-11).
X_LEVELS = {'purpose_retail_or_grocery': ('essentials_or_health', 'general_merchandise', 'discretionary_or_luxury', 'fuel_tobacco_or_liquor'),
            'staffing_placement': ('care_education_public', 'hands_on_work', 'office_or_mixed', 'professional_it_executive', 'private_or_cross_border'),
            'purpose_professional_services': ('public_works_or_environment', 'general_professional'),
            'agency_standing': ('vetted', 'member_or_rated', 'none_shown'),
            # 9.33.0 (the owner's go-ahead, 2026-10-12): how the gravest matter is tied to the employer, and what kind of
            # entity the key names. Asked of every employer (ALWAYS_ASKED), read from any section.
            'matter_tie': ('finding_of_fault', 'settled', 'alleged_or_pending', 'cleared_or_dismissed', 'third_party_attack_at_work',
                           'not_tied_to_its_work'),
            'entity_kind': ('independent', 'affiliate_with_own_board', 'branch_or_unit')}
X_LEVELS.update({product_kinds.field(t): product_kinds.levels(t) for t in product_kinds.PRODUCTS})
# 9.75.0: product_purpose's levels checked too, now that it has a level a typo must not miss (saves_lives_or_prevents_grave_harm).
X_LEVELS['product_purpose'] = ('saves_lives_or_prevents_grave_harm', 'serves_public_good', 'serves_public_services', 'business_product',
                               'business_services', 'attention_or_data_trade', 'surveillance_force_or_betting')
X_LEVELS.update(hand_questions.X_LEVELS)
X_LEVELS.update(type_facts.x_levels())
# 9.33.0: a legal status the scorecard's scale lacks. A hand answer may say the most serious matter was dismissed, dropped or
# decided for the employer; the scorecard still reads it as `alleged_or_pending` (its convention for such matters since
# 8.32.0, scoringGuide "A dismissed class action"), and the answer keeps the truth in `legal_outcome` for the day the scale
# gains the level. Such a matter is never `grave`.
DISMISSED = 'dismissed_or_cleared'
# The coordinator's ruling of 2026-10-20: staff killed or attacked at work by outsiders are the victims of a third party, not a
# grave matter of the employer's; it is grave only when an inquiry, court or regulator finds the employer failed its duty of
# care, which is `finding_of_fault` (scoringGuide 31).
NOT_COUNTED_TIES = ('cleared_or_dismissed', 'not_tied_to_its_work', 'third_party_attack_at_work')
HOSPITAL_FROM_OWNERSHIP = {('for_profit', 'private_company'), ('for_profit', 'public_company'), ('nonprofit_system', 'nonprofit_or_charity'),
                           ('safety_net_or_academic', 'public_or_government')}
# The coordinator's ruling of 2026-10-21 (goal agent 13's question): a childcare chain's ownership (private equity, listed or
# family) is a fact from any cited item, as a hospital's is: its purpose may cite the item the answer's own ownership_structure
# cites, or (for private equity) the item its ownership_changes=private_equity_rollup cites, when the level follows from it.
CHILDCARE_FROM_OWNERSHIP = {('investor_owned_chain_or_franchise', 'public_company'), ('investor_owned_chain_or_franchise', 'private_company'),
                            ('childcare_provider', 'private_company'), ('childcare_provider', 'public_company'),
                            ('subsidised_or_head_start', 'nonprofit_or_charity'), ('subsidised_or_head_start', 'public_or_government')}
WEAPONS_FROM_CORE = {('purpose_military_or_defence', 'weapons_and_warships'), ('purpose_manufacturing_or_industrial', 'defence_supply')}
X_DEFAULTS = {'product_purpose': 'business_services', 'purpose_customers': 'general_operations', 'worker_pathways': 'no',
              'purpose_hospital_or_health_system': 'nonprofit_system', 'purpose_manufacturing_or_industrial': 'general_industrial',
              'purpose_construction_or_real_estate': 'general_building', 'purpose_consumer_products': 'food_and_apparel',
              'purpose_military_or_defence': 'services_and_it', 'purpose_insurer': 'broker_or_services',
              'purpose_university_or_college': 'private_research', 'purpose_investment_or_financial_services': 'capital_markets_and_advice',
              'purpose_logistics_or_transport': 'freight_and_distribution', 'purpose_hospitality_or_travel': 'stays_and_fitness',
              'purpose_retail_or_grocery': 'general_merchandise', 'purpose_professional_services': 'general_professional',
              'agency_standing': 'none_shown', 'entity_kind': 'independent'}
X_DEFAULTS.update({product_kinds.field(t): product_kinds.default(t) for t in product_kinds.PRODUCTS})
X_DEFAULTS.update(hand_questions.X_DEFAULTS)
X_DEFAULTS.update(type_facts.x_defaults())
# 9.29.0 (1ac597, the owner's ask for questions that make smaller employers more accurate): a question asked of one type at
# some sizes only. `agency_standing`: who, outside a staffing firm, vouches for it; asked of staffing firms under 1,000 staff
# or with no size in the evidence, and of nobody else (the layer fitted it inside that cell; a large firm must not carry it).
SIZE_QUESTIONS = {'agency_standing': ('staffing_or_recruiting', ('medium_100_to_999', 'small_10_to_99', 'micro_under_10', 'unknown', None))}
# Questions whose default is recorded when no item settles them (`=DEFAULT@0`), so the tray shows the question was asked.
X_RECORD_DEFAULT = ('agency_standing', 'entity_kind', 'job_kind', 'labour_relations', 'depth_of_need', *type_facts.x_levels())


# A type question whose blind answerers read more than the type sections may cite those sections too: what a
# professional-services firm mainly does is settled by its own description of its work as well as by a directory line, and
# the 51 answers of 9.24.0 were read under that allowance, so a re-add carries them over as read (1ac597, 2026-10-11).
X_SECTIONS = {'matter_tie': ('',), 'entity_kind': ('',),   # 9.33.0: any section
              'job_kind': ('',), 'labour_relations': ('',),   # 9.35.0: its job ads, reviews, news or records
              'depth_of_need': ('',),   # 9.39.0
              **{q: ('',) for q in type_facts.x_levels()},   # 9.42.0: any section
              # 9.35.0: what it mainly provides is often said only in its own account of its work.
              **{product_kinds.field(t): ('Mission and real-world impact',) for t in product_kinds.PRODUCTS},
              'purpose_professional_services': ('Mission and real-world impact', 'Recognition, certifications and staff programmes'),
              # 9.27.0: what a manufacturer mainly makes, read by answerers given the type sections and Mission (1ac597).
              'purpose_manufacturing_or_industrial': ('Mission and real-world impact',),
              # 9.29.0: a licence, an audit, a trade body or a rating may stand in any section (a footer, a register line, a
              # court filing): its blind answerers were shown items of every section ('' matches any section's name).
              'agency_standing': ('',)}


def _type_sections():
    """The evidence sections the type and its own questions may cite (org_type.READS)."""
    sys.path.insert(0, str(HERE / 'experiments' / 'tools'))
    import org_type
    return tuple(org_type.READS) if isinstance(org_type.READS, (tuple, list)) else (org_type.READS,)


OWN_SEARCH_GROUP = 'Your own searches'   # the item section of a worker's own search results


def type_citable(n, all_items, extra=()):
    """2026-10-27 (the owner's goal: loosen a rule when accuracy holds; rr-lane7 and CSU San Bernardino failed on it): an item the type,
    its x: questions and (through the packets) the size may cite. As before, an item of the identity groups (_type_sections, plus a
    question's EXTRA groups). Now also a worker's own search item whose domain is official (evidence_meta.official: .gov, .edu and the
    registers) or the employer's own (a domain an identity-group item of the pack comes from): NCES, College Scorecard and the
    employer's own pages found by a search, never an aggregator's headcount or a stock-quote page."""
    item = all_items.get(int(n)) if str(n).isdigit() else None
    if item is None:
        return True   # build names an item that is not in the evidence
    reads = _type_sections() + tuple(extra)
    section = str(item.get('section') or '')
    if section.startswith(reads):
        return True
    # 2026-10-27 (rr-lane25, Sycamores: its nonprofit status was stated only by its own pages filed under Mission): an item from the
    # employer's own domain or an official one may settle the type in any group, not only a worker's own searches
    import evidence_meta
    host = str(item.get('domain') or '').lower().removeprefix('www.')
    own = {str(x.get('domain') or '').lower().removeprefix('www.') for x in all_items.values() if str(x.get('section') or '').startswith(_type_sections())}
    return evidence_meta.official(host) or (host in own and host != '')


def type_question_gaps(rubric, given_x, otype):
    """9.87.0 (goal agent 7): no answer leaves its type's own question unasked. `add` already asks for the questions of the type
    the impact line names (4.3); this reads the type the answer ends with and the questions as recorded, so an answer whose
    type was not written (it reads as `other`) or whose level was not recorded is refused too, with what to add. (The gap of
    9.85.0: unasked questions scored near the type's mean, often above a stated fact.)"""
    final_type = rubric['impact'].get('organisation_type') or otype
    out = []
    asked = list(TYPE_QUESTIONS.get(final_type, ()))
    # 9.118.1 (version alignment): the follow-up asked of a business product or service in these types (type_questions.json's
    # EXTRA, the census's condition) is asked by `add` too: re-records had left it out.
    if final_type in ('software_or_internet', 'it_services_or_consulting', 'business_services') and \
            rubric['impact'].get('product_purpose') in ('business_product', 'business_services'):
        asked.append('purpose_customers')
    for q in asked:
        if q in given_x or q in rubric['impact'] or q in rubric['audit']:
            continue
        levels = X_LEVELS.get(q) or ()
        untyped = '' if otype else (f'the impact line gives no `type=TYPE@ITEM`, so the answer reads as type {final_type}: give the '
                                    f'type with the item that shows it (then that type\'s own questions), or keep {final_type} and ')
        out.append(f'x: {untyped}this answer leaves {q} unasked, and every {final_type} is asked it (4.3). Add to the x: line '
                   f'`{q}=LEVEL@ITEM`' + (f' (LEVEL one of: {" ".join(levels)})' if levels else '') +
                   f', citing the item that shows it, or `{q}={X_DEFAULTS.get(q, "DEFAULT")}@0` when no item does '
                   f'(`hand_score.py kinds {final_type}` lists its levels)')
    return out


OTHER_TYPE = 'other'


def other_type_refusal(rubric, otype):
    """9.100.0 (the owner, 2026-10-22: "we should never 'other' an employer. Going to the 'other' class is a signal we need a
    new class."): no answer is recorded as `other`, given or left as the default. `other` stays in the schema as the model's
    fallback; a hand answer whose employer no type fits is reported for a new type, which is added before it is recorded."""
    if (rubric['impact'].get('organisation_type') or otype or OTHER_TYPE) != OTHER_TYPE:
        return []
    return ['impact: no answer is recorded as type `other` (the owner, 2026-10-22: going to `other` means a new type is needed). '
            'Give the type that covers its main line of work with the item that shows it (`type=TYPE@ITEM`; '
            'scorecard_v11.ORG_TYPES, howToGradeEvidenceBased 4.1). If none fits, do not record it: report '
            'the employer, what it is and the item that shows it, so a new type is added first (scoringGuide 10.68). If no '
            'item shows what it is, report that instead']


# 9.122.0: an update task's `add` without a chips: line takes the chips code derives from the answer (python/chips.py derive).
# 2026-10-30: kept per THREAD (threading.local), not a bare module global -- under the daemon's shared threads, one call's
# value could otherwise be read by (or clobbered by) a different, unrelated call on another thread (found while auditing
# this module for the same daemon safety work that already fixed manual.py's CHUNK_ITEMS and search_first's SEARCH_HOOK).
DERIVE_CHIPS_WHEN_ABSENT = False
_derive_chips_local = threading.local()


def _derive_chips_when_absent() -> bool:
    """DERIVE_CHIPS_WHEN_ABSENT for the calling thread: the module default, unless deriving_chips_when() set an override."""
    return getattr(_derive_chips_local, 'value', DERIVE_CHIPS_WHEN_ABSENT)


@contextlib.contextmanager
def deriving_chips_when(value: bool):
    """Sets DERIVE_CHIPS_WHEN_ABSENT for THIS THREAD ONLY, for the life of the block; restores the thread's prior state
    (overridden or not) after, even on an exception or an early return inside the block."""
    had_override = hasattr(_derive_chips_local, 'value')
    saved = getattr(_derive_chips_local, 'value', None)
    _derive_chips_local.value = value
    try:
        yield
    finally:
        if had_override:
            _derive_chips_local.value = saved
        else:
            del _derive_chips_local.value


def summary_floor(name, rubric):
    """The fewest words a summary needs. 2026-10-27 (rr-lane23, Family YMCA of Marion & Polk: a qol summary of 76 words was all its thin
    evidence held, and the rule left padding or a loss): a qol summary with no review page (rate=- or no rate) needs 25 words, one with
    a review page 50 (rr-lane41..45: Georgia Tech's one usable review page and an education consortium's thin pack left 33 and 35);
    2026-10-28 (rr-lane125, the Federal Trade Commission, whose only matter was a $2,000 EEO settlement): an audit whose most serious
    matter is none_found or minor needs 50; every other summary 100."""
    if name == 'qol':
        return 50 if isinstance(rubric['qualityOfLife'].get('review_rating'), (int, float)) else 25
    if name == 'audit' and rubric['audit'].get('legal_severity') in ('none_found', 'minor'):
        return 50
    return 100


# 2026-11-01 (the owner: "for every rewrite, install a mechanism that would have avoided it"): these add-time WARNINGS were the ones
# that preceded rewrites most often (30 h of reviewer reasks: 240 rewritten answers re-checked against 340 released ones). Each is
# now a refusal for a fresh answer (add, `add --dry-run`, update-check), with its fix in the line: the sentence cites an item that
# states none of its figures, a summary names a recall/regulator action/customer suit while product health is normal, a union
# without `tags: unionised`, named training without `career=`, discrimination/harassment without `treat=`, and an audit question
# left at its default beside an item that bears on it. Re-adds of stored rows (copied_from) and reviewers' fix checks stay warnings.
CANDIDATE_ENFORCED_WARNING = re.compile(
    r'whose excerpts state none of its figures|^product health is .*, but a summary names a recall|'
    r'^a summary names a union or a collective agreement|^the summaries tell of named training|'
    r'^the summaries tell of discrimination, harassment or retaliation|^audit: [a-z_]+ is left at its default')
# 2026-11-01 11:23 (rollback test, agent/journal.md): the same population (re-records of the 373 stuck employers) was reasked 32% of the time
# when first written after these refusals (17 of 53 reviewed) against 21% before (16 of 77): 11 points worse, the 10-point line set in advance.
# Not shown to help, so the refusals are off (ENFORCED_WARNING matches nothing); CANDIDATE_ENFORCED_WARNING keeps the patterns.
ENFORCED_WARNING = re.compile(r'(?!)')


def build(key, compact, prompt, require_helped=False, copied_from=None, staff=0, require_chips=False):
    """(the merged answer text, [warnings], the parsed `helped:` line) from the compact form. `staff`: `add --staff`, the most
    staff any item states (9.92.0: the size level follows it)."""
    enums, lists, tag_names = schema_enums()
    dagger = daggered()
    all_items = claim_check.evidence_items(prompt)
    items = set(all_items)
    notme_items, notme_unread = notme_numbers(compact)
    fields, summaries = parse_compact(compact)
    problems, warnings = [], []
    for line in notme_unread:
        problems.append(f'notme: "{line}" names no items: list their numbers (17, 31, 50-59), or in brackets after each name ([17][31])')
    rubric = {part: dict(DEFAULTS[part]) for part in DEFAULTS}
    sources = {part: {} for part in DEFAULTS}

    def cite(n, what):
        if n is None:
            return None
        n = int(n)
        if n not in items:
            problems.append(f'{what}: item {n} isn\'t in the evidence')
        return n
    for part, tag in (('audit', 'audit'), ('qualityOfLife', 'qol'), ('impact', 'impact')):
        for line in fields.get(tag, []):
            for alias, value, n, _ in TOKEN.findall(line):
                q = ALIASES[part].get(alias, alias)
                if q in NUMBERS:
                    rubric[part][q] = None if value in ('-', 'null') else float(value) if '.' in value else int(value)
                    continue
                if q in ('review_numbers_source', 'sub_ratings_source'):
                    rubric[part][q] = cite(value, q)
                    continue
                if (part, q) not in enums:
                    problems.append(f'{part}.{q}: no such question')
                    continue
                if q == 'legal_status' and value == DISMISSED:
                    rubric[part][q] = 'alleged_or_pending'
                    rubric['impact']['legal_outcome'] = DISMISSED
                    if n:
                        rubric['impact']['legal_outcome_source'] = cite(n, 'audit.legal_status')
                    else:
                        problems.append(f'audit.status={DISMISSED} needs the item that shows the dismissal, verdict or withdrawal')
                    continue
                level = resolve(value, enums[(part, q)], f'{part}.{q}')
                rubric[part][q] = level
                if q == 'organisation_type' and level == 'staffing_or_recruiting' and n == '0':
                    # 2.2 / 4.1: an agency whose items are empty and whose own ads fill other employers' jobs takes the type
                    # from its ads, source 0 (1d914e's catch, 2026-10-10: add refused the guide's own form).
                    continue
                if n:
                    sources[part][q] = cite(n, f'{part}.{q}')
                elif level != DEFAULTS[part].get(q) and level not in NOT_FOUND:
                    # The owner, 2026-10-10: "make absolutely sure ... to cite all your evidence".
                    problems.append(f'{part}.{q}={level} needs the item it rests on (cite all evidence)')
    if TOP_LEVELS_ON:
        # A top level stands on an outside source where the scorecard says so (the tier call's rule: its own pages can't
        # show it is among the best), and on a clean answer: the scorer checks the level's every clause.
        import evidence_meta
        company, domain = claim_check.own_site(prompt)
        outside_only = getattr(claim_check.SC, 'INDEPENDENT_ONLY', {})
        for (part, q), names in top_levels(schema_enums(tops=False)[0]).items():
            level, n = rubric[part].get(q), sources[part].get(q)
            if level not in names:
                continue
            item = all_items.get(n) if isinstance(n, int) else None
            host = (item or {}).get('domain') or ''
            if item and level in outside_only.get(q, ()) and (claim_check.self_description(item, company, domain)
                                                              or (evidence_meta.press_release(host) and not evidence_meta.official(host))):
                problems.append(f"{part}.{q}={level}@{n}: a top level needs an outside source, and item {n} ({host}) is the employer's own "
                                f"page, job ad or press release")
            warnings.append(f'{q}={level} is a top level: check every clause of its definition (scorecard.json citationCues) and that '
                            f'no item in the evidence is a finding against it')
    type_reads = _type_sections()
    for part_, tag_ in (('impact', 'impact'),):
        for line in fields.get(tag_, []):
            for alias, value, n, _ in TOKEN.findall(line):
                if ALIASES[part_].get(alias, alias) == 'organisation_type' and n and int(n) in all_items and not type_citable(n, all_items):
                    problems.append(f"type@{n}: item {n} is in \"{all_items[int(n)].get('section')}\"; the type cites an item from {', '.join(type_reads)} (4.1: any other reads as uncited, type other)")
    given_x = set()
    own_item, own_level = None, None
    for line in fields.get('audit', []):
        for a, v, n, _ in TOKEN.findall(line):
            if ALIASES['audit'].get(a, a) == 'ownership_structure':
                own_item, own_level = n, resolve(v, enums[('audit', 'ownership_structure')], 'audit.ownership_structure')
    pe_item = None
    for line in fields.get('audit', []):
        for a, v, n, _ in TOKEN.findall(line):
            if ALIASES['audit'].get(a, a) == 'ownership_changes' and v.startswith('private_equity'):
                pe_item = n
    harm_item, harm_level = None, None
    for line in fields.get('impact', []):
        for a, v, n, _ in TOKEN.findall(line):
            if ALIASES['impact'].get(a, a) == 'harmful_business':
                harm_item, harm_level = n, resolve(v, enums[('impact', 'harmful_business')], 'impact.harmful_business')
    # 9.87.0: the type's own questions (4.3), known before the x: line is read, so a default given at @0 is recorded.
    type_asks = set(TYPE_QUESTIONS.get(next((v for line in fields.get('impact', []) for a, v, n, _ in TOKEN.findall(line)
                                              if ALIASES['impact'].get(a, a) == 'organisation_type'), None), ()))
    for line in fields.get('x', []):
        for q, value, n, _ in TOKEN.findall(line):
            given_x.add(q)
            # A hospital's purpose is its ownership: it may cite the item the answer's own ownership_structure cites, in any section,
            # when the level follows from that ownership (15a740's proposal, 2026-10-10: PAM Health's only ownership item sat outside
            # the type sections).
            if q == 'purpose_hospital_or_health_system' and n and n == own_item and (value, own_level) in HOSPITAL_FROM_OWNERSHIP:
                pass
            # Likewise a childcare chain's ownership (the coordinator, 2026-10-21): the item own= cites, or owners=private_equity's.
            elif q == 'purpose_childcare_or_early_education' and n and ((n == own_item and (value, own_level) in CHILDCARE_FROM_OWNERSHIP)
                                                                         or (n == pe_item and value == 'investor_owned_chain_or_franchise')):
                pass
            # Likewise a weapons maker's level is its weapons line: it may cite the item the answer's harmful_business=core
            # cites, in any section (0ceac3's proposal, 2026-10-10: L3Harris's Missile Solutions segment was named only in its
            # own sustainability report, under Mission).
            elif (q, value) in WEAPONS_FROM_CORE and n and n == harm_item and harm_level == 'core':
                pass
            elif n and n != '0' and int(n) in all_items and not type_citable(n, all_items, X_SECTIONS.get(q, ())):
                problems.append(f"x: {q}@{n}: item {n} is in \"{all_items[int(n)].get('section')}\"; cite one from "
                                f"{', '.join(type_reads + X_SECTIONS.get(q, ()))} (4.1)")
            if q not in LAYER_FIELDS:
                problems.append(f'x: {q} isn\'t one of the layer\'s hand-read questions')
                continue
            if not n:
                problems.append(f'x: {q} needs the item that settles it, or @0 with its 4.3 default (a staffing firm: its ad titles)')
            if n == '0':
                # 4.3: give 0 when no item settles it, and the default follows. A staffing firm's placement is the one question
                # whose 4.3 default is a reading: its own ad titles decide (source 0), so the level given is recorded, uncited.
                # Until 9.23.1 it was left out, on the belief that the server read the ad titles itself. It doesn't: 73 rows
                # scored as if nothing were known of whom they place (experiments/2026-10-11_staffing_placement_at0.ipynb).
                if q == 'staffing_placement':
                    if value in X_LEVELS[q]:
                        rubric['impact'][q] = value
                    else:
                        problems.append(f'x: {q}={value} isn\'t one of its levels: {" ".join(X_LEVELS[q])}')
                elif value != X_DEFAULTS.get(q):
                    problems.append(f'x: {q}={value}@0: with no item, {q} takes its default {X_DEFAULTS.get(q)} (4.3)')
                elif q in X_RECORD_DEFAULT or q in type_asks:
                    # asked, and no item settles it: recorded uncited (it earns nothing). 9.87.0 (goal agent 7): a type's own
                    # question too. Until then its default at @0 was left out, 'so the server applies its default'; but the layer
                    # read it as unasked (`missing`), scored near the type's mean and often above a stated fact: 374 stored
                    # answers (206 staffing firms' worker_pathways) lost a question that way (goal agent 6's gap, 9.85.0).
                    rubric['impact'][q] = value
                continue   # any other question at 0 is left out, so the server applies its default
            if q in X_LEVELS and value not in X_LEVELS[q]:
                problems.append(f'x: {q}={value} isn\'t one of its levels: {" ".join(X_LEVELS[q])}')
                continue
            rubric['impact'][q] = value
            if n:
                rubric['impact'][f'{q}_source'] = cite(n, q)
    # 4.3: every type in its table asks its own question; an answer without it would take the default unseen (cf's audit,
    # 2026-10-10: four answers recorded that way). Give it, citing its item, or @0 with the default.
    otype = next((v for line in fields.get('impact', []) for a, v, n, _ in TOKEN.findall(line)
                  if ALIASES['impact'].get(a, a) == 'organisation_type'), None)
    for q in TYPE_QUESTIONS.get(otype, ()):
        if q not in given_x:
            problems.append(f'x: type {otype} asks {q} (4.3): give it with the item that settles it, or {q}={X_DEFAULTS.get(q, "LEVEL")}@0')
    # 9.97.0 (goal agent 16): a college's graduation outcome is read by code from the College Scorecard line (scoringGuide
    # 10.65); the answer must say what the line says, unless the line is a namesake's (on notme:).
    if otype == 'university_or_college' and 'college_graduation_outcome' in given_x:
        # 9.99.2: each line against the median of its college's own predominant degree (federal_quality.line_gaps), not the
        # one median a stored line printed for every college that is not four-year.
        import federal_quality as fq
        gaps = [(g, p, n) for n, it in all_items.items() if n not in notme_items for g, p in fq.line_gaps(str(it.get('text') or ''))]
        if gaps:
            low = (sum(g for g, _, _ in gaps) / len(gaps) <= -10) and (sum(p for _, p, _ in gaps) / len(gaps) <= 0)
            want = 'below_median_without_more_pell' if low else 'not_shown'
            got = rubric['impact'].get('college_graduation_outcome', 'not_shown')
            if got != want:
                problems.append(f'x: college_graduation_outcome={got}: the College Scorecard line [{gaps[0][2]}] gives '
                                f'{want} (graduation 10+ points under the median of colleges awarding mostly its degree, with a '
                                f'Pell share not above theirs; scoringGuide 10.65, 9.99.2): give {want}' + (f'@{gaps[0][2]}' if low else '@0')
                                + ', or put the line on notme: if it is a namesake\'s')
    # 9.98.0 (the coordinator, 2026-10-21, chief a run 81): a school district's College Scorecard record is its adult
    # programme's (Morris County Vocational School District's 32 undergraduates; a BOCES's practical nursing programme),
    # not the district's work: no medal of a school or district may rest on it (scoringGuide 10.66).
    if otype == 'school_or_district':
        for line in fields.get('medals', []):
            for medal, level, n, _ in TOKEN.findall(line):
                if n and 'College Scorecard' in str((all_items.get(int(n)) or {}).get('text') or '')[:200]:
                    problems.append(f'medals: {medal}={level}@{n} rests on a College Scorecard record, which for a school district '
                                    'covers only its adult programme (scoringGuide 10.66): cite the district\'s own evidence or leave it out')
    # 4.3: a question asked of one type at some sizes only (SIZE_QUESTIONS). Asked: it must be given. Not asked: it must not be.
    size_ = rubric['audit'].get('organisation_size')
    type_ = rubric['impact'].get('organisation_type') or otype
    for q, (qtype, sizes) in SIZE_QUESTIONS.items():
        asked = type_ == qtype and size_ in sizes
        if asked and q not in given_x:
            problems.append(f'x: a {qtype} under 1,000 staff, or with no size found, is asked {q} (4.3): give it with the item that '
                            f'settles it, or {q}={X_DEFAULTS[q]}@0')
        elif not asked and q in given_x:
            problems.append(f'x: {q} is asked only of a {qtype} under 1,000 staff or with no size found (4.3): leave it out')
            rubric['impact'].pop(q, None)
            rubric['impact'].pop(f'{q}_source', None)
    # 9.33.0: the two questions asked of every employer, and what follows from them.
    if 'entity_kind' not in given_x:
        problems.append('x: entity_kind is asked of every employer: entity_kind=independent@ITEM, affiliate_with_own_board@ITEM (a section, '
                        'chapter or member with its own board or legal identity, inside a larger movement or system), or branch_or_unit@ITEM '
                        '(a campus, department, site or brand of a named parent); independent@0 when no item suggests otherwise')
    # 9.35.0: two more questions asked of every employer, and what follows from them.
    for q, how in (('job_kind', 'what most of its advertised jobs are'), ('labour_relations', 'a union, a strike or a finding against it'),
                   ('depth_of_need', 'how deep the need is that its main work meets')):
        if q not in given_x:
            problems.append(f'x: {q} is asked of every employer ({how}): {q}=LEVEL@ITEM from {" ".join(X_LEVELS[q])}; '
                            f'{q}={X_DEFAULTS[q]}@0 when no item shows it')
    job_ = rubric['impact'].get('job_kind')
    if job_ in hand_questions.HIRING_MODEL_FOR and rubric['audit'].get('hiring_model') not in hand_questions.HIRING_MODEL_FOR[job_]:
        problems.append(f'x: job_kind={job_} needs audit hiring={" or ".join(hand_questions.HIRING_MODEL_FOR[job_])}@ITEM beside it (scoringGuide 10.41)')
    # 9.35.1 (the owner's ruling): an enforcement or corrections agency takes the bottom marks.
    if rubric['impact'].get('purpose_government_or_public_agency') == 'enforcement_or_corrections' and rubric['impact'].get('harmful_business') != 'core':
        problems.append('x: purpose_government_or_public_agency=enforcement_or_corrections needs impact harmful=core@ITEM (the same item): policing, '
                        'prisons, probation and immigration enforcement take the bottom marks (the owner, 2026-10-12; scoringGuide 10.40). A unit whose '
                        'stated main work is de-escalation and peace without force is peace_and_de_escalation, harmful=none')
    if rubric['impact'].get('labour_relations') == 'recognised_union_or_works_council' and not any(t == 'unionised' for line in fields.get('tags', []) for t, _ in ITEM.findall(line)):
        warnings.append('labour_relations=recognised_union_or_works_council: give the `unionised` tag too, citing the same item')
    # 9.35.0: Philanthropy & Giving counts giving; the nonprofit status keeps its points here, set from the ownership answer.
    if own_level == 'nonprofit_or_charity':
        rubric['impact']['nonprofit_status'] = 'registered'
        if own_item:
            rubric['impact']['nonprofit_status_source'] = cite(own_item, 'nonprofit_status')
        for k, v, _, fact in (m for line in fields.get('medals', []) for m in TOKEN.findall(line)):
            if k == 'philanthropy' and v in ('gold', 'platinum', 'titanium') and not re.search(r'grant|donat|gave|giving|gives|award|raised|routed|processed|distributed|fundrais|crowdfund', fact, re.I):
                problems.append('medals: philanthropy at Gold or above for a nonprofit whose fact names no grants or donations. Since 9.35.0 the '
                                'medal counts money given to others, never the nonprofit status (the code records that) or its own programme '
                                'spending: drop it, or give the level its giving shows with the amount in the fact (scoringGuide 10.42)')
        if False:
            warnings.append('philanthropy at Gold or above for a nonprofit: since 9.35.0 the medal counts money given to others (grants, donations), '
                            'never the nonprofit status or its own programme spending; keep it only if the item shows that giving (scoringGuide 10.42)')
    # 9.71.0: money raised or routed for causes counts at a tenth of its yearly amount; check the level against the fact's amount.
    for k, v, _, fact in (m for line in fields.get('medals', []) for m in TOKEN.findall(line)):
        if k == 'philanthropy' and v in v11.MEDALS:
            said = giving_reading(fact)
            if said is None and not re.search(r'%|foundation|trust|volunteer|hours', fact, re.I):
                warnings.append(f'philanthropy={v}: its fact "{fact[:60]}" states no amount; every level needs a stated amount of money given, '
                                'raised or routed (or a share of profit, or a giving owner) in its item (scoringGuide 10.50)')
            elif said is not None and v11.medal_rank(said[0]) < v11.medal_rank(v) and not re.search(r'%|foundation|trust', fact, re.I):
                warnings.append(f'philanthropy={v}: its fact reads as {said[1]}, which is {said[0]}. Money raised or routed for causes counts '
                                'at a tenth of its yearly amount, a total over years as the total divided by the years (else a tenth): '
                                'check the level, or say in the fact how the amount is yearly and whether it is its own giving (scoringGuide 10.50)')
    # 9.35.0: staff discrimination, harassment or retaliation matters told in the summaries move the treatment answer.
    if rubric['qualityOfLife'].get('treatment') in (None, 'unknown') and re.search(
            r'\b(?:discriminat\w+|harass\w+|retaliat\w+)\b', summaries.get('audit', '') + ' ' + summaries.get('qol', ''), re.I):
        warnings.append('the summaries tell of discrimination, harassment or retaliation and qol treat= is not given: a settled or upheld '
                        'matter brought by staff is treat=mixed@ITEM at least, a class action, an agency finding or 3 or more such matters '
                        'treat=harassment_or_discrimination@ITEM; one unresolved claim leaves it as the reviews say (scoringGuide 10.41)')
    # 9.36.0: what the summaries tell and no level holds (the audit of 2026-10-12, section 8: remote work moved job_freedom in
    # 12% of the summaries that spoke of it, staff training moved career_growth in 6%, private equity read `stable` in a third).
    told = ' '.join(summaries.values())
    for part_, field_, default_, pattern, say in (
            ('qualityOfLife', 'job_freedom', 'some', r'\b(?:remote|hybrid|work(?:ing)? from home|telework|flexible (?:hours|schedul\w+))\b',
             'remote, hybrid or flexible work: qol free=high@ITEM when it is a stated policy or praised in 3 or more reviews'),
            ('qualityOfLife', 'career_growth', 'some', r'\b(?:tuition (?:reimbursement|assistance|support)|apprenticeship|residency program\w*|career ladder|leadership program\w*)\b',
             'named training or tuition support: qol career=strong@ITEM or above when the item shows the programme (very_strong and exceptional_investment have their own thresholds)'),
            ('audit', 'ownership_changes', 'unknown', r'(?<!no )(?<!not )(?<!nor )(?<!without )\bprivate[- ]equity\b(?! (?:sale|owner|buyer|deal) (?:appears|was found|is in))', 'a private equity owner: audit owners=private_equity_rollup@ITEM when it owns or bought the employer'),
            ('audit', 'leadership', 'steady', r'\b(?:no[- ]confidence|resign\w*|ousted|stepped down|placed on leave)\b',
             'a leader leaving or a no-confidence vote: audit lead=some_concerns@ITEM or serious_concerns@ITEM when it was forced or repeated')):
        answer = rubric[part_].get(field_)
        stable_pe = field_ == 'ownership_changes' and answer == 'stable'
        if (answer in (None, default_) or stable_pe) and re.search(pattern, told, re.I):
            warnings.append(f'the summaries tell of {say}; it is {answer or default_} now (scoringGuide 10.45)')
    kind_ = rubric['impact'].get('entity_kind')
    if kind_ == 'branch_or_unit':
        problems.append('x: entity_kind=branch_or_unit: a branch, department, site or brand of a larger employer is not graded by itself. '
                        '`drop` it with --why naming the parent it belongs under (section 3)')
    elif kind_ == 'affiliate_with_own_board':
        warnings.append('entity_kind=affiliate_with_own_board: its levels rest on its own record. A finding, death or settlement of the '
                        'parent, the movement or a sister body is stated in the summary as theirs and sets no level; their staff, '
                        'people-served and review numbers are not its own (scoringGuide 10.32)')
    problems += type_question_gaps(rubric, given_x, otype)
    problems += other_type_refusal(rubric, otype)
    grave_ = rubric['audit'].get('allegation_gravity') == 'grave'
    tie_ = rubric['impact'].get('matter_tie')
    if grave_ and 'matter_tie' not in given_x:
        problems.append('audit.grav=grave needs `x: matter_tie=LEVEL@ITEM`, how the death or abuse is tied to the employer: '
                        + ' '.join(X_LEVELS['matter_tie']) + ' (scoringGuide 10.31)')
    if grave_ and tie_ in NOT_COUNTED_TIES:
        problems.append(f'x: matter_tie={tie_}: a matter the employer was cleared of, a death not tied to its work, or staff killed or '
                        f'attacked by outsiders (unless an inquiry, court or regulator found it failed its duty of care: finding_of_fault) is '
                        f'stated in the summary and not counted (scoringGuide 31): audit.grav cannot be grave')
    if grave_ and rubric['impact'].get('legal_outcome') == DISMISSED:
        problems.append(f'audit.status={DISMISSED}: a matter dismissed, dropped or decided for the employer is not grave (scoringGuide 10.31)')
    for name, key_ in (('complain', 'complaint_themes'), ('praise', 'praise_themes')):
        picked = []
        for line in fields.get(name, []):
            for item, n in ITEM.findall(line):
                picked.append({'item': resolve(item, lists[key_], key_), 'source': cite(n, key_)})
        rubric['qualityOfLife'][key_] = picked
    import scorecard as _sc   # 9.35.0: a tag merged into another is recorded as the one it joined
    rubric['tags'] = [{'tag': resolve(_sc.TAG_MERGED_INTO.get(t, t), tag_names, 'tags') if tag_names else t, 'source': cite(n, 'tags')}
                      for line in fields.get('tags', []) for t, n in ITEM.findall(line)]
    for part in ('audit', 'qualityOfLife', 'impact'):
        for q, n in sources[part].items():
            rubric[part][f'{q}_source'] = n
        for (p, q), _ in enums.items():
            if p == part and f'{q}_source' not in rubric[part] and q not in ('allegation_gravity', 'legal_status', 'legal_pattern', 'governance',
                                                                           'operating_history', 'organisation_size'):
                rubric[part].setdefault(f'{q}_source', None)
    for q in NUMBERS:
        rubric['qualityOfLife'].setdefault(q, None)
    rubric['qualityOfLife'].setdefault('review_numbers_source', None)
    for name in ('audit', 'impact', 'qol'):
        for n in sorted({int(x) for group in re.findall(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]', summaries.get(name, '')) for x in re.findall(r'\d+', group)}):
            if n not in items:
                problems.append(f'{name} summary cites [{n}], which isn\'t in the evidence' + (' (a notme item)' if n in notme_items else ''))
        for sentence in uncited_sentences(summaries.get(name, '')):
            problems.append(f'{name} summary: a sentence cites no item: "{sentence[:90]}"')
        words = len(summaries.get(name, '').split())
        floor = summary_floor(name, rubric)
        if words < floor:
            problems.append(f'{name} summary: {words} words ({floor}-180 asked)')
    main = {'identified': True, 'location_fallback': ' '.join(fields.get('loc', [''])),
            'audit': {'summary': summaries.get('audit', '')}, 'impact': {'impactSummary': summaries.get('impact', '')},
            'qualityOfLife': {'employeeQualityOfLifeSummary': summaries.get('qol', '')}, 'rubric': rubric}
    medals = {}
    for k, _, _, levels, nothing in impact_call.questions():
        medals[k], medals[f'{k}_source'], medals[f'{k}_fact'] = nothing, None, None
    names = {k: ([lv for lv, _ in levels] + [nothing]) for k, _, _, levels, nothing in impact_call.questions()}
    for line in fields.get('medals', []):
        for k, value, n, fact in TOKEN.findall(line):
            if k not in names:
                problems.append(f'medals: {k} isn\'t a medal question')
                continue
            level = resolve(value, names[k], f'medals.{k}')
            if live_medal_levels(k) is not None and level not in live_medal_levels(k):
                # 9.90.0's half-steps and Diamond count only once the live scorecard holds them (the server would read an
                # unknown level as nothing found).
                problems.append(f'medals.{k}={level}: the live scorecard has no such level yet; use its metal ({level.split("_")[0]})')
            medals[k] = level
            if level not in ('none_found', 'not_shown'):
                if not n:
                    problems.append(f'medals.{k}={level} needs its cited item')
                medals[f'{k}_source'] = cite(n, f'medals.{k}')
                medals[f'{k}_fact'] = fact or None
    # 9.122.0 (the owner, 2026-10-25): the user-facing category chips, at least 3 values: the site's employer impact categories
    # it fits from its evidence, padded with none (python/chips.py). Stored as impact.chips; `add` refuses fewer or unknown values.
    chip_values = [v for line in fields.get('chips', []) for v in line.replace(',', ' ').split()]
    if not chip_values and _derive_chips_when_absent():
        import scorecard_v11 as _v
        chip_values = chips_mod.derive(rubric['impact'].get('organisation_type'), {**rubric['impact'], **medals},
                                       {t: [l for l in ls] for t, ls in _v.TYPE_CATEGORIES.items()})
    if chip_values or require_chips:
        problems += chips_mod.problems(chip_values)
    if chip_values:
        rubric['impact']['chips'] = chips_mod.pad([v for v in chip_values if v in chips_mod.CATEGORIES]) if not chips_mod.problems(chip_values) else chip_values
    # People helped (0.4.1): the count sets Reach's floor and Impact Measurement's Bronze, and a people-serving medal never
    # stands beside an empty Reach (the owner, 2026-10-11: "reach is a bit lacking, so make sure it keeps up with other medals").
    helped, helped_problems = parse_helped(fields.get('helped', []))
    problems += helped_problems
    people_medals = {k: medals[k] for k in v11.PEOPLE_KEYS if medals.get(k) in v11.MEDALS}
    best = max(people_medals, key=lambda k: v11.medal_rank(people_medals[k]), default=None)
    if helped is None and require_helped and not helped_problems:
        problems.append('helped: every answer says how many people a year its people-serving work reaches (0.4.1): '
                        '`helped: N people@ITEM"what is counted"` (or total), `helped: unknown` (such work, no count found) or '
                        '`helped: none` (no line of its work is in a people-serving category)')
    if helped and helped['state'] == 'none' and people_medals:
        problems.append(f'helped: none, but {best}={people_medals[best]} is people-serving work: give its count, or `helped: unknown`')
    if helped and helped['state'] == 'unknown' and not people_medals:
        warnings.append('helped: unknown, but no people-serving medal: `helped: none` unless a line of its work belongs in one')
    if helped and helped['state'] == 'counted':
        n = cite(helped['item'], 'helped')
        helped = with_span(helped, str(all_items[n].get('text') or '') if n in all_items else None)
        stated = helped_stated(helped)
        if n in all_items and not number_stated(helped['count'], str(all_items[n].get('text') or '')):
            if helped['unit'] == 'people' and helped['count'] >= 100 and number_stated(helped['count'] * 10, str(all_items[n].get('text') or '')):
                # 2026-11-01 (38 reviewers' rewrites): the writer divided the stated figure by ten itself and recorded it as plain people
                problems.append(f"helped: {helped['count']:,} people is a tenth of the {helped['count'] * 10:,} that item {n} states: never divide it yourself. "
                                f"A dated yearly count is recorded in full (`helped: {helped['count'] * 10} people@{n}\"...\"`); an undated total or a total over "
                                f"several years is `helped: {helped['count'] * 10} total@{n}\"...\"` and the code applies the tenth")
            else:
                warnings.append(f"helped: item {n} doesn't seem to state {helped['count']:,}: a count must be stated in its item, never estimated or added up")
        level = reach_from_people(helped['people'])
        scope = helped.get('scope')
        if require_helped and not scope:
            problems.append('helped: say whether the count covers the whole employer or one part of it: append `scope=whole` (its own '
                            'total of people served a year) or `scope=part` (one programme, site, service line or region; it can only '
                            'raise Reach), e.g. `helped: 6000 people@12"uninsured patients given medication" scope=part` (9.94.1)')
        if scope == 'part':
            stated = f"at least {stated}, one part of its work"
        if not people_medals:
            # 2026-11-04 (the owner: "Reach: the level follows the figure"): the count sets Reach by its bands even with no people-serving
            # medal beside it, so the figure stored with Reach never sits beside a lower level; the warning stays for a count that is
            # customers in general, which is `helped: none`.
            warnings.append(f"helped: {stated}, but no people-serving medal ({', '.join(v11.PEOPLE_KEYS)}): Reach counts the people its people-serving work reaches, "
                            f"so name the line of work these people are reached by, or the count is customers in general (helped: none); "
                            f"Reach follows the count either way")
        if level and v11.medal_rank(medals['reach']) < v11.medal_rank(level):
            warnings.append(f"from helped: reach {medals['reach']} -> {level} ({stated} [{n}]"
                            + (f", counted as {helped['people']:,} people" if helped['unit'] != 'people' else '')
                            + (f" a year over its {helped['years']} years" if helped.get('years') else '') + ')')
            medals['reach'], medals['reach_source'], medals['reach_fact'] = level, n, stated
        elif people_medals and scope == 'whole' and v11.medal_rank(medals['reach']) > v11.medal_rank(level or 'bronze'):
            # 9.94.0 (numbers first; the coordinator, 2026-10-20): a count sets Reach by its bands, both ways; the place clause
            # answers only when the count is `unknown`. 9.94.1: only a whole-employer count (`scope=whole`) lowers it; a partial
            # one, or one whose scope is unsaid (rows before 9.94.1), only raises it. Under 100 people it is Bronze: a people-serving medal never stands
            # beside an empty Reach (the owner, 2026-10-11).
            warnings.append(f"from helped: reach {medals['reach']} -> {level or 'bronze'} ({stated} [{n}]: the count sets Reach; "
                            f"the place clause applies only with helped: unknown)")
            medals['reach'], medals['reach_source'], medals['reach_fact'] = level or 'bronze', n, stated
        # 9.127.0 (scoringGuide 10.80): a count of people served alone never sets Impact Measurement; it needs measured results.
        needs, vulnerable = medals.get('essential_needs'), medals.get('serving_vulnerable')
        if needs in ('bronze',) and helped['count'] >= 10_000:
            warnings.append(f'essential_needs=bronze beside {stated}: silver when delivering it is its main work (10,000+ a year), gold when an '
                            f'outside source reports 100,000+ people a year')
        elif needs == 'silver' and helped['people'] >= 100_000:
            warnings.append(f'essential_needs=silver beside {stated}: gold when an outside source reports 100,000+ people a year, platinum at 1,000,000+')
        if vulnerable in ('bronze', 'silver') and helped['people'] >= (1_000 if vulnerable == 'bronze' else 10_000):
            warnings.append(f'serving_vulnerable={vulnerable} beside {stated}: if those counted are the group it serves, silver at 1,000+, gold at '
                            f'10,000+ (an audited report or an outside source), platinum at 100,000+ (an outside source)')
    placed = max((k for k in people_medals if k in REACH_BY_PLACE), key=lambda k: v11.medal_rank(people_medals[k]), default=None)
    if placed and medals['reach'] not in v11.MEDALS and (helped is not None or require_helped):
        problems.append(f"reach: {placed}={people_medals[placed]} is work delivered to people, and Reach is none_found. Give `helped:` its count, or "
                        f"reach by where that work is delivered ({REACH_PLACES}), cited to the item that shows it; it counts no higher "
                        f"than {people_medals[best]}, the best people-serving medal")
    # What a summary states that the answers leave out (2026-10-10: readers missed the tags and the worker ladder's $1M
    # line). Warnings, not refusals: read the item, then add the tag or raise the level.
    said = ' '.join(summaries.values())
    tagged = {t['tag'] for t in rubric['tags']}
    if re.search(r'Great Place [Tt]o Work|GPTW', said) and 'great_place_to_work' not in tagged:
        warnings.append('a summary names Great Place to Work: if its certification is current, add tags: great_place_to_work@N')
    # Sentence by sentence, skipping ones that say its staff aren't represented ("None of its US employees are represented by
    # a union": ServiceNow's 10-K, 15a740) or that no union was found.
    union_said = [s for s in re.split(r'(?<=[.])\s+', said)
                  if re.search(r'\bunion(?:ised|ized|s)?\b|collective (?:bargaining )?agreement|\b(?:Teamsters|SEIU|CUPE|UNISON|CWA)\b', s, re.I)
                  and not re.search(r'\b(?:none|no|not|non-union|nonunion)\b[^.]{0,60}\b(?:union|represented|collective)|found no\b', s, re.I)]
    if union_said and 'unionised' not in tagged:
        warnings.append('a summary names a union or a collective agreement: if its staff are represented, add tags: unionised@N')
    workers = next((p.get('worker_protection') for p in rubric.values() if isinstance(p, dict) and 'worker_protection' in p), None)
    if workers != 'serious':
        s = worker_million_clause(said)
        if s:
            warnings.append(f'workers is {workers or "none_found"}, but a summary states a $1M+ worker matter, which the ladder makes serious: "{s.strip()[:90]}"')
    own_form = next((p.get('ownership_structure') for p in rubric.values() if isinstance(p, dict) and 'ownership_structure' in p), None)
    # (Until 9.35.0 a nonprofit without Philanthropy Gold was warned here: the status is `nonprofit_status` now, set by code.)
    prod = next((p.get('product_service_health') for p in rubric.values() if isinstance(p, dict) and 'product_service_health' in p), None)
    if prod in (None, 'normal', 'strong_reputation'):
        for s in re.split(r'(?<=[.])\s+', said):
            if re.search(r'\brecall|attorney general|warning letter|immediate jeopardy|\bEMTALA\b|\bCFPB\b|\bFTC\b|BBB\b.*complain|'
                         r'(?:customers|patients|shoppers|students|buyers|guests|consumers)\W+(?:\w+\W+){0,3}class action', s, re.I) \
                    and not re.search(r'right-to-recall|workers|employees|staff|merger|securities|shareholder|found no\b|\bno (?:\w+ )?(?:recalls?|complaints?)\b', s, re.I):
                warnings.append(f'product health is {prod or "normal"}, but a summary names a recall, a regulator\'s action or customers\' '
                                f'suits (scoringGuide: some_problems or serious_problems): "{s[:90]}"')
                break
    company_, domain_ = claim_check.own_site(prompt)
    intake_problems, intake_warnings = intake_checks(rubric, sources, medals, summaries, all_items, company_, domain_)
    problems += intake_problems
    warnings += intake_warnings
    # Guardrails batch 1 (2026-10-25; accuracy_guard.py, the rules the server stops on: guardrails.md 11-16): the same checks as
    # the dev and release servers run on the stored answer, here before it is recorded.
    import accuracy_guard as ag
    ag_facts = {'helped': helped, 'popFigures': ag.population_figures(str(all_items[helped['item']].get('text') or '')) if helped and helped.get('state') == 'counted' and helped.get('item') in all_items else []}
    ag_found = ag.answer_problems({'audit': rubric['audit'], 'qualityOfLife': rubric['qualityOfLife'], 'impact': {**rubric['impact'], **medals}},
                                  summaries, items, notme_items, ag_facts, employer=key)
    for check_name, found in ag_found.items():
        for reason, message in found:
            if check_name == 'figures' or (reason == 'no scope' and not require_helped) or reason == 'negative sentence without a citation':
                continue   # figures: set above by `add` itself (Reach) or warned (size); no scope: asked under require_helped; uncited sentences: refused above
            problems.append(f'accuracy ({check_name}): {message}')
    number_problems, number_warnings = number_checks(rubric, sources, all_items, summaries, staff, company_)
    problems += number_problems
    warnings += number_warnings
    import hand_claim_checks as _hcc
    warnings += _hcc.medal_figure_warnings(fields, all_items)   # 2026-10-27 (fairness): a medal fact's figure its item does not state
    _ident = [str(x.get('domain') or '').lower().removeprefix('www.') for x in all_items.values() if str(x.get('section') or '').startswith(_type_sections())]
    _ident = [h for h in _ident if h and not any(a in h for a in _hcc.SIZE_AGGREGATORS) and 'propublica' not in h]
    _own = '.'.join(collections.Counter(_ident).most_common(1)[0][0].split('.')[-2:]) if _ident else ''
    warnings += _hcc.size_aggregator_warnings(fields, all_items, _own)   # 2026-10-27: an aggregator's headcount beside an own count
    # 2026-10-26 (the coordinator, after the spot check of hand answers published at add: 37.5% wrong): the mechanical claim checks
    # of hand_claim_checks: each figure in a summary sentence must be in an item that sentence cites, no quoted wording of five
    # words or more, and --staff must be stated as employees in the item the size line cites. add, update and update-check run
    # build, so all three refuse alike, with the reason.
    import hand_claim_checks
    problems += hand_claim_checks.problems(summaries, all_items, fields, staff)
    # 2026-10-27 (9.128.2, review batch 1: a rating or a category figure from a page of under 10 reviews or a search page, and a
    # theme resting on one review): the review numbers cite a main page of 10 or more reviews, and each theme two or more reviews.
    problems += hand_claim_checks.review_number_problems(rubric['qualityOfLife'], sources['qualityOfLife'], all_items, NUMBERS)
    problems += hand_claim_checks.theme_problems(rubric['qualityOfLife'], all_items)
    problems += hand_claim_checks.glassdoor_id_problems(fields, summaries, all_items)   # 2026-10-27: one Glassdoor employer per answer
    problems += hand_claim_checks.qol_number_problems(fields, all_items)   # 2026-10-27: each review number stated by its source item
    problems += hand_claim_checks.consistency_problems(fields, summaries, key)   # 2026-10-27: levels that agree with the answer's own summaries
    problems += hand_claim_checks.cited_item_contradictions(key, rubric, sources, summaries, all_items)   # 2026-10-28: au-batch2's defaults
    warnings += hand_claim_checks.cited_item_warnings(key, rubric, sources, summaries, all_items)   # 2026-10-28: a warning (half real)
    warnings += hand_claim_checks.grave_set_aside_warnings(fields.get('considered', []), all_items)   # 2026-10-28: Sandoz's deaths
    warnings += hand_claim_checks.idle_citation_warnings(key, summaries, all_items, fields)   # 2026-10-28: a cited item stating none of its sentence
    # 2026-10-27 (the owner's goal: the dry batch's narration and omissions). (e1) a summary sentence that narrates the search or the
    # evidence is refused, cited or not; (e2) every serious-matter item of the pack is cited or listed in `considered:` (notme items
    # are not in the pack, so they count as considered). add, update and update-check run build, so all three refuse alike.
    for name in ('audit', 'impact', 'qol'):
        problems += hand_claim_checks.narration_problems(name, summaries.get(name, ''))
    # (h, 9.128.0) claims with exact source spans: each cited item of a summary sentence has a support line whose excerpt is in the
    # item, and the sentence's figures, proper nouns and qualifiers are in its excerpts (hand_claim_checks.support_problems).
    # SUPPORT_REFUSES stays False until the owner decides: the dry measure (python/experiments/support_spans_2026_10_27/
    # measure_output.txt) refused 28 of 30 stored answers the graders found right, and caught 5 of their 19 errors.
    support = hand_claim_checks.support_problems(key, summaries, all_items, fields)
    if SUPPORT_REFUSES:
        problems += support
    else:
        warnings += [f'support (9.128.0, a warning until the owner decides): {p}' for p in support]
    problems += hand_claim_checks.omission_problems(fields.get('considered', []), all_items,
                                                    hand_claim_checks.cited_numbers(compact, notme_items), set_aside=notme_items)
    # (e3, 9.127.3) a serious-matter item declared notme or other_party: its reason names the other party the item names, and where
    # the item names the employer, says the entity is legally separate. The pack is read whole (the notme items are in it).
    considered_entries = hand_claim_checks.considered_entries(fields.get('considered', []))[0]
    # 2.0.0: a reason that says an entity is legally separate is checked against the pack too (legal_separation_problems)
    needs_pack = bool(notme_items) or any(reason in ('notme', 'other_party') or hand_claim_checks.LEGAL_CLAIM.search(detail or '')
                                          for reason, detail in considered_entries.values())
    try:
        full_items = claim_check.evidence_items(load_work(key)['prompt']) if needs_pack else {}
    except SystemExit:
        full_items = {}
        if needs_pack:
            problems.append('notme / other_party: the evidence pack is not readable, so the reason cannot be checked (hand_score.py prepare)')
    marking_problems, markings = hand_claim_checks.notme_marking_problems(key, notme_items, fields.get('considered', []), full_items,
                                                                          loc=' '.join(fields.get('loc', [])))
    problems += marking_problems
    problems += hand_claim_checks.legal_separation_problems(key, fields.get('considered', []), full_items, answer=compact)   # 2.0.0; 2.3.0: the answer
    warnings += [hand_claim_checks.marking_line(marking) for marking in markings]
    # 2026-10-26 (checker A): every item the answer cites must be in the pack and state something beyond its title. add_problems
    # runs build, so update-check and the reopen checks refuse alike.
    problems += [p for p in hand_claim_checks.empty_cite_problems(hand_claim_checks.cited_numbers(compact, notme_items), all_items)
                 if p not in problems]
    text = json.dumps(main, ensure_ascii=False)
    # A re-add that changes no summary is checked for copying against the evidence its writer had (`copied_from`): an item a
    # later search added can't have been copied from, though the summary may share a list of names with it (Vertex's
    # diseases, met in the Reach backfill).
    for score, found in claim_check.copying(text, copied_from or prompt).items():
        for f in found:
            problems.append(f"{score} summary copies {f['words']} words of item [{f['source']}]: \"{f['copied'][:80]}\"")
    if require_helped and copied_from is None:   # add / dry run / update-check of a fresh answer, not a stored row's re-add
        problems += [f'{w}' for w in warnings if ENFORCED_WARNING.search(w) and w not in problems]
    if problems:
        raise SystemExit(f'{key}: not recorded:\n  ' + '\n  '.join(problems))
    merged, _ = impact_call.merge(text, json.dumps({'medals': medals}), summary=False)
    # N2 (the owner, 2026-10-25: a numeric medal's answer holds its figure beside it): `<question>_number` for reach, philanthropy,
    # climate_solutions and nature_protected, the figure from the medal's fact (Reach: the helped count first), else null.
    # python/medal_numbers.py backfill writes the same field into the stored answers.
    import medal_numbers as mn
    doc = json.loads(merged)
    impact_part = doc.setdefault('rubric', {}).setdefault('impact', {})
    for question in mn.NUMERIC_MEDALS:
        impact_part[mn.field(question)] = mn.figure_from_fact(question, medals.get(f'{question}_fact'), (helped or {}).get('count'))
    return json.dumps(doc, ensure_ascii=False), warnings, helped


# 9.97.0: the College Scorecard line federal_quality.py writes (its graduation rate and Pell share beside their medians).
COLLEGE_LINE = re.compile(r'College Scorecard[^\n]*?graduation rate (\d+)% \(the median [^:]+: (\d+)%\); (\d+)% of '
                          r'undergraduates receive Pell grants[^(]*\(median (\d+)%\)')
NOTME = re.compile(r'^notme:\s*([\d,\s]+)$', re.M)
NOTME_LINE = re.compile(r'^notme:(.*)$', re.M)


def notme_numbers(compact):
    """The item numbers of the answer's `notme:` lines. The plain form is numbers and ranges (`17, 31, 50-59`); a line
    written as prose names its items in brackets (`Hays County (Texas) [20][39], [58]-[64]`), as 0ceac3's early rows did.
    Until 9.28.2 only a line of bare numbers was read, and a prose line was silently ignored, so 15 rows kept their
    namesakes' items in the evidence the code rules read. (set of numbers, [lines no number could be read from])"""
    numbers, unread = set(), []
    for rest in NOTME_LINE.findall(compact.partition('\n## ')[0]):
        text = rest.strip()
        if not text:
            continue
        bracketed = '[' in text
        found = list(re.finditer(r'\[(\d+)\](?:\s*[-–]\s*\[(\d+)\])?', text) if bracketed
                     else re.finditer(r'(?<![\w.])(\d+)(?:\s*[-–]\s*(\d+))?(?![\w.])', text))
        if not found or (not bracketed and re.search(r'[^\d,\s–-]', text)):
            unread.append(text[:80])
            continue
        for m in found:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            numbers.update(range(a, b + 1) if a <= b <= a + 500 else (a,))
    return numbers, unread


def without_items(prompt, numbers):
    """The prompt with those evidence items' lines removed (the others keep their numbers)."""
    if not numbers:
        return prompt
    drop = re.compile(r'^\[(' + '|'.join(str(n) for n in sorted(numbers)) + r')\]\s')
    return '\n'.join(line for line in prompt.split('\n') if not drop.match(line))


# Reader names of the small-model scoring workers (agent/hand_score_brief.md): their large-employer answers are held.
SMALL_MODEL_WORKERS = ('hk-', 'sn-')   # 'sn-': subagents of a stronger model (the 9.40.0 trial); held alike, scored as a session's hand answers


BACKFILLS = HERE / 'experiments' / 'hand_answers'
# Fields a backfill may hold that no line of a row carries: set by code from other answers when the row is recorded.
BACKFILL_CODE_SET = ('nonprofit_status',)


def backfilled(key):
    """{field: (level, item)} the harness (agreement.backfills) and the server's overlay (type_facts.overlay) read today for
    KEY's stored hand answer from hand_answers/*_backfill_*.jsonl (product kinds' were applied when read): questions defined
    after the answer was written, read later from its own evidence. A later file's answer to a field wins, as in the harness."""
    out = {}
    for file in sorted(BACKFILLS.glob('*_backfill_*.jsonl')):
        if file.name.startswith('product_kinds'):
            continue
        for line in file.read_text().split('\n'):
            if not line.strip().startswith('{') or f'"{key}"' not in line:
                continue
            row = json.loads(line)
            if row.get('key') != key or row.get('answer') == 'model':
                continue   # 9.101.0: a model answer's own backfill (its items are the model prompt's), never carried into a hand row
            fields = row.get('answers') or {'depth_of_need': row['level']}
            items = row.get('items') or ({'depth_of_need': row.get('item', 0)} if 'level' in row else {})
            for q, v in fields.items():
                if v:
                    out[q] = (v, int(items.get(q) or 0))
    return out


def head_fields(head):
    """{(line tag, question)} a compact's head lines answer ("medals: reach=silver@4" -> ('medals', 'reach'))."""
    return {(tag, q) for line in head.split('\n') if ':' in line
            for tag in (line.partition(':')[0].strip(),) for q in re.findall(r'\b([a-z_]+)=', line.partition(':')[2])}


def ledger_rows(key, tracked=None, last_only=False, need_compact=False):
    """The tracked ledger's rows whose key is KEY, in file order, or with last_only just the latest one (need_compact: the latest with
    a compact). 2026-10-31: the ledger is ~250 MB and these were read by decoding every line, for each review/fix/release/add call
    (0.36 s a call, twice per review). This searches the raw bytes (memory-mapped) for the key's text in both JSON spellings and
    decodes only the lines that contain it; the latest row is found by searching backwards, which is near the end for a fresh answer."""
    import mmap
    path = Path(tracked) if tracked else TRACKED
    if not path.exists() or path.stat().st_size == 0:
        return []
    needles = {json.dumps(key, ensure_ascii=False).encode('utf-8'), json.dumps(key).encode('utf-8')}

    def line_at(mm, pos):
        start = mm.rfind(b'\n', 0, pos) + 1
        stop = mm.find(b'\n', pos)
        return start, (len(mm) if stop < 0 else stop)

    def parse(mm, start, stop):
        try:
            row = json.loads(mm[start:stop])
        except ValueError:
            return None
        return row if isinstance(row, dict) and row.get('key') == key else None

    with path.open('rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        if last_only:
            end = len(mm)
            while end > 0:
                pos = max(mm.rfind(n, 0, end) for n in needles)
                if pos < 0:
                    break
                start, stop = line_at(mm, pos)
                row = parse(mm, start, stop)
                if row is not None and (row.get('compact') or not need_compact):
                    return [row]
                end = start
            return []
        starts = set()
        for needle in needles:
            pos = mm.find(needle)
            while pos >= 0:
                start, stop = line_at(mm, pos)
                starts.add(start)
                pos = mm.find(needle, stop)
        rows = []
        for start in sorted(starts):
            stop = mm.find(b'\n', start)
            row = parse(mm, start, len(mm) if stop < 0 else stop)
            if row is not None:
                rows.append(row)
        return rows


def removed_backfills(key, tracked=None):
    """9.101.1: the questions a tracked row of KEY answered and a LATER tracked row of KEY left out: a removal its writer
    or reviewer made on purpose (re-records start from the stored compact), so a backfill of that question is not carried
    back into the next re-record. A question no row ever answered (the backfill was never carried) is not one; the latest
    row is the stored answer, so a question it answers is never removed."""
    rows = [{q for _, q in head_fields(row['compact'].partition('\n## ')[0])}
            for row in ledger_rows(key, tracked) if row.get('compact')]
    if len(rows) < 2:
        return set()
    return set().union(*rows[:-1]) - rows[-1]


def carry_backfills(key, compact, prompt=None):
    """9.89.0 (goal agent 9): a re-add of a stored row (reach_backfill.py, a medal correction, any re-record word for word)
    replaces the stored answer a backfill is bound to, and the harness and the overlay never override a field the answer
    holds: `add` records an unwritten medal question as none_found and an unwritten type question as its default, so the
    backfill's answer was lost (goal agent 8: the 9.65.0 medal answers dropped to none_found on 377 re-records). Every
    backfilled answer the row does not give itself goes into the row: a medal question onto its `medals:` line, any other
    question onto its `x:` line, with the item it was read from. Given the PROMPT the row is recorded with, an answer citing an
    item that prompt no longer holds is not carried (nothing could check it).
    9.101.1 (review lead 2's tool problem): a backfilled answer one of the key's tracked rows once held and a later tracked
    row dropped is a removal (a reviewer's, or a re-type's: Falck's `main_activity_other`, Boston Medical Center's
    `quality_outcomes=gold@102`), and is never carried again; `removed_backfills` reads it from the rows.
    Returns (compact, [tokens added])."""
    head, sep, body = compact.partition('\n## ')
    lines = head.split('\n')
    medal_names = {k for k, *_ in impact_call.questions()}
    given = head_fields(head)
    added = []
    present = set(claim_check.evidence_items(prompt)) if prompt else None
    removed = removed_backfills(key)
    for q, (level, n) in sorted(backfilled(key).items()):
        if q in BACKFILL_CODE_SET or q in removed or (present is not None and n and n not in present):
            continue
        tag = 'medals' if q in medal_names else 'x'
        if (tag, q) in given or (tag == 'medals' and level in ('none_found', 'not_shown')):
            continue
        token = f'{q}={level}@{n}'
        hit = next((i for i, line in enumerate(lines) if line.startswith(tag + ':')), None)
        if hit is None:
            at = next((i for i, line in enumerate(lines) if line.startswith(('helped:', 'notme:'))), len(lines))
            if tag == 'x':
                at = next((i for i, line in enumerate(lines) if line.startswith('medals:')), at)
            lines.insert(at, f'{tag}: {token}')
        else:
            lines[hit] = lines[hit].rstrip() + ' ' + token
        added.append(token)
    return '\n'.join(lines) + sep + body, added


def answer_staff(prompt, compact, staff=0):
    """9.98.1: the staff the answer itself evidences: the worker's `--staff N` and the workforce headcount its cited size
    item states (`size=LEVEL@N` on the audit line; own_data.headcount_in, which skips population and people-served counts),
    the larger; 0 when it gives neither. `prompt` is the one the answer is recorded with (its notme: items removed), so a
    namesake's item never counts."""
    import claim_check
    m = re.search(r'\bsize=\w+@(\d+)', compact or '')
    item = 0
    if m:
        found = claim_check.evidence_items(prompt).get(int(m.group(1)))
        if found:
            item = own_data.headcount_in(found.get('text') or '')
    return max(int(staff or 0), item)


def evidence_employees(prompt):
    """The largest employee figure the evidence pack states, whatever its phrasing (2026-10-26): own_data's headcount and
    stated_employees, and any figure beside a word for its employees (hand_claim_checks.largest_employee_figure)."""
    import hand_claim_checks
    import own_data
    start = prompt.find('## Research evidence')
    evidence = prompt[start:] if start >= 0 else prompt
    return max(own_data.headcount_in(evidence), own_data.stated_employees(prompt), hand_claim_checks.largest_employee_figure(evidence))


def grave_findings(answer_text, prompt, name=''):
    """negative_gate.findings' gravest list for a built answer ([] when unreadable): what the gate always holds."""
    import negative_gate
    try:
        return negative_gate.findings(answer_text, prompt, name)['gravest']
    except Exception:   # noqa: BLE001 -- an answer the gate can't read is held by the size rules only
        return []


def previous_staff(db, key):
    """The `audit.staff_count` of the key's latest earlier stored answer that has one (0 when none): what an update or a
    re-add of a stored row carries forward when its writer passes no --staff (2026-10-24: 142 live answers lost it in
    version alignment's `-upd` re-adds, which passed none)."""
    try:
        rows = db.execute("SELECT answer FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND answer IS NOT NULL "
                          "ORDER BY answered_at_ms DESC", (key,)).fetchall()
    except Exception:   # noqa: BLE001 -- no table yet: nothing to carry
        return 0
    for (answer,) in rows:
        try:
            count = json.loads(answer)['rubric']['audit'].get('staff_count')
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if isinstance(count, int) and count > 0:
            return count
    return 0


def free_local_id(db, local_id, key):
    """`local_id`, or `local_id-r2`, `-r3` ... when a row of this key under it was already released: `add` never replaces a
    reviewed answer (INSERT OR REPLACE put a same-day, same-writer re-add over DCH Health System's released row and turned
    it back into a held one, 2026-10-24)."""
    def released(lid):
        return db.execute("SELECT 1 FROM ai_batch_review WHERE local_id = ? AND task = 'company-ai' AND key = ? AND status = 'released'",
                          (lid, key)).fetchone() is not None
    chosen, n = local_id, 1
    while released(chosen):
        n += 1
        chosen = f'{local_id}-r{n}'
    return chosen


def record(key, compact, note='', who='', require_helped=False, copied_from=None, staff=0, hold=False, carry_staff=False, require_chips=False,
           receipts=None):
    """receipts (2026-10-26, evidence_gateway.py): (session, required items, codes) from `add`'s check; stored with the answer."""
    if copied_from is not None:
        # A re-add of a stored row (its writer's evidence given): the backfills bound to the answer it replaces go into it.
        compact, carried = carry_backfills(key, compact, without_items(load_work(key)['prompt'], notme_numbers(compact)[0]))
        if carried:
            note = (note + '; ' if note else '') + 'backfilled answers carried into the row: ' + ' '.join(carried)
    work = load_work(key)
    prompt, name = work['prompt'], work['name']
    # `notme: 17, 31`: items the reader ruled to be about a namesake (an OSHA establishment of another firm, a same-named
    # company's suit). They leave the prompt this answer is recorded with, so neither the answer nor the code rules
    # (own data, completeness) can rest on them (cf's report, 2026-10-10: a namesake's 1990 OSHA citation raised three levels).
    notme = notme_numbers(compact)[0]
    prompt = without_items(prompt, notme)
    if not re.fullmatch(r'[A-Za-z0-9_-]{2,32}', who or ''):
        raise SystemExit('add needs --who NAME (your reader name, e.g. your session ref): every answer records who wrote it')
    run = ab.Run(keys=[key], large=False, verify_claims=False, negative=False)
    # An update, or a re-add of a stored row (copied_from), that passes no --staff keeps the staff count of the answer it
    # replaces; a fresh answer only warns that the earlier one had one.
    earlier_staff = 0 if staff else previous_staff(run.db, key)
    carried = 0
    if earlier_staff and (carry_staff or copied_from is not None):
        try:
            text, warnings, helped = build(key, compact, prompt, require_helped=require_helped, copied_from=copied_from, staff=earlier_staff, require_chips=require_chips)
            staff = carried = earlier_staff
        except SystemExit:   # the evidence no longer supports it (size rules): the answer stands without
            carried = 0
    if not carried and not staff:
        # 2026-10-28 (review passes 4-5: Blue Yonder, Yavapai County, Bayada had no staff_count, and the reviewers set it by hand
        # from the size line's item): a writer who passes no --staff gets the headcount its cited size item states
        derived = answer_staff(prompt, compact, 0)
        if derived:
            try:
                text, warnings, helped = build(key, compact, prompt, require_helped=require_helped, copied_from=copied_from, staff=derived, require_chips=require_chips)
                staff = carried = derived
            except SystemExit:   # the size rules refuse it: the answer stands without, as before
                carried = 0
    if not carried:
        text, warnings, helped = build(key, compact, prompt, require_helped=require_helped, copied_from=copied_from, staff=staff, require_chips=require_chips)
        if earlier_staff and not staff:
            warnings = list(warnings) + [f'the answer it replaces had staff_count {earlier_staff:,}: add --staff {earlier_staff:,} if an item still states it']
    # Who wrote it, shown with when on each employer in dev builds and in the medals view (the owner, 2026-10-10: "it should
    # say who scored it (which claude or gemini)"): one batch job per reader per day, its model `claude-hand:READER`.
    model = f'{MODEL}:{who}'
    local_id = free_local_id(run.db, f"hand-{datetime.date.today().isoformat()}-{who}", key)
    now = ab.now_ms()
    import pipeline_version
    with run.db:
        run.db.execute("""INSERT OR IGNORE INTO ai_batch_jobs (local_id, job_name, task, model, request_count, state, created_at_ms, finished_at_ms, collected)
                          VALUES (?, 'hand', 'company-ai', ?, 0, 'JOB_STATE_SUCCEEDED', ?, ?, 1)""", (local_id, model, now, now))
        run.db.execute("""INSERT OR REPLACE INTO ai_batch_items (local_id, task, key, employer_name, prompt_version, prompt, answer, answered_at_ms,
                          applied_at_ms, pipeline_version) VALUES (?, 'company-ai', ?, ?, '8.0', ?, NULL, NULL, ?, ?)""",
                       (local_id, key, name, prompt, ab.CHECKING, pipeline_version.FULL))
    rows = [(key, text, None)]
    rows = run.apply_pay_rule(local_id, rows)
    rows = run.apply_own_data(local_id, rows)
    rows = run.uncite_not_found_lines(rows)
    final = rows[0][1]
    large = bool(work.get('large')) or run.is_large_on_record(key)
    if not large:
        # 9.100.2: whatever the writer (until then only an hk-/sn- worker's answer was sized by its evidenced staff).
        # 9.31.5: 10,000+ employees stated in the evidence makes it large too (CLAUDE.md), as it does for a model answer:
        # prepare only marked 500+ open roles, so UBC (20,000 staff) and the University of Virginia went out unheld.
        # 9.31.7: `add --staff N`, the largest headcount the worker read in any item, its own searches included.
        # 9.98.1 (the coordinator, 2026-10-21): the answer's own evidenced staff decides when it gives one: the worker's
        # `--staff N` and the headcount its cited size item states (`size=LEVEL@N`, read from the prompt without its
        # notme: items). The header's counts are read only when the answer gives none, or when it answers 1,000+ staff
        # and its own figure stays under the line (a cited band item). Synapticure (101 staff; ZS's 15,000 in its
        # evidence), UMaine Fort Kent (Hannaford's 30,000) and OhioGuideStone (50,000 people served) had been held.
        employees = answer_staff(prompt, compact, staff)
        if not employees and not re.search(r'\bsize=(?:micro|small|medium)\w*@\d+', compact):
            # An answer that cites an item for fewer than 1,000 staff has given its own size: the header's counts (another
            # firm's, a population's) don't override it; --staff 10000+ still holds it.
            employees = ab.stated_employees(prompt)
        if employees < ab.LARGE_EMPLOYEES and re.search(r'\bsize=large', compact):
            # 9.31.6: or any evidence item states it, when the worker itself answered 1,000+ staff (NHS England and Save
            # the Children state their headcount outside the identity and records sections; the worker's own size answer
            # keeps a namesake's or a beneficiary count from holding a small employer).
            start = prompt.find('## Research evidence')
            employees = max(employees, own_data.headcount_in(prompt[start:] if start >= 0 else prompt))
        if employees >= ab.LARGE_EMPLOYEES:
            large, work['large'] = True, {'employees': employees}
    if not large:
        # 2026-10-26 (the coordinator, after a spot check: Otis, TimePartner, HH Health System and Randstad Deutschland had 10,000+
        # staff in their evidence): the hold reads the largest employee figure in the evidence pack and the open-role count,
        # whatever the writer passed. A --staff under 10,000 or a medium or small size item had kept the evidence's headcount unread.
        employees = max(evidence_employees(prompt), answer_staff(prompt, compact, staff))
        roles = run.open_roles([key]).get(key, 0)
        if employees >= ab.LARGE_EMPLOYEES or roles >= ab.LARGE_OPEN_ROLES:
            large = True
            work['large'] = {**({'employees': employees} if employees >= ab.LARGE_EMPLOYEES else {}),
                             **({'open_roles': roles} if roles >= ab.LARGE_OPEN_ROLES else {})}
    # 9.100.2: an answer the negative-findings gate would hold for a person's read (its gravest findings: severe legal or
    # enforcement matters, harassment or abuse, a scam, a grave matter; negative_gate.GRAVEST) is held too, whatever the
    # employer's size or the writer (CLAUDE.md).
    gravest = grave_findings(final, prompt, name)
    if gravest and not large:
        work['large'] = {'gate': 'negative', 'grave': gravest}
    held = large or bool(gravest)
    import hand_claim_checks as _hcc
    if not held and any(_hcc.CONTESTED in w for w in warnings):   # 2026-10-28: a contested affiliate set-aside is a reviewer's decision
        held = True
        work['large'] = {'hold': 'contested_affiliate'}
    hold_all = audits.hold_all_state(HOLD_ALL_HAND_ANSWERS, run.db)   # 2026-10-27: data-driven (the random audits' rate), or the override
    if hold_all['on'] and not held:
        # The switch (coordinator 2026-10-26; data-driven 2026-10-27): every worker hand answer waits for a reviewing session. The server
        # shows only rows applied above zero, so the employer keeps the answer it had live.
        held = True
        work['large'] = {'hold': 'hand_switch', 'hold_all': hold_all['why']}
    with run.db:
        run.db.execute('UPDATE ai_batch_items SET answer = ?, answered_at_ms = ?, applied_at_ms = ? WHERE local_id = ? AND key = ?',
                       (final, now, ab.HELD if held else None, local_id, key))
        if held:
            run.db.execute("""INSERT OR REPLACE INTO ai_batch_review (local_id, task, key, employer_name, held_at_ms, size_json, status)
                              VALUES (?, 'company-ai', ?, ?, ?, ?, 'held')""", (local_id, key, name, now, json.dumps(work.get('large'))))
    if receipts is not None:
        import evidence_gateway as eg   # 2026-10-26: the receipts of the items this answer cites, kept beside it
        session, required, codes = receipts
        eg.store_answer(local_id, key, session, who, required, codes)
    import hand_claim_checks
    marking_lines_ = [w for w in warnings if w.startswith(hand_claim_checks.MARKING)]
    if marking_lines_:   # 9.127.3: the accepted notme / other_party markings the review report lists
        import evidence_gateway as eg
        eg.record_markings(local_id, key, who, receipts[0] if receipts is not None else None, marking_lines_)
    TRACKED.parent.mkdir(parents=True, exist_ok=True)
    with TRACKED.open('a') as f:
        f.write(json.dumps({'key': key, 'name': name, 'by': model, 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
                            'local_id': local_id, 'prompt_hash': hashlib.sha1(prompt.encode()).hexdigest()[:16], 'compact': compact,
                            **({'helped': helped} if helped else {}),
                            # 2.21.0: the add's warnings, printed first for the reviewer (ai_batch review)
                            **({'warnings': [str(w)[:400] for w in warnings[:60]]} if warnings else {}),
                            # The model that wrote it (guardrail 13, the owner 2026-10-25): haiku, sonnet or fable; --model or HAND_SCORER_MODEL.
                            # 2026-11-03: a re-record workflow worker (a WHO like 'rw<random>': agent/workflows/rerecord_batch_v5*.js names its
                            # workers so, and starts every one of them with model: 'haiku') records haiku when no --model was given; 3,565 of its
                            # answers carried no model and failed guardrail 13 for that alone.
                            **({'writer_model': os.environ['HAND_SCORER_MODEL'].strip().lower()} if os.environ.get('HAND_SCORER_MODEL', '').strip()
                               else {'writer_model': 'haiku'} if re.fullmatch(r'r[wv][a-z0-9]{8,}', str(who)) else {})},
                           ensure_ascii=False) + '\n')
    if held:
        # 9.100.2 (goal agent 23's finding, 2026-10-22): a held answer is never released by `add` itself, whoever wrote it
        # and whatever its note says (nine large fix-ups by session writers had gone live unread). A reviewing session
        # reads it against its sources and releases it (`ai_batch.py review` / `release`, CLAUDE.md). `hold` (9.89.0) and
        # the small-model workers' hold (9.31.4) are kept as names for the same thing.
        why = ('a large employer' if large else ('the negative-findings gate: ' + '; '.join(gravest)) if gravest
               else f"the hold on every new hand answer (hold-all: {work['large'].get('hold_all', 'on')})")
        if note.strip():
            with run.db:
                run.db.execute("UPDATE ai_batch_review SET note = ? WHERE local_id = ? AND task = ? AND key = ? AND status = 'held'",
                               ('writer: ' + note.strip(), local_id, 'company-ai', key))
        print(f'{key}: recorded and held for review ({why}): a reviewing session reads it against its sources and releases it.'
              + (f' Warnings: {warnings}' if warnings else ''))
        return local_id, True
    print(f"{key}: recorded ({local_id}); the server applies it within a minute." + (f' Warnings: {warnings}' if warnings else ''))
    return local_id, False


# ── Who to score ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def old_keys():
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    return sorted(k for (k,) in db.execute("SELECT employer_key FROM scraped_employer_cache WHERE scorecard_json != '' AND json_valid(scorecard_json) "
                                           "AND json_extract(scorecard_json, '$.scorecardVersion') NOT IN ('v11')"))


def hand_answered():
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    return {k for (k,) in db.execute("SELECT key FROM ai_batch_items WHERE local_id LIKE 'hand-%' AND answer IS NOT NULL")}


def index_role_details(key):
    """(role details as the server writes them, the employer's name) from the search index: a job of the source that lists
    most of its jobs (the prompt's job comes from the main source), the newest with an address. ('', '') when it has none."""
    ix = ab.sqlite3.connect(f'file:{ab.INDEX_DB}?mode=ro', uri=True, timeout=60)
    main = ix.execute('SELECT component_id FROM jobs WHERE employer_key = ? GROUP BY component_id ORDER BY COUNT(*) DESC LIMIT 1', (key,)).fetchone()
    if not main:
        return '', ''
    job = ix.execute("""SELECT j.company, j.location, j.url, c.name, j.title FROM jobs j JOIN components c ON c.id = j.component_id
                        WHERE j.employer_key = ? AND j.component_id = ? ORDER BY (j.url IS NULL OR j.url = ''), j.seen_ms DESC LIMIT 1""",
                     (key, main[0])).fetchone()
    if not job:
        return '', ''
    company, location, url, source, title = (str(v or '').strip() for v in job)
    title = title.replace('"', "'")
    return (f'- Company: {company}\n- Location: {location}\n- Job posting URL: {url} (source: {source})\n'
            f'- A job it is hiring for: "{title}"'), company


def stored_requests(run, keys):
    """Requests built as ai_batch's published_requests builds them (today's template with the role details the server wrote),
    from each employer's own stored prompt (scraped_employer_cache.ai_prompt; published_requests scans the LLM cache per key,
    minutes each), for employers with jobs in the index."""
    import export_scorecard
    template = ab.PROMPT_TEMPLATE_FILE.read_text()
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    out, missing = [], []
    for key in keys:
        row = db.execute('SELECT name, ai_prompt FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        block = ab.ROLE_BLOCK.search(row[1] or '') if row else None
        if not run.has_jobs(key):
            missing.append(key)
            continue
        if not block:
            # 9.30.2: the server stores role details only for the employers it has queued (about 23,600 of 640,000). For any
            # other employer with jobs they are built here the same way, from a job of its main source in the search index
            # (the owner's plan of 2026-10-11 scores employers in the order of their vibe ranks, most of them never queued).
            details, name = index_role_details(key)
            if not details:
                missing.append(key)
                continue
            out.append({'task': 'company-ai', 'key': key, 'employerName': name, 'promptVersion': export_scorecard.PROMPT_VERSION,
                        'prompt': template.replace(ab.ROLE_TEMPLATE, details)})
            continue
        details = block.group(0)
        name = details.split('\n')[0].removeprefix('- Company: ').strip()
        if name.lower() != key:
            details = '\n'.join([f'- Company: {row[0].strip()}', *details.split('\n')[1:]])
            name = row[0].strip()
        out.append({'task': 'company-ai', 'key': key, 'employerName': name, 'promptVersion': export_scorecard.PROMPT_VERSION,
                    'prompt': template.replace(ab.ROLE_TEMPLATE, details)})
    if missing:
        print(f'{len(missing)} without stored role details or jobs: {missing[:10]}')
    return out


def middlemen_boards():
    """Keys of the job boards and feeds in server/data/middlemen.txt (an agency is graded as an agency; a board isn't graded)."""
    path = HERE.parent / 'server' / 'data' / 'middlemen.txt'
    out = set()
    for line in path.read_text().splitlines() if path.exists() else []:
        name, _, rest = line.partition('|')
        kind = rest.split('#')[0].split('|')[0].strip()   # 'Name | board | Reed   # note': the kind is the first field (15a740)
        if not line.startswith('#') and kind in ('board', 'feed'):
            out.add(' '.join(name.lower().split()))
    return out


# A country's entity ("randstad belgium nv") is a national business, not a town's branch.
COUNTRY_WORDS = frozenset('belgium belgie belgië belgique nederland netherlands france deutschland germany espana españa spain '
                          'italia italy portugal polska poland uk ireland austria osterreich österreich schweiz suisse switzerland '
                          'danmark denmark sverige sweden norge norway suomi finland luxembourg europe benelux international'.split())
LEGAL_FORMS = ('nv', 'bv', 'bvba', 'sa', 'sas', 'sarl', 'srl', 'gmbh', 'ag', 'kg', 'ltd', 'limited', 'oy', 'ab', 'as', 'a/s', 'spa', 'sl')


def researched_keys():
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    return {k for (k,) in db.execute("SELECT employer_key FROM scraped_employer_cache WHERE scorecard_json != ''")}


def branch_entities(keys, known):
    """Keys that are a town's legal entity of a brand already researched: "forum jobs lommel nv" beside "forum jobs nv" (15a740,
    2026-10-10: EURES files a national agency's branches as separate employers, whose research comes back nearly empty). Only
    when "<brand> <same legal form>" is itself a known key, so a firm's own national entity ("adecco personnel services nv")
    isn't caught by a bare brand."""
    out = {}
    for key in keys:
        words = key.split()
        if len(words) < 3 or words[-1] not in LEGAL_FORMS:
            continue
        for k in range(1, len(words) - 1):
            parent = ' '.join(words[:k] + [words[-1]])
            middle = ' '.join(words[k:-1])
            if parent != key and parent in known and 1 <= len(words) - 1 - k <= 3 and middle not in COUNTRY_WORDS:
                out[key] = parent
                break
    return out


def prepare_gemini(limit=0):
    """Work files for the employers whose live answer Gemini wrote and no hand answer exists (the owner, 2026-10-10: "go back &
    re-score by hand any gemini scored employers"), from the evidence that answer was asked with (its stored prompt): no new
    searches, and the reader sees the same items the model saw, never its answer (blind rule)."""
    PROMPTS.mkdir(parents=True, exist_ok=True)
    run = ab.Run(keys=None, large=True, verify_claims=False, negative=False)
    done = hand_answered() | {json.loads(f.read_text())['key'] for f in PROMPTS.glob('*.json')} | dropped_keys()
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    rows = db.execute("SELECT key, employer_name, prompt FROM ai_batch_items i WHERE task = 'company-ai' AND local_id NOT LIKE 'hand-%' "
                      "AND answer IS NOT NULL AND applied_at_ms > 0 AND prompt != '' AND answered_at_ms = (SELECT MAX(answered_at_ms) "
                      "FROM ai_batch_items j WHERE j.task = 'company-ai' AND j.key = i.key AND j.local_id NOT LIKE 'hand-%' AND j.answer IS NOT NULL "
                      "AND j.applied_at_ms > 0)").fetchall()
    boards = middlemen_boards()
    picked = [(k, n, p) for k, n, p in rows if k not in done and k not in boards and run.has_jobs(k)]
    if limit:
        picked = picked[:limit]
    roles = run.open_roles([k for k, _, _ in picked]) if picked else {}
    for key, name, prompt in picked:
        large = {'open_roles': roles[key]} if roles.get(key, 0) >= ab.LARGE_OPEN_ROLES else None
        work_file(key).write_text(json.dumps({'key': key, 'name': name or key, 'prompt': prompt, 'large': large, 'old': False,
                                              'gemini': True, 'prepared_at': ab.now_ms()}, ensure_ascii=False))
    print(f'Prepared {len(picked)} Gemini-scored employer(s) from their stored evidence ({len(rows)} with a live Gemini answer; '
          f'the rest are answered by hand, prepared already, boards, or without jobs).')


def merge_evidence(primary, extra):
    """primary's prompt with each evidence item of extra's that primary lacks (same URL, else same source and title) added to
    the end of its section, every item renumbered in order. For research under two names of one employer (prepare --as)."""
    def parse(prompt):
        lines = prompt.split('\n')
        start = next(i for i, l in enumerate(lines) if l.startswith('## Research evidence'))
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
        sections, order, current = {None: []}, [None], None
        for line in lines[start + 1:end]:
            if line.startswith('### '):
                current = line
                order.append(current)
                sections[current] = []
            else:
                sections[current].append(line)
        return lines, start, end, order, sections
    ident = lambda line: (re.search(r'<([^>]+)>\s*$', line) or re.match(r'^\[\d+\]\s*([^—]+)', line)).group(1).strip()
    lines, start, end, order, sections = parse(primary)
    _, _, _, extra_order, extra_sections = parse(extra)
    for title in extra_order[1:]:
        mine = sections.setdefault(title, [])
        if title not in order:
            order.append(title)
        have = {ident(l) for l in mine if re.match(r'^\[\d+\] ', l)}
        new = [l for l in extra_sections[title] if re.match(r'^\[\d+\] ', l) and ident(l) not in have]
        if new:
            mine[:] = [l for l in mine if l != '(no relevant public results found)'] + new
    out, number = [], 0
    for title in order:
        if title is not None:
            out.append(title)
        for line in sections[title]:
            if re.match(r'^\[\d+\] ', line):
                number += 1
                line = re.sub(r'^\[\d+\]', f'[{number}]', line)
            out.append(line)
    return '\n'.join(lines[:start + 1] + out + lines[end:])


def prepare(keys=(), old=False, next_n=0, max_spend=2.0, chunk=10, refresh=False, search_as=None):
    PROMPTS.mkdir(parents=True, exist_ok=True)
    run = ab.Run(keys=list(keys) or None, large=True, verify_claims=False, negative=False)
    config = run.load_manifest()['tasks']['company-ai']
    done = hand_answered() | {json.loads(f.read_text())['key'] for f in PROMPTS.glob('*.json')} | dropped_keys()
    if refresh and keys:
        # Fresh research for named keys whose work file is too thin to grade (a Gemini answer's stored evidence for a large
        # employer can be a few job-board pages: ARCO Companies, 2026-10-10); the new file replaces the old.
        done -= set(keys)
    if old or keys:
        requests = [r for r in stored_requests(run, old_keys() if old else keys) if r['key'] not in done]
    else:
        requests = [r for r in run.pick_requests('company-ai', next_n + len(done), hand_over=False) if r['key'] not in done][:next_n]
    legal_name = None
    if search_as and len(requests) == 1:
        # Search under the name the employer trades as (15a740, 2026-10-10: 'American International Group' found only namesakes'
        # reviews; its own pages say AIG). The key and the job stay its own; only the searches use the alias.
        # The searches read the company from the role block (search_first.record_for), so the alias goes there too.
        # The legal name's research is kept as well and merged in (its matters can be missing under the alias: AIG's
        # $126M SEC/DOJ resolution, 15a740's catch), so nothing the old file had is lost.
        legal_name = requests[0]
        requests = [{**requests[0], 'employerName': search_as,
                     'prompt': re.sub(r'^- Company: .*$', f'- Company: {search_as}', requests[0]['prompt'], count=1, flags=re.M)}]
    boards = middlemen_boards()
    skipped = [r['key'] for r in requests if r['key'] in boards]
    if skipped:
        print(f"{len(skipped)} job board(s) or feed(s) skipped (middlemen.txt: their ads name no employer to grade): {', '.join(skipped[:5])}")
        requests = [r for r in requests if r['key'] not in boards]
    branches = branch_entities([r['key'] for r in requests], done | researched_keys())
    if branches:
        print(f"{len(branches)} branch entit(ies) skipped (a town's legal entity of a brand already researched under '<brand> <form>'; "
              f"rename them to it): {', '.join(f'{k} -> {v}' for k, v in list(branches.items())[:8])}")
        requests = [r for r in requests if r['key'] not in branches]
    # A refresh rewrites the work file; the reader's own searches (0.3.1) are run again into the new one, free from the cache.
    own_searches = {r['key']: json.loads(work_file(r['key']).read_text()).get('own_searches', [])
                    for r in requests if refresh and work_file(r['key']).exists()}
    own_sites = {r['key']: json.loads(work_file(r['key']).read_text()).get('own_sites', [])
                 for r in requests if refresh and work_file(r['key']).exists()}
    roles = run.open_roles([r['key'] for r in requests]) if requests else {}
    for key, count in roles.items():
        if count >= ab.LARGE_OPEN_ROLES:
            run.large[key] = {'open_roles': count}
    prepared = 0
    for start in range(0, len(requests), chunk):
        if run.spent['research'] >= max_spend:
            print(f'Stopped at ${run.spent["research"]:.2f} of ${max_spend:.2f}: {len(requests) - start} left for a later run.')
            break
        part = requests[start:start + chunk]
        prompts = run.research(part, {**config, 'searchTiers': True})   # 9.31.0: lean or no paid search for small employers
        if legal_name and part[0]['key'] in prompts:
            under_legal = run.research([legal_name], config)
            if legal_name['key'] in under_legal:
                prompts[legal_name['key']] = merge_evidence(prompts[legal_name['key']], under_legal[legal_name['key']])
        for r in part:
            if r['key'] in prompts:
                work_file(r['key']).write_text(json.dumps({'key': r['key'], 'name': r['employerName'], 'prompt': prompts[r['key']],
                                                            'large': run.large.get(r['key']), 'old': bool(old), 'prepared_at': ab.now_ms()}, ensure_ascii=False))
                prepared += 1
                for entry in own_searches.get(r['key'], []):
                    own_search(r['key'], entry['queries'], basic=entry.get('provider') == 'parallel-basic', sites=own_sites.get(r['key'], []))
    print(f'Prepared {prepared} of {len(requests)}; research ${run.spent["research"]:.3f}.')


CLAIMS = WORK / 'claims'
DROPPED = WORK / 'dropped'

# ── The reader's own searches ─────────────────────────────────────────────────────────────────────────────────────────────
OWN_SEARCHES = '### Your own searches (hand_score.py search)'
# Own-search hits from the employer's own site or a company or charity register go here instead: a section whose title
# starts "What the employer is" is one the type and its x: questions may cite (org_type.READS, matched by prefix in add, the
# classifier and the layer), as the research's own identity items are. 27f644, 2026-10-11: a work file prepared under an alias
# (Q Jobs, Pelt) had every hit under "Your own searches", so its type could only be @0.
OWN_IDENTITY = "### What the employer is (your own searches: its own site and company or charity registers)"
REGISTERS = ('find-and-update.company-information.service.gov.uk', 'opencorporates.com', 'companyweb.be', 'kbopub.economie.fgov.be',
             'annuaire-entreprises.data.gouv.fr', 'pappers.fr', 'societe.com', 'kvk.nl', 'allabolag.se', 'proff.no', 'proff.se',
             'proff.dk', 'proff.fi', 'asiakastieto.fi', 'ytj.fi', 'virk.dk', 'brreg.no', 'zefix.ch', 'northdata.com', 'northdata.de',
             'unternehmensregister.de', 'handelsregister.de', 'sec.gov', 'projects.propublica.org', 'apps.irs.gov', 'guidestar.org',
             'candid.org', 'charitynavigator.org', 'acnc.gov.au', 'abr.business.gov.au', 'register-of-charities.charitycommission.gov.uk',
             'oscr.org.uk', 'ised-isde.canada.ca', 'apps.cra-arc.gc.ca', 'sam.gov',
             # State health agencies' profiles and filings of hospitals and systems (1d914e, 2026-10-11: Massachusetts CHIA's
             # High Public Payer class for Southcoast Health; California HCAI, formerly OSHPD; New York's facility profiles).
             'chiamass.gov', 'masshpc.gov', 'hcai.ca.gov', 'oshpd.ca.gov', 'profiles.health.ny.gov',
             # The new types follow-up (2026-10-22): the registers where employers with no identity item were found. Spain's
             # and Romania's trade-register mirrors (one company a page: BORME's gazette pages, which list hundreds, are
             # left out), EMIS's company profiles, and the US NPI register of health providers. register_names keeps
             # their namesakes out.
             'empresia.es', 'axesor.es', 'einforma.com', 'infoempresa.com', 'librebor.me', 'listafirme.ro',
             'termene.ro', 'risco.ro', 'emis.com', 'npiregistry.cms.hhs.gov')


REGISTER_NAME_STOP = set('the and inc llc ltd gmbh ggmbh e.v. vzw asbl corp corporation company foundation association society of for'.split())


def register_names(name, line):
    """Whether a register's item names this employer: two thirds of its name's distinctive words appear in it. Registers
    list namesakes too (2026-10-20, chief b run 41: a reroute filed a namesake's Creditreform and ProPublica entries under
    the identity heading; 2026-10-21, chief a run 79: the search filing did the same for Basalt and Atlant)."""
    words = [w for w in re.findall(r'[^\W\d_]{3,}', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower())
             if w not in REGISTER_NAME_STOP]
    text = unicodedata.normalize('NFKD', line).encode('ascii', 'ignore').decode().lower()
    return bool(words) and sum(w in text for w in words) * 3 >= len(words) * 2


def reroute(key, sites=()):
    """Moves the reader's own-search items from its own site or a register (OWN_IDENTITY's rule) out of "Your own searches"
    into the identity section, keeping every item's number, so earlier searches can settle the type after REGISTERS or
    --site changes. Items the research filed elsewhere stay where they are."""
    from urllib.parse import urlparse
    work = load_work(key)
    work['own_sites'] = sorted(set(work.get('own_sites', [])) | {d.lower().removeprefix('www.') for d in sites})
    prompt = work['prompt']
    own_sites = set(work['own_sites']) | {urlparse(m if '//' in m else '//' + m).netloc.lower().removeprefix('www.')
                                          for m in re.findall(r"^- Employer's website: (\S+)", prompt, re.M)}
    own_sites.discard('')
    on = lambda host, domains: any(host == d or host.endswith('.' + d) for d in domains)
    rows = prompt.split('\n')
    mine = next((i for i, l in enumerate(rows) if l == OWN_SEARCHES), None)
    if mine is None:
        print(f'{key}: no own searches to reroute.')
        return
    end = next((i for i in range(mine + 1, len(rows)) if rows[i].startswith('### ') or rows[i].startswith('## ')), len(rows))
    move = [i for i in range(mine + 1, end) if (m := re.match(r'^\[\d+\] ([^ ,:]+)', rows[i]))
            and (on(m.group(1).lower(), own_sites) or (on(m.group(1).lower(), REGISTERS) and register_names(work.get('name') or key, rows[i])))]
    if not move:
        work_file(key).write_text(json.dumps(work, ensure_ascii=False))
        print(f'{key}: nothing to move.')
        return
    lines = [rows[i] for i in move]
    rows = [l for i, l in enumerate(rows) if i not in set(move)]
    ident = next((i for i, l in enumerate(rows) if l == OWN_IDENTITY), None)
    if ident is None:
        mine = next(i for i, l in enumerate(rows) if l == OWN_SEARCHES)
        at = next((i for i in range(mine + 1, len(rows)) if rows[i].startswith('### ') or rows[i].startswith('## ')), len(rows))
        rows[at:at] = [OWN_IDENTITY] + lines
    else:
        at = next((i for i in range(ident + 1, len(rows)) if rows[i].startswith('### ') or rows[i].startswith('## ')), len(rows))
        rows[at:at] = lines
    work['prompt'] = '\n'.join(rows)
    work_file(key).write_text(json.dumps(work, ensure_ascii=False))
    print(f'{key}: moved {len(lines)} item(s) to "What the employer is" (numbers kept): '
          + ', '.join(re.match(r'^\[(\d+)\]', l).group(1) for l in lines))


def own_search_objective(name):
    """The objective sent with a reader's own searches (part of each search's cache key: search_db.py rebuilds it)."""
    return (f'Facts about the employer {name} for a reader grading it: what it is, its size, its record (lawsuits, '
            'fines, regulators, safety, workers, layoffs), its employees\' reviews and its real-world impact.')


def own_search(key, queries, basic=False, chars=600, sites=(), session=''):
    """The reader's own searches, added to the evidence (the owner, 2026-10-10: "suppliment the search results by doing your
    own web searching in addition ... we want to be very thorough in our grading & our research"). Each query goes through
    the pipeline's approved search API (Parallel, ScrapingPolicy.md "Employer research": snippets only, never the pages),
    its results filtered as research filters them (Content-Signal ai-input=no or search=no, AI-written pages, this site's own
    pages, pages already in the evidence) and appended as new items after the last one, so earlier citations keep their
    numbers and the answer can cite these and link them. Searches are cached: asking the same again costs nothing."""
    import search_first as sf
    from urllib.parse import urlparse
    work = load_work(key)
    prompt = work['prompt']
    provider = 'parallel-basic' if basic else 'parallel-fast'
    # The readers' own searches keep a cache of their own (hand-<provider>.jsonl). The pipeline's research cache had grown
    # to 1.4 GB, and SearchCache reads the whole file: every `search` call took most of a minute and several GB of memory
    # to look up queries that are almost never in it, which made the shared search lock the bottleneck of hand scoring
    # (52644d, 2026-10-11). A repeated query asked before the split costs its $0.001 again.
    cache = sf.SearchCache.shared(ab.RESEARCH_DIR / 'search_cache' / f'hand-{provider}.jsonl')
    robots = sf.RobotsSignals(ab.RESEARCH_DIR / 'robots_signals.json', sites=sf.research_sites.sites(),
                              site_rules=sf.research_sites.enforced())
    objective = own_search_objective(work['name'])
    have = set(re.findall(r'<(https?://[^>]+)>\s*$', prompt, re.M))
    last = max((int(n) for n in re.findall(r'^\[(\d+)\]', prompt, re.M)), default=0)
    lines, ident, cost, skipped = [], [], 0.0, 0
    # The employer's own site: its website line, and any the reader names (--site), kept for refreshes.
    work['own_sites'] = sorted(set(work.get('own_sites', [])) | {d.lower().removeprefix('www.') for d in sites})
    own_sites = set(work['own_sites']) | {urlparse(m if '//' in m else '//' + m).netloc.lower().removeprefix('www.')
                                          for m in re.findall(r"^- Employer's website: (\S+)", prompt, re.M)}
    own_sites.discard('')
    on = lambda host, domains: any(host == d or host.endswith('.' + d) for d in domains)
    # One request a query, each bringing its own ten results (9.31.3: 9.31.2 packed four queries to a request to save a cent an
    # employer, and the owner chose the fuller results: "yes please revert it. I like the thuroughness", 2026-10-12).
    # 2026-10-26: under a session every query asked counts against its budget (evidence_gateway.charged_searches); a refusal stops here.
    import evidence_gateway as eg
    with eg.charged_searches(session, key):
        hits = sf.search(provider, list(queries), objective, cache, employer=key, how='own')
    for _query, results, spent, cached in hits:
        cost += 0 if cached else spent
        for result in results:
            url = (result.get('url') or '')[:300]
            host = urlparse(url).netloc.removeprefix('www.')
            if not url or url in have or 'jobsearchforgood.com' in host or sf.is_ai_written(result) or robots.refusal(url):
                skipped += 1
                continue
            have.add(url)
            last += 1
            limit = sf.GOVERNMENT_MAX_CHARS if sf.is_government(host) else chars
            text = re.sub(r'\s+', ' ', result.get('text') or result.get('title') or '').strip()[:limit]
            dated = (result.get('date') or '')[:10] or sf.text_date(text)
            line = f"[{last}] {host}{', ' + dated if dated else ''}: {(result.get('title') or '').strip()[:120]} — {text} <{url}>"
            # A register's item counts as the employer's own only when it names it (register_names).
            own_item = on(host.lower(), own_sites) or (on(host.lower(), REGISTERS) and register_names(work.get('name') or key, line))
            (ident if own_item else lines).append(line)
    robots.save()
    rows = prompt.split('\n')
    for header, new in ((OWN_SEARCHES, lines), (OWN_IDENTITY, ident)):
        if not new:
            continue
        start = next((i for i, l in enumerate(rows) if l.startswith('## Research evidence')), None)
        if start is None:
            raise SystemExit(f'{key}: its work file has no research evidence section to add to.')
        end = next((i for i in range(start + 1, len(rows)) if rows[i].startswith('## ')), len(rows))
        mine = next((i for i in range(start + 1, end) if rows[i] == header), None)
        if mine is None:
            rows[end:end] = [header] + new
        else:
            at = next((i for i in range(mine + 1, end) if rows[i].startswith('### ')), end)
            rows[at:at] = new
    work['prompt'] = '\n'.join(rows)
    lines = sorted(lines + ident, key=lambda l: int(re.match(r'\[(\d+)\]', l).group(1)))
    work.setdefault('own_searches', []).append({'queries': list(queries), 'provider': provider, 'cost': round(cost, 4),
                                                'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
                                                'added': [int(re.match(r'\[(\d+)\]', l).group(1)) for l in lines]})
    work_file(key).write_text(json.dumps(work, ensure_ascii=False))
    print(f'{key}: {len(lines)} new item(s) from {len(queries)} search(es), ${cost:.4f}'
          f'{f"; {len(ident)} from its own site or a register, under What the employer is (citable for the type)" if ident else ""}'
          f'{f"; {skipped} left out (already in the evidence, this site, AI-written or opted out)" if skipped else ""}')
    for line in lines:
        print(re.sub(r'\s*<https?://[^>]+>\s*$', '', line)[:chars + 160])


def dropped_keys():
    path = DROPPED / 'dropped.json'
    return set(json.loads(path.read_text())) if path.exists() else set()


def drop(key, why):
    """Takes a key out of the queue for good, with the reason (a board, a name clash renamed away, a branch folded into its
    brand): its work file and any claim move aside, and prepare won't research it again."""
    DROPPED.mkdir(parents=True, exist_ok=True)
    path = DROPPED / 'dropped.json'
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = why
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    moved = 0
    f = PROMPTS / f'{slug(key)}.json'
    if f.exists():
        f.rename(DROPPED / f.name)
        moved += 1
    (CLAIMS / f'{slug(key)}.claim').unlink(missing_ok=True)
    print(f'{key}: dropped ({moved} work file(s) moved aside): {why}')


def claim_next(who, chars=110):
    """Claims the next prepared employer nobody has claimed or answered (several readers can share the work: one claim file
    per employer, created atomically) and prints its compact view."""
    import os
    CLAIMS.mkdir(parents=True, exist_ok=True)
    answered = hand_answered()
    # Keys a reader has seen a score or vibe grade of: never handed to that reader (blind rule; data in the work folder).
    skip = set((json.loads((WORK / 'blind_skip.json').read_text()) if (WORK / 'blind_skip.json').exists() else {}).get(who, []))
    # A job board or feed added to middlemen.txt after its work file was prepared isn't graded either (15a740, 2026-10-10).
    skip |= middlemen_boards()
    works = sorted((json.loads(f.read_text()) for f in PROMPTS.glob('*.json')), key=lambda w: (not w.get('old'), not w.get('gemini'), w.get('prepared_at', 0)))
    # A key whose jobs share an alias group with a hand-answered key is shown that answer already ('icon plc' beside 'icon';
    # 0ceac3, 2026-10-10): a second answer would only duplicate it.
    index = ab.sqlite3.connect(f'file:{HERE.parent / "server" / "cache" / "search_index.sqlite"}?mode=ro', uri=True, timeout=30)
    alias_of = lambda k: (index.execute('SELECT employer_alias_key FROM jobs WHERE employer_key = ? LIMIT 1', (k,)).fetchone() or [None])[0]
    answered_aliases = {a for a in map(alias_of, answered) if a} | answered
    for w in works:
        if w['key'] in answered or w['key'] in skip:
            continue
        alias = alias_of(w['key'])
        if alias and alias != w['key'] and alias in answered_aliases:
            continue
        try:
            fd = os.open(CLAIMS / f"{slug(w['key'])}.claim", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.write(fd, f'{who} {ab.now_ms()}'.encode())
        os.close(fd)
        print(f"# {w['name']} ({w['key']}){' LARGE ' + json.dumps(w['large']) if w.get('large') else ''}")
        print(compact_view(w['prompt'], chars))
        return w['key']
    print('Nothing prepared is left unclaimed: prepare more.')
    return None


# 2026-10-25 (the owner: every medal shown to every agent): the medal questions an agent is shown, by where each is answered.
# ownership_structure is an audit medal (its `audit:` line); organisation_type is the type's own points (`type=`); care_owners is
# derived by the code from ownership_structure for a care or education provider (never answered). accessibility is not in this
# list: it is merged into inclusive_workforce (scorecard_v11.MERGED_INTO), so no agent is asked it: a known gap for the owner
# (guardrails.md, batch 4). python/medal_visibility.py checks all of this against the live configuration.
DERIVED_CARE = 'care_owners'


def care_types():
    return set(json.loads((HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / 'layer.json').read_text())['overall'].get('careTypes', []))


def medal_rows():
    """(key, level names, default, where it is answered) for every medal an agent is shown: the impact call's, then the audit one
    and the type's own."""
    rows = [(k, [x for x, _ in lv], nothing, 'medals: line') for k, _, _, lv, nothing in impact_call.questions()]
    enums, _, _ = schema_enums()
    rows.append(('ownership_structure', list(enums.get(('audit', 'ownership_structure'), [])), DEFAULTS['audit'].get('ownership_structure', 'unknown'),
                 'audit: line (an audit medal)'))
    rows.append(('organisation_type', [], '-', "type=, the type's own points (its levels: `levels`, impact)"))
    return rows


# 2026-10-25: the conditional type questions an agent is shown too (asked only when the condition holds, so `kinds` says it):
# agency_standing is asked of a staffing firm under 1,000 staff or with no size found (SIZE_QUESTIONS, 4.3); purpose_customers of a
# software, IT or business-services firm whose product_purpose is a business product or service (type_question_gaps, 9.118.1).
CONDITIONAL_SHOWN = {
    'agency_standing': (('staffing_or_recruiting',), 'a staffing firm under 1,000 staff, or with no size found'),
    'purpose_customers': (('software_or_internet', 'it_services_or_consulting', 'business_services'),
                          'a business product or service (product_purpose)'),
}


def conditional_shown(org_type):
    return [q for q, (types, _) in CONDITIONAL_SHOWN.items() if org_type in types]


def shown_keys(org_type):
    """The question keys an agent is shown for this type: every medal (medal_rows), the type's own questions and its conditional
    ones (CONDITIONAL_SHOWN), and care_owners for a care or education provider. python/medal_visibility.py writes this list."""
    keys = [key for key, *_ in medal_rows()]
    keys += list(TYPE_QUESTIONS.get(org_type, ()))
    keys += conditional_shown(org_type)
    if org_type in care_types():
        keys.append(DERIVED_CARE)
    return keys


def kinds(org_type):
    """A type's own question(s) as the scorer needs them: each level, its tier or points, and what it takes; and every medal the
    type's agent is shown (2026-10-25: the medals, then the type's questions, then care_owners for a care provider)."""
    import json as _json
    labels = {}
    for name in ('layer.json',):   # 9.101.0: the one layer (layer_hand.json retired)
        labels.update(_json.loads((HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / name).read_text())['labels']['questions'])
    print(f'medals every {org_type} is shown (give =LEVEL@ITEM"short fact" on the medals line, unless the row says otherwise):')
    for key, level_names, nothing, where in medal_rows():
        print(f"  {key}: {' '.join(level_names)}  [default {nothing}; {where}]")
    if org_type in care_types():
        label = labels.get(DERIVED_CARE, {})
        print(f"  {DERIVED_CARE}: {' '.join(label.get('names', {}))}  [derived by the code from ownership_structure, never answered; "
              f"{label.get('ask', '')}]")
    questions = TYPE_QUESTIONS.get(org_type, ())
    if not questions and not conditional_shown(org_type):
        print(f'{org_type}: no question of its own (types: {" ".join(sorted(TYPE_QUESTIONS))})')
    for q in list(questions) + conditional_shown(org_type):
        label = labels.get(q, {})
        asked_when = '' if q in questions else f"   [asked only of {CONDITIONAL_SHOWN[q][1]}]"
        print(f"x: {q}=LEVEL@ITEM   {label.get('ask', '')}   [with no item: {q}={X_DEFAULTS.get(q, 'LEVEL')}@0]{asked_when}")
        for level in label.get('names', {}):
            tier = product_kinds.tier(q, level)
            print(f"   {level}{f' [{tier} tier]' if tier else ''}: {label.get('details', {}).get(level, '')}")


def levels():
    """Every answer the compact form takes, from the live schema and the impact call: alias = question, its levels (best
    first, † = needs its item even in the model's prompt), the default when you leave it out; the medal questions and their
    levels; the layer's type questions; tags and review themes."""
    enums, lists, tag_names = schema_enums()
    dagger = daggered()
    for part, tag in (('audit', 'audit'), ('qualityOfLife', 'qol'), ('impact', 'impact')):
        print(f'{tag}:')
        alias_of = {v: k for k, v in ALIASES[part].items()}
        for (p_, q), values in enums.items():
            if p_ != part:
                continue
            shown = ' '.join(v + ('†' if v in dagger.get(q, set()) else '') for v in values)
            print(f"  {alias_of.get(q, q)} = {q}: {shown}  [default {DEFAULTS[part].get(q, '-')}]")
        if part == 'qualityOfLife':
            for q in sorted(NUMBERS):
                print(f"  {alias_of.get(q, q)} = {q}: a number from the review site with the most reviews (give nsrc=ITEM once)")
    print('medals (impact call; give =LEVEL@ITEM"short fact"; 2026-10-25: every one an agent is shown, with its line):')
    for key, level_names, nothing, where in medal_rows():
        print(f"  {key}: {' '.join(level_names)}  [default {nothing}; {where}]")
    print('x (the type\'s own question, only for the types in howToGradeEvidenceBased.md 4.3):')
    import json as _json
    layer = _json.loads((HERE.parent / 'server' / 'prompts' / 'company_ai_v8' / 'layer.json').read_text())
    hand_layer = layer   # 9.101.0: the one layer (layer_hand.json retired)
    for q, v in {**hand_layer['labels']['questions'], **layer['labels']['questions']}.items():
        if q in LAYER_FIELDS:
            print(f"  {q} [{v.get('askedOf', '')}]: {' '.join(v['names'])}")
    print('   what each level of a type\'s question takes, and its tier: python3 python/hand_score.py kinds TYPE')
    print('x (asked of every employer; any section may be cited):')
    print(f"  job_kind: {' '.join(X_LEVELS['job_kind'])}  [not_shown@0 when no item shows it]")
    print(f"  labour_relations: {' '.join(X_LEVELS['labour_relations'])}  [none_shown@0 when no item shows it]")
    print(f"  depth_of_need: {' '.join(X_LEVELS['depth_of_need'])}  [what its MAIN work meets; commercial_or_other@0 for an ordinary business]")
    print(f"  entity_kind: {' '.join(X_LEVELS['entity_kind'])}  [independent@0 when no item suggests otherwise]")
    print(f"  matter_tie (required with grav=grave): {' '.join(X_LEVELS['matter_tie'])}")
    print(f"audit status also takes: {DISMISSED}@ITEM (the most serious matter was dismissed, dropped or decided for the employer)")
    print('tags:', ' '.join(tag_names))
    for key_, values in lists.items():
        print(f'{key_}:', ' '.join(values))


def helped_list(who=''):
    """The `helped:` lines of the latest row per employer (internal: 0.4.1), and how many rows have none yet."""
    last = {}
    for line in TRACKED.open():
        if line.strip():
            r = json.loads(line)
            last[r['key']] = r
    shown, counts = [], {'counted': 0, 'unknown': 0, 'none': 0, 'no line': 0}
    for key, r in sorted(last.items()):
        if who and not r['by'].endswith(':' + who):
            continue
        helped = r.get('helped') or parse_helped(parse_compact(r['compact'])[0].get('helped', []))[0]
        counts[helped['state'] if helped else 'no line'] += 1
        if helped and helped['state'] == 'counted':
            given = re.search(r'\breach=([a-z]+)', r['compact'])
            reach = max((given.group(1) if given else None, reach_from_people(helped['people'])), key=v11.medal_rank)
            shown.append((helped['people'], f"{helped['count']:>13,} {helped['unit']:<6} [{helped['item']}] {key} ({r['by'].split(':')[-1]}): "
                                            f"{helped['what']}; reach {reach or 'none'}"))
    for _, line in sorted(shown, reverse=True):
        print(line)
    print(', '.join(f'{n} {state}' for state, n in counts.items()))


def status():
    prepared = [json.loads(f.read_text()) for f in PROMPTS.glob('*.json')] if PROMPTS.exists() else []
    answered = hand_answered()
    db = ab.sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    applied = db.execute("SELECT count(*) FROM ai_batch_items WHERE local_id LIKE 'hand-%' AND applied_at_ms > 0").fetchone()[0]
    v11 = db.execute("SELECT count(*) FROM scraped_employer_cache WHERE scorecard_json != '' AND json_valid(scorecard_json) "
                     "AND json_extract(scorecard_json, '$.scorecardVersion') = 'v11'").fetchone()[0]
    print(f'prepared {len(prepared)}, answered by hand {len(answered)}, applied {applied}; employers scored by the current scorecard: {v11}; '
          f'old-pipeline left: {len([k for k in old_keys() if k not in answered])}')
    todo = [w['key'] for w in prepared if w['key'] not in answered]
    print('next to read:', todo[:15])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('prepare')
    p.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    p.add_argument('keys', nargs='*')
    p.add_argument('--old', action='store_true')
    p.add_argument('--next', type=int, default=0)
    p.add_argument('--max-spend', type=float, default=2.0)
    p.add_argument('--gemini', action='store_true', help="employers Gemini scored, from their answer's stored evidence (no searches)")
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--refresh', action='store_true', help='research the named keys again, replacing their work files')
    p.add_argument('--as', dest='search_as', default=None, help='with one key: search under this trading name (e.g. AIG)')
    dp = sub.add_parser('drop')
    dp.add_argument('key')
    dp.add_argument('--why', required=True)
    v = sub.add_parser('view')
    v.add_argument('key', nargs='?')
    v.add_argument('--session', default='', help='2.0.0: the reader\'s evidence session (the hook names it; the view is read-only, no gate)')
    v.add_argument('--chars', type=int, default=None, help='a short preview of each item, this many characters (default: every item whole)')
    v.add_argument('--instructions', action='store_true')
    v.add_argument('--items', default='', help='comma-separated item numbers to print in full')
    v.add_argument('--local-id', default='', help="show this answer's own stored prompt (ai_batch_items.local_id) instead of the "
                   "one view picks (the held answer, else the latest published one)")
    a = sub.add_parser('add')
    a.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    a.add_argument('key')
    a.add_argument('file')
    a.add_argument('--note', default='')
    a.add_argument('--who', default='', help='your reader name (required): recorded as the answer\'s writer')
    a.add_argument('--model', default='', help='the model you run on (haiku, sonnet or fable): recorded as the answer\'s writer_model; guardrail 13 needs it from 2026-10-26')
    a.add_argument('--staff', type=int, default=0, help='the largest staff count any item states (your own searches included); 10,000+ holds the answer')
    a.add_argument('--session', default='', help='your evidence session (evidence_gateway.py session start --who NAME): every cited item needs a '
                   'receipt from it (2026-10-26); required for every add')
    a.add_argument('--dry-run', action='store_true', help='run add\'s checks and the receipt check; record nothing')
    a.add_argument('--section', default='', choices=('', 'audit', 'impact', 'qol'), help='2.5.0: a section writer\'s partial answer: a dry check of its own '
                   'lines only (--dry-run; packets.section_dry_report); the other sections are checked by their writers')
    a.add_argument('--all-problems', action='store_true', dest='all_problems', help='with --dry-run: report EVERY problem at once, each with the '
                   'line to change (packets.dry_report, 2.1.0-prep); the default dry run stops at the first gate that refuses')
    a.add_argument('--seal', default='', help="the seal line of your prompt (manual.py render): a manual session's first gated command carries it")
    a.add_argument('--verified-by', default='', dest='verified_by', help="1.6.0: the verify phase's NAME (its own session's NAME; a verifier never "
                   "verifies its own draft). --who is then the draft's writer; the verified answer keeps both names")
    sub.add_parser('status')
    hl = sub.add_parser('helped', help='the people-helped lines on record (internal, 0.4.1)')
    hl.add_argument('--who', default='')
    sub.add_parser('levels')
    up = sub.add_parser('update', help="version alignment (2026-10-24): an update task: the stored answer with only the lines a newer version changed to re-answer")
    up.add_argument('key')
    uc = sub.add_parser('update-check', help='dry: an update task\'s edited file passes today\'s checks and changes only its lines')
    uc.add_argument('key')
    uc.add_argument('file')
    uc.add_argument('--session', default='', help='2.3.0 (9.128.4): the worker\'s session, which the hook requires; the dry check is read-only, so it is accepted and not used')
    ss = sub.add_parser('support-sync', help='2026-10-27: move each support line to the sentence that cites its item (no excerpt written)')
    ss.add_argument('key')
    ss.add_argument('file')
    ss.add_argument('--session', required=True, help='the agent\'s session: the file is read and written through files.py under its role')
    kn = sub.add_parser('kinds', help="a type's own question: every level, its tier and what it takes (9.35.0)")
    kn.add_argument('type')
    kn.add_argument('--session', default='', help='2.3.0 (9.128.4): the agent\'s evidence session, which the hook requires of every command it allows; '
                    'kinds is read-only (no gate), so the session is accepted and not used')
    n = sub.add_parser('next')
    n.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    n.add_argument('--who', required=True)
    n.add_argument('--chars', type=int, default=110)
    s = sub.add_parser('search', help="your own searches, added to KEY's evidence as citable items (howToGradeEvidenceBased.md 0.3.1)")
    s.add_argument('key')
    s.add_argument('queries', nargs='+')
    rr = sub.add_parser('reroute', help="move own-search items from its own site or a register into 'What the employer is' (numbers kept)")
    rr.add_argument('key')
    rr.add_argument('--site', action='append', default=[])
    s.add_argument('--site', action='append', default=[], help="the employer's own site's domain (e.g. qjobs.be): its hits go under "
                   "What the employer is, which the type may cite (its website line counts already)")
    pc = sub.add_parser('pack-check', help='dry: whether the items each hand answer cites are in the pack add validates against (2026-10-26)')
    pc.add_argument('keys', nargs='+')
    s.add_argument('--basic', action='store_true', help="Parallel's basic mode ($0.005 a request, deeper) instead of fast ($0.001)")
    s.add_argument('--chars', type=int, default=600)
    s.add_argument('--why', default='', help=coordinator_auth.WHY_HELP)
    s.add_argument('--session', default='', help='your evidence session (evidence_gateway.py session start --who NAME --role worker): '
                   'its search budget counts every query (2026-10-26); without one only a coordinator with a token (JSFG_COORDINATOR_TOKEN) may search')
    p.add_argument('--session', default='', help='with a worker or checker session: the paid searches prepare asks count against its budget')
    args = parser.parse_args(argv)
    coordinator_auth.set_why(getattr(args, 'why', ''))
    import evidence_gateway as eg_seal   # 2026-10-27 (O2): the seal of a manual session's first gated command
    eg_seal.set_request_seal(getattr(args, 'seal', ''))
    if args.command == 'prepare':
        if args.gemini:
            prepare_gemini(limit=args.limit)
        else:
            # 2026-10-26: prepare runs paid searches: its session's role and budget decide (none: a coordinator's shell only)
            import evidence_gateway as eg
            eg.authorise(args.session or None, 'prepare', key=','.join(args.keys))
            with eg.charged_searches(args.session, ','.join(args.keys) or 'queue'):
                prepare(args.keys, old=args.old, next_n=args.next, max_spend=args.max_spend, refresh=args.refresh, search_as=args.search_as)
    elif args.command == 'drop':
        drop(args.key, args.why)
    elif args.command == 'view':
        if args.instructions:
            print(impact_call.questions_text())
        if args.key:
            prompt, header = view_prompt(args.key, args.local_id)
            print(VIEW_HEADER)
            print(header)
            if args.items:
                wanted = {int(n) for n in args.items.split(',') if n.strip()}
                for n, item in sorted(claim_check.evidence_items(prompt).items()):
                    if n in wanted:
                        text = ' '.join(str(item.get('text') or '').split())
                        print(f"[{n}] {item.get('domain', '')} {item.get('date', '')}: {text if args.chars is None else text[:args.chars]}")
            elif args.chars is None:
                print(whole_view(prompt))
            else:
                print(compact_view(prompt, args.chars))
    elif args.command == 'add':
        is_update = (args.note or '').strip().lower().startswith('update')
        if is_update:
            # An update task's answer is added only when update-check passes (2026-10-24: a worker chained `add` after an
            # update-check that said "not ready", and two audit lines outside the update were saved).
            sys.path.insert(0, str(HERE / 'experiments' / 'version_align_2026_10_24'))
            import update as version_update
            version_update.update_check(args.key, args.file)
        with deriving_chips_when(is_update):   # 2026-10-30: this thread only, for the whole of 'add' (record()/build() reads it)
            if args.model:
                os.environ['HAND_SCORER_MODEL'] = args.model
            compact = Path(args.file).read_text()
            compact, layout = normalize_layout(compact)   # 2026-10-27: support lines among the sentences, S# labels
            compact, typed = type_from_purpose(compact)   # 2026-10-27: the type its purpose answer names
            compact, moves = sync_support(compact)   # 2026-10-27: support lines on the sentence that cites their item (support-sync)
            layout = layout + typed + ([f'{len(moves)} support line(s) moved to the sentence that cites their item'] if moves else [])
            if layout:
                Path(args.file).write_text(compact)
                print(f'{args.key}: the file\'s layout was put right and saved ({"; ".join(layout)}); line numbers below are the saved file\'s')
            # 2026-10-26 (evidence_gateway.py): every add needs a session whose receipts cover the items the answer cites (for an update,
            # the items its changed lines cite). Every writer, a coordinator's included: the guardrail (evidence receipts) needs receipts on
            # every hand answer from the cutover, so an answer without them would fail the dev server.
            import evidence_gateway as eg
            if not args.session:
                raise SystemExit(f'{args.key}: add needs --session S (python3 python/evidence_gateway.py session start --who {args.who or "NAME"}); '
                                 'every cited item must be opened whole in that session first (2026-10-26)')
            if args.section:   # 2.5.0: a section writer's partial: its own lines, every problem at once (records nothing)
                if not args.dry_run:
                    raise SystemExit(f'{args.key}: add --section is a dry check: add --dry-run --section {args.section} (manual 2.5.0)')
                import packets
                print(packets.section_dry_report(args.key, args.file, args.session, args.who, args.section, staff=args.staff, note=args.note))
                return
            if args.dry_run and args.all_problems:   # 2.1.0-prep: every problem at once, each with its line (records nothing)
                import packets
                print(packets.dry_report(args.key, args.file, args.session, args.who, verified_by=args.verified_by.strip(), staff=args.staff,
                                         note=args.note))
                return
            # 2026-10-26: the role (worker or coordinator; a dry run adds only with --dry-run; the template must be the current one)
            eg.authorise(args.session, 'add', key=args.key, dry=args.dry_run)
            eg.check_verifier(args.session, args.who, args.verified_by.strip())   # 1.6.0: refuses a verifier who wrote the draft
            eg.check_final_sections(args.session, args.key, args.who, record=not args.dry_run)   # 1.7.0: a final verify needs both rounds of the five section checks;
            # 1.9.0: a real add logs the round-2 skips it accepts
            receipt_problems, required, codes = eg.check_answer(args.key, compact, args.session, args.who, update=is_update,
                                                                verified_by=args.verified_by.strip())
            if args.dry_run:
                problems = add_problems(args.key, compact, note=args.note, staff=args.staff)
                everything = problems + receipt_problems
                print(f'{args.key}: dry run: ' + ('the checks pass' if not everything else 'the checks refuse:\n  ' + '\n  '.join(everything)))
                print(f'receipts: {len(required)} cited item(s) of the {"changed lines" if is_update else "answer"} checked against session {args.session}')
                return
            # 2026-10-27: every add attempt is logged (add_log: held, published or refused, with the checks that refused it); a refusal by
            # the claim checks counts toward the worker's suspension (suspensions.py); a recorded answer may be picked for an audit (audits.py).
            if receipt_problems:
                eg.log_add(args.session, args.who, args.key, '', 'refused', eg.classify_lines('\n'.join(receipt_problems)))
                import suspensions
                suspensions.evaluate_claim_refusals(args.who)
                raise SystemExit(f'{args.key}: not recorded: the receipts are missing or wrong (evidence_gateway.py):\n  ' + '\n  '.join(receipt_problems))
            try:
                local_id, held = record(args.key, compact, note=args.note, who=args.who, require_helped=True, require_chips=True, staff=args.staff,
                                        carry_staff=is_update, receipts=(args.session, required, codes))
            except SystemExit as refused:
                message = str(refused.code or '')
                if 'not recorded' in message:   # build's refusal: the claim checks (and the other answer checks) said no
                    eg.log_add(args.session, args.who, args.key, '', 'refused', eg.classify_lines(message))
                    import suspensions
                    suspensions.evaluate_claim_refusals(args.who)
                raise
            if args.verified_by.strip():
                eg.record_verifier(local_id, args.key, args.who, args.verified_by.strip(), args.session)
            eg.log_add(args.session, args.who, args.key, local_id, 'held' if held else 'published')
            audits.route(local_id, args.key, required, args.who, args.session, cache=None)
            import suspensions
            suspensions.evaluate_claim_refusals(args.who)
    elif args.command == 'status':
        status()
    elif args.command == 'helped':
        helped_list(args.who)
    elif args.command in ('update', 'update-check'):
        sys.path.insert(0, str(HERE / 'experiments' / 'version_align_2026_10_24'))
        import update as version_update
        if args.command == 'update':
            version_update.update_task(args.key)
        else:
            version_update.update_check(args.key, args.file)
    elif args.command == 'support-sync':
        import files as broker
        text = broker.read_text(args.session, args.file)
        new_text, moves = sync_support(text)
        if moves:
            broker.write_text(args.session, args.file, new_text)
        print(f'{args.key}: support-sync moved {len(moves)} support line(s)' + (': ' + ', '.join(f'S{a}->S{b} [{n}]' for a, b, n in moves) if moves else
              ' (every support line already sits on a sentence that cites its item)'))
    elif args.command == 'kinds':
        kinds(args.type)
    elif args.command == 'levels':
        levels()
    elif args.command == 'next':
        import evidence_gateway as eg   # 2026-10-26: `next` claims and prepares (paid searches): a coordinator's shell only
        import stop_flag   # 2026-10-27: while the agents are stopped (sentinel.py), nothing is claimed
        stop_flag.check('next')
        eg.authorise(None, 'prepare')
        claim_next(args.who, args.chars)
    elif args.command == 'reroute':
        reroute(args.key, sites=args.site)
    elif args.command == 'pack-check':
        pack_check(args.keys)
    elif args.command == 'search':
        import evidence_gateway as eg   # 2026-10-26: the role and the dry-run rule (no paid search in a dry run)
        eg.authorise(args.session or None, 'search', key=args.key)
        own_search(args.key, args.queries, basic=args.basic, chars=args.chars, sites=args.site, session=args.session)


if __name__ == '__main__':
    main()
