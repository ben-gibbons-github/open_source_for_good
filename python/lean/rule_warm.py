"""Fills the rule-hit cache (work/rule_hits.sqlite, used by rule_book.hits) for every published sentence, in parallel: `python3 python/lean/rule_warm.py [workers]`.
The cache makes cleanup.py plan / status take minutes instead of hours; a lost cache is rebuilt here (2026-11-14, after the janitor deleted it once)."""
import multiprocessing as mp
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def work(chunk):
    import rule_book as RB
    for s in chunk:
        RB.hits(s)
    return len(chunk)


def main():
    import rule_book as RB
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    seen, chunks, cur = set(), [], []
    for _k, _f, x in RB.sentences():
        if x in seen:
            continue
        seen.add(x)
        cur.append(x)
        if len(cur) >= 400:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    print(f'{len(seen)} distinct sentences in {len(chunks)} chunks', flush=True)
    done = 0
    with mp.get_context('spawn').Pool(workers) as pool:
        for n in pool.imap_unordered(work, chunks):
            done += n
            if done % 20000 < 400:
                print(f'{done}/{len(seen)}', flush=True)
    print('done', done, flush=True)


if __name__ == '__main__':
    main()
