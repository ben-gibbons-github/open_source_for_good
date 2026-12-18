"""Every published employer's impact summary begins with a sentence saying what it does (the owner, 2026-11-07), built on a citable fact.

    python3 python/lean/whatitdoes.py status                 # how many published employers lack the opening sentence
    python3 python/lean/whatitdoes.py claim WORKER [--n 15]  # a sheet of employers that lack it (prints JSON; NO MORE WORK)
    python3 python/lean/whatitdoes.py file SHEET OUT         # store valid lines {"key", "sentence", "support"}: the sentence goes first in the impact summary
    python3 python/lean/whatitdoes.py release SHEET

The test (what_it_does.json) is shared with `npm run green`. A sentence is filed only when: it carries a [n] of a stored source of that employer,
a support phrase (20+ characters, copied exactly) occurs in that source's stored text, it passes the test, and it names no person (a capitalised
two-word name that is not the employer or a place is not checked; reviewers are told). The impact grade does not change.
"""
if __name__ == '__main__':
    import sys as _s
    from pathlib import Path as _P
    _s.path.insert(0, str(_P(__file__).resolve().parent))
    import daemon_fast as _df
    _df.run('whatitdoes', 15, 'still without')

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402
import factcheck as F  # noqa: E402

SPEC = json.loads((HERE / 'what_it_does.json').read_text())
SKIP = re.compile(SPEC['skipStart'], re.I)
NOT_OPEN = re.compile(SPEC['notOpen'], re.I) if SPEC.get('notOpen') else None
DOES = re.compile(SPEC['isA'] + '|\\b(?:' + SPEC['verbs'] + ')\\b', re.I)
UNHELPFUL = json.loads((HERE / 'unhelpful_sentences.json').read_text())
UNHELPFUL_RE = re.compile(UNHELPFUL['pattern'], re.I)
TTL = 30 * 60
DDL = """
CREATE TABLE IF NOT EXISTS whatitdoes_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL);
CREATE TABLE IF NOT EXISTS whatitdoes_log (key TEXT PRIMARY KEY, at REAL, sentence TEXT, support TEXT, sheet TEXT);
CREATE TABLE IF NOT EXISTS whatitdoes_attempts (key TEXT PRIMARY KEY, n INTEGER, last_at REAL);
"""


def first_sentence(text):
    parts = L.split_sentences(text or '')
    return parts[0] if parts else ''


_GREEN_ABBREV = re.compile(r"(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Bros|Mfg|Intl|Assn|Assoc|Natl|Hldgs|Pty|Pte|Bhd|Sdn|Mr|Mrs|Ms|Dr|Jr|Sr|No|vs|v|Calif|Mass|Penn|Ft|Mt|Ave|Blvd|Dept|Gov|Univ|approx|LLC|Constr|Mgmt|Bldg|Svcs|Hosp|Med|Ctr|Hldg|Dev|Mktg|Tech|Sys|Cty|Bancorp|Fin|Ind|Mfrs|Prods|Elec|Eng|Ent|Grp|Prop|Pkwy|Hwy|Rd|Blvd)|\b[A-Z](?:\.[A-Z])*|e\.g|i\.e)\.$|\w!$")


def green_first_sentence(text):
    """The first sentence the way go green's check splits it (server/green/green.check.ts: a split at '. ' before a capital, rejoined after an abbreviation): the writers must see the failures the check sees (2026-11-15: 11 employers failed there and passed here, so no writer ever claimed them)."""
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z"“(])', (text or '').strip())
    out = []
    for part in parts:
        if out and _GREEN_ABBREV.search(out[-1]):
            out[-1] += ' ' + part
        else:
            out.append(part)
    return out[0] if out else ''


_OPEN = {'t': 0.0, 'v': {}, 'tried': set()}


def flagged_opening(key, text):
    """True when a Haiku read this employer's CURRENT opening sentence and found it does not say what the employer does (python/lean/opensweep.py, the owner, 2026-11-26). A verdict belongs to the exact sentence it judged."""
    if not key:
        return False
    if time.time() - _OPEN['t'] > 20:
        try:
            import opensweep as OS
            _OPEN['v'] = OS.verdicts()
            _OPEN['tried'] = OS.tried_keys()
        except Exception:
            _OPEN['v'] = {}
            _OPEN['tried'] = set()
        _OPEN['t'] = time.time()
    v = _OPEN['v'].get(key)
    return bool(v) and v[1] == 0 and v[0] == green_first_sentence(text) and key not in _OPEN['tried']      # tried twice: excused (opensweep.tried_keys)


def opens_with_what_it_does(text, key=None):
    if flagged_opening(key, text):
        return False
    f = first_sentence(text)
    g = green_first_sentence(text)
    if NOT_OPEN and (NOT_OPEN.search(f) or NOT_OPEN.search(green_first_sentence(text))):
        return False
    return bool(f) and bool(L.CITATION.search(f)) and not SKIP.match(f) and bool(DOES.search(f)) and bool(g) and bool(L.CITATION.search(g)) and not SKIP.match(g) and bool(DOES.search(g))


def conn():
    db = L.connect()
    L.ensure(db, DDL)
    return db


def failing(limit=None):
    G = L.visible_grades()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    out = []
    for key, text in sdb.execute('SELECT employer_key, ai_impact_summary FROM scraped_employer_cache'):
        if key in G and not opens_with_what_it_does(text, key):
            out.append(key)
    sdb.close()
    return out


_FAIL = {'t': 0.0, 'keys': []}


def failing_cached(max_age=20):
    """failing() is a scan of every summary (about 5 s under load): 24 writer lanes claiming at once held the daemon's lock for minutes (go green step 1 'the daemon is always fast', 2026-11-26). One scan serves every claim of the next
    20 seconds; an employer a writer has just filed is dropped from it at once (file_sheet)."""
    if time.time() - _FAIL['t'] > max_age:
        _FAIL['keys'] = failing()
        _FAIL['t'] = time.time()
    return list(_FAIL['keys'])


def claimable_count():
    """How many employers `claim` would serve now (the daemon's pending_jobs counts this, never more than go green reports; 2026-12-11: it listed 3 employers a claim refused for days,
    the ones served MAX_SHEETS times with nothing filed, and a pool was launched for nothing each time)."""
    db = conn()
    now = time.time()
    busy = {k for (k,) in db.execute('SELECT key FROM whatitdoes_claims WHERE at > ?', (now - TTL,))}
    out = __import__('writer_prompts').served_out(db, 'whatitdoes_claims')
    return len([k for k in failing_cached() if k not in busy and k not in out])


def claim(worker, n=15):
    db = conn()
    db.isolation_level = None
    now = time.time()
    todo = failing_cached()
    L.begin_claim(db)
    busy = {k for (k,) in db.execute('SELECT key FROM whatitdoes_claims WHERE at > ?', (now - TTL,))}
    _out = __import__('writer_prompts').served_out(db, 'whatitdoes_claims')      # served 3 times today with nothing filed: it waits for more searches
    keys = [k for k in todo if k not in busy and k not in _out][:n]
    if not keys:
        db.execute('COMMIT')
        return None
    sid = 'what-' + time.strftime('%Y%m%d-%H%M%S') + '-' + L.R.sha(worker, str(now))[:6]
    for k in keys:
        __import__('writer_prompts').lease(db, 'whatitdoes_claims', k, worker, sid, 'open')
        db.execute('INSERT INTO whatitdoes_attempts (key, n, last_at) VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET n = n + 1, last_at = ?', (k, now, now))      # every claim is an attempt, stored or not (2026-11-26: opensweep.tried_keys)
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    blocks = []
    for k in keys:
        s = F.summaries(sdb, k) or {'impact': ''}
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or [k])[0] or k
        src, _ = F.live_sources_of(sdb, k)
        lines = [f'## {k}', f'NAME: {name}', f'IMPACT SUMMARY NOW BEGINS: {first_sentence(s["impact"])}']
        try:      # the opening sweep's own objection to the current opening (python/lean/opensweep.py): the writer must remove exactly that problem
            import opensweep as _OS
            _v = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=30).execute('SELECT note FROM opensweep_found WHERE key = ? AND does = 0', (k,)).fetchone()
            if _v and _v[0]:
                lines.append(f"READER'S OBJECTION TO THE CURRENT OPENING: {_v[0][:240]}")
        except Exception:
            pass
        lines.append('STORED SOURCES (n, domain, title, url, excerpt):')
        dead = dead_set(sdb)
        bad_n = __import__('cleanup').bad_item_nums(k)
        src = [a for a in src if a.get('url') not in dead and int(a['n']) not in bad_n]      # a dead link (or a source thrown out for THIS employer) is never offered: an opener citing it would be flagged again
        ranked = sorted(src, key=lambda a: (0 if re.sub(r'\W', '', name.lower())[:8] in re.sub(r'\W', '', (a.get('domain') or '').lower()) else 1, int(a.get('n', 0))))
        for a in ranked[:14]:
            lines.append(f'  [{a.get("n")}] {a.get("domain", "")} | {a.get("title", "")} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:420]}' + __import__('writer_prompts').rating_note(k, a.get('n')))
        _dh = __import__('dropped_hint').hint_block(k)      # 2026-12-04: what was dropped for a fault is never written again
        if _dh:
            lines.append(_dh)
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    L.WORK.mkdir(parents=True, exist_ok=True)
    path.write_text(__import__('writer_prompts').block() + '\n'.join(blocks))      # 2026-12-04: the compact rule block every writer sheet starts with (writer_prompts.py; go green step 4 asserts every accepted rule is covered)
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(keys)}


def source_text(src):
    return ' '.join(str(src.get(f) or '') for f in ('title', 'excerpt', 'passage', 'domain'))


def norm(t):
    return re.sub(r'\s+', ' ', t).strip().lower()


_DEAD = {'at': 0.0, 'urls': set()}


def dead_set(sdb):
    """cleanup.dead_urls (about 165,000 rows) cached for a minute: a claim asked for it once PER EMPLOYER (15 times a sheet) and held the daemon's lock for 26 s (2026-11-15)."""
    import cleanup
    if time.time() - _DEAD['at'] > 60:
        _DEAD['urls'] = set(cleanup.dead_urls(sdb))
        _DEAD['at'] = time.time()
    return _DEAD['urls']


def problems(sentence, support, srcs, name, dead=frozenset()):
    out = []
    nums = {int(x) for g in L.CITATION.findall(sentence or '') for x in re.findall(r'\d+', g)}
    byn = {int(a['n']): a for a in srcs}
    if not nums or not nums <= set(byn):
        out.append('cite the [n] of a stored source of this employer (and only those)')
    elif any(byn[n].get('url') in dead for n in nums):
        out.append('a cited link is dead: cite a live source')
    w = len(L.CITATION.sub('', sentence or '').split())
    if w < 7 or w > 45:
        out.append(f'{w} words: write one sentence of 7 to 45 words')
    if not opens_with_what_it_does(sentence):
        out.append('the sentence must say what the employer does (is a ..., provides ..., operates ..., makes ...), cite a source and not be a "Web search found no" line')
    if UNHELPFUL_RE.search(sentence) and len(L.CITATION.sub('', sentence).split()) <= UNHELPFUL['maxWords']:
        out.append('too bare ("X is an organization"): say what the employer actually does')
    if '"' in sentence or '“' in sentence:
        out.append('no quotation marks: say it in your own words')
    if nums and nums <= set(byn):
        sup = norm(support or '')
        if len(sup) < 20 or not any(sup in norm(source_text(byn[n])) for n in nums):
            out.append('support: copy a phrase of at least 20 characters exactly from the cited source (title or excerpt) that backs the sentence')
    import rule_book as _RB, definitive_rules as _DR, reference_rules as _RR      # 2026-11-13: the writers' own sentences obey the same rules as the cleanup's (the floors pool had been adding rule-breaking rating sentences)
    _rb = _RB.hits(sentence)
    if _rb:
        out.append('breaks a rule of the rule book (' + ', '.join(_rb[:3]) + '): write only what the named source states; no rating without 20+ reviews, no sub-ratings, no slogans, no unsupported figure or inference')
    if _DR.definitive_hits(sentence):
        out.append('states a conclusion about conduct or character as fact: say who says it (a named source, a review, a court, the employer itself)')
    if _RR.meta_hits(sentence):
        out.append('refers to the search results themselves: write only what is present, citing the source by name')
    return out


def file_sheet(sheet, path):
    db = conn()
    keys = {k for (k,) in db.execute('SELECT key FROM whatitdoes_claims WHERE sheet = ?', (sheet,))}
    if not keys:
        raise SystemExit(f'no such sheet {sheet}')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=60)
    stored, bad = 0, []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        key = str(v.get('key', '')).replace('## ', '', 1).strip()
        if key not in keys:
            bad.append((key or '(no key)', ['key is not on this sheet']))
            continue
        srcs, _ = F.live_sources_of(sdb, key)
        bad_n = __import__('cleanup').bad_item_nums(key)
        srcs = [a for a in srcs if int(a['n']) not in bad_n]      # a source thrown out for this employer cannot be cited
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
        sentence = re.sub(r'\s+', ' ', str(v.get('sentence', ''))).strip()
        p = problems(sentence, v.get('support'), srcs, name, dead_set(sdb))
        if p:
            bad.append((key, p))
            continue
        cur = F.summaries(sdb, key)
        if cur is None or opens_with_what_it_does(cur['impact'], key):
            continue
        import vet as _VET      # admission vetting (the owner, 2026-11-16)
        # 2026-11-26 (the opening sweep flags many openings whose summary ALREADY says what the employer does further down): a sentence the summary already holds in other words is not added twice;
        # the writer's better opening takes the place of that restatement (nothing is lost: it said the same thing).
        _parts = L.split_sentences(cur['impact'])
        _same = [o for o in _parts if _VET.near_duplicate(sentence, o)]
        new = f'{sentence} ' + ' '.join(o for o in _parts if o not in _same) if _same else f'{sentence} {cur["impact"]}'
        new = new.strip()
        _u = {'impact': new}
        _vp = _VET.admit(key, _u, 'whatitdoes', sdb)
        if _vp:
            bad.append((key, ['VETTED, rejected: ' + p for p in _vp[:4]]))
            continue
        new = _u['impact']
        with sdb:
            sdb.execute('UPDATE scraped_employer_cache SET ai_impact_summary = ?, updated_at_ms = ? WHERE employer_key = ?', (new, int(time.time() * 1000), key))
        with db:
            db.execute('UPDATE answers SET impact_summary = ? WHERE key = ?', (new, key))
            db.execute('INSERT OR REPLACE INTO whatitdoes_log (key, at, sentence, support, sheet) VALUES (?,?,?,?,?)', (key, time.time(), sentence, v.get('support'), sheet))
            db.execute('DELETE FROM whatitdoes_claims WHERE key = ?', (key,))
        _FAIL['keys'] = [k for k in _FAIL['keys'] if k != key]
        stored += 1
    sdb.close()
    missing = [k for k in keys if db.execute('SELECT 1 FROM whatitdoes_claims WHERE key = ?', (k,)).fetchone()]
    with db:      # 2026-11-26 (the owner: pools get stuck on 5/6, 11/12, 99/100): an employer a writer could not fix (its sentence was refused) is released at once, not held for the 30-minute lease, so the next claim retries it and the attempt count (opensweep.tried_keys) can reach its limit
        db.execute('UPDATE whatitdoes_claims SET at = 0 WHERE sheet = ?', (sheet,))      # 2026-12-05: the lease is released, the row stays so the try count survives (deleting it served the same employers again at once)
    return {'stored': stored, 'bad': bad, 'missing': missing}


def release(sheet):
    db = conn()
    with db:
        db.execute('UPDATE whatitdoes_claims SET at = 0 WHERE sheet = ?', (sheet,))      # 2026-12-05: the lease is released, the row stays so the try count survives (deleting it served the same employers again at once)



def daemon_up():
    import dbclient
    return dbclient.SOCK.exists()


def via_daemon(op, *args):
    """Ask the central database daemon (dbd.py) to do it; if it is down, do it here."""
    import dbclient
    try:
        return dbclient.call('whatitdoes', op, *args)
    except dbclient.Unavailable:
        return (claim if op == 'claim' else file_sheet)(*args)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['status']:
        f = failing()
        print(json.dumps({'publishedWithoutOpeningSentence': len(f), 'sample': f if '--all' in a else f[:5]}))
    elif a[:1] == ['claim']:
        r = via_daemon('claim', a[1], int(a[a.index('--n') + 1]) if '--n' in a else 15) if daemon_up() else claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 15)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = via_daemon('file', a[1], a[2]) if daemon_up() else file_sheet(a[1], a[2])
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still without {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    elif a[:1] == ['release']:
        release(a[1])
        print('released')
    else:
        print(__doc__)
