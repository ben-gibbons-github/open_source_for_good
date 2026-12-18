"""A per-sentence memory of the cleanup scan's PURE TEXT predicates (optimize go green, 2026-12-05): the scan (scanrun.py cleanup, every 5 minutes) spent about 70 of its 95 CPU seconds testing the same
~420,000 sentences against the same regular expressions, run after run.

Only predicates that are a function of the sentence alone (plus code and rules) go in here; everything that reads the employer, the sources, the dead links or the checkers' verdicts is computed every time.
The memory is keyed on a fingerprint of the LOADED code and data the predicates reach: their byte code and constants, and, followed recursively through python/lean and python/rubric, every global, module
attribute and locally imported module they name (regular expressions by pattern and flags, the whole rule book, the confirmed-sentence set), plus the Python version. The loaded objects are hashed, not the
files on disk: a fork of a daemon that loaded older code can never file its results under newer code. Any change empties the memory. A failing predicate stores nothing (the caller computes directly, as
before). One file per memory in scan_cache (git-ignored); it holds sentence digests and bits only, no employer and no text.
"""
import hashlib
import importlib
import os
import pickle
import re
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = HERE / 'scan_cache'
OURS = str(HERE.parent) + os.sep


def _ours(mod):
    return str(getattr(mod, '__file__', '') or '').startswith(OURS)


def fingerprint(fns):
    """A digest of everything the functions `fns` reach in our own code and data."""
    h = hashlib.sha256()
    h.update(sys.version.encode())
    seen = set()

    def put(*parts):
        for p in parts:
            b = p if isinstance(p, bytes) else str(p).encode('utf-8', 'replace')
            h.update(b'%d:' % len(b))
            h.update(b)

    def code(c, globs):
        put('code', c.co_code, c.co_names, c.co_varnames, c.co_freevars)
        for k in c.co_consts:
            if isinstance(k, types.CodeType):
                code(k, globs)
            else:
                val(k, ())
        mods = []
        for n in c.co_names:
            if n in globs:
                put('global', n)
                val(globs[n], c.co_names)
            elif (HERE / f'{n}.py').exists():      # imported inside the function
                mods.append(importlib.import_module(n))
        for m in mods:
            val(m, c.co_names)

    def val(v, names):
        if v is None or isinstance(v, (bool, int, float, str, bytes)):
            put(type(v).__name__, repr(v))
        elif isinstance(v, re.Pattern):
            put('re', v.pattern, v.flags)
        elif isinstance(v, (tuple, list)):
            put('seq', len(v))
            for x in v:
                val(x, names)
        elif isinstance(v, (set, frozenset)):
            put('set', *sorted(map(repr, v)))
        elif isinstance(v, dict):
            put('dict', len(v))
            for k in sorted(v, key=repr):
                put(repr(k))
                val(v[k], names)
        elif isinstance(v, types.FunctionType):
            if v.__code__.co_filename.startswith(OURS):
                if id(v) not in seen:
                    seen.add(id(v))
                    code(v.__code__, v.__globals__)
            else:
                put('extfn', v.__qualname__)
        elif isinstance(v, types.ModuleType):
            put('module', v.__name__)
            if _ours(v):
                for n in names:
                    x = v.__dict__.get(n)
                    if n in v.__dict__:
                        put('attr', n)
                        val(x, names)
        elif isinstance(v, Path):
            put('path', v)
        else:
            put('object', type(v).__name__)

    for f in fns:
        val(f, ())
    return h.hexdigest()


class Memo:
    """One dictionary of sentence digest -> result bits for several groups of predicates. Each group has its own fingerprint: when one changes (a rule added to the rule book), only that group is
    computed again for the remembered sentences."""

    def __init__(self, name, *groups):
        """groups: each ((name, function of a sentence -> truth value), ...)."""
        self.groups = []      # (functions' bit mask, ((bit, function), ...))
        self.names = []
        for g in groups:
            fs = tuple((1 << (len(self.names) + i), f) for i, (_n, f) in enumerate(g))
            self.names += [n for n, _f in g]
            self.groups.append((sum(b for b, _f in fs), fs))
        self.path = DIR / f'textmemo_{name}.pkl'
        self.sigs = self._signatures()
        self.stale = self.groups      # the groups whose remembered bits are no longer valid
        self.old = {}
        try:
            d = pickle.loads(self.path.read_bytes())
            if d['names'] == self.names:
                self.stale = [g for g, a, b in zip(self.groups, d['sigs'], self.sigs) if a != b]
                if len(self.stale) < len(self.groups):
                    self.old = d['bits']
        except Exception:
            pass
        self.seen = {}
        self.computed = 0
        self._views = {}

    def _signatures(self):
        return [fingerprint([f for _b, f in fs]) for _m, fs in self.groups]

    def get(self, sentence):
        """{predicate name: bool} for the sentence, or None when a predicate failed on it (nothing is remembered; the caller computes directly)."""
        k = hashlib.blake2b(sentence.encode('utf-8', 'surrogatepass'), digest_size=16).digest()
        bits = self.seen.get(k)
        if bits is None:
            bits = self.old.pop(k, None)      # moved, not copied: one entry per sentence in memory
            todo = self.groups if bits is None else self.stale
            if todo:
                try:
                    bits = bits or 0
                    for mask, fs in todo:
                        bits &= ~mask
                        for b, f in fs:
                            if f(sentence):
                                bits |= b
                except Exception:
                    return None
                self.computed += 1
            self.seen[k] = bits
        v = self._views.get(bits)
        if v is None:
            v = self._views[bits] = {n: bool(bits >> i & 1) for i, n in enumerate(self.names)}
        return v

    def save(self):
        """Keeps the sentences seen in this run. Nothing is written when nothing changed, or when the code or rules changed while the run was going."""
        try:
            if not self.computed and not self.old and not self.stale:
                return
            if self._signatures() != self.sigs:
                return
            DIR.mkdir(exist_ok=True)
            tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_bytes(pickle.dumps({'names': self.names, 'sigs': self.sigs, 'bits': self.seen}, protocol=pickle.HIGHEST_PROTOCOL))
            os.replace(tmp, self.path)
        except Exception:
            pass
