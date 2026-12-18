"""Guardrails for negative reviews and articles in the summaries (the owner, 2026-11-15, popups: "any negative-source citation", "year stated and matches source"):

    python3 python/lean/negative_articles.py audit [--json]

A summary sentence that cites a source and is negative (negatives.is_negative, or negative wording beside a review or complaint site) must

  1. STATE A YEAR (a four-digit year) so the reader knows when the review or article was published or the matter happened;
  2. that year must be the year of the cited source's own date (the date of its search result, else a /2023/-style URL path, else a year in its title, else the first year in its opening excerpt);
     a cited source with no date at all is flagged: the sentence cannot be matched to anything;
  3. THE EMPLOYER MUST BE NAMED in the cited source (a distinctive word of its name in the source's title, excerpt, domain or URL), so an article about another company of a similar name cannot be cited.

`audit` prints {sentences, flagged: {undated, mismatch, sourceUndated, wrongEntity}, employers, examples} for the go green check (step 4), and the sentences' employers so the writers can fix them.
"""
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))

CITE = re.compile(r'\[(\d+)\]')
YEAR = re.compile(r'\b(19\d\d|20[0-3]\d)\b')      # 1900s too (a 1967 founding year is a year)
URL_YEAR = re.compile(r'/(19\d\d|20[0-3]\d)(?:/|-\d\d|\b)')
COMPLAINT = re.compile(r'glassdoor|indeed\.|trustpilot|bbb\.org|pissedconsumer|ripoffreport|consumeraffairs|comparably|kununu|reddit|complaintsboard', re.I)
STOP = {'inc', 'llc', 'ltd', 'the', 'and', 'for', 'corp', 'corporation', 'company', 'group', 'gmbh', 'services', 'service', 'holdings', 'international', 'global', 'limited', 'health', 'hospital', 'university', 'school', 'schools', 'county', 'city', 'state', 'national', 'center', 'centre', 'systems', 'solutions', 'foundation', 'association', 'community', 'public'}
NEG_ANY = re.compile(r'\b(lawsuit|sued|class action|fine[ds]?|penalt\w*|violation|complain\w*|allegation|alleg\w*|toxic|low rating|unfair|discriminat\w*|harass\w*|layoffs?|laid off|data breach|breach of|scam|unsafe|died|deaths?|burnout)\b', re.I)      # a word list for the owner's negative reviews and articles: broad words (investigation, recall, fraud, injury, negative, poor, strike, turnover) described products and services in 'what it does' sentences and were removed (2026-11-16)


def tokens(name):
    return {t for t in re.split(r'[^a-z0-9]+', str(name).lower()) if len(t) >= 4 and t not in STOP}


def source_year(item):
    d = str(item.get('date') or '')
    m = YEAR.search(d)
    if m:
        return m.group(1)
    m = URL_YEAR.search(str(item.get('url') or ''))
    if m:
        return m.group(1)
    m = YEAR.search(str(item.get('title') or ''))
    if m:
        return m.group(1)
    m = YEAR.search(str(item.get('excerpt') or item.get('passage') or '')[:300])
    return m.group(1) if m else None


def is_candidate(sent):
    """A negative sentence that cites a source (not a 'found no ...' meta sentence)."""
    import negatives as N
    return bool(CITE.search(sent)) and not N.is_negative(sent) and bool(NEG_ANY.search(sent))


def flag_sentence(sent, items_by_n, name):
    """The kinds of rule a negative sentence breaks (undated, mismatch, sourceUndated, wrongEntity) against its cited sources; [] when it is fine."""
    kinds = []
    nm0 = tokens(name)
    cited0 = [items_by_n[c] for c in (int(x) for x in CITE.findall(sent)) if c in items_by_n]
    if cited0 and nm0 and all(any(t in re.sub(r'[^a-z0-9]', '', str(it.get('domain') or '').lower()) for t in nm0) for it in cited0):
        return []      # a sentence that rests on the employer's OWN site is its self-description, not a negative review or article (2026-11-15: "stop identity fraud" in a product description was flagged and rewritten)
    years = set(YEAR.findall(sent))
    if not years:
        kinds.append('undated')
    nm = tokens(name)
    for c in [int(x) for x in CITE.findall(sent)]:
        it = items_by_n.get(c)
        if not it:
            continue
        sy = source_year(it)
        if sy is None:
            kinds.append('sourceUndated')
        elif years and sy not in years:
            kinds.append('mismatch')
        hay = ' '.join(str(it.get(f) or '') for f in ('title', 'excerpt', 'passage', 'domain', 'url')).lower()
        hay_sq = re.sub(r'[^a-z0-9]', '', hay)      # a squashed key (chanzuckerberginitiative) matches 'Chan Zuckerberg Initiative'
        if nm and not any(t in hay or t in hay_sq for t in nm):
            kinds.append('wrongEntity')
    return sorted(set(kinds))


def rule_text(sent, items_by_n):
    ys = []
    for c in [int(x) for x in CITE.findall(sent)]:
        it = items_by_n.get(c)
        ys.append(f"[{c}] source year: {source_year(it) if it else '?'}")
    return ('NEGATIVE ARTICLE RULE (the owner, 2026-11-15): a negative review, article or allegation must state its year, that year must be the year of the cited source ('
            + '; '.join(ys) + '), and the cited source must name this employer. Rewrite with the right year and a source that names the employer, or delete the sentence.')


def _na_one(row):
    """One employer's negative-article sentences: (sentences examined, [(field, kinds, sentence[:200]) for each flagged sentence])."""
    import lean_db as L
    import evidence as EV
    import negatives as N
    key, name, a, i, q = row
    cand = []
    for field, text in (('org', a), ('impact', i), ('qol', q)):
        for sent in L.split_sentences(text or ''):
            if not CITE.search(sent) or N.is_negative(sent):      # is_negative flags "found no ..." meta sentences: those are not negative findings
                continue
            if NEG_ANY.search(sent):
                cand.append((field, sent, [int(x) for x in CITE.findall(sent)]))
    if not cand:
        return (0, [])
    items = {int(x.get('n') or 0): x for x in EV.items(key)}      # VALIDATION of a sentence that already cites a source needs every stored source (limiting it to match-yes made 439 sentences look unmatched
    bad = []
    for field, sent, cites in cand:
        kinds = flag_sentence(sent, items, name or key)
        if kinds:
            bad.append((field, kinds, sent[:200]))
    return (len(cand), bad)


def audit():
    """Chunks of 100 employers in worker processes with the chunk memory (chunkmemo.py; optimize go green 2026-11-20: it was one serial loop of 74 s); the totals and examples are the single-pass ones."""
    import lean_db as L
    import chunkmemo as CM
    G = L.visible_grades()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    rows = [(key, name, a, i, q) for key, name, a, i, q in s.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache') if key in G]
    s.close()
    res, st = CM.run('negative_articles', rows, _na_one, lambda r: '|'.join(str(x) for x in r), lambda x: not x[1], max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_na_one'], 'negative_articles'))
    flagged = {'undated': 0, 'mismatch': 0, 'sourceUndated': 0, 'wrongEntity': 0}
    total = 0
    employers = set()
    examples = []
    for row, (n, bad) in zip(rows, res):
        total += n
        for field, kinds, text in bad:
            employers.add(row[0])
            for k in kinds:
                flagged[k] += 1
            if len(examples) < 40:
                examples.append({'key': row[0], 'field': field, 'kinds': kinds, 'sentence': text})
    return {'sentences': total, 'flagged': flagged, 'flaggedSentences': sum(1 for _ in examples), 'employers': len(employers), 'examples': examples}


def _na_full(row):
    """The FULL negative sentences of one employer that break the rule: [(field, sentence)] (the audit keeps only 200 characters of each)."""
    import lean_db as L
    import evidence as EV
    import negatives as N
    key, name, a, i, q = row
    items = None
    out = []
    for field, text in (('org', a), ('impact', i), ('qol', q)):
        for sent in L.split_sentences(text or ''):
            if not CITE.search(sent) or N.is_negative(sent) or not NEG_ANY.search(sent):
                continue
            if items is None:
                items = {int(x.get('n') or 0): x for x in EV.items(key)}
            if flag_sentence(sent, items, name or key):
                out.append((field, sent))
    return out


def drop(budget_s=600):
    """The owner, 2026-11-25 (popup: "Yes, drop them"): a negative sentence that breaks the year / source / employer rule is DROPPED (tool dropdead through vet.drop_direct: no other rule, not the word floors and not the step 6 coverage guard, refuses it); the coverage checks then re-flag any real matter and the writers add it back correctly. Returns how many sentences were dropped."""
    import time
    import vet
    import chunkmemo as CM
    import lean_db as L
    t0 = time.time()
    s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
    G = L.visible_grades()
    rows = [(key, name, a, i, q) for key, name, a, i, q in s.execute('SELECT employer_key, name, ai_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache') if key in G]
    res, _st = CM.run('negative_articles', rows, _na_one, lambda r: '|'.join(str(x) for x in r), lambda x: not x[1], max(1, min(6, (os.cpu_count() or 4) - 2)), [__file__], per_key=True, reach=(__file__, ['_na_one'], 'negative_articles'))
    n = 0
    for row, (_n, bad) in zip(rows, res):
        if not bad:
            continue
        if time.time() - t0 > budget_s:
            break
        key = row[0]
        gone = {}
        for field, sent in _na_full(row):
            gone.setdefault(field, []).append(sent)
        cur = {'org': row[2] or '', 'impact': row[3] or '', 'qol': row[4] or ''}
        new = {}
        for field, drops in gone.items():
            parts = L.split_sentences(cur[field])
            keep = [x for x in parts if x not in set(drops)]
            if len(keep) < len(parts):
                new[field] = ' '.join(keep)
                n += len(parts) - len(keep)
        if new:
            vet.drop_direct(key, new, s, "negative_articles", {(f_, s_): ("negative_article", "breaks the year / source / employer rule") for f_, ss_ in gone.items() for s_ in ss_})
    s.close()
    return n


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['audit']:
        r = audit()
        print(json.dumps(r) if '--json' in a else json.dumps({k: v for k, v in r.items() if k != 'examples'}, indent=1))
    elif a[:1] == ['drop']:
        print('negative sentences dropped:', drop(int(a[a.index('--budget') + 1]) if '--budget' in a else 600))
    else:
        print(__doc__)
