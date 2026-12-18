"""Every medal shown (guardrails batch 4, 2026-10-25, the owner: "we show all the medals. None are hidden from the user or from any
agents."): what the agents are shown, checked against the live configuration. guardrails.md ("Batch 4") says what each asserts.

    python3 python/medal_visibility.py      # check, print, and write server/cache/medal_visibility.json

For every organisation type (python/hand_score.py TYPE_QUESTIONS and type_questions.json) the agents' list (hand_score.shown_keys:
`kinds TYPE`'s medals, the type's own questions, and care_owners for a care provider) must hold every medal question the scorecard
has, except the known gaps. The known gap, accessibility, is merged into inclusive_workforce (scorecard_v11.MERGED_INTO): no agent
is asked it. That is a decision for the owner, pinned here and in MedalVisibility.ts (KNOWN_AGENT_GAPS).

The dev server's start (MedalViewGuardrails.ts) reads the file: a missing file, one written for another configuration (its
`inputs` differ), or a list missing a medal stops it. The file is git-ignored (server/cache/).
"""
from __future__ import annotations

import datetime
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

CONFIG = ROOT / 'server' / 'prompts' / 'company_ai_v8'
OUT = ROOT / 'server' / 'cache' / 'medal_visibility.json'
SCORES = ('audit', 'qualityOfLife', 'impact')
# No known gap since 2026-10-25: accessibility is removed from the tray (CompanyScorecard.REMOVED_FROM_TRAY; the owner, "Remove it
# from the tray"), so it is not a medal any agent must be shown. MedalVisibility.ts KNOWN_AGENT_GAPS mirrors this list.
KNOWN_AGENT_GAPS = []
REMOVED_FROM_TRAY = ['accessibility']
# A type no employer is given (scoringGuide 10.68, 9.100.0): its own questions are not shown to any agent.
NEVER_TYPED = ('other',)


def inputs():
    """The configuration the agents' lists are written for: every score's medal questions (its own and the shared ones, as the tray
    lists them), the listed questions of each type, and the care types. The same shape as MedalViewGuardrails.agentInputs."""
    scorecard = json.loads((CONFIG / 'scorecard.json').read_text())
    questions = scorecard['questions']
    medal_keys = {}
    for score in SCORES:
        own = [q for q in questions.get(score, []) if q.get('kind') == 'medal']
        shared = []
        for entry in scorecard.get('shared', {}).get(score, []):
            match = [q for q in questions.get(entry['owner'], []) if q['key'] == entry['key']]
            shared += [q for q in match if q.get('kind') == 'medal']
        medal_keys[score] = sorted({q['key'] for q in own + shared if q['key'] not in REMOVED_FROM_TRAY})
    types = json.loads((CONFIG / 'type_questions.json').read_text())['types']
    care = json.loads((CONFIG / 'layer.json').read_text())['overall'].get('careTypes', [])
    return {
        'medal_keys': medal_keys,
        'types': {t: sorted(info.get('questions', [])) for t, info in sorted(types.items())},
        'care_types': sorted(care),
    }


def agent_lists():
    """Each type's agent list, as `hand_score.kinds` shows it (the same function)."""
    import hand_score
    return {t: hand_score.shown_keys(t) for t in sorted(json.loads((CONFIG / 'type_questions.json').read_text())['types'])}


def all_medal_keys(data):
    return sorted({key for keys in data['medal_keys'].values() for key in keys})


def check(lists=None, data=None):
    """Problems (strings) with the agents' lists, and the gaps they leave: medal questions no agent of any type is shown."""
    data = data or inputs()
    lists = lists if lists is not None else agent_lists()
    gaps = sorted(set(all_medal_keys(data)) - set(k for keys in lists.values() for k in keys))
    problems = []
    if gaps != sorted(KNOWN_AGENT_GAPS):
        problems.append(f'agent gaps are {", ".join(gaps) or "none"}; pinned {", ".join(KNOWN_AGENT_GAPS)}')
    medals = [k for k in all_medal_keys(data) if k not in KNOWN_AGENT_GAPS]
    care = set(data['care_types'])
    for type_, listed in data['types'].items():
        if type_ in NEVER_TYPED:   # the owner's rule (2026-10-22): no employer is typed `other`, so no agent is shown its questions
            continue
        shown = set(lists.get(type_, []))
        for key in medals + listed:
            if key not in shown:
                problems.append(f'{type_}: agents are not shown {key}')
        if type_ in care and 'care_owners' not in shown:
            problems.append(f'{type_}: agents are not shown care_owners')
    return problems, gaps


def main(argv=None):
    data = inputs()
    with redirect_stdout(io.StringIO()):   # hand_score prints nothing on import; keep the output clean either way
        lists = agent_lists()
    problems, gaps = check(lists, data)
    body = {
        'writtenAt': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'inputs': data,
        'gaps': gaps,
        'agent': lists,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(body, indent=1, sort_keys=True))
    print(f'medal visibility: {len(lists)} types, {len(all_medal_keys(data))} medal questions; gaps: {", ".join(gaps) or "none"}')
    for line in problems[:40]:
        print('  PROBLEM', line)
    print(f'wrote {OUT}' + ('' if not problems else f' with {len(problems)} problem(s): the dev server stops until they are fixed'))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
