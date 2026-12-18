"""Step 4 CANDIDATE rules (2026-12-04) from the hand reviews: NEAR-DUPLICATE FACTS that dup / dupcontent / dupclaim / rs_repeat / samematter miss. Pure functions of one employer's sentences (all three summaries);
findings() runs through the plug tag 'dups' of style_rules.findings. CANDIDATES (rule_status): they count and report but never pull or refuse until golden.py rule-accept.
  dup_figure_topic     two different sentences of one employer that share the same distinctive figure (a count with 3+ digits, an amount, a percentage or a decimal rating; never a year) AND the word that follows it
                       ("10,500 students", "$295,750 grant", "2.8 on Glassdoor") AND at least four other content words (50% of the shorter sentence). The later / weaker sentence is the finding (dubuque, miami, philadelphia).
  dup_quantity_conflict  two sentences of one employer that give the SAME measured quantity (students, staff / employees, countries, schools, campuses, locations, offices) with DIFFERENT values, neither stating a year
                       the other does not share (dubuque 10,500 / 10,100 / 10,262 students; relief 14 / 15 / 16 countries). The later sentence is the finding; the pull keeps the earlier / better cited one.
The KEPT sentence is the one with the most citations, then the one stating a year, then the earliest in the order of the summaries; the finding is the other (add(rule, (field, sentence, kept_sentence))).
  bash python/lean/dbc.sh py lean/rules_dropped_dups.py selftest"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RULES = ('dup_figure_topic', 'dup_quantity_conflict')

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
YEAR = re.compile(r'\b(19[89]\d|20[0-4]\d)\b')
NUM = re.compile(r'(?<![\w.,])(\$?\d{1,3}(?:,\d{3})+|\$?\d+(?:\.\d+)?)(\s?(?:million|billion|thousand|percent|%))?(?:\s+([A-Za-z][A-Za-z-]*))?')
STOP = set('the a an and or of in on at to for by with from as is are was were be been has have had its their this that these those it which who also than more most over about into per according said says states reported noted not no but'.split())
QUANT = {'student': 'students', 'students': 'students', 'pupil': 'students', 'pupils': 'students',
         'employee': 'staff', 'employees': 'staff', 'staff': 'staff', 'teachers': 'teachers', 'workers': 'staff', 'people': 'staff',
         'country': 'countries', 'countries': 'countries', 'schools': 'schools', 'campuses': 'campuses', 'locations': 'locations', 'offices': 'offices'}
QUANT_RE = re.compile(r'(?<![\w.,$])(\d{1,3}(?:,\d{3})+|\d+)\+?\s+(?:full-time\s+|part-time\s+|enrolled\s+|total\s+|current\s+)?(students|pupils|employees|staff|workers|teachers|countries|schools|campuses|locations|offices)\b', re.I)


def _bare(s):
    return re.sub(r'\s+', ' ', CITE.sub('', s)).strip()


def _words(bare, name):
    nm = set(re.findall(r'[a-z]+', str(name or '').lower()))
    return {w for w in re.findall(r'[a-z]{4,}', bare.lower()) if w not in STOP and w not in nm}


def _figs(bare):
    """{(figure, following word)} for distinctive figures: not a year, 3+ digits or an amount / percentage / decimal."""
    out = set()
    for m in NUM.finditer(bare):
        raw = m.group(1)
        v = raw.replace('$', '').replace(',', '')
        if YEAR.fullmatch(v) and not m.group(2) and '$' not in raw:
            continue
        distinct = (('$' in raw) or bool(m.group(2)) or '.' in v or len(v) >= 3) and not re.search(r'(?:Form|Schedule|No\.|number|#|Title|Section|Chapter|Act)\s*$', bare[max(0, m.start() - 10):m.start()], re.I)
        if not distinct:
            continue
        out.add((raw, (m.group(3) or '').lower() if (m.group(3) or '').lower() not in STOP else ''))
    return out


CONTRAST = re.compile(r"\b(?:differ|differs|lower|higher|rather than|instead|whereas|while|but|however|contradict\w*|conflict\w*)\b", re.I)
HEDGE = re.compile(r'\b(?:nearly|about|around|approximately|roughly|almost|over|more than|at least|up to|some|estimated|under|fewer than|less than)\s*$', re.I)


def _quants(bare):
    """{quantity: (value, hedged)} for a total stated as "<n> students" etc.; a count that is a part of the whole (graduates, per-year, "each", "of") is not a total."""
    out = {}
    for m in QUANT_RE.finditer(bare):
        pre = bare[max(0, m.start() - 14):m.start()]
        post = bare[m.end():m.end() + 25].lower()
        if re.search(r'\b(?:graduat|each|per|every|only|just|of)\b', bare[max(0, m.start() - 25):m.start()].lower()) or re.match(r'\s*(?:graduat|who|per|each)', post):
            continue
        if re.search(r'\d\s*(?:to|and|-|–)\s*$', pre):      # the upper end of a range ("20 to 49 employees") is a size band, not an exact count: two sites' overlapping bands do not conflict (golden, 2026-12-04)
            continue
        out.setdefault(QUANT[m.group(2).lower()], (int(m.group(1).replace(',', '')), bool(HEDGE.search(pre))))
    return out


def _conflict(a, b):
    """Same quantity, different exact values within 25% of each other (a hedged value is an approximation, never a conflict)."""
    if a[1] or b[1] or a[0] == b[0] or min(a[0], b[0]) < 5:
        return False
    return abs(a[0] - b[0]) / max(a[0], b[0]) <= 0.25


def _nums(bare):
    """Every number of a sentence but years, normalised (82% and 82 percent are one)."""
    return {m.group(1).replace(",", "").replace("$", "") for m in NUM.finditer(bare) if not (YEAR.fullmatch(m.group(1).replace(",", "").replace("$", "")))}


def _ncite(s):
    return len(CITE.findall(s))


def _order(items):
    """Best first: most citations, a stated year, then the earliest."""
    return sorted(range(len(items)), key=lambda i: (-_ncite(items[i][1]), 0 if YEAR.search(items[i][1]) else 1, i))


def _flat(sents):
    return [(f, s) for f, ss in sents.items() for s in ss]


def find_pairs(sents, name=''):
    """[(rule, (field, dropped_sentence, kept_sentence))] for one employer."""
    flat = _flat(sents)
    out = []
    info = []
    for f, s in flat:
        b = _bare(s)
        info.append((b, _figs(b), _words(b, name), {y for y in YEAR.findall(b)}))
    seen = set()
    for i in range(len(flat)):
        for j in range(i + 1, len(flat)):
            if flat[i][1] == flat[j][1]:
                continue                                              # exact repeats are dup's
            bi, fi, wi, yi = info[i]
            bj, fj, wj, yj = info[j]
            rule = None
            common = {(a, w) for a, w in fi for b2, w2 in fj if a == b2 and w == w2 and w}
            if common and yi == yj and len(wi & wj - {w for _a, w in common}) >= 4 and len(wi & wj) / max(1, min(len(wi), len(wj))) >= 0.5:
                ni, nj = _nums(bi), _nums(bj)      # the dropped sentence must add NO figure the kept one lacks (a partial overlap carries a second fact: revenue and assets beside revenue and expenses)
                if ni <= nj or nj <= ni:
                    rule = 'dup_figure_topic'
            else:
                qi = _quants(bi)
                qj = _quants(bj)
                if any(k in qj and _conflict(qi[k], qj[k]) for k in qi) and yi == yj:
                    rule = 'dup_quantity_conflict'
            if not rule:
                continue
            best = _order([flat[i], flat[j]])[0]
            if rule == "dup_figure_topic" and ni != nj:
                best = 0 if nj <= ni and not ni <= nj else 1      # keep the one holding the superset of figures
            keep, drop = (i, j) if best == 0 else (j, i)
            if rule == "dup_figure_topic":
                wd, wk = info[drop][2], info[keep][2]
                if len(wd & wk) / max(1, len(wd)) < 0.8 or CONTRAST.search(info[drop][0]) or ("overall" in wd and "overall" not in wk):      # the dropped sentence must be (nearly) all repeated; a sentence that notes a difference is a second fact
                    continue
            k = (rule, flat[drop][1])
            if k in seen:
                continue
            seen.add(k)
            out.append((rule, (flat[drop][0], flat[drop][1], flat[keep][1])))
    return out


def findings(sents, sources, add, cit=None, strip=None, ev=None, name=None, *_a, **_k):
    try:
        for rule, v in find_pairs(sents, name or ''):
            add(rule, v)
    except Exception:
        pass


def selftest():
    bad = []
    nm = 'Dubuque Community Schools'
    a = {'org': ['The district serves 10,500 students in public classrooms and schools each year in the state [1].', 'Its Facebook page shows a B rating of 85 [2].'],
         'qol': ['Dubuque Community Schools serves 10,500 students in the district public classrooms and schools each year in the state, according to the state [3][4].', 'The district has a B rating of 85 on a ratings site [5].'],
         'impact': ['The district reports 10,100 students enrolled [6].']}
    r = find_pairs(a, nm)
    rules = [x[0] for x in r]
    if 'dup_figure_topic' not in rules:
        bad.append('figure_topic')
    if 'dup_quantity_conflict' not in rules:
        bad.append('quantity_conflict')
    ok = {'org': ['The district serves 10,500 students in 2020 [1].', 'It had 10,100 students in 2015 [2].'], 'qol': ['Teachers earn $52,000 on average [3].', 'Principals earn $98,000 on average [4].']}
    if find_pairs(ok, nm):
        bad.append('false hit: %s' % find_pairs(ok, nm))
    return bad


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_dropped_dups selftest:', 'ok' if not b else b)
    elif len(sys.argv) > 2 and sys.argv[1] == 'eval':      # eval KEY: the pairs found in one employer's stored summaries
        import sqlite3
        import lean_db as L
        con = sqlite3.connect('file:%s?mode=ro' % L.DB, uri=True)
        r = con.execute('select name, org_summary, impact_summary, qol_summary from answers where key=?', (sys.argv[2].replace('~', ' '),)).fetchone()
        sn = {'org': L.split_sentences(r[1]), 'impact': L.split_sentences(r[2]), 'qol': L.split_sentences(r[3])}
        for rule, (f, d, k) in find_pairs(sn, r[0]):
            print(rule, '\n  DROP', f, d[:300], '\n  KEEP', k[:300])
    elif len(sys.argv) > 2 and sys.argv[1] == 'sample':      # sample N [RULE]: N random live hits with both sentences, for the strict read
        import random
        import sqlite3
        import lean_db as L
        con = sqlite3.connect('file:%s?mode=ro' % L.DB, uri=True)
        rows = con.execute('select key, name, org_summary, impact_summary, qol_summary from answers where hide is null or hide=0').fetchall()
        random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 7).shuffle(rows)
        n, got, want = int(sys.argv[2]), 0, (sys.argv[3] if len(sys.argv) > 3 else None)
        for key, name, o, i, q in rows:
            sn = {'org': L.split_sentences(o), 'impact': L.split_sentences(i), 'qol': L.split_sentences(q)}
            for rule, (f, d, k) in find_pairs(sn, name):
                if want and rule != want:
                    continue
                print('#%d %s %s\n  DROP[%s] %s\n  KEEP %s' % (got + 1, key, rule, f, d[:260], k[:260]))
                got += 1
                break
            if got >= n:
                break
