"""Adding the serious matters the evidence holds to the org health summary (the owner, 2026-11-11), the fix path of the green check "serious matters in the org summary"
(python/lean/evidence_fairness.py). A writer takes a sheet of employers whose evidence holds a serious matter their org summary leaves out, and for each either

  - writes ONE sentence that states the matter, cites the source's number at the END, puts the statement first and the attribution second ("... , according to a court docket [4]."), says an
    allegation or a filed case is an allegation, names no private person, and stays inside every rule of the book and of cleanup.py's checks (they are run on the filed sentence), or
  - EXEMPTS the matter with a reason when it cannot be added without breaking a rule: wrong_entity (about another organisation), not_a_finding (the item is a policy, a directory
    entry or a routine record, not a matter), cannot_state (stating it would break a rule: say which).

    python3 python/lean/serious.py plan                    # the employers to do (from evidence_fairness.py audit), written to python/lean/serious_todo.json
    python3 python/lean/serious.py claim WORKER [--n 6]    # a sheet
    python3 python/lean/serious.py file SHEET OUT WORKER   # lines {"key","n","sentence","support"} or {"key","n","exempt","why"}
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'python' / 'rubric'))
TODO = HERE / 'serious_todo.json'   # not under work/: the daemon's janitor deletes work/ files after an hour (2026-11-13)
REASONS = ('wrong_entity', 'not_a_finding', 'cannot_state')


def _db():
    import lean_db as L
    c = sqlite3.connect(str(L.DB), timeout=120)
    c.execute('CREATE TABLE IF NOT EXISTS serious_claims (key TEXT PRIMARY KEY, worker TEXT, at REAL)')
    if 'sheet' not in {r[1] for r in c.execute('PRAGMA table_info(serious_claims)')}:
        c.execute("ALTER TABLE serious_claims ADD COLUMN sheet TEXT NOT NULL DEFAULT ''")      # writer_prompts.lease records the sheet
    __import__('writer_prompts')._ensure(c, 'serious_claims')      # tries / sig / since: the serve cap below (2026-12-11)
    c.execute('CREATE TABLE IF NOT EXISTS serious_log (key TEXT, n INTEGER, sentence TEXT, old_org TEXT, at REAL)')
    c.execute('CREATE TABLE IF NOT EXISTS serious_exempt (key TEXT, n INTEGER, reason TEXT, at REAL, PRIMARY KEY (key, n))')
    return c


def plan():
    import evidence_fairness as EF
    r = EF.audit()
    TODO.parent.mkdir(exist_ok=True)
    keys = sorted(set(r['omittedKeys']) | set(r.get('unfairKeys') or {}))      # an employer is planned when a matter is left out OR its summaries are one-sided (no serious wording at all)
    TODO.write_text(json.dumps(keys))
    print(f'{len(r["omittedKeys"])} employers leave a serious matter out of their org summary, {len(r.get("unfairKeys") or {})} are one-sided (of {r["employers"]}): {len(keys)} planned')


_NOT_OMITTED_FILE = HERE / 'work' / 'serious_clean.json'      # {at, keys}: the verified-clean employers survive a daemon restart for 30 minutes (optimize go green, 2026-11-21: every restart emptied the set and the next claims re-read the evidence of thousands of employers inside the daemon's lock: an 83 s hold)
_NOT_OMITTED = set()      # keys a claim found with no serious matter left out (the daemon keeps this for its lifetime; `plan` rebuilds the todo)


_REP_CACHE = {}      # (key, hash of its three summaries, size of the exempt set) -> (items, report): a claim re-offers the same few employers until the check clears, and reading ~100 evidence items and scoring them is what a claim costs (go green step 1: every call type within 3 s)


def _report_for(key, name, summaries, ex):
    import evidence as EV
    import evidence_fairness as EF
    ck = (key, hash(summaries), len(ex))
    hit = _REP_CACHE.get(ck)
    if hit and time.time() - hit[2] < 900:
        return hit[0], dict(hit[1])
    items = EV.items(key)
    try:      # 2026-11-26 (the owner: employers stuck in write-and-reject loops): a source the daemon treats as dead for this employer (invalid item, or rated relevant: no) is never offered to a writer: citing one is always rejected ('rests on a cited link that is dead or thrown out'), 21+ rejections an employer a day (J&J, Unilabs, Adecco)
        import cleanup as _CLx
        _bad = _CLx.bad_item_nums(key)
        if _bad:
            items = [it for it in items if int(it.get('n') or 0) not in _bad]
    except Exception:
        pass
    rep = EF.report(key, name, summaries, items, ex)
    if len(_REP_CACHE) > 300:
        _REP_CACHE.clear()
    _REP_CACHE[ck] = (items, rep, time.time())
    return items, dict(rep)


def warm():
    """Fills the report cache for every employer in the plan (the daemon runs it in the background every 8 minutes so a claim never computes a report itself)."""
    import lean_db as L
    import evidence_fairness as EF
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    ex = EF._exempt()
    for key in todo:
        r = s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if r:
            _report_for(key, r[0] or key, (r[1] or '', r[2] or '', r[3] or ''), ex)
    s.close()


def release(sheet):
    """Gives a sheet's employers back (the daemon's speed probe claims one and releases it at once)."""
    c = _db()
    try:
        keys = json.loads((HERE / 'work' / f'{sheet}.keys.json').read_text())
    except Exception:
        keys = []
    for k in keys:
        c.execute('UPDATE serious_claims SET at = 0 WHERE key = ?', (k,))
    c.commit()
    print('released')


_PLAN_SEEN = [0.0]


def claim(worker, n=6):
    import lean_db as L
    import evidence as EV
    import evidence_fairness as EF
    todo = json.loads(TODO.read_text()) if TODO.exists() else []
    # 2026-12-01: a newer plan (the audit's current list) outranks the "nothing omitted" memory: employers rewritten since were remembered as clean and never offered again
    _pm = TODO.stat().st_mtime if TODO.exists() else 0
    if _pm > _PLAN_SEEN[0]:
        _PLAN_SEEN[0] = _pm
        _NOT_OMITTED.clear()
        try:
            if _NOT_OMITTED_FILE.stat().st_mtime < _pm:
                _NOT_OMITTED_FILE.unlink()
        except OSError:
            pass
    c = _db()
    now = time.time()
    busy = {k for (k,) in c.execute('SELECT key FROM serious_claims WHERE at > ?', (now - 8 * 60,))}
    # Employers already filed or exempted, and those a scan found with nothing omitted, are skipped without reading their evidence: a claim used to walk the whole plan from the start
    # (minutes under the daemon's lock once thousands were done; 2026-11-13).
    # An employer is skipped only when a claim has VERIFIED nothing is left out for it (`_NOT_OMITTED`, kept for the daemon's lifetime) or another worker holds it: a filed sentence covers one
    # matter, and an employer with two or three omitted matters must be offered again until the check clears (2026-11-13). Employers already filed are re-checked once, then cached.
    # Employers an outlier reviewer marked "summary" (python/lean/outlier.py; the owner's popup 2026-11-14): the grade is right and the org summary lacks a matter the grader charged. They are offered first,
    # with the evidence numbers the reviewer named, until a sentence is filed for them (serious_log).
    forced = {}
    try:
        rgf = HERE / 'outlier_regrade.json'
        logged = {k: t for k, t in c.execute('SELECT key, MAX(at) FROM serious_log GROUP BY key')}      # re-offered when a reviewer's newer "summary" decision comes after the last sentence filed
        try:      # 2026-12-10: an exemption answers the reviewer's note too; without this a writer that rightly filed only exemptions got the same sheet forever (59 and then 29 agents on 6 employers)
            for k, t in c.execute('SELECT key, MAX(at) FROM serious_exempt GROUP BY key'):
                logged[k] = max(float(t or 0), float(logged.get(k) or 0))
        except sqlite3.OperationalError:
            pass
        for fk, fv in (json.loads(rgf.read_text()) if rgf.exists() else {}).items():
            if fv.get('kind') == 'summary' and float(fv.get('at') or 0) > float(logged.get(fk) or 0):
                forced[fk] = sorted({int(x) for x in re.findall(r'\[(\d+)\]', fv.get('note', ''))})[:10]
    except Exception:
        forced = {}
    todo = list(forced) + [k for k in todo if k not in forced]
    if not _NOT_OMITTED:
        try:
            _nf = json.loads(_NOT_OMITTED_FILE.read_text())
            if now - float(_nf.get('at', 0)) < 1800:
                _NOT_OMITTED.update(_nf.get('keys', []))
        except Exception:
            pass
    _n_before = len(_NOT_OMITTED)
    busy |= (_NOT_OMITTED - set(forced))
    # 2026-12-11 (the owner's goal: do not sit on a handful of employers in step 4 for hours): the same cap the negatives and what-it-does pools have. An employer served MAX_SHEETS
    # sheets in a day with its summaries unchanged (nothing was filed) is not offered again until they change or the day passes: American Red Cross was served the same
    # refused sentence 143 times in one pool run. It is back on the list when a summary of it changes, and the check stays red for it meanwhile (the main session reads why).
    _served = __import__('writer_prompts').served_out(c, 'serious_claims')
    _sigs = {}
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    ex = EF._exempt()
    blocks, keys = [], []
    _to_lease = []
    _t_walk = time.time()
    for key in todo:
        if len(keys) >= n:
            break
        if key in busy:
            continue
        if time.time() - _t_walk > 4:      # 2026-11-30: the claim runs under the daemon's lock and step 1 fails any hold over 6 s (a claim held it 125 s verifying employers with nothing omitted under a saturated machine); the employers walked so far are remembered (_NOT_OMITTED), so the next claim continues from there
            break
        r = s.execute('SELECT name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not r:
            continue
        _sig = __import__('hashlib').sha1('\x00'.join((r[1] or '', r[2] or '', r[3] or '')).encode('utf-8', 'replace')).hexdigest()[:16]
        if key in _served and _served[key] == _sig and key not in forced:
            continue
        items, rep = _report_for(key, r[0] or key, (r[1] or '', r[2] or '', r[3] or ''), ex)
        one_sided = False
        if key in forced:
            have = {int(a.get('n') or 0) for a in items}
            rep['omitted'] = [{'n': n_, 'family': 'named by the outlier reviewer', 'title': ''} for n_ in forced[key] if n_ in have]
            if not rep['omitted']:
                continue
        elif not rep['omitted']:
            if not rep.get('oneSided'):
                _NOT_OMITTED.add(key)
                continue
            # one-sided: the summaries carry no serious wording although the evidence holds serious matters (items exempted as cannot_state, or cited without naming what is alleged): offer them again
            one_sided = True
            rep['omitted'] = [{'n': n_, 'family': f_, 'title': ''} for n_, f_, _i in EF.serious_items(r[0] or key, items) if (key, n_) not in EF._NONMATTER][:6]
            if not rep['omitted']:
                continue
        byn = {int(a.get('n') or 0): a for a in items}
        lines = [f'## {key}', f'EMPLOYER: {r[0] or key}', f'ORG HEALTH SUMMARY NOW: {r[1]}', "ONE-SIDED: the summaries carry no serious wording at all although the evidence holds these matters; file at least one sentence A that names what is alleged, in the source's own words. (n, family, source, title, excerpt):" if one_sided else 'SERIOUS MATTERS THE SUMMARY LEAVES OUT (n, family, source, title, excerpt):']
        for o in rep['omitted'][:10]:
            a = byn.get(o['n'], {})
            lines.append(f"  [{o['n']}] {o['family']} | {a.get('domain') or a.get('url', '')} | {a.get('title', '')} | {re.sub(chr(10), ' ', str(a.get('excerpt') or a.get('passage') or ''))[:900]}")
            try:      # writer bench 2026-12-07: a negative sentence must carry its source's year (negative_articles rule); printing it cut those refusals from 12 of 63 drafts to 0
                import negative_articles as _NA
                _sy = _NA.source_year(a)
                lines.append(f"      SOURCE YEAR of [{o['n']}]: {_sy or 'none'}" + (" (the sentence must contain this year: put it in the attribution unless it is the event's own year)" if _sy else " (no year at all: write \"in an undated source\")"))
            except Exception:
                pass
        keys.append(key)
        _dh = __import__('dropped_hint').hint_block(key)      # 2026-12-04: what was dropped for a fault is never written again
        if _dh:
            lines.append(_dh)
        blocks.append('\n'.join(lines) + '\n')
        _to_lease.append((key, worker, now))
        _sigs[key] = _sig      # leases are written AFTER the loop in one short transaction: an INSERT inside it held the lean database's write lock through every per-employer report (minutes), and every other claim and filing queued behind it (2026-11-19)
    if len(_NOT_OMITTED) != _n_before:
        try:
            _NOT_OMITTED_FILE.write_text(json.dumps({'at': now, 'keys': sorted(_NOT_OMITTED)}))
        except Exception:
            pass
    if _to_lease:
        _sid0 = f'sr{int(now)}-{worker}'
        _old = {k_: (t_, g_, s_) for k_, t_, g_, s_ in c.execute('SELECT key, tries, sig, since FROM serious_claims')}      # the try counts before the leases are rewritten
        c.executemany('INSERT OR REPLACE INTO serious_claims (key, worker, at) VALUES (?,?,?)', _to_lease)
        _upd = []
        for _k, _w, _t in _to_lease:      # the serve cap (2026-12-11): +1 while the summaries' signature is unchanged within a day, else it starts again at 1
            _o = _old.get(_k)
            _tr, _since = (_o[0] + 1, _o[2]) if _o and _o[1] == _sigs.get(_k) and _o[2] > now - 86400 else (1, now)
            _upd.append((_tr, _sigs.get(_k, ''), _since, _sid0, _k))
        c.executemany('UPDATE serious_claims SET tries = ?, sig = ?, since = ?, sheet = ? WHERE key = ?', _upd)
    c.commit()
    if not keys:
        return None
    sid = f'sr{int(now)}-{worker}'
    path = HERE / 'work' / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    (HERE / 'work' / f'{sid}.keys.json').write_text(json.dumps(keys))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(HERE / 'work' / f'{sid}.jsonl'), 'count': len(keys)}


def file_sheet(sheet, path, worker):
    import lean_db as L
    import evidence as EV
    import cleanup as C
    import rule_book as RB
    import cite_tail as CT
    keys = json.loads((HERE / 'work' / f'{sheet}.keys.json').read_text())
    c = _db()
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    db = sqlite3.connect(str(L.DB), timeout=120)
    done, bad = 0, []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            g = json.loads(line)
            key, n = g['key'], int(g['n'])
            assert key in keys, 'key is not on this sheet'
        except Exception as e:
            bad.append(f'unreadable line: {e}')
            continue
        items = EV.items(key)
        byn = {int(a.get('n') or 0): a for a in items}
        if g.get('exempt'):
            if g['exempt'] not in REASONS or len(str(g.get('why', ''))) < 30:
                bad.append(f'{key}: exempt must be one of {REASONS} with a why of 30+ characters')
                continue
            c.execute('INSERT OR REPLACE INTO serious_exempt (key, n, reason, at) VALUES (?,?,?,?)', (key, n, f"{g['exempt']}: {g['why']}"[:600], time.time()))
            c.execute('UPDATE serious_claims SET at = 0 WHERE key = ?', (key,))
            c.commit()
            done += 1
            continue
        sentence = str(g.get('sentence', '')).strip()
        r = sdb.execute('SELECT name, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        probs = C.fix_problems(sentence, str(g.get('support', '')), byn, set(), r[0] if r else '', lawsuit=g.get('lawsuit'))
        cited = {int(x) for grp in L.CITATION.findall(sentence) for x in re.findall(r'\d+', grp)}
        if n not in cited:
            probs.append(f'cite the source number [{n}] of the serious matter you are adding')
        if CT.violates(sentence):
            probs.append('put the citation marker(s) at the very end of the sentence, before the full stop')
        if not sentence.endswith('.') and not re.search(r'\]\.?$', sentence):
            probs.append('end the sentence with a full stop')
        if len(L.split_sentences(sentence)) != 1:
            probs.append('exactly one sentence')
        if probs:
            bad.append(f'{key}: ' + '; '.join(probs))
            continue
        new_org = (r[1] or '').rstrip() + ' ' + sentence
        import vet as _VET      # admission vetting (the owner, 2026-11-16)
        _u = {'org': new_org}
        _vp = _VET.admit(key, _u, 'serious', sdb)
        if _vp and all(('repeats a sentence the summary already holds' in p) or ('tells the same matter' in p) for p in _vp):
            # 2026-12-08: 22 of 46 rejections in 30 minutes were this: the matter is ALREADY in the org summary (cited to another source), so the audit kept offering it and writers kept repeating it.
            # Record that it is told (an exemption with the vet message as its reason) instead of a rejection; the summary is not changed.
            c.execute('INSERT OR REPLACE INTO serious_exempt (key, n, reason, at) VALUES (?,?,?,?)', (key, n, ('cannot_state: already told in the org summary: ' + _vp[0])[:600], time.time()))
            c.execute('UPDATE serious_claims SET at = 0 WHERE key = ?', (key,))
            c.commit()
            done += 1
            continue
        if _vp:
            bad.append(f'{key}: VETTED, rejected: ' + '; '.join(_vp[:4]))
            continue
        new_org = _u['org']
        with sdb:
            sdb.execute('UPDATE scraped_employer_cache SET ai_summary = ?, updated_at_ms = ? WHERE employer_key = ?', (new_org, int(time.time() * 1000), key))
        with db:
            db.execute('UPDATE answers SET org_summary = ? WHERE key = ?', (new_org, key))
        c.execute('INSERT INTO serious_log (key, n, sentence, old_org, at) VALUES (?,?,?,?,?)', (key, n, sentence, r[1], time.time()))
        c.execute('UPDATE serious_claims SET at = 0 WHERE key = ?', (key,))
        c.commit()
        done += 1
    print(f'filed {done} of {len(keys)}' + (f'; REJECTED: ' + ' | '.join(bad) if bad else ''))
    sys.exit(0 if not bad else 3)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['plan']:
        plan()
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 6)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['release']:
        release(a[1])
    elif a[:1] == ['file']:
        file_sheet(a[1], a[2], a[3] if len(a) > 3 else '')
    else:
        print(__doc__)
