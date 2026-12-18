"""When may a writer DELETE a sentence the lawsuit / event checkers failed? Only when at least half of its Haiku checks say it does not apply to this organisation, or rests on a source that is not reputable
(2026-12-02: with the owner's rewrite pools, 312 sentences were deleted in an evening, many for a fixable date or attribution, among them the two University of Houston student deaths). Otherwise the writer must
rewrite: say when the source said it, cite the source that does say it, or drop only the unsupported detail. A dead link is not this module's business."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def may_delete(db, sha, cited_hosts=()):
    """True when the sentence has no Haiku checks, or half or more of them reject it as another organisation's or as not reputably sourced. A tracker-only sentence's 'not reputable' answers do not count (the owner's tracker rule)."""
    n, wrong_org, weak = db.execute('SELECT COUNT(*), SUM(applies = 0), SUM(reputable = 0) FROM lawsuit_haiku WHERE sha = ?', (sha,)).fetchone()
    if not n:
        return True
    try:
        t = json.loads((HERE / 'tracker_sites.json').read_text())
        trackers = set(t['layoff']) | set(t['breach']) | set(t.get('pressWire', []))
    except (OSError, ValueError, KeyError):
        trackers = set()
    if cited_hosts and all(h in trackers for h in cited_hosts):
        weak = 0
    return 2 * (wrong_org or 0) >= n or 2 * (weak or 0) >= n


def is_swap(old, new):
    """A "rewrite" that drops the matter and says something else: no citation in common with the old sentence and fewer than two content words (5+ letters) of it (Artivion's ransomware sentence became a review rating)."""
    import re
    cites = lambda s: set(re.findall(r'\d+', ' '.join(re.findall(r'\[[\d, ]+\]', s))))
    words = lambda s: {w[:6] for w in re.findall(r'[^\W\d_]{5,}', s.lower())} - {'accord', 'report', 'page'}
    return bool(new) and not (cites(old) & cites(new)) and len(words(old) & words(new)) < 2


def restore_plan(since, out):
    """The handfix lines that put back every sentence deleted since `since` (epoch seconds) that may_delete would have refused (2026-12-02). Writes OUT and prints counts."""
    import re
    import sqlite3
    import lean_db as L
    import factcheck as F
    import lawsuits as W
    db = sqlite3.connect(f'file:{L.DB}?mode=ro', uri=True, timeout=60)
    sdb = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=60)
    rows = db.execute("SELECT key, field, old FROM cleanup_log WHERE at > ? AND new = ''", (since,)).fetchall()
    lines, kept_deleted, present = [], 0, 0
    for key, field, old in dict.fromkeys(rows):
        cur = F.summaries(sdb, key)
        if old in L.split_sentences(cur.get(field) or ''):
            present += 1
            continue
        src, _ = F.sources_of(sdb, key)
        byn = {int(a.get('n') or 0): a for a in src}
        cited = [byn.get(int(n)) for g in L.CITATION.findall(old) for n in re.findall(r'\d+', g)]
        hosts = {str(a.get('url') or '').split('/')[2].removeprefix('www.') for a in cited if a and '//' in str(a.get('url') or '')}
        sha = W.sha_of(key, field, old)
        if may_delete(db, sha, hosts) or not cited or not cited[0]:
            kept_deleted += 1
            continue
        support = ' '.join(str(cited[0].get('excerpt') or cited[0].get('title') or '').split())[:40]
        lines.append({'key': key, 'field': field, 'lawsuit': True, 'sentence': old, 'support': support})
    Path(out).write_text(json.dumps(lines))
    return {'deleted': len(rows), 'toRestore': len(lines), 'stayDeleted': kept_deleted, 'alreadyBack': present}


if __name__ == '__main__':
    import sys
    print(json.dumps(restore_plan(float(sys.argv[1]), sys.argv[2])))
