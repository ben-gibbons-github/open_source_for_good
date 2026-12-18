"""Owner-question triage (the owner's approval, 2026-10-27, item 8): the owner's questions from the agents' notes, parsed into one list,
grouped by the kind of ruling each needs (so one ruling clears a group), with the employers each names and whether an answer is held on
them. Written to agent/questions/owner_triage.md and summarised on the scoring dashboard (scoring_dashboard.py, "Owner questions").

    python3 python/owner_questions.py                   # parse, write agent/questions/owner_triage.md, print the summary
    python3 python/owner_questions.py mark-settlements  # under each "Coordinator settlement of owner question N" line, the line
                                                         #   "Pending owner confirmation" (once; the owner may override)

What is parsed: "**Owner question (N):**" and "**Owner questions ...:**" paragraphs (their "(N)" items, or their numbered lines), and
"## ..., a question for you" sections. A heading that says "owner ruling" or "answered by the owner" marks its items ruled. A
"Coordinator settlement of owner question N" is a settlement, pending the owner's confirmation until the owner confirms it.
Read-only on the databases (the held answers come from the ai_batch review table, read through a read-only connection).
Tests: python/tests/test_owner_questions.py.
"""
from __future__ import annotations

import datetime
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
QUESTIONS_DIR = ROOT / 'agent' / 'questions'
TRIAGE = QUESTIONS_DIR / 'owner_triage.md'
JOURNAL = ROOT / 'agent' / 'journal.md'
PENDING = 'Pending owner confirmation'
PENDING_LINE = '  Pending owner confirmation (owner_questions.py): the owner may confirm or override this settlement.'
GROUPS = [
    ('subsidiaries', 'Subsidiaries, networks and units: which entity is graded'),
    ('any-death', 'Any death (a death tied to the employer, alleged or found)'),
    ('helped', 'People helped, visits and own counts'),
    ('enrolment', 'Enrolment (students, pupils)'),
    ('accreditation', 'Accreditation and medals'),
    ('permissions', 'Releases refused by permissions'),
    ('identity', 'Identity: which employer a name is'),
    ('other', 'Other rulings'),
]
GROUP_RULES = [
    ('any-death', re.compile(r'\bdeath|\bdied\b|\bkilled\b|\bfatal|\bsuicide|\bmurder|\bshot\b|\bshoot\w*|\battack\w*|\bassault\w*', re.I)),
    ('subsidiaries', re.compile(r'subsidiar|parent|franchis|brand key|member firms?|network|sub-?units?|\bunits?\b|ministry|bureau|department|division', re.I)),
    ('helped', re.compile(r'helped|\bvisits?\b|own counts?|unique people|patients|page views?|\buses\b|\breach\b|beneficiar|people served', re.I)),
    ('enrolment', re.compile(r'enrol|pupils?\b|students?\b|school', re.I)),
    ('accreditation', re.compile(r'accredit|medal|leapfrog|scorecard|\brating\b|\baward', re.I)),
    ('permissions', re.compile(r'permission|refus|may not release|not allowed', re.I)),
    ('identity', re.compile(r'identity|namesake|same name|clash|renam|which (?:company|employer)', re.I)),
]
MARKER = re.compile(r'\*\*\s*Owner questions?\b', re.I)
NUMBER_IN_MARKER = re.compile(r'Owner question \((\d{1,3})\)', re.I)
ENUMERATED = re.compile(r'\((\d{1,3})\)\s')
SETTLEMENT = re.compile(r'Coordinator settlement of owner question (\d{1,3})', re.I)
NUMBERED = re.compile(r'^\s*(\d{1,3})\.\s+(.*)$')
HEADING = re.compile(r'^(#{1,6})\s+(.*)$')
RULED_HEADING = re.compile(r'owner rulings?|answered by the owner', re.I)
ASK_HEADING = re.compile(r'a question for you', re.I)
HELD_NAMES = re.compile(r'\b(?:[A-Z][\w&\'.-]*\s){0,4}(?:University|Hospital|College|Health|Systems?|Group|Inc|Corp|Services|Centers?|Council|District|Clinics?|Foundation|Association|Ltd|LLC|Bank|Department|Ministry|Network|Trust|Partners)\b')


def norm(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', (text or '').lower()).strip()


def clean(text: str) -> str:
    text = re.sub(r'\*\*', '', text or '')
    return ' '.join(text.split())


def group_of(text: str) -> str:
    for name, rule in GROUP_RULES:
        if rule.search(text or ''):
            return name
    return 'other'


def employer_names(text: str) -> list[str]:
    """The employers a question names: a leading "Name:" or "**Name**", and institution-like names in the text (a heuristic)."""
    found: list[str] = []
    m = re.match(r'^\s*(?:\*\*)?([A-Z][^*:(]{2,70}?)(?:\*\*)?\s*[:(]', text or '')
    if m and len(m.group(1).split()) <= 8:
        found.append(m.group(1).strip(' .'))
    for match in HELD_NAMES.finditer(text or ''):
        found.append(match.group(0).strip(' .,'))
    seen, out = set(), []
    for name in found:
        key = norm(name)
        if key and key not in seen and key not in ('owner question', 'owner questions', 'question'):
            seen.add(key)
            out.append(name)
    return out


def title_of(text: str) -> str:
    body = clean(text)
    first = re.split(r'(?<=[.!?])\s', body, maxsplit=1)[0]
    return (first[:110] + '...') if len(first) > 110 else first


def _items_from_marker(paragraph: list[str], start_line: int, file: str) -> list[dict]:
    """The owner-question items of one paragraph (a list of its lines) that starts at START_LINE."""
    text = ' '.join(line.strip() for line in paragraph)
    marker = MARKER.search(text)
    if marker is None:
        return []
    after = text[marker.end():]
    enumerated = list(ENUMERATED.finditer(after))
    items: list[dict] = []
    if enumerated:
        for i, m in enumerate(enumerated):
            end = enumerated[i + 1].start() if i + 1 < len(enumerated) else len(after)
            items.append({'number': int(m.group(1)), 'text': after[m.end():end]})
    else:
        number_match = NUMBER_IN_MARKER.search(text)
        number = int(number_match.group(1)) if number_match else None
        body = re.sub(r'^\s*\(\d{1,3}\)\s*[:.]?', '', after)          # the "(5):" of the header
        body = re.sub(r'^\s*[:.]?\s*\*{0,2}\s*', '', body)
        if number is None and re.match(r'^\s*\(?s?\)?\s*[:.]?\*?\*?\s*$', after):
            return []   # a header alone: its numbered lines are the items (see parse_file)
        items.append({'number': number, 'text': body})
    return [dict(item, file=file, line=start_line + 1) for item in items]


def parse_file(path: Path, settlements_only: bool = False) -> list[dict]:
    """Every owner-question item of one file, and every coordinator settlement (only the settlements when SETTLEMENTS_ONLY: the journal)."""
    file = path.name
    lines = path.read_text().split('\n')
    items: list[dict] = []
    ruled_section = False
    i = 0
    while i < len(lines):
        line = lines[i]
        heading = HEADING.match(line)
        if heading:
            ruled_section = bool(RULED_HEADING.search(heading.group(2)))
            if ASK_HEADING.search(heading.group(2)):
                body = []
                j = i + 1
                while j < len(lines) and not HEADING.match(lines[j]):
                    body.append(lines[j])
                    j += 1
                text = ' '.join(x.strip() for x in body if x.strip())
                items.append({'file': file, 'line': i + 1, 'number': None, 'title': heading.group(2).strip(), 'text': text,
                              'ruled': ruled_section, 'settlement': False, 'heading': heading.group(2).strip()})
            i += 1
            continue
        if not line.strip():
            i += 1
            continue
        start = i
        paragraph = []
        while i < len(lines) and lines[i].strip() and not HEADING.match(lines[i]) and (i == start or not lines[i].startswith('- ')):
            paragraph.append(lines[i])
            i += 1
        settle = SETTLEMENT.search(' '.join(paragraph))
        if settle:
            items.append({'file': file, 'line': start + 1, 'number': int(settle.group(1)), 'title': title_of(' '.join(paragraph)),
                          'text': clean(' '.join(paragraph)), 'ruled': False, 'settlement': True, 'heading': ''})
            continue
        if MARKER.search(paragraph[0]) and any(NUMBERED.match(x) for x in paragraph[1:]):
            # "**Owner questions ...**" with its numbered lines right under it: one item per numbered line
            current = None
            for k, x in enumerate(paragraph):
                m = NUMBERED.match(x)
                if m and (k > 0):
                    current = {'file': file, 'line': start + k + 1, 'number': int(m.group(1)), 'text': m.group(2)}
                    items.append(current)
                elif current is not None:
                    current['text'] += ' ' + x.strip()
            for item in items:
                if item['file'] == file and 'title' not in item and item.get('number') is not None:
                    item['title'] = title_of(item['text'])
                    item['ruled'] = ruled_section
                    item['settlement'] = False
                    item['heading'] = ''
            continue
        if MARKER.search(paragraph[0]) or MARKER.search(' '.join(paragraph)):
            got = _items_from_marker(paragraph, start, file)
            if got:
                for item in got:
                    items.append(dict(item, title=title_of(item['text']), ruled=ruled_section, settlement=False, heading=''))
                continue
            # a header alone: the numbered lines that follow are its items
            j = i
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines) and NUMBERED.match(lines[j]):
                m = NUMBERED.match(lines[j])
                body = [m.group(2)]
                k = j + 1
                while k < len(lines) and lines[k].strip() and not NUMBERED.match(lines[k]) and not HEADING.match(lines[k]):
                    body.append(lines[k].strip())
                    k += 1
                text = ' '.join(body)
                items.append({'file': file, 'line': j + 1, 'number': int(m.group(1)), 'text': text, 'title': title_of(text),
                              'ruled': ruled_section, 'settlement': False, 'heading': ''})
                j = k
                while j < len(lines) and lines[j].strip() == '':
                    break
            i = j
    return [item for item in items if item['settlement'] or not settlements_only]


def summarise(item: dict, held: set[str]) -> dict:
    text = item.get('text', '')
    names = employer_names(text)
    held_names = [n for n in names if norm(n) in held]
    out = dict(item)
    out['group'] = group_of(text + ' ' + item.get('title', ''))
    out['employers'] = names
    out['held_on'] = held_names
    out['status'] = ('pending owner confirmation' if item.get('settlement') else 'ruled' if item.get('ruled') else 'open')
    return out


def held_keys(db_path: Path | None = None) -> set[str]:
    """The normalised keys of the employers with an answer held for review (ai_batch_review, status held); read only."""
    try:
        import ai_batch as ab
        path = db_path or ab.CACHE_DB
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=30)
        try:
            rows = db.execute("SELECT DISTINCT key FROM ai_batch_review WHERE status = 'held'").fetchall()
        finally:
            db.close()
    except (sqlite3.Error, ImportError, OSError):
        return set()
    return {norm(row[0]) for row in rows if row[0]}


def question_files() -> list[Path]:
    return sorted(p for p in QUESTIONS_DIR.glob('*.md') if p.name != TRIAGE.name)


def build(files: list[Path] | None = None, held: set[str] | None = None) -> dict:
    files = files if files is not None else question_files() + [JOURNAL]
    held = held_keys() if held is None else held
    items = []
    for path in files:
        items.extend(summarise(item, held) for item in parse_file(path, settlements_only=(path == JOURNAL)))
    counts = {'total': len(items), 'ruled': sum(1 for i in items if i['status'] == 'ruled'),
              'pending': sum(1 for i in items if i['status'] == 'pending owner confirmation'),
              'open': sum(1 for i in items if i['status'] == 'open'),
              'held': sum(1 for i in items if i['held_on'])}
    groups = {name: [i for i in items if i['group'] == name] for name, _ in GROUPS}
    return {'items': items, 'counts': counts, 'groups': groups}


def render(triage: dict, generated: str) -> str:
    c = triage['counts']
    out = [f'# Owner questions: triage', '',
           f'Generated {generated} by python/owner_questions.py from {len(list(question_files()))} file(s) in agent/questions/. '
           'Regenerate: `python3 python/owner_questions.py`.', '',
           f'**{c["total"]} questions.** Ruled by the owner: {c["ruled"]}. Open: {c["open"]}. Coordinator settlements {PENDING.lower()}: '
           f'{c["pending"]}. Items naming an employer with an answer held: {c["held"]}.', '',
           'Each group needs one ruling: decide the group\'s kind of case once, and every question in it follows (scoringGuide.md holds the '
           'settled cases). Settlements are the coordinator\'s own calls, marked pending until the owner confirms them.', '']
    for name, label in GROUPS:
        items = triage['groups'][name]
        out.append(f'## {label} ({len(items)})')
        out.append('')
        if not items:
            out.append('None.')
            out.append('')
            continue
        out.append(f'One ruling on this kind clears all {len(items)}.')
        out.append('')
        out.append('| # | file | line | question | employers | answer held? | status |')
        out.append('|---|---|---|---|---|---|---|')
        for item in items:
            number = '-' if item['number'] is None else str(item['number'])
            employers = ', '.join(item['employers'][:3]) or '-'
            held = ('yes: ' + ', '.join(item['held_on'])) if item['held_on'] else 'no'
            title = item['title'].replace('|', '/')
            out.append(f'| {number} | {item["file"]} | {item["line"]} | {title} | {employers.replace("|", "/")} | {held.replace("|", "/")} | '
                       f'{item["status"]} |')
        out.append('')
    return '\n'.join(out)


def write_triage(triage: dict | None = None) -> Path:
    triage = triage or build()
    generated = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    TRIAGE.write_text(render(triage, generated))
    return TRIAGE


def summary_for_dashboard(triage: dict | None = None) -> dict:
    triage = triage or build()
    c = triage['counts']
    decided = c['ruled']
    return {'total': c['total'], 'ruled': decided, 'open': c['open'], 'pending': c['pending'], 'held': c['held'],
            'percent': round(100 * decided / c['total']) if c['total'] else 100,
            'groups': [(label, len(triage['groups'][name])) for name, label in GROUPS if triage['groups'][name]]}


def mark_settlements(files: list[Path] | None = None) -> int:
    """Adds PENDING_LINE under each coordinator settlement's paragraph, once (a paragraph that already has the line is left alone).
    Returns the number of lines added."""
    added = 0
    for path in (files if files is not None else question_files() + [JOURNAL]):
        lines = path.read_text().split('\n')
        out, i, changed = [], 0, False
        while i < len(lines):
            if SETTLEMENT.search(lines[i]):
                block = [lines[i]]
                j = i + 1
                while j < len(lines) and lines[j].startswith(' ') and lines[j].strip():   # its indented lines; a bullet ends it
                    block.append(lines[j])
                    j += 1
                out.extend(block)
                if not any(PENDING in x for x in block):
                    out.append(PENDING_LINE)
                    added += 1
                    changed = True
                i = j
                continue
            out.append(lines[i])
            i += 1
        if changed:
            path.write_text('\n'.join(out))
    return added


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == 'mark-settlements':
        print(f'{mark_settlements()} settlement line(s) added')
        return 0
    triage = build()
    path = write_triage(triage)
    s = summary_for_dashboard(triage)
    print(f'{s["total"]} questions: {s["ruled"]} ruled ({s["percent"]}%), {s["open"]} open, {s["pending"]} settlement(s) pending owner '
          f'confirmation, {s["held"]} naming an employer with an answer held. Written: {path}')
    for label, n in s['groups']:
        print(f'  {label}: {n}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
