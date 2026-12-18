"""Clears agent logs nobody needs any more (2026-10-31, the owner: "we should be clearing agent logs out when we don't need them anymore").

    python3 python/prune_agent_logs.py [--hours 0.25] [--dry-run]

Why: every workflow agent leaves a transcript; ~25,000 of them reached 28 GB in a day and filled the disk, which risks the SQLite
files. What goes, once older than its limit (by modification time, so a running agent's file is never touched):
  - subagent transcripts and their .meta.json: ~/.claude/projects/<this repo>/*/subagents/**/agent-*   (HOURS, default 0.25 = 15 minutes since 2026-11-04; was 12)
  - the harness's saved tool outputs: .../*/tool-results/*                                          (2 x HOURS)
  - the pipeline's working copies of answers and packets: /tmp/jsfg-hand-answers/*                    (4 x HOURS)
  - the held-answer review reports `ai_batch.py review` writes: server/cache/ai_batch/review/review-*.md  (2 x HOURS)
What stays: every run's journal.jsonl (a resumed workflow and each agent's recorded result come from it), the main session
transcript, and anything newer than its limit. Under DISK_PRESSURE_GB (30) free, HOURS drops to PRESSURE_HOURS (1 hour).
The daemon runs this hourly (daemon.py janitor); the result is appended to server/cache/prune.log."""
import argparse
import os
import re
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROJECTS = Path.home() / '.claude' / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(REPO))
WORK_COPIES = Path('/tmp/jsfg-hand-answers')
# 2026-11-04 (the owner: "I think the disk space is all agent logs"): every `ai_batch.py review` run, by a reviewer or by hand, writes a
# report of the held answers here (74,033 of them, 3.6 GB); they are made again from the database on the next run.
REVIEW_REPORTS = REPO / 'server' / 'cache' / 'ai_batch' / 'review'
HOURS = 0.25   # 2026-11-04 (the owner: "reduce the logs cutoff to 15 minutes"); was 12
DISK_PRESSURE_GB = 30
PRESSURE_HOURS = 1   # 2026-10-31 (the owner): under DISK_PRESSURE_GB free, anything older than one hour goes


def _old_files(root: Path, pattern: str, cutoff: float):
    if not root.exists():
        return
    for path in root.glob(pattern):
        try:
            if path.is_file() and not path.is_symlink() and path.stat().st_mtime < cutoff:
                yield path
        except OSError:
            continue


def prune(hours: float = HOURS, dry_run: bool = False, now: float | None = None, projects: Path | None = None,
          work_copies: Path | None = None, review_reports: Path | None = None) -> dict:
    """Deletes (or, with dry_run, only counts) the old files described above; returns {'hours', 'files', 'bytes', 'by': {...}}."""
    now = time.time() if now is None else now
    projects = PROJECTS if projects is None else projects
    work_copies = WORK_COPIES if work_copies is None else work_copies
    review_reports = REVIEW_REPORTS if review_reports is None else review_reports
    try:
        if shutil.disk_usage(projects if projects.exists() else REPO).free < DISK_PRESSURE_GB * 1024 ** 3:
            hours = min(hours, PRESSURE_HOURS)
    except OSError:
        pass
    plan = [('transcripts', projects, '*/subagents/**/agent-*', hours), ('tool-results', projects, '*/tool-results/*', hours * 2),
            ('work-copies', work_copies, '**/*', hours * 4), ('review-reports', review_reports, 'review-*.md', hours * 2)]
    result = {'hours': hours, 'files': 0, 'bytes': 0, 'by': {}}
    for name, root, pattern, limit in plan:
        files = size = 0
        for path in _old_files(root, pattern, now - limit * 3600):
            if path.name == 'journal.jsonl':
                continue
            try:
                n = path.stat().st_size
                if not dry_run:
                    path.unlink()
                files, size = files + 1, size + n
            except OSError:
                continue
        result['by'][name] = {'files': files, 'bytes': size}
        result['files'] += files
        result['bytes'] += size
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--hours', type=float, default=HOURS)
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    r = prune(a.hours, a.dry_run)
    print(('would clear' if a.dry_run else 'cleared'), f"{r['files']} files, {r['bytes'] / 1e9:.2f} GB (limit {r['hours']:g} h):",
          {k: f"{v['files']} files {v['bytes'] / 1e9:.2f} GB" for k, v in r['by'].items()})
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
