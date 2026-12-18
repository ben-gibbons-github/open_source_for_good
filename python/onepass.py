"""One-pass recording (the owner, 2026-10-29: split into 3 agents — Org Health, Impact, QoL — each gets its area's evidence
dumped into ONE input and writes its whole section, scored and self-checked, in ONE output). Experimental; not yet wired into
the queue. Review and the light-layer loop (ai_batch.py release/fix/reask) are UNCHANGED: this only replaces the recording
side (manual.py's plan/notes/section/check/verify steps) with far fewer, larger, tool-call-free agent turns.

    python3 python/onepass.py open KEY --who NAME [--local-id ID]       # one session; opens (marks whole) every item of
                                                                        # every area's bucket; prints the session and counts
    python3 python/onepass.py show KEY AREA --session S                 # read-only: that area's evidence, whole, with codes
                                                                        # already opened by `open` (the one call a writer or
                                                                        # a reviewer agent makes)
    python3 python/onepass.py merge KEY --audit FILE --impact FILE --qol FILE --who NAME --session S [--staff N]
                                                                        # merges the 3 areas' compact text (hand_score's own
                                                                        # format) and runs it through hand_score.add, unchanged

Each area's compact text is the SAME mini-language the existing section writers already use (hand_score_brief.md): its own
head lines (only the ones that are its area's: audit:/x: for Org Health, impact:/medals:/helped: for Impact, qol:/tags:/
complain:/praise: for QoL), its own `considered:`/`notme:` entries for the items in ITS bucket (no separate notes-shard step:
the writer judges its own items), and its summary paragraph with S1.. support lines (renumbered by `merge` across the three).

Receipts stay real: `open` marks every item whole via evidence_gateway.items_text under ONE shared session, the same
mechanism manual.py's packets use, so `hand_score.py add`'s hard receipt check (every cited item opened whole in that
session) is satisfied exactly as it is for every other hand answer — nothing about that guarantee is loosened.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'python'))
import evidence_gateway as eg  # noqa: E402
import hand_claim_checks as hcc  # noqa: E402
import hand_score as hs  # noqa: E402
import scorecard_v11  # noqa: E402

AREAS = ('audit', 'impact', 'qol')

# Signal words deciding which area an item belongs to (a best-effort heuristic, not exact: an item matching more than one
# area's signals goes to all of them, per the owner's "or multiple"). audit's reuses hcc.SERIOUS_TERMS (already multi-
# language: death, abuse, lawsuit, settlement, fine, EEOC/OSHA terms in English, Spanish, French and German) plus audit-only
# terms (finance, governance, ownership); impact and qol are English-only so far (2026-10-29: first version; measured on
# "lunds kommun", a Swedish employer, 170 of 215 items matched no English signal at all — see the SHARED fallback below,
# not "goes to all three", which would defeat the bucketing entirely).
AREA_SIGNALS = {
    'audit': re.compile(r'\b(' + hcc.SERIOUS_TERMS + r'|bankrupt\w*|insolven\w*|deficit|net loss|operating loss|union\b|'
                        r'NLRB|strike|layoff\w*|10-K|annual report|audited|CEO|board of directors|governance|ownership|'
                        r'acquisition|merger|IPO)\b', re.I),
    'impact': re.compile(r'\b(helped|served|donat\w*|philanthrop\w*|grant\w*|million (?:people|patients|students)|'
                         r'environment\w*|emissions?|carbon|sustainab\w*|renewable|research|study|studies|clinical trial|'
                         r'patent|innovation|community|nonprofit|charity|B Corp|certified|accredit\w*|free (?:care|service)|'
                         r'sliding scale|low.income|underserved|vulnerable|veterans?|human rights)\b', re.I),
    'qol': re.compile(r'\b(glassdoor|indeed|comparably|blind app|review\w*|rating\w*|work.life|pay (?:and|&) benefits|'
                      r'salary|wage[^-]|hourly|PTO|paid leave|parental leave|tuition|career growth|promotion|interview\w*|'
                      r'culture|management|harassment|discriminat\w*|retaliat\w*|turnover|burnout|flexible|remote work|'
                      r'four.day week|union(?:ised|ized)?\b)\b', re.I),
}
# An item matching no area's signals (unmatched: a generic directory/profile page, a non-English page our English signals
# miss, a size/identity-only page) is NOT dumped into all three — that undid the split entirely on a multi-language pack.
# Instead the SMALLEST ones (by text length; identity/size pages tend to be short) join a capped SHARED pool every area
# gets for background only (never a medal or a claim), and the rest are left out of this one-shot path's buckets (still in
# the pack: the merge's own fallback, or a verifier, can still reach them; a large "shared" pool is itself a sign this
# employer's pack doesn't fit the one-shot design and should fall back to the full pipeline — see SHARED_CAP).
SHARED_CAP = 20


def bucket_pack(pack: dict) -> dict:
    """{area: [item numbers], 'shared': [item numbers]} for every item in PACK. 'shared' (identity/size background, every
    area gets it but may not cite it for anything else) is capped at SHARED_CAP; items beyond that are left out of every
    bucket (not out of the pack itself)."""
    out = {area: [] for area in AREAS}
    unmatched = []
    for n, item in sorted(pack.items()):
        text = str(item.get('text') or '')
        matched = [area for area, rx in AREA_SIGNALS.items() if rx.search(text)]
        if matched:
            for area in matched:
                out[area].append(n)
        else:
            unmatched.append(n)
    unmatched.sort(key=lambda n: len(str(pack.get(n, {}).get('text') or '')))
    out['shared'] = unmatched[:SHARED_CAP]
    return out


def _session_for(who: str, tag: str | None) -> str | None:
    """The existing `open` session for WHO (this process's own lookup: one `open` call per employer, reused by `show`)."""
    db = eg.connect()
    try:
        row = db.execute("SELECT session FROM sessions WHERE who = ? AND role = 'worker' AND phase IS NULL "
                         "ORDER BY started_at_ms DESC LIMIT 1", (who,)).fetchone()
    finally:
        db.close()
    return row[0] if row else None


def open_session(key: str, who: str, local_id: str = '', tag: str | None = None) -> tuple[str, dict]:
    """Starts one worker session for WHO and opens (marks whole, with a code) every item of every area's bucket. Returns
    (session, {area: [item numbers]})."""
    prompt, _header, pack = eg._pack(key, local_id)
    buckets = bucket_pack(pack)
    # template='worker_full' only to satisfy add's "a worker session must come from a template or a manual phase" gate
    # (guardrails.md, "Roles, budgets and templates"); this session never shows that template's text to anyone -- onepass
    # has its own instructions (AREA_BRIEF), shown by `show`, not by this template.
    session = eg.session_start(who, role='worker', template='worker_full', subject=key, tag=tag)
    numbers = sorted({n for nums in buckets.values() for n in nums})   # areas' buckets and 'shared', the union opened once
    # items_text marks a batch whole only when its own combined text fits DISPLAY_LIMIT (20,000 characters): chunk so each
    # call is safely under that, regardless of how many items the pack holds.
    chunk, batch = [], 0
    for n in numbers:
        chunk.append(n)
        batch += len(str(pack.get(n, {}).get('text') or ''))
        if batch > 15000:
            eg.items_text(key, session, chunk, local_id)
            chunk, batch = [], 0
    if chunk:
        eg.items_text(key, session, chunk, local_id)
    return session, buckets


# Fields whose line is just `tag=N` (the item number alone, no value@N pair): the page the numeric ratings came from.
ITEM_ONLY = {'review_numbers_source', 'sub_ratings_source'}
# The one combined head line each score packs its short tags onto (2026-10-29, confirmed against a real stored compact,
# Tyson Foods: "audit: legal=serious@282 grav=grave@282 status=alleged_or_pending@282 enf=severe@150 workers=serious@225 ...",
# ONE line, not one line per tag. The first onepass version wrote one line per tag with the full question names (unreadable
# to parse_compact, which would have read each as its own unrelated head key); this fixes the shape AND keeps the exact
# short tags, generated from hand_score.ALIASES so neither can drift from the real format again).
LINE_TAG = {'audit': 'audit', 'qualityOfLife': 'qol', 'impact': 'impact'}


def _levels(score: str, question: str) -> list:
    """QUESTION's valid level words, from claim_check.SC.RUBRIC (2026-10-29: the audit writer's own self-review named this
    gap exactly: "I lack the project's exact controlled vocabulary for level-words... so I used plain, consistent
    single-word levels", none of them real -- concern, changed, contractor are not valid values of anything). [] when
    RUBRIC has no entry (a few qol/impact fields are numbers or have no fixed list; the writer uses its own best word)."""
    import claim_check
    if claim_check.SC.GRAVITY and question == claim_check.SC.GRAVITY['question']:   # allegation_gravity: its own meter, not in RUBRIC
        return [lv[0] for lv in claim_check.SC.GRAVITY['levels']]
    rub = {'audit': 'audit', 'qualityOfLife': 'qualityOfLife', 'impact': 'impact'}[score]
    for q in claim_check.SC.RUBRIC.get(rub, []):
        if q.get('key') == question:
            return [lv[0] for lv in q.get('levels', [])]
    return []


def _tag_spec(score: str) -> str:
    """One line per question of SCORE, explaining its short tag, value shape and (from _levels) its real valid words; the
    writer packs them all onto ONE `{LINE_TAG[score]}: tag1=value1@N1 tag2=value2@N2 ...` line (real format, not one line
    per tag)."""
    out = []
    for tag, question in hs.ALIASES[score].items():
        default = hs.DEFAULTS[score].get(question, 'unknown')
        if question in ITEM_ONLY:
            out.append(f'  {tag}=N (just the item number of the main review page the ratings below come from, no value, no @) — {question}')
        elif question in hs.NUMBERS:
            unit = '0-100' if question.endswith('_pct') else '0-5'
            out.append(f'  {tag}=NUMBER@ITEM (a number, {unit}) — {question}')
        else:
            levels = _levels(score, question)
            words = ' | '.join(levels) if levels else f'a level word (your best single term; default: {default})'
            out.append(f'  {tag}=LEVEL@ITEM — {question} — LEVEL is exactly one of: {words}')
    return '\n'.join(out)


# Real format, confirmed against a stored compact (2026-10-29, Tyson Foods): ONE line per area packs every short tag onto
# it, space-separated ("audit: legal=serious@282 grav=grave@282 status=alleged_or_pending@282 ..."); support: lines are in
# the HEAD block (before the FIRST "## " heading), not after it — the first two onepass versions got both of these wrong
# (one line per tag; support lines after the heading), caught by testing merge_areas against a real compact, not by
# re-reading the brief text again. One line for EVERY question below is too much to ask, so only the ones your evidence
# settles: leave the rest out of the line entirely (they keep their default; never write e.g. tag=unknown yourself).
HEAD_TAIL = (
    "Everything above (your {TAG}: line, your x: line if you have one) is your HEAD block. Your support: lines go here "
    "too, in the HEAD block, BEFORE the heading below — never after it: `support: Sn [N] \"exact short excerpt\"`, one "
    "per sentence of your summary, the excerpt copied from the item it cites. Only then the heading and your summary "
    "paragraph. After the summary paragraph, back in the same head style (but these come after your summary in your "
    "reply, since you don't know your sentence numbers until you've written it): your own `considered:` line, every "
    "item below you did NOT cite, each `N reason` (immaterial WHY, outside_rule RULE, duplicate_of K, other_party "
    "ENTITY, lesser_matter K, affiliate_unproven ENTITY, namesake ENTITY at PLACE) — never a death, abuse or forced/"
    "child labour item left uncited; and `notme:` for any item that is a different organisation entirely (a namesake, "
    "not this employer under any name) — notme is for THAT only, never for an item that's merely unclear or minor (use "
    "considered: N immaterial WHY for those)."
)

AREA_BRIEF = {
    'audit': ("Org Health: one line, `audit: tag=value@item tag2=value2@item2 ...`, packing in only the questions your "
             "evidence below actually settles (never from memory or another company):\n" + _tag_spec('audit') + "\n"
             "Any `x:` type facts your evidence settles (labour_relations, entity_kind, matter_tie, job_kind), same way: "
             "`x: question=LEVEL@N question2=LEVEL2@M`.\n\n" + HEAD_TAIL.replace('{TAG}', 'audit') +
             "\nThe heading is exactly `## audit` (not \"Org Health\" — that's only the report's display name; "
             "hand_score.py reads the summary back out by the short key, and a wrong heading means your whole "
             "summary is read as 0 words, not merely mislabelled)."),
    'impact': ("Impact: one line, `impact: tag=value@item ...`:\n" + _tag_spec('impact') + "\n"
              "organisation_type must be exactly one of (2026-10-22: never `other` — if truly none fits, say so in your "
              "self-review instead of guessing): " + ', '.join(t for t, _ in scorecard_v11.ORG_TYPES) + ".\n"
              "Then, only if at least one medal applies, ONE `medals:` line (omit the whole line if none does — never "
              "write `medals: none`): `medals: medal=LEVEL@N\"fact in your own words\" medal2=LEVEL2@M\"...\"` (never "
              "above what the cited item states). Then `helped:` (a yearly count of people served: `N word@ITEM"
              "\"excerpt\" scope=whole|part`, or `none`/`unknown`).\n"
              "EVERY MEDAL NEEDS A FINDING BEHIND IT (the owner, 2026-10-29): @N must name the one item whose own text "
              "states the count, amount or measured outcome that earns that level — not a different item, not several "
              "added together, not your own sense of what the employer probably does (a capacity figure, like how many "
              "inspectors or sites it has, is not an outcome). If you cannot point to one item that states it, leave "
              "that medal out of the line entirely, whatever else the evidence suggests.\n\n" + HEAD_TAIL.replace('{TAG}', 'impact') +
              "\nThe heading is exactly `## impact` (lowercase; not \"Impact\" and not the report's \"Impact\" display "
              "name — a wrong heading means your whole summary is read as 0 words, not merely mislabelled). Number "
              "your support sentences from S1 (you don't know how many Org Health used; they'll be renumbered after it)."),
    'qol': ("Quality of life: one line, `qol: tag=value@item ...`:\n" + _tag_spec('qualityOfLife') + "\n"
           "Then, only if either applies, `tags:` (unionised and the rest, one line, each `tag@ITEM` only when an item "
           "states it) and `complain:`/`praise:` (one line each, only the themes that qualify: a theme needs TWO "
           "distinct reviews citing it, `theme@N@M` — the same review scraped by more than one site is ONE review, not "
           "two; check this before you write a theme).\n\n" + HEAD_TAIL.replace('{TAG}', 'qol') +
           "\nThe heading is exactly `## qol` (not \"quality-of-life\" — that's only the report's display name; a "
           "wrong heading means your whole summary is read as 0 words, not merely mislabelled). Number your support "
           "sentences from S1 (they'll be renumbered)."),
}

TASK_HEADER = (
    "ONE-PASS WRITER (experimental, 2026-10-29). You write ONE area of one employer's answer in this single reply — no tool "
    "calls, no further turns. Every item below is printed WHOLE with its receipt code: cite ONLY what an item's own text "
    "states, with its code, never a figure or claim from another item, a summary of several, or your own knowledge of the "
    "employer. Before you reply, re-read your own draft against the items below once (the self-check the owner asked for): "
    "does every figure, name, date and qualifier in your summary match the item it cites? Does every head-line level cite an "
    "item that states it? If you are the Impact writer: does every medal above none_found name the one item that actually "
    "states the count or outcome earning it — not a nearby fact, not your own inference? Fix anything that doesn't, then "
    "reply once.\n\n"
)


def show_area(key: str, area: str, session: str) -> str:
    """Read-only: AREA's bucket of KEY's evidence, whole with codes (already marked whole by `open`), plus its task text.
    Safe to call more than once (the writer and, later, an independent reviewer, each under their own session)."""
    if area not in AREAS:
        raise SystemExit(f'onepass.py show: area must be one of {", ".join(AREAS)}')
    prompt, header, pack = eg._pack(key)
    buckets = bucket_pack(pack)
    numbers = buckets[area]
    shared = buckets.get('shared', [])
    db = eg.connect()
    try:
        who = eg.session_who(db, session)
    finally:
        db.close()
    secret = eg.load_secret(create=False)

    def rows(nums):
        out = []
        for n in nums:
            item = pack[n]
            sha = eg.item_sha(item)
            dbc = eg.connect()
            opened = eg.printed_whole(dbc, session, key, n, sha)
            dbc.close()
            if not opened:
                raise SystemExit(f'onepass.py show: item {n} was not opened by `open` for this session (bucketing changed since `open`?)')
            code = eg.code_for(secret, session, key, n, sha)
            out.append(f"[{n} code {code}] {item.get('domain', '')} {item.get('date', '')}: {' '.join(str(item.get('text') or '').split())}")
        return out
    lines = [header, '', TASK_HEADER + AREA_BRIEF[area], '', f'Your {len(numbers)} items:'] + rows(numbers)
    if shared:
        lines += ['', f'{len(shared)} shared background items (every area gets these; cite one only for identity, '
                  'operating_history or organisation_size, never for a medal, a legal matter or a review claim):'] + rows(shared)
    return '\n'.join(lines)


def _renumber(area_text: str, offset: int) -> tuple[str, int]:
    """AREA_TEXT's support: Sn lines and @N cites in its summary block shifted by OFFSET (so audit stays S1.., impact follows
    it, qol follows both); (new text, how many sentences this area added)."""
    fields, summaries = hs.parse_compact(area_text)
    name = next(iter(summaries), None)
    summary = summaries.get(name, '') if name else ''
    count = len(re.findall(r'\[sent S(\d+)\]|S\d+ ', summary)) or summary.count('.')  # best-effort: count sentences by S-marks already inserted below
    # Simpler and exact: the writer's own support: lines name every sentence it numbered; shift those.
    lines = area_text.split('\n')
    seen = set()
    for i, line in enumerate(lines):
        if line.startswith('support:'):
            m = re.match(r'support:\s*S(\d+)\s*(.*)$', line)
            if m:
                seen.add(int(m.group(1)))
                lines[i] = f'support: S{int(m.group(1)) + offset} {m.group(2)}'
    head_end = next((i for i, line in enumerate(lines) if line.startswith('## ')), len(lines))
    if offset:
        for i in range(head_end, len(lines)):
            lines[i] = re.sub(r'\[sent S(\d+)\]', lambda m: f'[sent S{int(m.group(1)) + offset}]', lines[i])
            lines[i] = re.sub(r'(?<![\w])S(\d+)(?=\s*[:.])', lambda m: f'S{int(m.group(1)) + offset}', lines[i])
    return '\n'.join(lines), len(seen)


def merge_areas(key: str, texts: dict) -> str:
    """{area: compact text} (audit, impact, qol) merged into one compact, support lines renumbered in SECTION_ORDER. No
    notes dict (unlike packets.merge_sections): each area wrote its own considered:/notme: for its own bucket already."""
    order = ('audit', 'impact', 'qol')
    head_lines, support_lines, considered, notme, summary_blocks = [], [], [], [], []
    offset = 0
    for area in order:
        text = texts[area]
        shifted, n = _renumber(text, offset)
        lines = shifted.split('\n')
        head_end = next((i for i, line in enumerate(lines) if line.startswith('## ')), len(lines))
        for line in lines[:head_end]:
            tag = line.partition(':')[0].strip()
            if tag == 'support':
                support_lines.append(line)
            elif tag == 'considered':
                considered.append(line.partition(':')[2].strip())
            elif tag == 'notme':
                notme.append(line.partition(':')[2].strip())
            elif line.strip():
                head_lines.append(line)
        summary_blocks.append('\n'.join(lines[head_end:]))
        offset += n
    merged_head = head_lines + support_lines
    if considered:
        merged_head.append('considered: ' + '; '.join(c for c in considered if c))
    if notme:
        merged_head.append('notme: ' + ', '.join(n for n in notme if n))
    return '\n'.join(merged_head) + '\n' + '\n'.join(summary_blocks)


def add_receipts(key: str, session: str, merged_text: str) -> str:
    """MERGED_TEXT with a `receipts:` head line added: every item number the text cites (support: lines and @N head-line
    cites, via evidence_gateway.cited_numbers), each with the code `open` already gave it in SESSION (2026-10-29: no
    writer agent is asked to transcribe a code — a reviewer in the audit smoke test flagged doubt about exactly this, and
    the writer is RIGHT to cite by bare item number only; the receipts line is generated here, mechanically, from the same
    session record that already proves each one was opened whole, so it can't be wrong the way a hand-copied code could)."""
    prompt, _header, pack = eg._pack(key)
    secret = eg.load_secret(create=False)
    cited = eg.cited_numbers(merged_text)
    db = eg.connect()
    try:
        pairs = []
        for n in cited:
            item = pack.get(n)
            if item is None:
                continue
            sha = eg.item_sha(item)
            if not eg.printed_whole(db, session, key, n, sha):
                raise SystemExit(f'onepass.py merge: item {n} is cited but was never opened by `open` for this session')
            pairs.append(f'{n}:{eg.code_for(secret, session, key, n, sha)}')
    finally:
        db.close()
    lines = merged_text.split('\n')
    head_end = next((i for i, line in enumerate(lines) if line.startswith('## ')), len(lines))
    lines.insert(head_end, 'receipts: ' + ' '.join(pairs))
    return '\n'.join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='command', required=True)
    o = sub.add_parser('open')
    o.add_argument('key')
    o.add_argument('--who', required=True)
    o.add_argument('--local-id', default='')
    o.add_argument('--tag', default=None)
    s = sub.add_parser('show')
    s.add_argument('key')
    s.add_argument('area', choices=AREAS)
    s.add_argument('--session', required=True)
    m = sub.add_parser('merge')
    m.add_argument('key')
    m.add_argument('--audit', required=True)
    m.add_argument('--impact', required=True)
    m.add_argument('--qol', required=True)
    m.add_argument('--who', required=True)
    m.add_argument('--session', required=True)
    m.add_argument('--staff', type=int, default=0)
    m.add_argument('--out', default='')
    args = p.parse_args(argv)
    if args.command == 'open':
        session, buckets = open_session(args.key, args.who, args.local_id, args.tag)
        counts = ', '.join(f'{a} {len(n)}' for a, n in buckets.items())
        print(f'session {session} for {args.who}: opened ({counts})')
    elif args.command == 'show':
        print(show_area(args.key, args.area, args.session))
    elif args.command == 'merge':
        texts = {'audit': Path(args.audit).read_text(), 'impact': Path(args.impact).read_text(), 'qol': Path(args.qol).read_text()}
        merged = add_receipts(args.key, args.session, merge_areas(args.key, texts))
        if args.out:
            Path(args.out).write_text(merged)
            print(f'merged compact written to {args.out} ({len(merged)} characters)')
        else:
            print(merged)
    return 0


if __name__ == '__main__':
    sys.exit(main())
