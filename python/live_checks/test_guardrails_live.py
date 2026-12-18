"""Live-data check (moved from python/tests/test_guardrails_check.py on 2026-10-25: isolation_problems reads the live database).
Read-only; see live_checks/conftest.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guardrails_check as g  # noqa: E402


def test_the_real_repository_is_isolated():
    assert g.isolation_problems() == []
