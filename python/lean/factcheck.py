"""Part 4 of the 2026-11-06 goal: keep re-reviewing every scored employer's published summaries for factual and citation accuracy.

Haiku workers read an employer's published summaries against its stored sources and may use Claude's built-in web search to verify the findings (the
owner allowed it; the hand-grading ban on WebSearch does not apply here). Every review adds one to the employer's review counter (table
review_counter in lean.sqlite). Employers are claimed by the lowest review count first, and, among equal counts, by how serious the matters written about
them are (deaths, abuse, fraud and convictions first, then lawsuits and fines, then allegations and layoffs): those must be 100% factual.

    python3 python/lean/factcheck.py init                  create/refresh the counter for every scored employer (and each one's seriousness)
    python3 python/lean/factcheck.py claim NAME [--n 5]    a sheet of employers for a reviewer: summaries, sources, what to verify
    python3 python/lean/factcheck.py file SHEET OUT.jsonl  apply a reviewer's verdict lines (verified / corrected), add one to each counter
    python3 python/lean/factcheck.py status                reviews so far, by count; the most serious employers still waiting
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402
import rubric_categories as RC  # noqa: E402

TTL = 40 * 60
SERIOUS = [   # (weight, pattern): what a summary says against an employer; the most serious matters are reviewed first
    (10, r'\b(?:died|deaths?|killed|fatal\w*|fatalit\w+|manslaughter|homicide)\b'),
    (10, r'\b(?:sexual(?:ly)? (?:assault|abuse|harass)\w*|rape|child abuse|abuse[ds]?|trafficking|molest\w*)\b'),
    (8, r'\b(?:convicted|conviction|pleaded guilty|indicted|indictment|fraud|embezzl\w+|bribery|money laundering|criminal)\b'),
    (5, r'\b(?:lawsuits?|sued|class action|settle[ds]?|settlement|litigation|court)\b'),
    (4, r'\b(?:fined|fines?|penalt\w+|violations?|citations?|OSHA|EEOC|sanction\w*|recall\w*|data breach|breach(?:ed)?)\b'),
    (3, r'\b(?:alleg\w+|investigat\w+|complaints?|discriminat\w+|harass\w+|wage theft|layoffs?|strike)\b'),
]
FLOORS = L.FLOORS
FIELD = {'org': ('ai_summary', 'org_summary'), 'impact': ('ai_impact_summary', 'impact_summary'), 'qol': ('employee_qol_summary', 'qol_summary')}

def _migrate(db):
    # Only the columns that are missing are added (the owner, 2026-11-16, the pool-speed check): every conn() used to run four ALTER TABLE statements, and each one takes the database's
    # write lock (waiting up to the 120 s busy timeout while any filing held it), so every claim paid it. Reading the table's columns takes no lock.
    cols = {r[1] for r in db.execute('PRAGMA table_info(review_counter)')}
    for col in ("web_ok INTEGER NOT NULL DEFAULT 0", "reviewed_web INTEGER NOT NULL DEFAULT 0", "redo_done INTEGER NOT NULL DEFAULT 0", "reviewed_sha TEXT NOT NULL DEFAULT ''"):
        if col.split()[0] not in cols:
            db.execute('ALTER TABLE review_counter ADD COLUMN ' + col)


DDL = """
CREATE TABLE IF NOT EXISTS review_counter (key TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0, last_at REAL, last_verdict TEXT, serious INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS linkrot_queue (key TEXT PRIMARY KEY, urls TEXT NOT NULL, at REAL NOT NULL, research INTEGER NOT NULL DEFAULT 1, reviewed_at REAL);
CREATE TABLE IF NOT EXISTS factcheck_claims (key TEXT PRIMARY KEY, reviewer TEXT, sheet TEXT, at REAL);
CREATE TABLE IF NOT EXISTS factcheck_log (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, at REAL, reviewer TEXT, sheet TEXT, verdict TEXT, web TEXT, note TEXT, edits TEXT, rejected TEXT);
"""


def conn():
    db = L.connect()
    L.ensure(db, DDL)
    _migrate(db)
    return db


def seriousness(text: str) -> int:
    return sum(w for w, pat in SERIOUS if re.search(pat, text or '', re.I))


def summaries(sdb, key):
    r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    return None if not r else {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''}


def current_sha(sdb, key):
    """The hash of the employer's three summaries as stored now (the same hash the rubric score carries: rubric_db.summaries_hash)."""
    x = summaries(sdb, key) or {}
    return L.R.summaries_hash(x.get('impact', ''), x.get('qol', ''), x.get('org', ''))


def unverified(limit=None):
    """The visible employers whose CURRENT summaries no fact-check review has covered (the owner, 2026-11-10: \"there can be 0 unverified summaries\"):
    no review at all, or edited after the last review. {key: reason}."""
    db = conn()
    G = L.visible_grades()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    have = {k: (c, sha) for k, c, sha in db.execute('SELECT key, count, reviewed_sha FROM review_counter')}
    out = {}
    for key in G:
        c, sha = have.get(key, (0, ''))
        if not summaries(sdb, key):
            continue
        if c < 1:
            out[key] = 'never reviewed'
        elif sha != current_sha(sdb, key):
            out[key] = 'edited after its last review'
        if limit and len(out) >= limit:
            break
    sdb.close()
    return out


def _refresh_if_due():
    f = HERE / 'factcheck_refresh.txt'
    try:
        if time.time() - float(f.read_text()) < 600:
            return
    except Exception:
        pass
    f.write_text(str(time.time()))      # claimed before the work, so ten workers do not all refresh
    refresh()


def refresh():
    """Makes the claim order put unverified summaries first: a review whose recorded hash no longer matches the summaries has its reviewed_sha cleared."""
    db = conn()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    cleared = 0
    for key, sha in db.execute("SELECT key, reviewed_sha FROM review_counter WHERE count >= 1 AND reviewed_sha != ''").fetchall():
        if sha != current_sha(sdb, key):
            db.execute("UPDATE review_counter SET reviewed_sha = '' WHERE key = ?", (key,))
            cleared += 1
    db.commit()
    sdb.close()
    return cleared


def backfill_reviewed():
    """One-off: a review counts for the summaries as they stood at its last_at (not edited since)."""
    db = conn()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    up = {k: u for k, u in sdb.execute('SELECT employer_key, updated_at_ms FROM scraped_employer_cache')}
    n = 0
    for key, last_at in db.execute('SELECT key, last_at FROM review_counter WHERE count >= 1').fetchall():
        if last_at and up.get(key, 0) / 1000 <= last_at + 5:
            db.execute('UPDATE review_counter SET reviewed_sha = ? WHERE key = ?', (current_sha(sdb, key), key))
            n += 1
    db.commit()
    sdb.close()
    return n


def sources_of(sdb, key):
    r = sdb.execute('SELECT sources_json FROM employer_citations WHERE employer_key = ?', (key,)).fetchone() if _has(sdb, 'employer_citations') else None
    if r and r[0]:
        return json.loads(r[0]), 'citations'
    j = sdb.execute('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    try:
        return (json.loads(j[0]).get('sources', []) if j and j[0] else []), 'scorecard'
    except Exception:
        return [], 'scorecard'


_INVALID_URLS = {'at': 0.0, 'urls': set()}


def _invalid_for(key):
    """(urls, numbers) of the sources thrown out of the evidence: every URL in invalid_sources (broken, changed, a cached page that lacks its snippet, an error page) and the numbers in
    invalid_items for THIS employer. Writers never see or cite them (the owner, 2026-11-13: "invalid sources should be pulled or blocked")."""
    import time as _time
    db = conn()
    try:
        if _time.time() - _INVALID_URLS['at'] > 60:
            _INVALID_URLS['urls'] = {u for (u,) in db.execute('SELECT url FROM invalid_sources')}
            _INVALID_URLS['at'] = _time.time()
        nums = {int(n) for (n,) in db.execute('SELECT n FROM invalid_items WHERE key = ?', (key,))}
        try:      # a source the shared judge rated "relevant: no" (match NO: not about this employer, or a dead link) may not be cited either (the owner, 2026-11-18)
            import judge_rubric as _JRf
            nums |= {int(n) for (n,) in db.execute('SELECT n FROM item_ratings WHERE key = ? AND match = 0 AND rhash = ?', (key, _JRf.hash12()))}
        except Exception:
            pass
    except Exception:
        return _INVALID_URLS['urls'], set()
    finally:
        db.close()
    return _INVALID_URLS['urls'], nums


def live_sources_of(sdb, key):
    """sources_of without the invalid ones: the only source list a WRITER (cleanup, negatives, whatitdoes, morefacts) may offer or accept a citation of. Readers (the fact-check, the lawsuit
    checks) keep sources_of, which they need whole."""
    src, kind = sources_of(sdb, key)
    urls, nums = _invalid_for(key)
    keep = [a for a in src if a.get('url') not in urls and int(a.get('n') or 0) not in nums]
    try:      # a source the identity check flags or found to be another organisation is not offered either: the door refuses a sentence citing it (the 2026-12-16 rejection nag)
        import identity as _ID
        bad = _ID.unusable_numbers(key)
        if bad:
            keep = [a for a in keep if int(a.get('n') or 0) not in bad]
    except Exception:
        pass
    if recently_widened(key):      # a writer may cite a NEW source (added by more searches in the last 12 hours) only after its page was fetched and the check could judge it (the owner's goal, 2026-11-18: a new source was cited before its page was compared, then thrown out: step 3 red). Older unfetched sources stay usable (about 3% of all)
        unfetched = unfetched_urls([a.get('url') for a in keep if a.get('url')])
        keep = [a for a in keep if a.get('url') not in unfetched]
    return keep, kind


def recently_widened(key, hours=12):
    """True when morefacts added searches / sources to this employer in the last `hours` (lean.sqlite morefacts_log)."""
    try:
        db = conn()
        try:
            r = db.execute('SELECT at FROM morefacts_log WHERE key = ?', (key,)).fetchone()
        finally:
            db.close()
        return bool(r and r[0] and time.time() - r[0] < hours * 3600)
    except Exception:
        return False


def unfetched_urls(urls):
    """The urls with no row in the page cache (sourceDatabase.db `pages`): new sources whose page the daemon has not fetched yet. Empty when the cache cannot be read (never hides everything)."""
    urls = list(dict.fromkeys(u for u in urls if u))
    if not urls:
        return set()
    try:
        import sqlite3 as _sq
        p = Path(__file__).resolve().parent / 'sourceDatabase.db'
        c = _sq.connect(f'file:{p}?mode=ro', uri=True, timeout=30)
        found = set()
        try:
            for i in range(0, len(urls), 500):
                chunk = urls[i:i + 500]
                found |= {u for (u,) in c.execute(f'SELECT url FROM pages WHERE url IN ({",".join("?" * len(chunk))})', chunk)}
        finally:
            c.close()
        return set(urls) - found
    except Exception:
        return set()


def _has(sdb, table):
    return sdb.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def init():
    """Every scored employer gets a counter row (count = reviews the lean reviewers already did) and its seriousness score."""
    db = conn()
    G = L.visible_grades()
    done = {k for (k,) in db.execute("SELECT key FROM reviews WHERE verdict IS NOT NULL")}
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    n = 0
    for key in G:
        s = summaries(sdb, key)
        if s is None:
            continue
        sev = seriousness(' '.join(s.values()))
        db.execute('INSERT OR IGNORE INTO review_counter (key, count, serious) VALUES (?,?,?)', (key, 1 if key in done else 0, sev))
        db.execute('UPDATE review_counter SET serious = ? WHERE key = ?', (sev, key))
        n += 1
    db.commit()
    sdb.close()
    print(f'{n} scored employers have a review counter')


OUTSIDE_PER_EMPLOYER = 6


def outside_queries(name, texts):
    """One query per serious sentence (the matter stated against the employer), worded from the sentence itself: employer + the sentence without its markers."""
    out = []
    for t in texts:
        for x in L.split_sentences(t):
            if 'found no ' not in x[:80] and sum(w for w, pat in SERIOUS if re.search(pat, x, re.I)) >= 4:
                body = re.sub(r'\s+', ' ', L.CITATION.sub('', x)).strip()
                q = f'{name} {body}'[:230]
                if q not in out:
                    out.append(q)
    return out[:OUTSIDE_PER_EMPLOYER]


def outside_results(key, name, texts):
    """UNUSED since 2026-11-07 (outside checks use Claude's built-in WebSearch; the owner ruled Parallel out for them). Parallel searches for the employer's stated matters (cached and tied to the employer in the search database); the reviewer's outside check."""
    sf, cache = L._cache()
    lines = []
    for q in outside_queries(name, texts):
        L._pace()
        try:
            got = []
            for _q, rows, cost, cached in sf.search(L.PROVIDER, [q], f'Verify this statement about {name} from independent sources: {q[:160]}', cache, one_request=True, employer=key, how='factcheck'):
                got.extend(rows)
        except Exception as error:
            lines.append(f'  (search for "{q[:80]}" failed: {str(error)[:80]})')
            continue
        lines.append(f'  SEARCHED: {q[:160]}')
        for r in got[:4]:
            lines.append(f'    - {r.get("title") or ""} | {r.get("url") or ""} | {re.sub(chr(10), " ", (r.get("text") or ""))[:420]}')
    return lines


def existing_results(key, texts, per=8):
    """Search results already saved for this employer (no new search is paid for; the owner, 2026-11-07: no new Parallel searches): the ones that
    share the most words with the serious sentences, as extra outside evidence for the reviewer."""
    words = set()
    for t in texts:
        for x in L.split_sentences(t):
            if 'found no ' not in x[:80] and sum(w for w, pat in SERIOUS if re.search(pat, x, re.I)) >= 4:
                words |= {w for w in re.findall(r'[a-z]{5,}', L.CITATION.sub('', x).lower())}
    if not words:
        return []
    try:
        saved = L.saved_searches(key, 60)
    except Exception:
        return []
    seen, scored = set(), []
    for _ck, rows in saved:
        for r in rows or []:
            url = r.get('url') or ''
            if not url or url in seen:
                continue
            seen.add(url)
            blob = ((r.get('title') or '') + ' ' + (r.get('text') or r.get('excerpt') or '')).lower()
            hit = sum(1 for w in words if w in blob)
            if hit >= 2:
                scored.append((hit, r))
    scored.sort(key=lambda x: -x[0])
    return [f'    - {r.get("title") or ""} | {r.get("url") or ""} | {re.sub(chr(10), " ", (r.get("text") or r.get("excerpt") or ""))[:420]}' for _h, r in scored[:per]]


def claim(reviewer, n=5, redo=False, only=None):
    _refresh_if_due()
    db = conn()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    where = 'AND c.serious >= 28 AND c.web_ok = 0 AND c.redo_done = 0 AND c.count > 0' if redo else ''     # redo: a serious employer reviewed without a working web search (the owner, 2026-11-06)
    rows = db.execute(f"""SELECT c.key, c.count, c.serious FROM review_counter c LEFT JOIN factcheck_claims f ON f.key = c.key AND f.at > ?
                         WHERE f.key IS NULL {where} ORDER BY c.serious DESC, c.count ASC, c.key LIMIT ?""" if redo else f"""SELECT c.key, c.count, c.serious FROM review_counter c LEFT JOIN factcheck_claims f ON f.key = c.key AND f.at > ?
                         WHERE f.key IS NULL ORDER BY (c.last_verdict = 'unverifiable') DESC, (c.key IN (SELECT key FROM linkrot_queue)) DESC, c.count ASC, c.serious DESC, c.key LIMIT ?""", (now - TTL, n)).fetchall()
    if only:      # a named employer (the owner asks for a re-score of one): claimed whatever its count
        row = db.execute('SELECT key, count, serious FROM review_counter WHERE key = ?', (only,)).fetchone()
        rows = [row] if row else []
    if not rows:
        db.execute('COMMIT')
        return None
    sid = 'fact-' + time.strftime('%Y%m%d-%H%M%S') + '-' + L.R.sha(reviewer, str(now))[:6]
    for key, count, sev in rows:
        db.execute('INSERT OR REPLACE INTO factcheck_claims (key, reviewer, sheet, at) VALUES (?,?,?,?)', (key, reviewer, sid, now))
    db.execute('COMMIT')       # the claim is made and the write lock released BEFORE any slow work (the outside-check searches took 10-60 s each and kept lean.sqlite locked for everyone)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True)
    out = []
    for key, count, sev in rows:
        s = summaries(sdb, key) or {'org': '', 'impact': '', 'qol': ''}
        src, kind = sources_of(sdb, key)
        cited = sorted({int(x) for t in s.values() for g in L.CITATION.findall(t) for x in re.findall(r'\d+', g)})
        byn = {int(a['n']): a for a in src}
        lines = [f'## {key}', f'REVIEWS SO FAR: {count}   SERIOUSNESS: {sev}' + ('   (verify every matter against an outside source on the web: this one must be 100% factual)' if sev >= 20 else ''),
                 f'IMPACT SUMMARY: {s["impact"]}', f'ORG SUMMARY: {s["org"]}', f'STAFF SUMMARY: {s["qol"]}', 'SOURCES CITED (n, domain, title, url, excerpt):']
        try:
            import linkrot as LR
            dead = LR.dead_urls_of(sdb, key)
        except Exception:
            dead = []
        for dn, du in dead:
            lines.append(f'DEAD CITED LINK: [{dn}] {du} was read and is gone (404/410/unreachable). Do not leave a finding standing on it: cite a live source that says the same, or rewrite the sentence to what a live source backs, or delete the sentence.')
        for num in cited:
            a = byn.get(num)
            if a:
                lines.append(f'  [{num}] {a.get("domain", "")} | {a.get("title", "")} | {a.get("url") or "(no link stored)"} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:520]}')
            else:
                lines.append(f'  [{num}] (no stored source for this number)')
        if redo or sev >= 20:      # every serious employer gets an outside web check, run by the reviewer with Claude's built-in WebSearch tool (the owner, 2026-11-07: not Parallel)
            name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0] or key
            qs = outside_queries(name, [s['org'], s['impact'], s['qol']])
            lines.append('OUTSIDE CHECK TO RUN (use the WebSearch tool, one search for each line; read result snippets only):')
            lines += [f'  SEARCH: {q}' for q in qs] or ['  (no stated matter to search: search the employer name with "lawsuit OR fine OR violation")']
            have = existing_results(key, [s['org'], s['impact'], s['qol']])
            if have:
                lines.append('EXISTING SEARCH RESULTS (already saved for this employer; use them as outside evidence too, in addition to WebSearch; do NOT run new searches through any other API):')
                lines += have
        out.append('\n'.join(lines) + '\n')
    sdb.close()
    path = L.WORK / f'{sid}.md'
    L.WORK.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(out))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(rows)}


def _apply_edits(sdb, db, key, edits, new_sources):
    """The accepted edits as (field -> new text), the rejected ones with reasons."""
    s = summaries(sdb, key)
    rejected, texts = [], dict(s)
    src, kind = sources_of(sdb, key)
    if new_sources:
        top = max([int(a['n']) for a in src] + [0])
        for i, ns in enumerate(new_sources, 1):
            host = re.sub(r'^https?://(?:www\d*\.)?', '', ns.get('url') or '').split('/')[0].lower()
            src.append({'n': top + i, 'domain': host, 'date': '', 'title': ns.get('title') or host, 'url': ns.get('url') or '',
                        'excerpt': (ns.get('excerpt') or '')[:400], 'section': 'Web search (fact-check reviewer)'})
    valid = {int(a['n']) for a in src}
    for e in edits:
        field = str(e.get('field') or '')
        old, new = str(e.get('old') or '').strip(), str(e.get('new') or '').strip()
        if field not in FIELD or not old:
            rejected.append(f'{field or "?"}: an edit needs a field (impact, org, qol) and the exact old sentence')
            continue
        sentences = L.split_sentences(texts[field])
        if old not in sentences:
            rejected.append(f'{field}: the old sentence is not in the summary exactly: "{old[:70]}"')
            continue
        if new:
            nums = {int(x) for g in L.CITATION.findall(new) for x in re.findall(r'\d+', g)}
            if nums and not support_ok(e.get('support'), nums, {int(a['n']): a for a in src}):
                rejected.append(f'{field}: the "support" phrase is not in the text of the source(s) the new sentence cites ([{", ".join(map(str, sorted(nums)))}]); copy a phrase of at least 20 characters from that source, or cite a source that says it: "{new[:60]}"')
                continue
            if not every_sentence_cited(new) or not new_is_ok(new, nums, valid, key, strict=(kind == 'citations')):
                rejected.append(f'{field}: the new sentence needs a [n] of a stored source (or one you list in newSources)' + (', a named source' if kind == 'citations' else '') + f' and no quotation marks: "{new[:70]}"')
                continue
        rebuilt = ' '.join((new if x == old else x) for x in sentences if x != old or new)
        floor = FLOORS[FIELD[field][1]]
        if L.words(rebuilt) < floor:
            rejected.append(f'{field}: the summary would fall under {floor} words; give a longer corrected sentence')
            continue
        texts[field] = rebuilt
    return texts, rejected, src, kind


def _norm(t):
    return re.sub(r'[^a-z0-9]+', ' ', (t or '').lower()).strip()


def support_ok(support, nums, src_by_n):
    """The reviewer's proof that a rewritten sentence matches its citation: a phrase of at least 20 characters, copied from the source it cites, that
    really occurs in that source's stored text (excerpt, passage or title). The citation is faulty if the phrase is not there."""
    phrase = _norm(support)
    if len(phrase) < 20:
        return False
    for n in nums:
        a = src_by_n.get(n)
        if a and phrase in _norm(' '.join(str(a.get(f) or '') for f in ('excerpt', 'passage', 'title', 'text'))):
            return True
    return False


def every_sentence_cited(text):
    """A new text may hold several sentences: each cites a source [n] (no exemption for "found no ..." lines)."""
    return not L.uncited_sentences(text)


def new_is_ok(sentence, nums, valid, key, strict=True):
    # no "found no ..." exemption (the owner, 2026-11-07): a sentence that asserts an absence still needs a citation, and a summary states only what is present
    if not nums or not nums <= valid or '"' in sentence or '“' in sentence:
        return False
    # a lean answer's sentences name their source (leanWorker.md); a medal-era answer's do not, and its corrections follow its own form
    return not strict or not L.unattributed_sentences(sentence, None, '')


def sheet_has_outside(sheet):
    try:
        return 'OUTSIDE CHECK RESULTS' in (L.WORK / f'{sheet}.md').read_text()
    except Exception:
        return False


def file_sheet(sheet, path):
    db = conn()
    keys = {k for (k,) in db.execute('SELECT key FROM factcheck_claims WHERE sheet = ?', (sheet,))}
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    rdb = L.R.connect()
    done = corrected = rescored = 0
    bad = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append('(unparsable line)')
            continue
        key = str(v.get('key', '')).replace('## ', '', 1).strip()
        verdict, note = v.get('verdict'), str(v.get('note') or '').strip()
        if key not in keys:
            bad.append(f'{key}: not on this sheet')
            continue
        if verdict not in ('verified', 'corrected') or len(note) < 40:
            bad.append(f'{key}: verdict must be verified or corrected (never unverifiable: delete or soften what you could not confirm, then file corrected), with a note of at least 40 characters saying what you checked (and searched on the web)')
            continue
        # the owner, 2026-11-06: every review also re-scores the employer (Impact, QoL, Org Health) from its summaries as corrected
        grade_problems = L.R.line_problems(v) + RC.problems(v.get('categories'))
        if isinstance(v.get('impact'), int) and v['impact'] >= 45:
            grade_problems += RC.second_chip_problem(v.get('categories'), 100)
        if grade_problems:
            bad.append(f'{key}: the re-score is not valid: {"; ".join(grade_problems)}')
            continue
        edits = v.get('edits') or []
        if verdict == 'corrected' and not edits:
            bad.append(f'{key}: corrected needs at least one edit')
            continue
        # the outside check: the reviewer says so, or the sheet carried searched results for the employer (redo sheets) and the reviewer did not say otherwise
        web_ok = v.get('webUsed') is True or (v.get('webUsed') is not False and sheet_has_outside(sheet))
        rejected = []
        if edits:
            texts, rejected, src, kind = _apply_edits(sdb, db, key, edits, v.get('newSources') or [])
            if rejected:     # all or nothing: the reviewer fixes the refused edit(s) and files the line again; nothing is applied or counted until it does
                for r in rejected:
                    bad.append(f'{key}: edit not applied, fix it and file again: {r}')
                continue
            if True:
                with sdb:
                    if (v.get('newSources') or []):       # the merged list (old sources plus the reviewer's) becomes the employer's citations, whatever it had before
                        sdb.execute('CREATE TABLE IF NOT EXISTS employer_citations (employer_key TEXT PRIMARY KEY, sources_json TEXT NOT NULL, updated_at_ms INTEGER NOT NULL)')
                        sdb.execute('INSERT OR REPLACE INTO employer_citations (employer_key, sources_json, updated_at_ms) VALUES (?,?,?)', (key, json.dumps(src, ensure_ascii=False), int(time.time() * 1000)))
                import vet as _VET
                if _VET.handled(key, {'org': texts['org'], 'impact': texts['impact'], 'qol': texts['qol']}, 'factcheck', sdb):      # the owner, 2026-11-16: the correction is vetted and STAGED for a rescore; the sources it cites are already stored above
                    _staged_text = True
                else:
                    _staged_text = False
                    with sdb:
                        sets = ', '.join(f'{FIELD[f][0]} = ?' for f in FIELD)
                        sdb.execute(f'UPDATE scraped_employer_cache SET {sets}, updated_at_ms = ? WHERE employer_key = ?',
                                    [texts['org'], texts['impact'], texts['qol'], int(time.time() * 1000), key])
                    with db:
                        db.execute('UPDATE answers SET impact_summary = ?, org_summary = ?, qol_summary = ? WHERE key = ?', (texts['impact'], texts['org'], texts['qol'], key))
                    with rdb:
                        rdb.execute('UPDATE grades SET graded_at = ? WHERE key = ?', (time.time(), key))      # the server re-reads a re-graded employer's row
                corrected += 1
        # The owner, 2026-11-11: a rubric grade may only be made by a grader that has seen ALL the search evidence (python/rubric/evidence.py), and this reviewer's line carries no
        # evidence receipt, so it no longer writes a grade (nor categories). A corrected employer's changed summaries make its old grade stale (summaries hash), and
        # `rubric_db.py stale --regrade` sends it back to the sheet graders, whose sheets carry the evidence.
        rescored += 1
        with db:
            db.execute("UPDATE review_counter SET reviewed_sha = '%s' WHERE key = ?" % (L.R.summaries_hash(texts['impact'], texts['qol'], texts['org']) if (edits and not rejected) else current_sha(sdb, key)), (key,))      # the exact summaries this review covered (the green check 'no unverified summaries')
            db.execute('UPDATE review_counter SET count = count + 1, last_at = ?, last_verdict = ?, serious = ?, web_ok = ?, reviewed_web = reviewed_web + ?, redo_done = redo_done + ? WHERE key = ?',
                       (time.time(), verdict if not rejected else f'{verdict} (edits rejected)', seriousness(' '.join((summaries(sdb, key) or {}).values())), 1 if web_ok else 0, 1 if web_ok else 0, 1 if sheet_has_outside(sheet) else 0, key))
            db.execute('INSERT INTO factcheck_log (key, at, reviewer, sheet, verdict, web, note, edits, rejected) VALUES (?,?,?,?,?,?,?,?,?)',
                       (key, time.time(), L.R.sha(sheet)[:6], sheet, verdict, str(v.get('web') or '')[:600], note[:1500], json.dumps(edits, ensure_ascii=False)[:4000], json.dumps(rejected)))
            db.execute('DELETE FROM factcheck_claims WHERE key = ?', (key,))
        done += 1
        for r in rejected:
            bad.append(f'{key}: edit not applied: {r}')
    sdb.close()
    return {'filed': done, 'corrected': corrected, 'rescored': rescored, 'bad': bad, 'missing': sorted(k for k in keys if db.execute('SELECT 1 FROM factcheck_claims WHERE key = ?', (k,)).fetchone())}


def status():
    db = conn()
    by = db.execute('SELECT count, COUNT(*) FROM review_counter GROUP BY count ORDER BY count').fetchall()
    total = db.execute('SELECT COUNT(*) FROM review_counter').fetchone()[0]
    verdicts = db.execute('SELECT verdict, COUNT(*) FROM factcheck_log GROUP BY verdict').fetchall()
    waiting = db.execute('SELECT key, count, serious FROM review_counter ORDER BY count ASC, serious DESC LIMIT 5').fetchall()
    web = db.execute('SELECT SUM(web_ok), SUM(serious >= 28), SUM(serious >= 28 AND web_ok = 1), SUM(serious >= 28 AND web_ok = 0 AND redo_done = 0 AND count > 0) FROM review_counter').fetchone()
    print(json.dumps({'scored': total, 'byReviewCount': dict(by), 'factcheckVerdicts': dict(verdicts), 'nextInLine': waiting, 'webChecked': web[0], 'serious': web[1], 'seriousWebChecked': web[2], 'seriousToRedo': web[3]}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('init'); sub.add_parser('status'); sub.add_parser('unverified'); sub.add_parser('unverifiable'); sub.add_parser('backfill-reviewed')
    a = sub.add_parser('claim'); a.add_argument('reviewer'); a.add_argument('--n', type=int, default=5); a.add_argument('--redo', action='store_true'); a.add_argument('--key')
    a = sub.add_parser('file'); a.add_argument('sheet'); a.add_argument('path')
    x = p.parse_args()
    if x.cmd == 'init':
        init()
    elif x.cmd == 'backfill-reviewed':
        print(backfill_reviewed(), 'reviews recorded against the summaries they covered')
    elif x.cmd == 'unverifiable':
        db = conn()
        G = L.visible_grades()
        keys = [k for (k,) in db.execute("SELECT key FROM review_counter WHERE last_verdict = 'unverifiable'") if k in G]
        print(json.dumps({'unverifiable': len(keys), 'sample': keys[:5]}))
    elif x.cmd == 'unverified':
        u = unverified()
        by = {}
        for r in u.values():
            by[r] = by.get(r, 0) + 1
        print(json.dumps({'unverified': len(u), 'byReason': by, 'sample': list(u)[:5]}))
    elif x.cmd == 'claim':
        r = claim(x.reviewer, x.n, x.redo, x.key)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif x.cmd == 'file':
        r = file_sheet(x.sheet, x.path)
        print(f"filed {r['filed']}: corrected {r['corrected']}, re-scored {r['rescored']}, still unreviewed {len(r['missing'])}")
        for b in r['bad']:
            print('  ', b)
    else:
        status()


if __name__ == '__main__':
    main()
