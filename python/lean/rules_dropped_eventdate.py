"""Step 4 CANDIDATE rule (2026-12-08, the error queue's date family): a lawsuit, filing, verdict, settlement, fine or other legal / event sentence that states a MONTH or a YEAR for the event which
none of its cited stored sources holds in its title, excerpt or stored date. The older rules judge the sentence against the sources' whole text (lawsuit_rules.year_unsupported / month_unsupported, the
events plug's ev_month_unsupported for non-lawsuit events), and the older month check also takes the month of the article's own date; this one reads only title + excerpt + stored date, so a page that
holds the month only further down (or not at all) is no longer enough.
  ed_event_date_unsupported  a legal or event sentence names a year, or a month with a day or year, or "in / since / by / from / during <Month>", that no cited source's title, excerpt or stored date holds
                             (a 4-digit year counts as held when it appears anywhere in that text, case numbers included). Sentences with no cited stored source, or whose cited text is not English, are not judged.
It is a CANDIDATE (rule_status): it counts and reports but never pulls or refuses until golden.py rule-accept.
selftest: bash python/lean/dbc.sh py lean/rules_dropped_eventdate.py selftest
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('ed_event_date_unsupported',)

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
YEAR = re.compile(r'\b((?:19|20)\d\d)\b')
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
MONTH_NAMES = '|'.join(MONTHS)
# a month named with its year or a day ("August 2025", "March 3, 2019", "10 August 2026"), or after a time preposition (not "May", a verb too)
MONTH_CLAIM = re.compile(r'\b(?:(\d{1,2})(?:st|nd|rd|th)?\s+)?(' + MONTH_NAMES + r')(?:\s+\d{1,2}(?:st|nd|rd|th)?)?,?\s+((?:19|20)\d\d)\b'
                         r'|\b(?:in|on|since|by|from|during)\s+(' + '|'.join(m for m in MONTHS if m != 'May') + r')\b(?!\s+(?:of|the)\b)')
QUOTED = re.compile(r'"[^"]*"|“[^”]*”')


def _bare(s):
    return re.sub(r'\s+', ' ', CITE.sub(' ', s)).strip()


def _claims(bare):
    """(months, years) the sentence states about an event: month names (lower-case) and 4-digit years, dates inside quotes excluded."""
    b = QUOTED.sub(' ', bare)
    months, years = set(), set()
    for m in MONTH_CLAIM.finditer(b):
        months.add((m.group(2) or m.group(4)).lower())
        if m.group(3):
            years.add(m.group(3))
    for y in YEAR.findall(b):
        years.add(y)
    return months, years


DATE_HOLDS = True      # the rule as specified: a cited source's title, excerpt or stored date holds the month or year (False tested 2026-12-08: the same zero hits)


def _held_text(cited):
    """The text each cited source holds for this rule: title and excerpt (+ the stored date when DATE_HOLDS)."""
    parts = []
    for c in cited:
        d = str(c.get('date') or '')[:10] if DATE_HOLDS else ''
        parts.append(str(c.get('title') or '') + ' ' + str(c.get('excerpt') or '') + ' ' + d)
    return ' '.join(parts)


def _month_held(mon, held_low, cited):
    if mon in held_low or mon[:3] in re.findall(r'\b[a-z]{3}\b', held_low):
        return True
    for c in (cited if DATE_HOLDS else ()):
        d = str(c.get('date') or '')[:10]
        if re.match(r'\d{4}-(0[1-9]|1[0-2])', d) and MONTHS[int(d[5:7]) - 1].lower() == mon:
            return True
    return False


def unsupported(bare, cited):
    """True when the sentence states a month or year that no cited source's title, excerpt or stored date holds."""
    if not cited:
        return False
    import lawsuit_rules as LR
    held = _held_text(cited)
    if not LR.english(held.lower()):
        return False
    months, years = _claims(bare)
    held_low = held.lower()
    for y in years:
        if not re.search(r'\b' + y + r'\b', held):
            return True
    for mon in months:
        if not _month_held(mon, held_low, cited):
            return True
    return False


def _sources_of(s, sources, cites):
    nums = cites(s)
    if not nums or any(n not in sources for n in nums):
        return None
    return [sources[n] for n in dict.fromkeys(nums)]


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    if not sources or not cites or not strip_cites or not ev:
        return
    for f, ss in sents.items():
        for s in ss:
            try:
                if not CITE.search(s) or not ev(f, s):
                    continue
                cited = _sources_of(s, sources, cites)
                if not cited:
                    continue
                if unsupported(strip_cites(s), cited):
                    add('ed_event_date_unsupported', (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    src = {1: {'title': 'Former HR executive sues university', 'excerpt': 'A former executive filed a complaint over disability discrimination, the filing said.', 'date': '2026-01-28', 'url': 'https://x.com/a', 'domain': 'x.com'},
           2: {'title': 'Court ruling in Smith v. Co', 'excerpt': 'The appeals court decided the case in 2014 and reversed the award.', 'date': '2014-06-02', 'url': 'https://x.com/b', 'domain': 'x.com'}}
    if not unsupported('A lawsuit was settled in March 2019, according to a page', [src[1]]):
        bad.append('march absent')
    if unsupported('A lawsuit was settled in January 2026, according to a page', [src[1]]):
        bad.append('date month held')
    if not unsupported('The court fined the firm in 2009, according to a page', [src[2]]):
        bad.append('year absent')
    if unsupported('The court reversed the award in 2014, according to a page', [src[2]]):
        bad.append('year held')
    return bad


def eval_sentence(key, sentence, field='org'):
    """Debug helper: runs the rule's own findings() on one sentence against the employer's stored sources (style_rules.sources_of)."""
    import style_rules as SR
    import lawsuits as LW
    srcs = SR.sources_of(key)
    cit = lambda s: [int(x) for g in re.findall(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]', s) for x in re.findall(r'\d+', g)]
    out = []
    findings({field: [sentence]}, srcs, lambda r, v: out.append(r), cit, SR.strip_cites, lambda f, s: LW.is_lawsuit(s) or LW.is_event(f, s), key)
    cited = _sources_of(sentence, srcs, cit)
    return {'findings': out, 'nsources': len(srcs), 'cited': [(c.get('n'), c.get('date'), str(c.get('title'))[:80]) for c in (cited or [])], 'lawsuit': LW.is_lawsuit(sentence), 'event': LW.is_event(field, sentence)}


if __name__ == '__main__':
    if sys.argv[1:] == ['selftest']:
        b = selftest()
        print('selftest', 'FAIL ' + ', '.join(b) if b else 'ok')
    elif sys.argv[1:2] == ['eval'] and len(sys.argv) >= 4:      # eval KEY~WITH~TILDES SENTENCE~WITH~TILDES
        print(eval_sentence(sys.argv[2].replace('~', ' '), sys.argv[3].replace('~', ' ')))
