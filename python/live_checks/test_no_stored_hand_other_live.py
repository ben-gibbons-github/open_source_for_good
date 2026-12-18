"""Live-data check (moved from python/tests/test_no_stored_hand_other.py on 2026-10-25: it reads the server's live database).
The new-types rule (9.100.0): no employer's latest stored hand answer is typed other. Read-only; see live_checks/conftest.py."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'python'))
import hand_score as hs  # noqa: E402

DB = Path(__file__).resolve().parents[2] / 'server' / 'cache' / 'scraped_jobs.sqlite'


def test_no_stored_hand_answer_is_typed_other():
    db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=60)
    latest = {}
    for key, lid, answer in db.execute(
            "SELECT key, local_id, answer FROM ai_batch_items WHERE task = 'company-ai' AND local_id LIKE 'hand-%' "
            "AND answer IS NOT NULL AND answer != '' ORDER BY answered_at_ms"):
        latest[key] = (lid, answer)
    dropped = hs.dropped_keys()
    other = sorted(f'{key} ({lid})' for key, (lid, answer) in latest.items() if key not in dropped
                   and (json.loads(answer)['rubric'].get('impact') or {}).get('organisation_type') in (None, 'other'))
    assert not other, f'hand answers typed other: {other}'
