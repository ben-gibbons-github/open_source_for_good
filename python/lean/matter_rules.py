"""Step 4 rule (2026-12-03): the SAME MATTER TOLD TWICE (finding `samematter`). The Sonnet lawsuit check's fourth question (outcome_ok) failed 166 of 441 rewritten sentences, almost all because the org summary and the QoL
summary (or two org sentences) state the same layoff / WARN notice / data breach / shooting / settlement. dup, dupcontent and dupclaim catch near-identical WORDS; this catches the same EVENT told in different words:
two event sentences of one employer (any of the three summaries) with
  - an event class in common (layoff, breach, death, settlement, lawsuit, closure, strike, fine),
  - a figure in common (a count or amount: 85, 202, 850000, 5 million; never a year, never a citation number),
  - a year in common (when both state one; a sentence with no year matches only through a shared cited source number AND the figure),
  - and a source in common: the same [n], or two pages of the same site (registrable host).
The sentence that is KEPT is the best one: dated to the month, names its source ("according to"), cites the most sources, then the earliest in the order org, qol, impact. The other is dropped by the pull
(style_rules.drop_list, tool dropdead) only when (a) the drop keeps its summary at or above the word floor (vet.FLOORS), (b) it states no year its twin lacks (a second matter), and (c) it does not take several cited pages out of the summaries at once;
the pull then asks vet.coverage_regressions (matter_rules.coverage_safe) and, where dropping the weaker would open a step 6 gap, drops its twin instead or leaves both. A held pair is listed by dry, never a finding.
  python3 matter_rules.py analyze   read-only: classify every stored outcome_ok failure and measure what the rule clears (run it with dbc.sh py lean/matter_rules.py analyze)
  python3 matter_rules.py selftest
"""
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

CLASSES = {
    'layoff': re.compile(r'\b(layoffs?|laid off|lay(?:s|ing)? off|job cuts?|cut(?:s|ting)? (?:\d[\d,]* |about |around |roughly |nearly |more than |over |up to )*(?:jobs|positions|staff|employees|workers)|redundanc\w+|WARN|furlough\w*|eliminat\w+ (?:\d[\d,]* |about |nearly )?(?:positions|jobs)|positions? (?:were |was )?eliminated|let go|downsiz\w+|reduction[s]? in force|workforce reduction)\b', re.I),
    'breach': re.compile(r'\b(data breach(?:es)?|breach(?:ed)?|ransomware|cyber-?attack|hack(?:ed|ers?)?|data leak|leaked|phishing|security incident|compromised|exposed)\b', re.I),
    'death': re.compile(r'\b(shooting|shot|killed|died|deaths?|fatal\w*|homicide|murder\w*|stabb\w+)\b', re.I),
    'settlement': re.compile(r'\b(settle[ds]?|settlement|agreed to pay|will pay)\b', re.I),
    'lawsuit': re.compile(r'\b(sued|lawsuits?|suits?|complaint|class action|plaintiffs?|filed (?:a )?(?:suit|case|claim))\b', re.I),
    'closure': re.compile(r'\b(clos(?:e|es|ed|ing|ure|ures)|shut(?:s|ting)? down|shutter\w*)\b', re.I),
    'strike': re.compile(r'\b(strikes?|struck|walkout|lockout)\b', re.I),
    'fine': re.compile(r'\b(fined|fines?|penalt(?:y|ies)|penali[sz]ed)\b', re.I),
}
YEAR = re.compile(r'\b(19[89]\d|20[0-4]\d)\b')
MONTH = re.compile(r'\b(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.? (?:\d{1,2}, )?(19[89]\d|20[0-4]\d)\b')
FIG = re.compile(r'(?<![A-Za-z\d.])\$?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|thousand)\b|[mMkK]\b)?(?![A-Za-z\d])')
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
_MON = r'(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?'
DAYS = re.compile(r'\b\d{1,2}(?:st|nd|rd|th)? ' + _MON + r'\b|\b' + _MON + r' \d{1,2}(?:st|nd|rd|th)?\b|\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b')
SLD = {'co', 'com', 'org', 'gov', 'ac', 'edu', 'net', 'ne', 'or'}


def _strip(s):
    return CITE.sub('', s)


def figures(s):
    """The counts and amounts a sentence states (years, citation numbers and one-digit numbers excluded), normalised: '$5 million' -> '5000000', '1,200' -> '1200'."""
    out = set()
    for m in FIG.finditer(DAYS.sub(' ', _strip(s))):
        t = m.group(0).lower().replace('$', '').replace(',', '').strip()
        mult = 1
        mm = re.search(r'(million|billion|thousand|m|b|k)$', t)
        if mm:
            mult = {'million': 10**6, 'm': 10**6, 'billion': 10**9, 'b': 10**9, 'thousand': 1000, 'k': 1000}[mm.group(1)]
            t = t[:mm.start()].strip()
        try:
            v = float(t)
        except ValueError:
            continue
        if re.fullmatch(r'(19[89]\d|20[0-4]\d)', m.group(0).strip().rstrip(',')) or v < 10:
            continue
        out.add(str(int(round(v * mult))))
    return out


def classes(s):
    b = _strip(s)
    return {k for k, rx in CLASSES.items() if rx.search(b)}


def years(s):
    return set(YEAR.findall(_strip(s)))


def cited(s):
    return {int(x) for g in CITE.findall(s) for x in re.findall(r'\d+', g)}


def host_of(src):
    u = str((src or {}).get('url') or (src or {}).get('domain') or '').lower()
    m = re.match(r'(?:https?://)?([^/\s?#]+)', u)
    h = (m.group(1) if m else '').split(':')[0]
    parts = [p for p in h.split('.') if p]
    if len(parts) >= 3 and parts[-2] in SLD and len(parts[-1]) == 2:
        return '.'.join(parts[-3:])
    return '.'.join(parts[-2:])


JACC_B = 0.34
JACC_C = 0.25
INFO_LOSS = False      # the owner, 2026-12-03: a sentence that breaks a rule is DROPPED, never held (a second matter in the dropped twin is a gap for the writers, not a reason to keep a violation)
HOLD_MANY_PAGES = False      # the owner, 2026-12-03: switched off (it held a told-twice pair whose drop takes several cited pages out of the summaries)
STOP = set('according about after also another around because before being between could during their there these those through under which while would reports report reported page article says said source website news undated dated their they that this with from have been were will into over only than then when where'.split())


def content_words(s):
    b = _strip(s).lower()
    b = re.sub(r'\baccording to [^,.]*', ' ', b)
    return {w[:6] for w in re.findall(r'[a-z]{4,}', b) if w not in STOP}


def jaccard(a, b):
    wa, wb = content_words(a), content_words(b)
    return len(wa & wb) / len(wa | wb) if len(wa) >= 3 and len(wb) >= 3 else 0.0


def same_matter(a, b, sources):
    """True when sentences a and b state the same event (see the module doc). `sources` = {n: {url, ...}}.
    Always: an event class in common, and no conflicting years. Then one of
      A  a shared figure and the same cited page ([n]);
      A2 a shared figure and two pages of one site, with 0.34+ of the content words in common;
      C  a shared figure, a shared year (both state one) and 0.34+ of the content words in common (two outlets on one matter);
      B  no figure on one side (or neither), the same cited page and 0.25+ of the content words in common."""
    if not (classes(a) & classes(b)):
        return False
    fa, fb = figures(a), figures(b)
    ya, yb = years(a), years(b)
    na, nb = cited(a), cited(b)
    if ya and yb and not (ya & yb):
        return False
    j = jaccard(a, b)
    if fa & fb:
        if na & nb and (ya and yb or j >= JACC_B):
            return True
        if (not ya or not yb) and not (na & nb):
            return False
        ha = {host_of(sources.get(n)) for n in na if n in sources} - {''}
        hb = {host_of(sources.get(n)) for n in nb if n in sources} - {''}
        if na & nb:
            return True
        if ha & hb and j >= JACC_B:
            return True
        return bool(ya and yb and (j >= JACC_B or any(len(x) >= 3 for x in fa & fb)))      # two outlets on one matter: a shared figure of 3+ digits and a shared year are enough
    if (fa and fb) or not (na & nb):
        return False
    return j >= JACC_C


def _score(field, order, s):
    return (bool(MONTH.search(_strip(s))), bool(re.search(r'\baccording to\b', s, re.I)), len(figures(s)), len(cited(s)), -order)


FIELD_ORDER = {'org': 0, 'qol': 1, 'impact': 2}
FLOORS = {'impact': 100, 'org': 50, 'qol': 25}


def _words(t):
    return len(re.findall(r"\S+", CITE.sub('', t or '')))


def pairs(sents, sources, is_event=None):
    """[(drop_field, drop_sentence, keep_field, keep_sentence, ok)] for one employer: sents = {field: [sentence]} ; ok False = the pair is held (floor or a lost source), nothing to drop."""
    items = []
    for f in ('org', 'qol', 'impact'):
        for i, s in enumerate(sents.get(f, [])):
            if s.strip().startswith('Not enough evidence was available') or not cited(s):
                continue
            if is_event is not None and not is_event(f, s):
                continue
            if classes(s):
                items.append((f, s, FIELD_ORDER[f] * 1000 + i))
    out, gone = [], set()
    for x in range(len(items)):
        for y in range(x + 1, len(items)):
            a, b = items[x], items[y]
            if a[1] == b[1] or a[1] in gone or b[1] in gone or not same_matter(a[1], b[1], sources):
                continue
            ranked = sorted((a, b), key=lambda t: _score(t[0], t[2], t[1]), reverse=True)
            keep, drop = ranked
            if drop[0] == 'impact' and drop[1] == (sents.get('impact') or [''])[0]:
                keep, drop = drop, keep      # the impact summary's opening sentence says what the employer does: it is never the one dropped
            def _extra(x, y):      # the years x states that y does not (a second matter in the same sentence)
                return years(x) - years(y)
            info_loss = INFO_LOSS and bool(_extra(drop[1], keep[1]))
            if info_loss and not _extra(keep[1], drop[1]) and not (keep[0] == 'impact' and keep[1] == (sents.get('impact') or [''])[0]):
                keep, drop, info_loss = drop, keep, False      # the other one holds every year of this one: it is the sentence to drop
            live = {f: [t for t in ss if t not in gone and t != drop[1]] for f, ss in sents.items()}
            words_after = {f: _words(' '.join(live[f])) for f in sents}
            ok = not info_loss      # the owner, 2026-12-03: a sentence that breaks a rule is dropped even if that breaks the word floor (the floor path then adds facts or exempts)      # a sentence that also states a year its twin lacks (a second matter) is held, never dropped
            elsewhere = set()
            for f, ss in live.items():
                for t in ss:
                    elsewhere |= cited(t)
            lost = cited(drop[1]) - elsewhere
            kept_hosts = {host_of(sources.get(n)) for n in cited(keep[1]) if n in sources}
            if HOLD_MANY_PAGES and len(lost) > 1 and any(host_of(sources.get(n)) not in kept_hosts for n in lost):
                ok = False      # a drop that would take several cited pages out of the summaries at once is held; one lost page (the second outlet on the same matter) is left to the pull's coverage guard (coverage_safe)
            out.append((drop[0], drop[1], keep[0], keep[1], ok))
            if ok:
                gone.add(drop[1])
    return out


def findings(sents, sources, add, is_event=None):
    """Only a pair that can be dropped safely is a finding (the floor and the citations hold); a held pair is listed by `analyze` / `dry`, never by the audit, so it cannot keep a check red for good."""
    for df, ds, kf, ks, ok in pairs(sents, sources or {}, is_event):
        if ok:
            add('samematter', (df, ds, ks))


def coverage_safe(key, cur, name, drops, keeps=None):
    """(accepted, refused, swapped): the `samematter` drops [(field, sentence)] of one employer that open no gap in a step 6 coverage check (vet.coverage_regressions: a review-site rating, staff finding, impact item, serious matter or
    fairness fact the summaries carried is not left out). Each drop is tried on top of the ones already accepted. keeps = {dropped sentence: its better twin}: when dropping the weaker would open a gap, the TWIN is dropped
    instead (the weaker one holds the evidence the check wants) if that keeps the word floor and opens no gap either; the accepted list then names the twin. A vetting failure refuses nothing."""
    import lean_db as L
    import vet
    accepted, refused, swapped = [], [], []

    def gap(trial):
        new = {f: ' '.join(s for s in L.split_sentences(t or '') if (f, s) not in trial) for f, t in cur.items()}
        try:
            return bool(vet.coverage_regressions(key, cur, new, name)[0]), new
        except Exception:
            return False, new
    for d in drops:
        bad, _new = gap(set(accepted) | {d})
        if not bad:
            accepted.append(d)
            continue
        twin = (keeps or {}).get(d[1])
        alt = next(((f, s) for f, t in cur.items() for s in L.split_sentences(t or '') if s == twin), None) if twin else None
        if alt and alt not in accepted and not (alt[0] == 'impact' and alt[1] == (L.split_sentences(cur.get('impact') or '') or [''])[0]):
            bad2, new2 = gap(set(accepted) | {alt})
            if not bad2 and all(_words(new2.get(f, '')) >= FLOORS[f] for f in FLOORS if f in new2 and _words(cur.get(f, '')) >= FLOORS[f]):
                accepted.append(alt)
                refused.append(d)
                swapped.append(d)
                continue
        refused.append(d)
    return accepted, [x for x in refused if x not in swapped], swapped


def selftest():
    bad = []
    src = {1: {'url': 'https://www.wral.com/a'}, 2: {'url': 'https://wral.com/b'}, 3: {'url': 'https://example.org/c'}}
    a = 'In July 2025 the company laid off 125 workers, according to MetroHealth [1].'
    b = 'The company laid off 125 workers in July 2025 [2].'
    c = 'The firm laid off 125 workers in July 2024 [1].'
    d = 'The firm laid off 40 workers in July 2025 [1].'
    e = 'The firm sold 125 vehicles in July 2025 [1].'
    f = 'The company suffered a data breach affecting 125 people in 2025 [1].'
    if not same_matter(a, b, src):
        bad.append('same figure, year and site, in other words, was not matched')
    if same_matter(a, c, src):
        bad.append('a different year matched')
    if same_matter(a, d, src):
        bad.append('a different figure matched')
    if same_matter(a, e, src):
        bad.append('a sentence with no event class matched')
    if same_matter(a, f, src):
        bad.append('a different event class matched')
    if same_matter(a, 'The vendor cut 40 jobs at a plant in Ohio in July 2025 [3].', src):
        bad.append('an unrelated sentence on another host matched')
    sents = {'org': [a, 'x ' * 60 + '[1].'], 'qol': [b, 'y ' * 30 + '[2].'], 'impact': []}
    ps = pairs(sents, src)
    if not ps or ps[0][1] != b or not ps[0][4]:
        bad.append(f'the dated, named-source sentence was not kept / the other not dropped: {ps}')
    sents2 = {'org': [a], 'qol': [b], 'impact': []}
    ps2 = pairs(sents2, src)
    if not ps2 or not ps2[0][4]:      # the owner, 2026-12-03: a rule violation is dropped even under the word floor
        bad.append('a drop under the word floor was held (it is forced through)')
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['selftest']:
        print(json.dumps(selftest() or 'ok'))
    elif a[:1] == ['analyze']:
        import style_rules as SR
        import lean_db as L
        import lawsuits as W
        db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        rows = db.execute('SELECT key, field, sentence, note, outcome_ok FROM lawsuit_checks WHERE outcome_ok = 0').fetchall()
        TWICE = re.compile(r'twice|three times|four times|told again|tells? (?:the )?same|repeats?\b|repeated|again|duplicat|overlapping|near-identical|same (?:matter|layoff|breach|settlement|notice|point|claim|event|incident)|restates|double', re.I)
        SUPER = re.compile(r'later|stale|followed|subsequent|now reports|grew|raised|omit|leav\w+ (?:out|a|the)|avoid|cleared|denial|donor|reinstat|rescind|reversed|dropped|ended|resolved|expanded|more cuts|additional|not ruled out', re.I)
        fails = {}
        for key, field, sent, note, _ in rows:
            fails.setdefault((key, field, sent), []).append(note)
        cls_count = {'twice_only': 0, 'twice_and_superseded': 0, 'superseded': 0, 'other': 0}
        per_key = {}
        for (key, field, sent), notes in fails.items():
            r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not r:
                continue
            cur = {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''}
            if sent not in L.split_sentences(cur.get(field, '')):
                continue      # rewritten since: no longer in a summary
            note = ' '.join(notes)
            t, s_ = bool(TWICE.search(note)), bool(SUPER.search(note))
            c = 'twice_only' if t and not s_ else 'twice_and_superseded' if t else 'superseded' if s_ else 'other'
            cls_count[c] += 1
            per_key.setdefault(key, []).append((field, sent, c, note))
        print('standing outcome_ok failures (sentence still in a summary):', sum(cls_count.values()), 'employers', len(per_key))
        print('classes', json.dumps(cls_count))
        tot = {'twice_only': 0, 'twice_and_superseded': 0, 'superseded': 0, 'other': 0}
        cleared = {k: 0 for k in tot}
        held_n = 0
        tw_cand, tw_cand_hit = {}, {}
        dropped_n = dropped_emps = 0
        ex = []
        for key, lst in per_key.items():
            r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            sents = {f: L.split_sentences(t or '') for f, t in zip(('org', 'impact', 'qol'), r)}
            ps = pairs(sents, SR.sources_of(key), lambda f, s: W.is_lawsuit(s) or W.is_event(f, s) or True)
            drops = {p[1] for p in ps if p[4]}
            involved = {p[1] for p in ps if p[4]} | {p[3] for p in ps if p[4]}
            held_n += sum(1 for p in ps if not p[4])
            for field, sent, c, note in lst:
                tot[c] += 1
                if c.startswith('twice'):      # a candidate twin still stands: another event sentence with a class in common and a cited page or a figure in common (writers fix pairs while this runs; a failure whose twin is gone cannot be told by any rule)
                    cand = any(s2 != sent and classes(s2) & classes(sent) and (cited(s2) & cited(sent) or figures(s2) & figures(sent)) for ss in sents.values() for s2 in ss)
                    tw_cand[c] = tw_cand.get(c, 0) + int(cand)
                    tw_cand_hit[c] = tw_cand_hit.get(c, 0) + int(cand and sent in involved)
                    if cand and sent not in involved and '--cand' in a:
                        for s2 in [s2 for ss in sents.values() for s2 in ss if s2 != sent and classes(s2) & classes(sent) and (cited(s2) & cited(sent) or figures(s2) & figures(sent))][:2]:
                            print('CAND', key, '| held-pair' if any(sent in (p[1], p[3]) and not p[4] for p in ps) else '| nopair', '| jac %.2f' % jaccard(sent, s2), '| fig', sorted(figures(sent)), sorted(figures(s2)), '| yr', sorted(years(sent)), sorted(years(s2)), '| cites', sorted(cited(sent)), sorted(cited(s2)), '\n    A', sent[:200], '\n    B', s2[:200])
                if sent not in involved and c.startswith('twice') and '--misses' in a:
                    print('MISS', key, '|', field, '|', sent[:230], '\n   NOTE', note[:230])
                    for f2, ss in sents.items():
                        for s2 in ss:
                            if s2 != sent and classes(s2) and cited(s2):
                                print('     ', f2, s2[:200], 'FIG', sorted(figures(s2))[:4], 'CL', sorted(classes(s2)))
                    print('   THIS FIG', sorted(figures(sent)), 'CL', sorted(classes(sent)), 'CITES', sorted(cited(sent)))
                if sent in involved:
                    cleared[c] += 1
                    if len(ex) < 12 and c.startswith('twice'):
                        ex.append((key, [p for p in ps if sent in (p[1], p[3])][0], note[:120]))
        print('failing sentences in a flagged pair (dropped or its twin dropped):', json.dumps(cleared), 'of', json.dumps(tot), 'held pairs', held_n)
        print('twice-class failures with a candidate twin still standing:', json.dumps(tw_cand), ' of those caught by the rule:', json.dumps(tw_cand_hit))
        for e in ex:
            print(json.dumps(e, default=str)[:900])
    elif a[:1] == ['explain']:      # explain KEY~WITH~TILDES: the pairs of one employer with their classes, figures, years, cites
        import style_rules as SR
        import lean_db as L
        key = a[1].replace('~', ' ')
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        sents = {f: L.split_sentences(t or '') for f, t in zip(('org', 'impact', 'qol'), r)}
        for p in pairs(sents, SR.sources_of(key)):
            for s in (p[1], p[3]):
                print(json.dumps({'s': s[:140], 'cl': sorted(classes(s)), 'fig': sorted(figures(s)), 'yr': sorted(years(s)), 'cites': sorted(cited(s))}))
            print('--', p[4])
    elif a[:1] in (['golden'], ['dry']):      # read-only: pairs over the golden set / over every visible employer
        if '--noinfo' in a:
            INFO_LOSS = False
        import style_rules as SR
        import lean_db as L
        sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        keys = list(json.loads((HERE / 'golden.json').read_text())) if a[0] == 'golden' else sorted(L.visible_grades())
        n_ok = n_held = emps = cov_acc = 0
        cov_ref = set()
        cov_swp = 0
        out = []
        for key in keys:
            r = sdb.execute('SELECT ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            if not r:
                continue
            sents = {f: L.split_sentences(t or '') for f, t in zip(('org', 'impact', 'qol'), r)}
            if not any(classes(s) for ss in sents.values() for s in ss):
                continue
            ps = pairs(sents, SR.sources_of(key))
            if any(p[4] for p in ps):
                emps += 1
            if '--cov' in a and any(p[4] for p in ps):
                _acc, _ref, _swp = coverage_safe(key, {'org': r[0] or '', 'impact': r[1] or '', 'qol': r[2] or ''}, SR._name_of(key), [(p[0], p[1]) for p in ps if p[4]], {p[1]: p[3] for p in ps if p[4]})
                cov_swp += len(_swp)
                cov_ref.update(_ref)
                cov_acc += len(_acc)
            n_ok += sum(1 for p in ps if p[4])
            n_held += sum(1 for p in ps if not p[4])
            for p in ps:
                out.append((key, p))
        print(json.dumps({'mode': a[0], 'employers_scanned': len(keys), 'employers_with_drop': emps, 'drops': n_ok, 'held': n_held, 'coverage_accepted': cov_acc, 'coverage_refused': len(cov_ref), 'coverage_swapped_to_twin': cov_swp}))
        ldb = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=120)
        chk = {}
        for k_, s_, ok_ in ldb.execute('SELECT key, sentence, outcome_ok FROM lawsuit_checks WHERE outcome_ok IS NOT NULL'):
            chk.setdefault((k_, s_), []).append(ok_)
        lab = {'pair_has_failing_member': 0, 'pair_all_members_passed': 0, 'pair_unchecked': 0}
        for key, p in out:
            if not p[4]:
                continue
            v = chk.get((key, p[1]), []) + chk.get((key, p[3]), [])
            lab['pair_has_failing_member' if 0 in v else 'pair_all_members_passed' if v else 'pair_unchecked'] += 1
        print(json.dumps({'mode': a[0], 'labelled': lab}))
        feat = {}
        for key, p in out:
            if not p[4]:
                continue
            v = chk.get((key, p[1]), []) + chk.get((key, p[3]), [])
            if not v:
                continue
            wa, wb = content_words(p[1]), content_words(p[3])
            j = len(wa & wb) / max(1, len(wa | wb))
            ft = ('A' if figures(p[1]) & figures(p[3]) else 'B', 'sameN' if cited(p[1]) & cited(p[3]) else 'hostOnly', 'sameField' if p[0] == p[2] else 'crossField', 'j>=.5' if j >= .5 else 'j.3-.5' if j >= .3 else 'j<.3')
            c = feat.setdefault(ft, [0, 0])
            c[0 if 0 in v else 1] += 1
            import random
            if '--samples' in a and 0 not in v and len(feat) >= 0 and random.random() < (0.06 if j < .3 else 0.04):
                print('SAMPLE', ft, key, '\n   DROP', p[0], p[1][:240], '\n   KEEP', p[2], p[3][:240])
        for ft, c in sorted(feat.items()):
            print('FEAT', ft, 'failing', c[0], 'passed', c[1])
        import random
        random.seed(7)
        for key, p in (out if a[0] == 'golden' else random.sample(out, min(30, len(out)))):
            print(json.dumps({'key': key, 'drop': [p[0], p[1][:260]], 'keep': [p[2], p[3][:260]], 'ok': p[4]}))
    else:
        print(__doc__)
