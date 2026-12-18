"""Work packets (the owner, 2026-10-27: "we need to pre-warm as much of the tooling as we possibly can ... pre-determine which data it
needs and feed it in ahead of time"; target about 60 employers an hour with the agents working together).

A packet is ONE text an agent reads instead of making its own tool calls to find its data. It holds, in this order:

    1. the phase's rules, exactly as `manual.py show` prints them today (the stored full text of the session, seal removed);
    2. every item the agent needs, printed WHOLE with its receipt code. Each item goes through the evidence gateway's own printing
       (evidence_gateway.view_text / items_text, which log every item to the session), so `add` verifies the receipts exactly as it
       does for an item the agent opened by hand;
    3. the precomputed check inputs: the omission gate's serious-matter items with their matched words, the conflicting-figure
       scan, the rating pages with their stated review counts and whether each passes the 10-review rule, the items that state a
       separation (hand_claim_checks);
    4. for a checker or verifier: the draft (or the verifier's copy) and, for a verifier, the findings files of the round;
    5. a pre-filled answer skeleton: the receipts line for the items printed, a `considered:` stub per serious-matter item, the
       support-line slots of each summary sentence, or the findings line template;
    6. the seal line, last (the packet ends with the seal, as the plain text does; `evidence_gateway.verify_seal` checks it).

    python3 python/manual.py render-next --key K --tag RUN --step round1 --packet     # the session is rendered with a packet
    python3 python/manual.py show --session S                                         # the core rules, the packet's path, its pages, the seal

2.2.0-prep (packets 1.1.0): the packet is written to a file at render time, /tmp/jsfg-hand-answers/NAME_packet.txt (render_packet; its
sha256 and page count are kept with the render). `show` prints only the phase's core rules, the path, the page count and the SEAL line
(under 15 KB, so the Bash tool never previews it). The agent reads the file page by page with `files.py read PATH --session S --page N`.
A writer's packet puts the items the checks flag first, each item once (flagged_first), and drops the Facts block, which repeats item text.

`hand_score.py add --dry-run --all-problems` (dry_report) runs every gate and every check and reports EVERY problem at once, each
with the answer's line to change (the default dry run stops at the first gate that refuses).

Tests: python/tests/test_packets_2_1_0.py (fixtures only; the receipts databases are temporary files).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evidence_gateway as eg  # noqa: E402
import files as broker  # noqa: E402  (2.2.0-prep: the page size and the page cutter of a packet file)

PACKET_VERSION = '1.4.1'   # 1.4.1 (2026-10-31, the owner: route everything through the daemon): every command a packet tells the agent to run is the `python3 python/daemon.py call SESSION -- python3 python/<script> ...` form (the bare form was refused by the hook, ~150 wasted turns an hour). 1.4.0 (manual 2.5.0, 9.130.0): the section_draft packet (one section writer's items, skeleton and checks) and the section dry check
# 1.3.0 (manual 2.4.0, 9.129.0): the item_notes packet (a shard of one employer's items) and a writer's NOTES section
# 1.2.0 (manual 2.3.0, 9.128.4): a full re-record's packet holds the hand-scoring brief (its BRIEF section)
BRIEF_FILE = Path(__file__).resolve().parent.parent / 'agent' / 'hand_score_brief.md'
SHOW_LIMIT = 15000   # `show` prints under this many characters (2.2.0-prep)
PHASES_WITH_PACKETS = ('full_rerecord', 'section_check', 'verify', 'item_notes', 'section_draft')
CODE_LINE = re.compile(r'\[(\d+) code ([a-z2-7]{6})\]')
SECTION_NAMES = {'audit': ['audit'], 'impact': ['impact', 'medals'], 'qol': ['qol']}
SUMMARY_TAGS = ('audit', 'impact', 'qol')
DDL = """
CREATE TABLE IF NOT EXISTS packet_renders (session TEXT PRIMARY KEY, params TEXT NOT NULL, at_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS packet_shows (id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, text_sha TEXT NOT NULL,
  bytes INTEGER NOT NULL, at_ms INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS packet_shows_by_session ON packet_shows (session);
"""


def connect():
    db = eg.connect()
    db.executescript(DDL)
    return db


# ── the render's parameters (what `show` needs to build the packet) ───────────────────────────────────────────────────────

def record_params(session: str, params: dict) -> None:
    """The packet parameters of a render made with --packet: phase, key, who (the session's NAME), writer, section, review_round, draft
    (the file the packet shows), chunk [i, N] or None, final, dry_run and tag. Stored beside the render (packet_renders)."""
    db = connect()
    with db:
        db.execute('INSERT OR REPLACE INTO packet_renders (session, params, at_ms) VALUES (?, ?, ?)',
                   (session, json.dumps(params, ensure_ascii=False, sort_keys=True), int(time.time() * 1000)))
    db.close()


def params_for(session: str):
    """The packet parameters of SESSION, or None when it was rendered without --packet."""
    db = connect()
    try:
        row = db.execute('SELECT params FROM packet_renders WHERE session = ?', (session,)).fetchone()
    finally:
        db.close()
    return json.loads(row[0]) if row else None


def params_of(phase: str, key: str, who: str, *, writer: str = '', section: str = '', review_round=None, draft: str = '', chunk=None,
              final: bool = False, dry_run: bool = False, tag=None, shard=None, notes=None, sections: bool = False, fix=None) -> dict:
    """The parameters manual.render records for one render (the draft is the file the packet shows, chunk (i, N) or None).
    2.4.0: SHARD (an item_notes session's item numbers) and NOTES (a writer's item_notes session ids, by shard) are kept only when given."""
    params = {'phase': phase, 'key': key or '', 'who': who, 'writer': writer or '', 'section': section or '',
              'review_round': review_round, 'draft': draft or '', 'chunk': list(chunk) if chunk else None, 'final': bool(final),
              'dry_run': bool(dry_run), 'tag': tag or ''}
    if shard is not None:
        params['shard'] = [int(n) for n in shard]
    if notes is not None:
        params['notes'] = list(notes)
    if sections:   # 2.5.0: a shard of a sections run (render-next --step sections reads it from shard 1)
        params['sections'] = True
    if fix:   # 2.21.0: a section fixer (fix1): the round-1 findings files of its section; the draft is its copy of the partial
        params['fix'] = {'findings': [list(pair) for pair in fix.get('findings', [])]}
    return params


# ── the printed pieces (each through the gateway, so each item is logged to the session with its code) ───────────────────

def codes_of(text: str) -> dict:
    return {int(n): code for n, code in CODE_LINE.findall(text or '')}


def print_all(key: str, session: str):
    """Every item whole, with its code (evidence_gateway.view_text: the same printing as `view`)."""
    text = eg.view_text(key, session)
    return text, codes_of(text)


FLAGGED_HEAD = '=== FLAGGED FIRST (the items the checks below name, each printed once, in number order) ==='
REST_HEAD = '=== THE OTHER ITEMS (each once, grouped as the evidence is) ==='
ITEM_START = re.compile(r'^\[(\d+) code [a-z2-7]{6}\] ')


def flagged_numbers(pack: dict) -> list:
    """2.2.0-prep: the items a writer's precomputed checks name (serious matter, headcount, review pages, separation), in number order."""
    lines = serious_lines(pack) + figure_lines(pack) + review_lines(pack) + separation_lines(pack)
    return sorted({int(m.group(1)) for m in (re.match(r'\[(\d+)\]', line) for line in lines) if m})


def print_flagged_first(key: str, session: str, flagged):
    """2.2.0-prep: every item whole with its code (view_text: logged to the session), the items FLAGGED first in number order, each item
    once; the employer's Facts block is left out (it repeats item text without a code). The preamble stays first."""
    lines = eg.view_text(key, session).split('\n')
    head, body, in_facts, seen_heading = [], [], False, False
    for line in lines:
        if line.startswith('## '):
            seen_heading = True
            in_facts = line.startswith('## Facts')
        if in_facts:
            continue
        (body if seen_heading else head).append(line)
    wanted = set(flagged)
    first, rest = [], []
    for line in body:
        m = ITEM_START.match(line)
        (first if m and int(m.group(1)) in wanted else rest).append(line)
    first.sort(key=lambda line: int(ITEM_START.match(line).group(1)))
    out = head[:]
    if first:
        out += ['', FLAGGED_HEAD] + first
    out += ['', REST_HEAD] + rest
    text = '\n'.join(out)
    return text, codes_of(text)


def print_items(key: str, session: str, numbers):
    """The named items whole, with their codes (evidence_gateway.items_text: the same printing as `items`)."""
    numbers = sorted({int(n) for n in numbers})
    if not numbers:
        return '', {}
    text = eg.items_text(key, session, numbers)
    return text, codes_of(text)


# ── reading the draft and the pack ────────────────────────────────────────────────────────────────────────────────────────

def read_text(path: str) -> str:
    return Path(path).read_text() if path and Path(path).exists() else ''


def draft_cited(text: str) -> list:
    """The items a draft cites: @N in its head lines, [N] in its summaries, less its notme items (the same rule add uses)."""
    import hand_claim_checks as hcc
    import hand_score as hs
    if not text:
        return []
    notme, _unread = hs.notme_numbers(text)
    return sorted(hcc.cited_numbers(text, notme))


def cited_in_section(draft: str, section: str) -> list:
    if section not in SECTION_NAMES or not draft:
        return []
    return eg.cited_in_lines(draft, SECTION_NAMES[section])


def findings_items(key: str, writer: str, tag, review_round: int) -> dict:
    """{section: [(path, the findings file's text)]} of the round's section checks (every chunk's file), and the item numbers they name."""
    out, numbers = {}, set()
    if not writer:
        return out, numbers
    # 2026-10-27 (rr-lane63/65: Global Energy Alliance and Fort Defiance went unrecorded): a round-2 check skipped by rule (manual
    # 1.9.0, logged in section_skips; considered is never checked in round 2) is said to be skipped, with its reason: "skipped or
    # missing" read as missing, and the verifier stopped as its manual says for a missing findings file
    skips = eg.skipped_sections(key, writer, tag) if review_round == 2 else {}
    for section, units in eg.units_of(key, writer, tag, review_round).items():
        rows = []
        if section in skips:
            out[section] = [(section, f'(SKIPPED by rule, not missing: {skips[section]}; no findings file, none expected: nothing to apply here)')]
            continue
        for label, who, chunk in units:
            if not who:
                rows.append((label, '(no check of this round on record: skipped or missing)'))
                continue
            path = eg.findings_path(who, section, review_round, chunk)
            text = read_text(path) or '(the findings file is empty or missing)'
            rows.append((path, text))
            for line in text.splitlines():
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and isinstance(obj.get('items'), list):
                    numbers |= {int(n) for n in obj['items'] if isinstance(n, int) or (isinstance(n, str) and n.isdigit())}
                if isinstance(obj, dict):   # 2026-10-27 (rr-lane17/19): an item a finding names in its text ("item 70", "[24]") counts too
                    words = ' '.join(str(obj.get(k) or '') for k in ('where', 'problem', 'fix'))
                    numbers |= {int(n) for n in re.findall(r'(?:\bitems?\s+|\[)(\d{1,4})\b', words)}
        out[section] = rows
    for section, reason in skips.items():   # a skipped section the round has no unit for (considered)
        out.setdefault(section, [(section, f'(SKIPPED by rule, not missing: {reason}; no findings file, none expected: nothing to apply here)')])
    return out, numbers


FIX_INTRO = ('You are fixing your section after its round-1 check (manual 2.21.0). Your partial is printed under DRAFT and already sits at '
             'the path named there; the FINDINGS below are the checker\'s. Every item your partial cites and every item a finding names is '
             'printed below, whole, with its receipt code.')
FIX_NOTES = ['Apply each finding that holds against its item, one `files.py replace` per changed line (never rewrite lines that do not change); '
             'a finding that does not hold against its item is left, and your reply says which and why.',
             'Then check every line of your section against its items, as the verify would (FIX MODE in your rules), fixing only what is wrong.',
             'Then run the section dry check until it passes, and reply `section SECTION PATH` as a writer does.']


def fixed_sections(key: str, tag) -> list:
    """2.21.0: the sections of KEY whose section fixer's partial passed its dry check in run TAG (the merge took it)."""
    import manual
    if not tag:
        return []
    out = []
    for section in manual.SECTION_ORDER:
        for who, session in manual.section_sessions(key, tag, section):
            if not who.endswith(('f', 'f2')):
                continue
            path = f'{manual.JSFG}{who}_answer.txt'
            try:
                if Path(path).exists() and not section_problems(key, path, session, who, section, gates=False)[0]:
                    out.append(section)
                    break
            except SystemExit:
                continue
    return out


def fix_findings(fix: dict) -> tuple:
    """2.21.0: (the findings text a section fixer is shown, the item numbers its findings name) from FIX's [label, path] pairs."""
    rows, numbers = [], set()
    for label, path in fix.get('findings', []):
        text = read_text(path) or '(the findings file is empty or missing)'
        rows.append(f'  {path}\n{text}')
        for line in text.splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if isinstance(obj.get('items'), list):
                numbers |= {int(n) for n in obj['items'] if isinstance(n, int) or (isinstance(n, str) and n.isdigit())}
            words = ' '.join(str(obj.get(k) or '') for k in ('where', 'problem', 'fix'))
            numbers |= {int(n) for n in re.findall(r'(?:\bitems?\s+|\[)(\d{1,4})\b', words)}
    return '\n'.join(rows), numbers


def pack_of(key: str) -> dict:
    """{n: item} of KEY's evidence pack (manual.pack_items, the pack add validates against); {} when it cannot be read."""
    import manual
    try:
        return manual.pack_items(key)
    except (Exception, SystemExit):
        return {}


# ── the precomputed checks ────────────────────────────────────────────────────────────────────────────────────────────────

def serious_lines(pack: dict, numbers=None) -> list:
    import hand_claim_checks as hcc
    out = []
    for n in sorted(pack):
        if numbers is not None and n not in numbers:
            continue
        words = hcc.serious_matches(str(pack[n].get('text') or ''))
        if words:
            out.append(f'[{n}] matched {", ".join(repr(w) for w in words[:6])}')
    return out


def figure_lines(pack: dict, numbers=None) -> list:
    import hand_claim_checks as hcc
    out = []
    for n in sorted(pack):
        if numbers is not None and n not in numbers:
            continue
        figures = hcc.employee_figures(str(pack[n].get('text') or ''))
        if figures:
            out.append(f'[{n}] states a headcount of {max(figures):,}')
    return out


def conflict_lines(pack: dict, cited) -> list:
    """The items the conflicting-figure scan flags against the answer's own headcount (the cited items' largest figure)."""
    import hand_claim_checks as hcc
    flagged = hcc.figure_scan(pack, set(cited))
    own = [max(hcc.employee_figures(str(pack[n].get('text') or ''))) for n in sorted(cited) if n in pack and hcc.employee_figures(str(pack[n].get('text') or ''))]
    answer = f'{max(own):,}' if own else 'none (the cited items state none)'
    return [f'[{n}] states a headcount of {max(hcc.employee_figures(str(pack[n].get("text") or ""))):,}, not within '
            f'{int(hcc.CONFLICT_BAND * 100)}% of the answer\'s own {answer}: disclose it where the answer uses a figure'
            for n in flagged if hcc.employee_figures(str(pack[n].get('text') or ''))]


def review_lines(pack: dict, numbers=None) -> list:
    import hand_claim_checks as hcc
    out = []
    for n in sorted(pack):
        if numbers is not None and n not in numbers:
            continue
        item = pack[n]
        count = hcc.stated_reviews(item.get('text'))
        if count is None and not hcc.narrow_page(item):
            continue
        narrow = hcc.narrow_page(item)
        passes = (not narrow) and count is not None and count >= hcc.REVIEW_FLOOR
        states = f'states {count:,} reviews' if count is not None else 'states no review count'
        out.append(f'[{n}] {states}{" (a narrow page: search, filtered, single-review, one-place or jobs)" if narrow else ""}: '
                   f'{"passes" if passes else "does NOT pass"} the {hcc.REVIEW_FLOOR}-review rule (9.128.2)')
    return out


def separation_lines(pack: dict, numbers=None) -> list:
    import hand_claim_checks as hcc
    out = []
    for n in sorted(pack):
        if numbers is not None and n not in numbers:
            continue
        match = hcc.SEPARATE_STATEMENT.search(str(pack[n].get('text') or ''))
        if match:
            out.append(f'[{n}] states a separation: "{match.group(0)}"')
    return out


def considered_numbers(draft: str) -> list:
    import hand_claim_checks as hcc
    import hand_score as hs
    fields, _ = hs.parse_compact(draft)
    entries, _ = hcc.considered_entries(fields.get('considered', []))
    return sorted(entries)


def checks_for(phase: str, section: str, key: str, pack: dict, draft: str, chunk=None, draft_path: str = '') -> list:
    """[(title, [lines])]: the precomputed check inputs of one session (a writer gets the whole pack's)."""
    import hand_claim_checks as hcc
    import hand_score as hs
    import manual
    out = []
    if phase == 'full_rerecord':
        out.append(('serious-matter items of the pack (cite each, or set it aside in `considered:`)', serious_lines(pack)))
        out.append(('headcounts the items state (disclose a conflicting one where the answer uses a figure)', figure_lines(pack)))
        out.append(('rating and review pages with their stated review counts', review_lines(pack)))
        out.append(('items that state a separation (a legally separate reason must name one)', separation_lines(pack)))
    elif phase == 'section_check' and section == 'considered':
        flagged = manual.checklist_data('considered', key, draft_path, chunk=chunk[0] if chunk else None)
        numbers = [n for n, _why in flagged]
        out.append(('serious-matter items you check (the omission gate lists them: neither cited nor in `considered:`)',
                    [f'[{n}] {why}' for n, why in flagged]))
        out.append(('separation statements among them', separation_lines(pack, numbers)))
    elif phase == 'section_check' and section == 'counts':
        flagged = manual.checklist_data('counts', key, draft_path)
        out.append(('items you check (the figure lines cite them, or the conflicting-figure scan flags them)',
                    [f'[{n}] {why}' for n, why in flagged]))
        out.append(('headcounts of those items', figure_lines(pack, [n for n, _ in flagged])))
    elif phase == 'section_check' and section == 'qol':
        out.append(('review pages the qol line and summary cite', review_lines(pack, draft_cited_section(draft, 'qol'))))
    elif phase == 'section_check' and section == 'audit':
        out.append(('serious-matter words of the items the audit cites', serious_lines(pack, draft_cited_section(draft, 'audit'))))
    elif phase == 'verify':
        cited = draft_cited(draft)
        fields, _ = hs.parse_compact(draft)
        flags = hcc.omission_flags(fields.get('considered', []), pack, set(cited))
        out.append(('serious-matter items neither cited nor in `considered:` (the omission gate)',
                    [f'[{n}] matched {", ".join(repr(w) for w in words[:6])}' for n, words in flags]))
        out.append(('conflicting figures (the scan against the answer\'s own headcount)', conflict_lines(pack, cited)))
        out.append(('review pages the answer cites', review_lines(pack, cited)))
        out.append(('separation statements of the items the `considered:` reasons name', separation_lines(pack, considered_numbers(draft))))
    return out


def draft_cited_section(draft: str, section: str) -> list:
    return cited_in_section(draft, section)


VERIFY_HEADS_INTRO = ('THE OTHER CITED ITEMS (no finding names them: each is its head, with its code; its support lines were checked by the '
                      'writers and checkers; open one whole with `python3 python/daemon.py call {SESSION} -- python3 python/evidence_gateway.py items "{KEY}" N --session {SESSION}` '
                      'if a change needs it)')


def print_heads(key: str, session: str, pack: dict, numbers) -> tuple:
    """2026-10-27: each item of NUMBERS as its head (WRITER_HEAD_CHARS characters) with SESSION's own receipt code, logged to the session
    (as print_notes logs a head), so the session may cite it; it is not marked whole, so `items` prints it whole on request."""
    import evidence_gateway as eg
    if not numbers:
        return '', {}
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
        secret = eg.load_secret(create=False)
        out, codes = [], {}
        for n in numbers:
            item = pack[n]
            codes[n] = eg._coded(db, secret, session, who, key, pack, n)
            text = normal_words(item.get('text'))
            out.append(f"[{n} code {codes[n]}] {item.get('domain', '')} {item.get('date', '')}: " + text[:WRITER_HEAD_CHARS] +
                       ('...' if len(text) > WRITER_HEAD_CHARS else ''))
    finally:
        db.close()
    return '\n'.join(out), codes


def verify_numbers(pack: dict, draft: str, finding_numbers) -> list:
    """The items a verifier is printed: the draft's cited items, the findings' items, the omission gate's flags and the conflicting
    figures' items (the figure scan), each whole with its code. The verifier may open another item with `items` if a finding needs one."""
    import hand_claim_checks as hcc
    import hand_score as hs
    cited = draft_cited(draft)
    fields, _ = hs.parse_compact(draft)
    flags = [n for n, _w in hcc.omission_flags(fields.get('considered', []), pack, set(cited))] if pack else []
    conflicts = [n for n in hcc.figure_scan(pack, set(cited))] if pack else []
    return sorted({*cited, *(int(n) for n in finding_numbers if int(n) in pack or not pack), *flags, *conflicts})


# ── item notes (2.4.0, manual 2.4.0): one reader's notes on a shard of a large pack ──────────────────────────────────────────

NOTE_USE_SECTIONS = ('audit', 'qol', 'impact', 'counts', 'medals')
NOTE_HEAD = re.compile(r'^(\d+)(?:\s+(.*))?$')
WRITER_HEAD_CHARS = 160   # 2.4.0: an item the notes do not mark `use` and the checks do not flag shows its first characters only


def notes_path(who: str) -> str:
    """2.4.0: the notes file of a shard reader NAME: /tmp/jsfg-hand-answers/NAME_notes.txt (manual.JSFG, so a test points it at a temporary folder)."""
    import manual
    return f'{manual.JSFG}{who}_notes.txt'


def normal_words(text: str) -> str:
    """Whitespace-normalised text, as evidence_gateway.item_text compares it."""
    return ' '.join(str(text or '').split())


def parse_note(rest: str):
    """(record, problems) of one note's text after its item number. A record: kind (use, skip or a considered reason), sections and spans
    (use), detail (a reason's words), rest (the note as written, the writer reads it). Problems are words, without a line."""
    import hand_claim_checks as hcc
    rest = (rest or '').strip()
    if not rest:
        return None, ['nothing after the item number: write use, skip or a reason']
    head, _sep, tail = rest.partition(' ')
    tail = tail.strip()
    if head == 'skip':
        return ({'kind': 'skip', 'sections': [], 'spans': [], 'detail': '', 'rest': rest}, [] if not tail else ['skip takes no words'])
    if head == 'use':
        sections_text, _sep, spans_text = tail.partition(' ')
        sections = [part for part in sections_text.split(',') if part]
        problems = []
        unknown = [part for part in sections if part not in NOTE_USE_SECTIONS]
        if not sections or unknown:
            problems.append(f'use needs its sections, a comma list (no spaces) of {", ".join(NOTE_USE_SECTIONS)}'
                            + (f': {", ".join(unknown)} is not one' if unknown else ''))
        spans = re.findall(r'"([^"]*)"', spans_text)
        if re.sub(r'"[^"]*"', '', spans_text).strip():
            problems.append('text outside the double quotes after the sections: each span is copied in double quotes, nothing else')
        if not spans:
            problems.append('use needs one or more spans, each copied from its item in double quotes')
        elif any(not span.strip() for span in spans):
            problems.append('a span is empty')
        return ({'kind': 'use', 'sections': sections, 'spans': spans, 'detail': '', 'rest': rest}, problems)
    if head in hcc.CONSIDERED_REASONS:
        problems = []
        if head in ('immaterial', 'outside_rule') and not tail:
            problems.append(f'{head} needs its ' + ('reason (why it is immaterial)' if head == 'immaterial' else 'rule (e.g. 10.80)'))
        if head == 'duplicate_of' and not re.fullmatch(r'\d+', tail):
            problems.append('duplicate_of needs the number of the item it repeats, e.g. duplicate_of 17')
        if head == 'other_party' and not tail:
            problems.append('other_party needs the entity the item names')
        if ';' in tail:
            problems.append("a reason's words may not hold ';' (the considered line separates its entries with it)")
        return ({'kind': head, 'sections': [], 'spans': [], 'detail': tail, 'rest': rest}, problems)
    return None, [f'{head!r} is not use, skip or a reason ({", ".join(hcc.CONSIDERED_REASONS)})']


def parse_notes(text: str):
    """({item: record}, [problems with their line]) of a notes file: one `N ...` line per item. A repeated item and a line out of number
    order are problems here; the checks against the shard and the pack are in note_problems."""
    rows, problems, seen, last = {}, [], {}, 0
    for lineno, raw in enumerate((text or '').split('\n'), 1):
        line = raw.strip()
        if not line:
            continue
        match = NOTE_HEAD.match(line)
        if not match:
            problems.append(f'line {lineno}: "{line[:60]}" does not start with an item number: write `N use ...`, `N <reason> ...` or `N skip`')
            continue
        n = int(match.group(1))
        record, found = parse_note(match.group(2) or '')
        for problem in found:
            problems.append(f'line {lineno}: [{n}] {problem}')
        if n in seen:
            problems.append(f'line {lineno}: item {n} is repeated (its first line is line {seen[n]})')
            continue
        if n < last:
            problems.append(f'line {lineno}: item {n} is out of number order (after {last}): one line per item, in number order')
        seen[n] = lineno
        last = max(last, n)
        if record is not None and not found:
            rows[n] = record
    return rows, problems


def note_problems(session: str) -> list:
    """2.4.0 (manual notes-check): every problem of an item_notes session's notes file, each with its line; [] when it passes. Checks: the
    session is an item_notes session and was shown; the file exists; each shard item has exactly one line, in number order; no line
    names an item outside the shard; a span is a substring of its item (whitespace-normalised, as evidence_gateway.item_text compares);
    a serious-matter item is cited (use) or set aside with a reason, never skip; notme is not a reason for a serious-matter item; a
    duplicate_of names an item of the pack."""
    import manual
    import hand_claim_checks as hcc
    import evidence_gateway as eg
    db = eg.connect()
    try:
        row = db.execute('SELECT phase, who, subject, chunk FROM sessions WHERE session = ?', (session,)).fetchone()
        shown = eg.shown(db, session) if row else False
    finally:
        db.close()
    if row is None:
        raise SystemExit(f'{session}: no such session (evidence_gateway.py session start --who NAME)')
    phase, who, key, _chunk = row
    if phase != 'item_notes':
        raise SystemExit(f'{session} is a {phase} session: notes-check checks an item_notes session (manual 2.4.0)')
    if not shown:
        raise SystemExit(f'{session}: run `manual.py show --session {session}` first (the packet holds the shard)')
    params = params_for(session)
    if params is None or not params.get('shard'):
        raise SystemExit(f'{session}: no shard on record (render it through render-plan, manual 2.4.0)')
    shard = [int(n) for n in params['shard']]
    pack = manual.pack_items(key)
    path = notes_path(who)
    if not os.path.exists(path):
        return [f'the notes file {path} is missing: write one line per item of your shard (items {shard[0]} to {shard[-1]})']
    text = Path(path).read_text(encoding='utf-8')
    rows, problems = parse_notes(text)
    lines_of = {}   # the first line that names each item (a line with a problem still counts as its item's line)
    for lineno, raw in enumerate(text.split('\n'), 1):
        match = NOTE_HEAD.match(raw.strip())
        if match and int(match.group(1)) not in lines_of:
            lines_of[int(match.group(1))] = lineno
    member = set(shard)
    for n in sorted(rows):
        at = lines_of.get(n, '?')
        if n not in member:
            problems.append(f'line {at}: item {n} is not in your shard (items {shard[0]} to {shard[-1]})')
            continue
        if n not in pack:
            problems.append(f'line {at}: item {n} is not in the evidence')
            continue
        record = rows[n]
        item = pack[n]
        serious = bool(hcc.serious_matches(str(item.get('text') or '')))
        if record['kind'] == 'skip' and serious:
            problems.append(f'line {at}: [{n}] is a serious matter (matched {", ".join(repr(w) for w in hcc.serious_matches(str(item.get("text") or ""))[:4])}): '
                            f'use it or set it aside with a reason, never skip')
        if record['kind'] == 'notme' and serious:
            problems.append(f'line {at}: [{n}] is a serious matter: a namesake of it is other_party <the entity the item names>, not notme')
        if record['kind'] == 'duplicate_of' and int(record['detail']) not in pack:
            problems.append(f'line {at}: [{n}] duplicate_of {record["detail"]}: item {record["detail"]} is not in the evidence')
        if record['kind'] == 'use':
            whole = normal_words(eg.item_text(item))
            for span in record['spans']:
                if normal_words(span) and normal_words(span) not in whole:
                    problems.append(f'line {at}: [{n}] the span "{span[:60]}" is not in item {n} (copy its words exactly from the item)')
    for n in shard:
        if n not in lines_of:
            problems.append(f'item {n}: no line (every item of your shard needs one line)')
    return problems


def load_notes(sessions) -> dict:
    """2.4.0: the records of a writer's shards: {item: record} from each item_notes session's notes file (the latest file of its NAME).
    Refused when a shard's file is missing or has a problem (render-next writer checks first)."""
    import evidence_gateway as eg
    merged = {}
    for session in sessions:
        db = eg.connect()
        try:
            row = db.execute('SELECT who FROM sessions WHERE session = ?', (session,)).fetchone()
        finally:
            db.close()
        if row is None:
            raise SystemExit(f'{session}: no such session (its notes are read from its file)')
        path = notes_path(row[0])
        if not os.path.exists(path):
            raise SystemExit(f'{session}: its notes file {path} is missing')
        rows, problems = parse_notes(Path(path).read_text(encoding='utf-8'))
        if problems:
            raise SystemExit(f'{session}: its notes file has problems (notes-check names them): ' + '; '.join(problems[:3]))
        merged.update(rows)
    return merged


def print_notes(key: str, session: str, pack: dict, notes: dict, whole):
    """2.4.0: every item of the pack with its WRITER session's own receipt code (logged to the session as items_text logs them): the line
    `[N code X] domain date — <the note as written, without N>`, then the item whole for a `use` item, else its first WRITER_HEAD_CHARS
    characters. WHOLE (the checks' flags) is no longer printed whole (the coordinator, 2026-10-27): the shard readers read every flagged
    item and wrote its verdict, and a pack's flags cover about half its items, which kept the writer near 100K tokens; the writer opens
    any item whole with `items`."""
    import evidence_gateway as eg
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
        secret = eg.load_secret(create=False)
        out, codes = [], {}
        for n in sorted(pack):
            item = pack[n]
            code = eg._coded(db, secret, session, who, key, pack, n)
            codes[n] = code
            record = notes.get(n)
            note = record['rest'] if record else '(no note)'
            out.append(f"[{n} code {code}] {item.get('domain', '')} {item.get('date', '')} — {note}")
            text = normal_words(item.get('text'))
            if record and record['kind'] == 'use':
                out.append('  ' + text)
                eg.mark_whole(db, session, key, n, eg.item_sha(item))   # an `items` call for it later prints one line, not the item again
            else:
                out.append('  ' + text[:WRITER_HEAD_CHARS] + ('...' if len(text) > WRITER_HEAD_CHARS else ''))
    finally:
        db.close()
    return '\n'.join(out), codes


NOTES_HEAD = ('NOTES (one line per item, written by the shard readers; the item whole for a use line, else its first '
              f'{WRITER_HEAD_CHARS} characters)')
NOTES_INTRO = ('The shard readers wrote one note per item: the text after the code is the reader\'s note (use with its sections and spans, a considered '
               'reason, or skip). Every `use` item is printed WHOLE below its note: cite from it as it stands. Cite only spans that the item whole '
               'states: a head-only item you decide to cite is opened first with `python3 python/daemon.py call {SESSION} -- python3 python/evidence_gateway.py items "{KEY}" N --session {SESSION}` '
               '(an item already printed whole to you is not printed again), and a head is not enough. Read each page of this packet once.\n'
               'The considered: line of the skeleton is pre-filled from the readers\' reasons and must still be checked against the items.')


# ── the answer skeleton ───────────────────────────────────────────────────────────────────────────────────────────────────

FINDING_TEMPLATE = '{"where": "", "problem": "", "fix": "", "items": []}'


def writer_skeleton(codes: dict, pack: dict, notes=None):
    """(the skeleton's lines, its notes). The lines are copied as they are; the notes say what to replace and are not part of them.
    2.4.0: NOTES (the readers' records, load_notes) pre-fills the `considered:` line: a serious item the readers set aside is its reason
    entry; a serious item they marked use keeps its stub, which the answer deletes when it cites the item."""
    import hand_claim_checks as hcc
    serious = [n for n in sorted(pack) if hcc.serious_matches(str(pack[n].get('text') or ''))]
    receipts = ' '.join(f'{n}:{codes[n]}' for n in sorted(codes))
    stub = '{n} <cite it, or set it aside: immaterial WHY | outside_rule RULE | duplicate_of K | other_party ENTITY>'
    if notes is None:
        stubs = '; '.join(stub.format(n=n) for n in serious)
    else:
        entries = []
        for n in serious:
            record = notes.get(n)
            if record and record['kind'] in hcc.CONSIDERED_REASONS:
                entries.append(f"{n} {record['kind']}" + (f" {record['detail']}" if record['detail'] else ''))
            else:
                entries.append(stub.format(n=n))
        stubs = '; '.join(entries)
    lines = ['receipts: ' + receipts,
             'chips: none none none',
             ('considered: ' + stubs) if stubs else 'considered: none',
             'helped: <count> people@<item>"<the words the item states>" scope=whole|part',
             '## audit', '## impact', '## qol']
    considered_note = ('considered: delete each stub your answer cites; write each other serious item with its reason (a stub is not valid until replaced).'
                       if stubs else 'considered: no serious-matter item of the pack.')
    if notes is not None and stubs:
        considered_note = ('considered: the reasons the shard readers gave are filled in; delete each stub your answer cites, and check each filled '
                           'reason against its item (a stub is not valid until replaced).')
    skeleton_notes = ['The receipts line names every item printed above (its codes verify in your session); keep the ones you cite.',
                      'chips: replace with the chips your evidence supports (at least 3, padded with none).',
                      considered_note,
                      'helped: give the count, or `helped: unknown`.',
                      'Under each heading write one summary sentence per line, numbered S1, S2, ... in order, each with its support lines.']
    return '\n'.join(lines), skeleton_notes


def verify_skeleton(codes: dict, cited: list, draft: str):
    """(the skeleton's lines, its notes): the receipts line of the items printed in this session, and a support slot per cited item of
    each summary sentence (the excerpt is copied from the printed item)."""
    import hand_claim_checks as hcc
    import hand_score as hs
    _fields, summaries = hs.parse_compact(draft)
    lines = ['receipts: ' + ' '.join(f'{n}:{codes[n]}' for n in sorted(codes) if n in cited)]
    sentences = hcc.numbered_sentences(summaries)   # [(S#, name, sentence, cited item numbers)]
    lines += [f'support: S{k} [{n}] ""' for k, _name, _sentence, cites in sentences for n in cites]
    notes = ['The receipts line replaces the writer\'s: its codes were printed in your session.',
             'Each support line: fill the quote with the exact words of its item as printed above (4 to 40 words, no edits), and keep it with its sentence.',
             ('Sentences: ' + ' | '.join(f'S{k} {sentence[:60]}' for k, _name, sentence, _c in sentences)) if sentences else 'Sentences: none']
    return '\n'.join(lines), notes


def checker_skeleton():
    return (FINDING_TEMPLATE,
            ['One JSON object per line, in your findings file only; or the single line {"none": true} when nothing in your section is wrong.'])


# ── the packet ────────────────────────────────────────────────────────────────────────────────────────────────────────────

ITEM_NOTES_HOW = ('PACKET {version} (manual {manual}, phase {phase}, session {session}, employer key "{key}"). Your shard of the pack is printed '
                  'below WHOLE, each item with its receipt code, and the skeleton holds one line per item. You write the notes the phase describes: '
                  'you search for nothing and add nothing.')
NOTES_HOW = ('PACKET {version} (manual {manual}, phase {phase}, session {session}, employer key "{key}"). The shard readers wrote a note for each item '
             'of the pack (NOTES below); an item the notes mark use, and each item the checks flag, is printed whole. Cite only what an item states: '
             'open any other item with `python3 python/daemon.py call {session} -- python3 python/evidence_gateway.py items "{key}" N --session {session}`.')
HOW_TO_READ = ('PACKET {version} (manual {manual}, phase {phase}, session {session}, employer key "{key}"). The evidence step of your phase '
               'is done for you: every item you need is printed below WHOLE with its receipt code, and the checks and the skeleton are '
               'precomputed. Cite only these items. Open another item with `python3 python/daemon.py call S -- python3 python/evidence_gateway.py items "KEY" N --session S` '
               'only when a finding or a line needs one. The phase rules are unchanged: where they say to print the evidence, this packet '
               'has printed it.')


def section_header(title: str) -> str:
    return f'\n=== {title} ===\n'


def build(phase: str, session: str, key: str, *, who: str = '', writer: str = '', section: str = '', review_round=None, draft: str = '',
          chunk=None, tag=None, final: bool = False, dry_run: bool = False, rules=None, seal_block=None) -> str:
    """The packet text of one session (the signature the work-packet design names): PHASE, its SESSION and employer KEY, the session's NAME
    WHO, the draft's WRITER, a SECTION and REVIEW_ROUND for a section check or verify, the DRAFT file it checks, a CHUNK (i, N) of a
    considered check, the run TAG. RULES is the phase's rules (default: the session's stored full text, its seal removed) and SEAL_BLOCK
    its seal (default: the stored one). Every item is printed through the gateway, so each is logged to SESSION with its code."""
    if rules is None or seal_block is None:
        db = eg.connect()
        try:
            row = eg.prompt_text(db, session)
        finally:
            db.close()
        stored_rules, stored_seal = split_seal(row[1]) if row else ('', '')
        rules = stored_rules if rules is None else rules
        seal_block = stored_seal if seal_block is None else seal_block
    params = params_of(phase, key, who, writer=writer, section=section, review_round=review_round, draft=draft, chunk=chunk,
                       final=final, dry_run=dry_run, tag=tag)
    return build_from_params(params, session, rules, seal_block)


def brief_text() -> str:
    """2.3.0 (9.128.4): the hand-scoring brief's text as written (agent/hand_score_brief.md)."""
    return BRIEF_FILE.read_text(encoding='utf-8')


def brief_for(who: str) -> str:
    """2.3.0 (9.128.4): the brief as a full re-record's packet prints it, whole. The brief names its answer file as KEY_WITH_UNDERSCORES; the
    packet says which path the worker's role may write, so the worker writes that one (the note is part of the packet)."""
    text = brief_text().replace('/tmp/jsfg-hand-answers/KEY_WITH_UNDERSCORES.txt', f'/tmp/jsfg-hand-answers/{who}_answer.txt')
    return (text.rstrip() + f'\n\nNote for this packet: your answer file is /tmp/jsfg-hand-answers/{who}_answer.txt (the one path your role may write); '
            'where the brief names KEY_WITH_UNDERSCORES, that is the file.\n')


def build_from_params(params: dict, session: str, rules: str, seal_block: str = '') -> str:
    """The packet text for one session from its recorded parameters: the phase's rules (`rules`, the stored full text without its seal),
    then the items, the checks, the draft and findings, the skeleton, and the seal block last. Every item is printed through the gateway."""
    import manual
    phase, key, who = params['phase'], params['key'], params['who']
    section = params.get('section') or ''
    review_round = params.get('review_round')
    chunk = tuple(params['chunk']) if params.get('chunk') else None
    tag = params.get('tag') or None
    draft_path = params.get('draft') or ''
    pack = pack_of(key) if key else {}
    draft = read_text(draft_path) if draft_path else ''
    parts = []
    items_title, intro, how = 'ITEMS (whole, each with its receipt code)', '', HOW_TO_READ
    if phase == 'full_rerecord' and params.get('notes'):   # 2.4.0: the writer's packet shows the shard readers' notes
        notes = load_notes(params['notes'])
        items, codes = print_notes(key, session, pack, notes, set(flagged_numbers(pack)))
        checks = checks_for(phase, '', key, pack, '')
        skeleton, skeleton_notes = writer_skeleton(codes, pack, notes)
        findings_text = ''
        items_title, how = NOTES_HEAD, NOTES_HOW
        intro = NOTES_INTRO.format(KEY=key, SESSION=session)
    elif phase == 'full_rerecord':
        items, codes = print_flagged_first(key, session, flagged_numbers(pack))
        checks = checks_for(phase, '', key, pack, '')
        skeleton, skeleton_notes = writer_skeleton(codes, pack)
        findings_text = ''
    elif phase == 'item_notes':   # 2.4.0: one shard, its items whole, one `N ` line per item for the reader to complete
        numbers = [int(n) for n in params.get('shard') or []]
        items, codes = print_items(key, session, numbers)
        checks = [('serious-matter items of your shard (each: a use line or a reason, never skip)', serious_lines(pack, numbers))]
        skeleton = '\n'.join(f'{n} ' for n in numbers)
        skeleton_notes = ['Complete each line of the skeleton (manual 2.4.0): `N use SECTIONS "span"`, `N <reason> <words>` or `N skip`; one line '
                          'per item, in number order.']
        findings_text = ''
        how = ITEM_NOTES_HOW
    elif phase == 'section_draft':   # 2.5.0: one section writer's items (the notes mark them use for its section), its checks and skeleton
        notes = load_notes(params['notes'])
        numbers = section_numbers(notes, section, pack)
        fix = params.get('fix') or None
        findings_text = ''
        if fix:   # 2.21.0: a section fixer also gets every item its partial cites and every item its findings name, whole
            found, named = fix_findings(fix)
            numbers = sorted({*numbers, *(n for n in draft_cited(draft) if n in pack), *(n for n in named if n in pack)})
            findings_text = found
        items, codes = print_section_items(key, session, pack, notes, numbers)
        checks = section_checks(section, pack, numbers)
        skeleton, skeleton_notes = section_skeleton(section)
        if fix:
            skeleton, skeleton_notes = '(none: your partial is printed under DRAFT; edit it in place)', FIX_NOTES
        items_title, how, intro = SECTION_ITEMS_HEAD, SECTION_HOW, (FIX_INTRO if fix else SECTION_INTRO)
    elif phase == 'section_check':
        if section in ('counts', 'considered'):
            numbers = [n for n, _ in manual.checklist_data(section, key, draft_path, chunk=chunk[0] if chunk else None)]
        else:
            numbers = cited_in_section(draft, section)
        items, codes = print_items(key, session, numbers)
        checks = checks_for(phase, section, key, pack, draft, chunk, draft_path=draft_path)
        skeleton, skeleton_notes = checker_skeleton()
        findings_text = ''
    elif phase == 'verify':
        writer = params.get('writer') or ''
        found, finding_numbers = findings_items(key, writer, tag, review_round or 1)
        numbers = verify_numbers(pack, draft, finding_numbers)
        # 2026-10-27 (the owner's goal; rr-lane9: a verifier cost about 11 cents and a quarter of its requests were over 100K): only the
        # items the verifier may change print whole (the findings', the omission gate's flags, the conflicting figures); every other cited
        # item prints as its head with its code (logged to the session, so the verifier may cite it), opened whole with `items` if needed
        import hand_claim_checks as hcc
        import hand_score as hs
        whole = set(verify_numbers(pack, '', finding_numbers)) | set(int(n) for n in finding_numbers if str(n).isdigit())
        whole |= {n for n, _w in hcc.omission_flags(hs.parse_compact(draft)[0].get('considered', []), pack, set(draft_cited(draft)))} if pack else set()
        whole |= set(hcc.figure_scan(pack, set(draft_cited(draft)))) if pack else set()
        whole |= {n for n in numbers if n in pack and hcc.serious_matches(str(pack[n].get('text') or ''))}   # rr-lane19: a serious item whole
        # 2026-10-27 (rr-lane31..45): head-only items cost more than they saved (verifiers did not open them and lost Paul Smith's,
        # Minnesota Women's Care, Community Care Physicians and others, each a full re-record): every item the verifier needs is whole
        fixed = fixed_sections(key, tag) if (review_round or 1) == 1 else []
        if fixed:
            # 2.21.0: the section fixers checked their sections' lines against their items whole; the verify's own work is what crosses
            # sections (serious matters, conflicting figures, the counts and considered findings), so those items print whole, the rest
            # as heads with codes (cited or opened whole with `items` if a line needs one)
            whole_set = sorted(n for n in numbers if n in whole)
            items_w, codes = print_items(key, session, whole_set)
            heads, head_codes = print_heads(key, session, pack, [n for n in numbers if n not in whole and n in pack])
            codes = {**head_codes, **codes}
            items = (f'FIXED SECTIONS: {", ".join(fixed)} (their fixers applied the section findings and checked each line against its '
                     f'items; your work is the cross-section checks).\n' + items_w.rstrip() + '\n' +
                     ('\nCITED ITEMS SHOWN AS HEADS (the fixers read them whole; `items "' + key + '" N` prints one whole):\n' + heads if heads else ''))
        else:
            items, codes = print_items(key, session, numbers)
        checks = checks_for(phase, '', key, pack, draft, draft_path=draft_path)
        skeleton, skeleton_notes = verify_skeleton(codes, draft_cited(draft), draft)
        findings_text = '\n'.join(f'{section_name}:\n' + '\n'.join(f'  {path}\n{text}' for path, text in rows)
                                  for section_name, rows in found.items())
    else:
        raise SystemExit(f'packets: no packet for phase {phase} (packets {PACKET_VERSION}: {", ".join(PHASES_WITH_PACKETS)})')
    parts.append(how.format(version=PACKET_VERSION, manual=eg.manual_version(), phase=phase, session=session, key=key))
    parts.append(' Read this packet page by page: python3 python/daemon.py call S -- python3 python/files.py read PATH --session S --page N, every page, before you write.\n')
    parts.append(section_header('RULES (the phase\'s own, as show prints them)'))
    parts.append(rules.rstrip() + '\n')
    if phase in ('full_rerecord', 'section_draft'):   # 2.3.0 (9.128.4): the brief the phase's rules name, printed here (a worker's files.py read is refused for some sessions)
        parts.append(section_header('BRIEF (agent/hand_score_brief.md, whole: the answer format and the rules this phase follows)'))
        parts.append(brief_for(who))
    parts.append(section_header(items_title))
    if intro:
        parts.append(intro + '\n')
    parts.append((items.rstrip() + '\n') if items else 'none\n')
    parts.append(section_header('PRECOMPUTED CHECKS'))
    for title, lines in checks:
        parts.append(f'{title}:\n' + ('\n'.join(f'  {line}' for line in lines) if lines else '  none') + '\n')
    fixing = phase == 'section_draft' and params.get('fix')
    if phase in ('section_check', 'verify') or fixing:
        parts.append(section_header('DRAFT' + (' (the copy you check)' if phase == 'verify' and (review_round or 1) == 2 else '') +
                                    (f' (your partial: {draft_path}; apply the findings to it in place)' if fixing else '')))
        parts.append(draft.rstrip() + '\n' if draft else f'(no draft at {draft_path})\n')
    if fixing:
        parts.append(section_header('FINDINGS (round 1, your section\'s check; each line one finding)'))
        parts.append(findings_text.rstrip() + '\n')
    if phase == 'verify':
        parts.append(section_header(f'FINDINGS (round {review_round or 1}, one file per section check; each line one finding)'))
        parts.append(findings_text.rstrip() + '\n')
    parts.append(section_header('SKELETON (copy its lines; the notes below are not part of them)'))
    parts.append(skeleton.rstrip() + '\n')
    parts.append('Notes on the skeleton:\n' + '\n'.join(f'- {note}' for note in skeleton_notes) + '\n')
    text = ''.join(parts)
    if seal_block:
        text = text.rstrip() + '\n' + seal_block.rstrip() + '\n'
    return text


def split_seal(full_text: str):
    """(the rules without the seal block, the seal block) of a stored full text (manual.seal_block's form: `\\n---\\nSeal:`)."""
    cut = full_text.find('\n---\nSeal:')
    if cut < 0:
        return full_text, ''
    return full_text[:cut].rstrip() + '\n', full_text[cut:]


# 2.3.0 (9.128.4): the file names a packet prints (a repository file by its relative path, a scratch file by its /tmp path). A token is a
# name with a text extension; a Python script or a directory is not a file the agent reads through files.py.
PATH_TOKEN = re.compile(r'(?<![\w./-])((?:/tmp/jsfg-hand-answers/)?(?:[\w{}*+-]+/)*[\w{}*+-]+\.(?:md|txt|jsonl|json))(?![\w/])')


def packet_paths(text: str) -> list:
    """2.3.0 (9.128.4): every file name the packet prints, once each, in order of appearance: the paths its rules, brief, items and skeleton
    name. The test checks each one against the permission table of the packet's own phase (a path a role cannot read or write is a bug)."""
    seen = []
    for m in PATH_TOKEN.finditer(text or ''):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def sha_of(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def stored_rules(session: str):
    """(the phase's rules without the seal block, the seal block) of SESSION's stored manual text; refused when there is none."""
    db = eg.connect()
    try:
        row = eg.prompt_text(db, session)
    finally:
        db.close()
    if row is None:
        raise SystemExit(f'{session}: no manual prompt on record (manual.py render starts a session)')
    return split_seal(row[1])


def render_packet(session: str, params: dict, base: str) -> dict:
    """2.2.0-prep: builds SESSION's packet now (its items printed through the gateway, logged to the session), writes it to
    BASE + NAME + '_packet.txt' and keeps its path, sha256, size and page count with the render. Returns that record."""
    rules, seal = stored_rules(session)
    text = build_from_params(params, session, rules, seal)
    path = f"{base}{params['who']}_packet.txt"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding='utf-8')
    info = {'path': path, 'sha': sha_of(text), 'bytes': len(text.encode('utf-8')), 'pages': len(broker.pages(text))}
    record_params(session, {**params, 'packet': info})
    return info


def packet_text(session: str) -> str:
    """The packet file of a session rendered with --packet, as written; refused when it is missing or changed since its render."""
    params = params_for(session)
    if params is None:
        raise SystemExit(f'{session}: rendered without --packet: it has no packet file')
    info = params.get('packet')
    if not info:
        raise SystemExit(f'{session}: rendered before packets {PACKET_VERSION} wrote the packet file: render the session again')
    path = info['path']
    if not os.path.exists(path):
        raise SystemExit(f'{session}: the packet file {path} is missing: render the session again')
    text = Path(path).read_text(encoding='utf-8')
    if sha_of(text) != info['sha']:
        raise SystemExit(f'{session}: the packet file {path} changed since its render (sha256 differs): render the session again')
    return text


def core_rules(params: dict, session: str, path: str) -> list:
    """2.2.0-prep: the phase's core rules, as short as the phase allows; the full rules stay in the packet's RULES section."""
    phase, key, who = params['phase'], params['key'], params['who']
    read = f'python3 python/daemon.py call {session} -- python3 python/files.py read {path} --session {session} --page N, for every page'
    if phase == 'item_notes':   # 2.4.0
        return [f'Read the packet first: {read}. Its ITEMS are your shard, each printed whole with its receipt code; read every one in full.',
                f'Write one line per item of your shard, in number order, with the Write tool to /tmp/jsfg-hand-answers/{who}_notes.txt, completing '
                'the skeleton\'s `N ` lines in the form the rules give. Your notes file only.',
                f'Check it: python3 python/daemon.py call {session} -- python3 python/manual.py notes-check --session {session}. Fix every line it names and run it again until it prints notes ok.',
                f'Final reply: one line, `notes /tmp/jsfg-hand-answers/{who}_notes.txt`.']
    if phase == 'section_draft':   # 2.5.0
        section = params.get('section') or ''
        return [f'Read the packet first: {read}. Its ITEMS are your section\'s items ({section}), each printed whole with its receipt code; read every one in full.',
                f'Write your {section} lines and its `## {section}` summary with the Write tool to /tmp/jsfg-hand-answers/{who}_answer.txt, in the skeleton\'s form. '
                'Your section only: no receipts, considered or notme line.',
                f'Dry check: python3 python/daemon.py call {session} -- python3 python/hand_score.py add "{key}" /tmp/jsfg-hand-answers/{who}_answer.txt --who {who} --session {session} --seal SEAL '
                f'--dry-run --all-problems --section {section}. Fix every line it names and run it again.',
                f'Final reply: one line, `section {section} /tmp/jsfg-hand-answers/{who}_answer.txt`, or one line of reason.']
    if phase == 'full_rerecord' and params.get('notes'):   # 2.4.0: the writer reads the readers' notes
        first = (f'Read the packet first: {read}. Its NOTES give each item of the pack its shard reader\'s note; an item the note marks use, and '
                 'each item the checks flag, is printed whole. Cite only what an item states.')
    elif phase == 'full_rerecord':
        first = f'Read the packet first: {read}. Its ITEMS are the only evidence you cite; each item is printed whole with its code.'
    if phase == 'full_rerecord':
        return [first,
                f'Write the answer with the Write tool to /tmp/jsfg-hand-answers/{who}_answer.txt in the skeleton\'s form. Every serious-matter item is '
                'cited or set aside in `considered:` with its reason. The brief is the packet\'s BRIEF section: follow it; a read of the file is not needed.',
                f'Dry check only: python3 python/daemon.py call {session} -- python3 python/hand_score.py add "{key}" /tmp/jsfg-hand-answers/{who}_answer.txt --who {who} --session {session} '
                '--seal SEAL --staff N --dry-run --all-problems. Fix every line it names and run it again.',
                'Never record the draft yourself (add without --dry-run is refused). Final reply: one line, `draft PATH`, or dropped or failed with one line.']
    if phase == 'section_check':
        section, rnd = params.get('section') or '', params.get('review_round')
        chunk = params.get('chunk')
        findings = eg.findings_path(who, section, rnd, chunk[0] if chunk else None)
        return [f'Read the packet first: {read}. Your section and round are in its header; check every claim of your section against its item.',
                f'Write your findings with the Write tool to {findings}: one JSON object per line, or the single line {{"none": true}}. '
                'That file only. Never add, hold, release, search or edit the draft.',
                f'Final reply: one line, `{section} round {rnd}: N problems in {findings}`.']
    if phase == 'verify':
        writer, rnd = params.get('writer') or '', params.get('review_round') or 1
        copy_step = ('Round 1: write your copy (the DRAFT text, unchanged) to ' f'/tmp/jsfg-hand-answers/{who}_answer.txt; later rounds edit that copy.'
                     if rnd == 1 else f'Edit your copy /tmp/jsfg-hand-answers/{who}_answer.txt, which already holds round 1\'s text.')
        record = ('This round is FINAL: after the dry check passes, record it once with hand_score.py add without --dry-run '
                  f'(--who {writer} --verified-by {who}).' if params.get('final') else
                  'This round is not final: the dry check only; record nothing.')
        return [f'Read the packet first: {read}. You did not write the draft. Read every finding in FINDINGS and check it against its item.',
                f'Apply only what the item states, in your copy. {copy_step}',
                f'Dry check: python3 python/daemon.py call {session} -- python3 python/hand_score.py add "{key}" /tmp/jsfg-hand-answers/{who}_answer.txt --who {writer} --verified-by {who} '
                '--session ' + session + ' --seal SEAL --staff N --dry-run --all-problems. Replace the receipts line with the one '
                f'`python3 python/daemon.py call {session} -- python3 python/evidence_gateway.py receipts "{key}" FILE --session {session}` prints, and fix what it names.',
                'Never write a findings file, search, or check a section. ' + record,
                f'Final reply: one line, `round {rnd} checked, copy /tmp/jsfg-hand-answers/{who}_answer.txt`, `recorded by {who} with the writer {writer}`, or failed and why.']
    raise SystemExit(f'packets: no core rules for phase {phase}')


def show(session: str) -> str:
    """`manual.py show --session S` for a packet session (2.2.0-prep): the phase's core rules, the packet file's path and page count, and
    the SEAL line last. Logged (the show and the packet's sha256 in packet_shows); the packet's items are read from the file."""
    db = eg.connect()
    try:
        row = eg.prompt_text(db, session)
    finally:
        db.close()
    if row is None:
        raise SystemExit(f'{session}: no manual prompt on record (manual.py render starts a session)')
    params = params_for(session)
    if params is None:
        raise SystemExit(f'{session}: rendered without --packet: its show prints the plain manual')
    text = packet_text(session)
    path = params['packet']['path']
    count = len(broker.pages(text))
    seal = next((line for line in split_seal(row[1])[1].split('\n') if line.startswith('SEAL: ')), None)
    if seal is None:
        raise SystemExit(f'{session}: no seal on record (manual.py render starts a session)')
    rules = core_rules(params, session, path)
    lines = [f'PACKET {PACKET_VERSION} for session {session} (phase {params["phase"]}, employer key "{params["key"]}", manual {eg.manual_version()}).',
             'CORE RULES (the full rules are in the packet, its RULES section):']
    lines += [f'{i}. {rule}' for i, rule in enumerate(rules, 1)]
    lines += [f'PACKET FILE: {path}',
              f'PAGES: {count} (pages of {broker.PAGE_SIZE} characters; read all {count} before you write)',
              seal]
    out = '\n'.join(lines) + '\n'
    if len(out) >= SHOW_LIMIT:
        raise SystemExit(f'packets: the show text is {len(out)} characters, over {SHOW_LIMIT}')
    eg.log_show(session)
    db = connect()
    try:
        with db:
            db.execute('INSERT INTO packet_shows (session, text_sha, bytes, at_ms) VALUES (?, ?, ?, ?)',
                       (session, sha_of(text), len(text.encode('utf-8')), int(time.time() * 1000)))
    finally:
        db.close()
    return out


# ── the dry run that reports every problem at once ────────────────────────────────────────────────────────────────────────

def split_message(message) -> list:
    """The problem lines of a SystemExit message (its first line is the header, `KEY: not recorded:`)."""
    parts = [part.strip() for part in str(message or '').split('\n') if part.strip()]
    if len(parts) > 1 and parts[0].endswith(':'):
        parts = parts[1:]
    return parts or [str(message)]


def locate(problem: str, lines: list):
    """The 1-based number of the answer's line a problem is about (its quoted words, its tag, or its item number), or None."""
    for quoted in re.findall(r'"([^"\n]{4,})"', problem):
        for i, line in enumerate(lines, 1):
            if quoted in line:
                return i
    if 'receipt' in problem:
        for i, line in enumerate(lines, 1):
            if line.lower().startswith('receipts:'):
                return i
        return None
    summary = re.match(r'(audit|impact|qol|complain|praise) summary', problem)
    if summary:
        name = summary.group(1)
        for i, line in enumerate(lines, 1):
            if line.strip() == f'## {name}' or line.strip() == f'## {name}s':
                return i
    tag = re.match(r'(audit|impact|qol|helped|considered|notme|medals|chips|reach|x|type)(?:\.\w+|@\w+)?(?:[:=@ ]|$)', problem)
    if tag:
        for i, line in enumerate(lines, 1):
            if line.startswith(tag.group(1) + ':') or (tag.group(1) == 'medals' and line.startswith('impact:')):
                return i
    if 'serious matter' in problem or 'considered:' in problem:
        for i, line in enumerate(lines, 1):
            if line.startswith('considered:'):
                return i
    number = re.search(r'\[(\d+)\]|@(\d+)|\bitem (\d+)\b', problem)
    if number:
        n = next(g for g in number.groups() if g)
        for pattern in (f'@{n}', f'[{n}]'):
            for i, line in enumerate(lines, 1):
                if pattern in line and not line.startswith('## '):
                    return i
    return None


def dry_report(key: str, file: str, session: str, who: str, *, verified_by: str = '', staff: int = 0, note: str = '') -> str:
    """Every problem of a dry add at once: the session gates (authorise, check_verifier, check_final_sections), the answer's checks
    (hand_score.add_problems with the collect hook: an unknown level no longer stops them), and the receipts (evidence_gateway.check_answer).
    Records nothing. Each problem names the answer's line to change."""
    import hand_score as hs
    compact = Path(file).read_text()
    lines = compact.split('\n')
    found = []

    def gate(call):
        try:
            call()
        except SystemExit as refusal:
            found.extend(split_message(refusal.code))
        except Exception as error:   # a gate that cannot run says so: a problem, never a silent pass
            found.append(f'a gate stopped with an error: {error}')

    gate(lambda: eg.authorise(session, 'add', key=key, dry=True))
    gate(lambda: eg.check_verifier(session, who, verified_by))
    gate(lambda: eg.check_final_sections(session, key, who, record=False))
    with hs.collecting_problems() as collected:   # 2026-10-30: this thread only (hs.collecting_problems)
        try:
            build_problems = hs.add_problems(key, compact, note=note, staff=staff)
        except SystemExit as refusal:
            build_problems = split_message(refusal.code)
        except Exception as error:   # the checks stopped on a fault of their own: say so, with what they had found
            build_problems = [f'the checks stopped on an error: {error}']
    for problem in collected + list(build_problems):
        if problem not in found:
            found.append(problem)
    required = []
    try:
        is_update = (note or '').strip().lower().startswith('update')
        receipt_problems, required, _codes = eg.check_answer(key, compact, session, who, update=is_update, verified_by=verified_by)
    except SystemExit as refusal:
        receipt_problems = split_message(refusal.code)
    for problem in receipt_problems:
        if problem not in found:
            found.append(problem)
    if not found:
        return (f'{key}: dry run: the checks pass (every gate and every check ran; packets {PACKET_VERSION}).\n'
                f'receipts: {len(required)} cited item(s) of the answer checked against session {session}')
    out = [f'{key}: dry run, EVERY problem at once (packets {PACKET_VERSION}): {len(found)} problem(s); nothing recorded']
    for i, problem in enumerate(found, 1):
        at = locate(problem, lines)
        if at is not None:
            out.append(f'{i}. line {at}: {lines[at - 1][:240]}')
        elif problem.startswith('x:'):
            out.append(f"{i}. no x: line yet: add one (the answer's x: line holds the type questions)")
        else:
            out.append(f'{i}. (no single line: add or change the line the problem names)')
        out.append(f'   problem: {problem}')
    out.append(f'receipts: {len(required)} cited item(s) checked against session {session}')
    if any("doesn't cite [" in p or 'has no support line for' in p for p in found):   # 2026-10-27: the support lines are numbered for moved sentences
        out.append(f'support lines on the wrong sentence: run `python3 python/daemon.py call {session} -- python3 python/hand_score.py support-sync "{key}" {file} --session {session}` first; '
                   'it moves each one to the sentence that cites its item (it writes no excerpt), then run this dry check again')
    return '\n'.join(out)


# ── section writers (2.5.0, manual 2.5.0): one writer of one section of a large employer's answer ─────────────────────────────

SECTION_OWNED = {'audit': ('loc', 'audit'), 'qol': ('qol', 'tags', 'complain', 'praise'),
                 'impact': ('impact', 'x', 'medals', 'helped', 'chips')}   # the head lines each section writer writes (2.5.0)
SECTION_OWNER = {tag: section for section, tags in SECTION_OWNED.items() for tag in tags}
SECTION_BUILT = ('receipts', 'considered', 'notme')   # built by code when the three partials merge: no section writer writes them
SECTION_NOTE_USE = {'audit': ('audit', 'counts'), 'qol': ('qol',), 'impact': ('impact', 'medals')}   # the notes' SECTIONS a section packet takes
SECTION_ORDER = ('audit', 'impact', 'qol')   # the summary order numbered_sentences numbers the support lines in
HEAD_ORDER = ('loc', 'audit', 'qol', 'tags', 'complain', 'praise', 'impact', 'x', 'medals', 'helped', 'chips')   # the merged draft's head lines
SECTION_ITEMS_HEAD = 'ITEMS (your section: each item the shard notes mark use for it, whole, with its receipt code)'
SECTION_HOW = ('PACKET {version} (manual {manual}, phase {phase}, session {session}, employer key "{key}"). Your section\'s items are printed below '
               'WHOLE, each with its receipt code, and the skeleton holds your section\'s lines only. You write your section, dry-check it with '
               '`add --section`, and search only within your budget. Another writer writes each other section; code merges the three.')
SECTION_INTRO = ('The shard readers marked each item below for your section: the note after the code is the reader\'s, and the span it copied is '
                 'in the item. Cite only what the item states. Read each item once; an item not printed here is opened with `items` only when a line needs it.')
SECTION_SKELETON = {
    'audit': ['loc: <the place the items state: town or county, state or province, country>',
              'audit: <each finding level this section gives, as NAME=LEVEL@N, the N being the item it cites>'],
    'qol': ['qol: <each rating and review level, as NAME=LEVEL@N>', 'tags: <each tag as TAG@N, as the brief gives them>',
            'complain: <each complaint theme as THEME@N>', 'praise: <each praise theme as THEME@N>'],
    'impact': ['impact: <each impact level, as NAME=LEVEL@N>', 'x: <the type question answers, as the brief gives them>',
               'medals: <each medal above its default, as NAME=LEVEL@N>',
               'helped: <count> people@<item>"<the words the item states>" scope=whole|part, or helped: unknown',
               'chips: <at least 3 categories, padded with none>'],
}


def section_numbers(notes: dict, section: str, pack: dict) -> list:
    """2.5.0: the items a section writer is shown: those whose note is use with one of the section's SECTIONS (counts belongs to audit,
    medals to impact), in number order, each in the pack."""
    wanted = set(SECTION_NOTE_USE[section])
    chosen = {n for n, record in notes.items() if record['kind'] == 'use' and wanted & set(record['sections']) and n in pack}
    if section in ('audit', 'impact'):   # 2026-10-27 (rr-lane7): the type, its x: questions and the size cite only the identity groups
        import hand_score as hs          # (hand_score._type_sections), which the readers may not have marked use for the section
        reads = hs._type_sections()
        chosen |= {n for n, item in pack.items() if str(item.get('section') or '').startswith(reads)}
    return sorted(chosen)


def print_section_items(key: str, session: str, pack: dict, notes: dict, numbers) -> tuple:
    """2.5.0: each item of NUMBERS whole, with the section session's own receipt code (logged to the session by the gateway, as
    print_notes does), its note as written before it; the item is marked whole, so a later `items` call prints one line for it."""
    import evidence_gateway as eg
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
        secret = eg.load_secret(create=False)
        out, codes = [], {}
        for n in numbers:
            item = pack[n]
            code = eg._coded(db, secret, session, who, key, pack, n)
            codes[n] = code
            note = (notes.get(n) or {}).get('rest') or '(no reader note: an identity item, or one a search added)'   # 2026-10-27 (rr-lane17)
            out.append(f"[{n} code {code}] {item.get('domain', '')} {item.get('date', '')} — {note}")
            out.append('  ' + normal_words(item.get('text')))
            eg.mark_whole(db, session, key, n, eg.item_sha(item))
    finally:
        db.close()
    return '\n'.join(out), codes


def section_checks(section: str, pack: dict, numbers) -> list:
    """2.5.0: the precomputed checks a section writer is shown, restricted to its own items: audit takes the serious matters, the headcounts
    and the separations; impact the headcounts (the people it counts); qol the review pages with their counts."""
    if section == 'audit':
        return [('serious-matter items among your items (cite each one you use; the code builds the considered line for the rest)',
                 serious_lines(pack, numbers)),
                ('headcounts your items state (disclose a conflicting one where the answer uses a figure)', figure_lines(pack, numbers)),
                ('items that state a separation (a legally separate reason must name one)', separation_lines(pack, numbers))]
    if section == 'impact':
        return [('headcounts your items state (the people the helped count and the medals use)', figure_lines(pack, numbers))]
    return [('rating and review pages among your items, with their stated review counts', review_lines(pack, numbers))]


def audit_x_line(line: str) -> bool:
    """2026-10-27 (rr-lane8: Syracuse and UC San Diego): the audit writer's own `x:` line, holding only matter_tie (how a grave matter is
    tied to the employer), which its grav=grave needs; every other x: question is the impact writer's."""
    tokens = re.findall(r'([a-z_]+)=', line.partition(':')[2])
    return bool(tokens) and set(tokens) == {'matter_tie'}


def section_skeleton(section: str):
    """2.5.0: (the skeleton's lines, its notes): the section's head lines, then its summary heading. The lines are copied as they are."""
    lines = SECTION_SKELETON[section] + [f'## {section}']
    notes = [f'Your lines are only: {", ".join(SECTION_OWNED[section])}, then `## {section}` and its summary. The receipts, considered and notme '
             'lines are built by code when the sections merge: write none of them.',
             'Under the heading write one summary sentence per line, numbered S1, S2, ... in order, local to your section, each with the support '
             'lines its cited items need (`support: S# [n] "exact words"`, 4 to 40 words, copied from the item).',
             'Your summary holds at least 100 words, 5 to 7 sentences, each cites its items as [n], in your own words.']
    if section == 'audit':
        notes.append('A grave matter (grav=grave) also needs its tie on an x: line of your own holding only it: `x: matter_tie=LEVEL@ITEM` '
                     '(finding_of_fault, settled, alleged_or_pending or cleared_or_dismissed); the other x: questions are the impact writer\'s.')
    return '\n'.join(lines), notes


def section_block(part: list, section: str) -> list:
    """2.5.0: the lines of the `## SECTION` summary of a partial (its heading first); the heading alone when the partial has none."""
    out, on = [], False
    for line in part:
        if line.startswith('## '):
            on = line[3:].strip() == section
            if on:
                out.append(f'## {section}')
            continue
        if on and line.strip():
            out.append(line)
    return out or [f'## {section}']


def foreign_words(section: str) -> list:
    """2.5.0: the head tags and summary names that are not the section's own (a problem that names one is another writer's)."""
    own = set(SECTION_OWNED[section])
    return sorted(set(SECTION_OWNER) - own) + sorted({s for s in SECTION_ORDER if s != section})


def section_problems(key: str, path: str, session: str, who: str, section: str, *, gates: bool = True, staff: int = 0, note: str = ''):
    """2.5.0 (add --section, and the merge's check): the problems of one section writer's partial answer on its OWN lines, as (problem,
    the partial's line number or None, kind), and the count of problems it left out because they name another section's lines. The
    partial is completed with stubs for the sections it does not own (no sentences, `helped: unknown`, `chips`, `considered: none`), so
    the whole-answer checks run; a stub's problem is dropped (its writer checks it). Receipts are built for the items the partial cites,
    from its own session's codes (check_answer then verifies them). gates=False leaves out the role and dry-run gates (the merge's check)."""
    import evidence_gateway as eg
    import hand_score as hs
    import manual
    if section not in SECTION_OWNED:
        raise SystemExit(f'--section must be one of {", ".join(SECTION_ORDER)} (manual 2.5.0)')
    text = Path(path).read_text(encoding='utf-8')
    part = text.split('\n')
    head_end = next((i for i, line in enumerate(part) if line.startswith('## ')), len(part))
    own_tags = set(SECTION_OWNED[section]) | {'support'}
    found = []                                     # (problem, partial line, kind)
    head, summary = [], []                         # (line, own, partial line)
    for i, line in enumerate(part[:head_end], 1):
        if not line.strip():
            continue
        tag = line.partition(':')[0].strip()
        if tag in own_tags or (section == 'audit' and tag == 'x' and audit_x_line(line)):
            head.append((line, True, i))
        elif tag in SECTION_BUILT:
            found.append((f'{tag}: is built by code when the sections merge: remove the line', i, 'build'))
        elif tag in SECTION_OWNER:
            found.append((f'{tag}: is the {SECTION_OWNER[tag]} writer\'s line (your section writes {", ".join(SECTION_OWNED[section])}): remove the line', i, 'build'))
        else:
            found.append((f'{line[:60]}: not a line of a section: remove it', i, 'build'))
    cur = None
    for i, line in enumerate(part[head_end:], head_end + 1):
        if line.startswith('## '):
            cur = line[3:].strip()
            if cur not in SECTION_ORDER:
                found.append((f'{line}: not a summary heading (audit, impact or qol)', i, 'build'))
                cur = None
            elif cur != section:
                found.append((f'{line}: the {cur} writer writes this summary: remove it', i, 'build'))
                cur = None
            else:
                summary.append((line, True, i))
            continue
        if cur == section and line.strip():
            summary.append((line, True, i))
    if not any(line.startswith(f'## {section}') for line, _o, _i in summary):
        summary.insert(0, (f'## {section}', True, None))
    stubs_head = [] if any(line.partition(':')[0].strip() == 'considered' for line, _o, _i in head) else ['considered: none']
    if section != 'impact':
        if not any(line.partition(':')[0].strip() == 'helped' for line, _o, _i in head):
            stubs_head.append('helped: unknown')
        if not any(line.partition(':')[0].strip() == 'chips' for line, _o, _i in head):
            stubs_head.append('chips: none none none')
    stubs_summary = [(f'## {other}', False, None) for other in SECTION_ORDER if other != section]
    body = '\n'.join([line for line, _o, _i in head] + stubs_head + [line for line, _o, _i in summary] + [line for line, _o, _i in stubs_summary])
    pack = manual.pack_items(key) if key else {}
    cited = set(eg.cited_numbers('\n'.join(line for line, _o, _i in head + summary)))
    secret = eg.load_secret(create=False)
    codes = {n: eg.code_for(secret, session, key, n, eg.item_sha(pack[n])) for n in sorted(cited) if n in pack}
    receipts = 'receipts: ' + (' '.join(f'{n}:{codes[n]}' for n in sorted(codes)) if codes else 'none')
    cand = [(receipts, True, None)] + head + [(line, False, None) for line in stubs_head] + summary + [(line, False, None) for line, _o, _i in stubs_summary]
    cand_lines = [line for line, _o, _i in cand]
    text_cand = '\n'.join(cand_lines)
    if gates:
        def gate(call):
            try:
                call()
            except SystemExit as refusal:
                found.extend((problem, None, 'gate') for problem in split_message(refusal.code))
            except Exception as error:   # a gate that cannot run says so: a problem, never a silent pass
                found.append((f'a gate stopped with an error: {error}', None, 'gate'))
        gate(lambda: eg.authorise(session, 'add', key=key, dry=True))
    with hs.collecting_problems() as collected:   # 2026-10-30: this thread only (hs.collecting_problems)
        try:
            build_problems = hs.add_problems(key, text_cand, note=note, staff=staff)
        except SystemExit as refusal:
            build_problems = split_message(refusal.code)
        except Exception as error:
            build_problems = [f'the checks stopped on an error: {error}']
    try:
        receipt_problems = eg.check_answer(key, text_cand, session, who)[0]
    except SystemExit as refusal:
        receipt_problems = split_message(refusal.code)
    foreign = [re.escape(word) for word in foreign_words(section)]
    foreign_pattern = re.compile(r'\b(' + '|'.join(foreign) + r')(\s+summary|:|=|@|\s+line)') if foreign else None
    dropped = 0
    built = re.compile(r'^\s*(considered|receipts|notme)\b|\bconsidered: ')   # 2026-10-27 (rr-lane7): lines the merge builds; their
    for problem in collected + list(build_problems):                     # problems are the merge's, never the section writer's
        if built.search(problem):
            dropped += 1
            continue
        if section == 'audit' and re.match(r'\s*x: ', problem) and 'matter_tie' not in problem:
            dropped += 1   # 2026-10-27 (rr-lane9): the audit writer's x: line holds only matter_tie; every other x: question is impact's
            continue
        at = locate(problem, cand_lines)
        if at is not None:
            _line, own, partial_line = cand[at - 1]
            if own:
                found.append((problem, partial_line, 'build'))
            else:
                dropped += 1
        elif foreign_pattern and foreign_pattern.search(problem):
            dropped += 1
        else:
            found.append((problem, None, 'build'))
    for problem in receipt_problems:   # the receipts line is built from the partial's own cited items: every receipt problem is its own
        found.append((problem, None, 'receipt'))
    kept, seen = [], set()
    for problem, partial_line, kind in found:
        if problem not in seen:
            seen.add(problem)
            kept.append((problem, partial_line, kind))
    return kept, dropped


def section_dry_report(key: str, path: str, session: str, who: str, section: str, *, staff: int = 0, note: str = '') -> str:
    """2.5.0 (hand_score.py add --section S --dry-run --all-problems): every problem on the section writer's own lines, each with its line of
    the partial; records nothing. Problems on other sections' lines are left out (their writers check them, and the count says how many)."""
    found, dropped = section_problems(key, path, session, who, section, gates=True, staff=staff, note=note)
    lines = Path(path).read_text(encoding='utf-8').split('\n')
    if not found:
        return (f'{key}: section {section} dry check passes (packets {PACKET_VERSION}): every check of your own lines ran; {dropped} problem(s) on '
                'other sections are left to their writers')
    out = [f'{key}: section {section} dry check, EVERY problem on your lines at once (packets {PACKET_VERSION}): {len(found)} problem(s); '
           'nothing recorded']
    for i, (problem, at, kind) in enumerate(found, 1):
        if at:
            out.append(f'{i}. line {at}: {lines[at - 1][:240]}')
        elif kind == 'receipt':
            out.append(f'{i}. (no single line: the receipts line is built from the items your lines cite, each with its code from this session)')
        else:
            out.append(f'{i}. (no single line: add or change the line the problem names)')
        out.append(f'   problem: {problem}')
    if any("doesn't cite [" in problem or 'has no support line for' in problem for problem, _a, _k in found):
        out.append(f'support lines on the wrong sentence: run `python3 python/daemon.py call {session} -- python3 python/hand_score.py support-sync "{key}" {path} --session {session}` first; '
                   'it moves each one to the sentence that cites its item (it writes no excerpt), then run this dry check again')
    out.append(f'{dropped} problem(s) on other sections are left to their writers')
    return '\n'.join(out)


def name_only_matter(text: str, key: str) -> str:
    """rv-batch24 (Grand Street Settlement: about 45 directory and profile pages filled as `lesser_matter 1`, because the employer's name
    holds a serious-matter word): the name word when every serious-matter word of TEXT is a word of the employer's KEY, else ''."""
    import hand_claim_checks as hcc
    words = set(hcc.serious_matches(text))
    name = set(re.findall(r"[a-z0-9&']+", (key or '').lower()))
    return ', '.join(sorted(words)) if words and all(set(w.split()) <= name for w in words) else ''


# 2026-10-28 (review passes 4-5: Tyson's hiring-discrimination settlement filled as lesser_matter of a price-fixing one, Bayada's NLRB
# charge beside a worker-safety item, Elevance and the State of Michigan alike): the kinds of matter a lesser_matter pairs on. Process
# words (settlement, lawsuit, penalty, attorney general) say nothing of the kind, so they never pair two items.
MATTER_KINDS = {
    'safety': r'OSHA|workplace safety|injur\w*|amputat\w*|unsafe|hazard\w*|safety violation\w*',
    'discrimination': r'EEOC|discriminat\w*|retaliat\w*|harass\w*|Title VII|disability|ADA\b|hostile work environment|equal pay',
    'wages': r'wages?|overtime|FLSA|Fair Labor Standards|unpaid|wage[- ]and[- ]hour|minimum wage|meal (?:and rest )?breaks?|tip pool\w*',
    'labour_relations': r'NLRB|National Labor Relations|unfair labou?r practice\w*|union\w*|collective bargaining',
    'fraud_billing': r'fraud\w*|False Claims|overbill\w*|overcharg\w*|kickbacks?|embezzl\w*|Medicare|Medicaid|billing',
    'antitrust': r'antitrust|anti-trust|price[- ]fixing|collusion|monopol\w*|competition (?:law|authority)|cartel',
    'environment': r'EPA|environmental|emissions?|pollut\w*|spill\w*|Clean (?:Air|Water) Act|hazardous waste|contaminat\w*',
    'privacy_data': r'data breach\w*|breach\w* of data|privacy|cyber\w*|ransomware|personal data|GDPR|HIPAA',
    'consumer': r'FTC|consumer\w*|deceptive|misleading|false advertising|CFPB|recall\w*',
    'securities': r'SEC\b|securities|shareholder\w*|investors?|insider trading',
    'patient_care': r'patients?|malpractice|negligen\w*|standard of care|CMS',
    'force_or_custody': r'excessive force|police|inmates?|jail|custody|civil rights',
}
MATTER_KIND_RE = {kind: re.compile(r'\b(?:' + words + r')', re.I) for kind, words in MATTER_KINDS.items()}


def matter_kinds(text: str) -> set:
    """The kinds of matter (MATTER_KINDS) a text names."""
    return {kind for kind, rx in MATTER_KIND_RE.items() if rx.search(text or '')}


def lesser_matter_of(text: str, cited_kinds: dict):
    """2026-10-28 (manual 2.19.0; rr-lane121..128: verify1 was 48% of the tranche's cost, rewriting 100 to 200 uncited serious-matter stubs
    of the largest employers by hand): the cited serious item a merge's uncited, non-grave serious item stands beside as `lesser_matter K`:
    the one sharing the most kinds of matter with it (matter_kinds; the lowest number on a tie), None when it shares none, names no kind,
    or names a death, abuse or forced or child labour (those stay stubs: cited, or a reason the verifier writes). CITED_KINDS maps each
    cited item to its matter_kinds. The verifier checks each filled entry is no more serious than its K."""
    import hand_claim_checks as hcc
    if hcc.GRAVE_WORDS.search(text or ''):
        return None
    kinds = matter_kinds(text)
    best = max(cited_kinds, key=lambda k: (len(kinds & cited_kinds[k]), -k), default=None)
    return best if best is not None and kinds & cited_kinds[best] else None


def merge_sections(key: str, parts: dict, notes: dict, pack: dict) -> tuple:
    """2.5.0 (round 1 of a sections run): the writer's draft from the three partial answers. PARTS maps each section to (NAME, session,
    text). The head lines come in HEAD_ORDER, then the support lines (each renumbered: audit's S1.. stay, impact's follow audit's sentences,
    qol's follow both; each excerpt kept as written), then `considered:` (every serious-matter item of the pack no summary cites: the shard
    readers' reason, or a stub the verifier must replace), `notme:` (the readers' notme items), and the three summaries. `receipts:` is the
    union of the partials' cited items' codes from their own sessions (the first code per item kept). Returns (text, what the merge built)."""
    import evidence_gateway as eg
    import hand_claim_checks as hcc
    import hand_score as hs
    secret = eg.load_secret(create=False)
    head = {tag: [] for tag in HEAD_ORDER}
    supports, extra, receipts, blocks, counts = [], [], {}, {}, {}
    offset = 0
    db = eg.connect()
    try:
        for section in SECTION_ORDER:
            who, session, text = parts[section]
            part = text.split('\n')
            head_end = next((i for i, line in enumerate(part) if line.startswith('## ')), len(part))
            for line in part[:head_end]:
                if not line.strip():
                    continue
                tag = line.partition(':')[0].strip()
                if tag == 'support':
                    match = re.match(r'^(support:\s*)S(\d+)(.*)$', line)
                    supports.append(f'{match.group(1)}S{int(match.group(2)) + offset}{match.group(3)}' if match else line)
                elif tag in SECTION_BUILT:
                    continue
                elif tag in head:
                    head[tag].append(line)
                else:
                    extra.append(line)
            blocks[section] = section_block(part, section)
            counts[section] = len(hcc.sentences(hs.parse_compact(text)[1].get(section, '')))
            for n in eg.cited_numbers('\n'.join(part[:head_end] + blocks[section])):
                if n in pack and n not in receipts:
                    code = eg.code_for(secret, session, key, n, eg.item_sha(pack[n]))
                    if eg._opened(db, secret, session, key, n, code):
                        receipts[n] = code
            offset += counts[section]
    finally:
        db.close()
    notme = sorted({n for n, record in notes.items() if record['kind'] == 'notme'})
    head_lines = [line for tag in HEAD_ORDER for line in head[tag]] + extra
    body = '\n'.join(head_lines + supports)
    cited = set(eg.cited_numbers('\n'.join([body] + [line for section in SECTION_ORDER for line in blocks[section]]))) - set(notme)
    entries, stubs, lesser = [], [], []
    cited_kinds = {k: matter_kinds(str(pack[k].get('text') or '')) for k in sorted(cited) if k in pack and hcc.serious_matches(str(pack[k].get('text') or ''))}
    cited_kinds = {k: kinds for k, kinds in cited_kinds.items() if kinds}
    for n in sorted(pack):
        if not hcc.serious_matches(str(pack[n].get('text') or '')) or n in cited:
            continue
        record = notes.get(n)
        k = lesser_matter_of(str(pack[n].get('text') or ''), cited_kinds)
        name_word = name_only_matter(str(pack[n].get('text') or ''), key)
        if record and record['kind'] in hcc.CONSIDERED_REASONS and record['kind'] != 'notme':
            entries.append(f"{n} {record['kind']}" + (f" {record['detail']}" if record['detail'] else ''))
        elif name_word:
            entries.append(f'{n} immaterial its only matter word is the employer\'s own name ("{name_word}")')
            lesser.append(n)
        elif k is not None:
            entries.append(f'{n} lesser_matter {k}')
            lesser.append(n)
        else:
            entries.append(f'{n} <cite it, or set it aside: immaterial WHY | outside_rule RULE | duplicate_of K | other_party ENTITY>')
            stubs.append(n)
    lines = ['receipts: ' + (' '.join(f'{n}:{receipts[n]}' for n in sorted(receipts)) if receipts else 'none')]
    lines += head_lines + supports
    lines.append('considered: ' + '; '.join(entries) if entries else 'considered: none')
    if notme:
        lines.append('notme: ' + ', '.join(str(n) for n in notme))
    for section in SECTION_ORDER:
        lines += blocks[section]
    info = {'receipts': len(receipts), 'considered_reasons': len(entries) - len(stubs) - len(lesser), 'considered_stubs': stubs,
            'lesser_matter_filled': lesser, 'notme': notme,
            'sentences': counts, 'cited': sorted(cited), 'partials': {section: parts[section][0] for section in SECTION_ORDER}}
    return '\n'.join(lines) + '\n', info


def whole_problems(key: str, text: str) -> list:
    """2.5.0: the checks `add` runs on the merged draft (hand_score.add_problems: the build's checks; receipts are the verify's to write):
    [] when they pass. Records nothing."""
    import hand_score as hs
    try:
        return hs.add_problems(key, text, note='', staff=0)
    except SystemExit as refusal:
        return split_message(refusal.code)
    except Exception as error:
        return [f'the checks stopped on an error: {error}']
