"""Lawsuit checks (the owner, 2026-11-09): every sentence in every summary that references a lawsuit must be checked at least TWICE by a Sonnet worker,
for three things:

  applies     does the lawsuit actually apply to THIS organisation (the same legal entity, not a similarly named one, a parent or a different body)?
  attributed  is it properly attributed: the sentence names where the claim comes from, says only what the cited source says (parties, court, year, amount,
              outcome), and states an allegation or a pending case as that, not as a finding?
  reputable   is the source it cites a reputable one for a legal claim (a court record or docket, a regulator, a recognised legal database, a major or
              established news outlet, the employer's own statement of its own case), not an anonymous blog, a scraped listing, a content farm or social post?

`npm run green` ("every sentence that references a lawsuit has been checked at least twice by a Sonnet worker") reads the same definition
(python/lean/lawsuit_terms.json) and the same sentence hash, and fails for any current lawsuit sentence with fewer than two checks by two different Sonnet
workers, or with any failing check. A sentence that is edited has a new hash, so it is checked again.

    python3 python/lean/lawsuits.py scan                  # rebuild the list of current lawsuit sentences (about 20 s)
    python3 python/lean/lawsuits.py status
    python3 python/lean/lawsuits.py claim WORKER [--n 8]  # a sheet of sentences this worker has not checked and that still need checks (most serious first)
    python3 python/lean/lawsuits.py file SHEET OUT --model sonnet
    python3 python/lean/lawsuits.py release SHEET
    python3 python/lean/lawsuits.py fails                 # sentences with a failing check (they must be corrected or removed)

BUILT-IN WEB SEARCH + TRANSCRIPT AUDIT (the owner chose the built-in WebSearch, 2026-11-09): a worker files {"searches": [{"query": "...", "urls": ["https://..."]}]} with the searches it ran
with its own WebSearch tool (budget: 200 calls shared by every agent in the session, refilling about 100 an hour: the harness says to raise
CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION for more, never to work around it). `lawsuits.py audit` then verifies each such check against the worker's OWN subagent transcript
(~/.claude/projects/.../subagents/workflows/*/agent-*.jsonl): every filed query must appear as a WebSearch call that returned results (not "was not performed"), at
least one filed URL must be in those results and not be one of the sentence's cited sources, and every model the transcript records must be Sonnet. Only audited checks count.

INDEPENDENT WEB SEARCH (the logged command, Parallel: the owner approved it 2026-11-09 "as long as it doesn't mean more than 1-2 searches per lawsuit & you cache the results": at most 2 paid searches per sentence across both checkers, identical queries are served from the cache for free) (the owner, 2026-11-09: "I want the sonnet models to perform independent web search checks to verify the lawsuits. The go green check should
double check that the sonnets did the web searches as well"): a worker may not judge a sentence from the sheet alone. For each sentence it runs 1-3 searches of its
own with `lawsuits.py search WORKER SHA "query"` (a query about the case itself: parties, court, year; not just the cited URL), which runs the search, prints the results
and LOGS it (lawsuit_searches: worker, sentence sha, query, result urls, how many of them are NOT the sources the sentence already cites). A check is filed with the ids of
its searches; the filing refuses a check whose searches are not this worker's own searches for this sentence, or whose searches returned no independent result; and
`npm run green` counts a check only when those logged searches exist. (The built-in WebSearch cannot do this at scale: its budget is 200 calls for the whole session.)

Only `--model sonnet` is accepted: the checks are the owner's explicit exception to "everything on haiku" (small-models-for-workers memory), and the
workflow (agent/workflows/lean_lawsuits.js) runs every worker with model: 'sonnet'.
"""
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402
import factcheck as F  # noqa: E402

TERMS = json.loads((HERE / 'lawsuit_terms.json').read_text())
STRONG = re.compile(TERMS['strong'], re.I)
WEAK = re.compile(TERMS['weak'], re.I)
EXCLUDE = re.compile(TERMS['excludeWeak'], re.I)
EVENT = re.compile(TERMS['events'], re.I)      # layoffs, breaches, deaths (the owner, 2026-12-02): checked like lawsuits
EVENT_FIELDS = ('org', 'qol')
TTL = 40 * 60
MAX_PAID_PER_SENTENCE = 2      # the owner's limit on Parallel searches per lawsuit sentence (2026-11-09)
FIELDS = {'org': 'ai_summary', 'impact': 'ai_impact_summary', 'qol': 'employee_qol_summary'}
SERIOUS = re.compile(r'\b(?:death|died|killed|manslaughter|fraud|abuse|assault|rape|harass\w*|discriminat\w*|trafficking|wage theft|unpaid wages|class[- ]action|securities|retaliat\w*|wrongful|negligen\w*|safety|injur\w*|data breach|privacy|antitrust|false claims|opioid)\b', re.I)
DDL = """
CREATE TABLE IF NOT EXISTS lawsuit_sentences (sha TEXT PRIMARY KEY, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, priority INTEGER NOT NULL, scanned_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lawsuit_checks (id INTEGER PRIMARY KEY AUTOINCREMENT, sha TEXT NOT NULL, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, worker TEXT NOT NULL,
  model TEXT NOT NULL, sheet TEXT NOT NULL, applies INTEGER NOT NULL, attributed INTEGER NOT NULL, reputable INTEGER NOT NULL, note TEXT NOT NULL, at REAL NOT NULL, search_ids TEXT NOT NULL DEFAULT '[]', UNIQUE (sha, worker));
CREATE TABLE IF NOT EXISTS lawsuit_searches (id INTEGER PRIMARY KEY AUTOINCREMENT, worker TEXT NOT NULL, sha TEXT NOT NULL, query TEXT NOT NULL, urls TEXT NOT NULL, results INTEGER NOT NULL,
  independent INTEGER NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS lawsuit_searches_ws ON lawsuit_searches (worker, sha);
CREATE INDEX IF NOT EXISTS lawsuit_checks_sha ON lawsuit_checks (sha);
CREATE TABLE IF NOT EXISTS event_sentences (sha TEXT PRIMARY KEY, key TEXT NOT NULL, field TEXT NOT NULL, sentence TEXT NOT NULL, priority INTEGER NOT NULL, scanned_at REAL NOT NULL);
CREATE VIEW IF NOT EXISTS checked_sentences AS SELECT sha, key, field, sentence, priority, scanned_at FROM lawsuit_sentences UNION ALL SELECT sha, key, field, sentence, priority, scanned_at FROM event_sentences;
CREATE TABLE IF NOT EXISTS lawsuit_claims (sha TEXT NOT NULL, worker TEXT NOT NULL, sheet TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (sha, worker));
CREATE TABLE IF NOT EXISTS lawsuit_sheets (id TEXT PRIMARY KEY, worker TEXT NOT NULL, shas TEXT NOT NULL, made_at REAL NOT NULL);
"""


def conn():
    db = sqlite3.connect(str(L.DB), timeout=120)
    db.execute('PRAGMA busy_timeout=120000')
    db.executescript(DDL)
    have = {r[1] for r in db.execute('PRAGMA table_info(lawsuit_checks)')}
    have_s = {r[1] for r in db.execute('PRAGMA table_info(lawsuit_searches)')}
    for col, ddl in (('cached', 'INTEGER NOT NULL DEFAULT 0'), ('cost', 'REAL NOT NULL DEFAULT 0')):
        if col not in have_s:
            db.execute(f'ALTER TABLE lawsuit_searches ADD COLUMN {col} {ddl}')
    # outcome_ok (the owner, 2026-12-02: "What happened next, and does the sentence leave a reader with the wrong outcome?"): NULL on checks filed before the question existed
    for col, ddl in (('outcome_ok', 'INTEGER'), ('audited', 'INTEGER NOT NULL DEFAULT 0'), ('audit_note', "TEXT NOT NULL DEFAULT ''"), ('model_verified', 'INTEGER NOT NULL DEFAULT 0')):
        if col not in have:
            db.execute(f'ALTER TABLE lawsuit_checks ADD COLUMN {col} {ddl}')
    return db


def norm(sentence):
    return re.sub(r'\s+', ' ', sentence).strip()


def sha_of(key, field, sentence):
    """The identity of a sentence (the green check computes the same: sha256 of "key|field|sentence", first 16 hex characters)."""
    return hashlib.sha256(f'{key}|{field}|{norm(sentence)}'.encode()).hexdigest()[:16]


def is_lawsuit(sentence):
    return bool(STRONG.search(sentence) or (WEAK.search(sentence) and not EXCLUDE.search(sentence)))


TS_ABBREV = re.compile(r'''(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Bros|Mfg|Intl|Assn|Assoc|Natl|Hldgs|Pty|Pte|Bhd|Sdn|Mr|Mrs|Ms|Dr|Jr|Sr|No|vs|v|Calif|Mass|Penn|Ft|Mt|Ave|Blvd|Dept|Gov|Univ|approx|LLC|Constr|Mgmt|Bldg|Svcs|Hosp|Med|Ctr|Hldg|Dev|Mktg|Tech|Sys|Cty|Bancorp|Fin|Ind|Mfrs|Prods|Elec|Eng|Ent|Grp|Prop|Pkwy|Hwy|Rd|Blvd)|\b[A-Z](?:\.[A-Z])*|e\.g|i\.e)\.$|\w!$''')


def is_event(field, sentence):
    return field in EVENT_FIELDS and bool(EVENT.search(sentence)) and not is_lawsuit(sentence)


def related(sdb, key, sentence, limit=12):
    """The employer's OTHER lawsuit and event sentences, shown beside the one being checked so a reader can see a contradiction or one matter told twice (the owner, 2026-12-02)."""
    row = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    out, seen = [], {norm(sentence)}
    for field, text in zip(('org', 'impact', 'qol'), row or ()):
        for s in ts_split(text):
            if norm(s) not in seen and (is_lawsuit(s) or is_event(field, s) or re.search(r'\b(vacated|overturned|dismissed|upheld|reversed|acquitted)\b', s, re.I)):
                seen.add(norm(s))
                out.append(f'  [{field}] {s}')
    words = {w for w in re.findall(r'[A-Za-z]{5,}|\d{3,}', sentence.lower())}
    out.sort(key=lambda line: -len(words & set(re.findall(r'[A-Za-z]{5,}|\d{3,}', line.lower()))))      # the closest first
    return out[:limit]


def ts_split(text):
    """The sentence splitter the go-green checks use (green.check.ts): a split after . ! ? before a capital, quote or bracket, with a sentence ending in an abbreviation merged
    into the next. The scan must use THE SAME sentences, or a sentence green counts is never case-logged or checked."""
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z"\u201c(])', (text or '').strip())
    merged = []
    for part in parts:
        if merged and TS_ABBREV.search(merged[-1]):
            merged[-1] += ' ' + part
        else:
            merged.append(part)
    return merged


def _scan_row(row):
    """The lawsuit sentences of one employer's three summaries (a pure function of the text: the chunks of it are remembered for a day, chunkmemo.py)."""
    key, o, i, q = row
    out = []
    for field, text in zip(FIELDS, (o, i, q)):
        for s in ts_split(text):
            if s and is_lawsuit(s):
                out.append((sha_of(key, field, s), key, field, s, 1 + (2 if SERIOUS.search(s) else 0) + (1 if field == 'org' else 0), 0))
    return out


def scan():
    """Optimised 2026-11-16 (owner: go green as fast as possible): chunks of 100 employers in worker processes, each chunk remembered for 24 hours by the hash of its summaries (a day-old result of a pure function)."""
    import chunkmemo as CM
    import os
    G = L.visible_grades()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows_in = [(k, o, i, q) for k, o, i, q in sdb.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache') if k in G]
    sdb.close()
    res, _st = CM.run('lawsuit_scan', rows_in, _scan_row, lambda r: f'{r[0]}|{r[1]}|{r[2]}|{r[3]}', lambda x: True, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__, str(HERE / 'lawsuit_terms.json')], ttl=24 * 3600, use_epoch=False, reach=(__file__, ['_scan_row'], 'lawsuit_scan'))      # a pure function of the summaries' text: not invalidated by the shared inputs that change all day (optimize go green, 2026-12-03)
    now = time.time()
    rows = [(a, b, c, d, e, now) for part in res for (a, b, c, d, e, _x) in part]
    db = conn()
    with db:
        db.execute('DELETE FROM lawsuit_sentences')
        db.executemany('INSERT OR REPLACE INTO lawsuit_sentences (sha, key, field, sentence, priority, scanned_at) VALUES (?,?,?,?,?,?)', rows)
    scan_events(db, G, now)
    return len(rows)


def _event_row(row):
    key, q, o = row
    out = []
    for field, text in (('org', o), ('qol', q)):
        for s in ts_split(text):
            if s and is_event(field, s):
                out.append((sha_of(key, field, s), key, field, s, 1 if field == 'org' else 0))
    return out


def scan_events(db, visible, now=None):
    """The event sentences to check: every layoff, breach or death sentence of a visible employer's org and quality-of-life summaries that is not already a lawsuit sentence (the owner, 2026-12-02: the same checks
    as lawsuits, and "yeah let's add the backlog too. We can recheck it, that's fine")."""
    now = now or time.time()
    import chunkmemo as CM
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows_in = [(key, q, o) for key, q, o in sdb.execute('SELECT employer_key, employee_qol_summary, ai_summary FROM scraped_employer_cache') if key in visible]
    sdb.close()
    # optimize go green, 2026-12-03: a pure function of the text, remembered in chunks like scan() (was a serial pass over every summary on every run)
    res, _st = CM.run('event_scan', rows_in, _event_row, lambda r: f'{r[0]}|{r[1]}|{r[2]}', lambda x: True, max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__, str(HERE / 'lawsuit_terms.json')], ttl=24 * 3600, use_epoch=False, reach=(__file__, ['_event_row'], 'event_scan'))
    found = [(a, b, c, d, e, now) for part in res for (a, b, c, d, e) in part]
    with db:
        db.execute('DELETE FROM event_sentences')
        db.executemany('INSERT OR REPLACE INTO event_sentences (sha, key, field, sentence, priority, scanned_at) VALUES (?,?,?,?,?,?)', found)


def verified_checks(db):
    """{sha: set of workers} whose Sonnet check is backed by searches that were really run: the worker's own logged search (command variant), or an AUDITED
    transcript-verified WebSearch (built-in variant)."""
    searches = {}
    for sid, worker, sha, independent in db.execute('SELECT id, worker, sha, independent FROM lawsuit_searches'):
        searches[sid] = (worker, sha, independent)
    out = {}
    for sha, worker, ids, audited, model_ok in db.execute("SELECT sha, worker, search_ids, audited, model_verified FROM lawsuit_checks WHERE model = 'sonnet'"):
        try:
            ids = json.loads(ids)
        except Exception:
            continue
        if ids and all(isinstance(i, int) for i in ids):
            ok = any(searches.get(i, ('', '', 0))[:2] == (worker, sha) and searches[i][2] >= 1 for i in ids)
        else:
            ok = bool(audited) and bool(model_ok)
        if ok:
            out.setdefault(sha, set()).add(worker)
    return out


def counts(db=None):
    db = db or conn()
    per = {sha: len(w) for sha, w in verified_checks(db).items()}
    bad = {sha for (sha,) in db.execute("SELECT DISTINCT sha FROM lawsuit_checks WHERE applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0")}
    current = [sha for (sha,) in db.execute('SELECT sha FROM lawsuit_sentences')]
    c = {'sentences': len(current), 'twice': 0, 'once': 0, 'never': 0, 'failing': 0, 'employers': db.execute('SELECT COUNT(DISTINCT key) FROM lawsuit_sentences').fetchone()[0]}
    for sha in current:
        n = per.get(sha, 0)
        c['twice' if n >= 2 else 'once' if n == 1 else 'never'] += 1
        if sha in bad:
            c['failing'] += 1
    return c


def cited_urls(sdb, key, sentence):
    src, _ = F.sources_of(sdb, key)
    byn = {int(a.get('n', 0)): a for a in src}
    nums = {int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)}
    return {byn[n].get('url') for n in nums if n in byn and byn[n].get('url')}


SEARCH_CAP_USD = 750      # the owner, 2026-12-01 ('yeah raise the balance ceiling', to the proposed $575): lawsuit checks may spend up to this much of the lean run's search ledger


@contextlib.contextmanager
def _search_cap():
    before = os.environ.get('AGENT_SPEND_CAP_USD')
    os.environ['AGENT_SPEND_CAP_USD'] = str(SEARCH_CAP_USD)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop('AGENT_SPEND_CAP_USD', None)
        else:
            os.environ['AGENT_SPEND_CAP_USD'] = before


def run_search(worker, sha, query):
    """One independent search by a worker for a sentence of its sheet: runs it (Parallel, counted and cached like every lean search; LAWSUIT_SEARCH_DRY=1 returns a canned
    result for tests), logs it, prints the results. Returns the log id."""
    import os
    db = conn()
    claimed = db.execute('SELECT 1 FROM lawsuit_claims WHERE sha = ? AND worker = ?', (sha, worker)).fetchone()
    if not claimed:
        raise SystemExit(f'{sha} is not on a sheet held by {worker}')
    if len(db.execute('SELECT id FROM lawsuit_searches WHERE worker = ? AND sha = ?', (worker, sha)).fetchall()) >= 2:
        raise SystemExit('at most 2 searches per sentence for one worker (prefer 1)')
    query = re.sub(r'\s+', ' ', query).strip()
    if len(query) < 12:
        raise SystemExit('a search query needs at least 12 characters (the parties, the court, the year, the employer)')
    key, sentence = db.execute('SELECT key, sentence FROM checked_sentences WHERE sha = ?', (sha,)).fetchone()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
    cited = cited_urls(sdb, key, sentence)
    sdb.close()
    cached, spent = False, 0.0
    if os.environ.get('LAWSUIT_SEARCH_DRY') == '1':
        rows = [{'title': 'dry-run result', 'url': 'https://example.test/' + sha, 'text': 'canned result for tests'}]
    else:
        rows = []
        sf, cache = L._cache()
        objective = f'Verify this lawsuit claim about {name}: {query}.'
        cached = cache.get(sf.cache_key(L.PROVIDER, [query], objective, 500)) is not None
        # THE OWNER'S LIMIT (2026-11-09: "it's ok to use parallel for lawsuit double checks, but as long as it doesn't mean more than 1-2 searches per lawsuit & you cache the results"):
        # at most MAX_PAID_PER_SENTENCE paid (uncached) searches per sentence across all its checkers; an identical query is served from the cache for free.
        paid = db.execute('SELECT COUNT(*) FROM lawsuit_searches WHERE sha = ? AND cached = 0 AND cost > 0', (sha,)).fetchone()[0]
        if not cached and paid >= MAX_PAID_PER_SENTENCE:
            raise SystemExit(f'this sentence has already used its {MAX_PAID_PER_SENTENCE} paid searches: file your check from the results you have, or repeat a query already run for it (cached, free)')
        for attempt in range(8):
            if not cached:
                L._pace()
            try:
                with _search_cap():
                    for _q, got, cost, was_cached in sf.search(L.PROVIDER, [query], objective, cache, one_request=True, employer=key, how='lawsuit'):
                        rows.extend(got)
                        spent += float(cost or 0)
                        cached = cached or bool(was_cached)
                break
            except Exception as error:
                msg = str(error)
                if '429' in msg or 'rate limit' in msg.lower():
                    L._pace(hit=True)
                    time.sleep(min(12, 2 * (attempt + 1)))
                    continue
                raise SystemExit(f'SEARCH UNAVAILABLE ({msg[:160]}): this sentence cannot be checked until a search can run; do not file it')
    urls = [r.get('url') for r in rows if r.get('url')]
    independent = len([u for u in urls if u not in cited])
    with db:
        cur = db.execute('INSERT INTO lawsuit_searches (worker, sha, query, urls, results, independent, at, cached, cost) VALUES (?,?,?,?,?,?,?,?,?)', (worker, sha, query, json.dumps(urls), len(urls), independent, time.time(), int(cached), spent))
    print(f'SEARCH {cur.lastrowid}: {len(urls)} results, {independent} not among the sentence\'s cited sources')
    for r in rows[:8]:
        print(f"  - {r.get('url')} | {r.get('title') or ''} | {re.sub(chr(10), ' ', (r.get('text') or ''))[:300]}")
    return cur.lastrowid


HAIKU_TARGET = 10


def haiku_gate(db=None):
    """The owner, 2026-12-03: "an employer should be hidden from the sonnet double check until it has passed the haiku 10x check". PASSED = every checked sentence of the employer (view checked_sentences) has
    at least 10 distinct Haiku workers' checks (lawsuit_haiku) and none of them says applies / attributed / reputable = 0: exactly the two things go green's 'checked 10 times by Haiku' check counts
    (short = fewer than 10 checks, failing = any failing check). Returns (passed_keys, gated_keys, waiting_sentences) where waiting = sentences of gated employers."""
    db = db or conn()
    try:
        rows = db.execute("""SELECT s.key, (SELECT COUNT(DISTINCT h.worker) FROM lawsuit_haiku h WHERE h.sha = s.sha),
                                    (SELECT COUNT(*) FROM lawsuit_haiku h WHERE h.sha = s.sha AND (h.applies = 0 OR h.attributed = 0 OR h.reputable = 0))
                             FROM checked_sentences s""").fetchall()
    except sqlite3.OperationalError:      # no Haiku table yet: nothing has passed
        rows = [(k, 0, 0) for (k,) in db.execute('SELECT key FROM checked_sentences')]
    gated, seen, waiting = set(), set(), 0
    per = {}
    for key, n, bad in rows:
        seen.add(key)
        per.setdefault(key, []).append(1 if (n < HAIKU_TARGET or bad > 0) else 0)
    for key, flags in per.items():
        if any(flags):
            gated.add(key)
            waiting += len(flags)
    return seen - gated, gated, waiting


def sonnet_candidates(db, worker, now):
    """The sentences the Sonnet pool may be given to this worker, best first: fewer than two Sonnet checks plus live claims, none by this worker, and ONLY of employers that passed the Haiku 10x check (haiku_gate)."""
    _passed, _g, _w = haiku_gate(db)
    rows = db.execute("""
        SELECT s.sha, s.key, s.field, s.sentence FROM checked_sentences s
        WHERE (SELECT COUNT(DISTINCT c.worker) FROM lawsuit_checks c WHERE c.sha = s.sha AND c.model = 'sonnet')
            + (SELECT COUNT(DISTINCT k.worker) FROM lawsuit_claims k WHERE k.sha = s.sha AND k.at > ?) < 2
          AND NOT EXISTS (SELECT 1 FROM lawsuit_checks c WHERE c.sha = s.sha AND c.worker = ?)
          AND NOT EXISTS (SELECT 1 FROM lawsuit_claims k WHERE k.sha = s.sha AND k.worker = ?)
        ORDER BY s.priority DESC, s.sha""", (now - TTL, worker, worker)).fetchall()
    return [r for r in rows if r[1] in _passed]


def claim(worker, n=8, _try=0):
    db = conn()
    now = time.time()
    sdb0 = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    # 2026-12-03 (the owner): an employer is not served to the Sonnet check until it has passed the Haiku 10x check (haiku_gate); stored Sonnet checks stay valid
    # 2026-12-02 (the owner): a sentence that fails another test is never shown to the checkers (claimable.py); picked BEFORE the write lock is taken
    import claimable
    _all = sonnet_candidates(db, worker, now)
    _ok = [r[0] for r in claimable.pick(sdb0, _all, n * 2)]
    sdb0.close()
    db.isolation_level = None
    db.execute('BEGIN IMMEDIATE')
    now = time.time()
    rows = db.execute("""
        SELECT s.sha, s.key, s.field, s.sentence FROM checked_sentences s
        WHERE (SELECT COUNT(DISTINCT c.worker) FROM lawsuit_checks c WHERE c.sha = s.sha AND c.model = 'sonnet')
            + (SELECT COUNT(DISTINCT k.worker) FROM lawsuit_claims k WHERE k.sha = s.sha AND k.at > ?) < 2
          AND NOT EXISTS (SELECT 1 FROM lawsuit_checks c WHERE c.sha = s.sha AND c.worker = ?)
          AND NOT EXISTS (SELECT 1 FROM lawsuit_claims k WHERE k.sha = s.sha AND k.worker = ?)
        AND s.sha IN (SELECT value FROM json_each(?)) ORDER BY s.priority DESC, s.sha LIMIT ?""", (now - TTL, worker, worker, json.dumps(_ok), n)).fetchall()
    # a stale claim of this worker (older than the TTL) is dropped by the INSERT OR REPLACE below
    if not rows:
        db.execute('COMMIT')
        if _ok and _try < 8:      # 2026-12-02: every picked candidate was claimed by a lane that got the lock first: pick again (16 lanes starting together reported NO MORE WORK with 6,000 sentences waiting)
            time.sleep(0.5 + (hash(worker) % 20) / 10)
            return claim(worker, n, _try + 1)
        return None
    sid = 'law-' + time.strftime('%Y%m%d-%H%M%S') + '-' + hashlib.sha256(f'{worker}{now}'.encode()).hexdigest()[:6]
    for sha, *_ in rows:
        db.execute('INSERT OR REPLACE INTO lawsuit_claims (sha, worker, sheet, at) VALUES (?,?,?,?)', (sha, worker, sid, now))
    db.execute('INSERT INTO lawsuit_sheets (id, worker, shas, made_at) VALUES (?,?,?,?)', (sid, worker, json.dumps([r[0] for r in rows]), now))
    db.execute('COMMIT')
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    blocks = []
    for sha, key, field, sentence in rows:
        name = (sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [key])[0]
        org = (sdb.execute('SELECT ai_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [''])[0]
        intro = ' '.join(L.split_sentences(org)[:2])[:400]
        src, _ = F.sources_of(sdb, key)
        byn = {int(a.get('n', 0)): a for a in src}
        cited = sorted({int(x) for g in L.CITATION.findall(sentence) for x in re.findall(r'\d+', g)})
        lines = [f'## {sha}', f'EMPLOYER: {name} (key: {key}; summary field: {field})', f'WHAT THE EMPLOYER IS (its own summary opens): {intro}', f'SENTENCE TO CHECK: {sentence}', 'CITED SOURCES:']
        for n_ in cited:
            a = byn.get(n_)
            if not a:
                lines.append(f'  [{n_}] (not among the stored sources)')
                continue
            lines.append(f'  [{n_}] {a.get("domain", "")} | {a.get("title", "")} | {a.get("url", "")} | {re.sub(chr(10), " ", (a.get("excerpt") or a.get("passage") or ""))[:900]}')
        if not cited:
            lines.append('  (the sentence cites no source)')
        other = related(sdb, key, sentence)
        if other:
            lines += ['OTHER LAWSUIT AND EVENT SENTENCES IN THIS EMPLOYER\'S SUMMARIES (look for a contradiction or the same matter told twice):', *other]
        # 2026-12-01: a sentence that has used its paid searches may only be checked with a cached query, which the sheet never showed, so every later checker was refused
        if db.execute('SELECT COUNT(*) FROM lawsuit_searches WHERE sha = ? AND cached = 0 AND cost > 0', (sha,)).fetchone()[0] >= MAX_PAID_PER_SENTENCE:
            lines.append('PAID SEARCHES USED UP: run exactly one of these earlier queries for this sentence, copied word for word (cached, free):')
            lines += [f'  QUERY: {q}' for (q,) in db.execute('SELECT DISTINCT query FROM lawsuit_searches WHERE sha = ? AND results > 0 ORDER BY id DESC LIMIT 2', (sha,))]
        blocks.append('\n'.join(lines) + '\n')
    sdb.close()
    L.WORK.mkdir(parents=True, exist_ok=True)
    path = L.WORK / f'{sid}.md'
    path.write_text('\n'.join(blocks))
    return {'sheet': sid, 'sheet_file': str(path), 'out_file': str(L.WORK / f'{sid}.jsonl'), 'count': len(rows)}


def file_sheet(sheet, path, model):
    if model != 'sonnet':
        raise SystemExit("only --model sonnet is accepted: lawsuit checks are done by Sonnet workers (the owner, 2026-11-09)")
    db = conn()
    row = db.execute('SELECT worker, shas FROM lawsuit_sheets WHERE id = ?', (sheet,)).fetchone()
    if not row:
        raise SystemExit(f'no such sheet {sheet}')
    worker, shas = row[0], set(json.loads(row[1]))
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
        p = []
        for f in ('applies', 'attributed', 'reputable', 'outcome_ok'):
            if not isinstance(v.get(f), bool):
                p.append(f'{f} must be true or false')
        ids = v.get('searches')
        searched = ids if isinstance(ids, list) else []
        if not searched or len(searched) > 6:
            p.append('searches: 1 to 6 searches you ran for this sentence, each {"query": "...", "urls": ["https://..."]}')
        elif all(isinstance(i, int) and not isinstance(i, bool) for i in searched):
            good = db.execute('SELECT COUNT(*) FROM lawsuit_searches WHERE id IN (%s) AND worker = ? AND sha = ? AND independent >= 1' % ','.join('?' * len(searched)), (*searched, worker, sha)).fetchone()[0]
            if good < 1:
                p.append('searches: none of those ids is YOUR logged search for THIS sentence that returned a result other than the sentence\'s own cited sources')
        else:
            sdb2 = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
            cur0 = db.execute('SELECT key, sentence FROM checked_sentences WHERE sha = ?', (sha,)).fetchone()
            cited = cited_urls(sdb2, cur0[0], cur0[1]) if cur0 else set()
            sdb2.close()
            independent = False
            for x in searched:
                if not (isinstance(x, dict) and isinstance(x.get('query'), str) and len(x['query'].strip()) >= 12 and isinstance(x.get('urls'), list) and x['urls'] and all(isinstance(u, str) and u.startswith('http') for u in x['urls'])):
                    p.append('each search needs a query (12+ characters) and the urls its results returned (as printed by WebSearch)')
                    break
                independent = independent or any(u not in cited for u in x['urls'])
            else:
                if not independent:
                    p.append('searches: at least one search result must be a source other than the sentence\'s own cited sources')
        note = re.sub(r'\s+', ' ', str(v.get('note', ''))).strip()
        if len(note) < 25:
            p.append('note: one line of at least 25 characters saying what you checked and found')
        if not p and not (v['applies'] and v['attributed'] and v['reputable'] and v['outcome_ok']) and len(note) < 40:
            p.append('a failing check needs a note of at least 40 characters saying which of the four failed and why')
        if p:
            bad.append((sha, p))
            continue
        cur = db.execute('SELECT key, field, sentence FROM checked_sentences WHERE sha = ?', (sha,)).fetchone()
        if not cur:
            bad.append((sha, ['this sentence is no longer in the summaries (it was edited): skipped']))
            continue
        with db:
            db.execute('INSERT OR IGNORE INTO lawsuit_checks (sha, key, field, sentence, worker, model, sheet, applies, attributed, reputable, note, at, search_ids, outcome_ok) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (sha, cur[0], cur[1], cur[2], worker, 'sonnet', sheet, int(v['applies']), int(v['attributed']), int(v['reputable']), note[:600], time.time(), json.dumps(searched), int(v['outcome_ok'])))
            db.execute('DELETE FROM lawsuit_claims WHERE sha = ? AND worker = ?', (sha, worker))
        stored += 1
        seen.add(sha)
    missing = [s for s in shas if s not in seen and db.execute('SELECT 1 FROM lawsuit_claims WHERE sha = ? AND worker = ?', (s, worker)).fetchone()]
    return {'stored': stored, 'bad': bad, 'missing': missing}


def release(sheet):
    db = conn()
    with db:
        db.execute('DELETE FROM lawsuit_claims WHERE sheet = ?', (sheet,))


TRANSCRIPTS = Path.home() / '.claude' / 'projects' / '-Users-8s-Documents-code-web-job-finder-super'
INDEX = HERE / 'lawsuit_transcripts.json'
NAME_RE = re.compile(r'You are (\S+?), a lawsuit checker')


def transcript_index():
    """{worker name: [transcript paths]} of the subagent transcripts of lean_lawsuits.js workers (indexed once per file)."""
    idx = json.loads(INDEX.read_text()) if INDEX.exists() else {'files': {}}
    files = idx['files']
    for path in TRANSCRIPTS.glob('*/subagents/workflows/*/agent-*.jsonl'):
        sp = str(path)
        if sp in files:
            continue
        try:
            head = path.open().read(12000)
        except Exception:
            continue
        m = NAME_RE.search(head)
        files[sp] = m.group(1) if m else ''
    INDEX.write_text(json.dumps(idx))
    out = {}
    for sp, name in files.items():
        if name:
            out.setdefault(name, []).append(sp)
    return out


def norm_q(q):
    return re.sub(r'\s+', ' ', q).strip().lower()


def read_transcript(path):
    """({normalised query: result text of a WebSearch that returned results}, set of models the agent ran on)."""
    uses, results, models = {}, {}, set()
    for line in open(path):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get('requestedModel'):
            models.add(d['requestedModel'])
        c = (d.get('message') or {}).get('content')
        if not isinstance(c, list):
            continue
        for b in c:
            if b.get('type') == 'tool_use' and b.get('name') == 'WebSearch':
                uses[b['id']] = (b.get('input') or {}).get('query', '')
            elif b.get('type') == 'tool_result' and b.get('tool_use_id') in uses:
                x = b.get('content')
                t = x if isinstance(x, str) else json.dumps(x)
                if 'Links:' in t and 'was not performed' not in t:
                    results[norm_q(uses[b['tool_use_id']])] = t
    return results, models


def audit():
    """Verifies every unaudited built-in-search check against its worker's own transcript. Returns (audited ok, failed, no transcript)."""
    db = conn()
    rows = db.execute("SELECT id, sha, worker, search_ids FROM lawsuit_checks WHERE model = 'sonnet' AND audited = 0 AND model_verified = 0").fetchall()
    idx = transcript_index()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    cache, ok, bad, missing = {}, 0, 0, 0
    for cid, sha, worker, ids in rows:
        try:
            searched = json.loads(ids)
        except Exception:
            continue
        if not searched or all(isinstance(i, int) for i in searched):
            continue            # the logged-command variant needs no transcript
        paths = idx.get(worker)
        if not paths:
            missing += 1
            continue
        res, models = {}, set()
        for sp in paths:
            if not Path(sp).exists():
                continue            # a transcript that was cleaned up cannot verify anything: the check stays unaudited
            if sp not in cache:
                cache[sp] = read_transcript(sp)
            res.update(cache[sp][0]); models |= cache[sp][1]
        if not models and not res:
            missing += 1
            continue
        cur = db.execute('SELECT key, sentence FROM checked_sentences WHERE sha = ?', (sha,)).fetchone()
        cited = cited_urls(sdb, cur[0], cur[1]) if cur else set()
        good, notes = False, []
        for x in searched:
            text = res.get(norm_q(x['query']))
            if not text:
                notes.append(f'query not found as a successful WebSearch in the transcript: {x["query"][:60]}')
                continue
            found = [u for u in x['urls'] if u in text]
            if found and any(u not in cited for u in found):
                good = True
        model_ok = bool(models) and all('sonnet' in m for m in models)
        if not model_ok:
            notes.append(f'transcript models: {sorted(models) or "none recorded"}')
        okk = good and model_ok
        with db:
            db.execute('UPDATE lawsuit_checks SET audited = ?, model_verified = ?, audit_note = ? WHERE id = ?', (1 if good else 0, 1 if model_ok else 0, '; '.join(notes)[:400], cid))
        ok += 1 if okk else 0
        bad += 0 if okk else 1
    sdb.close()
    return ok, bad, missing


def fails():
    db = conn()
    return db.execute("""SELECT key, field, sentence, GROUP_CONCAT(worker || ': ' || note, ' | ') FROM lawsuit_checks
                         WHERE (applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0) AND sha IN (SELECT sha FROM checked_sentences) GROUP BY sha""").fetchall()


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['scan']:
        print(scan(), 'lawsuit sentences')
    elif a[:1] == ['status']:
        print(json.dumps(counts()))
    elif a[:1] == ['gate']:
        p, g, w = haiku_gate()
        print(json.dumps({'employersPassedHaiku': len(p), 'employersGated': len(g), 'sentencesWaitingForHaiku': w}))
    elif a[:1] == ['claim']:
        r = claim(a[1], int(a[a.index('--n') + 1]) if '--n' in a else 8)
        print(json.dumps(r) if r else 'NO MORE WORK')
    elif a[:1] == ['search']:
        run_search(a[1], a[2], ' '.join(a[3:]))
    elif a[:1] == ['file']:
        r = file_sheet(a[1], a[2], a[a.index('--model') + 1] if '--model' in a else '')
        print(f"stored {r['stored']}, rejected {len(r['bad'])}, still unchecked {len(r['missing'])}")
        for k, p in r['bad']:
            print(f'  rejected {k}: {"; ".join(p)}')
    elif a[:1] == ['release']:
        release(a[1]); print('released')
    elif a[:1] == ['audit']:
        ok, bad, missing = audit()
        print(f'audited ok {ok}, failed {bad}, no transcript found {missing}')
    elif a[:1] == ['fails']:
        for k, f, s, why in fails():
            print(f'{k} [{f}] {s[:160]}\n   {why[:300]}')
    else:
        print(__doc__)
