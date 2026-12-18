"""CPU-time ledger for the go green optimizer (the owner, 2026-12-03: "make the optimizer piggyback off of existing go green runs for its benchmarking. Have it track cpu time (not clock time) during its runs and
track if its changes are having positive effects ... so that the optimizer isn't running endless go green runs on its own & tying up all the cpu all the time").

No loop, no timer, no thread. Two existing hooks feed it:
  * the audit children the fork server starts for AUDITSTEP (nice 10) append `{at, script, argv, cpu}` to python/lean/work/optbench_spool.jsonl as they exit (CPU = user+sys of the child and of the
    worker processes it waited for);
  * at the end of every go green run, green.check.ts hands this script a payload file: `optbench.py record PAYLOAD.json` folds the spool into one ledger line and trims both files.

Ledger: python/lean/work/optbench_ledger.jsonl is kept as optimizer_bench.jsonl (last 200 lines). Line kinds:
  {"kind":"run", at, runId, rulesHash, codeMarker, load1, idlePct, wallS, nodeCpuS, auditCpuS, totalCpuS, steps:{n:{wallS}}, audits:{"script argv":cpuS}, checks:{name:wallS}}
  {"kind":"note", at, text, codeMarker}      (stamped by `optbench.py note "what I changed"`)

  optbench.py note "what I changed"
  optbench.py compare [--since MARKER_TIME_OR_INDEX] [--n 5]   per audit and total CPU: median of the runs before the last note vs after it, IMPROVED / WORSE / NO CHANGE
  optbench.py record PAYLOAD.json                              (called by green.check.ts)
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / 'work'
LEDGER = WORK / 'optimizer_bench.jsonl'
SPOOL = WORK / 'optbench_spool.jsonl'
KEEP = 200
SPOOL_KEEP = 400
NOISE = 0.10      # a median change under 10 % (and under 0.5 CPU s) is within noise
NOISE_ABS = 0.5


def code_marker():
    """Git-independent marker of the code: a hash of the names, sizes and mtimes of python/lean and python/rubric modules (any edit changes it)."""
    h = hashlib.sha1()
    for d in (HERE, HERE.parent / 'rubric'):
        for p in sorted(d.glob('*.py')):
            try:
                st = p.stat()
                h.update(f'{p.name}:{st.st_size}:{int(st.st_mtime)}\n'.encode())
            except OSError:
                pass
    return h.hexdigest()[:12]


def _read(path):
    try:
        return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    except OSError:
        return []
    except ValueError:
        out = []
        for l in Path(path).read_text().splitlines():
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
        return out


def _write_lines(path, rows, keep):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in rows[-keep:]))
    os.replace(tmp, path)


def spool_cpu(script, argv, cpu, spool=None):
    """Called by an audit child as it exits (dbd.py zygote_main)."""
    p = Path(spool or SPOOL)
    with open(p, 'a') as f:
        f.write(json.dumps({'at': time.time(), 'script': script, 'argv': list(argv), 'cpu': round(cpu, 3)}, separators=(',', ':')) + '\n')


def build_line(payload, spool_rows, now=None):
    """One ledger line from the node payload and the spool rows of this run."""
    started = float(payload.get('startedAt') or 0) / 1000.0
    audits = {}
    for r in spool_rows:
        if started and float(r.get('at') or 0) < started - 1:
            continue
        k = f"{r.get('script')} {' '.join(map(str, r.get('argv') or []))}".strip()
        audits[k] = round(audits.get(k, 0.0) + float(r.get('cpu') or 0), 3)
    node_cpu = round(float(payload.get('nodeCpuS') or 0), 3)
    audit_cpu = round(sum(audits.values()), 3)
    return {'kind': 'run', 'at': now or time.time(), 'runId': payload.get('runId'), 'rulesHash': payload.get('rulesHash'), 'codeMarker': code_marker(),
            'load1': payload.get('load1'), 'idlePct': payload.get('idlePct'), 'wallS': payload.get('wallS'), 'nodeCpuS': node_cpu, 'auditCpuS': audit_cpu,
            'totalCpuS': round(node_cpu + audit_cpu, 3), 'steps': payload.get('steps') or {}, 'audits': audits, 'checks': payload.get('checks') or {}}


def record(payload, ledger=None, spool=None):
    ledger, spool = Path(ledger or LEDGER), Path(spool or SPOOL)
    rows = _read(spool)
    line = build_line(payload, rows)
    _write_lines(ledger, _read(ledger) + [line], KEEP)
    _write_lines(spool, [], SPOOL_KEEP)      # the run's rows are consumed
    return line


def note(text, ledger=None):
    ledger = Path(ledger or LEDGER)
    line = {'kind': 'note', 'at': time.time(), 'text': text, 'codeMarker': code_marker()}
    _write_lines(ledger, _read(ledger) + [line], KEEP)
    return line


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return 0.0 if not n else (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


def verdict(before, after):
    if not before or not after:
        return 'NOT ENOUGH RUNS'
    b, a = _median(before), _median(after)
    d = a - b
    if abs(d) <= max(NOISE * b, NOISE_ABS):
        return 'NO CHANGE (within noise)'
    return 'IMPROVED' if d < 0 else 'WORSE'


def compare(rows, n=5, since=None):
    """(text, summary dict). `since` = a note's index (counted from 1 among the notes) or a unix time; default the LAST note. Runs before = the n runs before it, after = runs after it."""
    runs = [r for r in rows if r.get('kind') == 'run']
    notes = [r for r in rows if r.get('kind') == 'note']
    if since is None:
        if not notes:
            return 'no change marker yet: stamp one with `optbench.py note "what I changed"` after an edit, then compare after the next 2-3 runs.', {}
        mark = notes[-1]
    else:
        s = float(since)
        mark = notes[int(s) - 1] if s < 1e6 and 1 <= int(s) <= len(notes) else {'at': s, 'text': f'time {since}'}
    before = [r for r in runs if r['at'] < mark['at']][-n:]
    after = [r for r in runs if r['at'] >= mark['at']][:n]
    out = [f"change marker: {mark.get('text')!r}; {len(before)} runs before, {len(after)} after"]
    summary = {}
    if len(after) < 2:
        out.append(f'only {len(after)} run(s) since the change: wait for the next existing go green runs (the daemon starts one every 15 minutes); do not start your own.')

    def add(label, b, a):
        v = verdict(b, a)
        summary[label] = v
        if b and a:
            out.append(f'{label}: median CPU {_median(b):.1f}s -> {_median(a):.1f}s  {v}')
    add('TOTAL (node + audits)', [r['totalCpuS'] for r in before], [r['totalCpuS'] for r in after])
    keys = sorted({k for r in before + after for k in (r.get('audits') or {})})
    for k in keys:
        b = [r['audits'][k] for r in before if k in (r.get('audits') or {})]
        a = [r['audits'][k] for r in after if k in (r.get('audits') or {})]
        if b and a:
            add('audit ' + k, b, a)
    lb, la = [r.get('load1') for r in before if r.get('load1') is not None], [r.get('load1') for r in after if r.get('load1') is not None]
    if lb and la and abs(_median(la) - _median(lb)) > max(1.0, 0.5 * _median(lb)):
        out.append(f'NOTE: machine load differed a lot (1-minute load median {_median(lb):.1f} before, {_median(la):.1f} after); CPU seconds are steadier than wall time but cache and contention effects move them: read the verdicts with care.')
    if before and any(r.get('rulesHash') != before[-1].get('rulesHash') for r in after if r.get('rulesHash')):
        out.append('NOTE: the rules file changed between the windows (other checks may differ).')
    out.append('A change that does not lower CPU seconds is reverted or flagged. Single-function CPU probes of what you edited are fine.')
    return '\n'.join(out), summary


def selftest_tests():
    import tempfile
    out = []
    t = lambda name, ok, detail='': out.append((name, bool(ok), str(detail)[:200]))
    tmp = Path(tempfile.mkdtemp(prefix='optb'))
    led, sp = tmp / 'l.jsonl', tmp / 's.jsonl'
    try:
        now = time.time()
        spool_cpu('lean/x.py', ['audit'], 2.5, spool=sp)
        spool_cpu('lean/x.py', ['audit'], 1.0, spool=sp)
        line = record({'startedAt': (now - 30) * 1000, 'runId': 'r1', 'rulesHash': 'h', 'nodeCpuS': 4, 'load1': 1.0, 'idlePct': 50, 'wallS': 30, 'steps': {'1': {'wallS': 3}}, 'checks': {'a': 1.2}}, ledger=led, spool=sp)
        back = _read(led)
        t('optbench: a run line is valid json with total cpu = node + audit children', len(back) == 1 and back[0]['kind'] == 'run' and abs(back[0]['totalCpuS'] - 7.5) < 1e-6 and back[0]['audits'] == {'lean/x.py audit': 3.5} and back[0]['codeMarker'], line)
        t('optbench: the spool is consumed by the run line', _read(sp) == [])
        rows = []
        for i in range(5):
            rows.append({'kind': 'run', 'at': 100 + i, 'totalCpuS': 100.0, 'audits': {'lean/x.py audit': 50.0}})
        rows.append({'kind': 'note', 'at': 200, 'text': 'faster'})
        for i, (tot, au) in enumerate([(70, 20), (72, 21), (71, 20)]):
            rows.append({'kind': 'run', 'at': 300 + i, 'totalCpuS': float(tot), 'audits': {'lean/x.py audit': float(au)}})
        _, s1 = compare(rows)
        t('optbench: compare says IMPROVED when CPU fell', s1.get('TOTAL (node + audits)') == 'IMPROVED' and s1.get('audit lean/x.py audit') == 'IMPROVED', s1)
        _, s2 = compare([dict(r, totalCpuS=(100.0 if r['kind'] == 'run' and r['at'] > 200 else r.get('totalCpuS', 0)), audits={'lean/x.py audit': 50.5 if r.get('at', 0) > 200 else 50.0}) if r['kind'] == 'run' else r for r in rows])
        t('optbench: compare says NO CHANGE within noise', s2.get('TOTAL (node + audits)') == 'NO CHANGE (within noise)' and s2.get('audit lean/x.py audit') == 'NO CHANGE (within noise)', s2)
        _, s3 = compare([dict(r, totalCpuS=150.0, audits={'lean/x.py audit': 90.0}) if r['kind'] == 'run' and r['at'] > 200 else r for r in rows])
        t('optbench: compare says WORSE when CPU rose', s3.get('TOTAL (node + audits)') == 'WORSE', s3)
        n = note('x', ledger=led)
        t('optbench: a note line is stamped', _read(led)[-1]['kind'] == 'note' and n['codeMarker'])
        for i in range(250):
            _write_lines(led, _read(led) + [{'kind': 'run', 'at': i}], KEEP)
        t('optbench: the ledger is trimmed to its cap', len(_read(led)) == KEEP)
    except Exception as e:
        t('optbench is testable', False, e)
    return out


def main(argv):
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == 'record' and len(argv) > 1:
        line = record(json.loads(Path(argv[1]).read_text()))
        print(f"recorded: total CPU {line['totalCpuS']}s (node {line['nodeCpuS']}s, audit children {line['auditCpuS']}s), wall {line['wallS']}s, load {line['load1']}")
        return 0
    if cmd == 'note' and len(argv) > 1:
        print('stamped:', note(' '.join(argv[1:]))['codeMarker'])
        return 0
    if cmd == 'compare':
        since, n = None, 5
        if '--since' in argv:
            since = argv[argv.index('--since') + 1]
        if '--n' in argv:
            n = int(argv[argv.index('--n') + 1])
        text, _ = compare(_read(LEDGER), n=n, since=since)
        print(text)
        return 0
    print('usage: optbench.py record PAYLOAD | note TEXT | compare [--since N|TIME] [--n 5]')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
