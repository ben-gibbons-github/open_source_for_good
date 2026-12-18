"""N1, the raw number scan (the owner, 2026-10-25: "for numeric checks, add a raw script that scans for numbers. If it can't find a numeric
match in the cited evidence for the number vs the stored numeric value, add a yellow flag print warning to that").

Every live answer's stated numbers are looked for in the evidence item(s) it cites:

  fact       the numbers in a medal's `<question>_fact` ("215,000 patient contacts a year"), in the item `<question>_source` cites
  rating     review_rating, rating_*, recommend_pct, ceo_approval_pct, in the item review_numbers_source / sub_ratings_source cites
  helped     the people-helped count of the employer's latest hand-ledger line (internal), in the item that line cites
  summary    each number of a summary sentence that cites [n]: money, percentages, counts and years, in any of the items it cites

Formats are allowed to differ: thousands separators (comma, dot, space, apostrophe), decimal commas, "1.2 million" = "1,200,000" =
"1,2 Mio.", K / M / B / bn, currency symbols, number words ("two million"), percentages, "about" and "more than" (a stored figure within
2% of one in the text counts; a year must appear as that year). A number with no match prints a YELLOW FLAG line (key, field, stored
value, cited item, the nearest numbers the item does hold). It warns and never fails: the exit code is 0.

    python3 python/number_scan.py                    # every live answer; prints counts by field and the first flags
    python3 python/number_scan.py --key KEY ...      # some employers
    python3 python/number_scan.py --show 200         # print this many flags (default 40)

Writes python/experiments/guardrails_batch3/out/number_scan.tsv (the whole list) and server/cache/number_scan.json (the counts, which
`npm run scoring-versions -- report` and the dev start log show as yellow flags). Read-only on the database.
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
OUT = HERE / 'experiments' / 'guardrails_batch3' / 'out' / 'number_scan.tsv'
RESULT = ROOT / 'server' / 'cache' / 'number_scan.json'
HAND_LEDGER = HERE / 'experiments' / 'hand_answers' / 'pipeline_hand.jsonl'
TOLERANCE = 0.02

WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12,
         'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'hundred': 100, 'a hundred': 100, 'half': 0.5, 'a dozen': 12}
SCALES = {'thousand': 1e3, 'k': 1e3, 'million': 1e6, 'mn': 1e6, 'mio': 1e6, 'm': 1e6, 'billion': 1e9, 'bn': 1e9, 'b': 1e9, 'trillion': 1e12,
          'milliarde': 1e9, 'milliarden': 1e9, 'millionen': 1e6, 'million.': 1e6, 'mio.': 1e6, 'milhões': 1e6, 'millones': 1e6}
SCALE_WORDS = '|'.join(sorted((re.escape(k) for k in SCALES), key=len, reverse=True))
# 1,234,567.89 / 1.234.567,89 / 1 234 567 / 1'234'567 / 12,5 / 0.5 / 12  (a digit group joined by one separator kind)
NUMBER = re.compile(r'(?<![\w.])(\d{1,3}(?:[ ,.  \']\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?:\s?(' + SCALE_WORDS + r')\b)?(\s?%)?', re.I)
WORD_NUMBER = re.compile(r'\b(a hundred|a dozen|' + '|'.join(w for w in WORDS if ' ' not in w) + r')(?:[\s-]+(' + SCALE_WORDS + r'))?\b', re.I)
CITATION = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
EVIDENCE_LINE_MIN = 1


def parse_number(text):
    """The float a numeric token means under the formats the evidence uses, or None."""
    t = text.replace(' ', ' ').replace(' ', ' ').strip()
    if re.fullmatch(r'\d{1,3}(?:[ ,.\']\d{3})+', t):                       # 215,000 / 215.000 / 215 000 / 1'234'567: thousands groups
        return float(re.sub(r'[ ,.\']', '', t))
    m = re.fullmatch(r'(\d{1,3}(?:[ ,.\']\d{3})+)([.,])(\d+)', t)          # 1,234,567.89 / 1.234.567,89
    if m:
        return float(re.sub(r'[ ,.\']', '', m.group(1)) + '.' + m.group(3))
    if re.fullmatch(r'\d+[.,]\d+', t):
        return float(t.replace(',', '.'))
    if re.fullmatch(r'\d+', t):
        return float(t)
    return None


def numbers_in(text):
    """Every value a text states: (value, is_percent, is_year_like) tuples. A token with a scale word is also kept unscaled."""
    out = []
    for m in NUMBER.finditer(text):
        value = parse_number(m.group(1))
        if value is None:
            continue
        scale = SCALES.get((m.group(2) or '').lower())
        out.append((value * scale if scale else value, bool(m.group(3)), False))
        if scale:
            out.append((value, False, False))
            if re.fullmatch(r'\d{1,3}[.,]\d{3}', m.group(1)):
                out.append((float(m.group(1).replace(',', '.')) * scale, False, False))
        # the thousands reading of a group ("1.234" as 1234) is covered by parse_number; "1.234" as 1.234 too:
        if re.fullmatch(r'\d{1,3}[.,]\d{3}', m.group(1)):
            out.append((float(m.group(1).replace(',', '.')), False, False))
    for m in WORD_NUMBER.finditer(text):
        value = WORDS.get(m.group(1).lower())
        if value is not None:
            scale = SCALES.get((m.group(2) or '').lower())
            out.append((value * scale if scale else value, False, False))
    return out


def stated(text, ignore_small=True):
    """The numbers a stored claim states and that the scan insists on finding: percentages, money, counts of 10 and more, years."""
    out = []
    for m in NUMBER.finditer(text):
        value = parse_number(m.group(1))
        if value is None:
            continue
        scale = SCALES.get((m.group(2) or '').lower())
        full = value * scale if scale else value
        year = bool(re.fullmatch(r'(?:19|20)\d\d', m.group(1)))
        if ignore_small and full < 10 and not m.group(3) and not scale and not _currency_before(text, m.start()) and not re.fullmatch(r'\d+[.,]\d+', m.group(1)):
            continue
        if ignore_small and not year and full <= 31 and not m.group(3) and not scale and not _currency_before(text, m.start()) and _is_day_or_ordinal(text, m):
            continue
        out.append((m.group(0).strip(), full, year, value if scale else None))
    return out


def _currency_before(text, at):
    return bool(re.search(r'[$€£¥]\s?$|\b(?:USD|EUR|GBP|CAD|AUD)\s?$', text[max(0, at - 5):at]))


def _is_day_or_ordinal(text, m):
    after = text[m.end():m.end() + 12].lower()
    before = text[max(0, m.start() - 12):m.start()].lower()
    return bool(re.match(r'\s?(st|nd|rd|th)\b', after) or re.match(r'\s?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)', after)
                or re.search(r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s?$', before))


def found_in(item_text, value, year=False, percent=False):
    """Whether the item holds the value (within TOLERANCE; a year exactly). Returns (matched, nearest values for the warning)."""
    if year and re.search(r'(?<!\d)%d(?!\d)' % int(value), item_text):   # a year inside a date (16.04.1993, 2005-01-20) counts
        return True, []
    held = numbers_in(item_text)
    values = [v for v, *_ in held]
    for v in values:
        if year:
            if v == value:
                return True, []
        elif v == value or (value > 0 and abs(v - value) / value <= TOLERANCE):
            return True, []
    nearest = sorted({v for v in values if v > 0}, key=lambda v: abs(v - value))[:4]
    return False, nearest


def fmt(v):
    return f'{v:,.0f}' if abs(v) >= 1000 or float(v).is_integer() else f'{v:g}'


def sentences(text):
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z"“(])', text.strip())
    out = []
    for part in parts:
        if out and re.search(r'(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Dr|Mr|Mrs|Ms|Jr|Sr|vs|No|U\.S|approx)|\b[A-Z])\.$', out[-1]):
            out[-1] += ' ' + part
        else:
            out.append(part)
    return out


def cited_numbers(text):
    out = []
    for m in CITATION.finditer(text):
        for part in re.split(r'\s*[,;]\s*', m.group(1)):
            span = re.split(r'\s*[–-]\s*', part)
            if len(span) == 2 and span[0].isdigit() and span[1].isdigit() and 0 <= int(span[1]) - int(span[0]) < 40:
                out.extend(range(int(span[0]), int(span[1]) + 1))
            elif span[0].isdigit():
                out.append(int(span[0]))
    return out


def evidence(prompt):
    import claim_check
    return {n: item['text'] for n, item in claim_check.evidence_items(prompt).items()}


def latest_helped(ledger=HAND_LEDGER):
    """{key: the latest ledger line's helped dict} from the hand-answer ledger (internal numbers, never shown)."""
    out = {}
    if not ledger.exists():
        return out
    for line in ledger.open(encoding='utf-8', errors='replace'):
        if '"helped"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        helped = row.get('helped')
        if isinstance(helped, str):
            try:
                helped = json.loads(helped.replace("'", '"'))
            except ValueError:
                continue
        if isinstance(helped, dict):
            out[row.get('key')] = helped
    return out


def flag(flags, key, field, stored, item, nearest, where=''):
    flags.append({'key': key, 'field': field, 'stored': str(stored)[:140], 'item': item, 'nearest': ', '.join(fmt(v) for v in nearest), 'where': where})


def scan_employer(key, card, summaries, items, helped=None):
    """The yellow flags of one employer, and how many numbers were looked for."""
    flags, looked = [], 0
    answers = card.get('answers') or {}
    for part, holder in answers.items():
        if not isinstance(holder, dict):
            continue
        for field, value in holder.items():
            # a medal's counted fact
            if field.endswith('_fact') and isinstance(value, str):
                n = holder.get(field[:-5] + '_source')
                for token, full, year, raw in stated(value):
                    looked += 1
                    texts = [items.get(m) for m in ([n] if isinstance(n, int) else n or []) if isinstance(m, int)]
                    ok = any(t and (found_in(t, full, year)[0] or (raw is not None and found_in(t, raw)[0])) for t in texts)
                    if not ok:
                        flag(flags, key, f'fact:{field[:-5]}', f'{token} ({value[:60]})', n, found_in(texts[0], full, year)[1] if texts and texts[0] else [], part)
            # the review page's numbers
            elif part == 'qualityOfLife' and isinstance(value, (int, float)) and not isinstance(value, bool) and (
                    field in ('review_rating', 'recommend_pct', 'ceo_approval_pct') or field.startswith('rating_')):
                src = [holder.get('review_numbers_source'), holder.get('sub_ratings_source')]
                cited = [s for s in src if isinstance(s, int)]
                if not cited:
                    continue
                looked += 1
                targets = {float(value), round(float(value), 1)}
                held = [found_in(items.get(c, ''), t)[0] for c in cited for t in targets]
                if not any(held):
                    texts = items.get(cited[0], '')
                    flag(flags, key, f'rating:{field}', value, cited[0], found_in(texts, float(value))[1], part)
    # people helped (internal)
    if helped and isinstance(helped.get('count'), (int, float)) and helped.get('count'):
        item = helped.get('item')
        if isinstance(item, int) and item in items:
            looked += 1
            ok, nearest = found_in(items[item], float(helped['count']))
            if not ok:
                flag(flags, key, 'helped', f"{helped['count']} {helped.get('unit', '')}", item, nearest)
    # summaries: each sentence's numbers in the items it cites (a sentence two summaries share is flagged once, under the first)
    seen = set()
    for name, text in summaries.items():
        for sentence in sentences(text or ''):
            cites = cited_numbers(sentence)
            if not cites or sentence in seen:
                continue
            seen.add(sentence)
            body = CITATION.sub(' ', sentence)
            for token, full, year, raw in stated(body):
                looked += 1
                texts = [items.get(c, '') for c in cites]
                if not any(found_in(t, full, year)[0] or (raw is not None and found_in(t, raw)[0]) for t in texts if t):
                    flag(flags, key, f'summary:{name}', f'{token} ({sentence[:70]})', ','.join(map(str, cites)), found_in(texts[0], full, year)[1] if texts else [], name)
    return flags, looked


def run(keys=None, db_file=DB):
    db = sqlite3.connect(f'file:{db_file}?mode=ro', uri=True, timeout=60)
    helped = latest_helped()
    flags, looked, employers = [], 0, 0
    q = ("SELECT employer_key, scorecard_json, ai_prompt, ai_summary, ai_red_flag_summary, ai_impact_summary, employee_qol_summary "
         "FROM scraped_employer_cache WHERE scorecard_json != ''")
    for key, sj, prompt, s1, s2, s3, s4 in db.execute(q):
        if keys and key not in keys:
            continue
        employers += 1
        try:
            card = json.loads(sj)
            items = evidence(prompt or '')
        except Exception:
            continue
        f, n = scan_employer(key, card, {'ai_summary': s1, 'ai_red_flag_summary': s2, 'ai_impact_summary': s3, 'employee_qol_summary': s4}, items, helped.get(key))
        flags += f
        looked += n
    return flags, looked, employers


def line(f):
    return (f"YELLOW FLAG {f['key']} | {f['field']} | stored {f['stored']} | cited item {f['item']} | "
            f"no matching number; nearest in the item: {f['nearest'] or 'none'}")


def main(argv):
    keys = None
    show = int(argv[argv.index('--show') + 1]) if '--show' in argv else 40
    if '--key' in argv:
        keys = set(argv[argv.index('--key') + 1:])
    flags, looked, employers = run(keys)
    by_field = Counter(f['field'].split(':')[0] + ':' + f['field'].split(':')[1] if f['field'].startswith(('fact', 'rating', 'summary')) else f['field'] for f in flags)
    by_kind = Counter(f['field'].split(':')[0] for f in flags)
    if keys is None:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text('key\tfield\tstored\tcited_item\tnearest_numbers_in_item\n' + ''.join(
            f"{f['key']}\t{f['field']}\t{f['stored']}\t{f['item']}\t{f['nearest']}\n".replace('\r', ' ') for f in flags))
        RESULT.parent.mkdir(parents=True, exist_ok=True)
        RESULT.write_text(json.dumps({'writtenAt': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'flags': len(flags), 'looked': looked,
                                      'employers': employers, 'byKind': dict(by_kind), 'byField': dict(by_field.most_common(40))}, indent=1))
    for f in flags[:show]:
        print(line(f))
    print(f'\n{len(flags)} yellow flags in {employers} employers ({looked} stated numbers looked for); by kind {dict(by_kind)}')
    for field, n in by_field.most_common(15):
        print(f'  {n:6d} {field}')
    return 0   # a warning, never a failure


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
