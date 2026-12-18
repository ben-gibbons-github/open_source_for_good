"""Live-data check (moved from python/tests/test_vibe_db.py on 2026-10-25: vibe_db.guard() opens the server's live databases to see
that they hold no vibe tables; tests may not open them, check 24). Read-only; see live_checks/conftest.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'vibe'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vibe_db  # noqa: E402


def test_nothing_a_server_runs_or_ships_can_read_the_vibe_database():
    assert vibe_db.guard() == []
