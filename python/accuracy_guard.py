"""Accuracy guardrails, Python side (guardrails.md "Answer accuracy"; the owner, 2026-10-25: "Add as many server stopping asserts as you
can").  The server stops (dev and release) on the same five checks, in server/src/searching/scorecard/AccuracyGuardrails.ts; both
read ONE rules file, server/src/searching/scorecard/accuracy_rules.json, and run the same cases (accuracy_cases.json), so the
hand tools can refuse earlier what the server would stop on.

The five checks (each returns [(reason, message)]; empty when it holds):

  citations      every @N on a level (`*_source`, the lists' `source`) and every [N] in a summary is an item of the answer's evidence,
                 and none is on its `notme:` line
  figures        a level that rests on a number equals the level its figure's band gives: staff_count -> organisation_size, helped
                 -> Reach (a whole count both ways, a part count only raises), and the figure read from the fact of Philanthropy,
                 Climate and Nature medals (never above it)
  helped         the people-helped count is plausible: not the employer's staff count or a population figure its item states (within
                 5%), no unit of meals / visits / trips / riders / discharges / a daily census counted as `people`, a scope on every count
  grave          grav=grave needs a matter_tie in the allowed set; legal, grav, status and matter_tie cite one item; no dismissed matter;
                 the grave audit's rulings (9.120.0 / 9.121.0) hold
  summaries      no pipeline narration, no banned phrase ("in the evidence"), no negative sentence without a citation (the server
                 also runs PeopleRedaction's rules for names on the stored text: not ported here)

    python3 python/accuracy_guard.py export     # server/data/accuracy_facts.json (what the server's checks need from the hand ledger)
    python3 python/accuracy_guard.py report     # all five over the live database, read-only; python/experiments/guardrails_batch1/out/<check>.tsv
    python3 python/accuracy_guard.py fixtures   # the shared cases (accuracy_cases.json) through this side

`hand_score.py add` calls `answer_problems` on the answer it is about to record (intake_checks), so a refusal there is the same rule.
"""
from __future__ import annotations

import datetime
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RULES_FILE = ROOT / 'server' / 'src' / 'searching' / 'scorecard' / 'accuracy_rules.json'
FACTS_FILE = ROOT / 'server' / 'data' / 'accuracy_facts.json'
OUT = HERE / 'experiments' / 'guardrails_batch1' / 'out'
CASES_FILE = HERE / 'tests' / 'fixtures' / 'accuracy_cases.json'
DB_FILE = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'

RULES = json.loads(RULES_FILE.read_text())
CHECKS = ('citations', 'figures', 'helped', 'grave', 'summaries')
PARTS = ('audit', 'qualityOfLife', 'impact')


def rx(pattern, flags=re.I):
    return re.compile(pattern, flags)


CITATION = rx(RULES['citations']['summaryCitation'])
NARRATION, NARRATION_EXEMPT = rx(RULES['summaries']['narration']), rx(RULES['summaries']['narrationExempt'])
BANNED = [rx(p) for p in RULES['summaries']['banned']]
NEGATIVE, ABSENCE = rx(RULES['summaries']['negativeCue']), rx(RULES['summaries']['absenceWords'])
SPLIT, ABBREV = re.compile(RULES['summaries']['sentenceSplit']), re.compile(RULES['summaries']['abbrev'])
NOT_PEOPLE = rx(RULES['helped']['notPeopleUnits'])
SIZE_BANDS = RULES['figures']['sizeBands']
REACH_FLOORS = RULES['figures']['reachFloors']
REACH_ORDER = RULES['figures']['reachOrder']
METAL_ORDER = RULES['figures']['metalOrder']
GRAVE = RULES['grave']


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def metal_rank(level):
    return METAL_ORDER.index(level) if level in METAL_ORDER else -1


def reach_rank(level):
    return REACH_ORDER.index(level) if level in REACH_ORDER else -1


def size_of(staff):
    return next(level for floor, level in SIZE_BANDS if staff >= floor)


def reach_of(people):
    return next((level for level, floor in REACH_FLOORS if people >= floor), None)


def summary_numbers(text):
    """The item numbers a summary cites ([3], [3, 4], [3-5] reads as 3 and 5, as hand_score does)."""
    return sorted({int(x) for group in CITATION.findall(text or '') for x in re.findall(r'\d+', group)})


def sentences(text):
    parts, out = SPLIT.split((text or '').strip()), []
    for part in parts:
        if out and ABBREV.search(out[-1]):
            out[-1] += ' ' + part
        else:
            out.append(part)
    return [s for s in out if s]


def cited_fields(answers):
    """[(where, n)] every item number the answer's levels cite: `*_source` ints, the themes' and tags' `source`."""
    out = []
    for part in PARTS:
        fields = answers.get(part) or {}
        for field, value in fields.items():
            if field.endswith('_source') and _int(value) and value > 0:
                out.append((f'{part}.{field[:-7]}', value))
        for field in ('complaint_themes', 'praise_themes'):
            for entry in fields.get(field) or []:
                if isinstance(entry, dict) and _int(entry.get('source')) and entry['source'] > 0:
                    out.append((f'{part}.{field}', entry['source']))
    for entry in answers.get('tags') or []:
        if isinstance(entry, dict) and _int(entry.get('source')) and entry['source'] > 0:
            out.append(('tags', entry['source']))
    return out


# ── 1 citations ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def citation_problems(answers, summaries, items, notme=()):
    out = []
    items, notme = set(items), set(notme)
    for where, n in cited_fields(answers):
        if n in notme:
            out.append(('level on a notme item', f'{where}@{n} cites an item on its notme: line'))
        elif n not in items:
            out.append(('level cites a missing item', f'{where}@{n} is not an item of the evidence ({len(items)} items)'))
    for name, text in (summaries or {}).items():
        for n in summary_numbers(text):
            if n in notme:
                out.append(('summary cites a notme item', f'{name} summary cites [{n}], on its notme: line'))
            elif n not in items:
                out.append(('summary cites a missing item', f'{name} summary cites [{n}], not an item of the evidence'))
    return out


# ── 2 figures ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def figure_problems(answers, facts=None):
    out = []
    audit, impact = answers.get('audit') or {}, answers.get('impact') or {}
    staff = _int(audit.get('staff_count'))
    if staff and staff > 0 and audit.get('organisation_size') not in (None, '', 'unknown') and size_of(staff) != audit.get('organisation_size'):
        out.append(('size off staff_count', f"staff_count {staff:,} is {size_of(staff)}, the answer says {audit.get('organisation_size')}"))
    helped = (facts or {}).get('helped')
    if helped and helped.get('state') == 'counted':
        want = reach_of(helped.get('people') or 0) or 'bronze'
        have = impact.get('reach')
        if reach_rank(have) < reach_rank(want):
            out.append(('reach below its count', f"reach {have or 'none'} is below the band of its helped count ({helped['count']:,} {helped['unit']} = {helped.get('people', 0):,} people: {want})"))
        elif helped.get('scope') == 'whole' and reach_rank(have) > reach_rank(want):
            out.append(('reach above its whole count', f"reach {have} is above the band of its whole helped count ({helped['count']:,} {helped['unit']} = {helped.get('people', 0):,} people: {want})"))
    for question, read in ((facts or {}).get('figures') or {}).items():
        have = impact.get(question)
        expected = read.get('expected')
        if metal_rank(have) < 0:
            continue
        if expected is None and metal_rank(have) > metal_rank('bronze'):
            out.append(('figure below Bronze', f"{question} {have}, but its fact's figure sets less than Bronze ({read.get('how', '')})"))
        elif expected is not None and metal_rank(have) > metal_rank(expected):
            out.append(('figure below level', f"{question} {have}, but its fact's figure sets {expected} ({read.get('how', '')})"))
    return out


# ── 3 people helped ────────────────────────────────────────────────────────────────────────────────────────────────────────
def helped_problems(answers, facts=None):
    helped = (facts or {}).get('helped')
    if not helped or helped.get('state') != 'counted':
        return []
    out = []
    count = helped.get('count') or 0
    staff = _int((answers.get('audit') or {}).get('staff_count')) or 0
    tol = RULES['helped']
    if staff and abs(count - staff) <= tol['staffTolerance'] * staff:
        out.append(('helped equals staff', f'helped {count:,} is within {int(tol["staffTolerance"] * 100)}% of its staff count {staff:,}: staff are not the people helped'))
    for pop in (facts or {}).get('popFigures') or []:
        if pop and abs(count - pop) <= tol['populationTolerance'] * pop:
            out.append(('helped equals population', f'helped {count:,} is within {int(tol["populationTolerance"] * 100)}% of the population figure {pop:,} its item states'))
            break
    # 9.127.0 (scoringGuide 10.80): an event unit (visits, uses) is never people, whatever it counts (the server's check reads the same list)
    if helped.get('unit') in tol['eventUnits']:
        out.append(('events counted as people', f'unit {helped.get("unit")} is an event count: events (meals, visits, trips, riders, discharges, a daily census) are never people helped (9.127.0)'))
    elif helped.get('unit') == 'people' and NOT_PEOPLE.search(helped.get('what') or ''):
        out.append(('events counted as people', f'unit people, but what is counted is "{(helped.get("what") or "")[:80]}": events (meals, visits, trips, riders, discharges, a daily census) are visits or uses, never people'))
    if helped.get('scope') not in tol['scopes']:
        out.append(('no scope', 'a counted helped says scope=whole or scope=part'))
    return out


# ── 4 grave consistency ────────────────────────────────────────────────────────────────────────────────────────────────────
def grave_problems(answers, facts=None):
    audit, impact = answers.get('audit') or {}, answers.get('impact') or {}
    out = []
    grave = audit.get('allegation_gravity') == 'grave'
    if grave:
        tie = impact.get('matter_tie')
        if tie not in GRAVE['allowedTies']:
            out.append(('grave without a counted tie', f"grav=grave with matter_tie {tie or '(none)'}: it needs one of {', '.join(GRAVE['allowedTies'])}"))
        cited = {}
        for part, field in GRAVE['sameItemFields']:
            n = _int((answers.get(part) or {}).get(f'{field}_source'))
            cited[f'{part}.{field}'] = n if n and n > 0 else None
        if len(set(cited.values())) != 1 or None in cited.values():
            out.append(('grave cites different items', 'legal, grav, status and matter_tie must cite one item: ' + ', '.join(f"{k}@{v}" for k, v in cited.items())))
        if impact.get('legal_outcome') == GRAVE['dismissedOutcome']:
            out.append(('grave on a dismissed matter', 'grav=grave but the matter was dismissed or decided for the employer'))
    ruling = (facts or {}).get('ruling')
    if ruling:
        decision = ruling.get('decision')
        if decision in GRAVE['decisionsNotGrave'] and grave:
            out.append(('ruling: not grave', f"the grave audit's ruling ({ruling.get('note', '')[:140]}) says not grave; the answer still is"))
        if decision in GRAVE['decisionsGrave'] and not grave:
            out.append(('ruling: grave', f"the grave audit's ruling ({ruling.get('note', '')[:140]}) says grave; the answer is not"))
    return out


# ── 5 summaries ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def summary_problems(summaries, employer=''):
    """`employer`: its name is taken out before the negative cue is looked for ("Department of Toxic Substances Control", "Grand Street Settlement")."""
    out = []
    for name, text in (summaries or {}).items():
        for s in sentences(text):
            bare = re.sub(re.escape(employer), ' ', s, flags=re.I) if employer else s
            if NARRATION.search(s) and not NARRATION_EXEMPT.search(s):
                out.append(('narrates the scoring', f'{name}: "{s[:110]}"'))
            elif any(b.search(s) for b in BANNED):
                out.append(('banned phrase', f'{name}: "{s[:110]}"'))
            if not CITATION.search(s) and NEGATIVE.search(bare) and not ABSENCE.search(bare):
                out.append(('negative sentence without a citation', f'{name}: "{s[:110]}"'))
    return out


def answer_problems(answers, summaries, items, notme=(), facts=None, employer=''):
    """{check: [(reason, message)]} for one answer; `add` refuses on any."""
    return {'citations': citation_problems(answers, summaries, items, notme),
            'figures': figure_problems(answers, facts),
            'helped': helped_problems(answers, facts),
            'grave': grave_problems(answers, facts),
            'summaries': summary_problems(summaries, employer)}


# ── the export: what the server's checks need from the hand ledger ─────────────────────────────────────────────────────────
def _decisions():
    sys.path.insert(0, str(HERE / 'experiments' / 'grave_audit_2026_10_24'))
    import apply_rulings  # noqa: E402
    out = {}
    base = HERE / 'experiments' / 'grave_audit_2026_10_24' / 'out'
    for key, (decision, note, name) in apply_rulings.decisions().items():
        out[key] = {'decision': decision, 'note': note, 'decidedAtMs': int((base / name).stat().st_mtime * 1000)}
    return out


def population_figures(text):
    """Numbers an item states in a sentence about a population (a population of 40,000; about 2,500 residents) that is not about people
    served (a sentence with a service verb or a client word is the employer's own numbers)."""
    cue, service = rx(RULES['helped']['populationCue']), rx(RULES['helped']['serviceVerbs'])
    out = set()
    for sentence in sentences(' '.join(str(text or '').split())):
        if not cue.search(sentence) or service.search(sentence):
            continue
        for raw, scale in re.findall(r'(\d[\d,]*(?:\.\d+)?)\s*(million|thousand|k|m)?\b', sentence, re.I):
            try:
                value = float(raw.replace(',', ''))
            except ValueError:
                continue
            value *= {'million': 1e6, 'thousand': 1e3, 'k': 1e3, 'm': 1e6}.get((scale or '').lower(), 1)
            if value >= 100 and not 1800 <= value <= 2100:
                out.add(int(round(value)))
    return sorted(out)


def build_facts():
    """{key: {savedAtMs, notme, helped, popFigures, figures, ruling}} for every stored scorecard whose live answer is a hand row."""
    import sqlite3
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(HERE / 'experiments' / 'medal_check_2026_10_24'))
    import ai_batch as ab
    import claim_check as cc
    import hand_score as hs
    import medal_steps as ms
    import screens
    db = sqlite3.connect(f'file:{ab.CACHE_DB}?mode=ro', uri=True, timeout=60)
    rows = {}
    with hs.TRACKED.open() as f:
        for line in f:
            r = json.loads(line)
            rows[(r['local_id'], r['key'])] = r
    ids = screens.applied_ids(db)
    rulings = _decisions()
    out = {}
    for key, sc, prompt in db.execute("SELECT employer_key, scorecard_json, ai_prompt FROM scraped_employer_cache WHERE scorecard_json != ''"):
        d = json.loads(sc)
        lid = ids.get(key, '')
        row = rows.get((lid, key)) if lid.startswith('hand-') else None
        entry = {'savedAtMs': int(d.get('savedAtMs') or 0)}
        if key in rulings:
            entry['ruling'] = rulings[key]
        if row:
            compact = row['compact']
            entry['notme'] = sorted(hs.notme_numbers(compact)[0])
            helped = row.get('helped') or hs.parse_helped(hs.parse_compact(compact)[0].get('helped', []))[0]
            if helped:
                entry['helped'] = helped
            items = cc.evidence_items(prompt or '')
            if helped and helped.get('state') == 'counted' and helped.get('item') in items:
                entry['popFigures'] = population_figures(str(items[helped['item']].get('text') or ''))
            figures = {}
            im = (d.get('answers') or {}).get('impact') or {}
            otype = im.get('organisation_type')
            purposes = [v for k, v in im.items() if k.startswith(('purpose_', 'product_purpose')) and isinstance(v, str)]
            company, domain = cc.own_site(prompt or '')
            for q in RULES['figures']['fromTextQuestions']:
                level, fact, n = im.get(q), im.get(f'{q}_fact') or '', im.get(f'{q}_source')
                if metal_rank(level) < 0 or not fact:
                    continue
                if q == 'philanthropy':
                    said = hs.giving_reading(fact)
                    if said and not re.search(r'%|foundation|trust|owned', fact, re.I):
                        figures[q] = {'expected': said[0], 'how': said[1]}
                    continue
                col, value = screens.figure_of(q, fact)
                if col is None:
                    continue
                it = items.get(n) if isinstance(n, int) else None
                own = bool(it) and (cc.self_description(it, company, domain) or bool(hs.WIRE.search((it.get('domain') or '') + ' ' + (it.get('url') or ''))))
                verified = bool(it) and not own
                want, _ = ms.level_for(q, col, value, verified=verified, is_main_work=ms.main_work(otype, purposes))
                figures[q] = {'expected': want, 'how': f'{col} {value:,.0f} a year ({"verified" if verified else "own report"})'}
            if figures:
                entry['figures'] = figures
        if len(entry) > 1:
            out[key] = entry
    return out


def export():
    facts = build_facts()
    payload = {'version': 1, 'rulesVersion': RULES['version'], 'exportedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
               'employers': dict(sorted(facts.items()))}
    FACTS_FILE.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
    print(f'{FACTS_FILE.relative_to(ROOT)}: {len(facts)} employers ({sum(1 for v in facts.values() if "helped" in v)} with a helped line, '
          f'{sum(1 for v in facts.values() if "notme" in v)} hand rows, {sum(1 for v in facts.values() if "ruling" in v)} rulings)')


# ── the report: every check over the live database (read-only) ─────────────────────────────────────────────────────────────
HAND_ANSWERS_FILE = ROOT / 'server' / 'data' / 'hand_answers.json'


def with_hand_answers(key, d, overlay):
    """The stored answers with the employer's hand answers merged in, and the sources with the hand answers' own
    (HandAnswers.ts withHandAnswers: only when the overlay was read for this stored answer)."""
    hand = overlay.get(key)
    answers, sources = d.get('answers') or {}, d.get('sources') or []
    if not hand or int(hand.get('savedAtMs') or 0) != int(d.get('savedAtMs') or 0):
        return answers, sources
    merged = {**answers}
    for part in PARTS:
        fields = (hand.get('answers') or {}).get(part)
        if fields:
            merged[part] = {**(answers.get(part) or {}), **fields}
    known = {s.get('n') for s in sources}
    return merged, sources + [s for s in hand.get('sources') or [] if s.get('n') not in known]


def report():
    import collections
    import sqlite3
    overlay = json.loads(HAND_ANSWERS_FILE.read_text()).get('employers', {}) if HAND_ANSWERS_FILE.exists() else {}
    facts = json.loads(FACTS_FILE.read_text())['employers'] if FACTS_FILE.exists() else {}
    db = sqlite3.connect(f'file:{DB_FILE}?mode=ro', uri=True, timeout=60)
    found = {c: [] for c in CHECKS}
    total = 0
    for key, name, sc, audit, impact, qol in db.execute("SELECT employer_key, name, scorecard_json, ai_red_flag_summary, ai_impact_summary, employee_qol_summary "
                                                  "FROM scraped_employer_cache WHERE scorecard_json != ''"):
        d = json.loads(sc)
        total += 1
        entry = facts.get(key)
        if entry and entry.get('savedAtMs') != int(d.get('savedAtMs') or 0):
            entry = None
        answers, sources = with_hand_answers(key, d, overlay)
        items = {s['n'] for s in sources if isinstance(s.get('n'), int)}
        got = answer_problems(answers, {'audit': audit, 'impact': impact, 'qol': qol}, items, (entry or {}).get('notme') or (), entry, name or key)
        for check, problems in got.items():
            for reason, message in problems:
                found[check].append((key, reason, message))
    OUT.mkdir(parents=True, exist_ok=True)
    for check, rows in found.items():
        (OUT / f'{check}.tsv').write_text('key\treason\tmessage\n' + ''.join(f'{k}\t{r}\t{m}\n' for k, r, m in rows))
        keys = {k for k, _, _ in rows}
        print(f'{check}: {len(keys)} of {total} employers ({len(rows)} findings) ' + str(dict(collections.Counter(r for _, r, _ in rows).most_common(8))))


def fixtures():
    cases = json.loads(CASES_FILE.read_text())
    bad = 0
    for case in cases['cases']:
        got = answer_problems(case.get('answers', {}), case.get('summaries', {}), case.get('items', []), case.get('notme', []), case.get('facts'), case.get('employer', ''))
        reasons = sorted({r for ps in got.values() for r, _ in ps})
        if reasons != sorted(case['reasons']):
            bad += 1
            print('FAIL', case['name'], reasons, 'expected', sorted(case['reasons']))
    print(f'{len(cases["cases"]) - bad} of {len(cases["cases"])} cases agree')
    return bad


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else ''
    if command == 'export':
        export()
    elif command == 'report':
        report()
    elif command == 'fixtures':
        sys.exit(1 if fixtures() else 0)
    else:
        print(__doc__)
