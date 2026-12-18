"""Step 4 CANDIDATE rules (2026-12-04) from the hand reviews: relative-time wording the older relative_time / relative_date rules do not cover. Pure functions of one sentence; findings() is called through the plug tag 'reltime'.
They are CANDIDATES (rule_status): they count and report but never pull or refuse until golden.py rule-accept.
  rt_now_adverb   "now" as a time adverb before a present-tense verb ("now offers 24/7 access", "now has", "now requires"). ("is/are/has/have now" and "right now" are relative_date's; "now" in a name, "now that", "known now" never match.)
  rt_this_period  "this academic / school / fiscal / calendar year", "this semester / term", and "that|this|last|next <Month>" with NO four-digit year anywhere in the sentence: a summary is read at any time.
  rt_recent_noun  "recent" (not "most recent") before a ranking / award / report / review noun, with no four-digit year in the sentence: it depends on an unstated time.
  rt_plan_undated a present-tense plan ("plans to", "intends to", "is planning to", "is scheduled to") with no four-digit year in the sentence.
selftest: bash python/lean/dbc.sh py lean/rules_dropped_reltime.py selftest ; scan: ... scan [N]"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ('rt_now_adverb', 'rt_this_period', 'rt_recent_noun', 'rt_plan_undated')

CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')
YEAR = re.compile(r'\b(?:19|20)\d\d\b')
QUOTED = re.compile(r'"[^"]*"|“[^”]*”|‘[^’]*’')
MONTHS = 'January February March April May June July August September October November December'.split()

NOW_ADV = re.compile(r"(?<![\w'-])now\s+(?:offers?|offering|has|have|provides?|requires?|serves?|operates?|runs?|includes?|features?|uses?|employs?|hosts?|accepts?|open|available|accepting|hiring|supports?|houses?|owns?|manages?|covers?|lists?|ranks?|holds?|enrolls?|reaches?|exceeds?|totals?|stands?|counts?)\b")
THIS_PERIOD = re.compile(r"\b(?:this|the current|the coming|the upcoming|next|last)\s+(?:academic|school|fiscal|calendar|financial|tax|budget)\s+year\b|\bthis\s+(?:semester|term|quarter)\b|\b(?:that|this|last|next)\s+(?:" + '|'.join(m for m in MONTHS if m != 'May') + r")\b(?!\s+\d)")
RECENT_NOUN = re.compile(r"(?<!most )(?<!Most )\brecent\s+(?:rankings?|awards?|ratings?|surveys?|accolades|recognition|lists?|studies|news|reports?|reviews?|results|data|analyses|analysis)\b")
PLAN = re.compile(r"(?:\b[A-Z][\w.&'-]*\s+|\b(?:It|it|They|they|He|she|She|he|district|school|company|firm|hospital|university|museum|city|county|organi[sz]ation|charity|group|agency|centre|center|college|council)\s+)plans\s+to\b|\b(?:is|are)\s+(?:planning|scheduled)\s+to\b")


def bare(s):
    return QUOTED.sub(' ', re.sub(r'\s+', ' ', CITE.sub('', s))).strip()


def now_adverb(b):
    return bool(NOW_ADV.search(b))


def this_period(b):
    return bool(THIS_PERIOD.search(b)) and not YEAR.search(b) or bool(re.search(r"\b(?:this|the current|the coming|the upcoming)\s+(?:academic|school|fiscal|calendar|financial|budget)\s+year\b|\bthis\s+(?:semester|term)\b", b))


def recent_noun(b):
    return bool(RECENT_NOUN.search(b)) and not YEAR.search(b)


def plan_undated(b):
    return bool(PLAN.search(b)) and not YEAR.search(b) and bool(re.search(r"\bundated\b", b))


FUNCS = (('rt_now_adverb', now_adverb), ('rt_this_period', this_period), ('rt_recent_noun', recent_noun), ('rt_plan_undated', plan_undated))


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    for f, ss in sents.items():
        for s in ss:
            try:
                if not CITE.search(s):
                    continue
                b = bare(s)
                for rule, fn in FUNCS:
                    if fn(b):
                        add(rule, (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    pos = [('rt_now_adverb', 'The YMCA now offers 24/7 access at the branch [17].'),
           ('rt_this_period', 'A millage will fund teacher pay this academic year, a report says [146].'),
           ('rt_this_period', 'The hospital answered with a plan of correction that August [146].'),
           ('rt_recent_noun', 'The school is recognized among the top 20 percent in recent rankings [73].'),
           ('rt_recent_noun', 'The school ranks in recent rankings [71].'),
           ('rt_plan_undated', 'The YMCA plans to take part in Community Day, in an undated source [10].')]
    neg = [('rt_now_adverb', 'Know-how now is gone; the Now Foundation runs 3 clinics [1].'),
           ('rt_this_period', 'The plan was filed that August 2024 [1].'),
           ('rt_recent_noun', 'It serves recent graduates and recent immigrants [1].'),
           ('rt_plan_undated', 'The firm plans to close its plant in 2027 [1].')]
    for r, s in pos:
        if not dict(FUNCS)[r](bare(s)):
            bad.append('miss ' + r)
    for r, s in neg:
        if dict(FUNCS)[r](bare(s)):
            bad.append('false ' + r)
    return bad


def scan(n=25):
    import sqlite3
    import random
    import lean_db as L
    con = sqlite3.connect('file:' + str(HERE / 'lean.sqlite') + '?mode=ro', uri=True)
    rows = con.execute("select key,name,impact_summary,org_summary,qol_summary from answers where status='published'").fetchall()
    hits = {r: [] for r in RULES}
    for key, name, a, b, c in rows:
        sents = {'impact': L.split_sentences(a), 'org': L.split_sentences(b), 'qol': L.split_sentences(c)}
        def add(rule, fs, _k=key):
            hits[rule].append((_k, fs[1]))
        findings(sents, {}, add, name=name)
    random.seed(7)
    for r in RULES:
        h = hits[r]
        print('==', r, len(h), 'sentences', len({k for k, _ in h}), 'employers of', len(rows))
        for k, s in random.sample(h, min(n, len(h))):
            print('  ', k, '|', s[:260])


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_dropped_reltime selftest:', 'ok' if not b else b)
    elif len(sys.argv) > 1 and sys.argv[1] == 'scan':
        scan(int(sys.argv[2]) if len(sys.argv) > 2 else 25)
