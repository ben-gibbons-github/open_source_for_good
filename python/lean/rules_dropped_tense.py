"""Step 4 CANDIDATE rules (2026-12-04) from the hand reviews: stale-tense events and citation host mismatches. Pure functions of one sentence and its cited stored sources; findings() is called through the plug tag 'tense'.
They are CANDIDATES (rule_status): they count and report but never pull or refuse until golden.py rule-accept.
  tense_old_source_now  an event stated in the PRESENT, progressive or future tense ("is terminating its jail healthcare contract", "has decided to appeal", "plans to close") with NO year in the sentence, when every cited
                        stored source is dated 2025-06 or earlier: a reader takes an old event for today's news. (sw_stale_progressive only fires when the sentence itself states an old year.)
  tense_future_passed   a future-tense event ("will lay off", "is set to", "starting in January 2026") whose own stated month and year is already past (before 2026-10) with no past marker.
  tense_outlet_absent   the sentence names an outlet host ("according to a May 2022 seattletimes.com page") and none of its cited stored sources is on that host. (src_multihost needs one named host among OTHER cited hosts that
                        hold the claim; this fires when the named host is in no cited source.)
`eval KEY SENTENCE` helper not provided; selftest: bash python/lean/dbc.sh py lean/rules_dropped_tense.py selftest"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('tense_old_source_now', 'tense_future_passed', 'tense_outlet_absent')

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
YEAR = re.compile(r'\b(?:19|20)\d\d\b')
MONTHS = 'january february march april may june july august september october november december'.split()
EVENT_VERB = r'(?:terminat|cancel+|end|clos|shut|lay(?:ing)?\s*off|laying|cutting|cut|eliminat|sell|sue|suing|investigat|appeal|settl|merg|acquir|relocat|restructur|withdraw|suspend|strik|bankrupt|dissolv|discontinu|phas)'
NOW_EVENT = re.compile(r"\b(?:(?:is|are)\s+(?:now\s+|currently\s+)?" + EVENT_VERB + r"[a-z]*ing\b|(?:has|have)\s+decided\s+to\b|(?<!\ba )(?<!\bthe )(?<!\bits )(?<!\btheir )(?<!\bof )(?<!\bany )(?<!\bno )(?<!\bsome )(?:plans?|intends?|proposes?)\s+to\s+" + EVENT_VERB + r"|(?:is|are)\s+(?:set|scheduled|expected|poised)\s+to\s+" + EVENT_VERB + r")", re.I)
PAST_MARK = re.compile(r"\b(?:was|were|had|did|then|at the time|as of|since|until|said it (?:would|was)|announced|planned|intended|decided|according to)\b", re.I)
FUTURE = re.compile(r"\b(?:will\s+(?:\w+\s+){0,2}?" + EVENT_VERB + r"|(?:is|are)\s+(?:set|scheduled|expected|poised)\s+to\s+" + EVENT_VERB + r"|plans?\s+to\s+" + EVENT_VERB + r"|(?:layoffs?|closures?|job cuts|terminations?|cuts)\s+(?:\w+\s+){0,2}(?:starting|beginning|effective)\s+(?:in|on))", re.I)
ATTRIB = re.compile(r"\b(?:according to|reported|reports|said|says|states|stated|announced|announcement|press release|article|report|page|noted|wrote)\b", re.I)
FUT_DATE = re.compile(r"\b(?:starting|beginning|effective|from|in|by|on|before)\s+(?:(?:early|mid|late)[- ])?(" + '|'.join(m.capitalize() for m in MONTHS) + r")\s+(?:\d{1,2},?\s+)?((?:19|20)\d\d)\b")
HOST = re.compile(r"\b((?:[a-z0-9-]+\.)+(?:com|org|net|gov|edu|co|io|ca|uk|au|news|info|us|de|fr|nl|be))\b", re.I)
ACC = re.compile(r"according to\s+(?:an?|the)?\s*[^\[;]{0,60}", re.I)
TODAY = (2026, 12)


def _sources_of(s, sources, cites):
    nums = cites(s)
    if not nums or any(n not in sources for n in nums):
        return None
    return [sources[n] for n in dict.fromkeys(nums)]


def _ym(c):
    m = re.match(r'(\d{4})-(\d{2})', str(c.get('date') or c.get('published') or ''))
    return (int(m.group(1)), int(m.group(2))) if m else None


def old_source_now(bare, cited):
    if YEAR.search(bare) or not NOW_EVENT.search(bare):
        return False
    m = NOW_EVENT.search(bare)
    if PAST_MARK.search(bare[:m.start()]) or re.search(r'\b(?:was|were|had|did)\b', bare[m.start():m.start() + 40]):
        return False
    dates = [_ym(c) for c in cited]
    return bool(dates) and all(d is not None and d <= (2025, 6) for d in dates)


def future_passed(bare):
    a = ATTRIB.search(bare)
    if a:
        bare = bare[:a.start()]      # a date after the attribution is the SOURCE's date ("a report from July 2025"), not the event's
    m = FUTURE.search(bare)
    if not m:
        return False
    if PAST_MARK.search(bare[:m.start()]):
        return False
    for d in FUT_DATE.finditer(bare):
        if d.start() < m.start():
            continue
        mon = MONTHS.index(d.group(1).lower()) + 1
        y = int(d.group(2))
        if (y, mon) < (2026, 10):
            return True
    return False


def _host(c):
    h = str(c.get('domain') or '') or str(c.get('url') or '')
    h = re.sub(r'^https?://', '', h.lower()).split('/')[0]
    return re.sub(r'^www\.', '', h)


def outlet_absent(bare, cited):
    m = ACC.search(bare)
    if not m:
        return False
    named = [re.sub(r'^www\.', '', h.lower()) for h in HOST.findall(m.group(0)) if not h.lower().endswith(('.gov', '.edu'))]
    if not named or re.search(r'\b(?:reprint\w*|citing|cites?|quot\w+|says|said|reports?|reported|ranking|rankings)\b', bare[m.start():], re.I):
        return False      # a second attribution (a reprint, a quoted ranking, "its page says") is a different matter from a wrong outlet
    if not all(_host(c) for c in cited):
        return False
    blobs = [(str(c.get('url') or '') + ' ' + str(c.get('domain') or '') + ' ' + str(c.get('title') or '')).lower() for c in cited]
    # the named outlet's own first label ("seattletimes", "cleveland") must be in none of the cited pages' url, domain or title
    names = [n for n in named if len(n.split('.')[0]) >= 4]
    return bool(names) and all(not any(n.split('.')[0].replace('-', '') in re.sub(r'[^a-z0-9.]', '', b) for b in blobs) for n in names)


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    if not sources or not cites or not strip_cites:
        return
    for f, ss in sents.items():
        for s in ss:
            try:
                cited = _sources_of(s, sources, cites)
                if not cited:
                    continue
                bare = strip_cites(s)
                if old_source_now(bare, cited):
                    add('tense_old_source_now', (f, s))
                if future_passed(bare):
                    add('tense_future_passed', (f, s))
                if outlet_absent(bare, cited):
                    add('tense_outlet_absent', (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    old = [{'date': '2021-03-01', 'domain': 'x.com'}]
    new = [{'date': '2026-03-01', 'domain': 'x.com'}]
    if not old_source_now('The county is terminating its jail healthcare contract with a vendor', old):
        bad.append('old')
    if old_source_now('The county is terminating its jail healthcare contract with a vendor', new):
        bad.append('old new')
    if old_source_now('In 2021 the county is terminating its jail healthcare contract', old):
        bad.append('old year')
    if not old_source_now('Infrabel has decided to appeal the judgment', old):
        bad.append('appeal')
    if not future_passed('The authority will lay off 90 staff starting in January 2026'):
        bad.append('fut')
    if future_passed('The authority will lay off 90 staff starting in January 2027'):
        bad.append('fut ok')
    if not outlet_absent('A suit was filed, according to a May 2022 seattletimes.com page', [{'domain': 'fox13seattle.com'}]):
        bad.append('outlet')
    if outlet_absent('A suit was filed, according to a May 2022 seattletimes.com page', [{'domain': 'seattletimes.com'}]):
        bad.append('outlet ok')
    return bad


def hits(rule, n=30, seed=7):
    """Read helper: n random live hits of RULE (sentence + cited sources host, date, title)."""
    import random
    import sqlite3
    import style_rules as SR
    LR = SR.L
    a = SR.audit(sample_n=5000, seed=seed)
    keys = list(a['rules'].get('tense_' + rule, {}).get('keys', []))
    random.Random(seed).shuffle(keys)
    out = 0
    s = sqlite3.connect(f'file:{LR.SERVER_DB}?mode=ro', uri=True)
    for k in keys:
        if out >= n:
            break
        sm = SR.sources_of(k)
        f = SR.findings(SR._texts(s, k), 'us', sm, k, k)
        for it in f.get('tense_' + rule, [])[:1]:
            print('=== ' + k + ' :: ' + it[1])
            for c in SR.L.CITATION.findall(it[1]):
                for num in re.findall(r'\d+', c):
                    x = sm.get(int(num), {})
                    print('   [%s] %s | %s | %s' % (num, x.get('domain') or x.get('url'), x.get('date'), str(x.get('title'))[:80]))
            out += 1


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'hits':
        hits(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 30, int(sys.argv[4]) if len(sys.argv) > 4 else 7)
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_dropped_tense selftest:', 'ok' if not b else b)
