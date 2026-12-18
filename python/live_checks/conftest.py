"""Live-data checks (check 24, guardrails.md Batch 3): the tests here read the server's real database, read-only, so they are
NOT under tests/conftest.py's refuse_live_database guard and run only when asked for:

    python3 -m pytest python/live_checks -q

They are not part of `python3 -m pytest python/tests` (the default suite never opens the live database).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
