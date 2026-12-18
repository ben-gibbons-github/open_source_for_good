"""A copy of the jobs and scoring database for production (DEPLOY_FLY.md): every table of server/cache/scraped_jobs.sqlite
but the scrapers' own caches, which production never reads (it serves from SQLite and scrapes nothing live), and a copy of
the search index. The owner's call (2026-10-05): "We should upload only the jobs + scoring database, but not the scraped
cache database."

Both copies are read from one snapshot each (a read transaction), so the running server can keep writing meanwhile.

    python3 python/build_production_db.py --out /path/to/dir      # writes scraped_jobs.sqlite and search_index.sqlite there
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / 'server' / 'cache'
# The scrapers' saved HTTP responses (16 GB in October 2026): only scraping reads them.
LEFT_OUT = {'scraper_http_cache'}


def copy_database(source, target, left_out=frozenset(), log=print):
    """Copies `source` to a new `target` from one snapshot: every table but `left_out`, with its indexes and triggers."""
    target = Path(target)
    if target.exists():
        raise SystemExit(f'{target} exists: remove it first.')
    out = sqlite3.connect(f'file:{target.resolve()}', uri=True, timeout=60)   # URI mode, so the source can be attached read-only
    out.execute('PRAGMA journal_mode = OFF')
    out.execute('PRAGMA synchronous = OFF')
    out.execute(f"ATTACH DATABASE 'file:{Path(source).resolve()}?mode=ro' AS src")
    schema = out.execute("SELECT type, name, tbl_name, sql FROM src.sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
                         "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END").fetchall()
    tables = [(name, sql) for kind, name, _, sql in schema if kind == 'table' and name not in left_out]
    out.execute('BEGIN')   # one read snapshot of src for every table
    for name, sql in tables:
        started = time.time()
        out.execute(sql)
        if not sql.upper().startswith('CREATE VIRTUAL TABLE'):
            out.execute(f'INSERT INTO main."{name}" SELECT * FROM src."{name}"')
        log(f'{name}: {out.execute(f"SELECT COUNT(*) FROM main.\"{name}\"").fetchone()[0]:,} rows ({time.time() - started:.0f}s)')
    for kind, name, table, sql in schema:
        if kind in ('index', 'trigger') and table not in left_out:
            out.execute(sql)
    out.execute('COMMIT')
    out.execute('DETACH DATABASE src')
    out.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--out', required=True, help='a directory with room for both copies')
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    copy_database(CACHE / 'scraped_jobs.sqlite', out / 'scraped_jobs.sqlite', LEFT_OUT)
    # The search index has FTS5 shadow tables, which a table-by-table copy can't rebuild: SQLite's own snapshot copy.
    started = time.time()
    index = sqlite3.connect(f"file:{(CACHE / 'search_index.sqlite').resolve()}?mode=ro", uri=True, timeout=60)
    index.execute(f"VACUUM INTO '{(out / 'search_index.sqlite').resolve()}'")
    index.close()
    print(f'search_index.sqlite copied ({time.time() - started:.0f}s)')
    for name in ('scraped_jobs.sqlite', 'search_index.sqlite'):
        print(f'{name}: {(out / name).stat().st_size / 1e9:.1f} GB')


if __name__ == '__main__':
    main()
