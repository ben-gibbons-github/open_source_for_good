"""Citations for live answers' levels that cite no item (the owner, 2026-10-10: "make absolutely sure ... to cite all your
evidence" and "go back & add citations to any jobs missing them").

The v11 answer schema gives some questions no source field of their own (operating history, size, the legal matter's
gravity, status and pattern, governance), and the model left others empty (identity, treatment, work-life balance...).
For each live scorecard, every level other than the nothing-found or ordinary default that has no cited item gets the item
that states it, found in the prompt the answer was written from and checked by rule:

- the legal matter's gravity, status and pattern: the item its legal severity (else enforcement, else worker protection)
  cites, the same matter;
- operating history: an item giving a founding year inside the level's range;
- size: an item giving a headcount inside the level's range;
- identity `verified`: a registry, official or encyclopaedia item about it, else its own site;
- governance: an item naming its chief executive or leaders (`named`), its filed accounts or reports (`reports`), its board
  (`oversight`);
- ownership: an item stating it (listed, nonprofit, privately held, government, employee-owned, mutual);
- staff answers (treatment, work-life balance, sentiment, pay): the review item the review numbers cite, when it holds
  reviews' words on that subject.

Nothing found by rule is left for reading by hand (`--unresolved` lists them); a level is never changed here. The citations
go into server/data/hand_answers.json for the stored answer they were found for (savedAtMs), via the overlay
(experiments/tools/vibe_server.write_overlay, which keeps them across rebuilds: experiments/hand_answers/cite_backfill.json).

    python3 python/cite_backfill.py            # find, write cite_backfill.json and merge it into the overlay
    python3 python/cite_backfill.py --dry-run  # counts only
    python3 python/cite_backfill.py --unresolved
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'experiments' / 'tools'))

import claim_check  # noqa: E402
import hand_score  # noqa: E402

DB = HERE.parent / 'server' / 'cache' / 'scraped_jobs.sqlite'
OUT = HERE / 'experiments' / 'hand_answers' / 'cite_backfill.json'
# Citations read by hand for levels no rule finds: {key: {'part.question': item number, or null when no item states it}}.
BY_HAND = HERE / 'experiments' / 'hand_answers' / 'cite_by_hand.json'
LEGAL = ('legal_severity', 'regulatory_enforcement', 'worker_protection')
YEAR = re.compile(r'(?:founded|establishment|established|incorporated|formed|(?:in business|operating|serving|around|trading) since|began(?: operations)?|started|opened|dating back to|created|chartered|'
                  r'est\.?|founding|origins? in|traces? (?:its|their) (?:roots|history) (?:back )?to)\s*(?:year|date)?\s*(?:in\s+|on\s+|[:|\s]+)?(?:[A-Z][a-z]+\s+)?(?:\d{1,2}[,/.-]?\s*)?(?:\d{1,2}[/.-])?'
                  r'((?:1[5-9]|20)\d\d)\b', re.I)
HEADS = re.compile(r'(\d[\d,.]*\+?)\s*(?:(?:to|-|–)\s*(\d[\d,.]*\+?)\s*)?(k\b|thousand\b)?\s*(?:full[- ]time\s+)?(?:employees|staff|workers|'
                   r'people|team members|colleagues|associates|caregivers|personnel|members of staff|professionals|nurses|physicians|'
                   r'teachers|technicians|drivers|crew members|Employees)', re.I)
HISTORY = {'over_20_years': (0, 2006), '5_to_20_years': (2006, 2021), '2_to_5_years': (2021, 2024), 'under_2_years': (2024, 2100)}
SIZE = {'large_1000_plus': (1000, 10 ** 9), 'medium_100_to_999': (100, 1000), 'small_10_to_99': (10, 100), 'micro_under_10': (0, 10)}
GOVERNANCE = {
    'named': re.compile(r'\b(?:CEO|chief executive|president|managing director|executive director|founder|chair(?:man|woman|person)?|'
                        r'general manager|owner|principal|superintendent|director general)\b', re.I),
    'reports': re.compile(r'\b(?:10-K|annual report|annual accounts|financial statements|Companies House|Form 990|audited|'
                          r'filed accounts|SEC filings?|integrated report|20-F|financial report)\b', re.I),
    'oversight': re.compile(r'\b(?:board of directors|independent directors?|board of trustees|supervisory board|governing board|'
                            r'audit committee|non-executive)\b', re.I)}
OWNERSHIP = {
    'public_company': re.compile(r'\b(?:NYSE|NASDAQ|stock exchange|publicly (?:traded|listed|held)|listed on|ticker|LSE:|TSX|ASX|'
                                 r'shares? (?:are )?traded|plc\b|public company|Euronext|Börse|SIX Swiss)\b', re.I),
    'nonprofit_or_charity': re.compile(r'\b(?:non-?profit|not-for-profit|501\(c\)|charit(?:y|able)|tax-exempt|registered charity|'
                                       r'foundation)\b', re.I),
    'private_company': re.compile(r'\b(?:privately (?:held|owned)|private company|family[- ]owned|private equity|owned by|'
                                  r'portfolio company|acquired by|subsidiary of|privately-held)\b', re.I),
    'public_or_government': re.compile(r'\b(?:government|state agency|county|municipal|city of|public (?:agency|body|authority|'
                                       r'university|school|hospital)|federal|ministry|council|department of|state-owned|public sector)\b', re.I),
    'employee_owned': re.compile(r'\b(?:employee[- ]owned|ESOP|employee ownership|owned by (?:its )?employees)\b', re.I),
    'cooperative_or_mutual': re.compile(r'\b(?:co-?operative|co-op|mutual|member-owned)\b', re.I)}
STAFF = {
    'treatment': re.compile(r'manag|respect|toxic|culture|favou?rit|support|harass|discriminat|leadership|boss|supervis', re.I),
    'work_life_balance': re.compile(r'balance|hours|overtime|burn|schedul|flexib|shift|stress|workload', re.I),
    'overall_sentiment': re.compile(r'rat(?:ing|ed)|reviews?|recommend|stars?|\d\.\d', re.I),
    'compensation': re.compile(r'pay|salar|wage|compensat|\$\d', re.I)}


def headcount(m):
    """The low end of a headcount match, as a number (None when it isn't one)."""
    def num(text):
        text = (text or '').replace(',', '').rstrip('+').rstrip('.')
        try:
            return float(text)
        except ValueError:
            return None
    low = num(m.group(1))
    if low is None:
        return None
    if m.group(3):
        low *= 1000
    return low


YEAR_AFTER = re.compile(r'\b((?:1[5-9]|20)\d\d)\b\W{0,4}(?:[A-Z][\w&.\'-]*\s+){0,4}(?:was |were )?(?:founded|established|incorporated)\b', re.I)
AGE = re.compile(r'\b(?:over|more than|nearly|almost|for|some|about|celebrat\w+)?\s*(\d{2,3})\+?[- ](?:years?|yrs)\b(?! old)|(\d{2,3})(?:st|nd|rd|th) anniversary|\b(?:a|over a|more than a|two|three|four|several) (centur(?:y|ies))', re.I)


def year_items(items, level):
    lo, hi = HISTORY[level]
    for n, item in items:
        text = item.get('text', '')
        for rx in (YEAR, YEAR_AFTER):
            for m in rx.finditer(text):
                y = int(m.group(1))
                if lo <= y <= hi and y <= 2026:
                    return n
    if level == 'over_20_years':
        # "over 50 years", "100th anniversary", "more than a century": an age of 20+ years stated about it.
        for n, item in items:
            for m in AGE.finditer(item.get('text', '')):
                if m.group(3) or int(m.group(1) or m.group(2) or 0) >= 21:
                    ctx = item.get('text', '')[max(0, m.start() - 60):m.end() + 60].lower()
                    if (re.search(r'histor|since|found|heritage|anniversary|legacy|tradition|in business|centur|operated for|serving (?:the|our|customers|communities|patients|families)', ctx)
                            and not re.search(r'tenure|leader|executive|employee|staff|average|career|he |she |his |her ', ctx)):
                        return n
    return None


EMPLOYS = re.compile(r'(?:employs|employing|workforce of|staff of|team of|headcount(?: of|:)?|employees?\s*[:|]|employee count(?: official)?\s*[:|]?|number of employees\s*[:|]?|company size\s*[:|]?)\s*'
                     r'(?:about|around|approximately|over|more than|nearly|some|almost|roughly)?\s*(\d[\d,.]*\+?)\s*(?:(?:to|-|–)\s*(\d[\d,.]*\+?)\s*)?(k\b|thousand\b)?', re.I)


def size_items(items, level):
    lo, hi = SIZE[level]
    for n, item in items:
        text = item.get('text', '')
        for m in EMPLOYS.finditer(text):
            c = headcount(m)
            if c is not None and lo <= c < hi:
                return n
        if level == 'large_1000_plus' and re.search(r'\b(?:thousands of|tens of thousands of|hundreds of thousands of)\s+(?:employees|staff|workers|people)', text, re.I):
            return n
        for m in HEADS.finditer(text):
            c = headcount(m)
            if c is not None and lo <= c < hi:
                return n
    return None


def ranked(items, sources):
    """Evidence items ordered registry/official first, then encyclopaedias, then its own site, then the rest."""
    flags = {s.get('n'): s for s in sources or []}

    def rank(entry):
        n, item = entry
        s = flags.get(n, {})
        dom = item.get('domain', '') or s.get('domain', '')
        return (0 if s.get('registry') or s.get('official') else 1 if 'wikipedia' in dom else 2 if s.get('own') else 3, n)
    return sorted(items.items(), key=rank)


NAME_STOP = {'inc', 'llc', 'ltd', 'the', 'and', 'group', 'company', 'corporation', 'corp', 'plc', 'gmbh', 'co'}


def find(part, q, level, answers, items, sources, name=''):
    order = ranked(items, sources)
    a = answers.get(part, {})
    if q in ('allegation_gravity', 'legal_status', 'legal_pattern'):
        for field in LEGAL:
            n = a.get(f'{field}_source')
            if isinstance(n, int) and n in items:
                return n, f'the matter {field} cites'
        return None, None
    if q == 'operating_history' and level in HISTORY:
        n = year_items(order, level)
        return (n, 'a founding year in range') if n else (None, None)
    if q == 'organisation_size' and level in SIZE:
        n = size_items(order, level)
        return (n, 'a headcount in range') if n else (None, None)
    if q == 'identity' and level == 'verified':
        flags = {s.get('n'): s for s in sources or []}
        words = [w for w in re.findall(r'[a-z0-9]+', name.lower()) if len(w) > 2 and w not in NAME_STOP] or re.findall(r'[a-z0-9]+', name.lower())
        for n, item in order:
            s = flags.get(n, {})
            head = (item.get('title', '') + ' ' + item.get('text', '')[:300]).lower()
            if (s.get('registry') or s.get('official') or 'wikipedia' in (item.get('domain') or '') or s.get('own')) and all(w in head for w in words[:2]):
                return n, 'a registry, official, encyclopaedia or own-site item naming it'
        return None, None
    if q == 'governance' and level in GOVERNANCE:
        rx = GOVERNANCE[level]
        for n, item in order:
            if rx.search(item.get('text', '')) and (level != 'named' or re.search(r'\b(?:CEO|Chief Executive|President|Managing Director|Executive Director|Founder|Chair\w*|Owner|Director|Principal)\b[^.]{0,60}?[A-Z][a-z]+ [A-Z][a-z\'-]+|[A-Z][a-z]+ [A-Z][a-z\'-]+,?[^.]{0,30}?\b(?:CEO|Chief Executive|President|Managing Director|Executive Director|Founder|Chair\w*|Owner)', item.get('text', ''))):
                return n, f'an item stating {level}'
        return None, None
    if q == 'ownership_structure' and level in OWNERSHIP:
        for n, item in order:
            if OWNERSHIP[level].search(item.get('text', '')):
                return n, f'an item stating {level}'
        return None, None
    if part == 'qualityOfLife' and q in STAFF:
        n = answers.get('qualityOfLife', {}).get('review_numbers_source')
        if isinstance(n, int) and n in items and STAFF[q].search(items[n].get('text', '')):
            return n, 'the review item the numbers cite'
        flags = {s.get('n'): s for s in sources or []}
        for m, item in order:
            if flags.get(m, {}).get('reviewKind') and STAFF[q].search(item.get('text', '')):
                return m, 'a review item on the subject'
        return None, None
    return None, None


def scan(db):
    enums = hand_score.schema_enums()[0]
    found, unresolved, unsupported, corrected = {}, [], [], []
    by_hand = json.loads(BY_HAND.read_text()) if BY_HAND.exists() else {}
    rows = db.execute("""SELECT employer_key, scorecard_json FROM scraped_employer_cache
                         WHERE json_valid(scorecard_json) AND json_extract(scorecard_json, '$.scorecardVersion') = 'v11'""").fetchall()
    for key, sj in rows:
        card = json.loads(sj)
        answers = card.get('answersAsSaved') if card.get('handApplied') else card.get('answers')
        merged = card.get('answers') or {}
        prompt = db.execute("""SELECT prompt FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND applied_at_ms > 0
                               ORDER BY applied_at_ms DESC LIMIT 1""", (key,)).fetchone()
        if not prompt or not prompt[0]:
            continue
        items = claim_check.evidence_items(prompt[0])
        known = {s.get('n') for s in card.get('sources') or []}
        items = {n: it for n, it in items.items() if n in known}
        patch, why = {}, {}
        for part in ('audit', 'qualityOfLife', 'impact'):
            for q, level in (merged.get(part) or {}).items():
                if q.endswith('_source') or (part, q) not in enums or not isinstance(level, str):
                    continue
                if level == hand_score.DEFAULTS[part].get(q) or level in hand_score.NOT_FOUND:
                    continue
                if isinstance(merged[part].get(f'{q}_source'), int):
                    continue
                read = by_hand.get(key, {})
                if f'{part}.{q}' in read:
                    n, how = read[f'{part}.{q}'], 'read by hand'
                    if isinstance(n, dict):
                        # The evidence states another level (a CEO named where the answer says filed reports; a founding
                        # year outside the answer's range; a headcount range straddling two levels): that level, cited.
                        patch.setdefault(part, {})[q] = n['level']
                        if n.get('n'):
                            patch[part][f'{q}_source'] = n['n']
                        why[f'{part}.{q}'] = f"{level} -> {n['level']}" + (f" [{n['n']}]" if n.get('n') else '') + ' read by hand'
                        corrected.append((key, f'{part}.{q}', level, n['level']))
                        continue
                    if n is None:
                        unsupported.append((key, f'{part}.{q}={level}'))
                        continue
                else:
                    n, how = find(part, q, level, merged, items, card.get('sources'), key)
                if n:
                    patch.setdefault(part, {})[f'{q}_source'] = n
                    why[f'{part}.{q}'] = f'[{n}] {how}'
                else:
                    unresolved.append((key, f'{part}.{q}={level}'))
        if patch:
            found[key] = {'savedAtMs': card.get('savedAtMs'), 'answers': patch, 'why': why}
    scan.unsupported, scan.corrected = unsupported, corrected
    return found, unresolved, len(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--unresolved', action='store_true')
    args = parser.parse_args(argv)
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=60)
    found, unresolved, total = scan(db)
    cited = sum(len(v['why']) for v in found.values())
    print(f'{total} live answers: {cited} levels cited (by rule or by hand) in {len(found)}, {len(scan.corrected)} of them corrected to the '
          f'level their evidence states; {len(scan.unsupported)} read by hand with no item stating them (left as answered); '
          f'{len(unresolved)} left for reading by hand in {len({k for k, _ in unresolved})}')
    if args.unresolved:
        for key, what in unresolved:
            print(f'  {key}: {what}')
    if args.dry_run or args.unresolved:
        return
    # Cumulative: once the server merges a run's citations into the stored answers, the next scan no longer finds them, so
    # the earlier runs' entries (for the same stored answer) stay in the file, the new finds over them.
    import subprocess
    committed = subprocess.run(['git', 'show', 'HEAD:python/experiments/hand_answers/cite_backfill.json'], cwd=HERE.parent, capture_output=True, text=True).stdout
    previous = json.loads(committed) if committed else {}
    for key, entry in (json.loads(OUT.read_text()) if OUT.exists() else {}).items():
        old_ = previous.get(key)
        if old_ and old_.get('savedAtMs') == entry.get('savedAtMs'):
            for p_, f in entry['answers'].items():
                old_['answers'].setdefault(p_, {}).update(f)
            old_.setdefault('why', {}).update(entry.get('why', {}))
        else:
            previous[key] = entry
    saved = {k: json.loads(sj).get('savedAtMs') for k, sj in db.execute(
        "SELECT employer_key, scorecard_json FROM scraped_employer_cache WHERE json_valid(scorecard_json)") if k in previous or k in found}
    merged = {}
    for key, entry in previous.items():
        if entry.get('savedAtMs') == saved.get(key):
            merged[key] = entry
    for key, entry in found.items():
        old = merged.get(key)
        if old and old.get('savedAtMs') == entry['savedAtMs']:
            answers = {p_: {**old['answers'].get(p_, {}), **f} for p_, f in entry['answers'].items()}
            answers.update({p_: f for p_, f in old['answers'].items() if p_ not in answers})
            merged[key] = {'savedAtMs': entry['savedAtMs'], 'answers': answers, 'why': {**old.get('why', {}), **entry['why']}}
        else:
            merged[key] = entry
    found = merged
    print(f"{sum(len(v['why']) for v in found.values())} citations in the file for {len(found)} stored answers (earlier runs kept)")
    OUT.write_text(json.dumps(found, ensure_ascii=False, sort_keys=True, indent=0))
    import subprocess
    import vibe_server
    # The overlay as committed (no citations of an earlier run: a rule tightened since must drop what it no longer finds),
    # unless the file has an uncommitted change of its own (then the current file, without the earlier run's citations).
    current = json.loads(vibe_server.HAND_FILE.read_text()).get('employers', {}) if vibe_server.HAND_FILE.exists() else {}
    committed = json.loads(subprocess.run(['git', 'show', 'HEAD:server/data/hand_answers.json'], cwd=HERE.parent, capture_output=True,
                                          text=True).stdout or '{}').get('employers', {})
    base = {k: v for k, v in current.items() if (v.get('why') or {}).get('citations') is None or k in committed}
    base = {k: committed.get(k, v) if (v.get('why') or {}).get('citations') is not None else v for k, v in base.items()}
    vibe_server.write_overlay(base)
    print('wrote', OUT, 'and merged it into', vibe_server.HAND_FILE, '(the server merges it at its next start)')


if __name__ == '__main__':
    main()
