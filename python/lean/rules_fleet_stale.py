"""Step 4 CANDIDATE rules (2026-12-04, the step 5 fleet's findings): stale present tense: a plan, status or count from an old page in the present tense with no year (is preparing to begin, still open, runs to Dec 2025, accredited by, is a city-owned, 35 unstaffed).
Owned by ONE rule-building agent; edit only this file. findings() is called through style_rules._plug_run('fstale'). Pure functions of one sentence (and its cited stored sources); add(rule_id, (field, sentence)) per hit.
CANDIDATES never pull or refuse. When a rule passes golden.py gate, the broad gate and a strict read and is accepted (golden.py rule-accept), add its id to RULES (the pull and the door act on RULES only, and only for accepted ids).
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ()      # ACCEPTED rule ids of this module (go green pulls their sentences)
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    for f, ss in sents.items():
        for s in ss:
            try:
                pass      # add('rule_id', (f, s))
            except Exception:
                continue
