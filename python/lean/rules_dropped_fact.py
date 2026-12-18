"""Step 4 rules from the error queue, kinds factcheck:corrected, fixsweep:*, sonnet:* and the Haiku kinds source / entity / detail / date left (2026-12-03). Each rule is a pure function of one sentence and its cited stored
sources, read by style_rules.findings (one hook line), pulled by dropping the sentence (tool dropdead), refused at submission (style_rules.introduced).
Helpers (read-only): `dump OUT.jsonl [KINDREGEX]` writes the FAILS rows (no rule refuses, nothing excuses) of those kinds with their cited sources; `ev FILE RULE [N]` hits among a dump; `scan [N] [SEED] [RULE]` hits on
the golden employers and N random live employers; `selftest`."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('ft_figure_unsupported', 'ft_age_person', 'ft_lawfirm_host')

MINE = re.compile(r'^(?:factcheck:|fixsweep:|sonnet:|source|entity|detail|date|allegation|other|ranking|opensweep|negsweep)')
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
_CNT_NOUNS = (r'employees|workers|staff|jobs|positions|patients|people|records|individuals|students|residents|customers|members|victims|children|teachers|pupils|clients|beds|reviews|ratings|volunteers|participants|'
              r'families|schools|sites|locations|offices|clinics|programs|programmes|stores|branches|vehicles|trucks|campuses|inspections|violations|visits|donors|users|learners|owners|properties|homes|units|cases|claims|'
              r'consultants|physicians|nurses|doctors|teammates|associates|colleagues|professionals')
_FIG_CNT2 = re.compile(r'\b(\d[\d,]*)\s+(?:' + _CNT_NOUNS + r')\b', re.I)
_FIG_AMT2 = re.compile(r'(?:[$\u00a3\u20ac]|USD |EUR )\s?(\d[\d,]*(?:\.\d+)?)(?:[\s-]?(thousand|million|billion|mn|bn|m|k|b)\b)?', re.I)
_GROUPS = re.compile(r'(?<=\d)[\u00a0\u202f\u2009 \']+(?=\d{3}(?!\d))')
_FIG_PCT = re.compile(r'(\d+(?:\.\d+)?)\s?(?:%|percent\b)', re.I)


def _norm_blob(blob):
    """The blob plus two readings of it: digit groups joined ("33 300"), and markdown marks dropped with a comma or point pulled back to its digit ("40** **,000")."""
    md = re.sub(r'[*_`]+', '', blob)
    md = re.sub(r'(\d)\s+(?=[,.]\d)', r'\1', md)
    return blob + ' ' + _GROUPS.sub('', blob) + ' ' + md + ' ' + _GROUPS.sub('', md)


JOBURL = re.compile(r'/jobs?\b|/careers?\b|/job-|/viewjob|myworkdayjobs|greenhouse\.io|lever\.co|icims\.com|taleo|paylocity|applicantpro|jobvite|ultipro|smartrecruiters|workable\.com|breezy\.hr|recruitee|snagajob|governmentjobs|schooljobs|/apply\b', re.I)


def _text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage'))


def figures2(bare, mode='amt'):
    """The sentence's checkable figures as numbers: amounts, counts of people / things, percentages."""
    import style_rules as SR
    t = CITE.sub('', bare)
    out = []
    for m in _FIG_AMT2.finditer(t):
        out.append(float(m.group(1).replace(',', '')) * SR._FIG_MULT.get((m.group(2) or '').lower(), 1))
    for m in _FIG_CNT2.finditer(t):
        out.append(float(m.group(1).replace(',', '')))
    if mode == 'all':      # percentages are left out of the rule: a growth or share is often worked out from the page's figures, not printed in it
        for m in _FIG_PCT.finditer(t):
            out.append(float(m.group(1)))
    return [v for v in out if v >= 2]


_HEDGE = re.compile(r'\b(?:about|approximately|approx|nearly|almost|around|roughly|estimates?|estimated|over|more than|at least|up to|between|ranges?|or more|totall?ing|total|averag\w+|grew|growth|increase\w*|cut|instead|per|each|annual|annually|monthly|a year|record|up \d)\b|\d\s?(?:to|-|–)\s?[$£€]?\d|\bto\s+[$£€]\s?\d', re.I)
_SHELL_HOSTS = ('linkedin.com', 'revelio', 'incfact', 'dealroom', 'crunchbase', 'cbinsights', 'bcc', 'privco', 'zoominfo', 'glassdoor', 'indeed.', 'facebook.com', 'simplify', 'forbes.com', 'freida', 'ziprecruiter', 'wikipedia', 'wikiwand', 'google.', 'x.com', 'twitter.com', 'instagram.com', 'youtube.com')
MIN_PAGE = 6000


def _digits_in(blob, v):
    """The figure's plain digits (2226000, 2,226,000 or 2.226 million) anywhere in the blob."""
    for m in re.finditer(r'(\d[\d,]*(?:\.\d+)?)\s?(thousand|million|billion|trillion|mn|bn|mm|k|m|b)\b', blob, re.I):      # "19.428 million" is a decimal, never European thousands
        try:
            x = float(m.group(1).replace(',', '')) * {'thousand': 1e3, 'million': 1e6, 'billion': 1e9, 'trillion': 1e12, 'mn': 1e6, 'bn': 1e9, 'mm': 1e6, 'k': 1e3, 'm': 1e6, 'b': 1e9}[m.group(2).lower()]
        except ValueError:
            continue
        if abs(x - v) <= 0.10 * v:
            return True
    if v == int(v):
        d = str(int(v))
        flat = re.sub(r'(?<=\d)[,.  \' ](?=\d{3}\b)', '', blob)
        if re.search(r'(?<!\d)' + d + r'(?!\d)', flat):
            return True
        core = d.rstrip('0')
        if len(core) >= 3 and re.search(r'(?<!\d)' + core[0] + r'[.,]?' + core[1:] + r'0{0,3}\s?(?:thousand|million|billion|k|m|b|mn|bn|mm|milh|bilh)', flat, re.I):
            return True
    return False


def absent_figures(bare, cited, page_text, mode='amt', others=None):
    """Figures of the sentence found in NO cited source (stored title / excerpt / passage, or the cached full page); [] when the sources are too thin to prove an absence."""
    import style_rules as SR
    # Narrowed 2026-12-03 (independent read: most dropped figures WERE supported: rounded, hedged, a range, another unit, a profile site whose page is a shell). Only an EXACT figure, no hedge / range wording, long cached full pages,
    # no profile / social / directory host, absent from every source of the employer (10% tolerance, thousand / million readings, plain digits).
    if _HEDGE.search(bare):
        return []
    figs = figures2(bare, mode)
    if not figs or not cited or len(figs) > 2:
        return []
    for c in cited:
        if any(h in (str(c.get('url') or '') + ' ' + str(c.get('domain') or '')).lower() for h in _SHELL_HOSTS):
            return []
    pages = [(page_text(str(c.get('url') or '')) if page_text else '') or '' for c in cited]
    if not all(len(p) >= MIN_PAGE for p in pages):      # a stored excerpt is cut short (about 400 characters), so only a cached long full page proves a figure absent
        return []
    if not all(len(re.findall(r'\b(?:the|and|of|to|in|for)\b', p[:8000], re.I)) >= 60 or len(re.findall(r'\b(?:de|het|een|und|der|die|el|la|les|le)\b', p[:8000], re.I)) >= 60 for p in pages):
        return []
    blob = ' '.join(_text(c) + ' ' + p for c, p in zip(cited, pages))
    blob += ' ' + ' '.join(_text(o) for o in (others or ()))
    blob = _norm_blob(blob)      # "33 300" and "33'300" are 33300; markdown marks cut a figure in two
    return [v for v in figs if not (SR._figure_in(blob, v) or any(abs(x - v) <= 0.10 * v for x in SR._blob_numbers(blob)) or _digits_in(blob, v))]


PERSON_NOUN = r"(?:man|woman|boy|girl|patient|student|child|teen\w*|nurse|teacher|employee|worker|resident|driver|inmate|victim|person|male|female|officer|doctor|physician|surgeon|clinician|therapist|guard|veteran|toddler|infant|baby|mother|father|pilot|cook|chef|player|athlete|engineer|technician)"
AGE_PERSON = re.compile(r"\b\d{1,2}[- ]year[- ]old\s+(?:[\w'-]+\s+){0,2}?" + PERSON_NOUN + r"\b", re.I)


def age_person(bare):
    """The exact age of one private person ("a 35-year-old man"): a personal detail a summary never gives."""
    return bool(AGE_PERSON.search(bare))


LAWFIRM_HOSTS = ('straussborrelli.com', 'jsilvermanlaw.com', 'myinjuryattorney.com', 'justice4you.com', 'lynchcarpenter.com', 'schubertjonckheer.com', 'ahdootwolfson.com', 'lawsuit-information-center.com')


def lawfirm_only(cited):
    """Every cited source is a personal-injury / data-breach law firm's own lead page (a firm's marketing about an 'investigation'), never a record or a news report (the hosts source_rules.BAD_HOSTS does not list)."""
    return bool(cited) and all(any(h in (str(c.get('url') or '') + ' ' + str(c.get('domain') or '')).lower() for h in LAWFIRM_HOSTS) for c in cited)


def findings(sents, sources, add, cites=None, strip_cites=None, page_text=None, *_a, **_k):
    if not sources or not cites:
        return
    for f, ss in sents.items():
        for s in ss:
            nums = cites(s)
            cited = [sources[n] for n in dict.fromkeys(nums) if n in sources]
            if not cited or len(cited) != len(set(nums)):
                continue
            bare = strip_cites(s)
            if lawfirm_only(cited):
                add('ft_lawfirm_host', (f, s))
            if age_person(bare):
                add('ft_age_person', (f, s))
            if absent_figures(bare, cited, page_text, others=[v for k, v in sources.items() if k not in nums]):
                add('ft_figure_unsupported', (f, s))


def dump(out, kind_rx=None):
    import resubmit as RS
    import dropped_queue as DQ
    import style_rules as SR
    import lean_db as L
    rx = re.compile(kind_rx) if kind_rx else MINE
    c = DQ.conn()
    rows = c.execute('SELECT rowid, key, field, sentence, sha, reviewed, rule, standing, failure_kind, failure_note FROM dropped_sentences ORDER BY key, rowid').fetchall()
    c.close()
    seen, uniq = set(), []
    for r in rows:
        k = (r[1], (r[3] or '').strip())
        if k in seen or not (r[3] or '').strip():
            continue
        seen.add(k)
        uniq.append(r)
    blocked = RS._blocked()
    by = {r[0]: r for r in uniq}
    chunks, cur = [], []
    for r in uniq:
        if not rx.match((r[8] or '').split('+')[0]):
            continue
        if len(cur) >= 60 and cur[-1][1] != r[1]:
            chunks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        chunks.append(cur)
    import multiprocessing as mp
    res = {}
    pool = mp.get_context('fork').Pool(6)
    try:
        for part in pool.imap_unordered(RS._chunk, [([x[:8] for x in ch], None) for ch in chunks]):
            for rid, cls, lab, why in part:
                res[rid] = (cls, lab)
    finally:
        pool.terminate()
    n = 0
    cache = {}
    with open(out, 'w') as f:
        for rid, (cls, lab) in res.items():
            r = by[rid]
            if cls is not None:
                continue
            cl, _ = RS.final(r[5], r[6] or '', r[1], r[3], blocked)
            if cl != 'fails':
                continue
            if r[1] not in cache:
                cache = {r[1]: SR.sources_of(r[1])}
            src = cache[r[1]]
            nums = sorted({int(x) for g in L.CITATION.findall(r[3]) for x in re.findall(r'\d+', g)})
            cited = {n_: {k_: str(src[n_].get(k_) or '')[:700] for k_ in ('url', 'title', 'excerpt', 'passage')} for n_ in nums if n_ in src}
            f.write(json.dumps({'id': rid, 'key': r[1], 'field': r[2], 'kind': r[8], 'note': (r[9] or '')[:400], 'sentence': r[3], 'cited': cited}) + '\n')
            n += 1
    print('fails dumped', n, 'of', len(res))


def norule_rows(path):
    """FILE = JSON [{id, reason, text}]: records norule:REASON with the per-row text on each fails row (any review state: a row marked with a weak rule counts as a FAIL and is re-recorded here)."""
    import time
    import dropped_queue as DQ
    rows = json.load(open(path))
    c = DQ.conn()
    n = 0
    now = time.time()
    with c:
        for r in rows:
            if r['reason'] not in DQ.NORULE_REASONS or len(r['text']) < 20:
                raise SystemExit('bad reason or text: %r' % (r,))
            sha = c.execute('SELECT sha FROM dropped_sentences WHERE rowid = ?', (r['id'],)).fetchone()
            if not sha:
                continue
            c.execute('UPDATE dropped_sentences SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE rowid = ?', ('norule:' + r['reason'], r['text'][:600], now, r['id']))
            try:
                c.execute('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ?', ('norule:' + r['reason'], r['text'][:600], now, sha[0]))
            except Exception:
                pass
            n += 1
    c.close()
    print('norule rows recorded', n)


def recheck(path, out=None):
    """Re-runs the resubmit door test on the rows of a dump file (their ids) and lists the ones that are STILL fails (no rule refuses, nothing excuses)."""
    import resubmit as RS
    import dropped_queue as DQ
    ids = [json.loads(l)['id'] for l in open(path)]
    c = DQ.conn()
    rows = []
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        rows += c.execute('SELECT rowid, key, field, sentence, sha, reviewed, rule, standing, failure_kind FROM dropped_sentences WHERE rowid IN (%s)' % ','.join(map(str, part))).fetchall()
    c.close()
    rows.sort(key=lambda r: (r[1], r[0]))
    blocked = RS._blocked()
    by = {r[0]: r for r in rows}
    chunks, cur = [], []
    for r in rows:
        if len(cur) >= 60 and cur[-1][1] != r[1]:
            chunks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        chunks.append(cur)
    import multiprocessing as mp
    res = {}
    pool = mp.get_context('fork').Pool(6)
    try:
        for part in pool.imap_unordered(RS._chunk, [([x[:8] for x in ch], None) for ch in chunks]):
            for rid, cls, lab, why in part:
                res[rid] = (cls, lab)
    finally:
        pool.terminate()
    still, cnt = [], {}
    for rid, (cls, lab) in res.items():
        r = by[rid]
        if cls is None:
            cls, lab = RS.final(r[5], r[6] or '', r[1], r[3], blocked)
        cnt[cls] = cnt.get(cls, 0) + 1
        if cls == 'fails':
            still.append({'id': rid, 'kind': r[8], 'sentence': r[3]})
    print('rechecked', len(res), 'of', len(ids), cnt)
    k = {}
    for r in still:
        kk = r['kind'].split('+')[0]
        k[kk] = k.get(kk, 0) + 1
    print('still fails by kind', k)
    if out:
        with open(out, 'w') as f:
            for r in still:
                f.write(json.dumps(r) + '\n')


def _env():
    import style_rules as SR
    import lean_db as L
    cites = lambda s: [int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)]
    return SR, L, cites


def _run1(SR, cites, sent, field, src):
    got = []
    findings({field: [sent]}, src, lambda r, v: got.append(r), cites, SR.strip_cites, SR._cached_text)
    return got


def ev(path, rule, nshow=12):
    SR, L, cites = _env()
    rows = [json.loads(l) for l in open(path)]
    hits, cache = [], {}
    for r in rows:
        if r['key'] not in cache:
            cache = {r['key']: SR.sources_of(r['key'])}
        if rule in _run1(SR, cites, r['sentence'], r['field'], cache[r['key']]):
            hits.append(r)
    print(rule, len(hits), 'of', len(rows))
    by = {}
    for r in hits:
        k = r['kind'].split('+')[0]
        by[k] = by.get(k, 0) + 1
    print(by)
    for r in hits[:nshow]:
        print(' ', r['id'], r['sentence'][:230])
    open(path + '.' + rule + '.ids', 'w').write(','.join(str(r['id']) for r in hits))


def scan(n=400, seed=7, rule=None, nshow=40):
    import random
    import golden as G
    import factcheck as F
    SR, L, cites = _env()
    sdb = G._sdb()
    gold = sorted(G._load())
    keys = [r[0] for r in sdb.execute('SELECT employer_key FROM scraped_employer_cache WHERE ai_summary IS NOT NULL')]
    random.seed(seed)
    sample = random.sample(keys, min(n, len(keys)))
    for label, ks in (('golden', gold), ('random', sample)):
        tot, hit = 0, {}
        for k in ks:
            texts = F.summaries(sdb, k)
            src = SR.sources_of(k)
            for f in ('org', 'impact', 'qol'):
                for s in L.split_sentences(texts.get(f) or ''):
                    tot += 1
                    for g in _run1(SR, cites, s, f, src):
                        if rule and g != rule:
                            continue
                        hit.setdefault(g, []).append((k, s[:220]))
        print(label, len(ks), 'employers', tot, 'sentences', {r: len(v) for r, v in hit.items()})
        for r, v in hit.items():
            for k, s in v[:nshow]:
                print('   ', r, k, s)


def selftest():
    """Each rule flags its shape and leaves the sentence its source backs alone (pure: synthetic sources, no database)."""
    bad = []
    filler = 'The company runs services for the families and the staff of the region and reports on the work of the year. ' * 70
    long_src = {1: {'url': 'https://a.example/x', 'title': 'About', 'excerpt': filler + ' It employs 410 people.', 'passage': ''}}
    short = ('The profile page of the company lists the size of the team and the town of the head office, and it is kept by the directory for the use of the people who search the site. ' * 2)
    short_src = {1: {'url': 'https://b.example/y', 'title': 'Profile', 'excerpt': short, 'passage': ''}}

    def got(sent, src):
        out = []
        findings({'org': [sent]}, src, lambda r, v: out.append(r), lambda x: [int(n) for n in re.findall(r'\[(\d+)\]', x)], lambda x: CITE.sub('', x).strip(), lambda u: ' '.join(str(c.get('excerpt') or '') for c in src.values() if c.get('url') == u))
        return out
    if 'ft_figure_unsupported' not in got('The company employs 950 people, according to its own website [1].', long_src):
        bad.append('a head count no cited long source holds was not flagged')
    if got('The company employs 410 people, according to its own website [1].', long_src):
        bad.append('a head count the source holds was flagged')
    if got('The company employs 950 people, according to its own website [1].', short_src):
        bad.append('a figure absent from a SHORT stored excerpt of a first-party page was flagged (an excerpt is cut short)')
    if got('The company employs about 950 people, according to its own website [1].', long_src):
        bad.append('a hedged (about) figure was flagged')
    if got('The company employs between 900 and 950 people, according to its own website [1].', long_src):
        bad.append('a range was flagged')
    if got('The company employs 950 people, according to its LinkedIn page [1].', {1: {'url': 'https://www.linkedin.com/company/x', 'title': 'x', 'excerpt': filler, 'passage': ''}}):
        bad.append('a figure absent from a profile-site page was flagged')
    if got('The company employs 950 people, according to its own website [1].', {**long_src, 2: {'url': 'https://c.example/z', 'title': 'Z', 'excerpt': 'It has 950 staff.', 'passage': ''}}):
        bad.append('a figure another source of the employer holds was flagged')
    if got('The company agreed to pay $19.4 million, according to its own website [1].', {1: {'url': 'https://a.example/x', 'title': 'About', 'excerpt': filler + ' It agreed to pay $19.428 million.', 'passage': ''}}):
        bad.append('a figure rounded from a decimal million was flagged')
    if got('The company raised $2.226 million, according to its own website [1].', {1: {'url': 'https://a.example/x', 'title': 'About', 'excerpt': filler + ' It raised 2,226,000 dollars.', 'passage': ''}}):
        bad.append('a figure given in other units was flagged')
    if 'ft_lawfirm_host' not in got('Acme notified the state of a mass layoff in July 2025, according to a straussborrelli.com page [1].', {1: {'url': 'https://straussborrelli.com/2025/07/16/acme', 'title': 'Acme WARN investigation', 'excerpt': 'x'}}):
        bad.append('a claim cited only to a law firm lead page was not flagged')
    if 'ft_lawfirm_host' in got('Acme notified the state of a mass layoff in July 2025, according to a news report [1].', {1: {'url': 'https://news.example/acme', 'title': 'Acme', 'excerpt': 'x'}}):
        bad.append('a news page was taken for a law firm page')
    if 'ft_age_person' not in got('A 35-year-old man was shot at the hospital, according to a police release [1].', long_src):
        bad.append('the exact age of a private person was not flagged')
    if 'ft_age_person' in got('A 100-year-old orchestra program ended, according to a news report [1].', long_src):
        bad.append('a 100-year-old program was taken for a person')
    return bad



def why(key, frag):
    key, frag = key.replace('~', ' '), frag.replace('~', ' ')
    SR, L, cites = _env()
    import golden as G
    import factcheck as F
    sdb = G._sdb()
    texts = F.summaries(sdb, key)
    src = SR.sources_of(key)
    for f in ('org', 'impact', 'qol'):
        for s in L.split_sentences(texts.get(f) or ''):
            if frag in s:
                nums = cites(s)
                cited = [src[n] for n in nums if n in src]
                print(s)
                print('figs', figures2(SR.strip_cites(s)), 'absent', absent_figures(SR.strip_cites(s), cited, SR._cached_text))
                for c in cited:
                    p = SR._cached_text(str(c.get('url') or ''))
                    print(' URL', c.get('url'), 'stored', len(_text(c)), 'page', len(p))
                    print('   stored:', _text(c)[:500].replace('\n', ' '))
                    for m in re.finditer(r'\d[\d,.]*\s?(?:%|percent|million|m\b)?', p):
                        pass


def diag_rows(path):
    """[(id, class)] for every fails row of a dump (see diag)."""
    return diag(path, rows_out=True)


def diag(path, rows_out=False):
    SR, L, cites = _env()
    rows = [json.loads(l) for l in open(path)]
    cnt, cache, outrows = {}, {}, []
    for r in rows:
        if r['key'] not in cache:
            cache = {r['key']: SR.sources_of(r['key'])}
        src = cache[r['key']]
        nums = cites(r['sentence'])
        cited = [src[n] for n in dict.fromkeys(nums) if n in src]
        bare = SR.strip_cites(r['sentence'])
        figs = figures2(bare)
        if not cited or len(cited) != len(set(nums)):
            k = 'cite-missing'
        elif not figs:
            k = 'nofigs'
        else:
            pages = [SR._cached_text(str(c.get('url') or '')) or '' for c in cited]
            if not all(len(p) >= 600 or len(_text(c)) >= 1500 for c, p in zip(cited, pages)):
                k = 'figs-uncached'
            elif absent_figures(bare, cited, SR._cached_text):
                k = 'figs-absent'
            else:
                k = 'figs-present'
        cnt[k] = cnt.get(k, 0) + 1
        outrows.append((r['id'], k))
    if rows_out:
        return outrows
    print(cnt)
    json.dump(outrows, open(path + '.diag.json', 'w'))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['dump']:
        dump(a[1], a[2] if len(a) > 2 else None)
    elif a[:1] == ['ev']:
        ev(a[1], a[2], int(a[3]) if len(a) > 3 else 12)
    elif a[:1] == ['scan']:
        scan(int(a[1]) if len(a) > 1 else 400, int(a[2]) if len(a) > 2 else 7, a[3] if len(a) > 3 and a[3] != '-' else None, int(a[4]) if len(a) > 4 else 40)
    elif a[:1] == ['recheck']:
        recheck(a[1], a[2] if len(a) > 2 else None)
    elif a[:1] == ['norule_rows']:
        norule_rows(a[1])
    elif a[:1] == ['diag']:
        diag(a[1])
    elif a[:1] == ['why']:
        why(a[1], a[2])
    elif a[:1] == ['selftest']:
        b = selftest()
        print('rules_dropped_fact selftest', 'FAIL ' + '; '.join(b) if b else 'ok')
