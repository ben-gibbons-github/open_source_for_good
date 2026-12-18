"""The editor step of the summary writers (the owner, 2026-12-07: "create the ultimate accurate lawsuit writing pipeline ... the highest degree of accuracy, doesn't fail the other checks, and is fast & reliable").

A writer drafts its out file; before it is filed, a separate Haiku EDITOR reads every drafted sentence against its cited sources (the cached page) with a strict checklist (parties, date, status and outcome,
figures, source, told once) and the filing rules, and keeps, corrects or drops it. Writer bench (python/lean/writebench.py, 2026-12-07): sentences the strict judge keeps as written went from 48% (writer alone)
to 79-88% (writer + editor), and the editor's corrections pass the filing checks 94% of the time.

  sheet TOOL SHEET_FILE OUT_FILE      an editor sheet for the drafted sentences of OUT_FILE (TOOL: serious, negatives, addfacts, whatitdoes); prints {edit_sheet, edit_out, then, sentences}.
                                      serious: every sentence; the other writers: only SENSITIVE sentences (legal matters, events, negative findings, ownership, ratings, finances), the rest file as written.
                                      sentences 0 -> nothing to edit: the writer files at once.
  apply TOOL OUT_FILE EDIT_OUT        writes OUT_FILE with the editor's decisions applied (soften -> its sentence and quote; drop -> serious: an exemption with its reason, others: the sentence is removed)
"""
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import suitcheck as S  # noqa: E402

STRICT_HEAD = """EDITOR INSTRUCTIONS. Each sentence below was just drafted by a summary writer for a jobs website about a real employer, citing the employer's stored sources. It will be published unless you stop it.
A sentence about a lawsuit, fine, investigation, layoff, breach, death or other serious matter, or about ownership, ratings or finances, must be right in EVERY detail it states. Read its cited sources (the PAGE text is the cached page itself) and check each of these:
  1 PARTIES: every organisation and party it names for the matter is named for THAT matter in the source (not a co-party of another claim, not a namesake, parent, supplier or a person acting alone).
  2 DATE: each year, month or day it gives for the event is stated in the source's own text (the excerpt or page) for THAT event. A year that appears only in the page title or URL, or only as the date the report was published, does not date the event: the sentence must then say "according to a <year> report" or similar, not that the event happened then. The 'stored date' is when our search stored the page and dates nothing.
  3 STATUS and OUTCOME: the status words match the source (a claim is not a finding, a proposed penalty is not a fine, an announcement is not a completed act); an outcome the source states is not left out.
  4 FIGURES: every amount, count and rating matches the source.
  5 SOURCE: the cited page is the story itself from a news outlet, court, regulator, government or the employer: a roundup listing many stories, a layoff or salary aggregator, a law firm's lead page, a forum or a social post cannot carry a legal or serious claim.
  6 ONCE: the same matter is not already told by another sentence of the employer's summary (shown as THE WHOLE SUMMARY) with different figures or dates.
Verdict per sentence: keep (all six hold: give "quote", 6 to 40 words copied EXACTLY from the EXCERPT or title that support it), soften (a rewording fixes it: give "sentence", the corrected sentence with the SAME [n] markers, and "quote"), drop (it cannot be fixed by rewording). Name the check numbers that failed in "why".
"""

EDITOR_RULES = """FILING RULES for a "soften" (the site's filing checks refuse a sentence that breaks any of them):
  - A negative sentence keeps the SOURCE YEAR printed under it (in the attribution if it does not date the event: "according to a 2026 law.justia.com page [148]"); if it says none, write "in an undated source".
  - Keep "<statement>, according to a <site> <noun> [n]." with <noun> one of page, article, report, record, ruling, filing, listing, website, statement; the [n] markers at the very end.
  - Never use allege, alleged, allegedly, allegation or accusation (write claims / claimed); no month or court the source does not state; no person's name; no quotation marks; no relative time words (recently, currently, now, latest, to date).
  - "quote" must be copied EXACTLY from the item's TITLE or EXCERPT (not the PAGE text): it becomes the sentence's support.
Write {out} with the Write tool, one JSON line per sentence: {{"sid": "<the id after SENTENCE>", "verdict": "keep"|"soften"|"drop", "sentence": "...", "quote": "...", "why": "..."}}
Then run: {then}
"""

FIELD = {'serious': 'org', 'whatitdoes': 'impact'}
EXTRA = re.compile(r'\b(lay(s|ing)? off|laying-off|job cuts?|redundanc\w*|furlough\w*|recall\w*|injur\w*|fatal\w*|abuse\w*|misconduct|fraud\w*|neglect\w*)\b', re.I)
OWN_RATE = re.compile(r'\b(own(ed|er|ers|ership) by|subsidiar\w*|parent (company|group|organi[sz]ation)|acquir\w+|merg(ed|er)|rating|rated|out of (5|five|10)|revenue|deficit|debt|bankrupt\w*|insolven\w*|loss(es)?|fired|resign\w*|strike|unpaid|wage theft|closure|clos(ed|ing) (its|the|down)|cyber\w*|hack\w*|ransomware)\b', re.I)      # 2026-12-08: S.SENSITIVE sent licences, review topics and salary counts to the editor (5 hand-offs, all kept): only ownership, ratings, finances and harms
ADDFACTS_FIELD = {'qolrating': 'qol', 'qolfinding': 'qol', 'financial': 'org', 'impactverified': 'impact', 'impactdoeswell': 'impact'}


def _lines(path):
    out = []
    for ln in Path(path).read_text().splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def _sensitive(sent):
    import handreview as H
    import negative_articles as NA
    return bool(H.CLAIM.search(sent) or NA.NEG_ANY.search(sent) or EXTRA.search(sent) or OWN_RATE.search(sent))


def _entries(tool, lines):
    """(sid, line index, field, list name or None, list index, sentence) for every drafted sentence the editor must read."""
    out = []
    for i, g in enumerate(lines):
        key = str(g.get('key') or '')
        if not key or g.get('exempt') or g.get('notfileable'):
            continue
        if tool == 'negatives':
            for fld in ('impact', 'org', 'qol'):
                for j, x in enumerate(g.get(fld) or []):
                    t = str((x or {}).get('text') or '').strip()
                    if t and _sensitive(t):
                        out.append((f'e{i:02d}{fld[0]}{j}', i, fld, fld, j, t))
            continue
        t = str(g.get('sentence') or '').strip()
        if not t:
            continue
        if tool == 'serious':
            out.append((f'e{i:02d}', i, 'org', None, 0, t))
            continue
        fld = ADDFACTS_FIELD.get(str(g.get('kind') or ''), str(g.get('field') or 'qol')) if tool == 'addfacts' else FIELD.get(tool, 'org')
        if _sensitive(t):
            out.append((f'e{i:02d}', i, fld, None, 0, t))
    return out


def sheet(tool, sheet_file, out_file, *_):
    import negative_articles as NA
    import evidence as EV
    sdb = S._server()
    pages = S._Pages()
    parts = []
    lines = _lines(out_file)
    for sid, i, field, _l, _j, sent in _entries(tool, lines):
        key = str(lines[i]['key'])
        r = sdb.execute(f'SELECT name, {S.COLS[field]} FROM scraped_employer_cache WHERE employer_key = ?', (key,)).fetchone()
        name, summ = (r[0] or key, r[1] or '') if r else (key, '')
        byn = S._sources(key, sdb)
        blk = S._defend_block(key, field, sent, name, (summ + ' ' + sent).strip(), [], byn, pages, sid)
        items = {int(a.get('n') or 0): a for a in EV.items(key)}
        yrs = [f"[{n}]: {NA.source_year(items[n]) or 'none'}" for n in S._cites(sent) if n in items]
        blk += '\n  SOURCE YEAR ' + ', '.join(yrs)
        parts.append(blk)
    sdb.close()
    if not parts:
        return {'edit_sheet': '', 'edit_out': '', 'then': f'nothing to edit: file {out_file} as it is', 'sentences': 0}
    stamp = time.time_ns()
    edit_sheet = HERE / 'work' / f'edit_{tool}_{stamp}.txt'
    edit_out = HERE / 'work' / f'edit_{tool}_{stamp}.out.jsonl'
    then = f'bash python/lean/dbc.sh py lean/writeedit.py apply {tool} {out_file} {edit_out}'
    edit_sheet.write_text(STRICT_HEAD + EDITOR_RULES.format(out=edit_out, then=then) + '\n' + ('\n' + '=' * 100 + '\n').join(parts))
    return {'edit_sheet': str(edit_sheet), 'edit_out': str(edit_out), 'then': then, 'sentences': len(parts)}


def apply(tool, out_file, edit_out):
    lines = _lines(out_file)
    dec = {str(j.get('sid', '')).strip(): j for j in _lines(edit_out)}
    kept = soft = dropped = 0
    missing = []
    gone = set()
    for sid, i, _f, lst, j, _t in _entries(tool, lines):
        d = dec.get(sid)
        if not d or d.get('verdict') not in ('keep', 'soften', 'drop'):
            missing.append(sid)
            continue
        g = lines[i]
        if d['verdict'] == 'drop':
            dropped += 1
            if lst:
                g[lst][j] = None
            elif tool == 'serious':
                lines[i] = {'key': g['key'], 'n': g.get('n'), 'exempt': 'cannot_state', 'why': ('the editor found it cannot be stated accurately: ' + str(d.get('why') or ''))[:400]}
            else:
                gone.add(i)
            continue
        if d['verdict'] == 'soften' and str(d.get('sentence') or '').strip():
            soft += 1
            sup = str(d.get('quote') or '')
            if lst:
                g[lst][j] = dict(g[lst][j], text=str(d['sentence']).strip(), support=sup or g[lst][j].get('support', ''))
            else:
                lines[i] = dict(g, sentence=str(d['sentence']).strip(), support=sup or g.get('support', ''))
        else:
            kept += 1
    if missing:
        return f'REJECTED: no keep / soften / drop line for {", ".join(missing)} in {edit_out}: add them and run apply again'
    out = []
    for i, g in enumerate(lines):
        if i in gone:
            continue
        if tool == 'negatives':
            for fld in ('impact', 'org', 'qol'):
                if isinstance(g.get(fld), list):
                    g[fld] = [x for x in g[fld] if x]
        out.append(g)
    Path(out_file).write_text('\n'.join(json.dumps(x) for x in out) + '\n')
    return f'EDITED {out_file}: {kept} kept, {soft} corrected, {dropped} dropped. Now file it with the tool\'s file command.'


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['sheet'] and len(a) >= 4:
        print(json.dumps(sheet(a[1], a[2], a[3])))
    elif a[:1] == ['apply'] and len(a) >= 4:
        print(apply(a[1], a[2], a[3]))
    else:
        print(__doc__)
