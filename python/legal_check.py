#!/usr/bin/env python3
"""The legal double check, per employer (the owner, 2026-10-25). Rules and process: python/legal_check.md.

    python3 python/legal_check.py status [--estimate]       counts: signed and current, stale, unsigned
    python3 python/legal_check.py next [--n 5] [--negatives-first]   the next employers that need a check
    python3 python/legal_check.py show KEY                  everything a checker reads, plus the pre-screen and a DIGEST
    python3 python/legal_check.py sign KEY --digest D --negatives N --worst LEVEL --model haiku --checker NAME --note "..."
    python3 python/legal_check.py export                    ledger -> server/data/legal_checks.json (sign does it too)

This is not a re-score: nothing here changes an answer. A checker (a Claude session or a subagent, model haiku (the owner, 2026-10-25): it is a
judgement) reads every summary sentence and every medal against the cited item, confirms every negative statement is
attributed to its source in the sentence and cited, never stated as ours, counts them and grades the worst. An employer with
an inaccurate sentence or a negative stated as our own claim is NOT signed: fix it first (hand_score.py fix / update, or a
reviewer's re-record; held answers follow CLAUDE.md), then `show` again and sign. The server reads the exported file
(LegalChecks.ts): the release server will not launch unless every stored scorecard has a check on or after its evidence
score date (the scorecard's savedAtMs), made for that same answer.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
OVERLAY = ROOT / 'server' / 'data' / 'hand_answers.json'
LEDGER = ROOT / 'python' / 'experiments' / 'legal_checks' / 'ledger.jsonl'
EXPORT = ROOT / 'server' / 'data' / 'legal_checks.json'
RANKS = ROOT / 'server' / 'cache' / 'dev_rank_order.json'

# The severity ladder (LegalChecks.ts LEGAL_LEVELS): the legal_severity levels, then the grave table's `grave`.
LEVELS = ('none', 'minor', 'moderate', 'serious', 'severe', 'grave')
SUMMARIES = (('audit', 'ai_summary'), ('red flags', 'ai_red_flag_summary'), ('impact', 'ai_impact_summary'), ('quality of life', 'employee_qol_summary'))
# A checker's model: haiku is for mechanical pre-screens only (the owner's small-model rule, 2026-10-24).
MODELS = ('haiku', 'sonnet')   # the owner, 2026-10-25: "Run the legal double check using Haiku"

NEGATIVE = re.compile(
    r"\b(lawsuits?|sued|suing|suits?|class[- ]action|alleg\w+|settle\w*|fined?|fines|penalt\w+|penalis\w+|violat\w+|citations?|cited|osha|"
    r"fatal\w*|deaths?|died|killed|injur\w+|harass\w+|discriminat\w+|retaliat\w+|abus\w+|assault\w*|misconduct|fraud\w*|scam\w*|"
    r"lay-?offs?|laid off|job cuts|data breach\w*|breach(?:ed|es)?|hack\w*|bankrupt\w*|insolven\w+|recall\w*|investigat\w+|probe|"
    r"convict\w+|plea|pleaded|indict\w+|charged|criminal|sanction\w*|unsafe|toxic|poor|low pay|unpaid|wage theft|strike|"
    r"complain\w*|negative|concerns?|problems?|declin\w+|closed|closure|warning|banned|ruled against)\b", re.I)
NEGATED = re.compile(r"\b(no|not|none|nothing|without|never|neither|nor|didn't|did not|found no|lacks?)\b", re.I)
ATTRIBUTION = re.compile(
    r"\b(alleg\w+|report(?:s|ed|ing)?|according to|claim\w*|accus\w+|found|finds|cited|citation|lawsuit|complaint|reviewers?|staff (?:say|report)|"
    r"says?|said|stated?|states|announced|settled|settlement|fined|penalt\w+|charged|sued|ruled|ruling|investigat\w+|records? (?:show|list)|"
    r"search results?|filed|filing|posted|rated|ratings?|listed|noted|published|alleges|wrote|described|according)\b", re.I)
CITE = re.compile(r"\[\d+(?:\s*,\s*\d+)*\]")
SENTENCE = re.compile(r"(?<=[.!?])(?:\s*\[\d+(?:\s*,\s*\d+)*\])*\s+(?=[A-Z0-9\"'(])")


def connect():
    return sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=60)


def sentences(text):
    out = []
    for line in str(text or '').split('\n'):
        out.extend(s.strip() for s in SENTENCE.split(line) if s.strip())
    return out


def prescreen(texts):
    """[(field, index, sentence, verdict)] for each candidate negative sentence; verdict: 'attributed' (cited and the
    sentence says whose claim it is), 'uncited', 'unattributed' (cited, but stated flatly), or 'negated' (a "found no ..." line,
    not a negative). A help to the checker, never a verdict: it signs nothing."""
    out = []
    for field, text in texts:
        for i, s in enumerate(sentences(text)):
            if not NEGATIVE.search(s):
                continue
            if NEGATED.search(s) and not re.search(r"\b(alleg\w+|lawsuit|fined|cited|settle\w*)\b", s, re.I):
                out.append((field, i, s, 'negated'))
                continue
            cited = bool(CITE.search(s))
            said = bool(ATTRIBUTION.search(s))
            out.append((field, i, s, 'attributed' if cited and said else 'uncited' if said else 'unattributed'))
    return out


def day(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime('%Y-%m-%d') if ms else 'never'


def overlay_entry(key):
    try:
        return json.loads(OVERLAY.read_text()).get('employers', {}).get(key)
    except (OSError, ValueError):
        return None


def digest_of(texts, answers, entry):
    h = hashlib.sha1()
    h.update(json.dumps([texts, answers, entry], sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()[:10]


def merged_answers(card, entry):
    answers = {p: dict(v) for p, v in (card.get('answers') or {}).items() if isinstance(v, dict)}
    if entry and entry.get('savedAtMs') == card.get('savedAtMs'):
        for part, fields in (entry.get('answers') or {}).items():
            answers.setdefault(part, {}).update(fields)
    return answers


def load(key, db=None):
    db = db or connect()
    cols = ['name'] + [c for _, c in SUMMARIES] + ['scorecard_json']
    row = db.execute(f"SELECT {', '.join(cols)} FROM scraped_employer_cache WHERE employer_key = ? AND scorecard_json != ''", (key,)).fetchone()
    if not row:
        return None
    d = dict(zip(cols, row))
    card = json.loads(d['scorecard_json'])
    entry = overlay_entry(key)
    texts = [(f, d[c]) for f, c in SUMMARIES]
    answers = merged_answers(card, entry)
    item = db.execute("SELECT local_id FROM ai_batch_items WHERE task='company-ai' AND key = ? AND applied_at_ms > 0 ORDER BY applied_at_ms DESC LIMIT 1", (key,)).fetchone()
    return {'key': key, 'name': d['name'], 'card': card, 'texts': texts, 'answers': answers, 'entry': entry, 'localId': item[0] if item else '',
            'digest': digest_of(texts, answers, entry), 'sources': {s['n']: s for s in (card.get('sources') or []) + ((entry or {}).get('sources') or [])}}


def floor_level(answers):
    """The lowest worst-severity a checker may sign for what the answers already say (a check must at least count them)."""
    audit = answers.get('audit') or {}
    level = {'minor': 'minor', 'moderate': 'moderate', 'serious': 'serious', 'severe': 'severe'}.get(str(audit.get('legal_severity')), 'none')
    if str(audit.get('allegation_gravity')) == 'grave':
        level = 'grave'
    return level


# ── The ledger ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def ledger_rows(path=None):
    path = path or LEDGER
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def latest_by_key(rows):
    out = {}
    for r in rows:
        out[r['key']] = r
    return out


def standing(card, row, entry_digest):
    """'current' | 'stale' (checked for an older answer, or the hand answers changed since) | 'unsigned'."""
    if not row:
        return 'unsigned'
    if row['answerSavedAtMs'] != card.get('savedAtMs') or row.get('checkedAtMs', 0) < (card.get('savedAtMs') or 0):
        return 'stale'
    if row.get('digest') and entry_digest and row['digest'] != entry_digest:
        return 'stale'
    return 'current'


def export(path=None, ledger=None):
    rows = latest_by_key(ledger_rows(ledger))
    out = {k: {'savedAtMs': r['answerSavedAtMs'], 'checkedAtMs': r['checkedAtMs'], 'negatives': r['negatives'], 'worst': r['worst']} for k, r in sorted(rows.items())}
    whole = {'_': {'about': 'Legal double checks (python/legal_check.py, python/experiments/legal_checks/ledger.jsonl), stamped by LegalChecks.ts into '
                            'legal_check_at / negatives_attributed / worst_negative_severity. A check counts only for the answer it was made on (savedAtMs).'},
             'employers': out}
    Path(path or EXPORT).write_text(json.dumps(whole, ensure_ascii=False, sort_keys=True, indent=0))
    return len(out)


# ── Commands ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def all_cards(db):
    for key, sj in db.execute("SELECT employer_key, json_extract(scorecard_json, '$.savedAtMs') FROM scraped_employer_cache WHERE scorecard_json != ''"):
        yield key, {'savedAtMs': sj}


def cmd_status(args):
    db = connect()
    rows = latest_by_key(ledger_rows())
    counts = {'current': 0, 'stale': 0, 'unsigned': 0}
    worst = {}
    negatives = 0
    for key, card in all_cards(db):
        s = standing(card, rows.get(key), None)
        counts[s] += 1
        if s == 'current':
            worst[rows[key]['worst']] = worst.get(rows[key]['worst'], 0) + 1
            negatives += rows[key]['negatives']
    total = sum(counts.values())
    print(f"{total} evidence-scored employers: {counts['current']} double checked and current, {counts['stale']} checked for an older answer, {counts['unsigned']} never checked.")
    print(f"  current: {negatives} negative statements attributed to sources; worst by employer: " + (', '.join(f'{l} {worst[l]}' for l in LEVELS if l in worst) or '-'))
    print('  (a check made before a hand fix is caught by `next`/`show`, which compare the digest; the server compares dates only)')
    if args.estimate:
        sizes = []
        for (j, a, b, c, d) in db.execute("SELECT scorecard_json, ai_summary, ai_impact_summary, employee_qol_summary, ai_red_flag_summary FROM scraped_employer_cache WHERE scorecard_json != '' LIMIT 600"):
            card = json.loads(j)
            text = ' '.join(x or '' for x in (a, b, c, d))
            cited = {int(n) for m in CITE.findall(text) for n in re.findall(r'\d+', m)}
            ex = sum(min(len(s.get('excerpt', '')), 700) for s in card.get('sources', []) if s.get('n') in cited)
            sizes.append((len(text), ex, len(json.dumps(card.get('answers', {}))), sum(1 for x in prescreen([('x', text)]) if x[3] != 'negated')))
        n = len(sizes)
        chars = sum(sum(s[:3]) for s in sizes) / n
        cands = sum(s[3] for s in sizes) / n
        zero = sum(1 for s in sizes if s[3] == 0) / n
        tokens = chars / 4 + 1500
        print(f'  estimate (sample {n}): {chars:,.0f} chars to read (~{tokens:,.0f} input tokens with the brief), {cands:.1f} candidate negative sentences on average, {zero:.0%} with none')
        usd = tokens * 3 / 1e6 + 450 * 15 / 1e6
        print(f'  sonnet at $3/M in, $15/M out (~450 tokens out): ~${usd:.3f} an employer, ~${usd * counts["unsigned"] + 0:,.0f} for the {counts["unsigned"]} unsigned')


def cmd_next(args):
    db = connect()
    rows = latest_by_key(ledger_rows())
    ranks = {}
    try:
        for i, row in enumerate(json.loads(RANKS.read_text()).get('prefix', [])):
            ranks[row[0]] = i
    except (OSError, ValueError):
        pass
    todo = []
    for key, card in all_cards(db):
        if standing(card, rows.get(key), None) != 'current':
            todo.append(key)
    todo.sort(key=lambda k: (ranks.get(k, 10 ** 9), k))
    shown = 0
    for key in todo:
        if shown >= args.n:
            break
        data = load(key, db)
        if not data:
            continue
        cands = [x for x in prescreen(data['texts']) if x[3] != 'negated']
        if args.negatives_first and not cands:
            continue
        flagged = sum(1 for x in cands if x[3] != 'attributed')
        print(f"{key}\t{data['name']}\tcandidate negatives {len(cands)}, flagged {flagged}\tstanding {standing(data['card'], rows.get(key), data['digest'])}")
        shown += 1
    print(f'{len(todo)} employers need a check.')


def render(data):
    lines = [f"EMPLOYER {data['name']} (key {data['key']}); evidence scored {day(data['card'].get('savedAtMs'))}; answer {data['localId'] or '(no batch item)'}; DIGEST {data['digest']}", '']
    cited = set()
    for field, text in data['texts']:
        lines.append(f'## summary: {field}')
        for i, s in enumerate(sentences(text)):
            lines.append(f'  {i + 1}. {s}')
            cited |= {int(n) for m in CITE.findall(s) for n in re.findall(r'\d+', m)}
        lines.append('')
    lines.append('## medals and levels (anything other than none_found / unknown / null), with the item each cites')
    for part, fields in data['answers'].items():
        for f, v in fields.items():
            if f.endswith('_source') or f.endswith('_fact') or v in (None, '', 'none_found', 'unknown', 'none', 'not_shown', [], 'n/a'):
                continue
            src = fields.get(f + '_source')
            if isinstance(src, int):
                cited.add(src)
            fact = fields.get(f + '_fact')
            lines.append(f"  {part}.{f} = {json.dumps(v, ensure_ascii=False)}" + (f" [item {src}]" if src else '') + (f" fact: {fact}" if fact else ''))
    lines += ['', '## cited items']
    for n in sorted(cited):
        s = data['sources'].get(n)
        if not s:
            lines.append(f'  [{n}] MISSING from the sources')
            continue
        lines.append(f"  [{n}] {s.get('domain', '')} {s.get('date', '')} {s.get('title', '')}  {s.get('url', '')}")
        lines.append(f"      {str(s.get('excerpt', ''))[:900]}")
        for k, p in (data['card'].get('passages') or {}).get(str(n), {}).items():
            lines.append(f'      passage {k}: {str(p)[:300]}')
    lines += ['', '## pre-screen (a help, not a verdict)']
    for field, i, s, verdict in prescreen(data['texts']):
        if verdict != 'negated':
            lines.append(f'  {verdict.upper():12} {field} {i + 1}: {s[:200]}')
    lines.append(f"  worst-severity floor from the answers: {floor_level(data['answers'])}")
    return '\n'.join(lines)


def cmd_show(args):
    data = load(args.key)
    if not data:
        sys.exit(f'{args.key}: no stored scorecard')
    print(render(data))


def cmd_sign(args):
    problems = []
    data = load(args.key)
    if not data:
        sys.exit(f'{args.key}: no stored scorecard')
    if args.model.lower() not in MODELS:
        problems.append(f'model {args.model!r}: a double check is signed by haiku (the owner, 2026-10-25) or sonnet; never opus')
    if args.digest != data['digest']:
        problems.append(f"digest {args.digest} is not the current one ({data['digest']}): run `show {args.key}` again and read what it prints now")
    if args.worst not in LEVELS:
        problems.append(f'worst must be one of {", ".join(LEVELS)}')
    elif (args.negatives == 0) != (args.worst == 'none'):
        problems.append('negatives 0 goes with worst none, and any negative has a worst above none')
    elif LEVELS.index(args.worst) < LEVELS.index(floor_level(data['answers'])):
        problems.append(f"worst {args.worst} is below what the answers already say ({floor_level(data['answers'])}): count the legal / gravity answer's matter")
    if len(args.note.strip()) < 40:
        problems.append('--note says what you checked (at least 40 characters)')
    flagged = [x for x in prescreen(data['texts']) if x[3] in ('uncited', 'unattributed')]
    if flagged and not args.prescreen_cleared:
        problems.append(f'{len(flagged)} pre-screen flags (negative sentences not both cited and attributed) and no --prescreen-cleared "why each is fine, or fixed"')
    if problems:
        print('NOT signed:', *problems, sep='\n  - ')
        sys.exit(1)
    now = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
    row = {'key': args.key, 'answerLocalId': data['localId'], 'answerSavedAtMs': data['card'].get('savedAtMs'), 'answerDate': day(data['card'].get('savedAtMs')),
           'checkedAtMs': now, 'checkedAt': day(now), 'checker': args.checker, 'model': args.model.lower(), 'negatives': args.negatives, 'worst': args.worst,
           'digest': data['digest'], 'prescreenFlags': len(flagged), 'note': args.note.strip()
           + (f' | prescreen: {args.prescreen_cleared}' if args.prescreen_cleared else '')}
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open('a') as h:
        h.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
    n = export()
    print(f"signed {args.key}: {args.negatives} negative(s), worst {args.worst}; {n} checks exported to server/data/legal_checks.json")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('status'); s.add_argument('--estimate', action='store_true'); s.set_defaults(fn=cmd_status)
    s = sub.add_parser('next'); s.add_argument('--n', type=int, default=5); s.add_argument('--negatives-first', action='store_true'); s.set_defaults(fn=cmd_next)
    s = sub.add_parser('show'); s.add_argument('key'); s.set_defaults(fn=cmd_show)
    s = sub.add_parser('sign'); s.add_argument('key'); s.add_argument('--digest', required=True); s.add_argument('--negatives', type=int, required=True)
    s.add_argument('--worst', required=True); s.add_argument('--model', required=True); s.add_argument('--checker', required=True); s.add_argument('--note', required=True)
    s.add_argument('--prescreen-cleared', default=''); s.set_defaults(fn=cmd_sign)
    s = sub.add_parser('export'); s.set_defaults(fn=lambda a: print(export(), 'checks exported'))
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == '__main__':
    main()
