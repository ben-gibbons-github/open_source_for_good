"""What the keys in a file (one per line) are still pending (vet.pending_rewrite), counted by reason: why the regrade claim skips them.
    bash python/lean/dbc.sh py lean/pend_summary.py KEYS_FILE"""
import sys
from collections import Counter
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'rubric'))
import vet
keys = [l.strip() for l in open(sys.argv[1]) if l.strip()]
c = Counter(); ex = {}
for k in keys:
    try:
        r = vet.pending_rewrite(k)
    except Exception as e:
        r = ['ERR ' + str(e)[:60]]
    key = '; '.join(sorted(set(str(x)[:60] for x in (r or ['none']))))
    c[key] += 1; ex.setdefault(key, k)
for k, n in c.most_common(8):
    print(n, k, '|', ex[k])
