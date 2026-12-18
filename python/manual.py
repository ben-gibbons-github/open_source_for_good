"""The shared worker's manual (safeguards O1 and O2, the owner's approval 2026-10-27): one versioned manual in agent/manual/, and the
ONLY source of a scoring, review, checking or vibe-reading prompt.

    python3 python/manual.py list                                  # the phases, each one's role, its gated commands and manual fingerprint
    python3 python/manual.py render PHASE --who NAME [--key KEY] [--writer NAME] [--dry-run] [--search-budget N] [--tag TAG] [--chunk i/N]
                                                                   # starts the session for PHASE and prints ONE bootstrap line (the only
                                                                   # text an agent is handed); logs the session, the full text (seal
                                                                   # included), the phase, version and sha256 of the bootstrap line
    python3 python/manual.py render-plan --key KEY --tag RUN [--dry-run]   # 1.9.0: the writer's full re-record session (one call); prints one JSON
                                                                   # object of bootstrap lines, the later steps still null
    python3 python/manual.py render-next --key KEY --tag RUN --step round1|verify1|round2|verify2 [--retry SECTIONS]
                                                                   # 1.9.0: the next step's sessions, once the draft (and the step before) exist;
                                                                   # prints one JSON object (the step's lines, or what it is waiting for)
    python3 python/manual.py show --session S                      # prints the logged full manual text of the session, seal included; every
                                                                   # call is logged. A gated command is refused until a show ran
    python3 python/manual.py seal --session S --seal SEAL          # verifies the seal of a manual session (an agent may run it first)
    python3 python/manual.py build-docs                            # regenerates agent/prompts/*.md and the coordinator's chief rules file
    python3 python/manual.py status                                # the version, and whether the generated files are current

The manual: agent/manual/shared.md (the rules every phase follows), one file per phase (agent/manual/PHASE.md, with a {{SHARED}} marker
where the shared rules go), agent/manual/coordinator_notes.md (the coordinator's own notes, never sent to an agent) and VERSION. A phase's
prompt is its file with the shared rules in place of the marker, the placeholders {WHO}, {KEY} and {SESSION} filled, and the seal at the end.
Every gated command of the session must carry the seal on its first call (evidence_gateway.py, verify_seal and _check_phase): a session
the coordinator started from a copy of the text, or from a changed manual, is refused.

2.4.0 (2026-10-27, 9.129.0, the cost and speed plan step 1, the coordinator's direction after batch 8; VERSION is bumped by the coordinator
after the lane): the item notes. An employer whose pack holds more than NOTES_ITEMS (100) items is read first in shards of 100 items: render-plan
starts one item_notes session per shard (names nt + hash + n + index) and no writer; each shard reader writes one line per item of its shard
(`N use SECTIONS "span"`, a considered reason or `N skip`) and checks it with `manual.py notes-check --session S`; `render-next --step writer`
starts the writer once every shard's notes pass (its packet shows each item's note, the item whole where the note says use, else its head);
`render-next --step notes --retry i,j` re-renders shards. A pack of 100 items or fewer renders exactly as before. item_notes.md is the phase.

2.1.0 (2026-10-27, the coordinator's direction after batch 6, packets 1.0.0): the work packet. A session rendered with --packet (render, render-plan, render-next) is shown its packet by `show` (python/packets.py): the phase rules, every item it needs whole with its receipt code (logged to the session), the precomputed checks, the draft or copy and findings, a pre-filled skeleton, the seal last. The bootstrap line and the plain text are unchanged. The phase files now say the packet holds the evidence (full_rerecord 1, section_check 2, verify 2). review_full: the review report prints the impact chips line; a repeated `none` chips line is allowed. `add --dry-run --all-problems` reports every problem with its line.

2.3.0 (2026-10-27, 9.128.4, the coordinator's direction after batch 8): the workers' brief (agent/hand_score_brief.md) is printed in the
work packet of a full re-record (packets.py, its BRIEF section), so no read of the file is needed; the phase line names the packet's copy
(BRIEF_IN_PACKET) or the read (BRIEF_READ, a plain session). Read-only commands accept the --session the hook requires (hand_score kinds and
update-check, checker_holds list and show); python/tests/test_agent_hook_9_128_4.py checks every allowed command.

2.0.0 (2026-10-27, the coordinator's decisions 2 and 3 after the MTC, Sumitomo Electric, PayPal and McKinsey refusals): (1) the considered
check of a LARGE draft (more than 30 serious-matter items the omission gate lists) is N chunk checks, `render section_check --section considered
--chunk i/N` (N = ceil(items / 30)), each given only its 30 items; each writes its own findings file (NAME_findings_considered_cI_rR.jsonl), and
the verify reads every chunk's file (evidence_gateway.units_of, section_check_problems). A chunk's NAME takes the index 4I (sc+hash+rR+n4I). render-next
starts the chunks itself and names a chunk as considered_cI (a retry takes that name). (2) A full re-record of a LARGE employer shows the writer
its serious items in batches of 30 ({LARGE}, large_draft_text). (3) The `legally separate` rule (hand_claim_checks.legal_separation_problems): a
considered or notme reason that says an entity is legally separate must name an item that states it.

1.9.0 (2026-10-27, the coordinator's approval "do all of these": fewer agents and smaller prompts, no quality loss): (1) one render step per
employer: `render-plan` starts the writer's session at once, and `render-next` starts each later step (round1, verify1, round2, verify2)
when its inputs exist, printing one JSON object of bootstrap lines (the names as rerecord_batch.js named them, names_for); (2) the shared
rules are tagged blocks (`<!-- sections: ... -->` in shared.md: audit, impact, qol, counts, considered, all): a section_check gets its
section's blocks and the `all` blocks, full_rerecord and verify the full set (shared_text); (3) the counts checker opens only the items its
figure lines cite and the conflicting-figure scan flags (hand_claim_checks.figure_scan), the considered checker only the serious items the
omission gate flags (hand_claim_checks.omission_flags); both lists are printed in the session's text (ITEM_LIST, shown by `show`); (4) round 2
is skipped for a section whose round-1 findings say none and whose lines the round-1 verify did not change (section_changes.py; the skip is
logged in section_skips, accepted by the final add, and a round-1 finding re-opens it); a missing findings file makes the verify wait
(section_missing), and a failed check is re-rendered once under a new NAME (round1 --retry).

1.8.0 (2026-10-27, 9.128.2, the coordinator after review batch 1): a reviewer whose `fix` would drop a summary under its word floor, or needs a
line only a full re-record writes, sends the key back with `ai_batch.py reask KEY --note` (review_full: "Fix or reask"); the key goes to the
front of the queue and the next full re-record shows the findings as "Reviewer's findings to fix" (the {NOTE} line of full_rerecord, from the
latest reask note that no later hand answer has answered to: reviewer_note_line).

1.7.2 (2026-10-27, the coordinator's fixes after batch 2): the re-record names carry the run tag (rerecord_batch.js names(key)); a
claim-check suspension counts only adds of the last 24 hours in the name's current run tag (suspensions.py); the support check reads
an old capture's date from the cited item's printed header as well as its body (shared rules, "Claims with exact source spans"; hand_claim_checks.py),
and matches excerpts against the printed `domain date: text` line.

1.7.1 (2026-10-27, the pilot rr-pilot1 found process bugs): a section_check render refuses a NAME that is the draft's writer or a verifier of
that key in the run, and any section_check for a round once that round's verify is rendered (evidence_gateway.section_check_gate); the
final round may run `add --dry-run` as often as it needs before its one real add; a dry run's refusals are logged with dry = 1 and never
count toward a suspension; a serious-matter item set aside as another party's is `considered: N other_party <entity>` (one rule, shared
rules "Namesakes and other parties"); staff words in the other languages (hand_claim_checks.EMPLOYEE_STEMS); the verify phase writes only
its own copy and view, never a findings file (permissions.json).

1.7.0 (2026-10-27, the coordinator's decision of the section checks, from the measured dry batch: five focused checkers, one section each,
then a fixer): the phase `section_check` (role checker; `render section_check --section audit|impact|qol|counts|considered --draft PATH
--round N --key K --writer W`) checks ONE section of a draft and writes its findings, one JSON object per line, to its own file
/tmp/jsfg-hand-answers/NAME_findings_SECTION_rN.jsonl (the only file it may write). The `verify` phase runs in rounds: round 1 is a dry
run (`--round 1 --dry-run`: a copy of the draft, the round-1 findings applied, `add --dry-run`); round 2 is `--round 2 --final` (the same
copy, the round-2 findings, the real `add --verified-by`). A final verify needs both rounds of the five section checks on record in
the render log (evidence_gateway.check_final_sections, refused otherwise). The render log keeps section, round, final and writer.

1.6.0 (2026-10-27, the coordinator's decisions 1 to 3 after dry batch 3): a full re-record is checked with `add --dry-run` only and
reports its draft path; the new phase `verify` (role worker, a fresh agent that never wrote the draft; render needs --writer NAME) checks
that draft against its cited items and records it with `add --verified-by NAME` (the writer is add's --who). The bootstrap line is a
neutral pointer: "Session S for NAME (PHASE): your instructions are the output of python3 python/daemon.py call S -- python3 python/manual.py show --session S".

1.5.0 (2026-10-27, the coordinator's decisions 2 and 3 after dry batches 1 and 2): a dry-run render's text begins with a `DRY RUN` line (a
dry run makes no new search: full_rerecord's DRY RUN rule); alignment work is a FULL re-record (update is the coordinator's targeted fix,
score_queue.phase_for); the shared rules name the accolade rule (a ranking, award or listing item earns no medal, 9.128.1) and the count
rule (a non-default programme medal cites an item that states a count, scoringGuide 10.81).

1.4.0 (2026-10-27, safeguards plan item H, 9.128.0): every summary sentence is numbered S1, S2, ... and each cited item of it gets a hidden
`support:` line whose excerpt is copied exactly from the item text the gateway printed; the sentence's figures, proper nouns and
qualifier words must appear in its excerpts (hand_claim_checks.support_problems). `add` and `update-check` print a problem as a warning
until the owner decides to refuse (hand_score.SUPPORT_REFUSES).

1.3.0 (2026-10-27, the dry batch: three of six relayed prompts differed from their renders): the coordinator relays ONE short bootstrap
line, "You are NAME, a PHASE agent. Run exactly: python3 python/daemon.py call S -- python3 python/manual.py show --session S ...". The agent runs show, which prints the
full text it was rendered with. Nothing is relayed by a model in between, and the sentinel compares the agent's first message with the
bootstrap line exactly and checks that a `show` came before any gated command.
"""
from __future__ import annotations
import os as _os  # 2026-10-30: BLAS threads capped at 2 (same results as the default here; see lazy_import.py)
_os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import evidence_gateway as eg  # noqa: E402
import section_changes  # noqa: E402  (1.9.0: which sections a verify round changed)
import packets  # noqa: E402  (2.1.0-prep: the work packet a render --packet session is shown)

MANUAL = ROOT / 'agent' / 'manual'
PROMPTS = ROOT / 'agent' / 'prompts'
CHIEF_RULES = ROOT / 'python' / 'experiments' / 'track_batch' / 'pool_loop' / 'loop16' / 'chief_run_rules.md'
SHARED_MARK = '{{SHARED}}'
# 1.3.0: the one line an agent is handed; its instructions are what `show` prints (the words are fixed: the sentinel compares them).
DRY_RUN_LINE = 'DRY RUN: this session is a dry run (manual.py render --dry-run). It makes no paid search; its add is --dry-run only.'
# 1.6.0 (the coordinator's decision 2): a neutral pointer, not an instruction (the harness flags "Run exactly: ..." as instruction-like).
# Its words are fixed: the sentinel compares the agent's first message with this line exactly.
BOOTSTRAP = 'Session {session} for {who} ({phase}): your instructions are the output of python3 python/daemon.py call {session} -- python3 python/manual.py show --session {session}'
PLACEHOLDER = re.compile(r'\{(WHO|KEY|SESSION|WRITER|SECTION|ROUND|DRAFT|FINDINGS|FINDINGS_LIST|MODE|COPY_STEP|RECORD_STEP|NOTE|ITEM_LIST|LARGE|BRIEF)\}')
# 2.0.0: a considered check of more than CHUNK_ITEMS serious items is one chunk check per CHUNK_ITEMS items (chunk_count)
CHUNK_ITEMS = 30   # the default; begin() overrides it for ONE THREAD ONLY (see _chunk_items, 2026-10-30) -- read through
# _chunk_items(), never this name directly, so a concurrent call on another thread (the daemon's in-process execution) can
# never see another call's override (it was a bare global, racy: evidence_gateway.py's "one process is one command" no
# longer holds under the daemon)
import threading as _threading
_chunk_items_local = _threading.local()


def _chunk_items() -> int:
    """CHUNK_ITEMS for the calling thread: the module default, unless begin() set an override for THIS thread."""
    return getattr(_chunk_items_local, 'value', CHUNK_ITEMS)
CHUNK_LABEL = re.compile(r'considered_c(\d+)')
# 2.4.0 (item notes): an employer whose pack holds more than NOTES_ITEMS items is read in shards of NOTES_ITEMS items, one item_notes
# session per shard, before its writer; a pack of NOTES_ITEMS or fewer is rendered exactly as before.
NOTES_ITEMS = 100
NOTES_STEP = 'notes'
WRITER_STEP = 'writer'
# 2.5.0 (section writers, cost and speed plan step 1b): a run planned with render-plan --sections reads its pack in shards (one shard for a
# pack of NOTES_ITEMS items or fewer), then three section writers write one section each (render-next --step sections), and the round-1
# step merges their partial answers into the writer's draft (merge_section_drafts). Its section letters name the NAMEs rs+hash+letter.
SECTIONS_STEP = 'sections'
SECTION_ORDER = ('audit', 'impact', 'qol')   # the summary order numbered_sentences numbers the support lines in (hand_claim_checks)
SECTION_LETTERS = {'audit': 'a', 'qol': 'q', 'impact': 'i'}
SECTION_BUDGET = -(-eg.DEFAULT_BUDGET['worker'] // 3)   # a third of the employer's search budget (rounded up): 5 of 15


def shard_numbers(pack, index: int) -> list:
    """2.4.0: the items of shard INDEX (1-based) of a pack: the pack's item numbers in number order, positions (index-1)*NOTES_ITEMS to
    index*NOTES_ITEMS-1."""
    ordered = sorted(pack)
    return ordered[(index - 1) * NOTES_ITEMS:index * NOTES_ITEMS]


def shard_count(pack) -> int:
    """2.4.0: the number of item_notes shards of a pack: 0 when it holds NOTES_ITEMS items or fewer, else ceil(items / NOTES_ITEMS)."""
    return 0 if len(pack) <= NOTES_ITEMS else -(-len(pack) // NOTES_ITEMS)


def key_pack(key: str) -> dict:
    """2.4.0: KEY's evidence pack for the shard plan; {} when it cannot be read yet (the plan then renders the writer at once, as before)."""
    try:
        return pack_items(key)
    except (Exception, SystemExit):
        return {}
# 1.7.0 (the section checks, the coordinator's decision 1 after the measured dry batch): one focused checker per section of a draft
SECTIONS = eg.SECTIONS
SECTION_HEADING = re.compile(r'^## section (\w+)\s*$', re.M)
VERIFY_MODE = {
    False: 'This round is NOT final: your add is --dry-run only, and you record nothing. A later final round records the draft.',
    True: 'This round is FINAL: after the dry check passes, you record the draft with the real add (step 6).',
}
COPY_STEPS = {
    # 2.11.0 (2026-10-28, rr-lane83 Albertsons: a round-1 verifier read the draft again though its packet prints it, typed an 11K copy
    # out with Write, rewrote the whole file four times and re-read it after each dry check: about 70K characters of context a verifier)
    1: ('Make your copy with one command (the draft is printed in your packet; do not read it again): `python3 python/files.py write '
        '--session {SESSION} --from /tmp/jsfg-hand-answers/{WRITER}_answer.txt /tmp/jsfg-hand-answers/{WHO}_answer.txt`. You edit that copy '
        'only; never the writer\'s file.'),
    2: ('Your copy /tmp/jsfg-hand-answers/{WHO}_answer.txt already holds round 1\'s corrected text. Do not copy the draft again: read your copy with '
        '`python3 python/files.py read /tmp/jsfg-hand-answers/{WHO}_answer.txt --session {SESSION}` and edit that file.'),
}
# 2.22.0 (the cost plan: a verifier's context passed 100K tokens by its first dry check, median 119K, and every later request was priced
# at 5x): a verify that hands off after its first dry check is continued by a fresh session of the same NAME (begin --cont), which
# starts from the copy, not the draft
CONT_STEP = ('You CONTINUE this round (2.22.0): the first session of your NAME applied the findings, checked every line and handed off after '
             'its first dry check. Your copy /tmp/jsfg-hand-answers/{WHO}_answer.txt holds its edits (printed in your packet as DRAFT). Do not copy '
             'the draft again and do not redo its line check: run the dry check, fix what it names in your copy (check each fix against its '
             'item), and repeat until it passes. Never hand off again.')
RECORD_STEPS = {
    False: ('Record nothing in this round: stop after the dry check passes. A final round records the draft (manual 1.7.0).'),
    True: ('Record it: `python3 python/hand_score.py add "{KEY}" /tmp/jsfg-hand-answers/{WHO}_answer.txt --who {WRITER} --verified-by {WHO} --session {SESSION} '
           '--staff N --note "verified by {WHO}: <what you checked in both rounds, and what you changed>"`. `add` stores both names: the writer and you as the verifier.'),
}
GENERATED = 'GENERATED FROM agent/manual by python/manual.py build-docs (manual version {version}). Do not edit this file: change the manual.'
# the generated templates the older prompt path reads (agent_prompt.py): template name -> phase
TEMPLATES = {'worker_full': 'full_rerecord', 'worker_update': 'update', 'reviewer': 'review_full', 'checker': 'spot_check'}


def phases() -> list[str]:
    return sorted(eg.PHASE_ACTIONS)


def only_section(body: str, section: str) -> str:
    """1.7.0: the section_check manual keeps the checklist of SECTION only. Each `## section NAME` block is one checklist; the others are
    removed, and the chosen block's heading becomes a plain paragraph of its own (the section is named in the bootstrap's text)."""
    if section not in SECTIONS:
        raise SystemExit(f'--section must be one of {", ".join(SECTIONS)} (manual 1.7.0)')
    parts = re.split(r'(?m)^(?=## )', body)
    kept = []
    found = False
    for part in parts:
        match = SECTION_HEADING.match(part)
        if match is None:
            kept.append(part)
        elif match.group(1) == section:
            found = True
            kept.append(SECTION_HEADING.sub('## Your section: {SECTION}', part, count=1))
    if not found:
        raise SystemExit(f'agent/manual/section_check.md has no checklist for section {section}')
    return ''.join(kept)


SHARED_BLOCK = re.compile(r'^<!-- sections: ([a-z ]+) -->$')
SHARED_TAGS = ('audit', 'impact', 'qol', 'counts', 'considered', 'all')


def shared_blocks(raw: str | None = None) -> list:
    """1.9.0: shared.md as [(tags, text)] blocks. Each block starts at a `<!-- sections: TAGS -->` line (removed from the text) and runs
    to the next one. Every line of the file belongs to a block; a block's tags name the sections its rules serve (SHARED_TAGS)."""
    raw = (MANUAL / 'shared.md').read_text() if raw is None else raw
    blocks = []
    for line in raw.split('\n'):
        match = SHARED_BLOCK.match(line)
        if match:
            tags = frozenset(match.group(1).split())
            if not tags or tags - set(SHARED_TAGS):
                raise SystemExit(f'shared.md: the block tags {sorted(tags)} are not {", ".join(SHARED_TAGS)} (manual 1.9.0)')
            blocks.append([tags, []])
        elif not blocks:
            raise SystemExit('shared.md: text before its first <!-- sections: TAGS --> marker (manual 1.9.0)')
        else:
            blocks[-1][1].append(line)
    return [(tags, '\n'.join(lines)) for tags, lines in blocks]


def shared_text(section: str = '') -> str:
    """1.9.0: the shared rules a phase gets. SECTION '' is the full set (full_rerecord, verify and every review phase); a section gets
    the blocks tagged with that section and the blocks tagged `all` (the section_check prompt, shared_blocks)."""
    keep = [text for tags, text in shared_blocks() if not section or 'all' in tags or section in tags]
    return '\n'.join(keep).rstrip() + '\n'


def phase_text(phase: str, section: str = '') -> str:
    """The phase's file with the shared rules in place of its marker (the placeholders are still in the text). 1.9.0: a section_check
    gets only its section's shared blocks (shared_text)."""
    if phase not in eg.PHASE_ACTIONS:
        raise SystemExit(f'no phase {phase!r}: one of {", ".join(phases())} (manual.py list)')
    eg.manual_sha(phase)   # refuses a missing file
    body = (MANUAL / f'{phase}.md').read_text()
    body = re.sub(r'^# Phase [^\n]*\n+', '', body)   # the file's title is for readers of the manual, not part of the prompt
    if phase == 'section_check':
        body = only_section(body, section)
    if SHARED_MARK not in body:
        raise SystemExit(f'agent/manual/{phase}.md has no {SHARED_MARK} marker: the shared rules have no place in it')
    shared = shared_text(section if phase == 'section_check' else '')
    if phase == 'item_notes':   # 2.4.0: a shard reader is given the serious-matter, namesake and set-aside blocks only (notes_shared_text)
        shared = notes_shared_text()
    if phase == 'section_draft':   # 2.5.0: a section writer is given its section's blocks (section_draft_shared)
        if section not in SECTION_LETTERS:
            raise SystemExit(f'section_draft needs its section: one of {", ".join(SECTION_ORDER)} (manual 2.5.0)')
        shared = section_draft_shared(section)
    return body.replace(SHARED_MARK, shared).rstrip() + '\n'


def section_draft_shared(section: str) -> str:
    """2.5.0 (section_draft): the shared blocks a section writer is given: those tagged `all` and the section's own tags. The audit writer
    also takes `counts` (the headcounts it cites) and `considered` (the serious matters, whose considered line the code builds)."""
    tags = {section} | ({'counts', 'considered'} if section == 'audit' else set())
    return '\n'.join(text for block_tags, text in shared_blocks() if 'all' in block_tags or block_tags & tags).rstrip() + '\n'


def notes_shared_text() -> str:
    """2.4.0 (item_notes): the shared blocks a shard reader is given: those tagged `considered` (the serious matters, the namesakes and
    other parties, the set-aside reasons, notme). The `all` blocks are not, so the reader's text stays short."""
    return '\n'.join(text for tags, text in shared_blocks() if 'considered' in tags).rstrip() + '\n'


def fill(text: str, who: str, key: str, session: str, writer: str = '', extra: dict | None = None) -> str:
    """Each placeholder replaced once everywhere it occurs; nothing else is touched. A phase with no employer key (the shared rules
    mention {KEY} in their examples) fills it with 'none'. WRITER (1.6.0) is the draft's writer a verify session checks. EXTRA (1.7.0)
    holds the section, round, draft, findings and the round's wording; a placeholder it does not give is 'none'."""
    values = {'WHO': who, 'KEY': key or 'none', 'SESSION': session, 'WRITER': writer or 'none'}
    values.update(extra or {})
    return PLACEHOLDER.sub(lambda m: values.get(m.group(1), 'none'), text)


def check_key(key: str) -> str:
    if '"' in key or '\n' in key or '\r' in key or not key.strip():
        raise SystemExit('--key must be the employer key as `next` printed it: no double quote, no line break, not empty')
    return key


def seal_block(session: str, phase: str) -> str:
    seal = eg.seal_for(session, phase, eg.manual_version())
    return (f'\n---\nSeal: pass `--seal {seal}` on this session\'s first gated command (hand_score add, ai_batch release, fix, reask, discard or reopen, '
            f'checker_holds hold or clear, audits verdict), or run `python3 python/manual.py seal --session {session} --seal {seal}` first. A gated command '
            f'before the seal is verified is refused.\n\nSEAL: {seal}\n')


def bootstrap_line(who: str, phase: str, session: str) -> str:
    return BOOTSTRAP.format(who=who, phase=phase, session=session)


JSFG = '/tmp/jsfg-hand-answers/'


def reviewer_note_line(key: str) -> str:
    """1.8.0 (9.128.2): the reviewer's findings the latest reask of KEY left (ai_batch.latest_reask_note), as the line full_rerecord
    shows; '' when there is none (the line then goes). The note is inserted verbatim, never filled again."""
    import ai_batch as ab
    note = ' '.join(ab.latest_reask_note(key).split()) if key else ''
    return (f"Reviewer's findings to fix: {note} The reviewer sent this key back: write the answer again so that each finding is fixed, "
            f"from the same evidence.") if note else ''


def check_section_render(section: str, review_round, draft: str, key: str, writer: str) -> None:
    """1.7.0: a section_check render needs its section, its round (1 or 2), the draft it checks (an existing file), the employer key and the draft's writer."""
    if section not in SECTIONS or review_round not in (1, 2):
        raise SystemExit('section_check needs --section (audit, impact, qol, counts or considered) and --round 1 or 2 (manual 1.7.0)')
    if not draft or not Path(draft).exists():
        raise SystemExit(f'section_check needs --draft PATH, an existing draft file (got {draft!r})')
    if not key or not writer:
        raise SystemExit('section_check needs --key and --writer (the draft\'s writer)')


def check_verify_render(who: str, key: str, writer: str, tag, review_round, final: bool, dry_run: bool) -> dict:
    """1.7.0: a verify round renders only when its inputs are on record: round 1 needs the five round-1 section checks; round 2 (FINAL)
    needs the round-1 copy and both rounds of the five section checks. A round that is not final is a dry run; the final round is not.
    Returns {section: the findings file(s) of the round's check} (2.0.0: a chunked considered check names every chunk's file)."""
    if review_round not in (1, 2):
        raise SystemExit('verify needs --round 1 or 2 (manual 1.7.0)')
    if final and review_round != 2:
        raise SystemExit('--final is the second round only: the real add needs both rounds of the section checks (manual 1.7.0)')
    if final and dry_run:
        raise SystemExit('a final verify records the draft: render it without --dry-run (manual 1.7.0)')
    if not final and not dry_run:
        raise SystemExit('a verify round that is not final is a dry run: render it with --dry-run (manual 1.7.0)')
    if not Path(f'{JSFG}{writer}_answer.txt').exists():
        raise SystemExit(f'verify needs the writer\'s draft {JSFG}{writer}_answer.txt on disk')
    if review_round == 2 and not Path(f'{JSFG}{who}_answer.txt').exists():
        raise SystemExit(f'verify round 2 needs its round-1 copy {JSFG}{who}_answer.txt (the round-1 verify wrote it)')
    rounds = tuple(range(1, review_round + 1))
    problems = eg.section_check_problems(key, writer, tag, rounds=rounds)
    if problems:
        raise SystemExit('verify refused: the section checks are not all on record (manual 1.7.0):\n  ' + '\n  '.join(problems))
    units = eg.units_of(key, writer, tag, review_round)
    # 1.9.0: a round-2 check that was skipped has no findings file (its section is named, not read); 2.0.0: every chunk's file is named
    found = {}
    for section in SECTIONS:
        paths = [eg.findings_path(who, section, review_round, chunk) for _, who, chunk in units[section] if who]
        found[section] = ', '.join(paths) if paths else f'no round {review_round} check of this section: skipped (manual 1.9.0)'
    return found


def pack_items(key: str) -> dict:
    """{n: item} of KEY's evidence pack, the one `add` validates against (hand_score.view_prompt). Tests replace it."""
    import hand_score as hs
    import claim_check
    prompt, _header = hs.view_prompt(key)
    return claim_check.evidence_items(prompt)


CITE_NUMBER = re.compile(r'@(\d+)|\[(\d+)\]')


def chunk_count(items: int) -> int:
    """2.0.0: the number of chunk checks a considered check of ITEMS serious items takes: 0 when it fits one check (30 or fewer), else
    ceil(items / CHUNK_ITEMS)."""
    return 0 if items <= _chunk_items() else -(-items // _chunk_items())


def considered_flags(key: str, draft: str) -> list:
    """1.9.0: the serious-matter items the omission gate flags for DRAFT, as [(item, matched words)] (hand_claim_checks.omission_flags, the
    same pack and citations `add` uses)."""
    import hand_score as hs
    import hand_claim_checks as hcc
    text = Path(draft).read_text()
    fields, _summaries = hs.parse_compact(text)
    notme, _unread = hs.notme_numbers(text)
    return hcc.omission_flags(fields.get('considered', []), pack_items(key), hcc.cited_numbers(text, notme))


def checklist_data(section: str, key: str, draft: str, chunk: int | None = None) -> list:
    """1.9.0: the items a counts or considered checker opens for DRAFT, as [(item, why)]. counts: the items a figure-bearing line of the
    answer cites, and the items the conflicting-figure scan flags (hand_claim_checks.figure_scan). considered: the serious-matter items
    the omission gate flags (considered_flags). 2.0.0: a considered chunk I gives only its items I*30-29 to I*30 of those flags."""
    if section == 'considered':
        flags = considered_flags(key, draft)
        if chunk:
            flags = flags[(chunk - 1) * _chunk_items():chunk * _chunk_items()]
        return [(n, 'serious matter: ' + ', '.join(repr(w) for w in words[:4])) for n, words in flags]
    if section != 'counts':
        return []
    import hand_score as hs
    import hand_claim_checks as hcc
    text = Path(draft).read_text()
    pack = pack_items(key)
    notme, _unread = hs.notme_numbers(text)
    cited = set()
    for line in text.splitlines():
        if re.search(r'\d', CITE_NUMBER.sub('', line)) and not line.startswith(('receipts:', 'support:', 'notme:', 'considered:')):
            cited |= {int(a or b) for a, b in CITE_NUMBER.findall(line)}
    cited -= set(notme) | {0}
    scoped = {n: item for n, item in pack.items() if n not in set(notme)}
    flagged = hcc.figure_scan(scoped, cited)
    return ([(n, 'a figure line of the answer cites it') for n in sorted(cited) if n in scoped] +
            [(n, 'the conflicting-figure scan: a headcount not within 10% of the answer\'s own') for n in flagged])


def checklist_text(section: str, key: str, session: str, data: list, chunk: int | None = None, total: int = 0) -> str:
    """1.9.0: the list a counts or considered session's prompt prints (the items to open, and the command that opens them). 2.0.0: a chunk
    says which chunk of how many it is."""
    if not data:
        return ('Items to open for this draft: none. Open no other item: write your findings, or `{"none": true}` when nothing in '
                'your section is wrong.')
    part = f' (chunk {chunk} of {total} of the serious items the omission gate lists for this draft)' if chunk else ''
    listing = ', '.join(f'[{n}] ({why})' for n, why in data)
    numbers = ','.join(str(n) for n, _why in data)
    return (f'Items to open for this draft{part} (listed when your session was rendered, from the draft you check): {listing}. Open each whole with '
            f'`python3 python/evidence_gateway.py items "{key}" {numbers} --session {session}`, read each one in full, and open no other item.')


def large_draft_text(key: str) -> str:
    """2.0.0: the writer's {LARGE} line for a LARGE employer (its pack holds more than CHUNK_ITEMS serious-matter items): the items in
    batches of CHUNK_ITEMS, with what each matched. '' for any other employer, or when its pack cannot be read yet."""
    import hand_claim_checks as hcc
    try:
        pack = pack_items(key)
    except (Exception, SystemExit):   # a pack not prepared yet (or unreadable) gets no batch list; the writer's dry check still names items
        return ''
    serious = [(n, hcc.serious_matches(str(item.get('text') or ''))) for n, item in sorted(pack.items())]
    serious = [(n, words) for n, words in serious if words]
    total = chunk_count(len(serious))
    if not total:
        return ''
    batches = []
    for i in range(total):
        batch = serious[i * _chunk_items():(i + 1) * _chunk_items()]
        batches.append(f'batch {i + 1} of {total}: ' + ', '.join(f'[{n}] ({", ".join(repr(w) for w in words[:4])})' for n, words in batch))
    return (f'LARGE DRAFT (manual 2.0.0): this employer\'s evidence lists {len(serious)} serious-matter items, more than {_chunk_items()}. Each one must be '
            f'cited or set aside in your `considered:` line with its reason, so work through them in batches of {_chunk_items()}: set aside or cite one '
            f'batch, then the next. The checkers check the list in the same batches. The serious-matter items of the pack, in batches: '
            + '; '.join(batches) + '.')


# 2.3.0 (9.128.4): a full re-record names the hand-scoring brief. A work packet holds the brief itself (packets.build_from_params, its BRIEF
# section), so the worker needs no read of the file; a plain session reads it through files.py.
BRIEF_IN_PACKET = ('Your packet holds the brief (agent/hand_score_brief.md): read its BRIEF section, whole, page by page, and follow it exactly '
                   'for this one employer,')
BRIEF_READ = 'Read agent/hand_score_brief.md in full (in parts) and follow it exactly for this one employer,'


def render(phase: str, who: str, key: str = '', dry_run: bool = False, search_budget: int | None = None, tag: str | None = None,
           writer: str = '', section: str = '', review_round: int | None = None, draft: str = '', final: bool = False,
           chunk: tuple | None = None, packet: bool = False, shard=None, notes=None, sections: bool = False, fix=None,
           cont: bool = False) -> str:
    """Starts the session for PHASE and returns its bootstrap line (1.3.0). The full text (its seal included) is logged with the
    session; `show_text` prints it. The render log keeps the sha256 of the bootstrap line, the text an agent's first message must equal.
    1.7.0: section_check and verify take their section, round, draft and final flag; the render log keeps them (record_render).
    2.0.0: a considered check of a LARGE draft is rendered per chunk, CHUNK is (i, N): its items, its findings file and its name."""
    role = eg.PHASE_ACTIONS.get(phase, (None,))[0]
    packet = packet or phase in ('item_notes', 'section_draft')   # 2.4.0: a shard reader is always shown its packet; 2.5.0: so is a section writer
    if phase == 'section_draft' and (section not in SECTION_LETTERS or not notes):
        raise SystemExit('section_draft needs its section (audit, impact or qol) and the notes of the shards (render-next --step sections, manual 2.5.0)')
    if phase == 'item_notes' and (not shard or chunk is None):
        raise SystemExit('item_notes needs its shard (the items) and its chunk i/N (manual 2.4.0): render it through render-plan or render-next')
    if packet and phase not in packets.PHASES_WITH_PACKETS:   # 2.1.0-prep: refused before any session starts
        raise SystemExit(f'--packet: phase {phase} has no packet (packets {packets.PACKET_VERSION}: {", ".join(packets.PHASES_WITH_PACKETS)})')
    text = phase_text(phase, section)
    note_values = {}
    if '{NOTE}' in text:   # 1.8.0: a full re-record shows the reviewer's findings from a reask (9.128.2); no note, no line
        line = reviewer_note_line(key)
        if line:
            note_values['NOTE'] = line
        else:
            text = text.replace('{NOTE}\n', '')
    if '{LARGE}' in text:   # 2.0.0: a LARGE employer's writer is shown its serious items in batches; any other employer, no line
        line = large_draft_text(key) if phase == 'full_rerecord' and key else ''
        if line:
            note_values['LARGE'] = line
        else:
            text = text.replace('{LARGE}\n', '')
    if '{BRIEF}' in text:   # 2.3.0 (9.128.4): the brief is in the packet of a packet session, else read through files.py
        note_values['BRIEF'] = BRIEF_IN_PACKET if packet else BRIEF_READ
    if '{KEY}' in (MANUAL / f'{phase}.md').read_text() and not key:
        raise SystemExit(f'phase {phase} needs --key (the employer key, or the vibe sheet\'s tag, as the coordinator names it)')
    if '{WRITER}' in (MANUAL / f'{phase}.md').read_text() and not writer:
        raise SystemExit(f'phase {phase} needs --writer (the NAME of the draft\'s writer, whose draft it checks; manual 1.6.0)')
    if writer and not eg.WHO_RE.match(writer):
        raise SystemExit('--writer needs a reader name of 2 to 32 letters, digits, _ or -')
    key = check_key(key) if key else ''
    data = None
    if chunk is not None and phase not in ('section_check', 'item_notes'):
        raise SystemExit('--chunk is for a section_check of the considered section (manual 2.0.0) or an item_notes shard (2.4.0)')
    if phase == 'section_check':
        check_section_render(section, review_round, draft, key, writer)
        eg.section_check_gate(key, who, writer, tag, review_round)   # 1.7.1: the writer and a verifier never check; late checks refused
        check_chunk(section, key, draft, chunk)                       # 2.0.0: a LARGE considered check is rendered per chunk, only
        if section in ('counts', 'considered'):   # 1.9.0: the items this checker opens, computed for this draft
            data = checklist_data(section, key, draft, chunk=chunk[0] if chunk else None)
    elif phase == 'verify':
        findings = check_verify_render(who, key, writer, tag, review_round, final, dry_run)
    chunk_index, chunks_total = (chunk if chunk else (None, None))
    session = eg.session_start(who, role, dry_run=dry_run, search_budget=search_budget, tag=tag, phase=phase, subject=key or None,
                               section=section or None, review_round=review_round, final=final, writer=writer or None,
                               chunk=chunk_index, chunks=chunks_total)
    extra = {}
    if phase == 'section_check':
        extra = {'SECTION': section, 'ROUND': str(review_round), 'DRAFT': draft,
                 'FINDINGS': eg.findings_path(who, section, review_round, chunk_index)}
        if data is not None:
            extra['ITEM_LIST'] = checklist_text(section, key, session, data, chunk=chunk_index, total=chunks_total or 0)
    elif phase == 'section_draft':   # 2.5.0: the section writer's name for the section it writes
        extra = {'SECTION': section}
    elif phase == 'verify':
        extra = {'ROUND': str(review_round), 'MODE': VERIFY_MODE[final], 'FINDINGS_LIST': '\n'.join(f'- {findings[s]}' for s in SECTIONS),
                 'COPY_STEP': CONT_STEP if cont else COPY_STEPS[review_round], 'RECORD_STEP': RECORD_STEPS[final]}
        extra = {name: fill(value, who, key, session, writer) for name, value in extra.items()}
    filled = fill(text, who, key, session, writer, {**extra, **note_values}).rstrip() + '\n' + seal_block(session, phase)
    if dry_run and phase != 'item_notes':   # 1.5.0: a dry run says so first, so its agent reads the rule that no search is made (2.4.0: a shard reader makes no search and adds nothing)
        filled = DRY_RUN_LINE + '\n\n' + filled
    boot = bootstrap_line(who, phase, session)
    eg.record_prompt(session, boot, filled)
    eg.record_render(session, who, phase, eg.manual_version(), hashlib.sha256(boot.strip().encode()).hexdigest(), key or None,
                     section=section or None, review_round=review_round, final=final, writer=writer or None,
                     chunk=chunk_index, chunks=chunks_total)
    if packet:   # 2.1.0-prep: a --packet session is shown its packet; 2.2.0-prep: the packet is written to a file now (packets.render_packet)
        shown_draft = draft
        if phase == 'verify':
            shown_draft = f'{JSFG}{writer}_answer.txt' if review_round == 1 and not cont else f'{JSFG}{who}_answer.txt'
        packets.render_packet(session, packets.params_of(phase, key, who, writer=writer, section=section, review_round=review_round,
                                                         draft=shown_draft, chunk=chunk, final=final, dry_run=dry_run, tag=tag,
                                                         shard=shard, notes=notes, sections=sections, fix=fix), JSFG)
    return boot


def check_chunk(section: str, key: str, draft: str, chunk: tuple | None) -> None:
    """2.0.0: a considered check renders whole when its draft lists 30 or fewer serious items, else per chunk (--chunk i/N, N the count
    chunk_count gives). Other sections take no chunk."""
    if section != 'considered':
        if chunk is not None:
            raise SystemExit('--chunk is for the considered section only (manual 2.0.0)')
        return
    total = chunk_count(len(considered_flags(key, draft)))
    if chunk is None:
        if total:
            raise SystemExit(f'the considered check of this draft lists more than {_chunk_items()} serious items: render it per chunk, '
                             f'`--chunk i/{total}` for each i (manual 2.0.0)')
        return
    index, count = chunk
    if not total:
        raise SystemExit('this draft\'s considered check is not chunked (30 or fewer serious items): render it without --chunk (manual 2.0.0)')
    if count != total or not 1 <= index <= total:
        raise SystemExit(f'--chunk {index}/{count}: this draft has {total} chunks (manual 2.0.0)')


def parse_chunk(text: str) -> tuple | None:
    """2.0.0: '' is no chunk; 'i/N' is chunk i of N (1 <= i <= N)."""
    if not text:
        return None
    match = re.fullmatch(r'(\d+)/(\d+)', text.strip())
    if not match or not 1 <= int(match.group(1)) <= int(match.group(2)):
        raise SystemExit('--chunk takes i/N, chunk i of N chunks (manual 2.0.0)')
    return int(match.group(1)), int(match.group(2))


STEPS = ('round1', 'verify1', 'round2', 'verify2', NOTES_STEP, WRITER_STEP, SECTIONS_STEP)   # 2.4.0: notes (the shard readers) and writer (the writer of a large pack); 2.5.0: sections


def name_hash(tag: str, key: str) -> str:
    """1.9.0: the hash rerecord_batch.js's names() takes of RUN + '|' + key (two djb2 hashes, base 36). As in the script's loop
    (`for (const c of text)` with `c.charCodeAt(0)`), a character beyond the Basic Multilingual Plane counts as its high surrogate."""
    a, b = 5381, 52711
    for char in f'{tag}|{key}':
        code = ord(char)
        if code > 0xFFFF:
            code = 0xD800 + ((code - 0x10000) >> 10)
        a = (((a * 33) & 0xFFFFFFFF) ^ code) & 0xFFFFFFFF
        b = ((b * 31) + code) % 2147483647
    return _base36(a) + _base36(b)


def _base36(n: int) -> str:
    digits, out = '0123456789abcdefghijklmnopqrstuvwxyz', ''
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if n == 0:
            return out


def names_for(key: str, tag: str) -> dict:
    """1.9.0: the NAMEs of a run's employer, as rerecord_batch.js names them: the writer rw+H, the verifier rv+H and the checker of
    round R section I sc+H+rR+nI (a retry adds t). H is name_hash(tag, key), so a key's names differ from one run to the next."""
    h = name_hash(tag, key)
    return {'writer': 'rw' + h, 'verifier': 'rv' + h, 'checker': lambda review_round, i, suffix='': f'sc{h}r{review_round}n{i}{suffix}'}


def plan(key: str, tag: str, dry_run: bool = False, packet: bool = False, sections: bool = False) -> dict:
    """1.9.0 (render-plan): the writer's full re-record session, started at once; the later sessions need the draft, so render-next starts
    them. Returns the bootstrap lines of the steps (null until started) and the NAMEs the coordinator passes to score_queue.py.
    2.4.0: a pack of more than NOTES_ITEMS items renders its item_notes shards first, one session per shard, and no writer yet: the
    result's `notes` maps each shard's number to its bootstrap line; render-next --step writer starts the writer once every shard passes."""
    key = check_key(key)
    if not tag or not tag.strip():
        raise SystemExit('render-plan needs --tag RUN (the run tag, rerecord_batch.js RUN)')
    names = names_for(key, tag)
    named = {'writer': names['writer'], 'verifier': names['verifier']}
    if sections:   # 2.5.0: the section writers' plan: the shards first, then render-next --step sections
        return plan_sections(key, tag, names, named, dry_run)
    again = existing_line(names['writer'], 'full_rerecord', tag, key)   # 2026-10-27: asked again, the sessions it started (no new one)
    if again:
        return {'writer': again, 'round1': None, 'verify1': None, 'round2': None, 'verify2': None, 'names': named, 'again': True}
    count = shard_count(key_pack(key))
    if count:
        h = name_hash(tag, key)
        shards = {str(i): existing_line(f'nt{h}n{i}', 'item_notes', tag, key) for i in range(1, count + 1)}
        if all(shards.values()):
            return {'notes': shards, 'writer': None, 'round1': None, 'verify1': None, 'round2': None, 'verify2': None, 'names': named, 'again': True}
        return plan_notes(key, tag, names, count, dry_run)
    writer_line = render('full_rerecord', names['writer'], key, dry_run=dry_run, tag=tag, packet=packet)
    return {'writer': writer_line, 'round1': None, 'verify1': None, 'round2': None, 'verify2': None,
            'names': {'writer': names['writer'], 'verifier': names['verifier']}}


def plan_notes(key: str, tag: str, names: dict, count: int, dry_run: bool = False, sections: bool = False) -> dict:
    """2.4.0: the item_notes sessions of a large pack, one per shard of NOTES_ITEMS items (names nt + name hash + n + index). The writer
    is not started: render-next --step writer starts it once every shard's notes pass notes-check. 2.5.0 (SECTIONS): the shards of a run
    whose sections are written by section writers; their params say so (render-next --step sections reads it)."""
    key_pack_items = key_pack(key)
    h = name_hash(tag, key)
    notes = {}
    for index in range(1, count + 1):
        notes[str(index)] = render('item_notes', f'nt{h}n{index}', key, dry_run=dry_run, search_budget=0, tag=tag, chunk=(index, count),
                                   shard=shard_numbers(key_pack_items, index), packet=True, sections=sections)
    return {'notes': notes, 'writer': None, 'round1': None, 'verify1': None, 'round2': None, 'verify2': None,
            'names': {'writer': names['writer'], 'verifier': names['verifier']}}


def section_shards(pack) -> int:
    """2.5.0: the shards of a sections run: one for a pack of NOTES_ITEMS items or fewer, else ceil(items / NOTES_ITEMS)."""
    return max(1, shard_count(pack))


def plan_sections(key: str, tag: str, names: dict, named: dict, dry_run: bool = False) -> dict:
    """2.5.0 (render-plan --sections): the item_notes shards of KEY's pack (section_shards), asked again they return the shards already
    started. No writer is rendered: render-next --step sections renders the three section writers once every shard passes."""
    pack = key_pack(key)
    if not pack:
        raise SystemExit(f'render-plan --sections: the pack of {key} cannot be read, so its shards cannot be planned (manual 2.5.0)')
    count = section_shards(pack)
    h = name_hash(tag, key)
    shards = {str(i): existing_line(f'nt{h}n{i}', 'item_notes', tag, key) for i in range(1, count + 1)}
    if all(shards.values()):
        return {'notes': shards, 'sections': True, 'writer': None, 'round1': None, 'verify1': None, 'round2': None, 'verify2': None,
                'names': named, 'again': True}
    out = plan_notes(key, tag, names, count, dry_run, sections=True)
    out['sections'] = True
    return out


def sections_run(key: str, tag: str) -> bool:
    """2.5.0: whether KEY's run TAG was planned with render-plan --sections (the params of its shard 1 say so; no shard, no)."""
    session = latest_notes_session(key, tag, 1)
    if not session:
        return False
    return bool((packets.params_for(session) or {}).get('sections'))


def recorded_shards(key: str, tag: str) -> int:
    """2026-10-27 (rr-lane8, Lufkin ISD): the number of item_notes shards on record for KEY in run TAG. The section writers' own
    searches add items to the pack, so counting the pack after they ran can ask for a shard no reader was given."""
    db = eg.connect()
    try:
        row = db.execute("SELECT MAX(chunk) FROM sessions WHERE phase = 'item_notes' AND subject = ? AND run_tag = ?", (key, tag.strip())).fetchone()
    finally:
        db.close()
    return int(row[0] or 0)


def shard_sessions(key: str, tag: str, count: int):
    """2.5.0: the latest item_notes session of each shard 1..COUNT of KEY in run TAG, or None for a shard with none."""
    return [latest_notes_session(key, tag, index) for index in range(1, count + 1)]


def latest_notes_session(key: str, tag: str, index: int):
    """2.4.0: the latest item_notes session of shard INDEX of KEY in run TAG (a retry is a later session), or None."""
    db = eg.connect()
    try:
        row = db.execute("SELECT session FROM sessions WHERE phase = 'item_notes' AND subject = ? AND run_tag = ? AND chunk = ? "
                         "ORDER BY started_at_ms DESC LIMIT 1", (key, tag.strip(), index)).fetchone()
    finally:
        db.close()
    return row[0] if row else None


def render_notes_retry(key: str, tag: str, retry, dry_run: bool = False) -> dict:
    """2.4.0 (render-next --step notes --retry i,j): re-renders the named shards of a large pack under new NAMEs (suffix t). Each shard
    is a new session; the writer step reads the latest one of each shard."""
    pack = key_pack(key)
    sections = sections_run(key, tag)   # 2.5.0: a sections run has its one shard too
    count = shard_count(pack) or (1 if sections else 0)
    if not count:
        raise SystemExit(f'no notes for {key}: its pack holds {len(pack)} items, {NOTES_ITEMS} or fewer (manual 2.4.0)')
    if not retry:
        raise SystemExit('the notes are rendered by render-plan; a shard whose notes failed is re-rendered with --retry i,j (manual 2.4.0)')
    try:
        indices = [int(part) for part in retry]
    except ValueError:
        raise SystemExit('--retry takes shard numbers, e.g. --retry 2,3 (manual 2.4.0)')
    if any(not 1 <= index <= count for index in indices):
        raise SystemExit(f'--retry: this pack has shards 1 to {count} (manual 2.4.0)')
    h = name_hash(tag, key)
    return {'notes': {str(index): render('item_notes', f'nt{h}n{index}t', key, dry_run=dry_run, search_budget=0, tag=tag, chunk=(index, count),
                                         shard=shard_numbers(pack, index), packet=True, sections=sections) for index in sorted(set(indices))}}


def latest_section(key: str, tag: str, section: str):
    """2.5.0: (NAME, session) of the latest section_draft session of SECTION for KEY in run TAG (a retry is a later session), or None."""
    db = eg.connect()
    try:
        row = db.execute("SELECT who, session FROM sessions WHERE phase = 'section_draft' AND subject = ? AND run_tag = ? AND section = ? "
                         "ORDER BY started_at_ms DESC LIMIT 1", (key, tag.strip(), section)).fetchone()
    finally:
        db.close()
    return (row[0], row[1]) if row else None


def section_sessions(key: str, tag: str, section: str) -> list:
    """2.21.0: every (NAME, session) of SECTION's section_draft sessions for KEY in run TAG, newest first (fixers, retries, the writer)."""
    db = eg.connect()
    try:
        rows = db.execute("SELECT who, session FROM sessions WHERE phase = 'section_draft' AND subject = ? AND run_tag = ? AND section = ? "
                          "ORDER BY started_at_ms DESC", (key, tag.strip(), section)).fetchall()
    finally:
        db.close()
    return [(who, session) for who, session in rows]


def notes_sessions(key: str, tag: str) -> tuple:
    """(the passing notes sessions of every shard, the shards still missing) of a sections run."""
    pack = key_pack(key)
    count = recorded_shards(key, tag) or section_shards(pack)
    sessions, missing = [], []
    for index in range(1, count + 1):
        session = latest_notes_session(key, tag, index)
        try:
            problems = packets.note_problems(session) if session else ['no notes session for this shard']
        except SystemExit as refusal:
            problems = [str(refusal.code)]
        (missing.append(index) if problems else sessions.append(session))
    return sessions, missing


def render_fix(key: str, tag: str, section: str, retry: bool = False) -> dict:
    """2.21.0 (begin --step fix1): the section fixer of SECTION after the round-1 checks: a section_draft session that starts from a
    copy of the section's partial, with its section's round-1 findings and every item the partial cites or a finding names, whole. It
    applies the findings and checks every line of its section against its items (the verify's line check, for one section), editing
    the copy in place; verify then reads only what crosses sections. Run for every section, a finding or not (the line check is the
    verify's). Asked again, the fixer already started (a retry starts a new one)."""
    if section not in SECTION_LETTERS:
        raise SystemExit(f'fix1 --part names a section: {", ".join(SECTION_ORDER)}')
    names = names_for(key, tag)
    writer = names['writer']
    units = eg.units_of(key, writer, tag, 1).get(section, [])
    if not units or any(who is None for _label, who, _chunk in units):
        return {'missing': [f'the round-1 check of {section}']}
    h = name_hash(tag, key)
    name = f'rs{h}{SECTION_LETTERS[section]}f' + ('2' if retry else '')
    prior = [(who, session) for who, session in section_sessions(key, tag, section)]
    mine = next(((who, session) for who, session in prior if who == name), None)
    if mine:
        return {'line': bootstrap_line(mine[0], 'section_draft', mine[1])}
    base = next(((who, session) for who, session in prior if not who.endswith(('f', 'f2'))), None)
    if base is None:
        return {'missing': [f'the {section} partial']}
    sessions, missing = notes_sessions(key, tag)
    if missing:
        return {'missing': [f'notes shard {n}' for n in missing]}
    copy = f'{JSFG}{name}_answer.txt'
    Path(copy).write_text(Path(f'{JSFG}{base[0]}_answer.txt').read_text(), encoding='utf-8')
    findings = [(label, eg.findings_path(who, section, 1, chunk)) for label, who, chunk in units]
    return {'line': render('section_draft', name, key, search_budget=0, tag=tag, section=section, packet=True, notes=sessions,
                           draft=copy, fix={'findings': findings})}


def render_sections(key: str, tag: str, retry=(), dry_run: bool = False) -> dict:
    """2.5.0 (render-next --step sections): the three section writers of a sections run (audit, impact, qol), once every shard's notes
    pass notes-check; else {sections: None, missing: [shard numbers]}. Asked again, the sections already started are returned, not new
    ones (existing lines). --retry SECTIONS renders those sections again under a new NAME (suffix t). Each writer's packet holds only its
    section's items; its search budget is a third of the employer's (SECTION_BUDGET), 0 in a dry run."""
    if not sections_run(key, tag):
        raise SystemExit(f'--step sections is for a run planned with render-plan --sections (manual 2.5.0): {key} has no sections plan in {tag}')
    retry = [part for part in retry if part]
    if any(part not in SECTION_LETTERS for part in retry):
        raise SystemExit(f'--retry names sections: {", ".join(SECTION_ORDER)} (manual 2.5.0)')
    pack = key_pack(key)
    count = recorded_shards(key, tag) or section_shards(pack)   # the shards on record (a search may have added items since the plan)
    sessions, missing = [], []
    for index in range(1, count + 1):
        session = latest_notes_session(key, tag, index)
        try:
            problems = packets.note_problems(session) if session else ['no notes session for this shard']
        except SystemExit as refusal:
            problems = [str(refusal.code)]
        if problems:
            missing.append(index)
        else:
            sessions.append(session)
    if missing:
        return {'sections': None, 'missing': missing}
    h = name_hash(tag, key)
    existing = {section: latest_section(key, tag, section) for section in SECTION_ORDER}
    lines = {section: bootstrap_line(existing[section][0], 'section_draft', existing[section][1])
             for section in SECTION_ORDER if existing[section] and section not in retry}
    if not retry and len(lines) == len(SECTION_ORDER):   # asked again: the sessions it started
        return {'sections': lines, 'again': True}
    for section in SECTION_ORDER:
        if section in lines:
            continue
        name = f'rs{h}{SECTION_LETTERS[section]}' + ('t' if existing[section] else '')   # a retry is a new NAME
        lines[section] = render('section_draft', name, key, dry_run=dry_run, search_budget=0 if dry_run else SECTION_BUDGET, tag=tag,
                                section=section, packet=True, notes=sessions)
    return {'sections': lines, 'retried': sorted(retry)}


def merge_section_drafts(key: str, tag: str, names: dict) -> dict:
    """2.5.0 (round 1 of a sections run): merges the three section writers' partial answers into the writer's draft
    (/tmp/jsfg-hand-answers/NAME_answer.txt, NAME the writer's). Refused as {missing: [sections]} while a partial is missing or fails
    its section dry check (the content checks, packets.section_problems with gates=False). Records nothing: the merge is code's act, and
    the verify phase writes the receipts of the draft it checks. Returns {merged: the draft's path, the problem count of the whole-answer
    dry check (packets.whole_problems) and what the merge built}."""
    missing, parts = [], {}
    for section in SECTION_ORDER:
        # 2.21.0: the newest partial of the section that passes its dry check (a section fixer's, else the writer's it started from)
        for who, session in section_sessions(key, tag, section):
            path = f'{JSFG}{who}_answer.txt'
            if not Path(path).exists():
                continue
            problems, _dropped = packets.section_problems(key, path, session, who, section, gates=False)
            if not problems:
                parts[section] = (who, session, Path(path).read_text())
                break
        if section not in parts:
            missing.append(section)
    if missing:
        return {'missing': missing}
    pack = key_pack(key)
    notes = packets.load_notes(shard_sessions(key, tag, recorded_shards(key, tag) or section_shards(pack)))
    text, info = packets.merge_sections(key, parts, notes, pack)
    draft = f'{JSFG}{names["writer"]}_answer.txt'
    Path(draft).parent.mkdir(parents=True, exist_ok=True)
    Path(draft).write_text(text, encoding='utf-8')
    info.update({'draft': draft, 'whole_problems': len(packets.whole_problems(key, text))})
    return {'merged': info}


def render_writer(key: str, tag: str, dry_run: bool = False) -> dict:
    """2.4.0 (render-next --step writer): the writer's full re-record of a large pack, shown its shards' notes. Refused (as missing) while a
    shard has no notes session, or its notes file fails notes-check (the packets' note_problems); a shard that is missing is named."""
    pack = key_pack(key)
    if sections_run(key, tag):
        raise SystemExit(f'the writer of {key} is not rendered in a sections run: render-next --step sections renders the section writers (manual 2.5.0)')
    count = shard_count(pack)
    if not count:
        raise SystemExit(f'the writer of {key} is rendered by render-plan: its pack holds {len(pack)} items, {NOTES_ITEMS} or fewer (manual 2.4.0)')
    sessions, missing = [], []
    for index in range(1, count + 1):
        session = latest_notes_session(key, tag, index)
        try:
            problems = packets.note_problems(session) if session else ['no notes session for this shard']
        except SystemExit as refusal:
            problems = [str(refusal.code)]
        if problems:
            missing.append(index)
        else:
            sessions.append(session)
    if missing:
        return {'writer': None, 'missing': missing}
    names = names_for(key, tag)
    again = existing_line(names['writer'], 'full_rerecord', tag, key)   # 2026-10-27: asked again, the session it started
    if again:
        return {'writer': again, 'again': True}
    return {'writer': render('full_rerecord', names['writer'], key, dry_run=dry_run, tag=tag, packet=True, notes=sessions)}


def notes_check(session: str) -> tuple:
    """2.4.0 (manual notes-check --session S): (passed, text). The text is `notes ok: N items`, or every problem, one per line."""
    problems = packets.note_problems(session)
    if problems:
        return False, f'notes NOT ok: {len(problems)} problem(s); fix each line it names and run notes-check again\n' + '\n'.join(
            f'- {problem}' for problem in problems)
    return True, f'notes ok: {len(packets.params_for(session)["shard"])} items'


def checks_to_render(key: str, draft: str, labels) -> list:
    """2.0.0: the section checks to render for LABELS (section names, or considered_cI chunk names) of DRAFT, as
    [(label, section, chunk or None, chunk count)]. A considered check of a LARGE draft is one entry per chunk; a chunk name renders one chunk."""
    total = None
    out = []
    if any(label == 'considered' or CHUNK_LABEL.fullmatch(label) for label in labels) and not Path(draft).exists():
        raise SystemExit(f'the draft {draft} is not on disk: its section checks need it (manual 2.0.0)')
    for label in labels:
        match = CHUNK_LABEL.fullmatch(label)
        if match or label == 'considered':
            if total is None:
                total = chunk_count(len(considered_flags(key, draft)))
        if match:
            index = int(match.group(1))
            if not total or not 1 <= index <= total:
                raise SystemExit(f'{label}: the draft has {total or "no"} chunk checks of the considered section (manual 2.0.0)')
            out.append((label, 'considered', index, total))
        elif label == 'considered' and total:
            out += [(f'considered_c{index}', 'considered', index, total) for index in range(1, total + 1)]
        else:
            out.append((label, label, None, total or 0))
    return out


def existing_line(who: str, phase: str, tag: str, key: str, review_round=None):
    """2026-10-27 (idempotent renders): the bootstrap line of NAME's latest PHASE session for KEY in run TAG (ROUND too when given), or
    None. A render step asked again (its agent's reply was lost: lane 4's round-1 render agent answered before it read the output) gets
    the sessions it already started, the same lines, and no new session."""
    db = eg.connect()
    try:
        sql = 'SELECT session FROM sessions WHERE who = ? AND phase = ? AND run_tag = ? AND subject = ?'
        args = [who, phase, tag.strip(), key]
        if review_round is not None:
            sql += ' AND review_round = ?'
            args.append(review_round)
        row = db.execute(sql + ' ORDER BY started_at_ms DESC LIMIT 1', args).fetchone()
    finally:
        db.close()
    return bootstrap_line(who, phase, row[0]) if row else None


def rendered_round(key: str, writer: str, tag: str, review_round: int) -> dict:
    """2026-10-27: {label: bootstrap line} of a round's section checks already rendered (each unit's latest session)."""
    lines = {}
    for unit_list in eg.units_of(key, writer, tag, review_round).values():
        for label, who, _chunk in unit_list:
            if who:
                line = existing_line(who, 'section_check', tag, key, review_round)
                if line:
                    lines[label] = line
    return lines


def render_next(key: str, tag: str, step: str, retry=(), packet: bool = False, dry_run: bool = False, fresh: bool = False,
                cont: bool = False) -> dict:
    """1.9.0 (render-next): the sessions of one step of the run, once their inputs exist. round1: the five round-1 section checks of the
    writer's draft (--retry SECTIONS: only those, under a new NAME). verify1: the round-1 verify (dry), once the round-1 checks are on
    record (else `missing`). round2: the round-2 checks of the verifier's round-1 copy, minus each section round 2 skips (section_changes);
    the skips are logged. verify2: the final verify (records the draft), once the round-2 checks are on record (else `missing`).
    2.0.0: a LARGE draft's considered check is rendered as one check per chunk (keys considered_cI); --retry takes a section or a chunk."""
    key = check_key(key)
    if step not in STEPS:
        raise SystemExit(f'--step must be one of {", ".join(STEPS)} (manual 1.9.0)')
    if not tag or not tag.strip():
        raise SystemExit('render-next needs --tag RUN (the run tag, rerecord_batch.js RUN)')
    if step == SECTIONS_STEP:   # 2.5.0: the three section writers of a sections run (render-plan --sections)
        return render_sections(key, tag, list(retry), dry_run)
    if step == NOTES_STEP:   # 2.4.0: the shards of a large pack, re-rendered (--retry)
        return render_notes_retry(key, tag, list(retry), dry_run)
    if step == WRITER_STEP:   # 2.4.0: the writer of a large pack, once every shard's notes pass
        return render_writer(key, tag, dry_run)
    retry = tuple(retry)
    if any(section not in SECTIONS and not CHUNK_LABEL.fullmatch(section) for section in retry):
        raise SystemExit(f'--retry names sections: {", ".join(SECTIONS)}, or a chunk of considered (considered_cI) (manual 2.0.0)')
    names = names_for(key, tag)
    writer, verifier = names['writer'], names['verifier']
    draft, copy = f'{JSFG}{writer}_answer.txt', f'{JSFG}{verifier}_answer.txt'
    suffix = 't' if retry else ''

    def checks(review_round: int, source: str, labels) -> dict:
        rendered = {}
        for label, section, index, total in checks_to_render(key, source, labels):
            name_index = f'{SECTIONS.index(section)}{index}' if index else SECTIONS.index(section)   # a chunk: n4I (4 = considered)
            checker = names['checker'](review_round, name_index, suffix)
            rendered[label] = render('section_check', checker, key, writer=writer, section=section, review_round=review_round, draft=source,
                                     tag=tag, chunk=(index, total) if index else None, packet=packet)
        return rendered

    if step == 'round1':
        if not retry and eg.rendered_checks(key, writer, tag, 1):   # 2026-10-27: asked again, the sessions it started (no new one)
            return {'round1': rendered_round(key, writer, tag, 1), 'again': True}
        merged = None
        if not retry and sections_run(key, tag):   # 2.5.0: a sections run's draft is the three partials, merged here
            merged = merge_section_drafts(key, tag, names)
            if 'missing' in merged:
                return {'round1': None, 'missing': merged['missing']}
        out = {'round1': checks(1, draft, retry or SECTIONS)}
        if merged:
            out['merge'] = merged['merged']
        return out
    # fresh (2026-10-27, begin --retry of a verify): a new session even when one is on record: an agent that begins the old one is
    # told its packet was "printed already" and never sees it (Global Energy Alliance, Fort Defiance)
    if step == 'verify1':
        again = None if fresh else existing_line(verifier, 'verify', tag, key, 1)
        if again:
            return {'verify1': again, 'again': True}
        missing = eg.section_missing(key, writer, tag, 1)
        if missing:
            return {'verify1': None, 'missing': missing}
        if sections_run(key, tag) and any(who.endswith(('f', 'f2')) for section in SECTION_ORDER for who, _s in section_sessions(key, tag, section)):
            merged = merge_section_drafts(key, tag, names)   # 2.21.0: the fixers' partials, merged again before the verify reads the draft
            if 'missing' in merged:
                return {'verify1': None, 'missing': merged['missing']}
        if cont and not Path(copy).exists():
            raise SystemExit(f'--cont needs the first session\'s copy {copy}')
        return {'verify1': render('verify', verifier, key, dry_run=True, writer=writer, review_round=1, tag=tag, packet=packet, cont=cont)}
    if step == 'round2':
        if not Path(copy).exists():
            raise SystemExit(f'round 2 needs the round-1 copy {copy}: render verify1 first')
        if not retry and eg.rendered_checks(key, writer, tag, 2):   # 2026-10-27: asked again, the sessions it started (no new one)
            return {'round2': rendered_round(key, writer, tag, 2), 'skipped': sorted(eg.skipped_sections(key, writer, tag)), 'again': True}
        skips = {}
        # 2026-10-27 (rr-lane84, NSW Health): a retry when no round-2 render ever ran (its first checkers were blocked before `begin`)
        # decides and records the skips too, or the final verify waits for a considered check round 2 never runs
        if not retry or not eg.skipped_sections(key, writer, tag):
            none = {section: eg.round1_says_none(key, writer, tag, section) for section in SECTIONS}
            decided = section_changes.round2_skips(Path(draft).read_text(), Path(copy).read_text(), none)
            skips = {section: 'round 1 found nothing in it and the round-1 verify changed no line in it' for section in SECTIONS
                     if decided[section]}
            # 2026-10-27 (the owner's goal, aggressive on cost): round 2 never checks the considered section: in today's lanes its
            # 441 round-2 checks of all sections found 369 problems, none of them in considered (round 1 found 77 there)
            skips.setdefault('considered', 'round 2 never checks considered (0 of the round-2 findings in 441 checks, 2026-10-27)')
            if skips:
                eg.record_skips(key, writer, tag, verifier, skips)
        skips = skips or eg.skipped_sections(key, writer, tag)
        labels = [section for section in retry if section not in skips] if retry else [section for section in SECTIONS if section not in skips]
        return {'round2': checks(2, copy, labels), 'skipped': sorted(skips)}
    again = None if fresh else existing_line(verifier, 'verify', tag, key, 2)
    if again:
        return {'verify2': again, 'again': True}
    missing = eg.section_missing(key, writer, tag, 2)
    if missing:
        return {'verify2': None, 'missing': missing}
    return {'verify2': render('verify', verifier, key, writer=writer, review_round=2, final=True, tag=tag, packet=packet, cont=cont)}


# 2026-10-27 (the owner's goal, "simplify tool calls"): `begin` lets an agent start its own session, so the workflow needs no render
# agent after the plan (they were 6 or 7 sequential agents an employer, each running one command). It wraps render-next, which is
# idempotent (a step asked again returns the sessions it started), under a per-key lock (five checkers begin at once), takes the
# agent's own part, and prints page 1 of that session's instructions. A considered check is never chunked in a begin run (the
# workflow cannot know a chunk count; with pages and print-once one checker reads every serious item).
BEGIN_STEPS = {'notes': NOTES_STEP, 'section': SECTIONS_STEP, 'check1': 'round1', 'fix1': 'fix1', 'verify1': 'verify1', 'check2': 'round2',
               'verify2': 'verify2'}


def begin(run: str, key: str, step: str, part: str = '', retry: bool = False, cont: bool = False) -> str:
    import fcntl
    key = check_key(key)
    if step not in BEGIN_STEPS:
        raise SystemExit(f'begin --step must be one of {", ".join(BEGIN_STEPS)}')
    Path(JSFG).mkdir(parents=True, exist_ok=True)
    lock = open(f'{JSFG}.begin-{name_hash(run, key)}.lock', 'w')
    fcntl.flock(lock, fcntl.LOCK_EX)
    # 2026-10-30: THIS THREAD's chunk-items override only (_chunk_items) -- a concurrent begin() for a different key, on
    # another daemon thread, keeps its own default (or its own override) throughout
    had_override = hasattr(_chunk_items_local, 'value')
    saved = getattr(_chunk_items_local, 'value', None)
    _chunk_items_local.value = 10 ** 9
    try:
        if step == 'fix1':   # 2.21.0: a section fixer after the round-1 checks
            try:
                got = render_fix(key, run, part, retry)
            except SystemExit as refusal:
                return f'REFUSED: {refusal}'
            if got.get('skipped'):
                return f'SKIPPED: no fix of {part}: {got["skipped"]}'
            if got.get('missing'):
                return f'NOT READY: still missing {", ".join(got["missing"])}'
            line = got['line']
            out = {}
        elif step == 'notes':
            if retry:
                line = render_notes_retry(key, run, [part])['notes'].get(str(part))
            else:
                line = existing_line(f'nt{name_hash(run, key)}n{part}', 'item_notes', run, key)
            out = {}
        else:
            try:
                if cont and step not in ('verify1', 'verify2'):
                    return 'REFUSED: --cont continues a verify (verify1 or verify2)'
                out = render_next(key, run, BEGIN_STEPS[step], [part] if retry and part else (), packet=True,
                                  fresh=(retry or cont) and step in ('verify1', 'verify2'), cont=cont)
            except SystemExit as refusal:
                return f'REFUSED: {refusal}'
            if out.get('refused'):
                return f'REFUSED: {out["refused"]}'
            if out.get('missing'):
                return f'NOT READY: still missing {", ".join(str(x) for x in out["missing"])}'
            if step in ('check2',) and part in (out.get('skipped') or []):
                return f'SKIPPED: the round 2 check of {part} is skipped (round 1 found nothing in it, or it is never run in round 2)'
            got = out.get(BEGIN_STEPS[step])
            line = got.get(part) if isinstance(got, dict) else got
    finally:
        if had_override:
            _chunk_items_local.value = saved
        else:
            del _chunk_items_local.value
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    if not line:
        return f'NOT READY: no {step} session {part} for {key} in run {run}'
    session = line.split()[1]
    return line + '\n\n' + show_page(session)


def show_text(session: str) -> str:
    """The full manual text a session was rendered with, seal included. Each call is logged (prompt_shows); a session with no text
    on record (not a manual render) is refused."""
    db = eg.connect()
    try:
        row = eg.prompt_text(db, session)
    finally:
        db.close()
    if row is None:
        raise SystemExit(f'{session}: no manual prompt on record (manual.py render starts a session)')
    if packets.params_for(session) is not None:   # 2.1.0-prep: a --packet session's show prints its packet (logged with its hash)
        return packets.show(session)
    eg.log_show(session)
    return row[1]


def seal_command(session: str, seal: str) -> str:
    """Verifies the seal of a manual session (the same check a gated command makes); the verified seal is kept with the session."""
    eg.set_request_seal(seal)
    if not eg.verify_seal(session, seal):
        raise SystemExit(f'{session}: the seal is wrong for this session (the seal line of its prompt)')
    db = eg.connect()
    try:
        with db:
            db.execute('UPDATE sessions SET sealed = 1 WHERE session = ?', (session,))
    finally:
        db.close()
    return f'{session}: sealed'


def show_page(session: str, page: int | None = None) -> str:
    """2026-10-27 (rv-batch7: twelve reviewers, started as the hook-enforced scoring-reviewer, could not read the end of a long show
    output, where the seal line is, and released nothing): a manual text longer than one page of files.PAGE_SIZE characters is printed a
    page at a time, `page N of M` first, page 1 when no --page is given, with the command for the next page. A packet session's show (a
    short pointer to its paged packet) and a text of one page print whole, as before."""
    import files
    text = show_text(session)
    parts = files.pages(text)
    if len(parts) == 1 and page in (None, 1):
        return text
    page = page or 1
    if not 1 <= page <= len(parts):
        raise SystemExit(f'manual.py show: page {page} is out of range (the text has {len(parts)} pages)')
    more = (f'\n(page {page} of {len(parts)}: the next is `python3 python/daemon.py call {session} -- python3 python/manual.py show --session {session} --page {page + 1}`; '
            f'read every page: the seal line is on the last)\n') if page < len(parts) else '\n'
    return f'page {page} of {len(parts)}\n' + parts[page - 1] + more
    """Verifies the seal of a manual session (the same check a gated command makes); the verified seal is kept with the session."""
    eg.set_request_seal(seal)
    if not eg.verify_seal(session, seal):
        raise SystemExit(f'{session}: the seal is wrong for this session (the seal line of its prompt)')
    db = eg.connect()
    try:
        with db:
            db.execute('UPDATE sessions SET sealed = 1 WHERE session = ?', (session,))
    finally:
        db.close()
    return f'{session}: sealed'


def generated(name: str) -> str:
    """The text of a generated template: the header line, then the phase (its placeholders kept for the older prompt path)."""
    head = GENERATED.format(version=eg.manual_version())
    return f'{head}\n\n{phase_text(TEMPLATES[name])}'


def chief_text() -> str:
    notes = (MANUAL / 'coordinator_notes.md').read_text()
    shared = shared_text()   # 1.9.0: the whole shared text, its block markers removed
    return (GENERATED.format(version=eg.manual_version()) + '\n\n' + notes.rstrip() + '\n\n## The shared rules every worker follows (agent/manual/shared.md)\n\n'
            + shared.rstrip() + '\n')


def build_docs() -> list[str]:
    written = []
    PROMPTS.mkdir(parents=True, exist_ok=True)
    for name in TEMPLATES:
        target = PROMPTS / f'{name}.md'
        target.write_text(generated(name))
        written.append(str(target))
    CHIEF_RULES.write_text(chief_text())
    written.append(str(CHIEF_RULES))
    return written


def status() -> str:
    lines = [f'manual version {eg.manual_version()}']
    for name, phase in TEMPLATES.items():
        target = PROMPTS / f'{name}.md'
        current = target.exists() and target.read_text() == generated(name)
        lines.append(f'agent/prompts/{name}.md ({phase}): {"current" if current else "NOT current: run build-docs"}')
    chief = CHIEF_RULES.exists() and CHIEF_RULES.read_text() == chief_text()
    lines.append(f'chief_run_rules.md: {"current" if chief else "NOT current: run build-docs"}')
    return '\n'.join(lines)


def listing() -> str:
    rows = []
    for phase in phases():
        role, actions = eg.PHASE_ACTIONS[phase]
        rows.append(f'{phase}: role {role}, gated commands {", ".join(actions) or "none"}, sha256 {eg.manual_sha(phase)[:16]}')
    return '\n'.join(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list')
    r = sub.add_parser('render', help='start the session for a phase and print its prompt')
    r.add_argument('phase')
    r.add_argument('--who', required=True, help='the reader name (e.g. hk-9, RL12)')
    r.add_argument('--key', default='', help='the employer key (worker and review phases) or the vibe sheet tag (vibe_read)')
    r.add_argument('--dry-run', action='store_true', help='a dry-run session: no paid search, add only with --dry-run')
    r.add_argument('--search-budget', type=int, default=None)
    r.add_argument('--tag', default=None, help='the run tag of the session (run_report.py --session-tag selects it)')
    r.add_argument('--writer', default='', help="the draft's writer NAME (the verify phase: whose draft this session checks)")
    r.add_argument('--section', default='', help='1.7.0: the section a section_check checks (audit, impact, qol, counts or considered)')
    r.add_argument('--round', dest='review_round', type=int, default=None, help='1.7.0: the review round (1 or 2) of a section_check or verify')
    r.add_argument('--draft', default='', help='1.7.0: the draft a section_check checks (a file in /tmp/jsfg-hand-answers/)')
    r.add_argument('--final', action='store_true', help='1.7.0: the verify round that records the draft (round 2 only, no --dry-run)')
    r.add_argument('--chunk', default='', help='2.0.0: a considered check of a LARGE draft, chunk i of N as i/N (e.g. 2/5)')
    r.add_argument('--packet', action='store_true', help='2.1.0-prep: show prints the work packet (items, checks, skeleton) instead of the plain manual')
    rp = sub.add_parser('render-plan', help='1.9.0: start the writer session of a key run (full_rerecord) and print the plan as JSON')
    rp.add_argument('--key', required=True)
    rp.add_argument('--tag', required=True, help='the run tag (rerecord_batch.js RUN)')
    rp.add_argument('--dry-run', action='store_true', help='a dry-run writer session (no paid search; the same as render --dry-run)')
    rp.add_argument('--packet', action='store_true', help='2.1.0-prep: the writer session is shown its work packet')
    rp.add_argument('--sections', action='store_true', help='2.5.0: the pack is read in shards, then three section writers write the answer '
                    '(render-next --step sections); no writer is rendered')
    rn = sub.add_parser('render-next', help='1.9.0: start the sessions of one step of a key run and print them as JSON')
    rn.add_argument('--key', required=True)
    rn.add_argument('--tag', required=True)
    rn.add_argument('--step', required=True, choices=STEPS)
    rn.add_argument('--retry', default='', help='comma-separated sections whose check is re-rendered under a new NAME (round1 or round2)')
    rn.add_argument('--packet', action='store_true', help='2.1.0-prep: the sessions started are shown their work packets')
    rn.add_argument('--dry-run', action='store_true', help='2.4.0: the writer (--step writer) is a dry run (its add is --dry-run only)')
    # 2.5.0: --step sections renders the three section writers; --step round1 of a sections run merges their partials into the draft
    bg = sub.add_parser('begin', help='2026-10-27: an agent starts its own session of one step (render-next under a lock) and is shown page 1')
    bg.add_argument('--run', required=True)
    bg.add_argument('--key', required=True)
    bg.add_argument('--step', required=True, choices=sorted(BEGIN_STEPS))
    bg.add_argument('--part', default='', help='the shard number (notes), the section (section, check1, check2); none for a verify')
    bg.add_argument('--retry', action='store_true', help='start this part again under a new NAME (its last agent failed)')
    bg.add_argument('--cont', action='store_true', help='2.22.0: continue a verify that handed off after its first dry check (same NAME, fresh session)')
    nc = sub.add_parser('notes-check', help='2.4.0: check an item_notes session\'s notes file (one line per item of its shard)')
    nc.add_argument('--session', required=True)
    w = sub.add_parser('show', help="print a manual session's full text (its seal included); each call is logged")
    w.add_argument('--session', required=True)
    w.add_argument('--page', type=int, default=None, help='2026-10-27: one page of a long manual text (pages of files.PAGE_SIZE characters)')
    s = sub.add_parser('seal', help='verify the seal of a manual session (the first gated command also takes --seal)')
    s.add_argument('--session', required=True)
    s.add_argument('--seal', required=True)
    sub.add_parser('build-docs', help='regenerate agent/prompts/*.md and the chief rules file from the manual')
    sub.add_parser('status')
    args = parser.parse_args(argv)
    if args.command == 'list':
        print(listing())
    elif args.command == 'render':
        print(render(args.phase, args.who, args.key, args.dry_run, args.search_budget, tag=args.tag, writer=args.writer,
                     section=args.section, review_round=args.review_round, draft=args.draft, final=args.final,
                     chunk=parse_chunk(args.chunk), packet=args.packet))
    elif args.command == 'render-plan':
        print(json.dumps(plan(args.key, args.tag, args.dry_run, packet=args.packet, sections=args.sections), ensure_ascii=False))
    elif args.command == 'render-next':
        retry = [part for part in args.retry.split(',') if part.strip()]
        try:
            result = render_next(args.key, args.tag, args.step, retry, packet=args.packet, dry_run=args.dry_run)
        except SystemExit as refusal:   # a refusal is the step's answer: the coordinator's workflow reads it, the run goes on
            result = {'refused': str(refusal)}
        print(json.dumps(result, ensure_ascii=False))
    elif args.command == 'show':
        sys.stdout.write(show_page(args.session, args.page))
    elif args.command == 'begin':
        sys.stdout.write(begin(args.run, args.key, args.step, args.part, args.retry, args.cont).rstrip() + '\n')
    elif args.command == 'notes-check':
        passed, text = notes_check(args.session)
        print(text)
        return 0 if passed else 1
    elif args.command == 'seal':
        print(seal_command(args.session, args.seal))
    elif args.command == 'build-docs':
        print('\n'.join(f'wrote {path}' for path in build_docs()))
    elif args.command == 'status':
        print(status())
    return 0


if __name__ == '__main__':
    sys.exit(main())
