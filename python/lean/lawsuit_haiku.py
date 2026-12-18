"""Haiku evidence reviews of every summary sentence that references a lawsuit (the owner, 2026-11-09 goal: "haiku reviewers for all summaries ... special
attention to the lawsuits ... ok to check without a web search, just check against existing evidence"). This is an EXTRA layer beside the Sonnet checks of
lawsuits.py (which the go-green test still requires); it uses its own tables and never touches those checks.

    python3 python/lean/lawsuit_haiku.py claim WORKER [--n 8]     # a sheet of lawsuit sentences with fewer than 10 Haiku reviews (most serious first)
    python3 python/lean/lawsuit_haiku.py file SHEET OUT           # lines {"sha","applies","attributed","reputable","note"}
    python3 python/lean/lawsuit_haiku.py status | fails | release SHEET

A sentence with any false answer is "failing": cleanup.py's lawsuit kind picks it up (rewrite to what the stored sources support, or delete).
"""
import hashlib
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
import lawsuits as W  # noqa: E402

TTL = 30 * 60
LAWSUIT_REWRITE_NAG = ('FOLLOW-UP nag for the MAIN THREAD (reviewers: ignore, finish your sheet): this sheet flagged lawsuit sentences as incorrect. When they are rewritten (cleanup.py, lawsuit kind) or deleted: (1) every rewrite must come with a SCORE UPDATE: '
                       '`python3 python/rubric/rubric_db.py stale --regrade` queues each employer whose summaries hash changed, grade them, then `python3 python/rubric/rubric_rebalance.py run`; (2) CITATION CHECKS: `python3 python/lean/cite_tail.py run`, every [n] must resolve '
                       'and cite a live source (source_validity.py sync); (3) the new sentence needs its 10 Haiku checks and its case log again (lean_lawsuit_haiku.js, lean_lawsuit_cases.js), then the Sonnet lawsuit check (step 10); '
                       '(4) run every rewrite rule on the new text (cleanup.py plan, negatives, serious, evidence fairness) and the hide judge.')
TARGET = 10     # Haiku checks per lawsuit sentence (the owner, 2026-11-09: "each lawsuit has been checked 10x on pools of Haiku models"); `npm run green` asserts it
DDL = """
CREATE TABLE IF NOT EXISTS lawsuit_haiku (id INTEGER PRIMARY KEY AUTOINCREMENT, sha TEXT NOT NULL, key TEXT NOT NULL, worker TEXT NOT NULL, sheet TEXT NOT NULL,
  applies INTEGER NOT NULL, attributed INTEGER NOT NULL, reputable INTEGER NOT NULL, note TEXT NOT NULL, at REAL NOT NULL, UNIQUE (sha, worker));
CREATE INDEX IF NOT EXISTS lawsuit_haiku_cover ON lawsuit_haiku(sha, worker, applies, attributed, reputable, key);
CREATE TABLE IF NOT EXISTS lawsuit_haiku_counter(sha TEXT PRIMARY KEY, key TEXT NOT NULL, checks INTEGER NOT NULL, failing INTEGER NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lawsuit_cases (sha TEXT PRIMARY KEY, key TEXT NOT NULL, caption TEXT NOT NULL, parties TEXT NOT NULL, court TEXT NOT NULL, year TEXT NOT NULL,
  source_n INTEGER NOT NULL, employers_affected TEXT NOT NULL, employer_in_parties INTEGER NOT NULL, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lawsuit_case_claims (sha TEXT NOT NULL, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (sha, worker));
CREATE TABLE IF NOT EXISTS lawsuit_case_sheets (id TEXT PRIMARY KEY, worker TEXT NOT NULL, shas TEXT NOT NULL, made_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lawsuit_failures (sha TEXT NOT NULL, worker TEXT NOT NULL, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, kind TEXT NOT NULL, question TEXT NOT NULL, note TEXT NOT NULL, at REAL NOT NULL,
  reviewed INTEGER NOT NULL DEFAULT 0, rule TEXT NOT NULL DEFAULT '', review_note TEXT NOT NULL DEFAULT '', reviewed_at REAL, PRIMARY KEY (sha, worker));
CREATE TABLE IF NOT EXISTS lawsuit_haiku_claims (sha TEXT NOT NULL, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (sha, worker));
CREATE TABLE IF NOT EXISTS lawsuit_haiku_sheets (id TEXT PRIMARY KEY, worker TEXT NOT NULL, shas TEXT NOT NULL, made_at REAL NOT NULL);
"""
TERMS = re.compile(W.STRONG.pattern if hasattr(W.STRONG, 'pattern') else 'lawsuit|court|sued', re.I)


def conn():
    db = sqlite3.connect(str(L.DB), timeout=120)
    db.execute('PRAGMA busy_timeout=120000')
    db.executescript(DDL)
    return db


def _page_date(a):
    """The date shown to the Haiku reviewers for a cited page (2026-12-01): the stored date, else the date in the page address (/2025/02/19/), which is what the vetting reads too."""
    d = str(a.get('date') or '').strip()
    if d:
        return d
    m = re.search(r'/((?:19|20)\d\d)/(\d\d)/(\d\d)(?:/|$|-)', str(a.get('url') or ''))
    return f'{m.group(1)}-{m.group(2)}-{m.group(3)} (from the page address)' if m else 'none stored'


# The owner, 2026-12-02 ("maybe add web searches to the haiku agents?"): the misses of hand review batch 2 were dismissals, closures and denials no stored source held. One search, on a sentence's first WEB_CHECKS checks
# only (not all ten), and only when the sentence itself states no ending.
WEB_CHECKS = 2
ENDED = re.compile(r'\b(dismiss\w*|acquit\w*|convict\w*|sentenced|pleaded|settle[ds]?|settlement|ruled|upheld|affirmed|reversed|vacated|fined|ordered to pay|agreed to pay)\b', re.I)


def claim(worker, n=8, _try=0):
    db = conn()
    now = time.time()
    sdb0 = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    # 2026-12-02 (the owner): a sentence that fails another test is never shown to the checkers (claimable.py); picked BEFORE the write lock is taken
    import claimable
    _all = db.execute("""
        SELECT s.sha, s.key, s.field, s.sentence FROM checked_sentences s
        WHERE (SELECT COUNT(*) FROM lawsuit_haiku h WHERE h.sha = s.sha) + (SELECT COUNT(*) FROM lawsuit_haiku_claims k WHERE k.sha = s.sha AND k.at > ?) < 10
          AND NOT EXISTS (SELECT 1 FROM lawsuit_haiku h WHERE h.sha = s.sha AND h.worker = ?)
          AND NOT EXISTS (SELECT 1 FROM lawsuit_haiku_claims k WHERE k.sha = s.sha AND k.worker = ?)
        ORDER BY s.priority DESC, s.sha""", (now - TTL, worker, worker)).fetchall()
    _ok = [r[0] for r in claimable.pick(sdb0, _all, n * 2)]
    sdb0.close()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    rows = db.execute("""
        SELECT s.sha, s.key, s.field, s.sentence FROM checked_sentences s
        WHERE (SELECT COUNT(*) FROM lawsuit_haiku h WHERE h.sha = s.sha) + (SELECT COUNT(*) FROM lawsuit_haiku_claims k WHERE k.sha = s.sha AND k.at > ?) < 10
          AND NOT EXISTS (SELECT 1 FROM lawsuit_haiku h WHERE h.sha = s.sha AND h.worker = ?)
          AND NOT EXISTS (SELECT 1 FROM lawsuit_haiku_claims k WHERE k.sha = s.sha AND k.worker = ?)
        AND s.sha IN (SELECT value FROM json_each(?)) ORDER BY s.priority DESC, s.sha LIMIT ?""", (now - TTL, worker, worker, json.dumps(_ok), n)).fetchall()
    if not rows:
        db.execute('COMMIT')
        if _ok and _try < 8:      # 2026-12-02: every picked candidate was claimed by a lane that got the lock first: pick again (16 lanes starting together reported NO MORE WORK with 6,000 sentences waiting)
            time.sleep(0.5 + (hash(worker) % 20) / 10)
            return claim(worker, n, _try + 1)
        return None
    sid = 'lh-' + time.strftime('%Y%m%d-%H%M%S') + '-' + hashlib.sha256(f'{worker}{now}'.encode()).hexdigest()[:6]
    for sha, *_ in rows:
        db.execute('INSERT OR REPLACE INTO lawsuit_haiku_claims (sha, worker, sheet, at) VALUES (?,?,?,?)', (sha, worker, sid, now))
    db.execute('INSERT INTO lawsuit_haiku_sheets (id, worker, shas, made_at) VALUES (?,?,?,?)', (sid, worker, json.dumps([r[0] for r in rows]), now))
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    blocks = []
    for sha, key, field, sentence in rows:
        name, org = sdb.execute('SELECT name, ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or (key, '')
        src, _ = F.sources_of(sdb, key)
        byn = {int(a.get('n', 0)): a for a in src}
        cited = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
        lines = [f'## {sha}', f'EMPLOYER: {name or key}', f'WHAT IT IS (its summary opens): {" ".join(L.split_sentences(org or "")[:2])[:400]}',
                 f'SENTENCE TO CHECK: {sentence}', 'CITED SOURCES:']
        for n_ in cited:
            a = byn.get(n_)
            lines.append(f'  [{n_}] {a.get("domain", "")} | {a.get("title", "")} | PAGE DATE (stored): {_page_date(a)} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:900]}' if a else f'  [{n_}] (not among the stored sources)')
        if not cited:
            lines.append('  (the sentence cites no source)')
        # checks filed PLUS claims other reviewers took earlier: counting filed checks alone marked 210 of 240 blocks, because parallel lanes claim a sentence before any of them files
        _ahead = db.execute('SELECT (SELECT COUNT(*) FROM lawsuit_haiku WHERE sha = ?) + (SELECT COUNT(*) FROM lawsuit_haiku_claims WHERE sha = ? AND worker != ? AND (at < ? OR (at = ? AND worker < ?)))', (sha, sha, worker, now, now, worker)).fetchone()[0]
        if _ahead < WEB_CHECKS and not ENDED.search(sentence):
            lines.append('WEB CHECK: run ONE web search for this sentence (what happened next, a denial, or a namesake).')
        others = [a for n_, a in sorted(byn.items()) if n_ not in cited and TERMS.search(' '.join(str(a.get(f) or '') for f in ('title', 'excerpt', 'passage')))][:4]
        import lawsuits as _W2
        sib = _W2.related(sdb, key, sentence)
        if sib:
            lines += ['OTHER LAWSUIT AND EVENT SENTENCES IN THIS EMPLOYER\'S SUMMARIES (look for a contradiction or the same matter told twice):', *sib]
        if others:
            lines.append('OTHER STORED SOURCES THAT MENTION COURTS OR SUITS:')
            for a in others:
                lines.append(f'  [{a.get("n")}] {a.get("domain", "")} | {a.get("title", "")} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:500]}')
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(rows)}


KINDS = ('entity', 'date', 'detail', 'ranking', 'allegation', 'source', 'other')
# the rule that answers each kind of failure (python/lean/lawsuit_rules.py, plus the case log's party check for a wrong organisation): a failing sentence is reviewed against one of these
KIND_RULES = {
    'entity': {'case_log_parties', 'individual_caption', 'duplicate_case', 'defendant_differs'},
    'date': {'year_unsupported', 'month_unsupported', 'filing_year_unsupported', 'outlet_mismatch', 'withdrawn_as_decided'},
    'detail': {'amount_unsupported', 'court_unsupported', 'law_unsupported', 'outlet_mismatch', 'filing_year_unsupported', 'withdrawn_as_decided'},
    'ranking': {'ranking_unsupported'},
    'allegation': {'fact_wording', 'outcome_unsupported', 'outlet_mismatch', 'filing_year_unsupported', 'withdrawn_as_decided'},
    'source': {'weak_source', 'no_citation', 'law_firm_notice', 'source_mislabelled'},
    'other': set(),
}


def failure_kind(note, applies, attributed, reputable):
    """The type of a failed lawsuit check (the owner, 2026-11-25): the reviewer's leading [tag] when it gave one, else read from the note and the question that failed."""
    m = re.match(r'\s*\[(entity|date|detail|ranking|allegation|source|other)\]', note or '', re.I)
    if m:
        return m.group(1).lower()
    n = (note or '').lower()
    if not reputable:
        return 'source'
    if not applies:
        return 'entity'
    if re.search(r'gravest|largest|biggest|most serious|most significant|superlative|ranking|worst', n):
        return 'ranking'
    if re.search(r'\b(date|year|month|20\d\d|19\d\d|january|february|march|april|june|july|august|september|october|november|december)\b', n) and re.search(r'not (?:in|shown|given|stated|appear)|never|absent|missing|unverified|no mention', n):
        return 'date'
    if re.search(r'alleg|pending|proven|as fact|filed|accus', n):
        return 'allegation'
    return 'detail'


def _mark_invalid_sources(db, sha, key, sentence, which):
    """The owner, 2026-11-26 ("once a Haiku validator rejects a source as invalid, that source gets marked relevant=no and stops showing up in the checks"): when TWO failing Haiku checks of one lawsuit sentence say its cited
    source does not apply to the employer (or is not reputable), every source the sentence cites is recorded as `relevant: no` (item_ratings match 0 under the current judge rubric): the coverage checks, the writers' sheets
    and the dead-link rule then skip it, and the sentence that cites it is pulled with the dead ones. Two checks, not one: a single Haiku check is noisy."""
    # 2026-12-02: LAWSUIT sentences only (the rule as the owner gave it). When layoffs, breaches and deaths joined the checks, a fault in a SENTENCE (two facts credited to one site) marked its good sources and the
    # dead-source pull deleted the sentences: 201 sources in three hours. An event sentence that fails is rewritten by the writers; its sources are left alone.
    if not db.execute('SELECT 1 FROM lawsuit_sentences WHERE sha = ?', (sha,)).fetchone():
        return
    try:
        n_bad = db.execute("SELECT COUNT(DISTINCT worker) FROM lawsuit_failures WHERE sha = ? AND question LIKE ?", (sha, '%' + which + '%')).fetchone()[0]
        if n_bad < 2:
            return
        import judge_rubric as JR
        ver, h = JR.current()
        nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
        for n in nums:
            db.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,?,?,?,?,?,?,?)', (key, n, 0, None, 0, ver, h, time.time(), 'haiku-invalid:' + sha[:10]))
    except Exception:
        pass


def record_failure(db, sha, worker, key, applies, attributed, reputable, note):
    """The 'lawsuit failed' function: one row per failing check with the sentence itself and the type of failure (lawsuit_failures; `failures` reports them)."""
    r = db.execute('SELECT field, sentence FROM checked_sentences WHERE sha = ?', (sha,)).fetchone()
    if not r:
        return
    q = ','.join(n for n, v in (('applies', applies), ('attributed', attributed), ('reputable', reputable)) if not v)
    db.execute('INSERT OR IGNORE INTO lawsuit_failures (sha, worker, key, field, sentence, kind, question, note, at) VALUES (?,?,?,?,?,?,?,?,?)',
               (sha, worker, key, r[0], r[1], failure_kind(note, applies, attributed, reputable), q, note[:600], time.time()))
    if not applies or not reputable:
        _mark_invalid_sources(db, sha, key, r[1], 'applies' if not applies else 'reputable')


def file_sheet(sheet, path):
    db = conn()
    row = db.execute('SELECT worker, shas FROM lawsuit_haiku_sheets WHERE id = ?', (sheet,)).fetchone()
    if not row:
        raise SystemExit(f'no such sheet {sheet}')
    worker, shas = row[0], set(json.loads(row[1]))
    stored, bad, seen = 0, [], set()
    flagged = 0
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        sha = str(v.get('sha', '')).replace('## ', '', 1).strip()
        if sha not in shas:
            bad.append((sha or '(no sha)', ['sha is not on this sheet']))
            continue
        p = [f'{f} must be true or false' for f in ('applies', 'attributed', 'reputable') if not isinstance(v.get(f), bool)]
        note = re.sub(r'\s+', ' ', str(v.get('note', ''))).strip()
        if len(note) < 25:
            p.append('note: at least 25 characters saying what in the cited source you compared')
        if not p and not (v['applies'] and v['attributed'] and v['reputable']) and len(note) < 40:
            p.append('a failing answer needs a note of at least 40 characters saying which question failed and why')
        if p:
            bad.append((sha, p))
            continue
        cur = db.execute('SELECT key FROM checked_sentences WHERE sha = ?', (sha,)).fetchone()
        if not cur:
            bad.append((sha, ['this sentence is no longer in the summaries: skipped']))
            continue
        with db:
            db.execute('INSERT OR IGNORE INTO lawsuit_haiku (sha, key, worker, sheet, applies, attributed, reputable, note, at) VALUES (?,?,?,?,?,?,?,?,?)',
                       (sha, cur[0], worker, sheet, int(v['applies']), int(v['attributed']), int(v['reputable']), note[:600], time.time()))
            if not (v['applies'] and v['attributed'] and v['reputable']):
                record_failure(db, sha, worker, cur[0], v['applies'], v['attributed'], v['reputable'], note)
            db.execute('DELETE FROM lawsuit_haiku_claims WHERE sha = ? AND worker = ?', (sha, worker))
            db.execute('INSERT OR REPLACE INTO lawsuit_haiku_counter (sha, key, checks, failing, updated_at) '
                       'SELECT sha, key, COUNT(*), SUM(applies = 0 OR attributed = 0 OR reputable = 0), ? FROM lawsuit_haiku WHERE sha = ? GROUP BY sha', (time.time(), sha))
        stored += 1
        if not (v['applies'] and v['attributed'] and v['reputable']):
            flagged += 1
        seen.add(sha)
    missing = [s for s in shas if s not in seen and db.execute('SELECT 1 FROM lawsuit_haiku_claims WHERE sha = ? AND worker = ?', (s, worker)).fetchone()]
    return {'stored': stored, 'bad': bad, 'missing': missing, 'flagged': flagged}


# ---- the per-lawsuit case log (the owner, 2026-11-09: "a recorded per-lawsuit log of which employers that lawsuit affects ... throw for lines that reference
# lawsuits that don't include the employer whose summary we're writing"). One row per lawsuit sentence: the case (caption, court, year), the parties the cited
# source names, and the employers (keys) those parties are. `npm run green` recomputes whether the sentence's own employer is among the parties.
def _canon(name):
    try:
        import ai_batch
        return ai_batch.canonical_name(name)
    except Exception:
        return re.sub(r'[^a-z0-9]+', ' ', str(name or '').lower()).strip()


GENERIC = set('the of and for inc llc ltd corp corporation company co group holdings health healthcare system systems hospital hospitals school schools district county city university college center centre services service international national united states state america american usa us association foundation institute department dept board agency federal credit union'.split())


def _tokens(name):
    return [w for w in _canon(name).split() if len(w) >= 3 and w not in GENERIC]


def name_matches(employer_name, party):
    """The employer is one of the parties (the same rule runs in server/green/green.check.ts): the compact canonical names are equal or one holds the other,
    or the distinctive words of one are all in the other, or both lead with the same distinctive word of 6+ letters (a brand and its legal name)."""
    a, b = _canon(employer_name), _canon(party)
    ca, cb = re.sub(r'[^a-z0-9]', '', a), re.sub(r'[^a-z0-9]', '', b)
    if len(ca) < 4 or len(cb) < 4:
        return False
    short, long_ = (ca, cb) if len(ca) <= len(cb) else (cb, ca)
    if ca == cb or (len(short) >= 6 and short in long_):
        return True
    ta, tb = _tokens(employer_name), _tokens(party)
    if ta and tb and (set(ta) <= set(tb) or set(tb) <= set(ta)):
        return True
    if not (ta and tb):
        return False
    x, y = (ta[0], tb[0]) if len(ta[0]) <= len(tb[0]) else (tb[0], ta[0])
    return len(x) >= 6 and y.startswith(x)


def _employer_index():
    """{canonical name: [employer keys]} of every rubric-graded employer (names from the employer cache)."""
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    G = L.visible_grades()
    idx = {}
    for k, n in sdb.execute('SELECT employer_key, name FROM scraped_employer_cache'):
        if k in G:
            c = _canon(n or k)
            if len(c) >= 4:
                idx.setdefault(c, []).append(k)
    sdb.close()
    return idx


def case_claim(worker, n=10, recheck=False):      # recheck (2026-11-30): offer the sentences whose case log says the employer is NOT a party, so a worker can re-read them (an acronym or short name of the employer failed to match its full legal name in the party list)
    db = conn()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    rows = db.execute("""
        SELECT s.sha, s.key, s.field, s.sentence FROM lawsuit_sentences s
        WHERE """ + ("EXISTS (SELECT 1 FROM lawsuit_cases c WHERE c.sha = s.sha AND c.employer_in_parties = 0)" if recheck else "NOT EXISTS (SELECT 1 FROM lawsuit_cases c WHERE c.sha = s.sha)") + """
          AND NOT EXISTS (SELECT 1 FROM lawsuit_case_claims k WHERE k.sha = s.sha AND k.at > ?)
        ORDER BY s.priority DESC, s.sha LIMIT ?""", (now - TTL, n)).fetchall()
    if not rows:
        db.execute('COMMIT')
        return None
    sid = 'lc-' + time.strftime('%Y%m%d-%H%M%S') + '-' + hashlib.sha256(f'{worker}{now}'.encode()).hexdigest()[:6]
    for sha, *_ in rows:
        db.execute('INSERT OR REPLACE INTO lawsuit_case_claims (sha, worker, sheet, at) VALUES (?,?,?,?)', (sha, worker, sid, now))
    db.execute('INSERT INTO lawsuit_case_sheets (id, worker, shas, made_at) VALUES (?,?,?,?)', (sid, worker, json.dumps([r[0] for r in rows]), now))
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    blocks = []
    for sha, key, field, sentence in rows:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
        src, _ = F.sources_of(sdb, key)
        byn = {int(a.get('n', 0)): a for a in src}
        cited = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
        lines = [f'## {sha}', f'EMPLOYER WHOSE SUMMARY HOLDS THE SENTENCE: {name or key}', f'SENTENCE: {sentence}', 'CITED SOURCES:']
        for n_ in cited:
            a = byn.get(n_)
            lines.append(f'  [{n_}] {a.get("domain", "")} | {a.get("title", "")} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:1200]}' if a else f'  [{n_}] (not among the stored sources)')
        if not cited:
            lines.append('  (the sentence cites no source)')
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(rows)}


def case_file(sheet, path):
    db = conn()
    row = db.execute('SELECT worker, shas FROM lawsuit_case_sheets WHERE id = ?', (sheet,)).fetchone()
    if not row:
        raise SystemExit(f'no such sheet {sheet}')
    worker, shas = row[0], set(json.loads(row[1]))
    idx = _employer_index()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    stored, bad, seen = 0, [], set()
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            v = json.loads(line)
        except Exception:
            bad.append(('(unparsable line)', ['not valid JSON']))
            continue
        sha = str(v.get('sha', '')).replace('## ', '', 1).strip()
        if sha not in shas:
            bad.append((sha or '(no sha)', ['sha is not on this sheet']))
            continue
        parties = [re.sub(r'\s+', ' ', str(x)).strip() for x in (v.get('parties') or []) if str(x).strip()] if isinstance(v.get('parties'), list) else None
        p = []
        caption = re.sub(r'\s+', ' ', str(v.get('caption', ''))).strip()
        if len(caption) < 8:
            p.append('caption: name the case (the parties, the court or agency, what it is about), at least 8 characters')
        if parties is None or len(parties) < 1:
            p.append('parties: a list of every party the cited source names (plaintiff, defendant, agency); if the source names none, give ["(none named)"]')
        if p:
            bad.append((sha, p))
            continue
        cur = db.execute('SELECT key FROM lawsuit_sentences WHERE sha = ?', (sha,)).fetchone()
        if not cur:
            bad.append((sha, ['this sentence is no longer in the summaries: skipped']))
            continue
        key = cur[0]
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
        affected = sorted({k for party in parties for c, ks in idx.items() if name_matches(c, party) for k in ks} | ({key} if any(name_matches(name, x) for x in parties) else set()))
        inside = int(any(name_matches(name, x) for x in parties))
        try:
            sn = int(v.get('source') or 0)
        except Exception:
            sn = 0
        with db:
            db.execute('INSERT OR REPLACE INTO lawsuit_cases (sha, key, caption, parties, court, year, source_n, employers_affected, employer_in_parties, worker, sheet, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (sha, key, caption[:300], json.dumps(parties), str(v.get('court') or '')[:120], str(v.get('year') or '')[:12], sn, json.dumps(affected), inside, worker, sheet, time.time()))
            db.execute('DELETE FROM lawsuit_case_claims WHERE sha = ? AND worker = ?', (sha, worker))
        stored += 1
        seen.add(sha)
    sdb.close()
    missing = [s for s in shas if s not in seen and db.execute('SELECT 1 FROM lawsuit_case_claims WHERE sha = ? AND worker = ?', (s, worker)).fetchone()]
    return {'stored': stored, 'bad': bad, 'missing': missing}


def case_not_employer_shas():
    """Sentences whose case log does NOT list their own employer among the parties: they are failing (cleanup rewrites them to what the sources support, or deletes them)."""
    db = conn()
    return {s for (s,) in db.execute('SELECT sha FROM lawsuit_cases WHERE employer_in_parties = 0 AND sha IN (SELECT sha FROM lawsuit_sentences)')}


FAIL_MIN = 1      # a sentence fails when one checker objects; the owner (2026-12-03) replaced the 3-of-10 idea: a sentence that fails three rewrites in a row is marked impossible instead (lawsuit_haiku.give_up)


def failing_shas():
    db = conn()
    return {s for (s,) in db.execute('SELECT h.sha FROM lawsuit_haiku h WHERE (h.applies = 0 OR h.attributed = 0 OR h.reputable = 0) AND h.sha IN (SELECT sha FROM checked_sentences) GROUP BY h.sha HAVING COUNT(DISTINCT h.worker) >= ?', (FAIL_MIN,))} | case_not_employer_shas()


IMPOSSIBLE_AFTER = 3      # the owner, 2026-12-03: a sentence that fails three times in a row is marked impossible and is never flagged as missing again
_CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')


def _cited(sentence):
    return {int(x) for g in _CITE.findall(sentence or '') for x in re.findall(r'\d+', g)}


def give_up(apply=True):
    """Retire a lawsuit or event slot after three failures (the owner, 2026-12-03, replacing the 3-of-10 idea). A slot is one employer's evidence item [n]. Every sentence that cites it and drew a failing Haiku check counts
    as one failed attempt (lawsuit_failures keeps the sentences a rewrite replaced). At three failed attempts with no clean sentence standing for it, the slot is IMPOSSIBLE: (1) the failing sentences that still stand
    are dropped (vet.drop_direct, tool dropdead: no other rule can refuse it), (2) the slot is recorded in lawsuit_impossible, serious_exempt and not_fileable so no coverage check or writer asks for it again.
    Returns {'slots': [...], 'dropped': n}."""
    import vet as V
    db = conn()
    db.execute('CREATE TABLE IF NOT EXISTS lawsuit_impossible (key TEXT NOT NULL, n INTEGER NOT NULL, attempts INTEGER NOT NULL, reason TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (key, n))')
    db.execute('CREATE TABLE IF NOT EXISTS serious_exempt (key TEXT, n INTEGER, reason TEXT, at REAL, PRIMARY KEY (key, n))')
    db.execute('CREATE TABLE IF NOT EXISTS not_fileable (key TEXT, kind TEXT, n INTEGER, reason TEXT, sentence TEXT, worker TEXT, at REAL, PRIMARY KEY (key, kind, n))')
    done = {(k, n) for k, n in db.execute('SELECT key, n FROM lawsuit_impossible')}
    attempts = {}
    for sha, key, sentence in db.execute('SELECT DISTINCT sha, key, sentence FROM lawsuit_failures').fetchall():
        for n in _cited(sentence):
            attempts.setdefault((key, n), set()).add(sha)
    counter = {s: (c, f) for s, c, f in db.execute('SELECT sha, checks, failing FROM lawsuit_haiku_counter')}
    cur = {sha: (key, field, sentence) for sha, key, field, sentence in db.execute('SELECT sha, key, field, sentence FROM checked_sentences')}
    clean = set()
    for sha, (key, _f, sentence) in cur.items():
        c = counter.get(sha)
        if c and c[0] >= TARGET and c[1] == 0:
            clean |= {(key, n) for n in _cited(sentence)}
    slots = sorted(s for s, shas in attempts.items() if len(shas) >= IMPOSSIBLE_AFTER and s not in clean and s not in done)
    out = {'slots': [f'{k} [{n}] ({len(attempts[(k, n)])} failed)' for k, n in slots], 'dropped': 0}
    if not apply or not slots:
        return out
    failing = failing_shas()
    drop = {}      # key -> {field: set(sentence)}
    for sha, (key, field, sentence) in cur.items():
        if sha in failing and any((key, n) in set(slots) for n in _cited(sentence)):
            drop.setdefault(key, {}).setdefault(field, set()).add(sentence.strip())
    col = {'org': 'ai_summary', 'qol': 'employee_qol_summary', 'impact': 'ai_impact_summary'}
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        for key, fields in drop.items():
            new = {}
            for field, sents in fields.items():
                text = (sdb.execute(f'SELECT {col[field]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [''])[0] or ''
                parts = re.split(r'(?<=\]\.)\s+', text)
                kept = [p for p in parts if p.strip() not in sents]
                if len(kept) < len(parts):
                    new[field] = ' '.join(kept)
                    out['dropped'] += len(parts) - len(kept)
            if new:
                V.drop_direct(key, new, sdb, "lawsuit_haiku.impossible", {(f_, s_): ("lawsuit_impossible_slot", "failed three attempts; the slot is impossible") for f_, ss_ in fields.items() for s_ in ss_})
    finally:
        sdb.close()
    now = time.time()
    why = f'the owner 2026-12-03: {IMPOSSIBLE_AFTER} failed sentences for this source in a row; marked impossible'
    with db:
        for key, n in slots:
            db.execute('INSERT OR REPLACE INTO lawsuit_impossible (key, n, attempts, reason, at) VALUES (?,?,?,?,?)', (key, n, len(attempts[(key, n)]), why, now))
            db.execute('INSERT OR REPLACE INTO serious_exempt (key, n, reason, at) VALUES (?,?,?,?)', (key, n, why, now))
            for kind in ('impact', 'staff', 'rating'):
                db.execute('INSERT OR REPLACE INTO not_fileable (key, kind, n, reason, sentence, worker, at) VALUES (?,?,?,?,?,?,?)', (key, kind, n, 'other', why, 'give-up', now))
    return out


def backfill_failures():
    """Fills lawsuit_failures from the failing Haiku checks filed before the table existed (the sentence is still in lawsuit_sentences)."""
    db = conn()
    n = 0
    with db:
        for sha, worker, key, a, t, r, note in db.execute('SELECT sha, worker, key, applies, attributed, reputable, note FROM lawsuit_haiku WHERE applies = 0 OR attributed = 0 OR reputable = 0').fetchall():
            if db.execute('SELECT 1 FROM lawsuit_failures WHERE sha = ? AND worker = ?', (sha, worker)).fetchone():
                continue
            before = db.total_changes
            record_failure(db, sha, worker, key, bool(a), bool(t), bool(r), note)
            n += db.total_changes - before
    return n


def failure_report():
    """What go green shows (step 13): the share of checked lawsuit sentences that fail a Haiku check, by kind of failure, and how many failing sentences are not yet reviewed with a rule."""
    backfill_failures()
    db = conn()
    cur = {s for (s,) in db.execute('SELECT sha FROM checked_sentences')}
    checked = {s for (s,) in db.execute('SELECT DISTINCT sha FROM lawsuit_haiku')} & cur
    rows = [r for r in db.execute('SELECT sha, kind, reviewed, key, field, sentence, note, rule FROM lawsuit_failures') if r[0] in cur]
    by_sha = {}
    for sha, kind, rev, key, field, sentence, note, rule in rows:
        e = by_sha.setdefault(sha, {'kinds': {}, 'unreviewed': 0, 'key': key, 'field': field, 'sentence': sentence, 'note': note})
        e['kinds'][kind] = e['kinds'].get(kind, 0) + 1
        if not rev:
            e['unreviewed'] += 1
    by_sha = {s: e for s, e in by_sha.items() if sum(e['kinds'].values()) >= FAIL_MIN}      # 3 of 10 (the owner, 2026-12-03)
    by_kind, unrev_kind = {}, {}
    for sha, e in by_sha.items():
        k = max(e['kinds'], key=e['kinds'].get)
        by_kind[k] = by_kind.get(k, 0) + 1
        if e['unreviewed']:
            unrev_kind[k] = unrev_kind.get(k, 0) + 1
    unreviewed = [sha for sha, e in by_sha.items() if e['unreviewed']]
    rules = {}
    for r, n in db.execute("SELECT rule, COUNT(DISTINCT sha) FROM lawsuit_failures WHERE reviewed = 1 GROUP BY rule"):
        rules[r] = n
    return {'sentences': len(cur), 'checked': len(checked), 'failing': len(by_sha), 'pctFailing': round(100.0 * len(by_sha) / max(1, len(checked)), 1), 'byKind': by_kind, 'unreviewedByKind': unrev_kind,
            'unreviewed': len(unreviewed), 'rules': rules,
            'examples': [{'sha': s, 'key': by_sha[s]['key'], 'field': by_sha[s]['field'], 'kinds': by_sha[s]['kinds'], 'sentence': by_sha[s]['sentence'][:140], 'note': by_sha[s]['note'][:160]} for s in unreviewed[:8]]}


def failure_coverage(limit=None):
    """For the failing, unreviewed lawsuit sentences: which lawsuit_rules.py rules already catch each (the rules read the stored sources), grouped by the kind of failure, so the main session sees which kinds
    still have no rule. `coverage --list KIND` prints the sentences of one kind that no rule catches."""
    import lawsuit_rules as LR
    import sqlite3 as _sq
    db = conn()
    cur = {s_ for (s_,) in db.execute('SELECT sha FROM checked_sentences')}
    rows = {}
    for sha, key, field, sentence, kind, note in db.execute('SELECT sha, key, field, sentence, kind, note FROM lawsuit_failures WHERE reviewed = 0 ORDER BY at'):
        if sha in cur and sha not in rows:
            rows[sha] = (key, field, sentence, kind, note)
    sdb = _sq.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    srcs, names = {}, {}
    notparty = case_not_employer_shas()
    out = {}
    uncaught = []
    for sha, (key, field, sentence, kind, note) in list(rows.items())[:limit] if limit else rows.items():
        if key not in srcs:
            sl, _k = F.sources_of(sdb, key)
            srcs[key] = {int(a.get('n', 0)): a for a in sl}
        if key not in names:
            r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            names[key] = (r_[0] if r_ and r_[0] else key)
        caught = LR.rules_for(sentence, srcs[key], names[key])
        if sha in notparty:
            caught = caught + ['case_log_parties']
        k = out.setdefault(kind, {'failing': 0, 'caught': 0, 'rules': {}})
        k['failing'] += 1
        if caught:
            k['caught'] += 1
            for c in caught:
                k['rules'][c] = k['rules'].get(c, 0) + 1
        else:
            uncaught.append((kind, sha, key, sentence, note))
    return out, uncaught


def review_caught(note, kind=None):
    """Marks every unreviewed failing sentence that a rule now catches as reviewed with THAT rule (the first rule of its kind's list that fires, else any firing rule). The main session reads samples of each
    kind first (`coverage --list`); sentences no rule catches stay unreviewed (they need a new rule, or the cleanup pass rewrites or deletes them, which removes them from the failures)."""
    import lawsuit_rules as LR
    import sqlite3 as _sq
    if len(note.strip()) < 40:
        raise SystemExit('the review note needs at least 40 characters')
    db = conn()
    cur = {s_ for (s_,) in db.execute('SELECT sha FROM checked_sentences')}
    rows = {}
    for sha, key, sentence, k, in db.execute('SELECT sha, key, sentence, kind FROM lawsuit_failures WHERE reviewed = 0'):
        if sha in cur and sha not in rows and (not kind or k == kind):
            rows[sha] = (key, sentence, k)
    sdb = _sq.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    notparty = case_not_employer_shas()
    srcs, names, n, by_rule = {}, {}, 0, {}
    for sha, (key, sentence, k) in rows.items():
        if key not in srcs:
            sl, _k = F.sources_of(sdb, key)
            srcs[key] = {int(a.get('n', 0)): a for a in sl}
            r_ = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            names[key] = (r_[0] if r_ and r_[0] else key)
        caught = LR.rules_for(sentence, srcs[key], names[key]) + (['case_log_parties'] if sha in notparty else [])
        if not caught:
            continue
        pref = [c for c in caught if c in KIND_RULES.get(k, set())]
        rule = (pref or caught)[0]
        with db:
            db.execute('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ? AND reviewed = 0', (rule, note[:600], time.time(), sha))
        n += 1
        by_rule[rule] = by_rule.get(rule, 0) + 1
    return n, by_rule


def review_failures(rule, note, sha=None, kind=None, limit=None):
    """The main session's review of failing lawsuit sentences (the owner, 2026-11-25): each failure is read against the stored sources, and a rule that catches this shape of failure is named (it must exist in
    lawsuit_rules.py or be the case log's party check, and it must be one that answers this kind of failure). Marks the sentence's failures reviewed with that rule."""
    import lawsuit_rules as LR
    valid = set(LR.MESSAGES) | {'case_log_parties'}
    if rule not in valid:
        raise SystemExit(f'rule {rule!r} does not exist; the rules are: ' + ', '.join(sorted(valid)))
    if len(note.strip()) < 40:
        raise SystemExit('the review note needs at least 40 characters saying what was read and why the rule catches it')
    db = conn()
    q = 'SELECT DISTINCT sha, kind FROM lawsuit_failures WHERE reviewed = 0' + (' AND sha = ?' if sha else '') + (' AND kind = ?' if kind else '')
    args = ([sha] if sha else []) + ([kind] if kind else [])
    rows = db.execute(q, args).fetchall()
    bad = [k for _s, k in rows if KIND_RULES.get(k) and rule not in KIND_RULES[k]]
    if bad:
        raise SystemExit(f'rule {rule} does not answer a {sorted(set(bad))[0]} failure; use one of ' + ', '.join(sorted(KIND_RULES[sorted(set(bad))[0]])))
    shas = [s for s, _k in rows][:limit] if limit else [s for s, _k in rows]
    with db:
        for s_ in shas:
            db.execute('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ? AND reviewed = 0', (rule, note[:600], time.time(), s_))
    return len(shas)


def status():
    db = conn()
    cur = [s for (s,) in db.execute('SELECT sha FROM lawsuit_sentences')]
    per = dict(db.execute('SELECT sha, COUNT(*) FROM lawsuit_haiku GROUP BY sha').fetchall())
    c = {'sentences': len(cur), 'target': TARGET, 'atTarget': 0, 'partial': 0, 'never': 0, 'checksFiled': sum(per.values())}
    for s in cur:
        n = per.get(s, 0)
        c['atTarget' if n >= TARGET else 'partial' if n >= 1 else 'never'] += 1
    c['failing'] = len(failing_shas())
    c['caseLogged'] = db.execute('SELECT COUNT(*) FROM lawsuit_cases WHERE sha IN (SELECT sha FROM lawsuit_sentences)').fetchone()[0]
    c['caseEmployerMissing'] = len(case_not_employer_shas())
    return c


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['file']:
        r = file_sheet(a[1], a[2])
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still unchecked {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
        if r.get('flagged') and __import__('random').random() < 0.5:      # the owner, 2026-11-15: rewrites of incorrect lawsuit sentences come with score updates and citation checks
            print(LAWSUIT_REWRITE_NAG)
    elif a[:1] == ['failures']:
        r = failure_report()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
        if '--json' not in a:
            for e in r['examples']:
                print(' ', e['sha'], e['key'], e['kinds'], '|', e['sentence'], '|', e['note'])
    elif a[:1] == ['coverage']:
        cov, unc = failure_coverage()
        print(json.dumps(cov, indent=1))
        if '--list' in a:
            want = a[a.index('--list') + 1]
            for kd, sha, key, sentence, note in [u for u in unc if u[0] == want][:int(a[a.index('--n') + 1]) if '--n' in a else 12]:
                print(' ', sha, key, '|', sentence[:170], '|', note[:200])
    elif a[:1] == ['review-caught']:
        n, br = review_caught(' '.join(x for x in a[1:] if not x.startswith('--') and x not in KINDS), a[a.index('--kind') + 1] if '--kind' in a else None)
        print('reviewed', n, 'failing sentences with the rule that catches each:', br)
    elif a[:1] == ['review']:      # review SHA RULE NOTE...  |  review --kind KIND RULE NOTE... [--limit N]
        kind = a[a.index('--kind') + 1] if '--kind' in a else None
        limit = int(a[a.index('--limit') + 1]) if '--limit' in a else None
        rest = [x for i, x in enumerate(a[1:], 1) if not (x in ('--kind', '--limit') or (i > 1 and a[i - 1] in ('--kind', '--limit')))]
        sha = None if kind else rest[0]
        rule = rest[0] if kind else rest[1]
        note = ' '.join(rest[1:] if kind else rest[2:])
        print('reviewed', review_failures(rule, note, sha, kind, limit), 'failing sentences with rule', rule)
    elif a[:1] == ['case-claim']:
        r = case_claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 10, recheck='--recheck' in a)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['case-file']:
        r = case_file(a[1], a[2])
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still unlogged {len(r['missing'])}")
        for k, pp in r['bad']:
            print(f'  rejected {k}: {"; ".join(pp)}')
    elif a[:1] == ['release']:
        d = conn()
        with d:
            d.execute('DELETE FROM lawsuit_haiku_claims WHERE sheet = ?', (a[1],))
        print('released')
    elif a[:1] == ['status']:
        print(json.dumps(status()))
    elif a[:1] == ['unmark-events']:      # 2026-12-02: undo the 'not relevant' marks that failing EVENT checks put on sources; the sources are then unjudged and the relevance judge reads them again
        d = conn()
        with d:
            n = d.execute("DELETE FROM item_ratings WHERE sheet LIKE 'haiku-invalid:%' AND EXISTS (SELECT 1 FROM event_sentences e WHERE e.sha LIKE substr(item_ratings.sheet, 15) || '%') "
                          "AND NOT EXISTS (SELECT 1 FROM lawsuit_sentences l WHERE l.sha LIKE substr(item_ratings.sheet, 15) || '%')").rowcount
        print(json.dumps({'unmarked': n}))
    elif a[:1] == ['give-up']:
        import blocked as _B      # the general rule (the owner, 2026-12-03): every Haiku and Sonnet check, not only the lawsuit ones
        print(json.dumps(_B.run(apply='--dry' not in a)))
    elif a[:1] == ['datereport']:      # read-only (2026-12-03, date rules): the failing date sentences with the date fields and excerpt of every cited source, and the rules that fire now
        import lawsuit_rules as LR
        import sqlite3 as _sq
        d = conn()
        sdb = _sq.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        cur = {s_ for (s_,) in d.execute('SELECT sha FROM checked_sentences')}
        seen = set()
        for sha, key, sentence, kind, note in d.execute('SELECT sha, key, sentence, kind, note FROM lawsuit_failures WHERE kind = ? AND reviewed = 0 ORDER BY at', (a[1] if len(a) > 1 else 'date',)):
            if sha in seen or sha not in cur:
                continue
            seen.add(sha)
            sl, _k = F.sources_of(sdb, key)
            byn = {int(x.get('n', 0)): x for x in sl}
            nums = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
            print(json.dumps({'sha': sha, 'key': key, 'sentence': sentence, 'note': note[:300], 'rules': LR.rules_for(sentence, byn, key),
                              'src': [{'n': n, 'date': byn[n].get('date'), 'published': byn[n].get('published'), 'title': str(byn[n].get('title') or '')[:100], 'excerpt': str(byn[n].get('excerpt') or byn[n].get('passage') or '')[:600]} for n in nums if n in byn]}))
    elif a[:1] == ['srcview']:      # read-only (2026-12-03): srcview KEY~WITH~TILDES N [N...] prints the stored sources the way the date rules see them
        import sqlite3 as _sq
        _s = _sq.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        _sl, _k = F.sources_of(_s, a[1].replace('~', ' '))
        for _x in _sl:
            if str(_x.get('n')) in a[2:]:
                print(json.dumps({k_: (str(v_)[:700] if k_ in ('excerpt', 'passage', 'title') else v_) for k_, v_ in _x.items() if k_ in ('n', 'date', 'published', 'title', 'excerpt', 'passage', 'url')}))
    elif a[:1] == ['datelive']:      # read-only (2026-12-03): live sentences the date rules flag (undated_claim_wrong, event_pagedate), with examples as JSON lines
        import style_rules as SR
        import sqlite3 as _sq
        sdb = _sq.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        vis = set(L.visible_grades())
        for key, a1, i1, q1, nm in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name FROM scraped_employer_cache').fetchall():
            if key not in vis or not (a1 or i1 or q1):
                continue
            fnd = SR.findings({'org': a1 or '', 'impact': i1 or '', 'qol': q1 or ''}, SR.locale_for(key), SR.sources_of(key), nm or '', key)
            for rule in ('undated_claim_wrong', 'event_pagedate'):
                for x in fnd.get(rule, []):
                    print(json.dumps({'rule': rule, 'key': key, 'field': x[0], 'sentence': x[1]}))
    elif a[:1] == ['fails']:
        d = conn()
        for sha, key, note in d.execute('SELECT h.sha, h.key, h.worker || ": " || h.note FROM lawsuit_haiku h WHERE (applies=0 OR attributed=0 OR reputable=0)'):
            print(sha, key, note[:200])
    else:
        print(__doc__)
