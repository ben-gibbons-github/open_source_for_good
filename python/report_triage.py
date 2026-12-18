"""Visitors' reports, pulled from the production server and worked through (the owner, 2026-10-06: "Every 24h... pull down
the new issues in the database, iterate through them, and act on any valid issues you find"). The rules for acting on them
are in agent/REPORTS.md.

    python3 python/report_triage.py pull            # copy production's cache/reports.sqlite here (read-only there)
    python3 python/report_triage.py pull --local    # or the dev server's, for testing
    python3 python/report_triage.py list            # the reports not yet handled, oldest first
    python3 python/report_triage.py pending         # how many wait (scripts/report_reminder.sh)
    python3 python/report_triage.py done 12 --outcome fixed --note "EURES job closed on Oct 3 (its page 404s); hidden"

Reports can hold a reporter's email, so the copy lives in python/data/reports/ (not committed); what was done with each
report goes to agent/reports_ledger.jsonl (ids, outcomes and notes only), which is.
"""
import argparse
import datetime
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COPY_DIR = HERE / 'data' / 'reports'
MIRROR = COPY_DIR / 'reports.sqlite'
LEDGER = HERE.parent / 'agent' / 'reports_ledger.jsonl'
APP = 'job-finder-super'
REMOTE = '/app/server/cache/reports.sqlite'
LOCAL = HERE.parent / 'server' / 'cache' / 'reports.sqlite'
OUTCOMES = ('fixed', 'invalid', 'duplicate', 'feature_request', 'owner', 'no_action')


def ledger():
    """{report id: its last ledger entry}."""
    out = {}
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            if line.strip():
                entry = json.loads(line)
                out[entry['id']] = entry
    return out


def merge(copy):
    """Every report in a pulled copy into the mirror (reports keep production's ids)."""
    COPY_DIR.mkdir(parents=True, exist_ok=True)
    mirror = sqlite3.connect(MIRROR, timeout=60)
    source = sqlite3.connect(f'file:{copy}?mode=ro', uri=True, timeout=60)
    columns = [row[1] for row in source.execute('PRAGMA table_info(reports)')]
    mirror.execute(f"CREATE TABLE IF NOT EXISTS reports ({', '.join(c + (' INTEGER PRIMARY KEY' if c == 'id' else '') for c in columns)})")
    rows = source.execute(f"SELECT {', '.join(columns)} FROM reports").fetchall()
    before = mirror.execute('SELECT COUNT(*) FROM reports').fetchone()[0]
    mirror.executemany(f"INSERT OR IGNORE INTO reports ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", rows)
    mirror.commit()
    after = mirror.execute('SELECT COUNT(*) FROM reports').fetchone()[0]
    return after - before, after


def pull(local=False):
    COPY_DIR.mkdir(parents=True, exist_ok=True)
    copy = COPY_DIR / f"pulled-{datetime.datetime.now():%Y%m%d-%H%M%S}.sqlite"
    if local:
        if not LOCAL.exists():
            sys.exit('The dev server has no reports yet.')
        shutil.copyfile(LOCAL, copy)
    else:
        run = subprocess.run(['fly', 'ssh', 'sftp', 'get', REMOTE, str(copy), '--app', APP], capture_output=True, text=True)
        if run.returncode != 0 or not copy.exists():
            sys.exit(f'fly ssh sftp get failed: {(run.stderr or run.stdout).strip()[-500:]}')
    new, total = merge(copy)
    print(f'{new} new report(s), {total} in all; {len([r for r in reports() if r["id"] not in ledger()])} not yet handled.')


def reports():
    if not MIRROR.exists():
        return []
    db = sqlite3.connect(f'file:{MIRROR}?mode=ro', uri=True, timeout=60)
    db.row_factory = sqlite3.Row
    return [dict(row) for row in db.execute('SELECT * FROM reports ORDER BY id')]


def list_open(show_all=False):
    handled = ledger()
    for report in reports():
        if report['id'] in handled and not show_all:
            continue
        when = datetime.datetime.fromtimestamp(report['created_at_ms'] / 1000, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        print(f"#{report['id']}  {when}  {report['kind']}/{report['category']}"
              + (f"  [{handled[report['id']]['outcome']}]" if report['id'] in handled else ''))
        if report['target_label'] or report['target_key']:
            print(f"    about: {report['target_label']}  ({report['target_key']})")
        print(f"    page: {report['page_url']}")
        print('    ' + report['message'].replace('\n', '\n    '))
        print(f"    reporter: {'gave an email (see the mirror)' if report['contact'] else 'no contact given'}; visitor {report['client_hash'][:8]}")


def pending():
    """The ids of the reports not yet handled."""
    handled = ledger()
    return [r['id'] for r in reports() if r['id'] not in handled]


def done(report_id, outcome, note):
    if outcome not in OUTCOMES:
        sys.exit(f'outcome must be one of {", ".join(OUTCOMES)}')
    if report_id not in {r['id'] for r in reports()}:
        sys.exit(f'no report #{report_id} in the mirror (pull first)')
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    entry = {'id': report_id, 'outcome': outcome, 'note': note, 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
    with LEDGER.open('a') as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
    print(f'#{report_id}: {outcome}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('pull')
    p.add_argument('--local', action='store_true', help="the dev server's reports instead of production's")
    p = sub.add_parser('list')
    p.add_argument('--all', action='store_true', help='handled ones too')
    sub.add_parser('pending', help='how many reports wait, and their ids')
    p = sub.add_parser('done')
    p.add_argument('id', type=int)
    p.add_argument('--outcome', required=True, choices=OUTCOMES)
    p.add_argument('--note', required=True, help='what was checked and done (no reporter details)')
    args = parser.parse_args()
    if args.command == 'pull':
        pull(args.local)
    elif args.command == 'list':
        list_open(args.all)
    elif args.command == 'pending':
        ids = pending()
        print(f"{len(ids)} {' '.join(f'#{i}' for i in ids)}".strip())
    else:
        done(args.id, args.outcome, args.note)
