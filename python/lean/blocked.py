"""Blocked slots (the owner, 2026-12-03: "make that a rule for all haiku & sonnet checks, not just the lawsuit ones. Any sentence that fails 3 times in a row gets marked as blocked and is removed, tests cannot fail a
summary for missing a blocked sentence").

A SLOT is one employer's evidence item [n]. Every distinct sentence that cites it and fails a Haiku or Sonnet check counts as ONE failed attempt (the stored check records keep the sentences a rewrite replaced). At
three failed attempts, with no standing sentence for the slot that has passed, the slot is BLOCKED:

  1. the failing sentences that still stand are dropped (vet.drop_direct, tool dropdead: no rule can refuse it),
  2. the slot is recorded in blocked_slots, and in serious_exempt and not_fileable, so no coverage check asks for it and no writer is sent to add it,
  3. python/lean/blocked_exempt.json lists the employers with a blocked slot: the go green word-floor check does not fail them for the length a blocked sentence leaves out,
  4. vet.admit refuses a NEW sentence that cites a blocked slot (blocked.cites_blocked).

Failures counted (a sentence that cites no [n] cannot be tied to a slot and is left to the other rules):
  lawsuit_failures        the Haiku checks of lawsuit, layoff, breach and death sentences (any objection)
  lawsuit_checks          the Sonnet checks of the same sentences (applies, attributed, reputable or outcome_ok false)
  negsweep_found          the negative-sentence sweep: a negative sentence with no named source or no date
  fixsweep_found          the personal-detail, wrong-entity and stale-tense sweeps: a confirmed problem (verdict yes)
  opensweep_found         the impact-opening sweep: an opening that does not say what the employer does
  errsweep_found          the error sweep: a quote that cites an [n]
  dropped_sentences       the Sonnet suit check: a sentence it judged wrong and the verifiers dropped (failure_kind dropsent)

    bash python/lean/dbc.sh py lean/lawsuit_haiku.py give-up [--dry]      # the one-shot (this module's run())
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lean_db as L  # noqa: E402

BLOCK_AFTER = 3
EXEMPT_FILE = HERE / 'blocked_exempt.json'
_CITE = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
COL = {'org': 'ai_summary', 'qol': 'employee_qol_summary', 'impact': 'ai_impact_summary'}


def cited(sentence):
    return {int(x) for g in _CITE.findall(sentence or '') for x in re.findall(r'\d+', g)}


def _ddl(db):
    db.execute('CREATE TABLE IF NOT EXISTS blocked_slots (key TEXT NOT NULL, n INTEGER NOT NULL, attempts INTEGER NOT NULL, reason TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (key, n))')
    db.execute('CREATE TABLE IF NOT EXISTS serious_exempt (key TEXT, n INTEGER, reason TEXT, at REAL, PRIMARY KEY (key, n))')
    db.execute('CREATE TABLE IF NOT EXISTS not_fileable (key TEXT, kind TEXT, n INTEGER, reason TEXT, sentence TEXT, worker TEXT, at REAL, PRIMARY KEY (key, kind, n))')


def _conn():
    db = sqlite3.connect(L.DB, timeout=120)
    db.execute('PRAGMA busy_timeout = 120000')
    return db


def blocked_of(key, db=None):
    """The set of blocked evidence numbers of one employer (also the 778 slots the lawsuit-only first run recorded in lawsuit_impossible)."""
    own = db is None
    db = db or sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    out = set()
    try:
        for t in ('blocked_slots', 'lawsuit_impossible'):
            try:
                out |= {n for (n,) in db.execute(f'SELECT n FROM {t} WHERE key = ?', (key,))}
            except sqlite3.OperationalError:
                pass
    finally:
        if own:
            db.close()
    return out


def cites_blocked(key, sentence):
    """The blocked numbers a (new) sentence cites; vet.admit refuses a sentence that cites one."""
    c = cited(sentence)
    return (blocked_of(key) & c) if c else set()


def _failures(db):
    """[(key, sentence)] one row per failing check record, from every Haiku and Sonnet check table."""
    out = []
    q = [
        'SELECT key, sentence FROM lawsuit_failures',
        'SELECT key, sentence FROM lawsuit_checks WHERE applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0',
        'SELECT key, sentence FROM negsweep_found WHERE negative = 1 AND (has_source = 0 OR date_state = "missing")',
        'SELECT key, sentence FROM fixsweep_found WHERE verdict = "yes"',
        'SELECT key, sentence FROM opensweep_found WHERE does = 0',
        'SELECT key, quote FROM errsweep_found',
        'SELECT key, sentence FROM dropped_sentences WHERE failure_kind = "dropsent"',      # the owner, 2026-12-05: the Sonnet suit check counts as a reviewer too (its wrong verdicts are dropped by vet.py dropsent)
        'SELECT f.key, f.sentence FROM haiku_flags f JOIN haiku_defend d ON d.sha = f.sha WHERE f.kind = "suit" AND d.status IN ("softened", "dropped")',      # the owner, 2026-12-09 (popup "give a sentence a certain number of strikes... at 3 strikes, dropped and exempted"): every sentence the one Haiku review flagged and its defender softened or dropped is a failed attempt (a sentence the defender KEPT passed); a softened rewrite is a new sentence on the same slot, so the loop reaches three
        'SELECT key, sentence FROM dropped_sentences WHERE failure_kind LIKE "haikucheck%"',      # the same review's defender drops
    ]
    for s in q:
        try:
            out += db.execute(s).fetchall()
        except sqlite3.OperationalError:
            pass
    return out


STRIKES = 3      # the owner, 2026-12-17 (chat, confirmed with the scale shown: 5,613 sources, 5,344 sentences, 4,184 employers): "any citation that gets 3 strikes against it should be marked relevant = no" (2026-12-05 it was 5)
# the owner, 2026-12-05 ("every time a sentence fails a sonnet or haiku check, log a strike against all its sources; any source that has 3 strikes is treated as 'not relevant'"): one strike per failed check, against EVERY source the sentence cites.
STRIKE_QUERIES = [
    ('lf', 'SELECT rowid, key, sentence FROM lawsuit_failures WHERE rowid > ?'),      # a failing Haiku lawsuit / event check
    ('lc', 'SELECT rowid, key, sentence FROM lawsuit_checks WHERE rowid > ? AND (applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0)'),      # a failing Sonnet lawsuit / event check
    ('ns', 'SELECT rowid, key, sentence FROM negsweep_found WHERE rowid > ? AND negative = 1 AND (has_source = 0 OR date_state = "missing")'),      # the negative-sentence Haiku sweep
    ('fx', 'SELECT rowid, key, sentence FROM fixsweep_found WHERE rowid > ? AND verdict = "yes"'),      # the personal-detail / entity / stale Haiku sweeps
    ('os', 'SELECT rowid, key, sentence FROM opensweep_found WHERE rowid > ? AND does = 0'),      # the impact-opening Haiku sweep
    ('es', 'SELECT rowid, key, quote FROM errsweep_found WHERE rowid > ?'),      # the Haiku error sweep
    ('sc', 'SELECT rowid, key, sentence FROM dropped_sentences WHERE rowid > ? AND failure_kind = "dropsent"'),      # the Sonnet suit check (its wrong verdicts are dropped by vet.py dropsent)
    ('hc', 'SELECT rowid, key, sentence FROM haiku_flags WHERE rowid > ? AND kind = "suit"'),      # the one Haiku review of the summaries (python/lean/suitcheck.py, the owner 2026-12-07): every flag of a sentence
]


def _strike_ddl(db):
    db.execute('CREATE TABLE IF NOT EXISTS check_strikes (key TEXT NOT NULL, n INTEGER NOT NULL, ref TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (key, n, ref))')
    db.execute('CREATE TABLE IF NOT EXISTS check_strike_marks (code TEXT PRIMARY KEY, last_rowid INTEGER NOT NULL)')


def strikes_pending(db):
    """How many failed-check records are not yet logged as strikes (rows past each ledger's watermark)."""
    _strike_ddl(db)
    marks = dict(db.execute('SELECT code, last_rowid FROM check_strike_marks').fetchall())
    n = 0
    for code, sql in STRIKE_QUERIES:
        try:
            n += len(db.execute(sql.replace('SELECT rowid, key, ' + ('quote' if code == 'es' else 'sentence'), 'SELECT rowid'), (marks.get(code, 0),)).fetchall())
        except sqlite3.OperationalError:
            pass
    return n


def log_strikes(db):
    """Log one strike against every source cited by each failed Sonnet or Haiku check not logged yet (idempotent: the row is (employer, source n, check reference); a watermark per check table keeps it incremental). Returns how many strikes were added."""
    _strike_ddl(db)
    marks = dict(db.execute('SELECT code, last_rowid FROM check_strike_marks').fetchall())
    now, added = time.time(), 0
    with db:
        for code, sql in STRIKE_QUERIES:
            last = marks.get(code, 0)
            try:
                rows = db.execute(sql, (last,)).fetchall()
            except sqlite3.OperationalError:
                continue
            batch = []
            for rid, key, sentence in rows:
                last = max(last, rid)
                for n in cited(sentence):
                    batch.append((key, n, f'{code}:{rid}', now))
            before = db.total_changes
            db.executemany('INSERT OR IGNORE INTO check_strikes (key, n, ref, at) VALUES (?,?,?,?)', batch)
            added += db.total_changes - before
            db.execute('INSERT OR REPLACE INTO check_strike_marks (code, last_rowid) VALUES (?,?)', (code, last))
    return added


def struck_sources(db):
    """{(key, n)} sources with STRIKES or more strikes."""
    _strike_ddl(db)
    return {(k, n) for k, n in db.execute('SELECT key, n FROM check_strikes GROUP BY key, n HAVING COUNT(*) >= ?', (STRIKES,))}


def mark_not_relevant(db, strikes=False):
    """The owner, 2026-12-05: the sources that drive a blocked sentence are marked 'not relevant' (item_ratings match 0 under the current judge rubric, sheet 'blocked:...'), so the coverage checks, the writers' sheets and the dead-source rule skip them. A slot is only blocked when no standing sentence citing it has passed, so no passing sentence loses a source. Idempotent; returns how many sources were newly marked."""
    import judge_rubric as JR
    ver, h = JR.current()
    slots = set(struck_sources(db)) if strikes else set()      # the strike ledger: three strikes -> not relevant (only when asked: run --strikes)
    for t in ('blocked_slots', 'lawsuit_impossible'):
        try:
            slots |= {(k, n) for k, n in db.execute(f'SELECT key, n FROM {t}')}
        except sqlite3.OperationalError:
            pass
    have = {(k, n) for k, n in db.execute('SELECT key, n FROM item_ratings WHERE rhash = ? AND match = 0', (h,))}
    now, marked = time.time(), 0
    with db:
        for k, n in sorted(slots - have):
            db.execute('INSERT OR REPLACE INTO item_ratings (key, n, match, importance, critical, rubric, rhash, at, sheet) VALUES (?,?,?,?,?,?,?,?,?)', (k, n, 0, None, 0, ver, h, now, 'blocked:' + str(n)))
            marked += 1
    return marked


def decide_slots(attempts, clean, done):
    """The three-strikes decision, pure (no database): a slot is blocked when BLOCK_AFTER distinct failed sentences cite it, no standing sentence of it passed (`clean`) and it is not blocked already (`done`)."""
    return sorted(s for s, texts in attempts.items() if len(texts) >= BLOCK_AFTER and s not in clean and s not in done)


def rule_selftest():
    """Fixtures for the three-strikes decision (go green step 4, the owner 2026-12-05). Returns how many fixtures decide wrongly (0 = right)."""
    k = 'selftest-employer'
    three = {(k, 1): {f'failed {i}' for i in range(BLOCK_AFTER)}}
    two = {(k, 2): {f'failed {i}' for i in range(BLOCK_AFTER - 1)}}
    cases = [
        (decide_slots(three, set(), set()) == [(k, 1)], f'{BLOCK_AFTER} failed sentences block the source'),
        (decide_slots(two, set(), set()) == [], f'{BLOCK_AFTER - 1} failed sentences do not block the source'),
        (decide_slots(three, {(k, 1)}, set()) == [], 'a standing sentence that passed clears the source'),
        (decide_slots(three, set(), {(k, 1)}) == [], 'a source already blocked is not blocked again'),
        (decide_slots({(k, 3): {f'failed {i}' for i in range(BLOCK_AFTER + 2)}}, set(), set()) == [(k, 3)], 'more failures than the limit still block once'),
    ]
    bad = [why for ok, why in cases if not ok]
    if bad:
        print('three-strikes fixtures wrong: ' + '; '.join(bad), file=sys.stderr)
    return len(bad)


def run(apply=True, strikes=False, only=None, nodrop=False):
    import vet as V
    db = _conn()
    _ddl(db)
    if apply:
        try:
            log_strikes(db)
            _m = mark_not_relevant(db, strikes)
        except Exception as e:      # never block the rule on the marking
            _m = f"marking failed: {e}"
    done = {(k, n) for k, n in db.execute('SELECT key, n FROM blocked_slots')}
    try:
        done |= {(k, n) for k, n in db.execute('SELECT key, n FROM lawsuit_impossible')}
    except sqlite3.OperationalError:
        pass
    attempts, failing_text = {}, {}
    for key, sentence in _failures(db):
        t = (sentence or '').strip()
        if not t:
            continue
        failing_text.setdefault(key, set()).add(t)
        cs = cited(t)
        if len(cs) == 1:      # only a sentence resting on ONE source ties its failure to that source; a many-source sentence says nothing about any one of them
            attempts.setdefault((key, next(iter(cs))), set()).add(t)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        # the sentences standing now: a slot with a standing sentence that no check failed has passed ("in a row" is broken)
        standing, clean = {}, set()
        for key, o, q, i in sdb.execute('SELECT employer_key, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache'):
            sents = {}
            for field, text in (('org', o), ('qol', q), ('impact', i)):
                for p in re.split(r'(?<=\]\.)\s+', text or ''):
                    p = p.strip()
                    if p:
                        sents.setdefault(key, []).append((field, p))
            standing[key] = sents.get(key, [])
        for key, lst in standing.items():
            bad = failing_text.get(key, set())
            for _f, p in lst:
                if p not in bad:
                    clean |= {(key, n) for n in cited(p)}
        slots = decide_slots(attempts, clean, done)
        if only is not None:      # --only FILE (the owner, 2026-12-09): block just these (key, n) slots; the older pending slots wait for their own decision
            _only = {(k_, int(n_)) for k_, n_ in only}
            slots = [s_ for s_ in slots if s_ in _only]
        out = {'slots': [f'{k} [{n}] ({len(attempts[(k, n)])} failed)' for k, n in slots], 'dropped': 0, 'markedNotRelevant': _m if apply else None}
        if not apply or not slots:
            return out
        slotset = set(slots)
        drop = {}
        for key, lst in standing.items():
            bad = failing_text.get(key, set())
            for field, p in lst:
                if p in bad and any((key, n) in slotset for n in cited(p)):
                    drop.setdefault(key, {}).setdefault(field, set()).add(p)
        for key, fields in ({} if nodrop else drop).items():      # --no-drop (the owner, 2026-12-09: "the goal isn't to drop sentences, the goal is to exempt floors, openers, and evidence"): record the slots and exempt the employers, leave every sentence standing
            new = {}
            for field, sents in fields.items():
                text = (sdb.execute(f'SELECT {COL[field]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone() or [''])[0] or ''
                parts = re.split(r'(?<=\]\.)\s+', text)
                kept = [p for p in parts if p.strip() not in sents]
                if len(kept) < len(parts):
                    new[field] = ' '.join(kept)
                    out['dropped'] += len(parts) - len(kept)
            if new:
                V.drop_direct(key, new, sdb, "blocked", {(f_, s_): ("blocked_slot", "cites a blocked evidence slot") for f_, ss_ in fields.items() for s_ in ss_})
    finally:
        sdb.close()
    now = time.time()
    why = f'the owner 2026-12-03: {BLOCK_AFTER} failed sentences for this source in a row; blocked'
    with db:
        for key, n in slots:
            db.execute('INSERT OR REPLACE INTO blocked_slots (key, n, attempts, reason, at) VALUES (?,?,?,?,?)', (key, n, len(attempts[(key, n)]), why, now))
            db.execute('INSERT OR REPLACE INTO serious_exempt (key, n, reason, at) VALUES (?,?,?,?)', (key, n, why, now))
            for kind in ('impact', 'staff', 'rating'):
                db.execute('INSERT OR REPLACE INTO not_fileable (key, kind, n, reason, sentence, worker, at) VALUES (?,?,?,?,?,?,?)', (key, kind, n, 'other', why, 'blocked', now))
    try:
        out["markedNotRelevant"] = (_m if isinstance(_m, int) else 0) + mark_not_relevant(db, strikes)
    except Exception:
        pass
    write_exempt_file(db)
    db.close()
    return out


def write_exempt_file(db=None):
    own = db is None
    db = db or _conn()
    keys = set()
    for t in ('blocked_slots', 'lawsuit_impossible'):
        try:
            keys |= {k for (k,) in db.execute(f'SELECT DISTINCT key FROM {t}')}
        except sqlite3.OperationalError:
            pass
    EXEMPT_FILE.write_text(json.dumps({'_': 'Employers with a blocked slot (blocked.py, the owner 2026-12-03): the word-floor check does not fail them. Written by blocked.run; never edit by hand.', 'keys': sorted(keys)}))
    if own:
        db.close()
    return len(keys)


def audit():
    """The three-strikes rule, verified (go green step 4; the owner, 2026-12-05: "every time a sentence fails a sonnet or haiku check, log a strike against all its sources; any source that has 3 strikes is treated as 'not relevant'").
    Problems (all must be 0): unlogged = failed-check records with no strike logged yet; struck_not_marked = sources with 3+ strikes still rated relevant (item_ratings match 1 or unrated under the current judge rubric);
    standing_sentences = summary sentences that still cite a source with 3+ strikes or a blocked slot (the not-relevant pull removes them); and for the older blocked-slot rule: unblocked / not_exempt / not_unfileable."""
    import judge_rubric as JR
    db = _conn()
    _ddl(db)
    _strike_ddl(db)
    ver, h = JR.current()
    dry = run(apply=False)
    struck = struck_sources(db)
    blocked = set()
    for t in ('blocked_slots', 'lawsuit_impossible'):
        try:
            blocked |= {(k, n) for k, n in db.execute(f'SELECT key, n FROM {t}')}
        except sqlite3.OperationalError:
            pass
    allslots = struck | blocked
    norel = {(k, n) for k, n in db.execute('SELECT key, n FROM item_ratings WHERE rhash = ? AND match = 0', (h,))}
    ex = {(k, n) for k, n in db.execute('SELECT key, n FROM serious_exempt')}
    nf = {}
    for k, kind, n in db.execute('SELECT key, kind, n FROM not_fileable'):
        nf.setdefault((k, n), set()).add(kind)
    problems = {
        'unlogged': strikes_pending(db),
        'struck_not_marked': len(struck - norel),
    }
    info = {      # the older 3-failed-sentences rule (2026-12-03), superseded by the 5-strike rule (owner, 2026-12-05): reported, not a failure
        'unblocked_3_sentence_rule': len(dry['slots']),
        'not_exempt': len(blocked - ex),
        'not_unfileable': sum(1 for s in blocked if not {'impact', 'staff', 'rating'} <= nf.get(s, set())),
    }
    examples = [f'a failed check is not logged as a strike yet ({problems["unlogged"]} records)'] if problems['unlogged'] else []
    examples += [f'a source with 3 or more strikes is still rated relevant: {k} [{n}]' for k, n in sorted(struck - norel)[:3]]
    standing = 0
    by_key = {}
    for k, n in allslots:
        by_key.setdefault(k, set()).add(n)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        for key, o, q, i in sdb.execute('SELECT employer_key, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache'):
            bn = by_key.get(key)
            if not bn:
                continue
            for text in (o, q, i):
                for p in re.split(r'(?<=\]\.)\s+', text or ''):
                    if cited(p) & bn:
                        standing += 1
                        if standing <= 2:
                            examples.append(f'a standing sentence cites a not-relevant source: {key}: {p[:100]}')
    finally:
        sdb.close()
    problems['standing_sentences'] = standing
    db.close()
    return {'problems': problems, 'info': info, 'examples': examples, 'blocked': len(blocked), 'struck': len(struck)}


def strikes_report():
    """Fills the strike ledger and reports what marking would do, without marking: sources with 3+ strikes, how many are not yet marked not relevant, and how many standing sentences cite those."""
    import judge_rubric as JR
    db = _conn()
    added = log_strikes(db)
    ver, h = JR.current()
    struck = struck_sources(db)
    marked = {(k, n) for k, n in db.execute('SELECT key, n FROM item_ratings WHERE rhash = ? AND match = 0', (h,))}
    new = struck - marked
    by_key = {}
    for k, n in new:
        by_key.setdefault(k, set()).add(n)
    standing = 0
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    try:
        for key, o, q, i in sdb.execute('SELECT employer_key, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache'):
            bn = by_key.get(key)
            if bn:
                for text in (o, q, i):
                    standing += sum(1 for p in re.split(r'(?<=\]\.)\s+', text or '') if cited(p) & bn)
    finally:
        sdb.close()
    by_code = {}
    for (ref,) in db.execute('SELECT ref FROM check_strikes'):
        by_code[ref.split(':')[0]] = by_code.get(ref.split(':')[0], 0) + 1
    out = {'strikesAdded': added, 'strikesByReviewer': by_code, 'sourcesWith5Strikes': len(struck), 'notYetMarked': len(new), 'employersAffected': len(by_key), 'standingSentencesCitingThem': standing}
    db.close()
    return out


if __name__ == '__main__':
    _a = sys.argv[1:]
    if _a[:1] == ['audit']:
        print(json.dumps(audit()))
    elif _a[:1] == ['strikes-report']:
        print(json.dumps(strikes_report()))
    elif _a[:1] == ['run']:
        print(json.dumps(run(apply='--dry' not in _a, strikes='--strikes' in _a, only=(json.loads(Path(_a[_a.index('--only') + 1]).read_text()) if '--only' in _a else None), nodrop='--no-drop' in _a)))
    elif _a[:1] == ['log']:
        _d = _conn()
        print(json.dumps({'strikesAdded': log_strikes(_d)}))
    else:
        print('usage: blocked.py audit|run [--dry]')
