"""Manual 1.9.0 (2026-10-27, the round-2 skip): which of a draft's five section checks a verify round changed.

A round-2 section check is skipped when round 1's findings file for it says none AND the round-1 verify changed no line in that
section. "Changed" is read from the two texts (the writer's draft and the verifier's copy after round 1), line by line: each
changed line belongs to the sections it serves (its summary, its head line, its sentence's support line), and a line of unknown
kind belongs to every section (the conservative reading). Two cross-section rules: a changed line with a figure re-opens counts
(counts checks every figure in the answer); a changed line with a serious-matter word, or whose cited items differ from the
replaced ones, re-opens considered. The receipts line is the verifier's own (replaced by its receipts step), so it belongs to no
section. Pure functions: no file, no database."""
import difflib
import re

import hand_claim_checks as hcc

SECTIONS = ('audit', 'impact', 'qol', 'counts', 'considered')
SUMMARY = ('audit', 'impact', 'qol')
ALL = frozenset(SECTIONS)
NONE = frozenset()
# the head lines a section's checker reads (manual 1.7.0 and section_check.md); a head line not listed belongs to every section
HEAD_SECTIONS = {'audit': frozenset({'audit'}), 'impact': frozenset({'impact'}), 'medals': frozenset({'impact'}),
                 'qol': frozenset({'qol'}), 'helped': frozenset({'counts'}), 'size': frozenset({'counts'}),
                 'considered': frozenset({'considered'}), 'notme': frozenset({'considered'}),
                 'receipts': NONE, 'chips': NONE}
HEAD = re.compile(r'^([a-z_]+):')
SUPPORT = re.compile(r'^support:\s+S(\d+)\b')
CITES = re.compile(r'@(\d+)|\[(\d+)\]')
CITE_MARK = re.compile(r'@\d+|\[\d+\]')   # a citation is not a figure


def _sentence_sections(lines):
    """{S#: section} for the summary sentences, numbered as the support lines number them (audit, then impact, then qol)."""
    summaries, current = {name: [] for name in SUMMARY}, None
    for line in lines:
        if line.startswith('## '):
            current = line[3:].strip()
            continue
        if current in summaries and line.strip() and not HEAD.match(line):
            summaries[current].append(line.strip())
    numbered = hcc.numbered_sentences({name: ' '.join(parts) for name, parts in summaries.items()})
    return {s: name for s, name, _sentence, _cites in numbered}


def line_sections(text):
    """[frozenset of sections] for each line of an answer's text (the same order as text.splitlines())."""
    lines = text.splitlines()
    by_sentence = _sentence_sections(lines)
    current, out = None, []
    for line in lines:
        if line.startswith('## '):
            name = line[3:].strip()
            current = name if name in SUMMARY else None
            out.append(NONE)
            continue
        if not line.strip():
            out.append(NONE)
            continue
        head = HEAD.match(line)
        if head is None:
            out.append(frozenset({current}) if current else ALL)
            continue
        if head.group(1) == 'support':
            match = SUPPORT.match(line)
            name = by_sentence.get(int(match.group(1))) if match else None
            out.append(frozenset({name}) if name else ALL)
            continue
        out.append(HEAD_SECTIONS.get(head.group(1), ALL))
    return out


def _cited(lines):
    """The item numbers the lines cite (@N in head lines, [N] in summaries and support lines); the receipts line cites none."""
    found = set()
    for line in lines:
        if line.startswith('receipts:'):
            continue
        for at, bracket in CITES.findall(line):
            found.add(int(at or bracket))
    return found - {0}


def changed_sections(old_text, new_text):
    """The sections whose checks a change from OLD_TEXT to NEW_TEXT re-opens (the sections of its changed lines, and the two rules)."""
    old_lines, new_lines = old_text.splitlines(), new_text.splitlines()
    old_map, new_map = line_sections(old_text), line_sections(new_text)
    changed = set()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            continue
        before, after = old_lines[i1:i2], new_lines[j1:j2]
        for index in range(i1, i2):
            changed |= old_map[index]
        for index in range(j1, j2):
            changed |= new_map[index]
        both = before + after
        if any(re.search(r'\d', CITE_MARK.sub('', line)) and not line.startswith(('receipts:', 'support:')) for line in both):
            changed.add('counts')   # counts checks every figure the answer states
        if any(hcc.SERIOUS.search(line) for line in both) or _cited(before) != _cited(after):
            changed.add('considered')   # a serious-matter word, or a changed set of cited items, re-opens the omission check
    return changed


def round2_skips(draft_text, copy_text, round1_none):
    """{section: True} for each section round 2 skips: round 1 found nothing in it (ROUND1_NONE[section]) and the round-1 verify
    changed no line in it. Every other section is run in round 2."""
    changed = changed_sections(draft_text, copy_text)
    return {section: bool(round1_none.get(section)) and section not in changed for section in SECTIONS}
