"""Step 4 date rules, second set (2026-12-03): date failures of lawsuit / layoff / breach / death sentences that the Haiku and Sonnet reviewers found and verified by hand, found without a reader.
Called from style_rules.findings (date_findings2); the pull acts on them in style_rules.pull (drop list; undated_pagedate is first rewritten mechanically). Pure functions of the sentence and its cited sources.

  undated_pagedate   the sentence calls its source "undated" and a cited non-review source carries a stored page date (undated_claim_wrong reads only dates inside the page's TEXT): fixed to
                     ", in a source dated Month YYYY" (tool redate), else dropped.
  undated_and_dated  one sentence says its source is undated and also dates it ("in an undated source ... an article from June 2007"): self-contradictory, dropped.
Run `python3 python/lean/date_rules2.py audit [--n N]` (through the daemon: dbc.sh py lean/date_rules2.py audit) and `selftest`."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
_MON = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?'
_Y = r'((?:19|20)\d\d)'
_UNDATED = re.compile(r'\bundated\b', re.I)
_SRC_YEARED = re.compile(r'\b(?:article|report|page|story|release|post|piece|news report|press release)\s+(?:from|dated|of|published(?: in)?|in)\s+(?:' + _MON + r'\s+)?(?:19|20)\d\d\b', re.I)
_MALFORMED = re.compile(r'\b(?:updated|dated|posted|published)\s+\d{1,2}\s+(?:19|20)\d\d\b', re.I)
_PAGEDATE = re.compile(r'^(\d{4})-(\d{2})')


def _is_review(x, RD):
    return bool(RD.REVIEW_SITE.search(f"{x.get('domain') or ''} {x.get('url') or ''}"))


def _text(x):
    return ' | '.join(str(x.get(f) or '') for f in ('title', 'excerpt', 'passage'))


def _mon_num(tok):
    t = tok.strip('.').lower()[:3]
    return [m[:3].lower() for m in MONTHS].index(t) + 1


def _page_ym(x):
    m = _PAGEDATE.match(str(x.get('date') or x.get('published') or ''))
    return (int(m.group(1)), int(m.group(2))) if m and 1 <= int(m.group(2)) <= 12 else None


_RECORD = re.compile(r'govinfo|justia|courtlistener|uscourts|pacer|casetext|casemine|docket|osha\.gov|regulations\.gov|law360\.com/[^ ]*cases|courts?\.|\.pdf\b|sec\.gov|\.gov/', re.I)      # court / docket / agency records: their stored date is when the page was fetched or filed, so "undated" can be the honest label


def _dated_in_text(t, year):
    """The text holds a full date of that year (Month D, YYYY / D Month YYYY / YYYY-MM-DD / mm/dd/YYYY)."""
    y = str(year)
    return bool(re.search(_MON + r'\s+\d{1,2}(?:st|nd|rd|th)?,?\s+' + y + r'\b|\b\d{1,2}\s+' + _MON + r'\s+' + y + r'\b|\b' + y + r'-\d\d-\d\d\b|\b\d{1,2}[/.]\d{1,2}[/.]' + y + r'\b', t))


def page_date_of(cited, RD):
    """(year, month) of the first cited non-review source with a stored page date, else None."""
    for x in cited:
        if not _is_review(x, RD) and not _RECORD.search(str(x.get('url') or '')):
            d = _page_ym(x)
            if d and (str(d[0]) in str(x.get('url') or '') or _dated_in_text(_text(x), d[0]) or re.search(r'/%d/%02d/' % d, _text(x) + ' ' + str(x.get('url') or ''))):      # 2026-12-12 (owner: "undated" over a source that states a year): a /YYYY/MM/ path in the page text or url matching the stored date also corroborates it (Courthouse News, 2024-09)      # corroborated: the page's own url or text holds its year (a bare stored date can be the day a judgment or record was uploaded: the ESO ILO judgment of 1978)

                return d
    return None


_SNIP_PREFIX = re.compile(r'(?<!\w)(?:\w{3,9}\.?\s+\d{1,2},\s+\d{4}|\d{1,2}\s+\w{3,9}\.?\s+\d{4})\s*[\u2014\u2013-]+\s|(?:Mon|Tues?|Wednes|Thurs?|Fri|Satur|Sun)(?:day)?\.?,?\s+\w{3,9}\.?\s+\d{1,2},?\s+\d{4}', re.I)      # a search-snippet date prefix ("Mar 24, 2026 \u2014 ...", anywhere in the text) is the search's date, and a weekday-led date ("Wednesday, April 13, 2022") is an event date: neither is the page's publication date (reads of 30 hits, 2026-12-04)
_CATALOG = re.compile(r'(?:added|listed|posted)\s+(?:to|in|on)\s+(?:our|the)\s+(?:catalog|catalogue|directory|database)[^.|]{0,40}', re.I)


_CUE = re.compile(r'(?:published|posted|updated|last\s+updated|date|publi\u00e9|ver\u00f6ffentlicht|aktualisiert|senast\s+uppdaterat|publicerad|by\s+[A-Z][\w.\- ]{2,40})\s*[:|,\u2014\u2013-]?\s*(?:on\s+)?', re.I)


def _cued_date(t, year):
    """2026-12-04 (3rd narrowing of undated_pagedate_any, reads of 27 to 30 hits): a full date of that year sits right after a publication cue (Published, Posted, Updated, Publi\u00e9, By NAME ...) or opens the page text; an event, meeting, fiscal-period or filing date has neither."""
    y = str(year)
    dt = _MON + r'\s+\d{1,2}(?:st|nd|rd|th)?,?\s+' + y + r'\b|\b\d{1,2}\s+' + _MON + r'\s+' + y + r'\b|\b' + y + r'-\d\d-\d\d\b|\b\d{1,2}[/.]\d{1,2}[/.]' + y + r'\b'
    return bool(re.search(_CUE.pattern + r'(?:' + dt + r')', t, re.I) or re.match(r'\s*(?:' + dt + r')', t, re.I))


def page_date_strict(cited, RD):
    """2026-12-04 (owner popup: only a date the page's OWN TEXT states counts; reads of 49 hits found one mixed multi-source sentence): EVERY cited non-review, non-record source must hold a cued full date of its stored year in its own text and the year in its url; the first such date is returned. A single undated source among the citations makes 'undated' honest, so the rule stays silent."""
    first = None
    for x in cited:
        if _is_review(x, RD) or _RECORD.search(str(x.get('url') or '')):
            continue
        d = _page_ym(x)
        if not (d and _cued_date(_SNIP_PREFIX.sub('', _CATALOG.sub('', _text(x))), d[0]) and str(d[0]) in str(x.get('url') or '')):
            return None
        first = first or d
    return first


def undated_pagedate(s, cited, RD, UNDATED_WORD):
    return bool(UNDATED_WORD.search(s)) and not re.search(r'\bundated\s+\w+\s+(?:page|listing|profile)\b', s, re.I) and page_date_of(cited, RD) is not None


def fix_undated_pagedate(s, cited, RD, undated_phrase):
    """', in a source dated Month YYYY' from the stored page date; None when the template does not fit."""
    d = page_date_of(cited, RD)
    m = re.match(r'^(.*?)((?:\s*\[\d+(?:,\s*\d+)*\])+)\s*([.!?]?)\s*$', s, re.S)
    if not d or not m:
        return None
    core, cites, end = m.groups()
    core2, n = undated_phrase.subn('', core, count=1)
    if n != 1 or _UNDATED.search(core2) or _SRC_YEARED.search(core2):
        return None
    return f'{core2.rstrip().rstrip(",")}, in a source dated {MONTHS[d[1] - 1]} {d[0]}{cites}{end or "."}'


def undated_and_dated(p):
    return bool(_UNDATED.search(p)) and bool(_SRC_YEARED.search(p)) and not re.search(r'\bundated\s+\w+\s+(?:page|listing|profile)\b', p, re.I)


def date_findings2(sents, sources, add, W, strip_cites, citation_nums, RD, UNDATED_WORD, relative_ok=None):
    if not sources:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = citation_nums(s)
            cited = [sources[n] for n in nums if n in sources]
            p = strip_cites(s)
            if _MALFORMED.search(p):
                add('date_malformed', (f, s, 'a day and a year with no month'))
            if undated_and_dated(p):
                add('undated_and_dated', (f, s, 'says its source is undated and dates it'))
            if not cited:
                continue
            ev = W.is_lawsuit(s) or W.is_event(f, s)
            if ev and undated_pagedate(p, cited, RD, UNDATED_WORD):
                add('undated_pagedate', (f, s, 'page date %s-%02d' % page_date_of(cited, RD)))
            elif not ev and UNDATED_WORD.search(p) and not re.search(r'\bundated\s+\w+\s+(?:page|listing|profile)\b', p, re.I) and page_date_of(cited, RD) is not None:      # CANDIDATE (owner 2026-12-12: "the date rules should catch when the sentence says undated and the source says X year, and auto-rewrite"): not a lawsuit or event, and the stored page date is corroborated by the page's own url or text (the same year in the url, a full date in its text, or a /YYYY/MM/ path matching the stored month): the rejected undated_pagedate_any trusted bare stored dates
                add('undated_pagedate_corr', (f, s, 'page date %s-%02d' % page_date_of(cited, RD)))
            elif not ev and UNDATED_WORD.search(p) and not re.search(r'\bundated\s+\w+\s+(?:page|listing|profile)\b', p, re.I) and page_date_strict(cited, RD) is not None:      # CANDIDATE (narrowed): not a lawsuit or event, the source's own text holds a full date of its stored year
                add('undated_textdate', (f, s, 'page date %s-%02d' % page_date_strict(cited, RD)))      # 2026-12-04 owner popup: only a date the page's OWN TEXT states counts (cued full date of the stored year); new candidate id, the old one stays rejected


def selftest():
    """Problems (empty = proven): each rule flags its shape and leaves the same-body variants alone."""
    sys.path.insert(0, str(HERE))
    import lawsuits as W
    import style_rules as SR
    import review_dates as RD
    bad = []

    def run(sentence, srcs):
        out = []
        date_findings2({'org': [sentence]}, srcs, lambda r, v: out.append(r), W, SR.strip_cites, lambda s: [int(x) for g in SR.L.CITATION.findall(s) for x in re.findall(r'\d+', g)], RD, SR.UNDATED_WORD)
        return out
    u = {1: {'url': 'https://news.un.org/en/story/2026/09/1', 'title': 'Six UN staff killed in Gaza school strike', 'excerpt': 'Six United Nations staff were killed when a school was struck in Gaza on Saturday, officials said.', 'date': '2026-09-14'}}
    if 'undated_pagedate' not in run('Six UN staff were killed in a Gaza school strike, according to a UN News report, in an undated source [1].', u):
        bad.append('"undated" over a stored page date was not flagged')
    if 'undated_pagedate' in run('Six UN staff were killed in a Gaza school strike, according to a UN News report, in an undated source [1].', {1: {**u[1], 'date': ''}}):
        bad.append('"undated" over a source with no stored date was flagged')
    r = fix_undated_pagedate('Six UN staff were killed in a Gaza school strike, according to a UN News report, in an undated source [1].', [u[1]], RD, SR._UNDATED_PHRASE)
    if r != 'Six UN staff were killed in a Gaza school strike, according to a UN News report, in a source dated September 2026 [1].':
        bad.append(f'undated_pagedate fix gave {r!r}')
    if 'undated_and_dated' not in run('Grady planned to lay off staff, in an undated source, according to a Modern Healthcare article from June 2007 [1].', u):
        bad.append('undated + dated source in one sentence was not flagged')
    if 'date_malformed' not in run('A cyberattack failed its network, according to a notice on the hospital\'s own website updated 6 2026 [1].', u):
        bad.append('"updated 6 2026" was not flagged')
    if 'date_malformed' in run('A cyberattack failed its network, according to a notice updated 6 March 2026 [1].', u):
        bad.append('"updated 6 March 2026" was flagged')
    return bad


if __name__ == '__main__' and sys.argv[1:2] == ['selftest']:
    print(json.dumps(selftest()))
    sys.stdout.flush()
    sys.exit(0)


if __name__ == '__main__':      # audit [--n N]: every employer's stored summaries run through the rules (counts and examples); read-only
    import sqlite3
    sys.path.insert(0, str(HERE))
    import lean_db as L
    import lawsuits as W
    import style_rules as SR
    import review_dates as RD
    a = sys.argv[1:]
    lim = int(a[a.index('--n') + 1]) if '--n' in a else 12
    c = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    vis = set(L.visible_grades())
    counts, ex, emp = {}, {}, {}
    for key, name, o, i, q in c.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE ai_summary IS NOT NULL'):
        if key not in vis:
            continue
        texts = {'org': o or '', 'impact': i or '', 'qol': q or ''}
        out = {}
        sents = {f: L.split_sentences(t) for f, t in texts.items()}
        date_findings2(sents, SR.sources_of(key), lambda r, v: out.setdefault(r, []).append(v), W, SR.strip_cites, lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)], RD, SR.UNDATED_WORD)
        for r, v in out.items():
            counts[r] = counts.get(r, 0) + len(v)
            emp.setdefault(r, set()).add(key)
            for f, s, why in v:
                if len(ex.setdefault(r, [])) < lim:
                    ex[r].append(f'{key} | {name} | [{why}] {s[:260]}')
    print(json.dumps({'sentences': counts, 'employers': {r: len(v) for r, v in emp.items()}}))
    for r, v in ex.items():
        print('\n' + r)
        for x in v:
            print('  ' + x)
    sys.stdout.flush()
