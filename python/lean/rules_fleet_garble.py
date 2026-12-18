"""Step 4 CANDIDATE rule (2026-12-04, the step 5 fleet's findings).
  appeal_no_outcome  a sentence about a COURT case (a court of appeals, appeals court, supreme court, tribunal, "case") brought AGAINST the employer
                     ("a 2018 Court of Appeals case against the district concerned ...") that states NO outcome word (ruled, held, affirmed, reversed,
                     upheld, dismissed, settled, found, awarded, decided, remanded, denied, granted, pending ...): it implies liability the source may not show.
Owned by ONE rule-building agent; edit only this file. findings() is called through style_rules._plug_run('fgarb'). add(rule_id, (field, sentence)) per hit.
CANDIDATES never pull or refuse until golden.py rule-accept and the id is listed in RULES."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
RULES = ()      # ACCEPTED rule ids of this module (go green pulls their sentences)
CITE = re.compile(r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]')

COURT = re.compile(r"\b(?:court of appeals?|appeals? court|court of appeal|supreme court|appellate (?:court|division)|tribunal|appeal board|appeals? tribunal)\b", re.I)
CASE_AGAINST = re.compile(r"\b(?:case|appeal|suit|lawsuit|claim|action|petition)s?\s+(?:\w+\s+){0,3}?against\s+(?:the|a|an)\s+", re.I)
OUTCOME = re.compile(r"\b(?:rul(?:ed|ing|ings)|held|holds?|affirm\w*|revers\w*|upheld|uphold\w*|dismiss\w*|settl\w*|found|finds?|award\w*|decid\w*|remand\w*|denied|deny|denies|grant\w*|pending|still pending|vacat\w*|overturn\w*|sided|won|lost|ordered|orders?|concluded|dropped|acquit\w*|withdr\w*|liable|liability|no liability|not liable|judgment|verdict|outcome|upholding|rejected|reject\w*|sustain\w*|cleared|unsuccessful|failed|prevail\w*|favor\w*|appealed|appealing|filed|alleg\w*|accus\w*|sued|sues)\b", re.I)
# "filed/alleged/accused/sued" frame the matter as an allegation (other rules judge those); this rule is for the bare "case against" with neither


def appeal_no_outcome(bare):
    if not COURT.search(bare) or not CASE_AGAINST.search(bare):
        return False
    # narrowed 2026-12-15 (golden flag: "struck out a civil claim"): struck out is an outcome
    if re.search(r'\bstruck\s+out\b', bare, re.I):
        return False
    return not OUTCOME.search(bare)


def findings(sents, sources, add, cites=None, strip_cites=None, ev=None, name=None, *_a, **_k):
    for f, ss in sents.items():
        for s in ss:
            try:
                bare = CITE.sub('', s)
                if appeal_no_outcome(bare):
                    add('appeal_no_outcome', (f, s))
            except Exception:
                continue


def selftest():
    bad = []
    if not appeal_no_outcome("A 2018 Oregon Court of Appeals case against the district concerned a high school student who suffered injuries when assaulted, according to the court's [39]."):
        bad.append('real')
    if appeal_no_outcome('A 2018 Oregon Court of Appeals case against the district was dismissed, according to the court.'):
        bad.append('outcome')
    if appeal_no_outcome('The Court of Appeals heard a case about a zoning dispute.'):
        bad.append('no against')
    return bad


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        b = selftest()
        print('rules_fleet_garble selftest:', 'ok' if not b else b)
