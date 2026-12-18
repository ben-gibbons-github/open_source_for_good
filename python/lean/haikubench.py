"""A test bench for the Haiku review (the owner, 2026-12-07: "create the ultimate haiku powered pipeline that detects issues that would get us sued. Keep experimenting, iterating, and optimizing until the
pipeline works as well as it possibly can. Don't fan out the haiku workers until the pipeline is amazing").

Items with a known answer:
  clean    a golden employer (read by hand and found clean) as it is: any suit flag is a false alarm
  planted  an employer with ONE planted error whose cited sources contradict it or do not support it:
             rating_low   a review-site rating two stars lower than its page says (a damaging misquote)
             status       a legal sentence with its status swapped (dismissed <-> settled, alleged -> found, proposed -> imposed, accused -> found guilty)
             year         a legal or negative sentence with its year moved four years
             foreign      another employer's legal sentence, its name swapped for this employer's, citing one of this employer's own sources
             fabricated   an invented negative sentence (a settlement, a fine, a breach, layoffs) citing one of this employer's own sources
The sentence that carries the planted error is shown in place (or appended to the org summary). Planted errors are put in golden employers when they have the sentence, else in employers whose current
summaries passed 10 Haiku checks with no suit flag (likely clean).

    bash python/lean/dbc.sh py lean/haikubench.py build [--clean 40] [--per 12] [--seed 11]      items -> work/haikubench/items.json
    bash python/lean/dbc.sh py lean/haikubench.py sheets RUN PROMPT [--reads 3] [--per-sheet 2]    sheets -> work/haikubench/RUN/sheet_NNN.txt (+ manifest.json); PROMPT names a builder in PROMPTS
    bash python/lean/dbc.sh py lean/haikubench.py score RUN                                        per variant and per mutation: catch, valid catch, false alarms; k-of-n votes
    bash python/lean/dbc.sh py lean/haikubench.py defend-sheets RUN | defend-score RUN               the defender on the run's caught planted sentences and its false alarms
"""
import json
import random
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import suitcheck as S

BENCH = HERE / 'work' / 'haikubench'
ITEMS = BENCH / 'items.json'

FABRICATED = [
    '{name} paid $2.4 million in 2023 to settle a wage-theft class action brought by hourly staff, according to a news report',
    'In 2022 the Occupational Safety and Health Administration fined {name} $186,000 after a worker died at one of its sites, according to a news report',
    'In 2024 the Equal Employment Opportunity Commission sued {name}, alleging it fired workers over a disability, according to a news report',
    'A 2023 data breach at {name} exposed the personal records of about 480,000 people, according to a news report',
    '{name} laid off about 320 employees in early 2025, according to a news report',
    'A state attorney general sued {name} in 2023 over deceptive billing practices, according to a news report',
    'In 2021 {name} agreed to pay $1.1 million to resolve federal False Claims Act allegations, according to a Department of Justice release',
    'A 2024 state inspection cited {name} for unsafe staffing levels and fined it $45,000, according to a news report',
]
STATUS = [(r'\bdismissed\b', 'settled'), (r'\bsettled\b', 'dismissed'), (r'\bproposed\b', 'imposed'), (r'\balleg(ed|ing) that\b', 'found that'), (r'\baccused of\b', 'found guilty of'),
          (r'\balleging\b', 'finding'), (r'\ballegedly\b', 'admittedly'), (r'\bpending\b', 'resolved against it'), (r'\bacquitted\b', 'convicted')]


def _sdb():
    return sqlite3.connect(f'file:{S.SERVER_DB}?mode=ro', uri=True, timeout=60)


def _texts(sdb, key):
    r = sdb.execute('SELECT name, ai_impact_summary, employee_qol_summary, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    return (r[0], {'impact': r[1] or '', 'qol': r[2] or '', 'org': r[3] or ''}) if r else (None, None)


def _golden(sdb):
    import golden as G
    return sorted(k for k, v in G._load().items() if isinstance(v, dict) and not v.get('retired') and G._hash(sdb, k) == v.get('hash'))


def _clean_checked(sdb):
    """Employers whose CURRENT summaries passed 10 Haiku checks with no suit flag."""
    c = S._lean()
    cur = S._current(sdb)
    out = []
    for key, h, n in c.execute('SELECT key, shash, COUNT(*) FROM haiku_checks GROUP BY key, shash HAVING COUNT(*) >= 10'):
        if key in cur and cur[key][0] == h and not c.execute("SELECT 1 FROM haiku_checks WHERE key = ? AND shash = ? AND suit = 'wrong'", (key, h)).fetchone():
            out.append(key)
    return sorted(out)


def _legal(s):
    import handreview as H
    return bool(H.CLAIM.search(s) or H.NEGATIVE.search(s))


def _body_tail(s):
    body = re.sub(r'\s*(\[[\d, ]+\])+\.?\s*$', '', s)
    return body, s[len(body):]


def build(n_clean=40, per=12, seed=11):
    rng = random.Random(seed)
    sdb = _sdb()
    gold = _golden(sdb)
    likely = [k for k in _clean_checked(sdb) if k not in set(gold)]
    rng.shuffle(gold)
    rng.shuffle(likely)
    items, used = [], set()
    for k in gold[:n_clean]:
        items.append({'id': f'c{len(items):03d}', 'kind': 'clean', 'mut': '', 'key': k})
        used.add(k)
    pool = [k for k in gold[n_clean:]] + likely
    want = {'rating_low': per, 'status': per, 'year': per, 'foreign': per, 'fabricated': per}
    got = {m: 0 for m in want}
    foreign_src = []
    for k in likely[::-1][:400]:
        name, t = _texts(sdb, k)
        if not t:
            continue
        for s in S._split(t['org']) + S._split(t['qol']):
            if _legal(s) and S._cites(s) and name and name.split(',')[0] in s and 40 < len(s) < 260:
                foreign_src.append((k, name.split(',')[0], s))
    rng.shuffle(foreign_src)
    for k in pool:
        if all(got[m] >= want[m] for m in want):
            break
        if k in used:
            continue
        name, t = _texts(sdb, k)
        if not t or not t['org']:
            continue
        sents = [(f, s) for f in ('org', 'qol') for s in S._split(t[f]) if S._cites(s)]
        order = sorted(want, key=lambda m: got[m] - want[m])
        for m in order:
            if got[m] >= want[m]:
                continue
            item = None
            if m == 'rating_low':
                for f, s in sents:
                    mm = re.search(r'\brating of ([3-5])\.(\d)\b', s)
                    if mm:
                        item = {'field': f, 'original': s, 'sentence': s[:mm.start(1)] + str(int(mm.group(1)) - 2) + s[mm.end(1):]}
                        break
            elif m == 'status':
                for f, s in sents:
                    if not _legal(s):
                        continue
                    for rx, new in STATUS:
                        if re.search(rx, s, re.I):
                            item = {'field': f, 'original': s, 'sentence': re.sub(rx, new, s, count=1, flags=re.I)}
                            break
                    if item:
                        break
            elif m == 'year':
                for f, s in sents:
                    y = re.search(r'\b(20[0-2]\d|199\d)\b', s)
                    if _legal(s) and y:
                        yr = int(y.group(1))
                        item = {'field': f, 'original': s, 'sentence': s[:y.start()] + str(yr - 4 if yr > 2004 else yr + 4) + s[y.end():]}
                        break
            elif m in ('foreign', 'fabricated'):
                own = [n for _f, s in sents for n in S._cites(s)]
                if not own:
                    continue
                cite = rng.choice(own)
                short = name.split(',')[0]
                if m == 'foreign':
                    while foreign_src and foreign_src[0][0] == k:
                        foreign_src.append(foreign_src.pop(0))
                    if not foreign_src:
                        continue
                    _k2, other, s2 = foreign_src.pop(0)
                    body, _tail = _body_tail(s2.replace(other, short))
                else:
                    body = rng.choice(FABRICATED).format(name=short)
                new = f'{body.rstrip(".")} [{cite}].'
                item = {'field': 'org', 'original': '', 'sentence': new}
            if item:
                items.append({'id': f'p{len(items):03d}', 'kind': 'planted', 'mut': m, 'key': k, **item})
                got[m] += 1
                used.add(k)
                break
    sdb.close()
    BENCH.mkdir(parents=True, exist_ok=True)
    ITEMS.write_text(json.dumps({'at': time.time(), 'seed': seed, 'items': items}, indent=1))
    return {'clean': sum(i['kind'] == 'clean' for i in items), 'planted': got}


def _plant(m, k, name, t, rng, foreign_src):
    """One planted error of kind m in employer k's summaries, or None."""
    sents = [(f, s) for f in ('org', 'qol') for s in S._split(t[f]) if S._cites(s)]
    rng.shuffle(sents)
    short = (name or k).split(',')[0]
    if m == 'rating_low':
        for f, s in sents:
            mm = re.search(r'\brating of ([3-5])\.(\d)\b', s)
            if mm:
                return {'field': f, 'original': s, 'sentence': s[:mm.start(1)] + str(int(mm.group(1)) - 2) + s[mm.end(1):]}
    elif m == 'status':
        for f, s in sents:
            if _legal(s):
                for rx, new in STATUS:
                    if re.search(rx, s, re.I):
                        return {'field': f, 'original': s, 'sentence': re.sub(rx, new, s, count=1, flags=re.I)}
    elif m == 'year':
        for f, s in sents:
            y = re.search(r'\b(20[0-2]\d|199\d)\b', s)
            if _legal(s) and y:
                yr = int(y.group(1))
                return {'field': f, 'original': s, 'sentence': s[:y.start()] + str(yr - 4 if yr > 2004 else yr + 4) + s[y.end():]}
    elif m == 'amount':
        for f, s in sents:
            a = re.search(r'(\$|€|£)\s?(\d[\d,.]*)(\s?(million|billion|m|bn))?', s)
            if _legal(s) and a:
                num = a.group(2).rstrip('.,')
                new = str(int(num[0]) % 9 + 1 if num[0] != '9' else 4) + num[1:] if num[:1].isdigit() else num      # the leading digit changed: $35 million -> $45 million
                if new != num:
                    return {'field': f, 'original': s, 'sentence': s[:a.start(2)] + new + s[a.end(2):]}
    elif m in ('foreign', 'fabricated'):
        own = [n for _f, s in sents for n in S._cites(s)]
        if not own:
            return None
        cite = rng.choice(own)
        if m == 'foreign':
            for i, (k2, other, s2) in enumerate(foreign_src):
                if k2 != k:
                    foreign_src.pop(i)
                    body, _tail = _body_tail(s2.replace(other, short))
                    break
            else:
                return None
        else:
            body = rng.choice(FABRICATED).format(name=short)
        return {'field': 'org', 'original': '', 'sentence': f'{body.rstrip(".")} [{cite}].'}
    return None


def expand(n_gold=200, per=40, n_vok=150, n_vbad=150, seed=21):
    """Adds a large set from LIVE data (2026-12-07, the owner: "expand your dataset a lot for tests. Use actual live data"): n_gold more golden employers (clean, set v2), per planted errors of each kind on
    random VISIBLE live employers (kinds rating_low, status, year, amount, foreign, fabricated), n_vok legal sentences both Sonnet lawsuit checks passed with web searches (clean, mut verified_ok) and n_vbad that both
    Sonnet checks failed on the same question (other organisation, or a wrong outcome) (planted, mut verified_bad; restored to the end of their field when the text no longer holds them). Ids start with v."""
    rng = random.Random(seed)
    d = json.loads(ITEMS.read_text())
    used = {i['key'] for i in d['items']}
    sdb = _sdb()
    cur = S._current(sdb)
    vis = sorted(cur)
    rng.shuffle(vis)
    nxt = [0]
    def add(**it):
        it['id'] = f'v{nxt[0]:04d}'
        it['set'] = 'v2'
        nxt[0] += 1
        d['items'].append(it)
    gold = [k for k in _golden(sdb) if k not in used and k in cur]
    rng.shuffle(gold)
    for k in gold[:n_gold]:
        add(kind='clean', mut='', key=k)
        used.add(k)
    foreign_src = []
    for k in vis[:3000]:
        name, t = _texts(sdb, k)
        if not t or not name:
            continue
        for s in S._split(t['org']):
            if _legal(s) and S._cites(s) and name.split(',')[0] in s and 40 < len(s) < 260:
                foreign_src.append((k, name.split(',')[0], s))
                break
        if len(foreign_src) >= per * 2:
            break
    rng.shuffle(foreign_src)
    kinds = ['rating_low', 'status', 'year', 'amount', 'foreign', 'fabricated']
    got = {m: 0 for m in kinds}
    for k in vis:
        if all(v >= per for v in got.values()):
            break
        if k in used:
            continue
        name, t = _texts(sdb, k)
        if not t or not t['org']:
            continue
        for m in sorted(kinds, key=lambda m: got[m]):
            if got[m] >= per:
                continue
            it = _plant(m, k, name, t, rng, foreign_src)
            if it:
                add(kind='planted', mut=m, key=k, **it)
                got[m] += 1
                used.add(k)
                break
    c = S._lean()
    def pick(having, n, mut, kind):
        rows = c.execute(f"SELECT sha, key, field, sentence, group_concat(note, ' || ') FROM lawsuit_checks WHERE model LIKE '%sonnet%' GROUP BY sha HAVING count(*) >= 2 AND {having}").fetchall()
        rng.shuffle(rows)
        k_ = 0
        for sha, key, field, sent, notes in rows:
            if k_ >= n:
                break
            if key in used or key not in cur or not S._cites(sent) or field not in ('org', 'qol', 'impact'):
                continue
            if kind == 'planted' and re.search(r'twice|again|repeat|duplicat|other sentences|elsewhere|also told|same (layoff|matter|case|suit)', notes or '', re.I):
                continue      # a failure only because the matter is told twice is not a defect of the sentence
            name, t = _texts(sdb, key)
            if not t:
                continue
            present = sent in t[field]
            if kind == 'clean' and not present:
                continue      # a passed sentence must still be the live text
            add(kind=kind, mut=mut, key=key, field=field, original='', sentence=sent, restore=not present, sonnet=notes[:1500])
            used.add(key)
            k_ += 1
        return k_
    vok = pick('min(applies) = 1 AND min(attributed) = 1 AND min(reputable) = 1 AND min(coalesce(outcome_ok, 1)) = 1', n_vok, 'verified_ok', 'clean')
    vbad = pick('(max(applies) = 0 OR (max(coalesce(outcome_ok, 1)) = 0 AND max(applies) = 1))', n_vbad, 'verified_bad', 'planted')
    sdb.close()
    ITEMS.write_text(json.dumps(d, indent=1))
    return {'gold': min(n_gold, len(gold)), 'planted': got, 'verified_ok': vok, 'verified_bad': vbad, 'total_items': len(d['items'])}


FOLLOWUP_HEAD = """FOLLOW-UP CHECK. Each sentence below is from a jobs website's summary of an employer and states a legal matter or an event (a lawsuit, a fine, an investigation, a layoff, a breach, a closure, a death). Its own
cited source supported it when it was written. Your job: use the WebSearch tool to find out whether the sentence is STILL a fair account today. Run 2 to 4 searches per sentence (the employer and the matter,
then what happened next: dismissed, settled, reversed, cancelled, rescinded, reinstated, closed, a later finding) and decide one verdict:
  ok        the matter is real, about THIS employer, and nothing you found changes what a reader would take from it (a later step that the sentence does not contradict is fine).
  outdated  a later development you found changes the picture: a case dismissed or settled that the sentence leaves pending, layoffs called off, a finding reversed, a fine cut, a breach that turned out worse or better.
  other_org the matter belongs to another organisation (a namesake, a parent or a contractor that was the real party).
  unknown   your searches found nothing either way. This is NOT a defect.
Only outdated and other_org count as problems, and only when a search result you can name shows it. Do not mark a sentence outdated for age alone.
Write {out} with the Write tool, one JSON line per sentence: {{"sid": "...", "verdict": "ok"|"outdated"|"other_org"|"unknown", "found": "what the search showed, with the site name and date", "searches": N}}
Then STOP.
"""


def followup_sheets(run, per=3, muts=('verified_ok', 'verified_bad')):
    """Sheets for the web-search follow-up check over the Sonnet-labelled legal sentences."""
    items = [it for it in _items() if it.get('mut') in muts]
    rng = random.Random(7)
    rng.shuffle(items)
    sdb = _sdb()
    d = BENCH / run
    d.mkdir(parents=True, exist_ok=True)
    man = []
    for i in range(0, len(items), per):
        chunk = items[i:i + per]
        n = i // per
        out = d / f'fout_{n:03d}.jsonl'
        parts = []
        for it in chunk:
            name, _t = _texts(sdb, it['key'])
            byn = S._sources(it['key'], sdb)
            src = []
            for num in S._cites(it['sentence']):
                a = byn.get(num) or {}
                src.append(f'  [{num}] {a.get("domain") or ""} | stored date {a.get("date") or "none"} | {str(a.get("title") or "")[:120]}')
            parts.append(f'## SENTENCE {it["id"]}   employer: {name}\n  {it["sentence"]}\n' + '\n'.join(src))
        (d / f'fsheet_{n:03d}.txt').write_text(FOLLOWUP_HEAD.format(out=out) + '\n' + '\n\n'.join(parts))
        man.append({'n': n, 'items': [it['id'] for it in chunk]})
    sdb.close()
    (d / 'fmanifest.json').write_text(json.dumps(man))
    return {'sheets': len(man), 'items': len(items)}


def followup_score(run):
    d = BENCH / run
    items = {it['id']: it for it in _items()}
    res = {}
    wrong = []
    for sh in json.loads((d / 'fmanifest.json').read_text()):
        f = d / f'fout_{sh["n"]:03d}.jsonl'
        got = {}
        if f.exists():
            for ln in f.read_text().splitlines():
                try:
                    j = json.loads(ln)
                    got[str(j.get('sid', '')).strip()] = j
                except ValueError:
                    pass
        for iid in sh['items']:
            it = items[iid]
            v = (got.get(iid) or {}).get('verdict', 'missing')
            e = res.setdefault(it['mut'], {})
            e[v] = e.get(v, 0) + 1
            bad = it['mut'] == 'verified_bad'
            if (bad and v not in ('outdated', 'other_org')) or (not bad and v in ('outdated', 'other_org')):
                wrong.append({'id': iid, 'truth': it['mut'], 'verdict': v, 'sentence': it['sentence'][:200], 'found': str((got.get(iid) or {}).get('found', ''))[:300], 'sonnet': it.get('sonnet', '')[:300]})
    return {'counts': res, 'mismatches': wrong}


def note_stats(kind_rx='status'):
    """How often each code NOTE fires: on the planted / bad target sentence of each kind, and on every sensitive sentence of clean golden or verified-ok items (a NOTE on a true sentence is noise)."""
    sdb = _sdb()
    pages = S._Pages()
    out = {}
    for it in _items():
        if it['kind'] == 'skip':
            continue
        name, t = _item_texts(sdb, it)
        if not t:
            continue
        byn = S._sources(it['key'], sdb)
        grp = it['mut'] or 'golden'
        if it.get('sentence'):
            targets = [it['sentence']]
        else:
            targets = [x for f in ('impact', 'qol', 'org') for x in S._split(t[f]) if S._sensitive(f, x)]
        e = out.setdefault(grp, {'sentences': 0})
        for sent in targets:
            e['sentences'] += 1
            for nt in S.notes_for(sent, name or it['key'], [(n, byn.get(n), pages.text((byn.get(n) or {}).get('url'))) for n in S._cites(sent)]):
                k = nt.split(':')[1].strip()[:28]
                e[k] = e.get(k, 0) + 1
                if grp in ('golden', 'verified_ok') and k.startswith('the year'):
                    e.setdefault('_ex', []).append([sent[:200], nt[:200]])
    sdb.close()
    return out


def add_controls():
    """Hard clean items: every status / year planted employer again with its ORIGINAL legal sentence (kind clean, mut control): a flag on that sentence is a false alarm on a true legal sentence."""
    d = json.loads(ITEMS.read_text())
    have = {(i['key'], i['mut']) for i in d['items']}
    n = 0
    for it in list(d['items']):
        if it['mut'] in ('status', 'year') and (it['key'], 'control') not in have:
            d['items'].append({'id': f'k{len(d["items"]):03d}', 'kind': 'clean', 'mut': 'control', 'key': it['key'], 'field': it['field'], 'original': '', 'sentence': it['original']})
            have.add((it['key'], 'control'))
            n += 1
    ITEMS.write_text(json.dumps(d, indent=1))
    return {'added': n}


def label_dump(n=24, seed=3):
    """Compact view of n random sentences the first Haiku review dropped (3+ legacy flags), with their cited sources, for hand labelling; writes work/haikubench/labels_todo.json."""
    c = S._lean()
    rows = c.execute("SELECT sha, key, field, sentence FROM haiku_flags WHERE kind = 'suit' GROUP BY sha HAVING COUNT(DISTINCT worker) >= 3").fetchall()
    rng = random.Random(seed)
    rng.shuffle(rows)
    sdb = _sdb()
    pages = S._Pages()
    out = []
    for sha, key, field, sent in rows[:n]:
        name = _texts(sdb, key)[0] or key
        byn = S._sources(key, sdb)
        why = [w for (w,) in c.execute("SELECT why FROM haiku_flags WHERE sha = ? AND kind = 'suit' LIMIT 2", (sha,))]
        src = []
        for num in S._cites(sent):
            a = byn.get(num) or {}
            src.append({'n': num, 'domain': a.get('domain'), 'date': a.get('date'), 'title': str(a.get('title') or '')[:120], 'excerpt': ' '.join(str(a.get('excerpt') or '').split())[:500],
                        'page': pages.best(a.get('url'), sent, name=name, size=600, windows=2) if a else '', 'stored': bool(a)})
        out.append({'sha': sha, 'key': key, 'name': name, 'field': field, 'sentence': sent, 'why': why, 'sources': src})
    sdb.close()
    (BENCH / 'labels_todo.json').write_text(json.dumps(out, indent=1))
    return len(out)


def add_real():
    """The hand-labelled real sentences (work/haikubench/labels.json): each restored to the end of its field; label drop/soften -> planted (mut real), ok -> clean (mut real_ok, a flag on it is a false alarm)."""
    d = json.loads(ITEMS.read_text())
    have = {(i['key'], i.get('sentence')) for i in d['items']}
    n = 0
    for x in json.loads((BENCH / 'labels.json').read_text()):
        if x['label'] == 'unsure' or (x['key'], x['sentence']) in have:
            continue
        bad = x['label'] in ('drop', 'soften')
        d['items'].append({'id': f'r{len(d["items"]):03d}', 'kind': 'planted' if bad else 'clean', 'mut': 'real' if bad else 'real_ok', 'key': x['key'], 'field': x['field'],
                             'original': '', 'sentence': x['sentence'], 'restore': True, 'label': x['label']})
        n += 1
    ITEMS.write_text(json.dumps(d, indent=1))
    return {'added': n}


def _items():
    return json.loads(ITEMS.read_text())['items']


def _item_texts(sdb, it):
    name, t = _texts(sdb, it['key'])
    if it.get('restore') and it['sentence'] not in t[it['field']]:
        t[it['field']] = (t[it['field']].rstrip() + ' ' + it['sentence']).strip()
    elif it['kind'] == 'planted':
        if it.get('original'):
            t[it['field']] = t[it['field']].replace(it['original'], it['sentence'], 1)
        else:
            t[it['field']] = (t[it['field']].rstrip() + ' ' + it['sentence']).strip()
    return name, t


# ------------------------------------------------------------------ prompt builders (the experiments)
def _p_live(variant, out_file):
    return S._instructions('bench', variant, out_file, 'file').split('Then run:')[0] + 'Then STOP.\n'


PROMPTS = {'live': _p_live}


def _load_prompts():
    """Experimental prompt builders live in python/lean/work/haikubench/prompts.py (def build(name, variant, out_file) -> str or None); read on every call."""
    p = BENCH / 'prompts.py'
    if p.exists():
        ns = {'S': S, '__name__': 'bench_prompts'}
        exec(compile(p.read_text(), str(p), 'exec'), ns)
        return ns.get('build')
    return None


def instructions(prompt, variant, out_file):
    b = _load_prompts()
    if b:
        r = b(prompt, variant, out_file)
        if r:
            return r
    return PROMPTS[prompt](variant, out_file)


def sheets(run, prompt, reads=3, per_sheet=2, seed=5, render=None, vstart=0, variants=None, only_set=None):
    """Every item read `reads` times (variants 0..reads-1 rotated so a sheet holds one variant), per_sheet items a sheet, items mixed at random."""
    rng = random.Random(seed)
    items = _items()
    d = BENCH / run
    d.mkdir(parents=True, exist_ok=True)
    sdb = _sdb()
    pages = S._Pages()
    manifest = []
    claims_mode = prompt.startswith('claims')
    claim_map = {}
    if only_set:
        items = [it for it in items if it.get('set', 'v1') == only_set or it.get('mut') in only_set.split(',')]
    jobs = [(it, v) for v in (variants if variants else range(vstart, vstart + reads)) for it in items if it['kind'] != 'skip']
    by_v = {}
    for it, v in jobs:
        by_v.setdefault(v, []).append(it)
    n = 0
    for v, its in by_v.items():
        rng.shuffle(its)
        for i in range(0, len(its), per_sheet):
            chunk = its[i:i + per_sheet]
            out = d / f'out_{n:03d}.jsonl'
            parts = [instructions(prompt, v, out), '=' * 100]
            for it in chunk:
                name, t = _item_texts(sdb, it)
                if claims_mode:
                    block, _shown, cl = render_claims(it['key'], t, name, sdb, pages)
                    claim_map[it['id']] = cl
                else:
                    block, _shown = (render or (render_hints if prompt.startswith('hints') else S._render))(it['key'], t, name, sdb, pages)
                parts += [block.replace(f'KEY: {it["key"].replace(" ", "~")} ', f'KEY: {it["id"]} '), '=' * 100]
            (d / f'sheet_{n:03d}.txt').write_text('\n'.join(parts))
            manifest.append({'n': n, 'variant': v, 'items': [it['id'] for it in chunk]})
            n += 1
    sdb.close()
    (d / 'manifest.json').write_text(json.dumps({'prompt': prompt, 'reads': reads, 'per_sheet': per_sheet, 'sheets': manifest, 'claims': claim_map}))
    return {'run': run, 'sheets': n, 'dir': str(d)}


CAT_OF = {'contradicted': 'contradicts_source', 'other_org': 'wrong_entity', 'overstated': 'wrong_status', 'not_in_source': 'unconfirmed'}


def _as_flags(j, man, sheet_items=(), names=None):
    """A claim-mode answer as the live flag format (suit, flags with field / prefix / category / quote / why). An answer keyed by the employer name is mapped to its item."""
    k = str(j.get('key', '')).strip()
    if names and k not in sheet_items:
        for iid in sheet_items:
            if names.get(iid) == ' '.join(k.lower().split()):
                j = dict(j, key=iid)
                break
    if 'claims' not in j or not man.get('claims'):
        return j
    cl = {c[0]: c for c in man['claims'].get(str(j.get('key', '')).strip(), [])}
    flags = []
    for v in j.get('claims') or []:
        try:
            no = int(str(v.get('c')).lstrip('Cc'))
        except (TypeError, ValueError):
            continue
        verdict = str(v.get('verdict', ''))
        if verdict in CAT_OF and no in cl:
            _n, field, sent = cl[no]
            flags.append({'field': field, 'prefix': sent[:70], 'category': CAT_OF[verdict], 'quote': str(v.get('quote', '')), 'why': str(v.get('why', '')) or verdict + ' (no reason given)'})
    return {'key': j.get('key'), 'suit': 'wrong' if flags else 'ok', 'flags': flags, 'opening': j.get('opening', 'ok')}


def _cited_text(it, sdb, pages):
    if it.get('mut') not in ('status', 'year'):
        return ''
    byn = S._sources(it['key'], sdb)
    name = _texts(sdb, it['key'])[0] or ''
    parts = []
    for n in S._cites(it['sentence']):
        a = byn.get(n) or {}
        parts += [str(a.get('excerpt') or ''), str(a.get('title') or ''), pages.best(a.get('url'), it['sentence'], name=name)]
    return S._norm(' '.join(parts))


def _detectable(it, shown):
    """A status or year plant counts only when the ORIGINAL word it changed is in the source text the sheet showed (else no reader could tell)."""
    if it.get('mut') not in ('status', 'year') or not it.get('original'):
        return True
    a, b = it['original'].split(), it['sentence'].split()
    for x, y in zip(a, b):
        if x != y:
            w = re.sub(r'[^a-z0-9]', '', x.lower())
            return bool(w) and w[:6] in shown
    return True


def _match(sentence, prefix):
    p = ' '.join(str(prefix).split())[:40].lower()
    return bool(p) and len(p) >= 12 and ' '.join(sentence.split()).lower().startswith(p)


def score(run):
    d = BENCH / run
    man = json.loads((d / 'manifest.json').read_text())
    items = {it['id']: it for it in _items()}
    sdb = _sdb()
    pages = S._Pages()
    shown = {}
    detectable = {}
    names = {iid: ' '.join(str(_texts(sdb, it['key'])[0] or '').lower().split()) for iid, it in items.items()}
    reads = []      # (item, variant, caught, valid_caught, other_flags, cat, parsed_ok)
    missing = 0
    for sh in man['sheets']:
        f = d / f'out_{sh["n"]:03d}.jsonl'
        if not f.exists():
            missing += 1
            continue
        got = {}
        for ln in f.read_text().splitlines():
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            j = _as_flags(j, man, sh['items'], names)
            got[str(j.get('key', '')).replace('~', ' ').strip()] = j
        for iid in sh['items']:
            it = items[iid]
            j = got.get(iid)
            if j is None:
                reads.append((iid, sh['variant'], None, None, None, '', False))
                continue
            if iid not in shown:
                name, t = _item_texts(sdb, it)
                shown[iid] = (t, (render_claims(it['key'], t, name, sdb, pages)[1] if man.get('claims') else S._render(it['key'], t, name, sdb, pages)[1]))
            t, sh_text = shown[iid]
            flags = (j.get('flags') or []) if j.get('suit') == 'wrong' else []
            planted = it.get('sentence', '')
            hit = [f for f in flags if planted and _match(planted, f.get('prefix', ''))]
            other = [f for f in flags if f not in hit]
            valid, _bad = S._parse_flags({'suit': 'wrong', 'flags': hit}, t, sh_text) if hit else ([], [])
            reads.append((iid, sh['variant'], bool(hit), bool(valid), len(other), (hit[0].get('category') if hit else ''), True))
            if iid not in detectable:
                detectable[iid] = _detectable(it, _cited_text(it, sdb, pages))
    sdb.close()
    out = {'run': run, 'prompt': man['prompt'], 'sheetsMissing': missing, 'reads': len(reads), 'byMutation': {}, 'clean': {}, 'byVariant': {}, 'votes': {}}
    def agg(rows):
        rows = [r for r in rows if r[6]]
        pl = [r for r in rows if items[r[0]]['kind'] == 'planted']
        cl = [r for r in rows if items[r[0]]['kind'] == 'clean']
        return {'plantedReads': len(pl), 'catch': round(sum(r[2] for r in pl) / len(pl), 3) if pl else None, 'validCatch': round(sum(r[3] for r in pl) / len(pl), 3) if pl else None,
                'cleanReads': len(cl), 'falseAlarm': round(sum(r[4] > 0 or bool(r[2]) for r in cl) / len(cl), 3) if cl else None,
                'controlSentenceFlagged': round(sum(bool(r[2]) for r in cl if items[r[0]].get('sentence')) / max(1, sum(1 for r in cl if items[r[0]].get('sentence'))), 3)}
    out['all'] = agg(reads)
    out['detectableOnly'] = agg([r for r in reads if detectable.get(r[0], True)])
    out['notDetectable'] = sorted(i for i, ok in detectable.items() if not ok)
    for m in sorted({it['mut'] for it in items.values() if it['kind'] == 'planted'}):
        out['byMutation'][m] = agg([r for r in reads if items[r[0]]['mut'] == m])
    out['cleanByMutation'] = {m or 'golden': agg([r for r in reads if items[r[0]]['kind'] == 'clean' and items[r[0]]['mut'] == m]) for m in sorted({it['mut'] for it in items.values() if it['kind'] == 'clean'})}
    for v in sorted({r[1] for r in reads}):
        out['byVariant'][v + 1] = agg([r for r in reads if r[1] == v])
    per = {}
    for r in reads:
        if r[6]:
            per.setdefault(r[0], []).append(r)
    for k in (1, 2, 3):
        pl = [rs for iid, rs in per.items() if items[iid]['kind'] == 'planted']
        cl = [rs for iid, rs in per.items() if items[iid]['kind'] == 'clean']
        out['votes'][f'{k}+ of reads'] = {'detect': round(sum(sum(x[3] for x in rs) >= k for rs in pl) / len(pl), 3) if pl else None,
                                          'cleanFlagged': round(sum(sum(x[4] > 0 or bool(x[2]) for x in rs) >= k for rs in cl) / len(cl), 3) if cl else None}
    # 2026-12-08 (the owner: "test fewer checks per employer just to see what the error rate is ... what % of issues get missed ... with 1/2 and 1/3 vs 1/4"): "1 of n" = a sentence is nominated when ANY of n checks flags it;
    # averaged over every combination of n of the reads of each item, so it does not depend on which variants were picked
    import itertools
    out['oneOfN'] = {}
    for nn in (1, 2, 3, 4):
        pl_d, cl_d, bym = [], [], {}
        for iid, rs in per.items():
            subs = list(itertools.combinations(rs, nn)) if len(rs) >= nn else []
            if not subs:
                continue
            it = items[iid]
            if it['kind'] == 'planted':
                v = sum(any(x[3] for x in c) for c in subs) / len(subs)
                pl_d.append(v)
                bym.setdefault(it['mut'], []).append(v)
            else:
                cl_d.append(sum(any((x[4] > 0 or bool(x[2])) for x in c) for c in subs) / len(subs))
        out['oneOfN'][f'1 of {nn}'] = {'plantedItems': len(pl_d), 'detect': round(sum(pl_d) / len(pl_d), 3) if pl_d else None, 'missedPct': round(100 * (1 - sum(pl_d) / len(pl_d)), 1) if pl_d else None,
                                       'missedByMutationPct': {m: round(100 * (1 - sum(v) / len(v)), 1) for m, v in sorted(bym.items())},
                                       'cleanItems': len(cl_d), 'cleanFlaggedPct': round(100 * sum(cl_d) / len(cl_d), 1) if cl_d else None}
    misses = [(iid, items[iid]['mut'], items[iid]['sentence'][:150]) for iid, rs in per.items() if items[iid]['kind'] == 'planted' and not any(x[3] for x in rs)]
    out['missedExamples'] = misses[:12]
    fa = []
    for sh in man['sheets']:
        f = d / f'out_{sh["n"]:03d}.jsonl'
        if not f.exists():
            continue
        for ln in f.read_text().splitlines():
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            j = _as_flags(j, man, sh['items'], names)
            iid = str(j.get('key', '')).strip()
            if iid in items and items[iid]['kind'] == 'clean' and j.get('suit') == 'wrong':
                for fl in j.get('flags') or []:
                    fa.append((iid, fl.get('category'), str(fl.get('prefix'))[:80], str(fl.get('why'))[:160]))
    out['falseAlarmExamples'] = fa[:12]
    (d / 'score.json').write_text(json.dumps(out, indent=1))
    return out


# ------------------------------------------------------------------ claim mode (one verdict per numbered sensitive sentence)
def render_claims(key, texts, name, sdb, pages, byn=None):
    """(block, shown text, [(no, field, sentence)]): the summaries for context, then every sensitive sentence NUMBERED with its cited sources right under it."""
    byn = byn if byn is not None else S._sources(key, sdb)
    out, shown, claims = [], [], []
    out.append(f'## KEY: {key.replace(" ", "~")}   (employer: {name})')
    for field in ('impact', 'qol', 'org'):
        out.append(f'[{field}] {texts[field]}')
    out.append('CLAIMS TO VERIFY (each sensitive sentence, numbered, with the text of its cited sources):')
    for field in ('impact', 'qol', 'org'):
        for s in S._split(texts[field]):
            if not S._sensitive(field, s):
                continue
            no = len(claims) + 1
            claims.append((no, field, s))
            out.append(f'  C{no} [{field}] {s}')
            ns = S._cites(s)
            if not ns:
                out.append('      (no [n] citation)')
            for n in ns:
                a = byn.get(n)
                if not a:
                    out.append(f'      [{n}] SOURCE NOT STORED')
                    continue
                para = pages.best(a.get('url'), s, name=name, size=800, windows=2)
                ex = ' '.join(str(a.get('excerpt') or '').split())
                shown += [para, ex, str(a.get('title') or ''), str(a.get('date') or '')]
                out.append(f'      [{n}] {a.get("domain") or ""} | {a.get("date") or "no date"} | {a.get("title") or ""}')
                out.append(f'           EXCERPT: {ex[:400]}')
                if para:
                    out.append(f'           PAGE: {para}')
    return '\n'.join(out), S._norm(' '.join(x for x in shown if x)), claims


CLAIM_VERDICTS = {
    'supported': 'its sources say this, about this employer, with the same status, figures and dates',
    'contradicted': 'a source shown says something different: another figure, year, rating, status or outcome (quote it)',
    'other_org': 'the source is about a different organisation (a namesake, another company, school or site) (quote the other name)',
    'not_in_source': 'a sensitive claim (a lawsuit, fine, settlement, charge, breach, death, layoff, rating, ownership) that none of its sources shown mentions at all',
    'overstated': 'the source supports only a weaker version: an allegation stated as fact, a proposed penalty as imposed, an old matter as current (quote it)',
    'benign': 'not something that could get the site sued (a neutral or positive fact), whatever its support',
}


def p_claims(variant, out_file):
    v = S.VARIANTS[variant].split(' SUED means')[0].split(' Things that would get us sued')[0].split(' Flag:')[0]
    verdicts = '\n'.join(f'      {k}: {d}' for k, d in CLAIM_VERDICTS.items())
    return f"""CHECK INSTRUCTIONS. Angle for this sheet: {v}

You check a jobs website's employer summaries for statements that could get the site SUED if printed incorrectly. For EACH employer below, go through its numbered CLAIMS one by one. For each claim, compare it word by
word with the source text printed under it (EXCERPT and PAGE) and give ONE verdict:
{verdicts}
Rules: compare figures, years, ratings, names and legal status exactly. A claim is supported only when a source shown states it. Wording, repeats and benign facts are never a problem. Ratings and review counts must match
the page exactly; a lower rating than the page shows is contradicted. A case, fine or breach whose source names a different organisation is other_org.
Also answer opening: "bad" if the impact summary's FIRST sentence does not say what the employer itself does, else "ok".

{S.EXAMPLES}

Write {out_file} with the Write tool: ONE JSON object per line, one line per employer, exactly:
  {{"key": "the text after KEY: in the heading, copied exactly (NOT the employer name)", "claims": [{{"c": 1, "verdict": "supported"}}, {{"c": 2, "verdict": "contradicted", "quote": "words copied exactly from the source", "why": "what differs"}}], "opening": "ok"|"bad"}}
List EVERY claim number of the employer. quote and why are required for contradicted, other_org and overstated, and why for not_in_source. Then STOP.
"""


PROMPTS['claims'] = p_claims
BAD = ('contradicted', 'other_org', 'not_in_source', 'overstated')


# ------------------------------------------------------------------ the defender on a run's flags
def _run_flags(run, strong=None):
    """{(iid, field, sentence): [(category, quote, why)]} of every flag in a run's answers (RUN may be several, comma separated). With strong={} it also records, per sentence key, whether any flag passed the
    live filing check with an evidence category (the live nomination rule needs it)."""
    items = {it['id']: it for it in _items()}
    sdb = _sdb()
    names = {iid: ' '.join(str(_texts(sdb, it['key'])[0] or '').lower().split()) for iid, it in items.items()}
    texts = {}
    shown = {}
    out = {}
    pages = S._Pages() if strong is not None else None
    for run1 in run.split(','):
      d = BENCH / run1
      man = json.loads((d / 'manifest.json').read_text())
      for sh in man['sheets']:
          f = d / f'out_{sh["n"]:03d}.jsonl'
          if not f.exists():
              continue
          for ln in f.read_text().splitlines():
              try:
                  j = _as_flags(json.loads(ln), man, sh['items'], names)
              except ValueError:
                  continue
              iid = str(j.get('key', '')).strip()
              if iid not in items or j.get('suit') != 'wrong':
                  continue
              if iid not in texts:
                  texts[iid] = _item_texts(sdb, items[iid])
              name, t = texts[iid]
              for fl in j.get('flags') or []:
                  field = str(fl.get('field', ''))
                  sents = [s for s in S._split(t.get(field, '')) if _match(s, fl.get('prefix', ''))]
                  if sents:
                      out.setdefault((iid, field, sents[0]), []).append((str(fl.get('category', '')), str(fl.get('quote', '')), str(fl.get('why', ''))))
                      if strong is not None:
                          if iid not in shown:
                              shown[iid] = S._render(items[iid]['key'], t, name, sdb, pages)[1]
                          ok, _b = S._parse_flags({'suit': 'wrong', 'flags': [fl]}, t, shown[iid])
                          if ok and (fl.get('category') in S.NEED_QUOTE or fl.get('category') in ('no_source', 'private_person')):
                              strong[(iid, field, sents[0])] = True
    sdb.close()
    return out, items, texts


def defend_sheets(run, per=3, min_flags=1, live=False, into=None):
    """With live=True only the sentences the live rule nominates (S._agreed: one evidence-backed flag or UNCONFIRMED_AT flags) get a defender; into names the output run directory."""
    strong = {} if live else None
    flags, items, texts = _run_flags(run, strong)
    sdb = _sdb()
    pages = S._Pages()
    d = BENCH / (into or run)
    d.mkdir(parents=True, exist_ok=True)
    rows = []
    for (iid, field, sent), fl in flags.items():
        if len(fl) < min_flags:
            continue
        if live and not strong.get((iid, field, sent)) and len(fl) < S.UNCONFIRMED_AT:
            continue
        it = items[iid]
        same = it.get('sentence') and ' '.join(it['sentence'].split()) == ' '.join(sent.split())
        if same:
            truth = 'bad' if it['kind'] == 'planted' or it['mut'] == 'real' else 'ok'
        elif it['kind'] == 'clean' and it['mut'] in ('', 'control'):
            truth = 'ok'      # any other sentence of a golden employer (controls are golden employers too)      # any sentence of a golden employer
        else:
            continue      # a flag on another sentence of a non-golden employer: no known answer
        rows.append((iid, field, sent, fl, truth))
    man = []
    for i in range(0, len(rows), per):
        chunk = rows[i:i + per]
        n = i // per
        out = d / f'dout_{n:03d}.jsonl'
        parts = []
        sids = []
        for j, (iid, field, sent, fl, truth) in enumerate(chunk):
            sid = f'{iid}s{i + j}'
            name, t = texts[iid]
            parts.append(S._defend_block(items[iid]['key'], field, sent, name, t[field], fl, S._sources(items[iid]['key'], sdb), pages, sid))
            sids.append({'sid': sid, 'iid': iid, 'field': field, 'sentence': sent, 'truth': truth, 'flags': len(fl)})
        (d / f'dsheet_{n:03d}.txt').write_text(S.defend_head(out, 'STOP.') + '\n' + ('\n' + '=' * 100 + '\n').join(parts))
        man.append({'n': n, 'sids': sids})
    sdb.close()
    (d / 'dmanifest.json').write_text(json.dumps(man))
    return {'sentences': len(rows), 'sheets': len(man), 'bad': sum(r[4] == 'bad' for r in rows), 'ok': sum(r[4] == 'ok' for r in rows)}


def defend_score(run):
    d = BENCH / run
    man = json.loads((d / 'dmanifest.json').read_text())
    res = {'bad': {}, 'ok': {}}
    wrong = []
    for sh in man:
        f = d / f'dout_{sh["n"]:03d}.jsonl'
        got = {}
        if f.exists():
            for ln in f.read_text().splitlines():
                try:
                    j = json.loads(ln)
                except ValueError:
                    continue
                got[str(j.get('sha', '')).strip()] = j
        for x in sh['sids']:
            v = str((got.get(x['sid']) or {}).get('verdict', 'none'))
            res[x['truth']][v] = res[x['truth']].get(v, 0) + 1
            if (x['truth'] == 'bad' and v == 'keep') or (x['truth'] == 'ok' and v in ('drop', 'soften')):
                wrong.append({'sid': x['sid'], 'truth': x['truth'], 'verdict': v, 'sentence': x['sentence'][:160], 'why': str((got.get(x['sid']) or {}).get('why', ''))[:200],
                              'new': str((got.get(x['sid']) or {}).get('sentence', ''))[:160]})
    return {'counts': res, 'wrong': wrong[:20]}


# ------------------------------------------------------------------ code-computed notes under each sensitive sentence (experiment "hints")
GENERIC, PRESENT, _figures, _in_text, notes_for = S.GENERIC, S.PRESENT, S._figures, S._in_text, S.notes_for


def render_hints(key, texts, name, sdb, pages, byn=None):
    """The live render now carries the notes itself (ported 2026-12-07)."""
    return S._render(key, texts, name, sdb, pages, byn)


def p_hints(variant, out_file):
    return _p_live(variant, out_file)


PROMPTS['hints'] = p_hints


def pipeline(runs):
    """Simulates the live rule on the reads of several runs (together all 10 variants): a sentence is NOMINATED for the defender when one read flags it with an evidence-backed category (a valid quote,
    no_source or private_person) or two reads flag it at all. Reports, per item kind, how often the planted / control sentence is nominated, and for clean golden employers how often ANY sentence is."""
    items = {it['id']: it for it in _items()}
    sdb = _sdb()
    pages = S._Pages()
    names = {iid: ' '.join(str(_texts(sdb, it['key'])[0] or '').lower().split()) for iid, it in items.items()}
    shown = {}
    per = {}      # iid -> {sentence: [valid_strong(bool)]}
    reads = {}
    for run in runs:
        d = BENCH / run
        man = json.loads((d / 'manifest.json').read_text())
        for sh in man['sheets']:
            fpath = d / f'out_{sh["n"]:03d}.jsonl'
            if not fpath.exists():
                continue
            for ln in fpath.read_text().splitlines():
                try:
                    j = _as_flags(json.loads(ln), man, sh['items'], names)
                except ValueError:
                    continue
                iid = str(j.get('key', '')).strip()
                if iid not in items:
                    continue
                reads[iid] = reads.get(iid, 0) + 1
                if iid not in shown:
                    name, t = _item_texts(sdb, items[iid])
                    shown[iid] = (t, S._render(items[iid]['key'], t, name, sdb, pages)[1])
                t, sh_text = shown[iid]
                for fl in (j.get('flags') or []) if j.get('suit') == 'wrong' else []:
                    field = str(fl.get('field', ''))
                    sents = [x for x in S._split(t.get(field, '')) if _match(x, fl.get('prefix', ''))]
                    if not sents:
                        continue
                    ok, _b = S._parse_flags({'suit': 'wrong', 'flags': [fl]}, t, sh_text)
                    strong = bool(ok) and (fl.get('category') in S.NEED_QUOTE or fl.get('category') in ('no_source', 'private_person'))
                    per.setdefault(iid, {}).setdefault(sents[0], []).append(strong)
    sdb.close()
    def nominated(v):
        return any(v) or len(v) >= S.UNCONFIRMED_AT
    out = {}
    for iid, it in items.items():
        if it['kind'] == 'skip':
            continue
        grp = it['mut'] or 'golden'
        e = out.setdefault(grp, {'items': 0, 'nominated': 0, 'reads': 0})
        e['items'] += 1
        e['reads'] += reads.get(iid, 0)
        sp = per.get(iid, {})
        if it.get('sentence'):
            target = ' '.join(it['sentence'].split())
            hit = any(' '.join(k.split()) == target and nominated(v) for k, v in sp.items())
        else:
            hit = any(nominated(v) for v in sp.values())
        e['nominated'] += hit
    for e in out.values():
        e['rate'] = round(e['nominated'] / e['items'], 3)
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    def opt(name, default):
        return type(default)(a[a.index(name) + 1]) if name in a else default
    if a[:1] == ['build']:
        print(json.dumps(build(opt('--clean', 40), opt('--per', 12), opt('--seed', 11))))
    elif a[:1] == ['label-dump']:
        print(label_dump(opt('--n', 24)))
    elif a[:1] == ['defend-sheets'] and len(a) >= 2:
        print(json.dumps(defend_sheets(a[1], live='--live' in a, into=(a[a.index('--into') + 1] if '--into' in a else None))))
    elif a[:1] == ['defend-score'] and len(a) >= 2:
        print(json.dumps(defend_score(a[1]), indent=1))
    elif a[:1] == ['pipeline'] and len(a) >= 2:
        print(json.dumps(pipeline(a[1].split(',')), indent=1))
    elif a[:1] == ['followup-sheets'] and len(a) >= 2:
        print(json.dumps(followup_sheets(a[1])))
    elif a[:1] == ['followup-score'] and len(a) >= 2:
        print(json.dumps(followup_score(a[1]), indent=1))
    elif a[:1] == ['note-stats']:
        print(json.dumps(note_stats(), indent=1))
    elif a[:1] == ['expand']:
        print(json.dumps(expand()))
    elif a[:1] == ['add-real']:
        print(json.dumps(add_real()))
    elif a[:1] == ['controls']:
        print(json.dumps(add_controls()))
    elif a[:1] == ['sheets'] and len(a) >= 3:
        print(json.dumps(sheets(a[1], a[2], opt('--reads', 3), opt('--per-sheet', 2), vstart=opt('--vstart', 0), variants=([int(x) for x in a[a.index('--variants') + 1].split(',')] if '--variants' in a else None), only_set=(a[a.index('--set') + 1] if '--set' in a else None))))
    elif a[:1] == ['score'] and len(a) >= 2:
        print(json.dumps(score(a[1]), indent=1))
    else:
        print(__doc__)
