"""Remove 'Web search found no ...' sentences from the summaries (the owner, 2026-11-07), keeping the length floors by adding cited facts the results DO show.

    python3 python/lean/negatives.py status
    python3 python/lean/negatives.py remove-safe          # employers whose summaries stay at or above every floor once the negatives are out: remove them now
    python3 python/lean/negatives.py claim WORKER [--n 8]  # a sheet of employers that fall below a floor without them (prints JSON; NO MORE WORK)
    python3 python/lean/negatives.py file SHEET OUT        # lines {"key","impact":[{"text","support"}],"org":[...],"qol":[...]}: the sentences ADD to the kept ones
    python3 python/lean/negatives.py release SHEET

The shape of a negative sentence is python/lean/negative_assertions.json (shared with `npm run green`). Every removed sentence is kept in lean.sqlite
`removed_negatives` (key, field, sentence, at), so nothing is lost. An added sentence must cite a stored source of the employer ([n]), name the source
in words, carry a `support` phrase (20+ characters copied exactly from that source's title or excerpt), contain no quotation marks and no negative
shape; the summary has to reach its floor (impact 100 words, org 50, staff 25) with the added sentences.
"""
if __name__ == '__main__':
    import sys as _s
    from pathlib import Path as _P
    _s.path.insert(0, str(_P(__file__).resolve().parent))
    import daemon_fast as _df
    _df.run('negatives', 8, 'still open')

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

NEG = re.compile(json.loads((HERE / 'negative_assertions.json').read_text())['pattern'], re.I)
FIELDS = {'org': ('ai_summary', 'org_summary'), 'impact': ('ai_impact_summary', 'impact_summary'), 'qol': ('employee_qol_summary', 'qol_summary')}
TTL = 30 * 60
DDL = """
CREATE TABLE IF NOT EXISTS removed_negatives (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, field TEXT, sentence TEXT, at REAL, sheet TEXT);
CREATE TABLE IF NOT EXISTS negatives_claims (key TEXT PRIMARY KEY, worker TEXT, sheet TEXT, at REAL);
CREATE TABLE IF NOT EXISTS negatives_done (key TEXT PRIMARY KEY, at REAL, how TEXT);
"""


def conn():
    db = L.connect()
    L.ensure(db, DDL)
    return db


import reference_rules as RR      # 2026-11-10: any reference to our own search/results/excerpt/sheet (reference_rules.json)


def is_negative(sentence):
    if RR.is_placeholder(sentence):      # the owner's one allowed sentence (2026-11-14): 'Not enough evidence was available during N searches.'
        return False
    return bool(NEG.search(sentence[:140]) or RR.meta_hits(sentence))


def split(text):
    return L.split_sentences(text or '')


def plan():
    """{key: {field: (kept_sentences, removed_sentences, text_words_after)}} for the scored employers with a negative sentence."""
    G = L.visible_grades()
    # Also the PUBLISHED lean answers that are not graded yet and not hidden (the owner, 2026-11-14: write the missing summaries of the 36 published employers whose served cache lacks one): they are not in
    # the graded set, so they were never planned, and a summary left empty cannot be graded. Employers whose latest rubric grade hides them are left out.
    ungraded = set()
    try:
        import sqlite3 as _s
        ldb = _s.connect(str(L.DB), timeout=60)
        pub = {k for (k,) in ldb.execute("SELECT key FROM answers WHERE status = 'published' AND COALESCE(hide, 0) <> 1")}
        ldb.close()
        import rubric_db as _R
        rdb = _R.connect()
        hidden = {k for (k,) in rdb.execute('SELECT key FROM grades g WHERE hide = 1 AND graded_at = (SELECT MAX(graded_at) FROM grades g2 WHERE g2.key = g.key)')}
        rdb.close()
        ungraded = pub - hidden
    except Exception:
        ungraded = set()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    out = {}
    for key, a, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache'):
        if key not in G and key not in ungraded:
            continue
        info = {}
        for field, text in (('org', a), ('impact', i), ('qol', q)):
            if RR.is_placeholder(text):      # nothing more can be written: the evidence was not there
                continue
            sents = split(text)
            kept = [x for x in sents if not is_negative(x)]
            removed = [x for x in sents if is_negative(x)]
            w = L.words(' '.join(kept))
            if removed or w < floor_of(field):      # also a summary that is simply under its floor (after the cleanup pass trimmed it)
                info[field] = (kept, removed, w)
        if info:
            out[key] = info
    sdb.close()
    return out


def floor_of(field):
    return L.FLOORS[FIELDS[field][1]]


def apply(db, sdb, key, new_texts, removed, sheet, how):
    """new_texts: {field: text}; removed: {field: [sentences]}. Updates the served summaries and the lean answer; backs the removed sentences up."""
    import vet as _VET      # admission vetting (the owner, 2026-11-16): the proposed summaries are audited against every per-employer go green check before they are written
    _vp = _VET.admit(key, new_texts, 'negatives', sdb) if new_texts else []
    if _vp:
        print(f'{key}: VETTED, rejected: ' + ' | '.join(_vp[:4]))
        return
    sets = ', '.join(f'{FIELDS[f][0]} = ?' for f in new_texts)
    with sdb:
        if new_texts:      # a line that changes nothing must not crash the filing (empty SET clause)
            sdb.execute(f'UPDATE scraped_employer_cache SET {sets}, updated_at_ms = ? WHERE employer_key = ?', [*new_texts.values(), int(time.time() * 1000), key])
    with db:
        for f, t in new_texts.items():
            db.execute(f'UPDATE answers SET {FIELDS[f][1]} = ? WHERE key = ?', (t, key))
        for f, sents in removed.items():
            for s in sents:
                db.execute('INSERT INTO removed_negatives (key, field, sentence, at, sheet) VALUES (?,?,?,?,?)', (key, f, s, time.time(), sheet))
        db.execute('INSERT OR REPLACE INTO negatives_done (key, at, how) VALUES (?,?,?)', (key, time.time(), how))
        db.execute('DELETE FROM negatives_claims WHERE key = ?', (key,))


def remove_safe():
    db = conn()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    p = plan()
    n = 0
    for key, info in p.items():
        if any(w < floor_of(f) for f, (_k, _r, w) in info.items()):
            continue
        apply(db, sdb, key, {f: ' '.join(k) for f, (k, _r, _w) in info.items()}, {f: r for f, (_k, r, _w) in info.items()}, 'remove-safe', 'removed')
        n += 1
    sdb.close()
    return n, len(p)


apply_ = apply     # remove_exempt() has a parameter called apply


def remove_exempt(apply=False):
    """The locked exempt employers (floorex.py; the owner, 2026-11-08): the ones with a summary that is ONLY "found no ..." sentences have no honest content and
    are UNSCORED (the owner chose "Unscore them": lean_db.withdraw archives the answer in answers_uncited, takes the cache row and the rubric grade off the
    site, and the queue is told never to claim them again); for the others the negative sentences are removed (their floors are exempt)."""
    lock = set(json.loads((L.HERE / 'floor_exemptions.lock.json').read_text())['keys'])
    p = plan()
    unscore, trim = [], []
    for k in sorted(lock):
        info = p.get(k)
        if not info:
            continue
        if any(w == 0 for (_k, _r, w) in info.values()):      # a field with nothing left (negatives removed, or emptied earlier): no honest content
            unscore.append(k)
        elif any(r for (_k, r, _w) in info.values()):
            trim.append(k)
    print(f'{len(unscore)} employers to unscore, {len(trim)} to trim, of {len(lock)} locked')
    if not apply:
        return unscore, trim
    db = conn()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    for k in trim:
        info = p[k]
        fields = {f: v for f, v in info.items() if v[1]}
        apply_(db, sdb, k, {f: ' '.join(v[0]) for f, v in fields.items()}, {f: v[1] for f, v in fields.items()}, 'remove-exempt', 'removed')
    sdb.close()
    L.withdraw(set(unscore))
    ldb = L.connect()
    with ldb:
        for k in unscore:
            ldb.execute("INSERT OR REPLACE INTO claims (key, worker, sheet, at, attempts, state) VALUES (?,?,?,?,?,?)", (k, 'unscored', 'unscored', time.time(), 9, 'nosearch'))
    return unscore, trim


def open_keys(p, busy):
    """The employers a claim can serve right now: under a floor without their negative sentences and not leased. claim() and claimable_count() both use this, so the backlog counter and the claim can never disagree."""
    import writer_prompts as WP
    c = conn()
    out = WP.served_out(c, 'negatives_claims')
    c.commit()
    return [k for k, info in p.items() if k not in busy and any(w < floor_of(f) for f, (_k, _r, w) in info.items()) and out.get(k) != _sig(info, k)]


def _sig(info, key=''):
    base = ' '.join(f'{f}:{w}' for f, (_k, _r, w) in sorted(info.items()))
    return f'{base} src:{_nsrc(key)}' if key else base


def _nsrc(key):
    """How many sources the employer has. 2026-12-05 (flaw): the retry signature held only the summaries' word counts, so an employer served out stayed excluded after the extra searches had added new sources (go green flagged unused sources while a claim said NO MORE WORK)."""
    import json as _j
    import sqlite3 as _s
    import lean_db as _L
    try:
        c = _s.connect(f'file:{_L.SERVER_DB}?mode=ro', uri=True, timeout=30)
        try:
            r = c.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone()
        finally:
            c.close()
        return len(_j.loads(r[0])) if r and r[0] else 0
    except Exception:
        return 0


def claimable_count():
    """How many employers `claim` would serve now (the daemon's pending_jobs counts this, never more than go green reports): leases of earlier sheets (30 minutes, kept when a worker found nothing to file) are not claimable."""
    db = conn()
    busy = {k for (k,) in db.execute('SELECT key FROM negatives_claims WHERE at > ?', (time.time() - TTL,))}
    return len(open_keys(plan(), busy))


def claim(worker, n=8):
    db = conn()
    db.isolation_level = None
    p = plan()
    now = time.time()
    L.begin_claim(db)
    done = set()   # history does not matter: an employer is claimable whenever a summary is under its floor (the cleanup passes can trim a rewritten summary below it again)
    busy = {k for (k,) in db.execute('SELECT key FROM negatives_claims WHERE at > ?', (now - TTL,))}
    keys = open_keys(p, busy)[:n]
    if not keys:
        db.execute('COMMIT')
        return None
    sid = 'neg-' + time.strftime('%Y%m%d-%H%M%S') + '-' + L.R.sha(worker, str(now))[:6]
    for k in keys:
        __import__('writer_prompts').lease(db, 'negatives_claims', k, worker, sid, _sig(p[k], k))
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    blocks = []
    for k in keys:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (k,)).fetchone() or [k])[0]
        src, _ = F.live_sources_of(sdb, k)
        _dead, _bad = dead_set(sdb), __import__('cleanup').bad_item_nums(k)      # once per employer, not once per source (2026-11-15: the claim held the daemon lock for minutes)
        src = [a for a in src if a.get('url') not in _dead and int(a['n']) not in _bad]      # a dead link (or a source thrown out for THIS employer) is never offered: a sentence citing it would be flagged and removed again (a loop)
        cur = F.summaries(sdb, k)
        lines = [f'## {k}', f'NAME: {name}']
        for f in ('impact', 'org', 'qol'):
            sents = split(cur[f])
            kept = [x for x in sents if not is_negative(x)]
            w = L.words(' '.join(kept))
            need = max(0, floor_of(f) - w)
            lines.append(f'{f.upper()} SUMMARY KEPT ({w} words; floor {floor_of(f)}; ' + (f'ADD about {need + 8} more words of cited facts' if need else 'no addition needed') + '): ' + ' '.join(kept))
        lines.append('STORED SOURCES (n, domain, title, excerpt):')
        cited = {int(x) for f in ('impact', 'org', 'qol') for g in L.CITATION.findall(cur[f]) for x in re.findall(r'\d+', g)}
        shown = sorted(src, key=lambda a: (int(a.get('n', 0)) in cited, int(a.get('n', 0))))[:30]      # sources the summaries do not cite yet come first: they hold the facts still to add
        for a in sorted(shown, key=lambda a: int(a.get('n', 0))):
            lines.append(f'  [{a.get("n")}] {a.get("domain", "")} | {a.get("title", "")} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:320]}' + __import__('writer_prompts').rating_note(k, a.get('n')))
        _dh = __import__('dropped_hint').hint_block(k)      # 2026-12-04: what was dropped for a fault is never written again
        if _dh:
            lines.append(_dh)
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    L.WORK.mkdir(parents=True, exist_ok=True)
    path.write_text(__import__('writer_prompts').block() + '\n'.join(blocks))      # 2026-12-04: the compact rule block every writer sheet starts with (writer_prompts.py; go green step 4 asserts every accepted rule is covered)
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(keys)}


def dead_set(sdb):
    """The cited links that are dead or thrown out: the same set cleanup and whatitdoes use (cleanup.dead_urls: broken and changed links plus invalid_sources). It is cached there and renewed by
    the daemon's refresher off the claim path. Until 2026-11-16 this ran its own broken-only scan of summary_link_checks (about 490,000 rows, no index on outcome: 1.6 s) inside every claim once a minute,
    which made `negatives claim` answers slip past the pool-speed check's 3 s limit. Writers already drop the thrown-out sources through live_sources_of, so the set does not widen what they see."""
    return set(__import__('cleanup').dead_urls(sdb))


def sentence_problems(s, support, byn):
    out = []
    text = str(s or '').strip()
    nums = {int(x) for g in L.CITATION.findall(text) for x in re.findall(r'\d+', g)}
    if not nums or not nums <= set(byn):
        out.append('cite the [n] of a stored source (only those on the sheet)')
    if is_negative(text):
        out.append('it says what the results did not hold: write only what is present')
    if '"' in text or '“' in text:
        out.append('no quotation marks')
    if nums and nums <= set(byn):
        sup = re.sub(r'\s+', ' ', str(support or '')).strip().lower()
        if len(sup) < 20 or not any(sup in re.sub(r'\s+', ' ', ' '.join(str(byn[n].get(x) or '') for x in ('title', 'excerpt', 'passage'))).lower() for n in nums):
            out.append('support: copy 20+ characters exactly from the cited source title or excerpt')
    if L.unattributed_sentences(text, None, ''):
        out.append('name the source in words ("The company\'s own website [2] says ...")')
    import rule_book as _RB, definitive_rules as _DR, reference_rules as _RR      # 2026-11-13: the writers' own sentences obey the same rules as the cleanup's (the floors pool had been adding rule-breaking rating sentences)
    _rb = _RB.hits(text)
    if _rb:
        out.append('breaks a rule of the rule book (' + ', '.join(_rb[:3]) + '): write only what the named source states; no rating without 20+ reviews, no sub-ratings, no slogans, no unsupported figure or inference')
    if _DR.definitive_hits(text):
        out.append('states a conclusion about conduct or character as fact: say who says it (a named source, a review, a court, the employer itself)')
    if _RR.meta_hits(text):
        out.append('refers to the search results themselves: write only what is present, citing the source by name')
    return out


def file_sheet(sheet, path):
    db = conn()
    keys = {k for (k,) in db.execute('SELECT key FROM negatives_claims WHERE sheet = ?', (sheet,))}
    if not keys:
        raise SystemExit(f'no such sheet {sheet}')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}', uri=True, timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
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
        cur = F.summaries(sdb, key)
        src, _ = F.live_sources_of(sdb, key)
        bad_n = __import__('cleanup').bad_item_nums(key)
        byn = {int(a['n']): a for a in src if a.get('url') not in dead_set(sdb) and int(a['n']) not in bad_n}      # citing a dead link, or a source thrown out for this employer, is rejected
        probs, new_texts, removed = [], {}, {}
        for f in ('impact', 'org', 'qol'):
            sents = split(cur[f])
            kept = [x for x in sents if not is_negative(x)]
            gone = [x for x in sents if is_negative(x)]
            add = v.get(f) or []
            added = []
            for item in add:
                sp = sentence_problems(item.get('text') if isinstance(item, dict) else item, item.get('support') if isinstance(item, dict) else '', byn)
                if sp:
                    probs.append(f'{f}: "{str(item.get("text") if isinstance(item, dict) else item)[:60]}": ' + '; '.join(sp))
                else:
                    added.append(item['text'].strip())
            text = ' '.join(kept + added)
            if gone or added:
                if L.words(text) < floor_of(f):
                    probs.append(f'{f}: {L.words(text)} words with your additions, the floor is {floor_of(f)}: add more cited facts the results show')
                new_texts[f] = text
                removed[f] = gone
        if probs:
            bad.append((key, probs))
            continue
        if not new_texts and not any(removed.values()):
            continue      # nothing to change: leave the employer open (and claimed until the claim expires)
        apply(db, sdb, key, new_texts, removed, sheet, 'rewritten')
        stored += 1
    sdb.close()
    missing = [k for k in keys if db.execute('SELECT 1 FROM negatives_claims WHERE key = ?', (k,)).fetchone()]
    return {'stored': stored, 'bad': bad, 'missing': missing}



def release(sheet):
    """Frees a sheet's claim. The daemon's `negatives release` op calls this (the pool-speed check claims and releases a probe sheet)."""
    db = conn()
    with db:
        db.execute('UPDATE negatives_claims SET at = 0 WHERE sheet = ?', (sheet,))      # 2026-12-05: the lease is released, the row stays so the try count survives (deleting it served the same employers again at once)


def daemon_up():
    import dbclient
    return dbclient.SOCK.exists()


def via_daemon(op, *args):
    """Ask the central database daemon (dbd.py) to do it; if it is down, do it here."""
    import dbclient
    try:
        return dbclient.call('negatives', op, *args)
    except dbclient.Unavailable:
        return (claim if op == 'claim' else file_sheet)(*args)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['status']:
        p = plan()
        db = conn()
        done = {k for (k,) in db.execute('SELECT key FROM negatives_done')}
        low = [k for k, info in p.items() if any(w < floor_of(f) for f, (_k, _r, w) in info.items())]
        print(json.dumps({'employersWithNegatives': len(p), 'safeToRemoveNow': len(p) - len(low), 'needRewriteToKeepFloors': len(low), 'sentences': sum(len(r) for info in p.values() for (_k, r, _w) in info.values()), 'doneEmployers': len(done)}))
    elif a[:1] == ['remove-exempt']:
        remove_exempt('--apply' in a)
    elif a[:1] == ['remove-safe']:
        n, total = remove_safe()
        print(f'removed the negative sentences of {n} of {total} employers (the rest need a rewrite to keep their floors)')
    elif a[:1] == ['claim']:
        r = via_daemon('claim', a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8) if daemon_up() else claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = via_daemon('file', a[1], a[2]) if daemon_up() else file_sheet(a[1], a[2])
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still open {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    elif a[:1] == ['release-stale']:      # one-shot, by hand (the owner, 2026-11-21: invalidate any leases that get stuck): frees every lease older than MINUTES (default 5; 0 = all)
        import time as _time
        _db = conn()
        _cut = _time.time() - (float(a[1]) if len(a) > 1 else 5.0) * 60
        with _db:
            _n = _db.execute('DELETE FROM negatives_claims WHERE at <= ?', (_cut,)).rowcount
        print(json.dumps({'released': _n, 'leasesLeft': _db.execute('SELECT COUNT(*) FROM negatives_claims').fetchone()[0]}))
    elif a[:1] == ['release']:
        import dbclient
        try:
            if daemon_up():
                dbclient.call('negatives', 'release', a[1])
            else:
                release(a[1])
        except dbclient.Unavailable:
            release(a[1])
        print('released')
    else:
        print(__doc__)
