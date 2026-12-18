"""N3, summary yellow flags (the owner, 2026-10-25: "add yellow flags for summaries that mention severe topics ... and for wrong doing
accusatory language. Create a search database of terms to search summaries for & flag them").

Terms: server/data/summary_flag_terms.json (tracked, versioned, editable; M7's medal-text assert reuses its wrongdoing_language terms).
Every live summary sentence (ai_summary, ai_red_flag_summary, ai_impact_summary, employee_qol_summary) is searched; a hit prints a
YELLOW FLAG: key, section, category, term, whether the sentence is attributed (a [N] citation or an attribution phrase) or in OUR OWN
VOICE (louder), and the sentence. Pure absence statements ("Web search found no fraud") and excluded phrases (substance abuse
treatment, criminal justice...) are not flagged. Warns, never fails (exit 0).

    python3 python/summary_flags.py [--key KEY ...] [--show N]

Writes python/experiments/guardrails_batch3/out/summary_flags.tsv and server/cache/summary_flags.json (counts, shown by
`npm run scoring-versions -- report` and the dev start log). Read-only on the database.
"""
from __future__ import annotations

import datetime
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TERMS_FILE = ROOT / 'server' / 'data' / 'summary_flag_terms.json'
DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'
OUT = HERE / 'experiments' / 'guardrails_batch3' / 'out' / 'summary_flags.tsv'
RESULT = ROOT / 'server' / 'cache' / 'summary_flags.json'
CITATION = re.compile(r'\[(\d+(?:\s*[,;–-]\s*\d+)*)\]')
SECTIONS = {'ai_summary': 'record', 'ai_red_flag_summary': 'record', 'ai_impact_summary': 'impact', 'employee_qol_summary': 'workplace'}


def load(file=TERMS_FILE):
    d = json.loads(Path(file).read_text())
    return {'terms': [(t['term'], t['category'], [re.compile(v, re.I) for v in t['variants']]) for t in d['terms']],
            'attribution': re.compile(d['attribution'], re.I), 'absence': re.compile(d['absence'], re.I),
            'exclusions': [re.compile(x, re.I) for x in d['exclusions']], 'version': d['version']}


def sentences(text):
    out = []
    for part in re.split(r'(?<=[.!?])\s+(?=[A-Z"“(])', (text or '').strip()):
        if out and re.search(r'(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Dr|Mr|Mrs|Ms|Jr|Sr|vs|No|approx)|\b[A-Z])\.$', out[-1]):
            out[-1] += ' ' + part
        else:
            out.append(part)
    return [s for s in out if s]


def flag_text(text, terms):
    """[(term, category, sentence, attributed)] for a summary."""
    hits = []
    for sentence in sentences(text):
        if terms['absence'].search(sentence):
            continue
        scrubbed = sentence
        for x in terms['exclusions']:
            scrubbed = x.sub(' ', scrubbed)
        attributed = bool(CITATION.search(sentence) or terms['attribution'].search(sentence))
        for term, category, patterns in terms['terms']:
            if any(p.search(scrubbed) for p in patterns):
                hits.append((term, category, sentence, attributed))
    return hits


def run(keys=None, db_file=DB, terms=None):
    terms = terms or load()
    db = sqlite3.connect(f'file:{db_file}?mode=ro', uri=True, timeout=60)
    flags, employers = [], 0
    for key, *texts in db.execute("SELECT employer_key, ai_summary, ai_red_flag_summary, ai_impact_summary, employee_qol_summary FROM scraped_employer_cache WHERE scorecard_json != ''"):
        if keys and key not in keys:
            continue
        employers += 1
        seen = set()
        for column, text in zip(SECTIONS, texts):
            for term, category, sentence, attributed in flag_text(text, terms):
                if (term, sentence) in seen:
                    continue
                seen.add((term, sentence))
                flags.append({'key': key, 'section': SECTIONS[column], 'category': category, 'term': term, 'own': not attributed, 'sentence': sentence})
    return flags, employers


def main(argv):
    keys = set(argv[argv.index('--key') + 1:]) if '--key' in argv else None
    show = int(argv[argv.index('--show') + 1]) if '--show' in argv else 30
    flags, employers = run(keys)
    own = sum(f['own'] for f in flags)
    by_cat = Counter(f['category'] for f in flags)
    by_field = Counter(f"{f['section']}/{f['category']}{'/own' if f['own'] else ''}" for f in flags)
    if keys is None:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text('key\tsection\tcategory\tterm\tvoice\tsentence\n' + ''.join(
            f"{f['key']}\t{f['section']}\t{f['category']}\t{f['term']}\t{'OWN VOICE' if f['own'] else 'attributed'}\t{f['sentence'][:300]}\n" for f in flags))
        RESULT.write_text(json.dumps({'writtenAt': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'flags': len(flags), 'ownVoice': own,
                                      'employers': employers, 'byCategory': dict(by_cat), 'byField': dict(by_field.most_common(40))}, indent=1))
    for f in sorted(flags, key=lambda f: not f['own'])[:show]:
        print(f"YELLOW FLAG{' (OWN VOICE)' if f['own'] else ''} {f['key']} | {f['section']} | {f['category']} | {f['term']} | {f['sentence'][:200]}")
    print(f'\n{len(flags)} yellow flags in {employers} employers; {own} in our own voice; by category {dict(by_cat)}')
    for term, n in Counter(f['term'] for f in flags).most_common(10):
        print(f'  {n:6d} {term}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
