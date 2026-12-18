"""Daily snapshot of the data git does not hold (the owner, 2026-10-25, guardrail 8; extended 2026-10-27, item 6), to a folder OUTSIDE
the repository:

    ~/job_finder_super_backups/ranks/<stamp>.sqlite         python/vibe/ranks.sqlite (the vibe ranks and the scoring queue)
    ~/job_finder_super_backups/searches/<stamp>.sqlite      python/search_db/searches.sqlite (every paid web search, per employer)
    ~/job_finder_super_backups/scorecards/<stamp>.jsonl.gz  the scorecard columns of server/cache/scraped_jobs.sqlite (key + scorecard_json + versions)
    ~/job_finder_super_backups/receipts/<stamp>.sqlite      server/cache/evidence_receipts.sqlite (receipts, refusals, add log, audits, roles)
    ~/job_finder_super_backups/review/<stamp>.jsonl.gz      the ai_batch_review table (every held and released answer, its note)
    ~/job_finder_super_backups/checker_holds/<stamp>.jsonl.gz   the checker_holds table
    ~/job_finder_super_backups/audit_queue/<stamp>.jsonl.gz    the audit_queue table (evidence_gateway.py)
    ~/job_finder_super_backups/agent_suspensions/<stamp>.jsonl.gz  the agent_suspensions table (evidence_gateway.py)

    python3 python/backup_data.py                  # every kind, keeping the newest 3 of each (BACKUP_KEEP)
    python3 python/backup_data.py ranks            # one kind
    python3 python/backup_data.py snapshot --reason "why, at least 20 characters" [kind ...]
                                                   # snapshots/<stamp>/, never pruned, with a manifest.json (see below)
    python3 python/backup_data.py restore-table KIND --from FOLDER --table T [--dry-run] [--yes --why "..."]
                                                   # shows what would be restored; writes the live table only with --yes and
                                                   # the coordinator token (after a pre-restore copy of the live table)
    GUARDRAIL_BACKUP_ROOT=/path python3 python/backup_data.py

Snapshot shapes (2026-10-27, item 6; the old whole-file copies needed ~121 GB for the review, checker-hold and audit kinds, which
live in an 80 GB database):
- table kinds (review, checker_holds, audit_queue, agent_suspensions): ONLY their table, copied with ATTACH (the source opened
  read-only) and CREATE TABLE ... AS SELECT into <kind>.sqlite; the table's CREATE statement and its indexes' definitions go as SQL text
  into <kind>.schema.sql (the copy has the same columns and rows, not the constraints or indexes).
- row kind (scorecards): the scorecard rows as gzipped JSON lines, <kind>.jsonl.gz.
- whole-file kinds (ranks, searches, receipts): VACUUM INTO <kind>.sqlite, only while the file is at most SMALL_FILE_BYTES; a larger
  one is skipped when no kinds are named (listed in the manifest) and refused when named.

Disk: a snapshot or backup is refused, before anything is written, when the free space would fall below DISK_FLOOR_BYTES (20 GB) after
it. A table kind's need is its own pages (dbstat), not the size of the file it lives in.

Bulk commands take a snapshot first (require_snapshot): checker_holds backfill, census --stamp, queue_rerecords go, and any
reopen, release, discard or reask over more than SNAPSHOT_OVER_KEYS (10) keys. A snapshot that fails refuses the command, and
nothing it would have changed is changed.

Run it once a day (cron: `15 4 * * * cd /Users/8s/Documents/code/web/job_finder_super && python3 python/backup_data.py`); the guardrail
check (python/guardrails_check.py, "daily backups") fails when a kind's newest backup is over 26 hours old. SQLite files are written with
VACUUM INTO (a consistent read snapshot, so workers may keep writing); tables are exported row by row in one read transaction. A file is
only named complete (no .partial) once it is whole.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BACKUP_ROOT = Path(os.environ.get('GUARDRAIL_BACKUP_ROOT', str(Path.home() / 'job_finder_super_backups')))
BACKUP_KEEP = 3
SNAPSHOT_OVER_KEYS = 10          # a bulk command over more keys than this takes a snapshot first (owner, 2026-10-27)
SNAPSHOT_MIN_REASON = 20
DISK_FLOOR_BYTES = 20 * 10 ** 9  # a snapshot or backup may never leave less than this free (owner, 2026-10-27, item 6)
SMALL_FILE_BYTES = 5 * 10 ** 9   # a whole-file kind above this is not VACUUM INTO'd (a choice, flagged in guardrails.md)
CACHE_DB = ROOT / 'server' / 'cache' / 'scraped_jobs.sqlite'          # ai_batch.CACHE_DB (the same file; not imported here)
RECEIPTS_DB = ROOT / 'server' / 'cache' / 'evidence_receipts.sqlite'  # evidence_gateway.db_path() by default
SOURCES = {
    'ranks': ROOT / 'python' / 'vibe' / 'ranks.sqlite',
    'searches': ROOT / 'python' / 'search_db' / 'searches.sqlite',
    'scorecards': CACHE_DB,
    'receipts': RECEIPTS_DB,
}
# Tables: kind -> (database, table). Their rows are the owner's record of the review and holds. Daily backups write them one JSON row
# per line (gzip); snapshots write the table alone as a SQLite file.
TABLES = {
    'review': (CACHE_DB, 'ai_batch_review'),
    'checker_holds': (CACHE_DB, 'checker_holds'),
    'audit_queue': (RECEIPTS_DB, 'audit_queue'),
    'agent_suspensions': (RECEIPTS_DB, 'agent_suspensions'),
    # 2026-10-27 (safeguards J): the run record (run_actions) and the queue's claims, which rollback.py undoes a run from
    'run_actions': (RECEIPTS_DB, 'run_actions'),
    'claims': (ROOT / 'python' / 'vibe' / 'ranks.sqlite', 'claims'),
}
ALL_KINDS = tuple(SOURCES) + tuple(TABLES)
SCORECARD_COLUMNS = ('key', 'name', 'scorecard_json', 'prompt_version', 'pipeline_version', 'weights_version', 'legal_check_at',
                     'negatives_attributed', 'worst_negative_severity')
ESTIMATE_BYTES = {'scorecards': 2_000_000_000}


def stamp():
    return time.strftime('%Y-%m-%dT%H%M%S')


def shape(kind: str) -> str:
    """'table' (only its table), 'rows' (the scorecard rows) or 'file' (a whole database file)."""
    if kind in TABLES:
        return 'table'
    return 'rows' if kind == 'scorecards' else 'file'


def source_of(kind: str) -> tuple[Path, str | None]:
    if kind in TABLES:
        return TABLES[kind]
    return SOURCES[kind], None


def ro_uri(path) -> str:
    """A read-only file: URI for PATH (sqlite3 with uri=True)."""
    return Path(path).resolve().as_uri() + '?mode=ro'


# ---- sizes and disk -------------------------------------------------------------------------------------------------------------

def file_bytes(path: Path) -> int:
    wal = Path(str(path) + '-wal')
    return path.stat().st_size + (wal.stat().st_size if wal.exists() else 0)


def table_bytes(source: Path, table: str) -> int | None:
    """The pages of TABLE and its indexes in SOURCE (dbstat, read-only). None when dbstat is not compiled into this SQLite."""
    db = sqlite3.connect(ro_uri(source), uri=True, timeout=120)
    try:
        names = [table] + [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=?", (table,))]
        marks = ','.join('?' * len(names))
        try:
            return int(db.execute(f'SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name IN ({marks})', names).fetchone()[0])
        except sqlite3.OperationalError:
            return None
    finally:
        db.close()


def estimate_bytes(kind: str) -> int:
    """What writing KIND needs on disk (an upper estimate). Raises FileNotFoundError when its source is missing."""
    source, table = source_of(kind)
    if not source.exists():
        raise FileNotFoundError(f'{kind}: {source} does not exist')
    if shape(kind) == 'table':
        got = table_bytes(source, table)
        return got if got is not None else file_bytes(source)
    if shape(kind) == 'rows':
        return ESTIMATE_BYTES['scorecards']
    return file_bytes(source)


def free_bytes(folder: Path) -> int:
    probe = Path(folder)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    st = os.statvfs(probe)
    return st.f_bavail * st.f_frsize


def check_room(need: int, folder: Path, what: str):
    """Raises OSError (a clear message) unless NEED more bytes still leave DISK_FLOOR_BYTES free at FOLDER."""
    free = free_bytes(folder)
    if free - need < DISK_FLOOR_BYTES:
        raise OSError(f'not enough disk for {what}: it needs about {need / 1e9:.1f} GB and {DISK_FLOOR_BYTES / 1e9:.0f} GB must stay '
                      f'free, but only {free / 1e9:.1f} GB is free at {folder}')


# ---- writers --------------------------------------------------------------------------------------------------------------------

def sqlite_copy(source: Path, target: Path):
    tmp = target.with_name(target.name + '.partial')
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(f'file:{source}?mode=ro', uri=True, timeout=120)
    try:
        db.execute('VACUUM INTO ?', (str(tmp),))
    finally:
        db.close()
    tmp.replace(target)


def table_export(source: Path, table: str, target: Path) -> int:
    """Every row of TABLE as one JSON object per line (gzip), read in one transaction. Returns the row count."""
    tmp = target.with_name(target.name + '.partial')
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(f'file:{source}?mode=ro', uri=True, timeout=120)
    n = 0
    try:
        cursor = db.execute(f'SELECT * FROM "{table}"')
        names = [c[0] for c in cursor.description]
        with gzip.open(tmp, 'wt', encoding='utf-8') as out:
            for row in cursor:
                out.write(json.dumps(dict(zip(names, row)), ensure_ascii=False, default=str) + '\n')
                n += 1
    finally:
        db.close()
    tmp.replace(target)
    return n


def scorecard_export(source: Path, target: Path) -> int:
    tmp = target.with_name(target.name + '.partial')
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(f'file:{source}?mode=ro', uri=True, timeout=120)
    n = 0
    try:
        with gzip.open(tmp, 'wt', encoding='utf-8') as out:
            for row in db.execute("""SELECT employer_key, name, scorecard_json, scorecard_prompt_version, scorecard_pipeline_version,
                                            scorecard_weights_version, legal_check_at, negatives_attributed, worst_negative_severity
                                     FROM scraped_employer_cache WHERE scorecard_json != ''"""):
                out.write(json.dumps(dict(zip(SCORECARD_COLUMNS, row)), ensure_ascii=False) + '\n')
                n += 1
    finally:
        db.close()
    tmp.replace(target)
    return n


def copy_table(source: Path, table: str, target: Path, schema_target: Path) -> int:
    """TABLE alone, from SOURCE (opened read-only through ATTACH) into the new SQLite file TARGET, plus its schema as SQL text in
    SCHEMA_TARGET. One CREATE TABLE ... AS SELECT is one read transaction, so the copy is consistent. Returns the row count."""
    tmp = target.with_name(target.name + '.partial')
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(str(tmp), uri=True, timeout=120)
    try:
        db.execute('ATTACH DATABASE ? AS src', (ro_uri(source),))
        created = db.execute("SELECT sql FROM src.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if created is None:
            raise sqlite3.OperationalError(f'{table} is not a table in {source}')
        indexes = [r[0] for r in db.execute("SELECT sql FROM src.sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL "
                                            "ORDER BY name", (table,))]
        db.execute(f'CREATE TABLE main."{table}" AS SELECT * FROM src."{table}"')
        n = db.execute(f'SELECT COUNT(*) FROM main."{table}"').fetchone()[0]
        db.commit()
        db.execute('DETACH DATABASE src')
    finally:
        db.close()
    lines = [f'-- {table} as it was in {source} at {stamp()}: the snapshot holds this table alone.',
             '-- The copy has the same columns and rows; the CREATE statements below are the original, for reference.',
             created[0] + ';']
    lines += [sql + ';' for sql in indexes]
    schema_tmp = schema_target.with_name(schema_target.name + '.partial')
    schema_tmp.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    schema_tmp.replace(schema_target)
    tmp.replace(target)
    return n


def write_kind(kind: str, folder: Path) -> tuple[Path, str]:
    """One kind's daily backup file in FOLDER (named by the stamp). Returns (path, what it holds). Raises when it cannot be written."""
    folder.mkdir(parents=True, exist_ok=True)
    source, table = source_of(kind)
    need = estimate_bytes(kind)
    check_room(need, folder, f'the {kind} backup')
    if kind == 'scorecards':
        target = folder / f'{stamp()}.jsonl.gz'
        return target, f'{scorecard_export(source, target):,} scorecards'
    if table is not None:
        target = folder / f'{stamp()}.jsonl.gz'
        return target, f'{table_export(source, table, target):,} rows of {table}'
    target = folder / f'{stamp()}.sqlite'
    sqlite_copy(source, target)
    return target, 'VACUUM INTO'


def backup(kind: str, root: Path = BACKUP_ROOT) -> Path:
    folder = root / kind
    t = time.time()
    try:
        target, note = write_kind(kind, folder)
    except FileNotFoundError as error:
        raise SystemExit(str(error))
    except OSError as error:
        raise SystemExit(str(error))
    prune(folder)
    print(f'{kind}: {target} ({target.stat().st_size / 1e6:,.0f} MB, {note}, {time.time() - t:.0f}s)')
    return target


def prune(folder: Path):
    done = sorted((p for p in folder.glob('*') if p.is_file() and not p.name.endswith('.partial')), key=lambda p: p.stat().st_mtime)
    for old in done[:-BACKUP_KEEP]:
        old.unlink()
    for partial in folder.glob('*.partial'):
        if time.time() - partial.stat().st_mtime > 6 * 3600:
            partial.unlink()


def snapshot_kind(kind: str, folder: Path) -> dict:
    """KIND written into FOLDER under its own name (no stamp): <kind>.sqlite for the table and file kinds, <kind>.jsonl.gz for the
    scorecard rows, and <kind>.schema.sql for a table kind. Raises (OSError, sqlite3.Error) when it cannot be written."""
    folder.mkdir(parents=True, exist_ok=True)
    source, table = source_of(kind)
    need = estimate_bytes(kind)
    check_room(need, folder, f'the snapshot of {kind}')
    t = time.time()
    if shape(kind) == 'table':
        target = folder / f'{kind}.sqlite'
        schema = folder / f'{kind}.schema.sql'
        rows = copy_table(source, table, target, schema)
        note = f'{rows:,} rows of {table}, the table only'
        files = [target, schema]
    elif shape(kind) == 'rows':
        target = folder / f'{kind}.jsonl.gz'
        rows = scorecard_export(source, target)
        note = f'{rows:,} scorecard rows'
        files = [target]
    else:
        target = folder / f'{kind}.sqlite'
        sqlite_copy(source, target)
        note = 'whole file (VACUUM INTO)'
        files = [target]
    return {'kind': kind, 'shape': shape(kind), 'file': str(target), 'note': note, 'estimate_bytes': need,
            'bytes': sum(p.stat().st_size for p in files), 'seconds': round(time.time() - t, 1)}


def _size_or_none(kind: str):
    try:
        return estimate_bytes(kind)
    except OSError:
        return None


def snapshot(reason: str, kinds=None, root: Path | None = None) -> Path:
    """Snapshots KINDS (every small or table-level kind when none are named) into snapshots/<stamp>/ with a manifest.json that keeps
    REASON. Never pruned. Refuses (SystemExit), before anything is written, when the reason is too short, a kind is unknown, a named
    whole-file kind is over SMALL_FILE_BYTES, or the kinds would leave less than DISK_FLOOR_BYTES free. A kind that fails while being
    written refuses it too, and its folder is removed (no manifest), so the command it guards does not run."""
    reason = (reason or '').strip()
    if len(reason) < SNAPSHOT_MIN_REASON:
        raise SystemExit(f'snapshot needs --reason of at least {SNAPSHOT_MIN_REASON} characters (what the bulk command will change). Nothing changed.')
    requested = list(kinds or [])
    unknown = [k for k in requested if k not in ALL_KINDS]
    if unknown:
        raise SystemExit(f'snapshot: unknown kind(s) {", ".join(unknown)} (one of {", ".join(ALL_KINDS)}). Nothing changed.')
    root = root or BACKUP_ROOT
    skipped = []
    if requested:
        chosen = requested
        for kind in chosen:
            size = _size_or_none(kind) if shape(kind) == 'file' else None
            if size is not None and size > SMALL_FILE_BYTES:
                raise SystemExit(f'snapshot: {kind} is a whole file of {size / 1e9:.1f} GB (over {SMALL_FILE_BYTES / 1e9:.0f} GB), which is '
                                 f'not snapshotted. Nothing changed.')
    else:
        chosen = []
        for kind in ALL_KINDS:
            size = _size_or_none(kind) if shape(kind) == 'file' else None
            if size is not None and size > SMALL_FILE_BYTES:
                skipped.append({'kind': kind, 'reason': f'whole file of {size / 1e9:.1f} GB, over {SMALL_FILE_BYTES / 1e9:.0f} GB'})
            else:
                chosen.append(kind)
    try:
        needs = {kind: estimate_bytes(kind) for kind in chosen}
    except OSError as error:
        raise SystemExit(f'snapshot refused: a kind could not be sized ({error}). Nothing changed (reason: {reason}).')
    try:
        check_room(sum(needs.values()), root, f'a snapshot of {", ".join(chosen)}')
    except OSError as error:
        raise SystemExit(f'snapshot refused: {error}. Nothing changed (reason: {reason}).')
    folder = root / 'snapshots' / stamp()
    suffix = 1
    while folder.exists():
        folder = root / 'snapshots' / f'{stamp()}-{suffix}'
        suffix += 1
    t = time.time()
    files = []
    for kind in chosen:
        try:
            files.append(snapshot_kind(kind, folder))
        except (OSError, sqlite3.Error) as error:
            shutil.rmtree(folder, ignore_errors=True)
            raise SystemExit(f'snapshot refused: {kind} could not be saved ({error}). Nothing changed (reason: {reason}).')
    manifest = {'reason': reason, 'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'kinds': chosen, 'skipped': skipped, 'files': files,
                'total_bytes': sum(f['bytes'] for f in files), 'seconds': round(time.time() - t, 1)}
    tmp = folder / 'manifest.json.partial'
    tmp.write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    tmp.replace(folder / 'manifest.json')
    return folder


def require_snapshot(reason: str, count: int | None = None, root: Path | None = None) -> Path | None:
    """A bulk command's snapshot (the owner, 2026-10-27): taken when COUNT is None (always) or above SNAPSHOT_OVER_KEYS; refuses the
    command (SystemExit) when it cannot be taken. Returns the snapshot folder, or None when the count is small."""
    if count is not None and count <= SNAPSHOT_OVER_KEYS:
        return None
    return snapshot(reason, root=root)


# ---- restore --------------------------------------------------------------------------------------------------------------------

def _table_facts(path: Path, table: str) -> tuple[list[str], int]:
    db = sqlite3.connect(ro_uri(path), uri=True, timeout=120)
    try:
        cols = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
        if not cols:
            raise SystemExit(f'{path} has no table {table}. Nothing changed.')
        return cols, db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    finally:
        db.close()


def restore_table(kind: str, folder: Path, table: str, *, yes: bool = False, why: str = '', dry_run: bool = False,
                  root: Path | None = None) -> dict:
    """Shows (always) what restoring TABLE of KIND from the snapshot in FOLDER would do: the live table's rows are replaced by the
    snapshot's, in one transaction, after a snapshot of the live table. Writes only when YES and not DRY_RUN, and the coordinator token
    is set (coordinator_auth.require; logged with WHY). Returns the plan."""
    if kind not in TABLES:
        raise SystemExit(f'restore-table: {kind} is not a table kind (one of {", ".join(TABLES)}). Nothing changed.')
    live_db, live_table = TABLES[kind]
    if table != live_table:
        raise SystemExit(f'restore-table: the {kind} kind holds the table {live_table}, not {table}. Nothing changed.')
    folder = Path(folder)
    snap_file = folder / f'{kind}.sqlite'
    if not snap_file.exists():
        raise SystemExit(f'restore-table: no {snap_file} (a snapshot of {kind}, written by snapshot --reason). Nothing changed.')
    if not live_db.exists():
        raise SystemExit(f'restore-table: the live database {live_db} does not exist. Nothing changed.')
    snap_cols, snap_rows = _table_facts(snap_file, table)
    live_cols, live_rows = _table_facts(live_db, table)
    if set(snap_cols) != set(live_cols):
        raise SystemExit(f'restore-table: the columns differ (snapshot {sorted(snap_cols)}, live {sorted(live_cols)}). Nothing changed.')
    plan = {'kind': kind, 'table': table, 'snapshot': str(snap_file), 'snapshot_rows': snap_rows, 'live': str(live_db),
            'live_rows_now': live_rows, 'columns': len(snap_cols)}
    writes = yes and not dry_run
    print(f'restore-table {"WRITE" if writes else "dry run"}: {kind} ({table})')
    print(f'  snapshot: {snap_file} ({snap_rows:,} rows, {len(snap_cols)} columns)')
    print(f'  live:     {live_db} ({live_rows:,} rows now)')
    print(f'  would:    delete the live {live_rows:,} rows and insert the snapshot\'s {snap_rows:,}, in one transaction, after a'
          f' pre-restore snapshot of the live table')
    if not writes:
        print('  nothing written' + ('' if yes else ' (pass --yes and the coordinator token to restore)'))
        return plan
    why = (why or '').strip()
    if len(why) < SNAPSHOT_MIN_REASON:
        raise SystemExit(f'restore-table needs --why of at least {SNAPSHOT_MIN_REASON} characters. Nothing changed.')
    import coordinator_auth as ca
    ca.require('restore-table')   # exits unless this shell carries this hour's coordinator token
    pre = snapshot(f'restore-table {kind} {table}: the live table before the restore from {folder.name}', [kind], root=root)
    ca.log_action('restore-table', args=f'{kind} {table} from {snap_file}', why=why)
    import sqlite_retry
    db = sqlite_retry.connect(str(live_db), uri=True)   # uri: the snapshot is ATTACHed as a file: URI, read-only
    try:
        db.execute('ATTACH DATABASE ? AS snap', (ro_uri(snap_file),))
        cols = ', '.join(f'"{c}"' for c in snap_cols)
        with db:
            db.execute(f'DELETE FROM main."{table}"')
            db.execute(f'INSERT INTO main."{table}" ({cols}) SELECT {cols} FROM snap."{table}"')
            now = db.execute(f'SELECT COUNT(*) FROM main."{table}"').fetchone()[0]
            if now != snap_rows:
                raise sqlite3.OperationalError(f'restore-table: {now} rows after the insert, the snapshot has {snap_rows}; rolled back')
        db.execute('DETACH DATABASE snap')
    finally:
        db.close()
    plan['pre_restore_snapshot'] = str(pre)
    print(f'  restored: {snap_rows:,} rows; the live table before it is in {pre}')
    return plan


# ---- command line ---------------------------------------------------------------------------------------------------------------

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'snapshot':
        import argparse
        parser = argparse.ArgumentParser(prog='backup_data.py snapshot')
        parser.add_argument('kinds', nargs='*')
        parser.add_argument('--reason', required=True)
        args = parser.parse_args(argv[1:])
        started = time.time()
        folder = snapshot(args.reason, args.kinds or None)
        manifest = json.loads((folder / 'manifest.json').read_text())
        for f in manifest['files']:
            print(f"{f['kind']:<18} {f['bytes'] / 1e6:>10,.1f} MB  {f['seconds']:>7.1f} s  {f['note']}")
        for s in manifest['skipped']:
            print(f"{s['kind']:<18} skipped: {s['reason']}")
        print(f"snapshot: {folder} (manifest.json): {manifest['total_bytes'] / 1e9:.2f} GB in {time.time() - started:.1f} s")
        return 0
    if argv and argv[0] == 'restore-table':
        import argparse
        parser = argparse.ArgumentParser(prog='backup_data.py restore-table')
        parser.add_argument('kind', choices=sorted(TABLES))
        parser.add_argument('--from', dest='folder', required=True, help='the snapshot folder (snapshots/<stamp>)')
        parser.add_argument('--table', required=True)
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--yes', action='store_true', help='write the live table (also needs the coordinator token and --why)')
        parser.add_argument('--why', default='', help='why the table is restored (logged)')
        args = parser.parse_args(argv[1:])
        restore_table(args.kind, Path(args.folder), args.table, yes=args.yes, why=args.why, dry_run=args.dry_run)
        return 0
    kinds = [k for k in argv if k in ALL_KINDS] or list(ALL_KINDS)
    for k in kinds:
        backup(k)
    return 0


if __name__ == '__main__':
    sys.exit(main())
