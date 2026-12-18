"""The error queue (the owner, 2026-12-03: "Write lawsuit or some such -> it's flagged by a haiku as a problem -> it gets dropped & added to the error queue so that it can be inspected to extract a new rule -> a new
rule is created -> the new rule now fails any future submissions with the same error").

Every sentence a go green pull drops for breaking a rule is written to lean.sqlite `dropped_sentences` at drop time (vet.record_drops, called by vet.drop_direct and vet.autodrop_dead, so every drop path is covered:
violations, the style pull, blocked, pull-dead, pull-uncited, the reference and people-names pulls, the lawsuit and negative-article drops; the exact-duplicate dedupe pass is not one). The table is an audit ledger: it is
never trimmed. Go green step 4 fails while any row is unreviewed. A reader (the main session, or the Haiku rule-writers it spawns: Haiku only, the owner 2026-12-07) inspects the rows, writes a rule so the same error is refused in future, and marks them:

    bash python/lean/dbc.sh py lean/dropped_queue.py list [--kind K] [--n N]       # unreviewed rows grouped by failure kind, counts + N examples each (default 5), oldest first
    bash python/lean/dbc.sh py lean/dropped_queue.py mark ID,ID,5-9 RULE [--note TEXT~WITH~TILDES]
        RULE must exist (a style_rules finding, a lawsuit_rules rule, a rule_book id, a cleanup kind, or case_log_parties) and re-running it on the stored sentence (in a scratch summary) must flag it, else refused.
        Marking also marks the matching lawsuit_failures rows (same sha) reviewed with the rule.
    bash python/lean/dbc.sh py lean/dropped_queue.py norule ID,ID REASON [TEXT~WITH~TILDES]     # REASON: judgement_only | source_dependent | too_rare | rule_would_fail_golden | other (other needs text)
    bash python/lean/dbc.sh py lean/dropped_queue.py audit [--json]                 # what go green step 4 reads (counts by kind + 6 examples)
    bash python/lean/dbc.sh py lean/dropped_queue.py backfill-queue                 # ONE-SHOT: lawsuit_failures rows whose sentence no longer stands enter the queue (keeps their reviewed / rule)
    bash python/lean/dbc.sh py lean/dropped_queue.py backfill-queue [--full]   # ALSO every failed Sonnet check and Haiku sweep failure (negsweep, fixsweep, opensweep, errsweep quotes with an [n], factcheck corrections): one row per (key, sentence), kinds joined with '+', column `standing`
    bash python/lean/dbc.sh py lean/dropped_queue.py sweep [--dry] [--budget S]   # re-runs EVERY current rule on each unreviewed row and marks the ones a rule flags reviewed with that rule (they leave the queue); audit runs it first
    bash python/lean/dbc.sh py lean/dropped_queue.py norule-kind KIND REASON TEXT~WITH~TILDES [--standing 0|1|any]   # one recorded reason for a whole group (primary failure kind) you READ; REASON as norule, TEXT 20+ characters
    bash python/lean/dbc.sh py lean/dropped_queue.py resubmit-audit [--budget S] [--limit N] [--out FILE]   # counts by class and failure kind; --out writes the whole JSON (failRows: the FAILS rows) to FILE and prints its path
    bash python/lean/dbc.sh py lean/dropped_queue.py renote ID,ID REASON TEXT~WITH~TILDES     # corrects a wrongly recorded norule reason of REVIEWED rows (old mark kept in the note)
    bash python/lean/dbc.sh py lean/dropped_queue.py norule-fails FILE REASON TEXT~WITH~TILDES [--rule R] [--kindrx RX] [--skiprx RX]   # re-records the REVIEWED rows an audit FILE lists as FAILS as norule (old mark kept in the note); sample the group first
    bash python/lean/dbc.sh py lean/dropped_queue.py parity                     # failed check records per table with no queue row (go green step 4 asserts none)
    bash python/lean/dbc.sh py lean/dropped_queue.py selftest
A rule that needs several sentences (samematter, headcount conflicts) cannot be re-run on one sentence: record it with norule ... other and say which rule catches it."""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
SWEEP_BUDGET = 120      # seconds the audit's rule-coverage sweep may take per call (rows swept under the current rules code are skipped; the rest waits for the next call)
NORULE_REASONS = ('judgement_only', 'source_dependent', 'too_rare', 'rule_would_fail_golden', 'other')


def _path():
    import vet
    import lean_db as L
    return str(vet.DROPPED_DB or L.DB)


def conn():
    import vet
    c = sqlite3.connect(_path(), timeout=120)
    c.execute('PRAGMA busy_timeout=120000')
    vet.dropped_ddl(c)
    return c


def parse_ids(text):
    out = []
    for part in re.split(r'[,~]', text or ''):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r'(\d+)-(\d+)', part)
        if m:
            out += list(range(int(m.group(1)), int(m.group(2)) + 1))
        elif part.isdigit():
            out.append(int(part))
        else:
            raise SystemExit(f'not an id: {part!r}')
    return out


def audit(examples=6, prepare=True):
    """What go green step 4 reads. With `prepare` (the default) it first brings the queue up to date (the owner, 2026-12-03): every failed Haiku / Sonnet check record enters it (backfill_checks, incremental), the
    rule-coverage sweep clears the rows an existing rule already flags (a newly added rule clears its rows by itself; bounded by SWEEP_BUDGET and the rules-code hash), and `parityMissing` counts the failed check
    records (per table) that still have no row."""
    prep = {}
    if prepare:
        try:
            prep['backfill'] = backfill_checks()
            prep['byName'] = close_by_name()
            prep['sweep'] = sweep(budget=SWEEP_BUDGET)
        except Exception as e:
            prep['error'] = str(e)[:200]
    c = conn()
    total = c.execute('SELECT COUNT(*) FROM dropped_sentences').fetchone()[0]
    rows = c.execute('SELECT rowid AS id, key, field, failure_kind, dropped_by, sentence, failure_note, standing FROM dropped_sentences WHERE reviewed = 0 ORDER BY dropped_at, rowid').fetchall()
    by_kind = {}
    for r in rows:
        k = (r[3] or '').split('+')[0]
        by_kind[k] = by_kind.get(k, 0) + 1
    c.close()
    try:
        pm = parity() if prepare else {}
    except Exception as e:
        pm = {'parity_error': str(e)[:100]}
    return {'total': total, 'unreviewed': len(rows), 'unreviewedStanding': sum(1 for r in rows if r[7]), 'byKind': dict(sorted(by_kind.items(), key=lambda x: -x[1])), 'parityMissing': pm, 'prepared': prep,
            'examples': [f'#{r[0]} {r[1]} [{r[2]}; {r[3]}; by {r[4]}{"; STANDING" if r[7] else ""}]: {r[5][:150]}' + (f' (note: {r[6][:100]})' if r[6] else '') for r in rows[:examples]]}


def listing(kind=None, n=5):
    c = conn()
    q = 'SELECT rowid AS id, key, field, failure_kind, dropped_by, sentence, failure_note, dropped_at, standing FROM dropped_sentences WHERE reviewed = 0' + (" AND (failure_kind = ? OR failure_kind LIKE ? || '+%')" if kind else '') + ' ORDER BY dropped_at, rowid'
    rows = c.execute(q, ([kind, kind] if kind else [])).fetchall()
    c.close()
    groups = {}
    for r in rows:
        groups.setdefault((r[3] or '').split('+')[0], []).append(r)
    lines = [f'{len(rows)} unreviewed dropped sentences in {len(groups)} failure kinds (oldest first)']
    for k, rs in sorted(groups.items(), key=lambda x: -len(x[1])):
        lines.append(f'\n== {k}: {len(rs)} ==')
        for r in rs[:n]:
            lines.append(f'  #{r[0]} {r[1]} [{r[2]}] dropped by {r[4]} {time.strftime("%Y-%m-%d", time.localtime(r[7] or 0))}{" STANDING (still in a summary)" if r[8] else ""} kinds={r[3]}\n    {r[5][:400]}' + (f'\n    note: {r[6][:300]}' if r[6] else ''))
    return '\n'.join(lines)


def _rule_literal(rule):
    rx = re.compile(r'[\'"]' + re.escape(rule) + r'[\'"]')
    for f in HERE.glob('*.py'):
        if f.name.endswith('_old.py') or f.name == 'dropped_queue.py':
            continue
        try:
            if rx.search(f.read_text()):
                return True
        except OSError:
            continue
    return False


def rule_check(rule, key, field, sentence, sha=None):
    """(known, fires, why): does `rule` exist, and does re-running it on this sentence (placed alone in a scratch summary) flag it. The functions are the ones the audits run."""
    import lean_db as L
    known = fires = False
    why = []
    try:
        import lawsuit_rules as LR
        if rule in LR.MESSAGES:
            known = True
            import style_rules as SR
            src = SR.sources_of(key)
            if rule in LR.rules_for(sentence, src, SR._name_of(key) or None):
                fires = True
    except Exception as e:
        why.append(f'lawsuit rule check failed: {str(e)[:80]}')
    if rule == 'case_log_parties':
        known = True
        try:
            import lawsuit_haiku as LH
            if sha and sha in LH.case_not_employer_shas():
                fires = True
            elif sha:
                c = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
                fires = bool(c.execute('SELECT 1 FROM lawsuit_cases WHERE sha = ? AND employer_in_parties = 0', (sha,)).fetchone())
                c.close()
        except Exception as e:
            why.append(f'case log check failed: {str(e)[:80]}')
    try:
        import rule_book as RB
        if any(i == rule for i, _k, _rx in RB.RULES):
            known = True
            if rule in RB.hits(sentence):
                fires = True
    except Exception as e:
        why.append(f'rule book check failed: {str(e)[:80]}')
    try:
        import cleanup as C
        if rule in ('method', 'unhelpful', 'definitive', 'reference', 'rulebook', 'unattributed', 'uncited', 'repeat', 'negdate', 'reviewdate', 'reviewfmt', 'wrongrating'):
            known = True
            if rule in C.kinds_of(sentence, set(), None, '', False):
                fires = True
    except Exception as e:
        why.append(f'cleanup kind check failed: {str(e)[:80]}')
    try:
        import style_rules as SR
        if _rule_literal(rule) or rule in ('samematter',):
            texts = {'org': '', 'impact': '', 'qol': ''}
            texts[field if field in texts else 'org'] = sentence
            try:
                loc = SR._locales().get(key, 'us')
            except Exception:
                loc = 'us'
            f = SR.findings(texts, loc, SR.sources_of(key), SR._name_of(key), key)
            if rule in f and any(isinstance(x, (tuple, list)) and len(x) >= 2 and x[1] == sentence for x in f[rule]):
                known = fires = True
            elif rule in f:
                known = True
                fires = bool(f[rule])
            else:
                known = known or rule in SR.__dict__.get('UNPULLED', ()) or _rule_literal(rule)
    except Exception as e:
        why.append(f'style rule check failed: {str(e)[:80]}')
    return known, fires, '; '.join(why)


def mark(ids, rule, note=''):
    rule = rule.replace('~', ' ').strip()
    note = note.replace('~', ' ').strip()
    c = conn()
    done, refused = 0, []
    gated = {}      # the golden gate (the owner, 2026-12-03): a rule that fails a golden summary is refused and flagged for a double check; one gate run per rule
    for i in ids:
        r = c.execute('SELECT key, field, sentence, sha, reviewed FROM dropped_sentences WHERE rowid = ?', (i,)).fetchone()
        if not r:
            refused.append(f'#{i}: no such row')
            continue
        key, field, sentence, sha, rev = r
        known, fires, why = rule_check(rule, key, field, sentence, sha)
        if not known:
            refused.append(f'#{i}: rule {rule!r} does not exist (a style_rules finding, a lawsuit_rules rule, a rule_book id, a cleanup kind or case_log_parties)' + (f' [{why}]' if why else ''))
            continue
        if not fires:
            refused.append(f'#{i}: rule {rule!r} does not flag this sentence when re-run on it; write the rule so it does (or use norule with a reason): {sentence[:120]}' + (f' [{why}]' if why else ''))
            continue
        if rule not in gated:
            try:
                import golden as G
                g = G.gate([rule])
                gated[rule] = G.refusal(g, rule) if (g['failing'] or g.get('broad')) else ''
            except Exception as e:      # a bug in the gate never blocks the queue (it logs and admits)
                gated[rule] = ''
                print(f'golden gate could not run: {str(e)[:100]}', file=sys.stderr)
        if gated[rule]:
            refused.append(f'#{i}: ' + gated[rule])
            continue
        now = time.time()
        with c:
            c.execute('UPDATE dropped_sentences SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE rowid = ?', (rule, note[:600], now, i))
            try:      # the existing lawsuit_failures flow keeps working: the same sentence's failures are reviewed too
                c.execute('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ? AND reviewed = 0', (rule, (note or 'error queue: ' + rule)[:600], now, sha))
            except sqlite3.Error:
                pass
        done += 1
    c.close()
    return {'marked': done, 'refused': refused}


def norule(ids, reason, text=''):
    reason = reason.strip()
    text = text.replace('~', ' ').strip()
    if reason not in NORULE_REASONS:
        raise SystemExit(f'reason must be one of: {", ".join(NORULE_REASONS)}')
    if reason == 'other' and len(text) < 20:
        raise SystemExit("reason 'other' needs a text of at least 20 characters")
    c = conn()
    done = 0
    with c:
        for i in ids:
            r = c.execute('SELECT sha FROM dropped_sentences WHERE rowid = ? AND reviewed = 0', (i,)).fetchone()
            if not r:
                continue
            now = time.time()
            c.execute('UPDATE dropped_sentences SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE rowid = ?', ('norule:' + reason, text[:600], now, i))
            try:
                c.execute('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ? AND reviewed = 0', ('norule:' + reason, (text or 'error queue: no reliable rule (' + reason + ')')[:600], now, r[0]))
            except sqlite3.Error:
                pass
            done += 1
    c.close()
    return {'recorded': done}


def norule_kind(kind, reason, text, standing='any'):
    """Records a norule reason for every UNREVIEWED row whose primary failure kind is `kind` (after the group was read: sample it with `list --kind`). standing: 0 | 1 | any."""
    reason = reason.strip()
    text = text.replace('~', ' ').strip()
    if reason not in NORULE_REASONS:
        raise SystemExit(f'reason must be one of: {", ".join(NORULE_REASONS)}')
    if len(text) < 20:
        raise SystemExit('a group norule needs a text of at least 20 characters saying what was read and why no rule can decide it')
    c = conn()
    q = ("SELECT rowid, sha FROM dropped_sentences WHERE reviewed = 0 AND (failure_kind LIKE ?)" if '%' in kind else "SELECT rowid, sha FROM dropped_sentences WHERE reviewed = 0 AND (failure_kind = ? OR failure_kind LIKE ? || '+%')") + ('' if standing == 'any' else f' AND standing = {1 if standing == "1" else 0}')
    rows = c.execute(q, ((kind,) if '%' in kind else (kind, kind))).fetchall()      # a kind containing % is a LIKE pattern on the whole failure_kind (primary kind first: errsweep:%repeat%)
    now = time.time()
    with c:
        for rid, sha in rows:
            c.execute('UPDATE dropped_sentences SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE rowid = ?', ('norule:' + reason, text[:600], now, rid))
        try:
            c.executemany('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ? AND reviewed = 0', [('norule:' + reason, text[:600], now, sha) for _r, sha in rows if sha])
        except sqlite3.Error:
            pass
    c.close()
    return {'recorded': len(rows), 'kind': kind, 'reason': reason}


def renote(ids, reason, text):
    """Corrects the recorded reason of REVIEWED norule rows a reader recorded wrongly (2026-12-08: a test note, one shared note for a whole file); the old mark is kept in the note. Also re-records a row marked with a rule that the door no longer applies to it (resubmit-audit FAILS: a Haiku verdict name such as haikucheck is not a rule); the old mark is kept."""
    reason = reason.strip()
    text = text.replace('~', ' ').strip()
    if reason not in NORULE_REASONS:
        raise SystemExit(f'reason must be one of: {", ".join(NORULE_REASONS)}')
    if len(text) < 20:
        raise SystemExit('a corrected note needs a text of at least 20 characters')
    c = conn()
    done, now = 0, time.time()
    with c:
        for i in ids:
            r = c.execute('SELECT rule, review_note FROM dropped_sentences WHERE rowid = ? AND reviewed = 1', (i,)).fetchone()
            if not r:
                continue
            c.execute('UPDATE dropped_sentences SET rule = ?, review_note = ?, reviewed_at = ? WHERE rowid = ?', ('norule:' + reason, (text + f' [corrected; was {r[0]}: {(r[1] or "")[:120]}]')[:600], now, i))
            done += 1
    c.close()
    return {'corrected': done}


def norule_fails(path, reason, text, rule=None, kindrx=None, skiprx=None):
    """Re-records, as norule, the already REVIEWED rows an audit (resubmit-audit --out FILE) lists as FAILS (the door admits the sentence, and the rule that closed it was rejected or narrowed since). Only rows whose stored mark is --rule (when given), whose failure kind
    matches --kindrx and not --skiprx are touched; the old mark is kept in the note. Read the group first (sample it); an unreviewed row is never touched here (use norule / norule-kind)."""
    reason = reason.strip()
    text = text.replace('~', ' ').strip()
    if reason not in NORULE_REASONS:
        raise SystemExit(f'reason must be one of: {", ".join(NORULE_REASONS)}')
    if len(text) < 20:
        raise SystemExit('a group norule needs a text of at least 20 characters saying what was read and why')
    rows = json.loads(Path(path).read_text()).get('failRows', [])
    c = conn()
    c.execute('PRAGMA busy_timeout=4000')
    done, now = 0, time.time()
    if True:      # one short transaction per row: the database is busy with the writers' pools, a long one starves (database is locked after 120 s)
        for x in rows:
            if rule and x.get('rule') != rule:
                continue
            if kindrx and not re.search(kindrx, x.get('kind') or ''):
                continue
            if skiprx and re.search(skiprx, x.get('kind') or ''):
                continue
            r = c.execute('SELECT rule FROM dropped_sentences WHERE rowid = ? AND reviewed = 1', (x['rowid'],)).fetchone()
            if not r or (r[0] or '').startswith('norule:'):
                continue
            for _try in range(60):
                try:
                    with c:
                        c.execute('UPDATE dropped_sentences SET rule = ?, review_note = ?, reviewed_at = ? WHERE rowid = ?', ('norule:' + reason, (text + f' [was marked {r[0]}]')[:600], now, x['rowid']))
                    done += 1
                    break
                except sqlite3.OperationalError:
                    time.sleep(1)
    c.close()
    return {'recorded': done, 'rule': rule, 'reason': reason}


def backfill():
    """One-shot: lawsuit_failures rows whose sentence no longer stands (same 'standing' as lawsuit_haiku.failure_report: the sha is not in checked_sentences) enter the queue, one row per sentence, keeping reviewed / rule."""
    import lawsuit_haiku as LH
    LH.backfill_failures()
    c = conn()
    cur = {s for (s,) in c.execute('SELECT sha FROM checked_sentences')}
    have = {s for (s,) in c.execute("SELECT sha FROM dropped_sentences WHERE dropped_by = 'backfill'")}
    rows = {}
    for sha, key, field, sentence, kind, note, at, rev, rule, rnote, rat in c.execute('SELECT sha, key, field, sentence, kind, note, at, reviewed, rule, review_note, reviewed_at FROM lawsuit_failures'):
        if sha in cur or sha in have:
            continue
        rows.setdefault(sha, []).append((key, field, sentence, kind, note, at, rev, rule, rnote, rat))
    by_kind, n, reviewed = {}, 0, 0
    with c:
        for sha, rs in rows.items():
            kinds = [r[3] for r in rs]
            kind = max(set(kinds), key=kinds.count)
            note = next(r[4] for r in rs if r[3] == kind)
            done = all(r[6] for r in rs)
            rule = next((r[7] for r in rs if r[6] and r[7]), '')
            rnote = next((r[8] for r in rs if r[6] and r[8]), '')
            rat = max([r[9] or 0 for r in rs]) or None
            c.execute('INSERT INTO dropped_sentences (key, field, sentence, sha, at, dropped_at, dropped_by, failure_kind, failure_note, reviewed, rule, review_note, reviewed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (rs[0][0], rs[0][1], rs[0][2], sha, max(r[5] for r in rs), max(r[5] for r in rs), 'backfill', kind, (note or '')[:600], 1 if done else 0, rule if done else '', rnote if done else '', rat if done else None))
            by_kind[kind] = by_kind.get(kind, 0) + 1
            n += 1
            reviewed += 1 if done else 0
    c.close()
    return {'added': n, 'alreadyReviewed': reviewed, 'unreviewed': n - reviewed, 'byKind': dict(sorted(by_kind.items(), key=lambda x: -x[1]))}


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
# 2026-12-03 (the owner: "we now have a record of every failed haiku or sonnet check, and a test that asserts each failure matches a rule, was given a new rule, or is excused"): every failed Haiku / Sonnet check of
# every table enters the queue (one row per distinct (key, sentence), the failure kinds joined with '+'), `sweep` re-runs every current rule on the unreviewed rows and clears the ones a rule already flags, and
# `parity` asserts that no failed check record is missing from the queue. A row's sentence may still STAND in a summary (column `standing`): the violations pull acts on those, but they are inspected all the same.
CHECK_TABLES = ('lawsuit_failures', 'lawsuit_checks', 'negsweep_found', 'fixsweep_found', 'opensweep_found', 'errsweep_found', 'factcheck_log')
_CITED = re.compile(r'\[\d')


def _state_ddl(c):
    c.execute('CREATE TABLE IF NOT EXISTS dropq_state (name TEXT PRIMARY KEY, val TEXT)')


def failure_records(c, full=False):
    """[(table, key, field, sentence, kind, note, at)]: one per failing check record of every Haiku / Sonnet check table (lawsuit_failures, the Haiku lawsuit checks, is handled by backfill())."""
    out = []
    now = time.time()
    qs = {'lawsuit_checks': ('SELECT key, field, sentence, applies, attributed, reputable, outcome_ok, note, at FROM lawsuit_checks WHERE applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0', 'sonnet'),
          'negsweep_found': ("SELECT key, field, sentence, has_source, date_state, note, at FROM negsweep_found WHERE negative = 1 AND (has_source = 0 OR date_state = 'missing')", 'negsweep'),
          'fixsweep_found': ("SELECT key, field, sentence, kind, note, at FROM fixsweep_found WHERE verdict = 'yes'", 'fixsweep'),
          'opensweep_found': ('SELECT key, sentence, note, at FROM opensweep_found WHERE does = 0', 'opensweep'),
          'errsweep_found': ("SELECT key, field, quote, kind, why, at FROM errsweep_found WHERE quote LIKE '%[%]%'", 'errsweep')}
    for r in c.execute(qs['lawsuit_checks'][0]):
        key, field, sentence, a, t, rp, o, note, at = r
        for name, v in (('applies', a), ('attributed', t), ('reputable', rp), ('outcome', o)):
            if v == 0:
                out.append(('lawsuit_checks', key, field, sentence, 'sonnet:' + name, note, at))
    for key, field, sentence, hs, ds, note, at in c.execute(qs['negsweep_found'][0]):
        if not hs:
            out.append(('negsweep_found', key, field, sentence, 'negsweep:no_source', note, at))
        if ds == 'missing':
            out.append(('negsweep_found', key, field, sentence, 'negsweep:no_date', note, at))
    for key, field, sentence, kind, note, at in c.execute(qs['fixsweep_found'][0]):
        out.append(('fixsweep_found', key, field, sentence, 'fixsweep:' + (kind or ''), note, at))
    for key, sentence, note, at in c.execute(qs['opensweep_found'][0]):
        out.append(('opensweep_found', key, 'impact', sentence, 'opensweep', note, at))
    for key, field, quote, kind, why, at in c.execute(qs['errsweep_found'][0]):
        if _CITED.search(quote or ''):      # the owner's scope: a quote that cites an [n] (the others cannot be tied to a sentence)
            out.append(('errsweep_found', key, field, quote, 'errsweep:' + (kind or ''), why, at))
    try:
        wm = 0 if full else int((c.execute("SELECT val FROM dropq_state WHERE name = 'factcheck_id'").fetchone() or ['0'])[0])
    except sqlite3.Error:
        wm = 0
    top = wm
    for rid, key, verdict, note, edits, at in c.execute("SELECT id, key, verdict, note, edits, at FROM factcheck_log WHERE id > ? AND verdict IN ('corrected', 'unverifiable')", (wm,)):
        top = max(top, rid)
        try:
            lst = json.loads(edits or '[]')
        except ValueError:
            continue
        for x in lst if isinstance(lst, list) else []:
            if isinstance(x, dict) and (x.get('old') or '').strip():
                out.append(('factcheck_log', key, x.get('field') or '', x['old'], 'factcheck:' + verdict, note, at))
    return out, top


def _standing_texts(keys):
    """{key: [org, impact, qol texts]} for the given employers (read only)."""
    import lean_db as L
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    out = {}
    try:
        for k, o, q, i in sdb.execute('SELECT employer_key, ai_summary, employee_qol_summary, ai_impact_summary FROM scraped_employer_cache'):
            if k in keys:
                out[k] = (o or '', i or '', q or '')
    finally:
        sdb.close()
    return out


def _stands(texts, sentence):
    return any(sentence in t for t in texts)


def backfill_checks(full=False):
    """Every failed Sonnet check and every failure of the Haiku sweeps (negative-sentence, personal / entity / stale, impact opening, error sweep quote that cites an [n], fact-check correction) enters the queue,
    one row per distinct (key, sentence) with all its failure kinds joined by '+'. Idempotent: a repeat adds only missing kinds / rows. Returns the counts per table."""
    import lean_db as L
    import lawsuits as W
    c = conn()
    _state_ddl(c)
    lc = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    recs, top = failure_records(lc, full)
    lc.close()
    have = {}
    for rid, key, sentence, kind, rev in c.execute('SELECT rowid, key, sentence, failure_kind, reviewed FROM dropped_sentences'):
        have[(key, (sentence or '').strip())] = (rid, kind or '')
    added, merged, per_table = {}, 0, {}
    new = {}
    for table, key, field, sentence, kind, note, at in recs:
        s = (sentence or '').strip()
        if not s:
            continue
        per_table[table] = per_table.get(table, 0) + 1
        e = new.setdefault((key, s), {'field': field, 'kinds': [], 'note': note or '', 'at': at or 0, 'tables': set()})
        if kind not in e['kinds']:
            e['kinds'].append(kind)
        e['tables'].add(table)
        e['at'] = max(e['at'], at or 0)
    keys = {k for (k, s_) in new if (k, s_) not in have}
    texts = _standing_texts(keys) if keys else {}
    ins, upd = 0, 0
    with c:
        for (key, s), e in new.items():
            hit = have.get((key, s))
            if hit:
                rid, kind = hit
                have_kinds = kind.split('+') if kind else []
                add = [k for k in e['kinds'] if k not in have_kinds]
                if add:
                    c.execute('UPDATE dropped_sentences SET failure_kind = ? WHERE rowid = ?', ('+'.join(have_kinds + add), rid))
                    merged += 1
                continue
            c.execute('INSERT INTO dropped_sentences (key, field, sentence, sha, at, dropped_at, dropped_by, failure_kind, failure_note, standing) VALUES (?,?,?,?,?,?,?,?,?,?)',
                      (key, e['field'], s, W.sha_of(key, e['field'], s), e['at'], e['at'], 'backfill', '+'.join(e['kinds']), (e['note'] or '')[:600], 1 if _stands(texts.get(key, ()), s) else 0))
            ins += 1
            for t in e['tables']:
                added[t] = added.get(t, 0) + 1
        c.execute("INSERT OR REPLACE INTO dropq_state (name, val) VALUES ('factcheck_id', ?)", (str(top),))
    c.close()
    return {'added': ins, 'kindsMerged': merged, 'addedByTable': added, 'failureRecordsByTable': per_table, 'distinctSentences': len(new)}


def refresh_standing():
    """Recomputes `standing` (the sentence is still in a stored summary) for every row."""
    c = conn()
    rows = c.execute('SELECT rowid, key, sentence, standing FROM dropped_sentences').fetchall()
    texts = _standing_texts({r[1] for r in rows})
    ch = 0
    with c:
        for rid, key, s, st in rows:
            v = 1 if _stands(texts.get(key, ()), (s or '').strip()) else 0
            if v != st:
                c.execute('UPDATE dropped_sentences SET standing = ? WHERE rowid = ?', (v, rid))
                ch += 1
    c.close()
    return {'rows': len(rows), 'changed': ch, 'standing': sum(1 for r in rows if _stands(texts.get(r[1], ()), (r[2] or '').strip()))}


def parity():
    """{table: number of failed check records whose (key, sentence) is NOT in the queue} (the owner's test: every failure matches a rule, was given a new rule or is excused: that needs a row first)."""
    import lean_db as L
    c = conn()
    lc = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
    queued = {(k, (s or '').strip()) for k, s in c.execute('SELECT key, sentence FROM dropped_sentences')}
    c.close()
    out = {}
    recs, _top = failure_records(lc, False)      # the SQL tables in full; the fact-check log from the watermark backfill_checks keeps (every older row was queued by it)
    seen = set()
    for table, key, field, sentence, kind, note, at in recs:
        s = (sentence or '').strip()
        if s and (key, s) not in queued and (table, key, s) not in seen:
            seen.add((table, key, s))
            out[table] = out.get(table, 0) + 1
    try:      # the Haiku lawsuit checks: a failure with a recoverable sentence (lawsuit_failures keeps it; failures of a sentence no scan holds any more have no text to queue)
        miss = lc.execute('SELECT COUNT(DISTINCT sha) FROM lawsuit_failures').fetchone()[0]
        have = {r[0] for r in lc.execute('SELECT DISTINCT sha FROM lawsuit_failures')}
        c2 = conn()
        qsha = {r[0] for r in c2.execute('SELECT sha FROM dropped_sentences')}
        stand = {r[0] for r in lc.execute('SELECT sha FROM checked_sentences')}
        c2.close()
        m = len(have - qsha - stand)
        if m:
            out['lawsuit_failures'] = m
    except sqlite3.Error:
        pass
    lc.close()
    return out


_RULE_DATA = ('rule_book.json', 'lawsuit_terms.json', 'definitive_rules.json', 'reference_rules.json', 'methodology_language.json', 'unhelpful_sentences.json', 'tracker_sites.json', 'extreme_terms.json', 'hide_terms.json', 'scan_classes.json', 'scan_lenses.json', 'step4_sentence_rules.json', 'negative_assertions.json')


def _code_hash():
    """Speed only (optimize go green round 23, 2026-12-03): the signature of the code rules_firing REACHES (codesig.deep: statements by name across the lean/ and rubric/ modules, comments and unreached functions such as pulls and selftests do not count) plus the rule data files, so an agent's edit to a pull or a test in a rule module no longer re-sweeps every unreviewed row (11 ms a row, 158k rows). Any failure of the reach computation keeps the old whole-file key."""
    import hashlib
    try:
        stamp = repr(sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for d in (HERE, HERE.parent / 'rubric') for p in d.glob('*.py')) + [(n, (HERE / n).stat().st_mtime_ns) for n in _RULE_DATA if (HERE / n).exists()])      # the reach computation (about 1 s) runs only when some file changed
        memo = HERE / 'work' / 'dq_hash.json'
        try:
            m = json.loads(memo.read_text())
            if m.get('stamp') == hashlib.md5(stamp.encode()).hexdigest():
                return m['code']
        except Exception:
            pass
        import codesig
        sig = codesig.deep(__file__, ['rules_firing', '_firing_layered', '_sweep_chunk'], 'dq_sweep')
        if sig:
            h = hashlib.md5(Path(sig).read_bytes())
            for n in _RULE_DATA:
                try:
                    h.update(n.encode() + (HERE / n).read_bytes())
                except OSError:
                    pass
            code = 'r' + h.hexdigest()[:15]
            try:
                memo.write_text(json.dumps({'stamp': hashlib.md5(stamp.encode()).hexdigest(), 'code': code}))
            except OSError:
                pass
            return code
    except Exception:
        pass
    names = set()
    for pat in ('style_rules.py', 'cleanup.py', 'lawsuit_rules.py', 'people_names.py', 'rule_book.py', 'rule_book.json', '*_rules*.py', 'rules_dropped_*.py', 'detail_rules*.py', 'matter_rules.py', 'date_rules*.py', 'lawsuits.py', 'dropped_queue.py'):
        names |= {p.name for p in HERE.glob(pat)}
    h = hashlib.md5()
    for n in sorted(names):
        try:
            h.update(n.encode() + (HERE / n).read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:16]


TWICE = re.compile(r'told twice|twice|duplicate|same matter|repeat|near-verbatim|verbatim|already tells|again', re.I)
_STORED = {'db': None, 'key': None, 'val': None}


def _stored_texts(key):
    """{'org','impact','qol': the stored summaries} of one employer (read only), cached for the last employer."""
    if _STORED['key'] == key:
        return _STORED['val']
    import lean_db as L
    if _STORED['db'] is None:
        _STORED['db'] = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    r = _STORED['db'].execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
    _STORED['key'], _STORED['val'] = key, ({'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''} if r else None)
    return _STORED['val']

# rules that cannot decide on a lone sentence (they compare sentences, whole summaries or mix spellings), or that only repair formatting: never a reason to clear a row
SWEEP_SKIP = {'typography', 'spelling', 'headcount', 'founded', 'rating', 'scale', 'repeatsrc', 'dup', 'dupcontent', 'dupclaim', 'samematter', 'conflict_samesource', 'repeat', 'dupsettle'}


def rules_firing(key, field, sentence, name=None, locale=None, sources=None, standing=False, note=''):
    """[rule names] that flag this sentence today, run alone in a scratch summary with the employer's stored sources: style_rules.findings (every hooked rule module), lawsuit_rules, rule_book, the cleanup kinds, people names.
    The rules that READ the Haiku sweep tables (the failure's own source) are switched off for a sentence that no longer stands, so such a row is never cleared by the very record that created it; for a STANDING sentence they
    count (the violations pull drops or rewrites it). A row about a matter told twice is also tried against the employer's stored summaries (samematter, dup ...)."""
    import style_rules as SR
    hits = []
    texts = {'org': '', 'impact': '', 'qol': ''}
    texts[field if field in texts else 'org'] = sentence
    src = sources if sources is not None else SR.sources_of(key)
    saved = (SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes)
    if not standing:
      SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes = (lambda k: []), (lambda *a, **k: None), (lambda *a, **k: None), (lambda *a, **k: None), (lambda *a, **k: [])
    try:
        f = SR.findings(texts, locale or SR.locale_for(key), src, name if name is not None else SR._name_of(key), key)
        for rule, items in f.items():
            if rule in SWEEP_SKIP:
                continue
            if any(isinstance(x, (tuple, list)) and len(x) >= 2 and (x[1] or '').strip()[:200] == sentence.strip()[:200] for x in items):
                hits.append(rule)
        if TWICE.search((note or '') + ' ' + sentence) or note == 'twice':
            stored = _stored_texts(key)
            if stored:
                t2 = dict(stored)
                fld = field if field in t2 else 'org'
                if sentence.strip() not in t2[fld]:
                    t2[fld] = (t2[fld] + ' ' + sentence.strip()).strip()
                f2 = SR.findings(t2, locale or SR.locale_for(key), src, name if name is not None else SR._name_of(key), key)
                for rule in ('samematter', 'dup', 'dupcontent', 'dupclaim', 'dupsettle'):
                    if rule not in hits and any(isinstance(x, (tuple, list)) and len(x) >= 2 and (x[1] or '').strip()[:200] == sentence.strip()[:200] for x in f2.get(rule, [])):
                        hits.append(rule)
    except Exception as e:
        print(f'dropped_queue: style findings failed for {key}: {str(e)[:80]}', file=sys.stderr)
    finally:
        SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes = saved
    try:
        import lawsuit_rules as LR
        hits += [r for r in LR.rules_for(sentence, src, name if name is not None else SR._name_of(key) or None) if r not in hits]
    except Exception:
        pass
    try:
        import rule_book as RB
        hits += [r for r in RB.hits(sentence) if r not in hits]
    except Exception:
        pass
    try:
        import cleanup as C
        hits += [r for r in C.kinds_of(sentence, set(), None, '', False) if r in ('method', 'unhelpful', 'definitive', 'reference', 'rulebook', 'unattributed', 'uncited', 'negdate', 'reviewdate', 'reviewfmt', 'wrongrating') and r not in hits]
    except Exception:
        pass
    try:
        import people_names as PN
        if PN.names_in(sentence, name or ''):
            hits.append('people_names')
    except Exception:
        pass
    return hits


# ------------------------------------------------------------------ the layered sweep (optimize go green round 24, speed only)
# rules_firing re-ran every rule module for every unreviewed row whenever ANY rule code changed (the sweep's code hash is one hash). Here each layer of a NON-standing row's result is remembered row by row under the signature
# of its OWN code (the style core and each style rule module under plugmemo's signatures, lawsuit_rules.rules_for, cleanup.kinds_of, people_names.names_in; rule_book is already incremental by its rule prefix), so an
# edit to one rule module recomputes only that module for the rows. The decision is the same as rules_firing's: same layers, same filter, same order but for the style layer (the core's rules come before the rule modules'
# rules; only the label order of a row several rules flag can differ, the set never). A STANDING row reads live sweep tables, so it always runs the whole of rules_firing. DQ_LAYERED=0 switches it off.
_DQ = {'sigs': 0, 'conn': {}}
DQ_MEMO = HERE / 'scan_cache' / 'dq_memo.sqlite'


def _dq_conn():
    import os
    pid = os.getpid()
    c = _DQ['conn'].get(pid)
    if c is None:
        DQ_MEMO.parent.mkdir(exist_ok=True)
        c = sqlite3.connect(str(DQ_MEMO), timeout=60, isolation_level=None)
        try:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('PRAGMA synchronous=OFF')
            c.execute('CREATE TABLE IF NOT EXISTS m (tag TEXT, sig TEXT, rd TEXT, v TEXT, PRIMARY KEY (tag, sig, rd)) WITHOUT ROWID')
        except sqlite3.Error:
            pass
        _DQ['conn'].clear()
        _DQ['conn'][pid] = c
    return c


def _dq_sigs():
    """{layer tag: signature} or None (any failure: the unlayered rules_firing is used). Recomputed only when a lean/ or rubric/ py or rule-data json file changed (work/dq_sigs.json remembers them by plugmemo's stamp)."""
    import hashlib
    import os
    if os.environ.get('DQ_LAYERED') == '0':
        return None
    if _DQ['sigs'] != 0:
        return _DQ['sigs']
    sg = None
    try:
        import plugmemo as PM
        base = PM.sigs()
        if base:
            st = PM._stamp()
            memo = HERE / 'work' / 'dq_sigs.json'
            own = None
            try:
                m = json.loads(memo.read_text())
                if m.get('stamp') == st:
                    own = m['own']
            except Exception:
                pass
            if own is None:
                import codesig
                own = {}
                for tag, (f, roots, opaque) in {
                        'glue': (__file__, ['_firing_layered'], ['style_rules', 'lawsuit_rules', 'rule_book', 'cleanup', 'people_names', 'plugmemo', 'lean_db', 'codesig'] + PM.OPAQUE),
                        'lr': (str(HERE / 'lawsuit_rules.py'), ['rules_for'], ()), 'cl': (str(HERE / 'cleanup.py'), ['kinds_of'], ()), 'pn': (str(HERE / 'people_names.py'), ['names_in'], ())}.items():
                    p = codesig.deep(f, roots, 'dq_' + tag, opaque)
                    if not p:
                        raise RuntimeError('reach failed ' + tag)
                    own[tag] = hashlib.md5(Path(p).read_bytes()).hexdigest()[:12]
                try:
                    memo.write_text(json.dumps({'stamp': st, 'own': own}))
                except OSError:
                    pass
            mix = lambda *p: hashlib.md5('|'.join(p).encode()).hexdigest()[:12]
            sg = {'dqcore': mix(own['glue'], base['core'])}
            for tag in PM.PLUGS:
                sg['dq_' + tag] = mix(own['glue'], base[tag])
            sg['dq2'] = mix(own['glue'], base['core'], base['matter'], 'two')
            sg['dqlr'], sg['dqcl'], sg['dqpn'] =mix(own['glue'], own['lr']), mix(own['glue'], own['cl']), mix(own['glue'], own['pn'])
            try:
                c = _dq_conn()
                cur = set(sg.items())
                for t, s in c.execute('SELECT DISTINCT tag, sig FROM m').fetchall():
                    if (t, s) not in cur:
                        c.execute('DELETE FROM m WHERE tag = ? AND sig = ?', (t, s))
            except Exception:
                pass
    except Exception as e:
        print(f'dropped_queue: layered sweep off ({str(e)[:80]})', file=sys.stderr)
        sg = None
    _DQ['sigs'] = sg
    return sg


def _firing_layered(key, field, sentence, sg, name, locale, sources_fn, srcsize, standing=False, note=''):
    """rules_firing(key, field, sentence, standing, note) with each layer memoised (see above). `name` = the employer's stored name, `srcsize` = the stored results' size (stands in for their content)."""
    import hashlib
    import style_rules as SR
    import plugmemo as PM
    import lean_db as L
    live = bool(standing)      # a STANDING row reads the live sweep tables through the core (and the whole-summary run): those two are computed fresh for it, never remembered; the rule modules, lawsuit_rules, cleanup and people names do not read them and are layered as for any row
    c = _dq_conn()
    hr = lambda *p: hashlib.sha1('\x00'.join(p).encode('utf-8', 'replace')).hexdigest()[:24]
    rd = hr(key, field, sentence, name, locale, str(srcsize))
    rds = hr(sentence)
    new = []
    sent_ = sentence.strip()[:200]

    def get(tag, d):
        try:
            r = c.execute('SELECT v FROM m WHERE tag = ? AND sig = ? AND rd = ?', (tag, sg[tag], d)).fetchone()
            return json.loads(r[0]) if r else None
        except Exception:
            return None

    def put(tag, d, v):
        new.append((tag, sg[tag], d, json.dumps(v)))
    hits = []
    texts = {'org': '', 'impact': '', 'qol': ''}
    texts[field if field in texts else 'org'] = sentence
    src_ = []

    def src():
        if not src_:
            src_.append(sources_fn())
        return src_[0]
    try:
        merged = None if live else get('dqcore', rd)
        if merged is None:
            saved = (SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes, SR._PLUG_SKIP)
            if not live:
                SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes = (lambda k: []), (lambda *a, **k: None), (lambda *a, **k: None), (lambda *a, **k: None), (lambda *a, **k: [])
            SR._PLUG_SKIP = True
            try:
                f = SR.findings(texts, locale, src(), name, key)
            finally:
                SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes, SR._PLUG_SKIP = saved
            merged = [[r, list(x)] for r, v in f.items() for x in v if isinstance(x, (tuple, list))]
            if not live:
                put('dqcore', rd, merged)
        merged = list(merged)
        for tag in PM.PLUGS:
            res = get('dq_' + tag, rd)
            if res is None:
                rec = []
                sents = {f_: L.split_sentences(texts.get(f_) or '') for f_, _c in SR.FIELDS}
                ok = SR._plug_run(tag, sents, src(), name, lambda r, v: rec.append([r, list(v) if isinstance(v, tuple) else v]))
                res = [e for e in rec if isinstance(e[1], (tuple, list))]
                if ok:
                    put('dq_' + tag, rd, res)
            merged += res
        for rule, item in merged:
            if rule in SWEEP_SKIP or rule in hits:
                continue
            if len(item) >= 2 and (item[1] or '').strip()[:200] == sent_:
                hits.append(rule)
        if TWICE.search((note or '') + ' ' + sentence) or note == 'twice':
            stored = _stored_texts(key)
            if stored:
                t2 = dict(stored)
                fld = field if field in t2 else 'org'
                if sentence.strip() not in t2[fld]:
                    t2[fld] = (t2[fld] + ' ' + sentence.strip()).strip()
                # only five rules are read from the whole-summary run: four come from the core of findings(), samematter from the matter module; the other seven rule modules cannot produce them (so they are not run), the hooks that read the sweep tables are stubbed as above
                rd2 = hr(key, t2['org'], t2['impact'], t2['qol'], name, locale, str(srcsize))
                two = None if live else get('dq2', rd2)
                if two is None:
                    saved = (SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes, SR._PLUG_SKIP)
                    if not live:
                        SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes = (lambda k: []), (lambda *a, **k: None), (lambda *a, **k: None), (lambda *a, **k: None), (lambda *a, **k: [])
                    SR._PLUG_SKIP = True
                    try:
                        f2 = SR.findings(t2, locale, src(), name, key)
                    finally:
                        SR._sweep_rows, SR.opening_findings, SR.fix_findings, SR.unswept_findings, SR._fix_quotes, SR._PLUG_SKIP = saved
                    two = [[r, list(x)] for r in ('dup', 'dupcontent', 'dupclaim', 'dupsettle') for x in f2.get(r, []) if isinstance(x, (tuple, list))]
                    rec = []
                    sents2 = {f_: L.split_sentences(t2.get(f_) or '') for f_, _c in SR.FIELDS}
                    ok2 = SR._plug_run('matter', sents2, src(), name, lambda r, v: rec.append([r, list(v) if isinstance(v, tuple) else v]))
                    two += [e for e in rec if e[0] == 'samematter' and isinstance(e[1], (tuple, list))]
                    if ok2 and not live:
                        put('dq2', rd2, two)
                for rule in ('samematter', 'dup', 'dupcontent', 'dupclaim', 'dupsettle'):
                    if rule not in hits and any(r == rule and len(x) >= 2 and (x[1] or '').strip()[:200] == sentence.strip()[:200] for r, x in two):
                        hits.append(rule)
    except Exception as e:
        print(f'dropped_queue: style findings failed for {key}: {str(e)[:80]}', file=sys.stderr)
    try:
        import lawsuit_rules as LR
        r = get('dqlr', rd)
        if r is None:
            r = list(LR.rules_for(sentence, src(), name or None))
            put('dqlr', rd, r)
        hits += [x for x in r if x not in hits]
    except Exception:
        pass
    try:
        import rule_book as RB
        hits += [x for x in RB.hits(sentence) if x not in hits]
    except Exception:
        pass
    try:
        r = get('dqcl', rds)
        if r is None:
            import cleanup as C
            r = [x for x in C.kinds_of(sentence, set(), None, '', False) if x in ('method', 'unhelpful', 'definitive', 'reference', 'unattributed', 'uncited', 'negdate', 'reviewdate', 'reviewfmt', 'wrongrating')]      # 'rulebook' (kinds_of: RB.hits non-empty) is NOT remembered: the book gains rules all day; it is re-read below from rule_book's own prefix cache
            put('dqcl', rds, r)
        try:
            import rule_book as RB2
            if RB2.hits(sentence):      # kinds_of puts 'rulebook' after 'reference' and before the rest
                at = max([r.index(k) + 1 for k in ('method', 'unhelpful', 'definitive', 'reference') if k in r] or [0])
                r = list(r[:at]) + ['rulebook'] + list(r[at:])
        except Exception:
            pass
        hits += [x for x in r if x not in hits]
    except Exception:
        pass
    try:
        r = get('dqpn', rds)
        if r is None:
            import people_names as PN
            r = bool(PN.names_in(sentence, ''))
            put('dqpn', rds, r)
        if r:
            hits.append('people_names')
    except Exception:
        pass
    if new:
        try:
            c.execute('BEGIN')
            c.executemany('INSERT OR REPLACE INTO m VALUES (?, ?, ?, ?)', new)
            c.execute('COMMIT')
        except Exception:
            try:
                c.execute('ROLLBACK')
            except Exception:
                pass
    return hits


SWEEP_WORKERS = max(1, min(6, (__import__('os').cpu_count() or 4) - 2))      # round 24: the same worker count the chunk-memo audits use (was 4)


def _sweep_chunk_plain(rows):
    out = []
    for rid, key, field, sentence, sha, stand, note in rows:
        try:
            out.append((rid, (_RF_HOOK[0] or rules_firing)(key, field, sentence, standing=bool(stand), note=note)))
        except Exception as e:
            print(f'dropped_queue: sweep failed on #{rid}: {str(e)[:80]}', file=sys.stderr)
            out.append((rid, []))
    return out


_RF_HOOK = [None]      # a self-test swaps the rule runner here

def _sweep_chunk(rows):
    out = []
    sg = None if _RF_HOOK[0] else _dq_sigs()      # a self-test hook runs the plain path
    if sg is None:
        return _sweep_chunk_plain(rows)
    import style_rules as SR
    import lean_db as L
    sizes = {}
    try:      # the stored results' size stands in for their content in the row digest (as the audits' chunk hash does)
        keys = sorted({r[1] for r in rows})
        fn = 'octet_length' if sqlite3.sqlite_version_info >= (3, 43) else 'length'
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            for k, n in L.connect().execute(f'SELECT key, {fn}(results) FROM sources WHERE key IN ({",".join("?" * len(part))})', part):
                sizes[k] = n
    except Exception:
        pass
    cache = {}
    for rid, key, field, sentence, sha, stand, note in rows:
        try:
            if cache.get('key') != key:
                cache.clear()
                cache.update(key=key, name=SR._name_of(key) or '', loc=SR.locale_for(key), src=None)

            def sources_fn(key=key):
                if cache['src'] is None:
                    cache['src'] = SR.sources_of(key)
                return cache['src']
            out.append((rid, _firing_layered(key, field, sentence, sg, cache['name'], cache['loc'], sources_fn, sizes.get(key, 0), bool(stand), note)))
        except Exception as e:
            print(f'dropped_queue: sweep failed on #{rid}: {str(e)[:80]}', file=sys.stderr)
            out.append((rid, []))
    return out


def _rule_exists(rule):
    """A rule of this name exists (cheap: no re-run): a style_rules finding or rule-module rule (named in code), a lawsuit_rules rule, a rule_book id, a cleanup kind."""
    if _rule_literal(rule):
        return True
    try:
        import lawsuit_rules as LR
        import rule_book as RB
        return rule in LR.MESSAGES or any(i == rule for i, _k, _rx in RB.RULES)
    except Exception:
        return False


def close_by_name(dry=False):
    """Rows dropped BY a registered rule are already caught by it (the owner, 2026-12-03): a row whose dropped_by is a rule pull (style_rules.pull, violations, ...) and whose primary failure_kind names a rule that exists
    (a style_rules finding, a lawsuit_rules rule, a rule_book id, a cleanup kind) is closed as reviewed with that rule. The rule is validated by NAME (exists), not re-run: a rule needing the twin sentence
    (rs_repeat, samematter, dup, headcount conflicts) cannot be re-run on one sentence. Rows from backfill (checker failures) are never closed here: only a sweep that really re-runs a rule clears those."""
    c = conn()
    rows = c.execute("SELECT failure_kind, COUNT(*) FROM dropped_sentences WHERE reviewed = 0 AND dropped_by NOT IN ('backfill', 'lean_db.publish', '') AND failure_kind != '' GROUP BY failure_kind").fetchall()
    closed, by_rule = 0, {}
    now = time.time()
    # 2026-12-04: the strict uncited pull records no failure kind and the general validator below uses the looser sentence split, so 4,027 of its rows sat unreviewed. Each is re-validated with the pull's own
    # STRICT split (vet.uncited_sentences): only a row that really holds an uncited sentence is closed, under rule 'uncited'.
    import vet as _V
    urows = [r[0] for r in c.execute("SELECT rowid, sentence FROM dropped_sentences WHERE reviewed = 0 AND dropped_by = 'uncited'").fetchall() if _V.uncited_sentences(r[1], strict=True)]
    if urows:
        if not dry:
            with c:
                c.executemany("UPDATE dropped_sentences SET reviewed = 1, rule = 'uncited', review_note = 'auto: dropped by the uncited pull, re-validated with its strict split', reviewed_at = ? WHERE rowid = ?", [(now, i) for i in urows])
        closed += len(urows)
        by_rule['uncited'] = len(urows)
    for kind, n in rows:
        rule = kind.split('+')[0].replace('style:', '', 1)
        if rule in ('unclassified', 'other', 'dropsent') or kind.startswith(('errsweep', 'sweep:')):      # dropsent = a hand drop: it needs a rule or a recorded reason, never an automatic close
            continue
        known = _rule_exists(rule)
        if not known:
            continue
        if not dry:
            with c:
                c.execute("UPDATE dropped_sentences SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE reviewed = 0 AND failure_kind = ? AND dropped_by NOT IN ('backfill', 'lean_db.publish', '')",
                          (rule, 'auto: dropped by the registered rule ' + rule + ' itself (validated by name; a twin-sentence rule cannot be re-run on one sentence)', now, kind))
        closed += n
        by_rule[rule] = by_rule.get(rule, 0) + n
    c.close()
    return {'closed': closed, 'byRule': by_rule, 'dry': dry}


def sweep(dry=False, budget=150):
    """The rule-coverage sweep: every unreviewed row's sentence is checked against EVERY current rule; a row some rule flags is marked reviewed with that rule (it leaves the queue, stays in the ledger). Rows
    swept under the current rules code (`swept` = the code hash) are skipped, so only new rows and a changed rule set cost anything. `budget` = seconds; the rest is done on the next call. Big sweeps run in
    SWEEP_WORKERS forked worker processes (children of the daemon's own forked process: the one-python-process check counts them as the daemon)."""
    code = _code_hash()
    c = conn()
    rows = c.execute("SELECT rowid, key, field, sentence, sha, standing, failure_note || ' ' || failure_kind FROM dropped_sentences WHERE reviewed = 0 AND swept != ? ORDER BY key", (code,)).fetchall()
    if rows:
        _dq_sigs()      # computed once here (round 24), the forked workers inherit it
    by_id = {r[0]: r for r in rows}
    t0 = time.time()
    cleared, by_rule, done = 0, {}, 0
    step = 120
    chunks = [rows[i:i + step] for i in range(0, len(rows), step)]

    def results():
        if len(rows) < 200:
            for ch in chunks:
                if time.time() - t0 > budget:
                    return
                yield _sweep_chunk(ch)
            return
        import multiprocessing as mp
        pool = mp.get_context('fork').Pool(SWEEP_WORKERS)
        try:
            for res in pool.imap_unordered(_sweep_chunk, chunks):
                yield res
                if time.time() - t0 > budget:
                    return
        finally:
            pool.terminate()
    for res in results():
        now = time.time()
        clear_rows, plain = [], []
        for rid, hits in res:
            done += 1
            if hits:
                cleared += 1
                by_rule[hits[0]] = by_rule.get(hits[0], 0) + 1
                clear_rows.append((rid, hits))
            else:
                plain.append((code, rid))
        if dry:
            continue
        with c:
            for rid, hits in clear_rows:
                sha = by_id[rid][4]
                c.execute('UPDATE dropped_sentences SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ?, swept = ? WHERE rowid = ?', (hits[0], ('sweep: rules that flag it today: ' + ', '.join(hits))[:600], now, code, rid))
                try:
                    c.execute('UPDATE lawsuit_failures SET reviewed = 1, rule = ?, review_note = ?, reviewed_at = ? WHERE sha = ? AND reviewed = 0', (hits[0], 'error queue sweep: ' + ', '.join(hits), now, sha))
                except sqlite3.Error:
                    pass
            c.executemany('UPDATE dropped_sentences SET swept = ? WHERE rowid = ?', plain)
    left = c.execute('SELECT COUNT(*) FROM dropped_sentences WHERE reviewed = 0').fetchone()[0]
    c.close()
    return {'dry': dry, 'checked': done, 'pending': len(rows) - done, 'cleared': cleared, 'byRule': dict(sorted(by_rule.items(), key=lambda x: -x[1])), 'unreviewedLeft': left, 'seconds': round(time.time() - t0, 1), 'code': code}


def selftest_tests():
    """[(name, ok, detail)]: scratch database only (vet.DROPPED_DB); nothing real is written, no summary is stored."""
    import tempfile
    import vet
    import rewrite as RW
    import inspect
    out = []
    t = lambda name, ok, detail='': out.append((name, bool(ok), str(detail)[:200]))
    tmp = tempfile.mkdtemp(prefix='dropq')
    real = (vet.DROPPED_DB, vet.admit, RW.store_direct, RW.stored_text)
    stored = []
    try:
        vet.DROPPED_DB = str(Path(tmp) / 'dq.sqlite')
        vet._DROPPED_DDL.clear()
        c = sqlite3.connect(vet.DROPPED_DB)
        c.execute('CREATE TABLE lawsuit_failures (sha TEXT, reviewed INTEGER DEFAULT 0, rule TEXT DEFAULT \'\', review_note TEXT DEFAULT \'\', reviewed_at REAL)')
        c.commit()
        c.close()
        good = 'Acme makes widgets in Ohio, according to its website [1].'
        bad = 'Acme has 0 reviews on Glassdoor [2].'
        text = f'{good} {bad}'
        vet.admit = lambda *a, **k: []
        RW.store_direct = lambda key, new: stored.append((key, new))
        RW.stored_text = lambda key: {'impact': '', 'org': text, 'qol': ''}
        ok = vet.drop_direct('selftest-key', {'org': good}, None, 'selftest-violations', {('org', bad): ('style:zerostat', 'a zero statistic')})
        c = conn()
        rows = c.execute('SELECT key, field, sentence, dropped_by, failure_kind, reviewed FROM dropped_sentences').fetchall()
        t('error queue: vet.drop_direct writes one row per dropped sentence (key, field, full sentence, tool, kind), unreviewed', ok and rows == [('selftest-key', 'org', bad, 'selftest-violations', 'style:zerostat', 0)] and stored, rows)
        # a Haiku failure of the same sentence names the kind first
        import lawsuits as W
        sha = W.sha_of('selftest-key', 'org', bad)
        c.execute('INSERT INTO lawsuit_failures (sha) VALUES (?)', (sha,))
        c.commit()
        # autodrop path (the style pull and the other pulls): plan + reasons
        sdb = sqlite3.connect(':memory:')
        sdb.execute('CREATE TABLE scraped_employer_cache (employer_key TEXT, ai_impact_summary TEXT, ai_summary TEXT, employee_qol_summary TEXT)')
        s2 = 'Acme employs 40 staff, according to its website [3].'
        sdb.execute('INSERT INTO scraped_employer_cache VALUES (?,?,?,?)', ('selftest-key2', '', f'{good} {s2}', ''))
        stored.clear()
        n = vet.autodrop_dead({'selftest-key2': [('org', s2, ['dead'])]}, 10, sdb, None, 'style_rules.pull', {'selftest-key2': {('org', s2): ('samematter', '')}})
        r2 = c.execute("SELECT dropped_by, failure_kind, sentence FROM dropped_sentences WHERE key = 'selftest-key2'").fetchall()
        t('error queue: vet.autodrop_dead (the style pull, pull-dead, pull-uncited, people names, reference) writes the row with the pull and the rule', n == 1 and r2 == [('style_rules.pull', 'samematter', s2)], (n, r2))
        stored.clear()
        n = vet.autodrop_dead({'selftest-key2': [('org', s2, ['dead'])]}, 10, sdb, None, 'uncited')
        r3 = c.execute("SELECT failure_kind FROM dropped_sentences WHERE key = 'selftest-key2' ORDER BY rowid").fetchall()
        t('error queue: a pull with no rule of its own records its name as the failure kind', r3[-1:] == [('uncited',)], r3)
        # mark: refused when the rule does not flag the sentence, accepted when it does
        i_bad = c.execute("SELECT rowid FROM dropped_sentences WHERE key = 'selftest-key' AND sentence = ?", (bad,)).fetchone()[0]
        c.close()
        r_no = mark([i_bad], 'repeatsrc')
        t('error queue: mark is refused when the named rule does not flag the stored sentence on a re-run', r_no['marked'] == 0 and r_no['refused'], r_no)
        r_unk = mark([i_bad], 'no_such_rule_xyz')
        t('error queue: mark is refused for a rule that does not exist', r_unk['marked'] == 0 and 'does not exist' in ' '.join(r_unk['refused']), r_unk)
        r_ok = mark([i_bad], 'zerostat', 'inspected: a zero statistic states nothing~so the rule drops it')
        c = conn()
        row = c.execute('SELECT reviewed, rule FROM dropped_sentences WHERE rowid = ?', (i_bad,)).fetchone()
        lf = c.execute('SELECT reviewed, rule FROM lawsuit_failures WHERE sha = ?', (sha,)).fetchone()
        t('error queue: mark is accepted when the rule flags the sentence, and marks the same sha in lawsuit_failures reviewed', r_ok['marked'] == 1 and row == (1, 'zerostat') and lf == (1, 'zerostat'), (r_ok, row, lf))
        i_s2 = c.execute("SELECT rowid FROM dropped_sentences WHERE key = 'selftest-key2' ORDER BY rowid LIMIT 1").fetchone()[0]
        c.close()
        try:
            norule([i_s2], 'because_i_said_so')
            bad_reason = False
        except SystemExit:
            bad_reason = True
        r_nr = norule([i_s2], 'judgement_only', 'a judgement call')
        c = conn()
        row2 = c.execute('SELECT reviewed, rule FROM dropped_sentences WHERE rowid = ?', (i_s2,)).fetchone()
        a = audit(prepare=False)
        c.close()
        t('error queue: norule is accepted with an allowed reason (refused with another) and the audit counts only unreviewed rows', bad_reason and r_nr['recorded'] == 1 and row2 == (1, 'norule:judgement_only') and a['unreviewed'] == 1 and a['total'] == 3, (row2, a))
        # the rule-coverage sweep: a row an existing rule flags is marked with that rule; another row is left; a repeat under the same rules code skips what it swept
        c = conn()
        for key_, fld_, snt_ in (('selftest-sw', 'org', 'Acme has 0 reviews on Glassdoor [2].'), ('selftest-sw', 'org', 'Acme makes widgets in Ohio, according to its website [1].')):
            c.execute("INSERT INTO dropped_sentences (key, field, sentence, sha, at, dropped_at, dropped_by, failure_kind) VALUES (?,?,?,?,?,?,?,?)", (key_, fld_, snt_, 'x' + snt_[:6], 1.0, 1.0, 'backfill', 'sonnet:applies'))
        c.commit()
        c.close()
        _RF_HOOK[0] = lambda key, field, sentence, **k_: (['zerostat'] if '0 reviews' in sentence else [])      # the plumbing is tested on a lone sentence; the rules themselves are tested by their own self-tests
        r_dry = sweep(dry=True, budget=60)
        r_sw = sweep(budget=60)
        c = conn()
        rz = c.execute("SELECT reviewed, rule, swept FROM dropped_sentences WHERE key = 'selftest-sw' ORDER BY rowid").fetchall()
        c.close()
        r_again = sweep(budget=60)
        _RF_HOOK[0] = None
        t('error queue: the sweep marks a row an existing rule flags (rule named, left the queue) and leaves one no rule flags; a dry run writes nothing; a repeat under the same rules code skips the swept rows',
          r_dry['cleared'] >= 1 and rz[0][0] == 1 and rz[0][1] == 'zerostat' and rz[1][0] == 0 and rz[1][2] == r_sw['code'] and r_again['checked'] == 0, (r_dry['cleared'], rz, r_again['checked'], __name__, rules_firing.__name__))
        # every Haiku / Sonnet check table is read by the backfill, each failing verdict becomes its own kind, a passing one is not read
        mem = sqlite3.connect(':memory:')
        mem.executescript("""CREATE TABLE lawsuit_checks (key, field, sentence, applies, attributed, reputable, outcome_ok, note, at);
            CREATE TABLE negsweep_found (key, field, sentence, negative, has_source, date_state, note, at);
            CREATE TABLE fixsweep_found (key, field, sentence, kind, verdict, note, at);
            CREATE TABLE opensweep_found (key, sentence, does, note, at);
            CREATE TABLE errsweep_found (key, field, quote, kind, why, at);
            CREATE TABLE factcheck_log (id INTEGER PRIMARY KEY, key, verdict, note, edits, at);
            CREATE TABLE dropq_state (name TEXT PRIMARY KEY, val TEXT);""")
        mem.execute("INSERT INTO lawsuit_checks VALUES ('k','org','S1 [1].',1,0,1,1,'n',1.0), ('k','org','S1p [1].',1,1,1,1,'n',1.0)")
        mem.execute("INSERT INTO negsweep_found VALUES ('k','qol','N1 [1].',1,0,'missing','n',1.0), ('k','qol','N2 [1].',0,0,'missing','n',1.0)")
        mem.execute("INSERT INTO fixsweep_found VALUES ('k','org','F1 [1].','personal','yes','n',1.0), ('k','org','F2 [1].','stale','no','n',1.0)")
        mem.execute("INSERT INTO opensweep_found VALUES ('k','O1 [1].',0,'n',1.0), ('k','O2 [1].',1,'n',1.0)")
        mem.execute("INSERT INTO errsweep_found VALUES ('k','org','E1 quote [3]','marketing_language','w',1.0), ('k','org','E2 no cite','marketing_language','w',1.0)")
        mem.execute("INSERT INTO factcheck_log VALUES (1,'k','corrected','n','[{\"field\": \"org\", \"old\": \"C1 [1].\", \"new\": \"C1b [1].\"}]',1.0), (2,'k','verified','n','[{\"field\": \"org\", \"old\": \"C2 [1].\"}]',1.0)")
        recs, top = failure_records(mem, True)
        got = sorted((r[0], r[3], r[4]) for r in recs)
        want = sorted([('lawsuit_checks', 'S1 [1].', 'sonnet:attributed'), ('negsweep_found', 'N1 [1].', 'negsweep:no_source'), ('negsweep_found', 'N1 [1].', 'negsweep:no_date'), ('fixsweep_found', 'F1 [1].', 'fixsweep:personal'),
                       ('opensweep_found', 'O1 [1].', 'opensweep'), ('errsweep_found', 'E1 quote [3]', 'errsweep:marketing_language'), ('factcheck_log', 'C1 [1].', 'factcheck:corrected')])
        t('error queue: the backfill reads every Haiku / Sonnet check table (Sonnet lawsuit, negative sweep, fix sweep, opening sweep, error sweep quotes with an [n], fact-check corrections): each failing verdict is a failure kind, a passing one is not', got == want and top == 1, (sorted(set(got) ^ set(want)), top))
        import rules_dropped_sweeps as _RDW
        _b = _RDW.selftest()
        t('error queue: the rules mined from the new rows (rules_dropped_sweeps.py: sw_fragment, sw_stale_progressive, sw_cite_garble) flag their shapes and pass the sentences beside them', not _b, _b)
    finally:
        vet.DROPPED_DB, vet.admit, RW.store_direct, RW.stored_text = real
        vet._DROPPED_DDL.clear()
    t('error queue: dropped_sentences is an audit ledger: not in vet.TABLE_CAPS and the janitor (trim_tables) never touches it', 'dropped_sentences' not in vet.TABLE_CAPS and 'dropped_sentences' not in inspect.getsource(vet.trim_tables))
    # every drop path records: each drop_direct caller names its tool, the pulls name theirs, the style pull passes its rules
    callers = {}
    for f in HERE.glob('*.py'):
        if f.name in ('vet.py', 'style_rules_old.py') or f.name.startswith('_'):
            continue
        for m in re.finditer(r'(?<!def )\b(?:V|vet)\.drop_direct\(([^\n]*)', f.read_text()):
            callers.setdefault(f.name, []).append(m.group(1))
    unnamed = {k: v for k, vs in callers.items() for v in vs if not re.search(r'["\'][a-z_.]+["\']', v)}
    t('error queue: every drop_direct caller (violations, blocked, the lawsuit and negative-article drops) names its tool', callers and not unnamed, unnamed or sorted(callers))
    srs = (HERE / 'style_rules.py').read_text()
    vs = (HERE / 'vet.py').read_text()
    t('error queue: the style pull passes its rule names, and every autodrop pull (uncited, reference, people names, dead source) names itself', '"style_rules.pull", _why' in srs and all(f'budget_s, "{n}")' in vs for n in ('uncited', 'reference', 'people_names', 'dead_source')), '')
    t('error queue: vet.autodrop_dead and drop_direct call record_drops BEFORE the summary is stored', len(re.findall(r'(?<!def )record_drops\(key, new, by', vs)) == 2 and vs.index('record_drops(key, new, by, reasons)') < vs.index('RW.store_direct' + '(key, new)\n        return True'), '')
    return out


def selftest():
    return [f'{n}: {d}' for n, ok, d in selftest_tests() if not ok]


if __name__ == '__main__':
    a = sys.argv[1:]

    def opt(name, default=None):
        return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default
    if a[:1] == ['list']:
        print(listing(opt('--kind'), int(opt('--n', 5))))
    elif a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else r)
    elif a[:1] == ['mark'] and len(a) >= 3:
        print(json.dumps(mark(parse_ids(a[1]), a[2], opt('--note', ''))))
    elif a[:1] == ['norule'] and len(a) >= 3:
        print(json.dumps(norule(parse_ids(a[1]), a[2], a[3] if len(a) > 3 else '')))
    elif a[:1] == ['backfill-queue']:
        r = backfill()
        r['checks'] = backfill_checks(full='--full' in a)
        r['standing'] = refresh_standing()
        print(json.dumps(r))
    elif a[:1] == ['norule-kind'] and len(a) >= 4:
        print(json.dumps(norule_kind(a[1], a[2], a[3], opt('--standing', 'any'))))
    elif a[:1] == ['renote'] and len(a) >= 4:
        print(json.dumps(renote(parse_ids(a[1]), a[2], a[3])))
    elif a[:1] == ['norule-fails'] and len(a) >= 4:
        print(json.dumps(norule_fails(a[1], a[2], a[3], opt('--rule'), opt('--kindrx'), opt('--skiprx'))))
    elif a[:1] == ['close-by-name']:
        print(json.dumps(close_by_name('--dry' in a)))
    elif a[:1] == ['sweep']:
        print(json.dumps(sweep(dry='--dry' in a, budget=int(opt('--budget', 3000)))))
    elif a[:1] == ['layertest']:      # `layertest N [OFFSET]`: rules_firing vs the layered sweep (cold, then warm) on N unreviewed non-standing rows (the memo is written, nothing else): hit sets must be equal
        c = conn()
        n_, off_ = int(a[1]) if len(a) > 1 else 300, int(a[2]) if len(a) > 2 else 0
        rows_ = c.execute("SELECT rowid, key, field, sentence, sha, standing, failure_note || ' ' || failure_kind FROM dropped_sentences WHERE reviewed = 0 ORDER BY key LIMIT ? OFFSET ?", (n_, off_)).fetchall()
        c.close()
        t0_ = time.time()
        base_ = _sweep_chunk_plain(rows_)
        t1_ = time.time()
        cold_ = _sweep_chunk(rows_)
        t2_ = time.time()
        warm_ = _sweep_chunk(rows_)
        t3_ = time.time()
        bad_ = [(r[0], b, x, w) for r, (_i, b), (_j, x), (_k, w) in zip(rows_, base_, cold_, warm_) if not (set(b) == set(x) == set(w) and x == w)]
        order_ = [r for r in bad_ if set(r[1]) == set(r[2]) == set(r[3])]
        print(json.dumps({'rows': len(rows_), 'differ_sets': len(bad_) - len(order_), 'order_only': len(order_), 'flagged': sum(1 for _i, b in base_ if b), 'plain_s': round(t1_ - t0_, 2), 'layered_cold_s': round(t2_ - t1_, 2), 'layered_warm_s': round(t3_ - t2_, 2), 'examples': bad_[:3]}, default=str))
    elif a[:1] == ['profile']:      # `profile N [OFFSET]`: cProfile of _sweep_chunk on N unreviewed rows (read only, nothing written)
        import cProfile
        import pstats
        c = conn()
        n_, off_ = int(a[1]) if len(a) > 1 else 300, int(a[2]) if len(a) > 2 else 0
        rows_ = c.execute("SELECT rowid, key, field, sentence, sha, standing, failure_note || ' ' || failure_kind FROM dropped_sentences WHERE reviewed = 0 ORDER BY key LIMIT ? OFFSET ?", (n_, off_)).fetchall()
        c.close()
        pr = cProfile.Profile()
        t0_ = time.time()
        pr.enable()
        res_ = _sweep_chunk(rows_)
        pr.disable()
        print('rows', len(rows_), 'seconds', round(time.time() - t0_, 2), 'flagged', sum(1 for _r, h in res_ if h))
        pstats.Stats(pr).sort_stats('cumulative').print_stats(22)
    elif a[:1] == ['resubmit-audit']:      # 2026-12-03: every sentence that ever failed a Haiku / Sonnet check is refused at the door or excused (python/lean/resubmit.py)
        import resubmit as _RS
        _res = _RS.run(budget=int(opt('--budget', 600)), limit=int(opt('--limit', 0)))
        _out = opt('--out')      # output can never be silently empty: with --out the full JSON (failRows included) goes to that file and its path is printed with the counts
        if _out:
            Path(_out).write_text(json.dumps(_res))
            print(json.dumps({k: v for k, v in _res.items() if k != 'failRows'}), 'OUT', _out)
        else:
            print(json.dumps({k: v for k, v in _res.items() if k != 'failRows' or len(v) <= 200}))
    elif a[:1] == ['tmp-styleprof']:
        import cProfile, pstats, io, os as _os, style_rules as _SR
        pr = cProfile.Profile(); c0 = _os.times(); t0 = time.time(); pr.enable(); r = _SR.audit(); pr.disable(); c1 = _os.times()
        s = io.StringIO(); st = pstats.Stats(pr, stream=s); st.sort_stats('tottime').print_stats(14); st.sort_stats('cumulative').print_stats(30)
        print('wall', round(time.time() - t0, 1), 'cpu self', round(sum(c1[:2]) - sum(c0[:2]), 1), 'children', round(sum(c1[2:4]) - sum(c0[2:4]), 1), 'chunks', r['chunks'], 'pullable', r['pullable'], 'rules', sum(v['employers'] for v in r['rules'].values()))
        print(s.getvalue())
    elif a[:1] == ['resubmit-bench']:      # speed measurement (read only; the real memo is not written): resubmit.bench
        import resubmit as _RSB
        print(json.dumps(_RSB.bench(int(a[1]) if len(a) > 1 and a[1].isdigit() else 600, int(opt('--offset', 0)), '--prof' in a)))
    elif a[:1] == ['resubmit-sig']:      # round 27 (speed only): the resubmission check's code signature, for proving which edits move it
        import resubmit as _RS2
        print(_RS2.signature())
    elif a[:1] == ['parity']:
        print(json.dumps(parity()))
    elif a[:1] == ['standing']:
        print(json.dumps(refresh_standing()))
    elif a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    else:
        print(__doc__)
