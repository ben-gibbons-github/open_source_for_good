"""The rubric's version (rubricGrading.md): MAJOR = a change of what is graded or the scale, MINOR = a change that can move grades
(an anchor, a point size, a rule), PATCH = a clarification that should not move grades. Every stored grade carries the version
and the hash of the rubric text it was graded with, so a grade is never mistaken for another version's.

    python3 python/rubric/rubric_version.py          # prints the version and the hash
"""
import hashlib
from pathlib import Path

RUBRIC_VERSION = '1.8.0'
ROOT = Path(__file__).resolve().parents[2]
RUBRIC_FILE = ROOT / 'rubricGrading.md'
WEIGHTS = {'impact': 0.45, 'qol': 0.35, 'org': 0.20}   # section 7 of the rubric


def rubric_text():
    return RUBRIC_FILE.read_text()


def rubric_hash(text=None):
    return hashlib.sha256((text if text is not None else rubric_text()).encode()).hexdigest()[:16]


if __name__ == '__main__':
    print(RUBRIC_VERSION, rubric_hash())
