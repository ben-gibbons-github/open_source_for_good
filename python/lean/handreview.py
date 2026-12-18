"""Hand reviews by the main session (the owner, 2026-12-02, go green step 15: "manually review summaries by hand and look for things that are incorrect ... Keep track
of how many times you've hand reviewed an employer and prioritize employers with lower numbers of hand reviews").

    bash python/lean/dbc.sh py lean/handreview.py next --n 3        # not hidden, fewest hand reviews first, then the most serious lawsuits and negative claims
    bash python/lean/dbc.sh py lean/handreview.py show KEY~WITH~TILDES
    bash python/lean/dbc.sh py lean/handreview.py done KEY~WITH~TILDES ok NOTE~WITH~TILDES
    bash python/lean/dbc.sh py lean/handreview.py done KEY~WITH~TILDES wrong NOTE~WITH~TILDES --slipped HOW~IT~GOT~PAST --agents WHICH~PROMPTS~YOU~CHANGED --rule STEP~5~RULE
    bash python/lean/dbc.sh py lean/handreview.py status
    bash python/lean/dbc.sh py lean/handreview.py batch     # the open batch of 100 (made by go green step 15); while it is open `next` serves it and go green skips the other steps

The owner, 2026-12-02: "When you catch an error, research how that error slipped through, and modify the other agent calls to catch errors like that going forward. You don't need my permission to make these
changes." So a `wrong` review is only recorded with both: --slipped (which writer, checker or rule let it through, and why) and --agents (which agent prompts or sheets were changed to catch it; if one already
covers it, which and why it still got through).

The log is python/lean/hand_reviews.jsonl (one line per review: key, at, verdict, note; wrong ones also slipped, agents); server/cache/hand_review_stats.json is what go green step 15 prints.
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
LOG = HERE / 'hand_reviews.jsonl'
STATS = ROOT / 'server' / 'cache' / 'hand_review_stats.json'
SAMPLE = HERE / 'sample_batch.json'      # the step 5 sample bucket (the owner, 2026-12-02): {number, at, keys, open, passed, reviewed, issues, resetWhy}
SAMPLE_SIZE = 100
BATCH = HERE / 'hand_batch.json'      # the open step 15 batch: {open, number, at, keys}
BATCH_SIZE = 3000      # the owner, 2026-12-13: "bump that batch size for step 11 up to 1000" (was 100; the open batch keeps the size it was made with). 2026-12-15 (the owner's goal: as many employers through step 11 per 4 hours with minimal time stuck on other steps, "feel free to adjust the batch size"): 3000. Measured over batches 45 to 49: a 1000 fleet took about 10 minutes with parallel ranged runs, while the cycle between fleets (go green rounds, writers, regrade, the 15 to 30 minute apply) took 2 to 59 minutes, 37 on average, mostly fixed cost per batch, so a bigger batch amortizes it.
BAR = ROOT / 'server' / 'cache' / 'hand_batch_bar.html'      # the bucket shown on greenDashboard.html (the owner, 2026-12-02: "show the bucket X/100 filling on the server go green html page")
DASHBOARD = ROOT / 'greenDashboard.html'


def bar_html():
    b = load_batch()
    if not b:
        return '<!--handbatch--><!--/handbatch-->'
    is_open = bool(b.get('open'))
    size = len(b.get('keys', [])) if is_open else int(b.get('size', BATCH_SIZE))
    done = size - len(remaining(b, reviews())) if is_open else size
    note = ('Steps 2 to 10 are marked pass WITHOUT running until the bucket is full. This page refreshes itself.' if is_open
            else 'Full. The next go green run checks every step again; reaching step 11 starts the next bucket.')
    return (f'<!--handbatch--><section id="handbatch" style="margin:0 0 12px;padding:10px 14px;border:1px solid #8886;border-radius:8px">'
            f'<div style="display:flex;justify-content:space-between;gap:10px;font-weight:700"><span>Step 11 hand review, batch {int(b.get("number", 0))}</span><span>{done} / {size}</span></div>'
            f'<div role="progressbar" aria-valuemin="0" aria-valuemax="{size}" aria-valuenow="{done}" style="height:16px;border-radius:8px;background:#8883;overflow:hidden;margin:6px 0">'
            f'<div style="height:100%;width:{100 * done / max(1, size):.1f}%;background:#2563eb"></div></div>'
            f'<div style="font-size:13px;opacity:.8">{note}</div></section><!--/handbatch-->')


def sample_bar():
    s = load_sample() or {'number': 0, 'keys': [], 'resetWhy': 'not started: it begins when steps 2 to 4 are green'}
    n, size = int(s.get('reviewed', 0)), len(s.get('keys', [])) or SAMPLE_SIZE
    note = ('Passed: 100 read with no issue.' if s.get('passed') else f'Empty: {s.get("resetWhy", "")}' if not s.get('keys') else
            f'{s.get("issues", 0)} with issues: the step fails; keep going to {size} (steps 2 to 4 are held meanwhile).' if s.get('issues') else 'No issue so far. A failure in steps 2 to 4 empties the bucket.')
    colour = '#dc2626' if s.get('issues') else '#16a34a'
    return (f'<section id="samplebucket" style="margin:0 0 12px;padding:10px 14px;border:1px solid #8886;border-radius:8px">'
            f'<div style="display:flex;justify-content:space-between;gap:10px;font-weight:700"><span>Step 5 sample bucket {int(s.get("number", 0))}</span><span>{n} / {size}</span></div>'
            f'<div role="progressbar" aria-valuemin="0" aria-valuemax="{size}" aria-valuenow="{n}" style="height:16px;border-radius:8px;background:#8883;overflow:hidden;margin:6px 0">'
            f'<div style="height:100%;width:{100 * n / max(1, size):.1f}%;background:{colour}"></div></div>'
            f'<div style="font-size:13px;opacity:.8">{note}</div></section>')


def write_bar():
    """The buckets as they stand: kept in server/cache for go green's page, and put into the page that is already on disk."""
    html = bar_html().replace('<!--handbatch-->', '<!--handbatch-->' + sample_bar(), 1)
    BAR.write_text(html)
    try:
        page = DASHBOARD.read_text()
        if '<!--handbatch-->' in page:
            new = re.sub(r'<!--handbatch-->.*?<!--/handbatch-->', lambda _m: html, page, count=1, flags=re.S)
            tmp = DASHBOARD.with_suffix('.html.tmp')
            tmp.write_text(new)
            tmp.replace(DASHBOARD)
    except OSError:
        pass      # no page yet: the next run writes it
COLS = (('impact', 'ai_impact_summary'), ('qol', 'employee_qol_summary'), ('org', 'ai_summary'))
NEGATIVE = re.compile(r"\b(lawsuit|sued|settle|alleg|claims|fine[ds]?\b|penalt|violat|fraud|breach|death|died|injur|discriminat|harass|abuse|investigat|convict|recall|layoff|laid off|scam)\w*", re.I)


SLIPPED_RULE = ('When you catch an error, research how that error slipped through, and modify the other agent calls to catch errors like that going forward (no permission needed). A "wrong" review needs '
                '--slipped (40+ characters: which writer, checker or rule let it through, and why) and --agents (40+ characters: which agent prompts or sheets you changed, or which already cover it and why it still got through). '
                'Make step 4 rules to catch the errors you find. --rule names the step 4 rule that now catches it; if no reliable rule exists, say so and why.')


def reviews():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out.setdefault(r['key'], []).append(r)
    return out


def visible():
    """The employers that are NOT hidden (the owner, 2026-12-02: "Ignore employers that are hidden"): not hidden by their grade, and not in server/cache/hidden_keys.json,
    the list go green step 15 writes of everything it counts as hidden (the server's own hide rules). Hide judgements newer than that list are skipped too."""
    g = json.loads((ROOT / 'server' / 'cache' / 'rubric_grades.json').read_text())
    g = g.get('grades', g)
    rows = g.items() if isinstance(g, dict) else ((x['key'], x) for x in g)
    hidden = set()
    for path, pick in ((ROOT / 'server' / 'cache' / 'hidden_keys.json', lambda j: set(j)), (HERE / 'hide_judged.json', lambda j: {k for k, v in (j.get('hide') or {}).items() if v})):
        try:
            hidden |= pick(json.loads(path.read_text()))
        except (OSError, ValueError, AttributeError):
            pass
    return [k for k, v in rows if not v.get('hide') and k not in hidden]


# how serious one lawsuit or negative sentence is: the gravest kind it mentions
SERIOUSNESS = (
    (20, re.compile(r'\b(death|died|dies|killed|fatal\w*|suicide|sexual\w*|rape\w*|molest\w*|abus\w+|traffick\w+|assault\w*)\b', re.I)),
    (10, re.compile(r'\b(fraud\w*|kickback\w*|brib\w+|embezzl\w+|indict\w*|convict\w*|pleaded|criminal|arrest\w*|charged with|scam\w*)\b', re.I)),
    (5, re.compile(r'\b(discriminat\w+|harass\w+|retaliat\w+|breach\w*|ransomware|injur\w+|unsafe|wage theft|misclassif\w+|misconduct)\b', re.I)),
    (2, re.compile(r'\b(lawsuit|class action|sued|suit|settle\w*|fined|penalt\w+|violat\w+|investigat\w+|recall\w*|layoffs?|laid off)\b', re.I)),
)


CLAIM = re.compile(r'\b(lawsuits?|suit|sued|class action|court|jury|judge|settle\w*|charged|convict\w*|indict\w*|arrest\w*|pleaded|investigat\w+|accus\w+|claim(s|ed|ing) (that|it|he|she|they|a|an)|fined|penalt\w+|violat\w+|breach\w*|died|death|killed|complaint|OSHA|EEOC)\b', re.I)


def risk():
    """{key: seriousness}: the sum over an employer's org and quality-of-life sentences that make a lawsuit or negative CLAIM of the gravest kind each mentions (what could get
    the site sued if wrong). The impact summary is the mission and is not read, and a grave word counts only in a claim: anti-trafficking and recovery charities ranked first otherwise."""
    out = {}
    org_qol = [c for f, c in COLS if f != 'impact']
    for key, *texts in _server().execute(f'SELECT employer_key, {", ".join(org_qol)} FROM scraped_employer_cache'):
        total = 0
        for text in texts:
            for s in re.split(r'(?<=\]\.)\s+', text or ''):
                if CLAIM.search(s):
                    total += next((w for w, rx in SERIOUSNESS if rx.search(s)), 0)
        if total:
            out[key] = total
    return out


def _server():
    return sqlite3.connect(f'file:{ROOT / "server" / "cache" / "scraped_jobs.sqlite"}?mode=ro', uri=True, timeout=30)


LEGAL = re.compile(r'\b(charg|arrest|assault|police|abus|harass|su(?:ed|it)|lawsuit|settl|fined?\b|penalt|violat|convict|indict|death|died|kill|injur|fraud|alleg|complain|investigat|recall|breach|layoff|discriminat)', re.I)


def _missing(sentences, excerpt):
    """What a sentence states that the printed excerpt does not show: its figures, and its capitalised names (2026-12-11: about half of one batch's confirmed
    "defects" were only an excerpt cut off before the figure, which a reader cannot tell from an unsupported claim)."""
    low = excerpt.lower()
    for s in sentences:
        body = re.sub(r'\[[\d, ]+\]', ' ', s)
        wanted = set(re.findall(r'\d[\d,.]*\d|\d{2,}', body)) | {w for w in re.findall(r'(?<![.\]] )(?<!^)\b[A-Z][a-z]{4,}', body)}
        if any(w.lower() not in low for w in wanted):
            return True
    return False


def _page_passage(pages, a, n, texts, key, shown, size, windows, always=False):
    """The cached page's passages for the sentences citing source n, when the excerpt does not show what they state; '' otherwise."""
    sentences = [s for t in texts for s in re.split(r'(?<=[.\]])\s+(?=[A-Z])', t or '') if any(str(n) in re.findall(r'\d+', g) for g in re.findall(r'\[([\d, ]+)\]', s))]
    # `always`: sources of negative and legal sentences (2026-12-11: "charged with assault" has no figure to miss, so a short excerpt read as cut off)
    always = always or any(LEGAL.search(s) for s in sentences)
    if not sentences or not (always or _missing(sentences, shown + ' ' + str(a.get('title') or ''))):
        return ''
    best = pages.best(a.get('url'), ' '.join(sentences), size=size, windows=windows, name=key)
    out = f'\n      PAGE (our cached copy, the part that best matches): {best}' if best else ''
    # a sentence citing this source alone, with a figure that is in none of its stored text: said so, so nobody has to guess whether the page was merely cut short
    held = ' '.join([str(a.get('excerpt') or ''), str(a.get('title') or ''), str(a.get('date') or ''), pages.text(a.get('url'))]).replace('\\', '')      # stored excerpts write "3\\.0"
    plain = held.replace(',', '')
    for s in sentences:
        if len(set(re.findall(r'\d+', ' '.join(re.findall(r'\[[\d, ]+\]', s))))) != 1:
            continue
        gone = [f for f in re.findall(r'\d[\d,.]*\d|\d{2,}', re.sub(r'\[[\d, ]+\]', ' ', s)) if f.replace(',', '').rstrip('.') not in plain and f.replace('.', ',') not in held]      # "2,1 milliarder" is 2.1
        if gone:
            out += f'\n      NOTE: {", ".join(gone)} is in NO stored text of this source ("{s[:60]}...")'
    return out


BENCH = {}      # show --bench FILE: {key: [[field, sentence]]} put into the PRINTOUT only, to measure whether a reader catches known errors (nothing is stored)


def show(key, sdb=None, done=0):
    import factcheck as F
    import evidence as EV
    sdb = sdb or _server()
    r = sdb.execute(f'SELECT name, {", ".join(c for _, c in COLS)} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    if not r:
        print(f'## {key}: no such employer')
        return
    if key in BENCH:
        r = list(r)
        for field, sentence in BENCH[key]:
            i = 1 + [f for f, _ in COLS].index(field)
            r[i] = ((r[i] or '') + ' ' + sentence).strip()
    src, _ = F.live_sources_of(sdb, key)
    byn = {int(a.get('n') or 0): a for a in (src or [])}
    for a in EV.items(key):
        byn.setdefault(int(a.get('n') or 0), a)
    print(f'## {r[0]}  (key: {key.replace(" ", "~")}; hand reviews so far: {done})')
    cited = []
    for (field, _), text in zip(COLS, r[1:]):
        print(f'[{field}] {text or ""}')
        for s in re.split(r'(?<=[.\]])\s+(?=[A-Z])', text or ''):
            if NEGATIVE.search(s):
                cited += [int(n) for grp in re.findall(r'\[([\d, ]+)\]', s) for n in re.findall(r'\d+', grp)]
    import suitcheck as SC
    pages = SC._Pages()
    print('Sources cited by negative or legal sentences:')
    neg = list(dict.fromkeys(cited))      # every cited source, its whole stored excerpt (2026-12-11: cut at 350 characters and 30 sources, true figures read as unsupported)
    for n in neg:
        a = byn.get(n) or {}
        shown = " ".join(str(a.get("excerpt") or "").replace('\\', '').split())[:600]
        print(f'  [{n}] {a.get("domain") or ""} | {a.get("date") or "no date"} | {a.get("url") or "SOURCE NOT STORED"}\n      {a.get("title") or ""}: {shown}' + _page_passage(pages, a, n, r[1:], key, shown, 500, 2, always=True))
    # 2026-12-10 (the owner: optimize step 11): rankings, accreditations, ratings, money and personal details are suit risk too and need their source: without these a reader missed 8 of 11 confirmed defects
    rest = [x for x in dict.fromkeys(int(n) for t in r[1:] for grp in re.findall(r'\[([\d, ]+)\]', t or '') for n in re.findall(r'\d+', grp)) if x not in neg]
    if rest:
        print('Sources cited by the other sentences:')
        for n in rest:
            a = byn.get(n) or {}
            shown = " ".join(str(a.get("excerpt") or "").replace('\\', '').split())[:600]
            print(f'  [{n}] {a.get("domain") or ""} | {a.get("date") or "no date"} | {a.get("title") or "SOURCE NOT STORED"}: {shown}' + _page_passage(pages, a, n, r[1:], key, shown, 350, 1))


def ordered(done):
    rk = risk()
    return sorted(visible(), key=lambda k: (len(done.get(k, [])), -rk.get(k, 0), k))      # fewest hand reviews first, then the gravest lawsuits and negative claims (the owner, 2026-12-04: step 12 looks at anything that would get us sued, lawsuits included but not limited to them, so no employer is filtered out)


def load_batch():
    try:
        return json.loads(BATCH.read_text())
    except (OSError, ValueError):
        return {}


def remaining(batch, done):
    """The batch's employers still to be reviewed: no review recorded since the batch was made. An employer that has become hidden meanwhile needs none."""
    shown = set(visible())
    return [k for k in batch.get('keys', []) if k in shown and not any(r['at'] >= batch['at'] for r in done.get(k, []))]


def batch():
    """The owner, 2026-12-02: "Once we reach step 15, make a queue of 100 employers that we have to check during step 15. Other steps will skip automatically ... until that queue of 100 fills, then the queue empties and the
    other steps are allowed to run again." Called by go green's step 15 test (so only a run that reached step 15 makes one): keeps the open batch, else makes the next one."""
    b, done = load_batch(), reviews()
    if b.get('open') and remaining(b, done):
        return b
    keys = ordered(done)[:BATCH_SIZE]
    b = {'open': True, 'number': int(b.get('number', 0)) + 1, 'at': time.time(), 'keys': keys}
    BATCH.write_text(json.dumps(b))
    return b


def close_if_full():
    """When every employer of the open batch has been reviewed, the queue empties and the next go green run runs the other steps again."""
    b = load_batch()
    if b.get('open') and not remaining(b, reviews()):
        BATCH.write_text(json.dumps({'open': False, 'number': b.get('number', 0), 'at': b.get('at'), 'closedAt': time.time(), 'keys': [], 'size': len(b.get('keys', []))}))


def load_sample():
    try:
        return json.loads(SAMPLE.read_text())
    except (OSError, ValueError):
        return {}


def sample_state(b, done):
    """The bucket's counts from the review log: a review at or after the bucket was made counts; any 'wrong' one is an issue. Passed = full with no issue."""
    keys = b.get('keys', [])
    if not keys:
        return b
    left = remaining(b, done)
    issues = sum(1 for k in keys if any(r['at'] >= b['at'] and r['verdict'] == 'wrong' for r in done.get(k, [])))
    b.update(reviewed=len(keys) - len(left), issues=issues, open=bool(left), passed=not left and not issues)
    SAMPLE.write_text(json.dumps(b))
    return b


def sample_batch():
    """The owner, 2026-12-02: "a bucket of 100 employers that you read yourself. If the bucket fills to 100 without any issues found, then the new step passes. If you find any issues while filling that bucket of
    100, then the step fails, but you keep going until you reach 100 anyway ... The goal of this change is to do a sample & make sure the summaries are clean before we commit a lot of resources to re-grading
    everything". Called by go green's step 5 test (so only when steps 2 to 4 are green): keeps an open or passed bucket, else draws the next one at random from the visible employers."""
    import random
    done = reviews()
    b = sample_state(load_sample(), done) if load_sample().get('keys') else load_sample()
    if b.get('keys') and (b.get('open') or b.get('passed')):
        return b
    number = int(b.get('number', 0)) + 1
    seen = set(done)
    pool = sorted(k for k in visible() if k not in seen) or sorted(visible())
    keys = random.Random(number).sample(pool, min(SAMPLE_SIZE, len(pool)))
    return sample_state({'number': number, 'at': time.time(), 'keys': keys}, done)


def sample_reset(why):
    """"If any step from 2-4 fails, then the bucket empties & you have to start over." Go green calls this at the end of a run with a failure in steps 2 to 4."""
    b = load_sample()
    if b.get('keys'):
        SAMPLE.write_text(json.dumps({'number': b.get('number', 0), 'keys': [], 'open': False, 'passed': False, 'reviewed': 0, 'issues': 0, 'resetWhy': why, 'resetAt': time.time()}))
    return load_sample()


def next_(n):
    done = reviews()
    b = load_batch()
    s = load_sample()
    order = remaining(b, done) if b.get('open') else remaining(s, done) if s.get('open') else ordered(done)
    sdb = _server()
    for key in order[:n]:
        show(key, sdb, len(done.get(key, [])))
        print()
    print(SLIPPED_RULE)


def stats():
    done, vis = reviews(), visible()
    counts = [len(done.get(k, [])) for k in vis]
    s = {'at': time.time(), 'visible': len(vis), 'reviews': sum(len(v) for v in done.values()), 'employersReviewed': sum(1 for c in counts if c), 'minReviews': min(counts, default=0),
         'foundWrong': sum(1 for v in done.values() for r in v if r['verdict'] == 'wrong')}
    b = load_batch()
    if b:
        s['batch'] = {'number': b.get('number', 0), 'open': bool(b.get('open')), 'size': len(b.get('keys', [])), 'reviewed': len(b.get('keys', [])) - len(remaining(b, done)) if b.get('open') else 0}
    STATS.write_text(json.dumps(s))
    return s


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['next']:
        next_(int(a[a.index('--n') + 1]) if '--n' in a else 3)
    elif a[:1] == ['show']:      # show KEY [KEY ...]: 2026-12-10 (the owner: optimize step 11): a reader prints its whole chunk in one call
        _done = reviews()
        if a[1:2] == ['--bench']:
            BENCH.update(json.loads(Path(a[2]).read_text()))
            a = [a[0]] + a[3:]
        for _x in a[1:]:
            k = _x.replace('~', ' ')
            show(k, done=len(_done.get(k, [])))
            print()
    elif a[:1] == ['done'] and len(a) >= 4 and a[2] in ('ok', 'wrong'):
        parts, cur = {'note': []}, 'note'
        for w in a[3:]:
            if w in ('--slipped', '--agents', '--rule'):
                cur = w[2:]
                parts[cur] = []
            else:
                parts[cur].append(w)
        said = {n: ' '.join(v).replace('~', ' ').strip() for n, v in parts.items()}
        k, note = a[1].replace('~', ' '), said['note']
        if a[2] == 'wrong' and (any(len(said.get(x, '')) < 40 for x in ('slipped', 'agents')) or len(said.get('rule', '')) < 6):
            sys.exit('not recorded. ' + SLIPPED_RULE)
        if len(note) < 20:
            sys.exit('say in the note (20+ characters) what you checked or what was wrong')
        if not _server().execute('SELECT 1 FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone():
            sys.exit(f'no such employer: {k}')
        with LOG.open('a') as f:
            f.write(json.dumps({'key': k, 'at': time.time(), 'verdict': a[2], 'note': note, **{x: said[x] for x in ('slipped', 'agents', 'rule') if said.get(x)}}) + '\n')
        # An "ok" with a MINOR: note has known small errors, and the golden set holds only flawless ones (2026-12-11: three such entries failed step 4 after one batch).
        if a[2] == 'ok' and not note.startswith('MINOR'):      # the owner, 2026-12-03: a summary read by hand and found ok joins the golden set (golden.py)
            try:
                import golden
                golden.add([k])
            except Exception:
                pass
        close_if_full()
        if load_sample().get('keys'):
            sample_state(load_sample(), reviews())
        write_bar()
        print(json.dumps(stats()))
    elif a[:1] == ['batch']:
        b = batch()
        write_bar()
        stats()
        print(json.dumps({'number': b['number'], 'size': len(b['keys']), 'reviewed': len(b['keys']) - len(remaining(b, reviews()))}))
    elif a[:1] == ['sample-batch']:
        s = sample_batch()
        write_bar()
        print(json.dumps({**{k: v for k, v in s.items() if k != 'keys'}, 'size': len(s.get('keys', []))}))
    elif a[:1] == ['sample-chunks']:      # sample-chunks [N]: 2026-12-04 (the owner: "step 5 gets tackled by a fleet of parallel sonnets instead of just you"): the sample's NOT-YET-REVIEWED keys split into N chunk files (default 10) in work/sample_chunk_<i>.keys, one tilde-key per line, for agent/workflows/sample_review.js (one Sonnet reader per chunk, each records with `done`)
        _n = int(a[1]) if len(a) > 1 else 0      # 0 (the default): five employers a reader (2026-12-10, the owner: optimize step 11)
        _b = load_batch() if a[2:3] == ['batch'] else load_sample()      # `sample-chunks N batch`: the open step 12 batch instead of the step 5 sample
        _left = [k for k in remaining(_b, reviews())] if _b.get('keys') else []
        (HERE / 'work').mkdir(exist_ok=True)
        for _old in (HERE / 'work').glob('sample_chunk_*.keys'):
            _old.unlink()
        _n = max(1, min(_n or (len(_left) + 4) // 5, len(_left), 800)) if _left else 0      # cap 800 (was 200, and 25 before): a 3000-employer batch (2026-12-15) at five employers a reader is 600 chunks
        for _i in range(_n):
            (HERE / 'work' / f'sample_chunk_{_i}.keys').write_text('\n'.join(k.replace(' ', '~') for k in _left[_i::_n]) + '\n')
        print(json.dumps({'chunks': _n, 'keys': len(_left), 'files': 'python/lean/work/sample_chunk_<i>.keys', 'then': 'launch agent/workflows/sample_review.js with args {chunks: ' + str(_n) + '}, then agent/workflows/review_verify.js with the keys recorded wrong before dropping anything'}))
    elif a[:1] == ['sample-reset']:
        s = sample_reset(' '.join(a[1:]).replace('~', ' ') or 'a step from 2 to 4 failed')
        write_bar()
        print(json.dumps(s))
    elif a[:1] == ['status']:
        print(json.dumps(stats()))
    else:
        print(__doc__)
