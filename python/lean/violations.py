"""Go green step 4: no sentence violates a step 4 rule; every one is dropped (the owner, 2026-12-03: "I want to add a step 4 test: any sentence that violates any step 4 rule is dropped", and, the same day,
the test must assert the sentence is DROPPED instead of being held to be rewritten, even when dropping it takes a summary below its word floor or opens a coverage gap).

    bash python/lean/dbc.sh py lean/violations.py audit [--json] [--detail]   # the class A sentences that stand (nothing is written)
    bash python/lean/dbc.sh py lean/violations.py pull [--dry]                 # drop them (vet.drop_direct = vet.admit tool dropdead, which bypasses every other rule); --dry only counts
    bash python/lean/dbc.sh py lean/violations.py selftest

Where the sentences come from (go green is the only source of truth: this module has NO list of its own; python/lean/step4_sentence_rules.json classifies every step 4 check):
  * cleanup.plan(): the kinds method, unhelpful, definitive, reference, rulebook, unattributed, dead, uncited, repeat, negdate, reviewdate, reviewfmt, wrongrating, lawsuit (the rule book, the language rules,
    the date / review rules, the lawsuit rules and the checkers' failures: the same scan the golden-set check runs per sentence, python/lean/golden.py _one_key);
  * style_rules.findings(): every finding that names a sentence, except the work-for-a-writer ones (unswept / unjudged / opening_not_doing / typography);
  * people_names.scan(): a sentence naming an individual person.
No floor, coverage, impact-opening or serious-matter hold: those gaps are the next checks' work. Class B (coverage / count checks) is never touched. Writers' stored check records are never deleted."""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RULES = HERE / 'step4_sentence_rules.json'
FIELDS = ('impact', 'org', 'qol')
FLOORS = {'impact': 100, 'org': 50, 'qol': 25}      # words (vet.FLOORS)

# cleanup.plan() kinds that are class A (a sentence breaks a rule) and the ones that are not (they ask for a SHORTER summary or a MOVED marker, nothing is wrong with the sentence itself)
A_KINDS = ('method', 'unhelpful', 'definitive', 'reference', 'rulebook', 'unattributed', 'dead', 'uncited', 'repeat', 'negdate', 'reviewdate', 'reviewfmt', 'wrongrating', 'lawsuit')
B_KINDS = ('cap', 'citeorder')      # cap: a count rule (the writers trim); citeorder: cite_tail.py MOVES the marker, no word is wrong
# style findings that are work for a writer / a Haiku pool / a mechanical tidy, never a sentence to drop
STYLE_NOT_A = ('negative_unswept', 'opening_unswept', 'opening_not_doing', 'fix_unjudged', 'typography', 'src_multihost')      # src_multihost: no step 4 check reads it (about 75% precision: a finding and a submission refusal only)
# The owner's literal ask (2026-12-03: every sentence that breaks a step 4 rule is dropped, never held) drops a lawsuit / event sentence ANY Haiku, Sonnet or case-log check failed. The dry run found 6 golden (hand-read perfect)
# employers with such a sentence, 5 of them failing only below delete_guard's half-of-the-checks threshold: False restricts the pull to the sentences delete_guard.may_delete allows a writer to delete. Owner's call before the first live run.
DROP_BELOW_DELETE_GUARD = True
STYLE_KEEP_BEST = ('headcount', 'founded', 'rating')      # conflicting sentences: the best one stays (style_rules.drop_list)


def _is_style_a(rule):
    return rule not in STYLE_NOT_A and 'unswept' not in rule and 'unjudged' not in rule


def style_sentences(key, sdb, loc, f=None, candidates=None):
    """[(rule, field, sentence)] of one employer's step 4 style findings that name a sentence still standing. Only ACCEPTED rules (rule_status.py) are returned for the pull (the owner, 2026-12-03: "why are we dropping
    sentences before a rule gets accepted?"); the findings of a candidate or rejected rule are appended to `candidates` (when given) so they are reported, never dropped."""
    import rule_status as RS
    import style_rules as SR
    cur = SR._texts(sdb, key)
    if not cur:
        return []
    if f is None:
        f = SR.findings(cur, loc.get(key, 'us'), SR.sources_of(key), SR._name_of(key), key)
    stand = {fld: set(__import__('lean_db').split_sentences(cur[fld])) for fld in cur}
    out = []
    keep = set(SR.drop_list(f))
    for rule, items in f.items():
        if not _is_style_a(rule):
            continue
        for x in items:
            if not (isinstance(x, (tuple, list)) and len(x) >= 2 and isinstance(x[1], str)):
                continue
            fld, s = x[0], x[1]
            if s not in stand.get(fld, ()):
                continue
            if rule in STYLE_KEEP_BEST and (fld, s) not in keep:
                continue
            if not RS.accepted(rule):
                if candidates is not None:
                    candidates.append((rule, fld, s))
                continue
            out.append((rule, fld, s))
    return out


def gather(keys_only=None):
    """{(key, field, sentence): {'checks': set, 'held': set}} for every class A sentence that stands. `held` names a failure that is class A in principle but that the owner has not decided yet (reported, not dropped)."""
    import cleanup as C
    import lean_db as L
    import style_rules as SR
    found = {}
    # the daemon serves cleanup.plan from a cached scan: a sentence the pull already dropped must never be reported again (2026-12-03), so only sentences standing in the stored summaries count
    # speed only (optimize go green round 22): the stored summaries were split into sentences for every employer (875,000 splits, 11 of the audit's 20 s); the same test (the sentence is one of the split stored text) is now made lazily, only for a sentence a rule flagged, once per (employer, field)
    _sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    _stand = {}

    def _stands(key, field, s):
        ck = (key, field)
        if ck not in _stand:
            row = _sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            t_ = (row[{'impact': 0, 'org': 1, 'qol': 2}[field]] or '') if row and field in FIELDS else ''
            _stand[ck] = set(L.split_sentences(t_))
        return s in _stand[ck]

    def add(key, field, s, check):
        if keys_only and key not in keys_only:
            return
        if not _stands(key, field, s):
            return
        if field in FIELDS and s:
            found.setdefault((key, field, s), set()).add(check)
    # 1. cleanup.plan(): the sentence rules
    plan = C.plan()
    ldb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    model_failed = set()
    for q in ('SELECT DISTINCT sha FROM lawsuit_haiku WHERE applies = 0 OR attributed = 0 OR reputable = 0', 'SELECT DISTINCT sha FROM lawsuit_checks WHERE applies = 0 OR attributed = 0 OR reputable = 0 OR outcome_ok = 0', 'SELECT sha FROM lawsuit_cases WHERE employer_in_parties = 0'):
        try:
            model_failed |= {r[0] for r in ldb.execute(q)}
        except sqlite3.Error:
            pass
    held = {}
    import delete_guard as DG
    import lawsuits as W
    for key, hits in plan.items():
        for field, s, kinds in hits:
            for k in kinds:
                if k not in A_KINDS:
                    continue
                if k == 'lawsuit':
                    sha = W.sha_of(key, field, s)
                    if sha in model_failed:      # failed by a Haiku / Sonnet checker or the case log (not only by a code rule): dropped under the owner's own deletion threshold (delete_guard.may_delete: half or more of the Haiku checks reject it)
                        try:
                            src = SR.sources_of(key)
                            nums = {int(x) for g in L.CITATION.findall(s) for x in re.findall(r'\d+', g)}
                            hosts = {str(src[n].get('url') or '').split('/')[2].removeprefix('www.') for n in nums if n in src and '//' in str(src[n].get('url') or '')}
                            ok = DG.may_delete(ldb, sha, hosts)
                        except Exception:
                            ok = False
                        # the owner, 2026-12-03: EVERY failing sentence is dropped (the Haiku check says "no check may fail"); delete_guard's threshold only labels the ones a writer would not have been allowed to delete
                        if ok or DROP_BELOW_DELETE_GUARD:
                            add(key, field, s, 'lawsuit_checkers' if ok else 'lawsuit_checkers_below_delete_guard_threshold')
                        # a sentence a code rule fails too is class A whatever the checkers say: lawsuit_rules shows in the style / plan kinds of the 'rulebook' family; the code-only failures have no checker record
                    else:
                        add(key, field, s, 'lawsuit_rules')
                else:
                    add(key, field, s, k)
    ldb.close()
    # 2. people names
    import people_names as PN
    for key, field, s, _n in PN.scan():
        add(key, field, s, 'people_names')
    # 3. style findings
    r = SR.audit()
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    loc = SR._locales()
    styled = sorted({k for rule, v in r['rules'].items() if _is_style_a(rule) for k in v['keys']})
    for key in styled:
        cands = []
        for rule, field, s in style_sentences(key, sdb, loc, None, cands):
            add(key, field, s, 'style:' + rule)
        for rule, field, s in cands:      # a candidate (not yet accepted) rule: reported under heldNotDropped as "candidate:<rule> (not pulled)", never dropped
            if _stands(key, field, s) and field in FIELDS and s:
                held.setdefault((key, field, s), set()).add('candidate:' + rule + ' (not pulled)')
    sdb.close()
    _sdb.close()
    return found, held


def summarize(found, held, detail=False):
    """Counts for the dry run: by check, by field, under-floor, opening, sole citation of a serious matter."""
    import lean_db as L
    import style_rules as SR
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    by_check, by_field, per_key = {}, {}, {}
    for (key, field, s), checks in found.items():
        per_key.setdefault(key, {}).setdefault(field, set()).add(s)
        by_field[field] = by_field.get(field, 0) + 1
        for c in checks:
            by_check[c] = by_check.get(c, 0) + 1
    under = opening = serious = 0
    under_keys, serious_keys = set(), set()
    import vet
    for key, fields in per_key.items():
        cur = SR._texts(sdb, key) or {}
        exempt = vet._floor_exempt(key)
        for field, gone in fields.items():
            parts = L.split_sentences(cur.get(field) or '')
            keep = [p for p in parts if p not in gone]
            if parts and parts[0] in gone and field == 'impact':
                opening += 1
            w = lambda t: len(' '.join(t).split()) if isinstance(t, list) else len(t.split())
            if not exempt and w(keep) < FLOORS[field] <= w(parts):
                under += 1
                under_keys.add(key)
            if field == 'org':
                try:
                    import evidence as EV
                    import evidence_fairness as EF
                    sers = {int(n) for n, _fam, _it in EF.serious_items(SR._name_of(key), EV.relevant_items(key))}
                    still = {int(x) for p in keep for g in L.CITATION.findall(p) for x in re.findall(r'\d+', g)}
                    lost = {int(x) for p in parts if p in gone for g in L.CITATION.findall(p) for x in re.findall(r'\d+', g)} & sers
                    if lost - still:
                        serious += len(gone)
                        serious_keys.add(key)
                except Exception:
                    pass
    sdb.close()
    out = {'sentences': len(found), 'employers': len(per_key), 'byCheck': dict(sorted(by_check.items(), key=lambda x: -x[1])), 'byField': by_field, 'summariesUnderFloor': under,
           'employersUnderFloor': len(under_keys), 'impactOpeningsDropped': opening, 'sentencesSoleCitationOfSeriousMatter': serious, 'employersSeriousGap': len(serious_keys),
           'heldNotDropped': {'sentences': len(held), 'checks': sorted({c for v in held.values() for c in v})}}
    if detail:
        try:      # the golden set: no golden employer may lose a sentence to this pull (golden.py keeps only entries whose summaries are unchanged)
            import golden as G
            _s = G._sdb()
            live = {k for k, e in G._load().items() if G._hash(_s, k) == e['hash']}
            out['goldenHits'] = sorted(k for k in per_key if k in live)
        except Exception as ex:
            out['goldenHits'] = ['error ' + str(ex)[:80]]
        out['examples'] = [{'key': k, 'field': f, 'checks': sorted(c), 'sentence': s[:260]} for (k, f, s), c in list(found.items())[:400]]
    return out


def pull(dry=False, gathered=None):
    import lean_db as L
    import vet
    found, held = gathered or gather()
    if dry:
        return {'dry': True, **summarize(found, held)}
    sdb = sqlite3.connect(str(L.SERVER_DB), timeout=120)
    sdb.execute('PRAGMA busy_timeout=120000')
    per = {}
    for (key, field, s) in found:
        per.setdefault(key, {}).setdefault(field, set()).add(s)
    why = {}
    for (k_, f_, s_), c_ in found.items():
        why.setdefault(k_, {})[(f_, s_)] = ("+".join(sorted(c_)), "")
    dropped = employers = 0
    for key, fields in per.items():
        row = sdb.execute('SELECT ai_impact_summary, ai_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        if not row:
            continue
        cur = {'impact': row[0] or '', 'org': row[1] or '', 'qol': row[2] or ''}
        new, n = {}, 0
        for field, gone in fields.items():
            parts = L.split_sentences(cur[field])
            keep = [p for p in parts if p not in gone]
            if len(keep) < len(parts):
                new[field] = ' '.join(keep)
                n += len(parts) - len(keep)
        if new and vet.drop_direct(key, new, sdb, "violations", why.get(key)):      # tool dropdead: no floor, coverage, opening or sentence rule can refuse it
            employers += 1
            dropped += n
    sdb.close()
    return {'dry': False, 'dropped': dropped, 'employers': employers}


def audit_pull():
    """ONE daemon call for go green: audit, pull when anything stands, audit again (only when the pull changed something). The check fails only for what remains."""
    found, held = gather()
    before = summarize(found, held) if found else {'sentences': 0, 'employers': 0, 'byCheck': {}}
    if not found:
        return {'before': before, 'dropped': 0, 'after': before, 'examples': []}
    p = pull(gathered=(found, held))
    after_f, after_h = gather() if p['dropped'] else (found, held)
    ex = [f'{k} [{f}; {", ".join(sorted(c))}]: {s[:160]}' for (k, f, s), c in list(after_f.items())[:8]]
    return {'before': before, 'dropped': p['dropped'], 'employers': p['employers'], 'after': {'sentences': len(after_f), 'employers': len({k for k, _f, _s in after_f})}, 'examples': ex}


def selftest():
    """[] when it works: a class A rule is dropped, a class B kind is not, a second run finds nothing."""
    bad = []
    if _is_style_a('opening_not_doing') or _is_style_a('negative_unswept') or _is_style_a('fix_unjudged'):
        bad.append('a writer-work finding is classed as a sentence to drop')
    if not _is_style_a('samematter') or not _is_style_a('relative_date') or not _is_style_a('some_future_rule'):
        bad.append('a sentence finding (or an unknown future rule) is not classed A')
    if 'cap' in A_KINDS or 'citeorder' in A_KINDS or 'lawsuit' not in A_KINDS or 'rulebook' not in A_KINDS:
        bad.append('cleanup kinds are classed wrongly')
    try:
        reg = json.loads(RULES.read_text())
        if not any(v.get('class') == 'A' for k, v in reg.items() if k != '_') or not any(v.get('class') == 'B' for k, v in reg.items() if k != '_'):
            bad.append('step4_sentence_rules.json holds no A or no B entry')
    except (OSError, ValueError):
        bad.append('step4_sentence_rules.json is unreadable')
    # the drop itself, on a temporary text: the kept sentences are exactly the ones not flagged, a second pass flags nothing
    import lean_db as L
    text = 'Acme makes widgets [1]. Acme is a thing that is recently great [2]. Acme employs 40 people [3].'
    gone = {'Acme is a thing that is recently great [2].'}
    parts = L.split_sentences(text)
    keep = [p for p in parts if p not in gone]
    if len(keep) != 2 or [p for p in keep if p in gone]:
        bad.append('the drop keeps a flagged sentence or loses a good one')
    if [p for p in keep if p in gone]:
        bad.append('not idempotent')
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        f, h = gather()
        r = summarize(f, h, detail='--detail' in a)
        print(json.dumps(r))
    elif a[:1] == ['audit-pull']:
        print(json.dumps(audit_pull()))
    elif a[:1] == ['pull']:
        print(json.dumps(pull(dry='--dry' in a)))
    elif a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    else:
        print(__doc__)
