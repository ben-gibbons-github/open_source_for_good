"""Prints stored evidence items of an employer: `py lean/showsrc.py KEY N,N,N` (KEY with ~ for spaces)."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'rubric'))
import evidence as EV

key = sys.argv[1].replace('~', ' ')
want = {int(x) for x in sys.argv[2].split(',')} if len(sys.argv) > 2 else None
for x in EV.items(key):
    if want is None or int(x.get('n') or 0) in want:
        print(x.get('n'), '|', x.get('domain'), '|', x.get('date'), '|', str(x.get('title'))[:80], '|', ' '.join(str(x.get('excerpt') or x.get('passage') or '').split())[:360])
