"""The shared judge rubric (the owner, 2026-11-18: "a judge yes or no rubric to be shared between all judges ... add a test that asserts we're using the latest rubric").

judgeRubric.md (repo root) is the one text every judge of a search result reads: match (yes/no), importance (1-10), critical (yes/no). Its VERSION and the hash of its text are locked here:
changing the text without bumping VERSION and LOCKED_HASH here fails go green step 1's self-test and step 4, the way rubric_version.py locks the grading rubric. Every stored judgement
(lean.sqlite item_ratings) carries the version and hash it was made under; a judgement under an older text is stale and is judged again.
"""
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUBRIC_FILE = HERE.parents[1] / 'judgeRubric.md'
VERSION = '1.0.0'
LOCKED_HASH = '54fbcd3dcb6d'      # the first 12 hex characters of the sha256 of judgeRubric.md for VERSION


def text():
    return RUBRIC_FILE.read_text()


def hash12():
    return hashlib.sha256(RUBRIC_FILE.read_bytes()).hexdigest()[:12]


def current():
    """(version, hash) of the rubric as it is now."""
    return VERSION, hash12()


def locked_ok():
    """True while judgeRubric.md is exactly the text VERSION was locked to."""
    try:
        return hash12() == LOCKED_HASH
    except OSError:
        return False
