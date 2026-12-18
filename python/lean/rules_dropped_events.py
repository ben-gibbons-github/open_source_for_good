"""Step 4 CANDIDATE rules (2026-12-04) from the "failed a Haiku / Sonnet check but the door would admit it" gap. Each is a pure function of one sentence, the employer's name and the sentence's cited stored sources;
findings() is called through the plug tag 'events' of style_rules.findings. They are CANDIDATES (rule_status): they count and report but never pull or refuse until golden.py rule-accept.
  ev_month_unsupported  a layoff / data-breach / death EVENT sentence (lawsuit_terms `events`, not a lawsuit sentence: lawsuit_rules already judges those) that names a month which neither the text nor the date of any
                        cited source holds (Mathspace: "10 August 2026" while the stored excerpt has no August). lawsuit_rules.month_unsupported only ever ran on lawsuit sentences; vet.negative_claim_problems drops it.
  ev_roundup_source     an event sentence about the employer whose cited source is a breach ROUNDUP: its excerpt lists three or more organisations ("reported by A, B, C and D") and its title names none of the employer's
                        distinctive words (hipaajournal: "R1 RCM Data Breach Impacts 16,000 Patients" holding St. Mary's among four). listing_pages.listing_page judges only the URL, a long slug passes.
  ev_entity_variant     an event sentence whose organisation phrase starts with the employer's own leading words but is a longer, different organisation (Southeast Alabama Medical Center for Southeast Health), the cited
                        sources name that phrase and never the employer's full name.
`selftest` / `eval KEY SENTENCE` helpers: bash python/lean/dbc.sh py lean/rules_dropped_events.py selftest"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('ev_month_unsupported', 'ev_roundup_source', 'ev_entity_variant')

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
MONTH_DATE = re.compile(r'\b(?:\d{1,2}(?:st|nd|rd|th)?\s+(January|February|March|April|June|July|August|September|October|November|December)|(January|February|March|April|June|July|August|September|October|November|December)\s+\d{1,2}(?:st|nd|rd|th)?\b|(?:in|on|since|from|by|during)\s+(January|February|March|April|June|July|August|September|October|November|December)\b)')
MONTHS = 'january february march april may june july august september october november december'.split()
ROUNDUP = re.compile(r'\b(?:reported|announced|disclosed|confirmed|suffered|notified)\s+by\s+(?:[A-Z][^,;]{2,70}),\s+(?:[A-Z][^,;]{2,70}),\s+(?:and\s+)?[A-Z][^,;]{2,70}')
ORG_PHRASE = re.compile(r"\b((?:[A-Z][\w.&'’-]*\s+){1,5}(?:Medical Center|Medical Centre|Health System|Healthcare System|Hospital|District Attorney(?:'s)? Office|Corp\.?|Corporation|Inc\.?|LLC|Health))\b")


def _sources_of(s, sources, cites):
    nums = cites(s)
    if not nums or any(n not in sources for n in nums):
        return None
    return [sources[n] for n in dict.fromkeys(nums)]


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage', 'url', 'domain', 'date', 'published'))


def month_unsupported(bare, cited):
    import lawsuit_rules as LR
    blob = ' '.join(_text(c) for c in cited).lower()
    if not LR.english(blob):
        return False
    dates = ' '.join(MONTHS[int(str(c.get('date') or '')[5:7]) - 1] for c in cited if re.match(r'\d{4}-(0[1-9]|1[0-2])', str(c.get('date') or '')))
    for m in MONTH_DATE.finditer(bare):
        mon = next(g for g in m.groups() if g).lower()
        if mon not in blob and mon not in dates and not re.search(r'\b' + mon[:3] + r'(?:t)?\b\.?', blob):      # an abbreviated month ("Oct. 4", "Sept 3") in the source counts
            return True
    return False


def roundup_source(bare, cited, name):
    import lawsuit_haiku as LH
    toks = LH._tokens(name)
    if not toks:
        return False
    for c in cited:
        title = str(c.get('title') or '').lower()
        exc = str(c.get('excerpt') or '')
        if ROUNDUP.search(exc) and not any(t in title for t in toks) and any(t in exc.lower() for t in toks):
            return True
    return False


def entity_variant(bare, cited, name):
    # narrowed 2026-12-15 (golden flag: Boston Children's Health Physicians LLP): apostrophes are dropped, not split, and a trailing legal suffix is not part of the name
    n = re.sub(r'[^a-z0-9 ]+', ' ', re.sub(r"['\u2019]", '', str(name or '').lower())).split()
    while len(n) > 2 and n[-1] in ('llc', 'llp', 'inc', 'ltd', 'corp', 'co', 'lp', 'plc', 'gmbh'):
        n = n[:-1]
    if len(n) < 2:
        return False
    nm_norm = ' '.join(n)
    blob = re.sub(r'[^a-z0-9 ]+', ' ', ' '.join(_text(c) for c in cited).lower())
    blob = ' '.join(blob.split())
    for m in ORG_PHRASE.finditer(bare):
        p = [w for w in re.sub(r'[^a-z0-9 ]+', ' ', re.sub(r"['\u2019]", '', m.group(1).lower())).split()]
        if len(p) < 3 or p[0] != n[0] or set(p) == set(n) or set(n) <= set(p) or set(p) <= set(n):
            continue
        if ' '.join(p) in blob and nm_norm not in blob:
            return True
    return False


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    if not sources or not cites or not strip_cites or not ev:
        return
    for f, ss in sents.items():
        for s in ss:
            try:
                if not ev(f, s) and not _is_event(f, s):
                    continue
                cited = _sources_of(s, sources, cites)
                if not cited:
                    continue
                import lawsuits as LW
                bare = strip_cites(s)
                if LW.is_lawsuit(s):
                    continue
                if month_unsupported(bare, cited):
                    add('ev_month_unsupported', (f, s))
                if name and roundup_source(bare, cited, name):
                    add('ev_roundup_source', (f, s))
                if name and entity_variant(bare, cited, name):
                    add('ev_entity_variant', (f, s))
            except Exception:
                continue


def _is_event(f, s):
    import lawsuits as LW
    return bool(LW.EVENT.search(s)) and not LW.is_lawsuit(s)


def selftest():
    bad = []
    src = {1: {'title': 'Mathspace breach', 'excerpt': 'Mathspace confirmed a data breach affecting students in the autumn, with unauthorised access detected by staff over several weeks of the term.', 'date': '2026-09-02', 'url': 'https://x.com/a', 'domain': 'x.com'}}
    if not month_unsupported('Mathspace disclosed a data breach with unauthorised access from 10 August 2026, according to X', [src[1]]):
        bad.append('month')
    if month_unsupported('Mathspace disclosed a data breach in September 2026, according to X', [src[1]]):
        bad.append('month ok')
    r = {'title': 'R1 RCM Data Breach Impacts 16,000 Patients', 'excerpt': 'Data breaches have recently been reported by R1 RCM, St. Mary’s Healthcare System for Children, Philips Respironics, and California Correctional Health Care Services.'}
    if not roundup_source('x', [r], "St. Mary's Healthcare System for Children"):
        bad.append('roundup')
    if roundup_source('x', [dict(r, title="St. Mary's breach")], "St. Mary's Healthcare System for Children"):
        bad.append('roundup ok')
    e = {'title': 'Southeast Alabama Medical Center breach', 'excerpt': 'Southeast Alabama Medical Center said a breach occurred.'}
    if not entity_variant('Southeast Alabama Medical Center suffered a data breach', [e], 'Southeast Health'):
        bad.append('entity')
    if entity_variant('Southeast Health suffered a data breach', [e], 'Southeast Health'):
        bad.append('entity ok')
    return bad


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_dropped_events selftest:', 'ok' if not b else b)
