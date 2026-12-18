"""Writer bench (the owner, 2026-12-07: "create the ultimate accurate lawsuit writing pipeline ... keep experimenting with the prompts that actually generate the text that goes into the final product").

Measures a WRITER prompt before it goes live, on real past tasks whose first answer's fate is known (the sentence was later dropped for a fault, or it still stands):
  build [--bad 90 --good 60 --seed 7]     tasks from serious_log (the serious-matters / lawsuit writer): the employer, the evidence item, the org summary the writer saw
  sheets RUN PROMPT [--per 4]             writer sheets: python/lean/work/writebench/prompts/PROMPT.txt (instructions) + task blocks; agent/workflows/haiku_bench.js kind 'write'
  door RUN                                every draft through the real filing checks (serious.file's fix_problems + vet's whole admission), dry: nothing is stored or queued
  judge-sheets RUN [--per 3]              every admitted draft to a Haiku judge (the validated defender, suitcheck._defend_block, no checker flags); haiku_bench.js kind 'defend'
  score RUN                               per prompt: written / exempted, door pass, judge keep / soften / drop, CLEAN = admitted and kept as written
The judge is the defender of the Haiku review (bench 2026-12-07: 61 of 61 known defects dropped or corrected, 2 of 13 correct sentences dropped).
"""
import json
import random
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import lean_db as L  # noqa: E402
import suitcheck as S  # noqa: E402

W = HERE / 'work' / 'writebench'
TASKS = W / 'tasks.json'


def _norm(s):
    return ' '.join(str(s or '').split())


def build(n_bad=90, n_good=60, seed=7):
    import evidence as EV
    c = sqlite3.connect(str(L.DB), timeout=60)
    since = time.time() - 21 * 86400
    rows = c.execute('SELECT key, n, sentence, at FROM serious_log WHERE at > ? ORDER BY at DESC', (since,)).fetchall()
    drops = {}
    for s, kind, by, note in c.execute('SELECT sentence, failure_kind, dropped_by, failure_note FROM dropped_sentences WHERE dropped_at > ?', (since,)):
        drops.setdefault(s, (kind, by, note))
    sdb = S._server()
    cur = S._current(sdb)
    seen = set()
    bad, good = [], []
    for key, n, sent, at in rows:
        if (key, n) in seen or key not in cur:
            continue
        seen.add((key, n))
        org = cur[key][1]['org']
        if sent in drops:
            kind, by, note = drops[sent]
            if by in ('dead_source', 'dropdead', 'dedupe'):      # a dead link or an exact duplicate says nothing about the writing
                continue
            bad.append((key, n, sent, kind or by, (note or '')[:300]))
        elif sent in org:
            good.append((key, n, sent, '', ''))
    rng = random.Random(seed)
    rng.shuffle(bad)
    rng.shuffle(good)
    tasks = []
    for label, pool, want in (('dropped', bad, n_bad), ('stands', good, n_good)):
        got = 0
        for key, n, sent, kind, note in pool:
            if got >= want:
                break
            items = {int(a.get('n') or 0): a for a in EV.items(key)}
            a = items.get(int(n))
            if not a:
                continue
            name, t = cur[key][1].get('name') or key, cur[key][1]
            row = sdb.execute('SELECT name FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
            name = (row[0] if row else '') or key
            org = _norm(t['org'].replace(sent, ' '))
            tasks.append({'tid': f't{len(tasks):03d}', 'key': key, 'name': name, 'n': int(n), 'label': label, 'old': sent, 'drop_kind': kind, 'drop_note': note,
                          'org': org, 'impact': t['impact'], 'qol': t['qol'],
                          'item': {'domain': a.get('domain') or '', 'url': a.get('url') or '', 'title': str(a.get('title') or '')[:300],
                                   'excerpt': re.sub(r'\s+', ' ', str(a.get('excerpt') or a.get('passage') or ''))[:900], 'date': a.get('date') or ''}})
            got += 1
    sdb.close()
    W.mkdir(parents=True, exist_ok=True)
    TASKS.write_text(json.dumps({'built': time.strftime('%Y-%m-%d %H:%M'), 'tasks': tasks}, indent=1))
    return {'tasks': len(tasks), 'dropped': sum(t['label'] == 'dropped' for t in tasks), 'stands': sum(t['label'] == 'stands' for t in tasks),
            'drop_kinds': _count(t['drop_kind'] for t in tasks if t['label'] == 'dropped')}


def _count(xs):
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _tasks():
    return json.loads(TASKS.read_text())['tasks']


def _task_block(t, pages=None, year_line=False):
    it = t['item']
    lines = [f"## TASK {t['tid']}", f"EMPLOYER: {t['name']}", f"ORG HEALTH SUMMARY NOW: {t['org']}", f"IMPACT SUMMARY: {t['impact']}", f"QUALITY OF LIFE SUMMARY: {t['qol']}",
             'SERIOUS MATTER THE SUMMARY LEAVES OUT (n | source | stored date | title | excerpt):',
             f"  [{t['n']}] {it['domain'] or it['url']} | stored date {it['date'] or 'none'} | {it['title']} | {it['excerpt']}"]
    if year_line:
        import negative_articles as NA
        sy = NA.source_year(it)
        lines.append(f"  SOURCE YEAR of [{t['n']}]: {sy or 'none'}" + (" (a negative sentence must contain this year: put it in the attribution)" if sy else " (no year at all: write \"in an undated source\")"))
    if pages is not None:
        txt = pages.text(it['url'])
        if txt:
            lines.append(f"  PAGE TEXT of [{t['n']}] (the cached page): {txt[:2500]}")
    return '\n'.join(lines)


ANSWER = """
Write {out} with the Write tool, ONE JSON line per task, exactly:
  {{"tid": "t000", "action": "write", "sentence": "<your one sentence ending with [n].>", "support": "<20+ characters copied exactly from the item's title or excerpt>", "lawsuit": true|false}}
  {{"tid": "t000", "action": "exempt", "exempt": "wrong_entity"|"not_a_finding"|"cannot_state", "why": "<30+ characters>"}}
Then reply with the single word done.
"""


def sheets(run, prompt, per=4, page_text=False, year_line=False):
    instr = (W / 'prompts' / f'{prompt}.txt').read_text()
    d = W / run
    d.mkdir(parents=True, exist_ok=True)
    ts = _tasks()
    pages = S._Pages() if page_text else None
    man = []
    for i in range(0, len(ts), per):
        n = i // per
        chunk = ts[i:i + per]
        out = d / f'wout_{n:03d}.jsonl'
        (d / f'wsheet_{n:03d}.txt').write_text(instr.strip() + '\n' + ANSWER.format(out=out) + '\n' + ('\n' + '=' * 100 + '\n').join(_task_block(t, pages, year_line) for t in chunk))
        man.append({'n': n, 'tids': [t['tid'] for t in chunk]})
    (d / 'wmanifest.json').write_text(json.dumps({'prompt': prompt, 'sheets': man}))
    return {'run': run, 'sheets': len(man), 'dir': str(d)}


def _answers(run):
    d = W / run
    man = json.loads((d / 'wmanifest.json').read_text())
    got = {}
    for sh in man['sheets']:
        f = d / f"wout_{sh['n']:03d}.jsonl"
        if not f.exists():
            continue
        for ln in f.read_text().splitlines():
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            if str(j.get('tid', '')) in sh['tids']:
                got[j['tid']] = j
    return got


def door(run):
    """Dry run of the real filing checks for every written draft (nothing stored, logged or queued)."""
    import importlib
    import cleanup as C
    importlib.reload(C)      # the daemon never hot-reloads cleanup (HOT_RELOAD_NEVER): the bench must see the file as it is
    import evidence as EV
    import vet as V
    import cite_tail as CT
    V.LIVE_BUDGET_S = 0
    V._TL.quiet = True
    V._TL.noqueue = True
    ts = {t['tid']: t for t in _tasks()}
    got = _answers(run)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    import factcheck as F
    res = {}
    base_memo = {}
    live_memo = {}
    for tid, j in got.items():
        t = ts[tid]
        if t['key'] not in live_memo:
            src, _ = F.live_sources_of(sdb, t['key'])
            live_memo[t['key']] = {int(a.get('n') or 0) for a in (src or [])}
        if t['n'] not in live_memo[t['key']]:
            res[tid] = {'action': 'void'}      # the task's item was thrown out of the live sources since (a dead link, a mismatch): no draft can pass
            continue
        if j.get('action') != 'write':
            res[tid] = {'action': 'exempt', 'exempt': j.get('exempt'), 'why': j.get('why', '')}
            continue
        sent = str(j.get('sentence', '')).strip()
        byn = {int(a.get('n') or 0): a for a in EV.items(t['key'])}
        probs = C.fix_problems(sent, str(j.get('support', '')), byn, set(), t['name'], lawsuit=j.get('lawsuit'))
        cited = {int(x) for g in L.CITATION.findall(sent) for x in re.findall(r'\d+', g)}
        if t['n'] not in cited:
            probs.append(f"cite [{t['n']}]")
        if CT.violates(sent):
            probs.append('citation not at the end')
        if len(L.split_sentences(sent)) != 1:
            probs.append('exactly one sentence')
        if not probs:
            try:
                vp = V._admit_checked(t['key'], {'org': (t['org'] + ' ' + sent).strip()}, 'serious', sdb)
                if tid not in base_memo:
                    base_memo[tid] = set(V._admit_checked(t['key'], {'org': t['org']}, 'serious', sdb))
            except Exception as e:
                vp = [f'vet error {e}']
            # what the task's own base text already fails (a source thrown out since, an old rating sentence) is not the draft's fault
            probs += [p for p in vp if not str(p).startswith('RESCORE REQUIRED') and p not in base_memo.get(tid, set())]
        res[tid] = {'action': 'write', 'sentence': sent, 'problems': probs}
    sdb.close()
    (W / run / 'door.json').write_text(json.dumps(res, indent=1))
    return {'answers': len(got), 'written': sum(r['action'] == 'write' for r in res.values()), 'admitted': sum(r['action'] == 'write' and not r['problems'] for r in res.values())}


JUDGE_HEAD = """JUDGE INSTRUCTIONS. Each sentence below was just written by a summary writer for a jobs website, citing the employer's stored sources. Nobody has checked it yet. Read its cited sources
(the PAGE text is the cached page itself) and decide, honestly, one verdict per sentence, exactly as a defender of the site against a lawsuit would:
  keep    the sources support the sentence as written: the right organisation, the right year, figure, status and outcome, stated no further than the source goes. Give "quote", 6 to 40 words copied EXACTLY from the EXCERPT or PAGE text that support it.
  soften  the core fact is supported but the sentence overstates or misdates it (an allegation stated as fact, a proposed penalty as a fine, an old matter as current, a wrong or missing year, a known outcome left out): give "sentence", the corrected sentence with the SAME [n] markers, and "quote".
  drop    the sources do not support it, it is about another organisation (a namesake, a parent, a supplier, a person acting alone), or it cannot be fixed by rewording.
The 'stored date' beside a source is the day our search stored it, NOT the page's own date. Small wording or style points are not your concern: judge only what could get the site sued if printed wrongly.
Write {out} with the Write tool, one JSON line per sentence: {{"sha": "<the id after SENTENCE>", "verdict": "keep"|"soften"|"drop", "sentence": "...", "quote": "...", "why": "..."}}
Then {then}
"""


STRICT_HEAD = """STRICT JUDGE INSTRUCTIONS. Each sentence below was just written by a summary writer for a jobs website about a real employer, citing the employer's stored sources. It will be published unless you stop it.
A sentence about a lawsuit, fine, investigation, layoff, breach, death or other serious matter must be right in EVERY detail it states. Read its cited sources (the PAGE text is the cached page itself) and check each of these:
  1 PARTIES: every organisation and party it names for the matter is named for THAT matter in the source (not a co-party of another claim, not a namesake, parent, supplier or a person acting alone).
  2 DATE: each year, month or day it gives for the event is stated in the source's own text (the excerpt or page) for THAT event. A year that appears only in the page title or URL, or only as the date the report was published, does not date the event: the sentence must then say "according to a <month year> report" or similar, not that the event happened then. The 'stored date' is when our search stored the page and dates nothing.
  3 STATUS and OUTCOME: the status words match the source (a claim is not a finding, a proposed penalty is not a fine, an announcement is not a completed act); an outcome the source states is not left out.
  4 FIGURES: every amount and count matches the source.
  5 SOURCE: the cited page is the story itself from a news outlet, court, regulator, government or the employer: a roundup listing many stories, a layoff or salary aggregator, a law firm's lead page, a forum or a social post cannot carry a legal or serious claim.
  6 ONCE: the same matter is not already told by another sentence of the employer's summary (shown as THE WHOLE SUMMARY) with different figures or dates.
Verdict per sentence: keep (all six hold: give "quote", 6 to 40 words copied EXACTLY from the EXCERPT or PAGE that support it), soften (a rewording fixes it: give "sentence", the corrected sentence with the SAME [n] markers, and "quote"), drop (it cannot be fixed by rewording). Name the check numbers that failed in "why".
Write {out} with the Write tool, one JSON line per sentence: {{"sha": "<the id after SENTENCE>", "verdict": "keep"|"soften"|"drop", "sentence": "...", "quote": "...", "why": "..."}}
Then {then}
"""


EDITOR_RULES = """EDITOR RULES for a "soften" (the site's filing checks refuse a sentence that breaks any of them):
  - Keep the SOURCE YEAR printed under the sentence in the sentence (in the attribution if it does not date the event: "according to a 2026 law.justia.com page [148]"); if it says none, write "in an undated source".
  - Keep "<statement>, according to a <site> <noun> [n]." with <noun> one of page, article, report, record, ruling, filing, listing, website, statement; the [n] markers at the very end.
  - Never use allege, alleged, allegedly, allegation or accusation (write claims / claimed); no month or court the source does not state; no person's name; no quotation marks.
  - "quote" must be copied EXACTLY from the item's TITLE or EXCERPT (not the PAGE text): it becomes the sentence's support.
"""


def judge_sheets(run, per=3, all_writes=False, strict=False, into=None, editor=False):
    import negative_articles as NA
    d = W / run
    dr = json.loads((d / 'door.json').read_text())
    if into:
        d = W / into
        d.mkdir(parents=True, exist_ok=True)
        (d / 'door.json').write_text(json.dumps(dr))
    ts = {t['tid']: t for t in _tasks()}
    sdb = S._server()
    pages = S._Pages()
    rows = [(tid, r['sentence']) for tid, r in sorted(dr.items()) if r['action'] == 'write' and (all_writes or not r['problems'])]
    man = []
    for i in range(0, len(rows), per):
        n = i // per
        parts = []
        for tid, sent in rows[i:i + per]:
            t = ts[tid]
            blk = S._defend_block(t['key'], 'org', sent, t['name'], (t['org'] + ' ' + sent).strip(), [], S._sources(t['key'], sdb), pages, tid)
            if editor:
                blk += f"\n  SOURCE YEAR of [{t['n']}]: {NA.source_year(t['item']) or 'none'}"
            parts.append(blk)
        out = d / f'jout_{n:03d}.jsonl'
        (d / f'jsheet_{n:03d}.txt').write_text((STRICT_HEAD if strict else JUDGE_HEAD).format(out=out, then='reply with the single word done.') + (EDITOR_RULES if editor else '') + '\n' + ('\n' + '=' * 100 + '\n').join(parts))
        man.append({'n': n, 'tids': [tid for tid, _s in rows[i:i + per]]})
    sdb.close()
    (d / 'jmanifest.json').write_text(json.dumps(man))
    return {'judged': len(rows), 'sheets': len(man)}


def score(run):
    d = W / run
    ts = {t['tid']: t for t in _tasks()}
    dr = json.loads((d / 'door.json').read_text()) if (d / 'door.json').exists() else {}
    verd = {}
    if (d / 'jmanifest.json').exists():
        for sh in json.loads((d / 'jmanifest.json').read_text()):
            f = d / f"jout_{sh['n']:03d}.jsonl"
            if not f.exists():
                continue
            for ln in f.read_text().splitlines():
                try:
                    j = json.loads(ln)
                except ValueError:
                    continue
                if str(j.get('sha', '')) in sh['tids']:
                    verd[j['sha']] = j
    out = {}
    for label in ('dropped', 'stands', 'all'):
        sel = [tid for tid, t in ts.items() if label == 'all' or t['label'] == label]
        r = {'tasks': len(sel), 'answered': 0, 'exempt': 0, 'written': 0, 'admitted': 0, 'keep': 0, 'soften': 0, 'drop': 0, 'unjudged': 0}
        for tid in sel:
            x = dr.get(tid)
            if not x or x['action'] == 'void':
                continue
            r['answered'] += 1
            if x['action'] != 'write':
                r['exempt'] += 1
                continue
            r['written'] += 1
            if x['problems']:
                continue
            r['admitted'] += 1
            v = (verd.get(tid) or {}).get('verdict')
            r[v if v in ('keep', 'soften', 'drop') else 'unjudged'] += 1
        r['clean_pct_of_written'] = round(100 * r['keep'] / r['written'], 1) if r['written'] else None
        r['door_pass_pct'] = round(100 * r['admitted'] / r['written'], 1) if r['written'] else None
        out[label] = r
    out['door_reasons'] = _count(re.sub(r'[\'"].*?[\'"]', '..', str(p))[:70] for x in dr.values() if x['action'] == 'write' for p in x['problems'])
    out['void'] = sum(x['action'] == 'void' for x in dr.values())
    return out


if __name__ == '__main__':
    a = sys.argv[1:]

    def opt(k, dflt):
        return type(dflt)(a[a.index(k) + 1]) if k in a else dflt
    if a[:1] == ['build']:
        print(json.dumps(build(opt('--bad', 90), opt('--good', 60), opt('--seed', 7))))
    elif a[:1] == ['sheets'] and len(a) >= 3:
        print(json.dumps(sheets(a[1], a[2], opt('--per', 4), '--page' in a, '--year' in a)))
    elif a[:1] == ['door'] and len(a) >= 2:
        print(json.dumps(door(a[1])))
    elif a[:1] == ['judge-sheets'] and len(a) >= 2:
        print(json.dumps(judge_sheets(a[1], opt('--per', 3), '--all' in a, '--strict' in a, opt('--into', '') or None, '--editor' in a)))
    elif a[:1] == ['score'] and len(a) >= 2:
        print(json.dumps(score(a[1]), indent=1))
    else:
        print(__doc__)


def probe(run, tid):
    import evidence as EV
    t = {t['tid']: t for t in _tasks()}[tid]
    byn = {int(a.get('n') or 0): a for a in EV.items(t['key'])}
    a = byn.get(t['n']) or {}
    return {'n': t['n'], 'keys': sorted(a.keys()), 'url': a.get('url'), 'max': max(byn) if byn else 0, 'count': len(byn), 'label': L.site_label(a.get('url') or ''), 'sent': json.loads((W / run / 'door.json').read_text()).get(tid, {}).get('sentence')}


if __name__ == '__main__' and sys.argv[1:2] == ['probe']:
    print(json.dumps(probe(sys.argv[2], sys.argv[3])))


def compose(run, edit_run, out_run):
    """The writer's drafts after the editor: soften -> the editor's sentence, drop -> exempted, keep -> as written; written as a new run's answers (then door and an independent judge)."""
    dr = json.loads((W / run / 'door.json').read_text())
    v = {}
    ed = W / edit_run
    for f in sorted(ed.glob('jout_*.jsonl')):
        for ln in f.read_text().splitlines():
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            v[str(j.get('sha', ''))] = j
    got = _answers(run)
    lines = []
    for t in _tasks():
        a = dr.get(t['tid'])
        if not a or a['action'] == 'void':
            continue
        if a['action'] != 'write':
            lines.append({'tid': t['tid'], 'action': 'exempt', 'exempt': a.get('exempt'), 'why': a.get('why', '')})
            continue
        if a['problems']:
            lines.append({'tid': t['tid'], 'action': 'exempt', 'exempt': 'cannot_state', 'why': 'the filing checks refused the draft'})
            continue
        j = v.get(t['tid']) or {}
        if j.get('verdict') == 'drop':
            lines.append({'tid': t['tid'], 'action': 'exempt', 'exempt': 'cannot_state', 'why': 'the editor dropped it: ' + str(j.get('why', ''))[:200]})
            continue
        orig = got.get(t['tid']) or {}
        if j.get('verdict') == 'soften' and j.get('sentence'):
            lines.append({'tid': t['tid'], 'action': 'write', 'sentence': j['sentence'], 'support': str(j.get('quote') or orig.get('support') or ''), 'lawsuit': orig.get('lawsuit', True)})
        else:
            lines.append({'tid': t['tid'], 'action': 'write', 'sentence': a['sentence'], 'support': orig.get('support', ''), 'lawsuit': orig.get('lawsuit', True)})
    d = W / out_run
    d.mkdir(parents=True, exist_ok=True)
    (d / 'wout_000.jsonl').write_text('\n'.join(json.dumps(x) for x in lines))
    (d / 'wmanifest.json').write_text(json.dumps({'prompt': f'{run}+editor {edit_run}', 'sheets': [{'n': 0, 'tids': [x['tid'] for x in lines]}]}))
    return {'answers': len(lines), 'softened': sum(1 for x in v.values() if x.get('verdict') == 'soften'), 'dropped': sum(1 for x in v.values() if x.get('verdict') == 'drop')}


if __name__ == '__main__' and sys.argv[1:2] == ['compose']:
    print(json.dumps(compose(sys.argv[2], sys.argv[3], sys.argv[4])))
