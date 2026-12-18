"""Speed only (optimize go green, 2026-12-03): a chunk memo's code key from only the code its row function can reach.

chunkmemo.run hashes whole files, so any edit to a big module (lawsuit_rules.py ...) re-audited every employer even when the edit touched a function the row function never calls. `signature(path, roots, tag)` keeps the
top-level statements of `path` that the root functions reach by NAME (transitive closure over module-level names), plus every statement that defines no name (imports, if / try blocks, bare calls: always kept), dumps them
as an AST (comments and formatting do not count) and writes that text to work/sig_<tag>.txt (rewritten only when it changes); the returned path goes in chunkmemo's code_files in place of the whole file. A rule the row
function can reach, or any constant / pattern it uses, still changes the key, so an edit that could change a decision still re-audits everything. Decisions are identical; only edits that cannot reach the row function stop invalidating."""
import ast
import hashlib
import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _defined(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
    if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        return [n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)]
    return []


def _is_main_guard(n):
    return isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Name) and n.test.left.id == '__name__'


def _text(path, roots):
    tree = ast.parse(Path(path).read_text())
    nodes = tree.body
    by_name, always = {}, []
    for i, n in enumerate(nodes):
        if _is_main_guard(n):
            continue      # the command-line block never runs when the module is imported by the daemon's forked workers
        names = _defined(n)
        if not names:
            always.append(i)
        for nm in names:
            by_name.setdefault(nm, []).append(i)      # a name assigned twice keeps every statement that sets it
    keep, todo = set(always), list(roots)
    seen = set()
    while todo:
        nm = todo.pop()
        if nm in seen:
            continue
        seen.add(nm)
        for i in by_name.get(nm, []):
            keep.add(i)
    # transitive closure: every name any kept statement mentions
    done = set()
    while True:
        new = [i for i in keep if i not in done]
        if not new:
            break
        for i in new:
            done.add(i)
            for n in ast.walk(nodes[i]):
                if isinstance(n, ast.Name) and n.id in by_name:
                    for j in by_name[n.id]:
                        keep.add(j)
                elif isinstance(n, ast.Attribute) and n.attr in by_name and False:
                    pass
    for r in roots:
        if r not in by_name:
            raise KeyError(r)
    # a root name that the module also assigns by string lookups (globals()) is not tracked: such a module is not signed
    return '\n'.join(ast.dump(nodes[i]) for i in sorted(keep)) + '\n'


def signature(path, roots, tag):
    """Path of the signature file for chunkmemo's code_files; on any failure the whole file is returned (the old, wider key)."""
    try:
        src = Path(path).read_text()
        if 'globals()' in src or 'getattr(sys.modules' in src:
            return str(path)
        text = _text(path, roots)
        p = HERE / 'work' / f'sig_{tag}.txt'
        try:
            if p.read_text() != text:
                p.write_text(text)
        except OSError:
            p.parent.mkdir(exist_ok=True)
            p.write_text(text)
        return str(p)
    except Exception:
        return str(path)


_DYNAMIC = re.compile(r'globals\(\)|getattr\(sys\.modules|importlib|(?<![\w.])(?:exec|eval)\(|sys\.modules\[')
_DIRS = (HERE, HERE.parent / 'rubric', HERE.parent)
_DATA_EXT = ('.json', '.txt', '.tsv')
_DATA_SKIP = ('rule_book.json', 'flag_confirmed.json')      # change all day (rules are added, reviewers confirm sentences): their consumers key on them themselves (style_rules._rb_digest, rule_book's own prefix cache and chunk context, the sweep's layers)


def _modfile(name):
    if name in ('codesig', 'chunkmemo'):
        return None      # the key machinery itself is not part of what a row function computes (chunkmemo hashes itself whole)
    if not name or name.split('.')[0] != name:
        return None
    if name in _OPAQUE:
        return None      # round 23: a module the caller keys on its own (plugmemo) is not part of this key
    for d in _DIRS:
        p = d / (name + '.py')
        if p.exists():
            return p
    return None


def _imports(tree):
    """alias -> {module file}, name -> {(module file, original name)}, star modules: from EVERY import statement in the file, nested ones included (a union: a shadowed alias only widens the reach)."""
    mods, names, star = {}, {}, set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                f = _modfile(a.name)
                if f:
                    mods.setdefault(a.asname or a.name, set()).add(f)
        elif isinstance(n, ast.ImportFrom) and n.level == 0:
            f = _modfile(n.module)
            if not f:
                continue
            for a in n.names:
                if a.name == '*':
                    star.add(f)
                else:
                    names.setdefault(a.asname or a.name, set()).add((f, a.name))
                    mods.setdefault(a.asname or a.name, set()).add(f)      # `from x import y` may bind a submodule-like name: also treat y.attr as reaching nothing extra (y is looked up in names)
    return mods, names, star


_WHY = []
_LASTDEPS = []


_OPAQUE = set()


def deep(path, roots, tag, opaque=()):
    """deep() with `opaque`: module names (no .py) that are NOT followed (their code is keyed separately by the caller)."""
    global _OPAQUE
    _OPAQUE = set(opaque)
    try:
        return _deep(path, roots, tag)
    finally:
        _OPAQUE = set()


def _deep_raw(path, roots, tag):
    """Cross-module version of signature(): the statements the root functions of `path` reach by name, and, through `alias.attr` and `from m import name`, the statements they reach in the lean/ and rubric/ modules they import (a module imported at the top of a reached module keeps its always-run statements). A module with dynamic features (globals(), importlib, exec ...), a star import, or an attribute that is not a top-level name is hashed whole. Returns the signature file path, or None on any failure (the caller then hashes whole files as before)."""
    try:
        todo = [(Path(path).resolve(), r) for r in roots]
        info, seen, whole = {}, set(), set()

        def load(p):
            if p not in info:
                src = p.read_text()
                tree = ast.parse(src)
                by_name, always = {}, []
                for i, n in enumerate(tree.body):
                    if _is_main_guard(n):
                        continue
                    nm = _defined(n)
                    if not nm:
                        always.append(i)
                    for x in nm:
                        by_name.setdefault(x, []).append(i)
                info[p] = (src, tree, by_name, always, _imports(tree), set(always))
                for i in always:
                    scan(p, tree.body[i])
            return info[p]

        def base(p, node):
            """The module files an expression (a name or an attribute chain) can denote."""
            if isinstance(node, ast.Name):
                return set(info[p][4][0].get(node.id, ()))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "__import__" and node.args and isinstance(node.args[0], ast.Constant):
                f = _modfile(node.args[0].value)
                return {f} if f else set()
            if isinstance(node, ast.Attribute):
                out = set()
                for f in base(p, node.value):
                    if f == p:
                        continue
                    load(f)
                    fi = info[f]
                    if node.attr in fi[2]:
                        continue      # a class / function / constant: what follows is an attribute of an object
                    out |= set(fi[4][0].get(node.attr, ()))
                return out
            return set()

        def scan(p, node):
            src, tree, by_name, always, (mods, names, star), keep = info[p]
            # a dynamic feature (globals(), importlib, exec, a computed __import__ ...) makes the module count whole only when a statement the key KEEPS holds it (speed only, 2026-12-03: it was any statement of the file, so a selftest's globals() in vet.py made every edit of vet.py move the key)
            if any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "__import__" and not (c.args and isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str)) for c in ast.walk(node)):
                whole.add(p)
                _WHY.append((p.name, "dynamic __import__"))
            _seg = ast.get_source_segment(src, node) or ""
            if _DYNAMIC.search(_seg):
                _WHY.append((p.name, "dynamic:" + _DYNAMIC.search(_seg).group(0)))
                whole.add(p)
            for n in ast.walk(node):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "__import__" and n.args and isinstance(n.args[0], ast.Constant):
                    f = _modfile(n.args[0].value)
                    if f and f != p:
                        load(f)
                elif isinstance(n, ast.Name):
                    if n.id in by_name:
                        todo.append((p, n.id))
                    for (f, orig) in names.get(n.id, ()):
                        todo.append((f, orig))
                    for f in mods.get(n.id, ()):
                        if f != p:
                            load(f)      # a reached module's own top-level code runs on import
                elif isinstance(n, ast.Attribute):
                    _cands = [f for f in base(p, n.value) if f != p]
                    for f in _cands:
                        load(f)
                    # an alias bound to different modules in different functions (W = lawsuits here, W = whatitdoes there): an attribute one candidate defines is that candidate's; it makes the others whole only when NO candidate resolves it (speed only, 2026-12-03)
                    _res = [f for f in _cands if n.attr in info[f][2] or n.attr in info[f][4][1] or n.attr in info[f][4][0]]
                    for f in _cands:
                        fi = info[f]
                        if _res and f not in _res and not (n.attr.startswith("__") and n.attr.endswith("__")):
                            continue
                        if n.attr.startswith("__") and n.attr.endswith("__"):
                            continue      # __file__, __name__ ...
                        if n.attr in fi[2]:
                            todo.append((f, n.attr))
                        elif n.attr in fi[4][1]:      # a name the module imports from another (re-exported)
                            for (f2, o2) in fi[4][1][n.attr]:
                                load(f2)
                                todo.append((f2, o2))
                        elif n.attr in fi[4][0]:      # a module the module imports (L.R.sha: R is a module)
                            for f2 in fi[4][0][n.attr]:
                                load(f2)
                        else:
                            whole.add(f)      # an attribute that is no top-level name nor import of that module: the whole module counts
                            _WHY.append((f.name, n.attr))
            for f in star:
                whole.add(f)
                load(f)

        kept = {}
        while todo:
            p, nm = todo.pop()
            if (p, nm) in seen:
                continue
            seen.add((p, nm))
            if p not in info:
                load(p)
            src, tree, by_name, always, imps, keep = info[p]
            if nm not in by_name:
                if p == Path(path).resolve():
                    raise KeyError(nm)
                whole.add(p)
                continue
            for i in by_name[nm]:
                if i not in keep:
                    keep.add(i)
                    scan(p, tree.body[i])
        text = []
        data = set()
        for p in sorted(info, key=str):
            src, tree, by_name, always, imps, keep = info[p]
            if p in whole:
                text.append(f'## {p.name} WHOLE\n' + src)
                nodes = [tree]
            else:
                text.append(f'## {p.name}\n' + '\n'.join(ast.dump(tree.body[i]) for i in sorted(keep)))
                nodes = [tree.body[i] for i in sorted(keep)]
            for nd in nodes:      # round 24 (correctness): a rule's DATA file (tracker_sites.json, lawsuit_terms.json ...) named in a kept statement is part of what the row function computes; the key held only the code, so an edit of the data left a stale memo
                for c in ast.walk(nd):
                    if isinstance(c, ast.Constant) and isinstance(c.value, str) and 4 < len(c.value) < 80 and c.value.endswith(_DATA_EXT) and '/' not in c.value and c.value not in _DATA_SKIP:
                        data.add(c.value)
        for nm in sorted(data):
            for d in _DIRS:
                try:
                    f = d / nm
                    if f.is_file():
                        text.append(f'## DATA {nm} {hashlib.sha1(f.read_bytes()).hexdigest()}')
                        break
                except OSError:
                    pass
        text = '\n'.join(text) + '\n'
        _LASTDEPS[:] = [str(x) for x in info] + [str(d / nm) for nm in sorted(data) for d in _DIRS]
        p = HERE / 'work' / f'sig_deep_{tag}.txt'
        try:
            if p.read_text() != text:
                p.write_text(text)
        except OSError:
            p.parent.mkdir(exist_ok=True)
            p.write_text(text)
        return str(p)
    except Exception:
        return None


def _stamp(p):
    """(mtime, size) of a file. A directory matters only for WHICH modules exist in it (how an import resolves; data files are stamped one by one), so its stamp is the sorted names of its .py files: its mtime moved on every
    database -wal file, temp file or atomic write in python/lean, which threw every remembered signature away (speed only, 2026-12-04)."""
    try:
        if os.path.isdir(p):
            return ['dir', hashlib.sha1('\n'.join(sorted(n for n in os.listdir(p) if n.endswith('.py'))).encode()).hexdigest()]
        st = os.stat(p)
        return [st.st_mtime_ns, st.st_size]
    except OSError:
        return None


def _deep(path, roots, tag):
    """Speed only (optimize go green, 2026-12-04): the same answer as _deep_raw without parsing every module again. A run's result is remembered in work/sigmemo_<tag>.json with the (mtime, size) of every file it read (the modules, the data files it hashed or looked for in each directory), of the three directories (a new or removed module file changes how an import resolves), of this file and of the signature file it wrote; while every stamp is unchanged the signature path is returned at once. Any doubt recomputes."""
    try:
        key = repr((str(Path(path).resolve()), sorted(roots), sorted(_OPAQUE), [str(d) for d in _DIRS]))
        mp = HERE / 'work' / f'sigmemo_{tag}.json'
        out = str(HERE / 'work' / f'sig_deep_{tag}.txt')
        try:
            m = json.loads(mp.read_text())
            if m.get('key') == key and m.get('out') == out and all(_stamp(f) == st for f, st in m['stamps'].items()):
                return out
        except Exception:
            pass
        del _LASTDEPS[:]
        res = _deep_raw(path, roots, tag)
        if res == out and _LASTDEPS:
            files = set(_LASTDEPS) | {str(d) for d in _DIRS} | {__file__, out}
            tmp = mp.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps({'key': key, 'out': out, 'stamps': {f: _stamp(f) for f in files}}))
            os.replace(tmp, mp)
        return res
    except Exception:
        return _deep_raw(path, roots, tag)


def _selftest():
    """`bash python/lean/dbc.sh py lean/codesig.py selftest`: the key moves when reachable code moves and stays when unreachable code moves."""
    import hashlib
    import lean_db  # noqa: F401  (path check)
    src = (HERE / 'lawsuit_rules.py').read_text()

    def sig(s, roots):
        tmp = HERE / 'work' / '_codesig_test.py'
        tmp.write_text(s)
        try:
            return hashlib.sha1(_text(tmp, roots).encode()).hexdigest()
        finally:
            tmp.unlink()

    base = sig(src, ['_lr_one'])
    checks = [
        ('comment edit', src.replace('def english(text):', '# a comment\ndef english(text):', 1), False),
        ('reachable function body (individual_caption)', src.replace('def individual_caption(bare):', 'def individual_caption(bare):\n    _x = 1', 1), True),
        ('reachable constant (MONTH)', src.replace('MONTH = re.compile(r', 'MONTH = re.compile(r"x"); MONTH2 = re.compile(r', 1), True),
        ('reachable via two hops (fidelity_for -> compare)', src.replace('def compare(sent, src, bare=', 'def compare(sent, src, bare=', 1).replace('def decompose(text, narrow=True, employer_name=None):', 'def decompose(text, narrow=True, employer_name=None):\n    _y = 1', 1), True),
        ('audit-only function (audit)', src.replace('def audit(scan_first=True):', 'def audit(scan_first=True):\n    _z = 1', 1), False),
        ('audit-only function (fix)', src.replace('def fix(budget_s=600):', 'def fix(budget_s=600):\n    _z = 1', 1), False),
        ('negative_audit (not reached by _lr_one)', src.replace('def negative_audit():', 'def negative_audit():\n    _z = 1', 1), False),
    ]
    bad = 0
    for name, s, must_change in checks:
        assert s != src, name
        changed = sig(s, ['_lr_one']) != base
        ok = changed == must_change
        bad += not ok
        print(('ok   ' if ok else 'FAIL ') + name + f' (key {"moved" if changed else "kept"})')
    print('negative_fidelity root _nf_one reaches rules_for:', sig(src.replace('def individual_caption(bare):', 'def individual_caption(bare):\n    _x = 1', 1), ['_nf_one']) != sig(src, ['_nf_one']))
    # cross-module reach (deep): an edit to a function the row function never reaches in ANOTHER module keeps the key, a reached one moves it
    import hashlib as _h
    w = HERE / "work"
    A = "import _cs_b as B\nimport _cs_c\n\ndef row(x):\n    return B.used(x) + _cs_c.f(x)\n\ndef other():\n    return B.unused()\n"
    Bsrc = "def helper(x):\n    return x + 1\n\ndef used(x):\n    return helper(x)\n\ndef unused():\n    return 0\n"
    Csrc = "def f(x):\n    return x\n"
    _DIRS_OLD = _DIRS
    try:
        globals()["_DIRS"] = (w,) + _DIRS
        def dk(a, b, c):
            (w / "_cs_a.py").write_text(a)
            (w / "_cs_b.py").write_text(b)
            (w / "_cs_c.py").write_text(c)
            r = deep(w / "_cs_a.py", ["row"], "selftest")
            return _h.sha1(Path(r).read_text().encode()).hexdigest() if r else None
        base = dk(A, Bsrc, Csrc)
        for name, args, must in (("unreached function in another module", (A, Bsrc.replace("return 0", "return 5"), Csrc), False), ("reached helper in another module", (A, Bsrc.replace("x + 1", "x + 2"), Csrc), True), ("comment in another module", (A, "# c\n" + Bsrc, Csrc), False), ("unreached function of the caller", (A.replace("return B.unused()", "return 9"), Bsrc, Csrc), False), ("reached function of a second module", (A, Bsrc, Csrc.replace("return x", "return x + 1")), True)):
            changed = dk(*args) != base
            ok = base is not None and changed == must
            bad += not ok
            print(("ok   " if ok else "FAIL ") + "deep: " + name + f" (key {'moved' if changed else 'kept'})")
        def dko(a, b, c):      # round 23: with a module held opaque, an edit to it keeps the key; an edit to a module that is not opaque still moves it
            (w / "_cs_a.py").write_text(a)
            (w / "_cs_b.py").write_text(b)
            (w / "_cs_c.py").write_text(c)
            r = deep(w / "_cs_a.py", ["row"], "selftest_o", opaque=("_cs_c",))
            return _h.sha1(Path(r).read_text().encode()).hexdigest() if r else None
        bo = dko(A, Bsrc, Csrc)
        for name, args, must in (("opaque module edited", (A, Bsrc, Csrc.replace("return x", "return x + 9")), False), ("non-opaque reached module edited", (A, Bsrc.replace("x + 1", "x + 2"), Csrc), True)):
            changed = dko(*args) != bo
            ok = bo is not None and changed == must
            bad += not ok
            print(("ok   " if ok else "FAIL ") + "deep opaque: " + name + f" (key {'moved' if changed else 'kept'})")
        # round 24: the data file a reached statement names is part of the key (an edit moves it); the volatile rule book is skipped on purpose (its consumers key on it)
        D = "import json\nfrom pathlib import Path\nHERE = Path(__file__).parent\n\ndef row(x):\n    return json.loads((HERE / '_cs_data.json').read_text()), (HERE / 'rule_book.json')\n\ndef other():\n    return '_cs_unread.json'\n"
        def dd(data):
            (w / "_cs_a.py").write_text(D)
            (w / "_cs_data.json").write_text(data)
            r = deep(w / "_cs_a.py", ["row"], "selftest_d")
            return _h.sha1(Path(r).read_text().encode()).hexdigest() if r else None
        b0 = dd('{"a": 1}')
        for name, data, must in (("data file read by a reached statement edited", '{"a": 2}', True), ("data file unchanged", '{"a": 1}', False)):
            changed = dd(data) != b0
            ok = b0 is not None and changed == must
            bad += not ok
            print(("ok   " if ok else "FAIL ") + "deep data: " + name + f" (key {'moved' if changed else 'kept'})")
        (w / "_cs_a.py").write_text(D)
        sp = deep(w / "_cs_a.py", ["row"], "selftest_d")
        ok = '## DATA _cs_data.json' in Path(sp).read_text() and 'rule_book.json' not in Path(sp).read_text().split('## DATA')[-1] and '_cs_unread' not in Path(sp).read_text().split('## DATA')[-1]
        bad += not ok
        print(("ok   " if ok else "FAIL ") + "deep data: only data files named by reached statements are hashed, never the rule book")
    finally:
        globals()["_DIRS"] = _DIRS_OLD
        (w / "_cs_data.json").unlink(missing_ok=True)
        for n in ("_cs_a", "_cs_b", "_cs_c"):
            (w / (n + ".py")).unlink(missing_ok=True)
    print('selftest', 'FAILED' if bad else 'passed')
    return bad


if __name__ == '__main__':
    import sys
    if sys.argv[1:2] == ['plugequal']:      # `py lean/codesig.py plugequal N [SKIP]`: style_rules._one vs _one_layered (plugmemo.py) on N stored employers: identical findings cold and warm
        import plugmemo
        sys.argv = [sys.argv[0], 'equal'] + sys.argv[2:]
        sys.path.insert(0, str(HERE.parent / 'rubric'))
        plugmemo._equal(int(sys.argv[2]) if len(sys.argv) > 2 else 300)
        raise SystemExit(0)
    if sys.argv[1:2] == ['datafiles']:      # `py lean/codesig.py datafiles`: the data files each audit's code key now includes (round 24)
        import plugmemo
        sys.path.insert(0, str(HERE.parent / 'rubric'))
        sys.path.insert(0, str(HERE))
        jobs = {'style_core': (str(HERE / 'style_rules.py'), ['_one', '_one_layered'])}
        for tag, specs in plugmemo.PLUGS.items():
            for f, roots in specs:
                jobs[f'plug_{tag}:{f}'] = (str(HERE / f), roots)
        jobs['lawsuit_scan'] = (str(HERE / 'lawsuits.py'), ['_scan_row'])
        jobs['rule_book'] = (str(HERE / 'rule_book.py'), ['_rb_row'])
        jobs['dropped_queue'] = (str(HERE / 'dropped_queue.py'), ['rules_firing', '_firing_layered', '_sweep_chunk'])
        for name, (pth, roots) in jobs.items():
            sp = deep(pth, roots, 'datafiles_' + name.replace(':', '_').replace('.', '_').replace('queue', 'dq'))
            lines = [l.split()[2] for l in Path(sp).read_text().splitlines() if l.startswith('## DATA ')] if sp else None
            print(name, lines)
        sys.exit(0)
    if sys.argv[1:2] == ['rowprofile']:      # `py lean/codesig.py rowprofile MODULE FUNC N [OFFSET]`: cProfile of a chunk-memo audit's row function on N stored employers (read only; MODULE impact_coverage FUNC _ic_one ... builds the rows the audit builds)
        import cProfile
        import pstats
        import sqlite3
        import time
        sys.path.insert(0, str(HERE))
        sys.path.insert(0, str(HERE.parent / 'rubric'))
        import importlib
        import lean_db as L
        mod = importlib.import_module(sys.argv[2])
        fn = getattr(mod, sys.argv[3])
        n, off = int(sys.argv[4]), int(sys.argv[5]) if len(sys.argv) > 5 else 0
        s = sqlite3.connect(f'file:{L.SERVER_DB}?mode=ro', uri=True, timeout=120)
        if sys.argv[2] == 'impact_coverage':
            import item_judge as IJ
            mod._NO['sel'] = IJ.selector('impact')
            rows = list(s.execute('SELECT employer_key, ai_impact_summary, name FROM scraped_employer_cache ORDER BY employer_key LIMIT ? OFFSET ?', (n, off)))
        else:
            rows = list(s.execute('SELECT employer_key, ai_summary, ai_impact_summary, employee_qol_summary, name FROM scraped_employer_cache ORDER BY employer_key LIMIT ? OFFSET ?', (n, off)))
        pr = cProfile.Profile()
        t0 = time.time()
        pr.enable()
        for r in rows:
            try:
                fn(r)
            except Exception as e:
                print('row failed', str(e)[:100])
                break
        pr.disable()
        print('rows', len(rows), 'seconds', round(time.time() - t0, 2))
        pstats.Stats(pr).sort_stats('cumulative').print_stats(18)
        sys.exit(0)
    if sys.argv[1:2] == ['syntax']:      # `py lean/codesig.py syntax FILE...`: a compile check before the daemon is restarted on edited code
        for f in sys.argv[2:]:
            ast.parse(Path(f).read_text(), f)
            print('syntax ok', f)
        sys.exit(0)
    if sys.argv[1:2] == ['memodiff']:      # `py lean/codesig.py memodiff OLD_DIR`: chunks present in both memo files under the SAME content hash (code-independent) must hold equal results
        import json
        tot = [0, 0, 0, 0]
        for op in sorted(Path(sys.argv[2]).glob('chunk_*.json')):
            npth = HERE / 'scan_cache' / op.name
            try:
                old, new = json.loads(op.read_text()).get('chunks', {}), json.loads(npth.read_text()).get('chunks', {})
            except Exception as e:
                print(op.name, 'unreadable', e)
                continue
            same = [h for h in old if h in new]
            eq = sum(1 for h in same if old[h]['res'] == new[h]['res'])
            rows = sum(len(old[h]['res']) for h in same)
            print(f'{op.name}: old {len(old)} new {len(new)} same-hash {len(same)} equal {eq} rows {rows}', 'DIFFER' if eq != len(same) else '')
            tot[0] += len(same); tot[1] += eq; tot[2] += rows
        print('TOTAL same-hash chunks', tot[0], 'equal', tot[1], 'rows', tot[2])
        sys.exit(0)
    if sys.argv[1:2] == ['memodetail']:      # `py lean/codesig.py memodetail NAME OLD_DIR`: the rows of same-hash chunks whose results differ between two memo files
        import json
        op = Path(sys.argv[3]) / f'chunk_{sys.argv[2]}.json'
        old, new = json.loads(op.read_text()).get('chunks', {}), json.loads((HERE / 'scan_cache' / op.name).read_text()).get('chunks', {})
        shown = 0
        for h in old:
            if h in new and old[h]['res'] != new[h]['res']:
                for i, (a, b) in enumerate(zip(old[h]['res'], new[h]['res'])):
                    if a != b and shown < 6:
                        shown += 1
                        print(h, i, 'OLD', str(a)[:300], '\n   NEW', str(b)[:300])
        sys.exit(0)
    if sys.argv[1:2] == ['efdiff']:      # `py lean/codesig.py efdiff OLD_DB`: the per-employer records of two evidence-fairness caches
        import json
        import sqlite3
        a = {k: (fp, rec) for k, fp, rec in sqlite3.connect(sys.argv[2]).execute('SELECT key, fp, rec FROM ef')}
        b = {k: (fp, rec) for k, fp, rec in sqlite3.connect(str(HERE / 'audit_cache.sqlite')).execute('SELECT key, fp, rec FROM ef')}
        both = [k for k in a if k in b]
        eq = sum(1 for k in both if a[k][1] == b[k][1])
        fpchanged = sum(1 for k in both if a[k][0] != b[k][0])
        flagged = sum(1 for k in both if json.loads(a[k][1]).get('why'))
        print('employers old', len(a), 'new', len(b), 'both', len(both), 'records equal', eq, 'fingerprint changed', fpchanged, 'with findings (why)', flagged)
        sys.exit(0)
    if sys.argv[1:2] == ['stabletest']:      # `py lean/codesig.py stabletest`: chunkmemo.run(stable=True) returns the same results in the same order as the positional chunks, and a row added in the middle leaves almost every other chunk's memo entry reusable (positional chunks lose every later one)
        import chunkmemo as CM
        import json as _j
        rows = [(f'k{i // 3}', f's{i}') for i in range(3000)]
        one = lambda r: r[0] + ':' + r[1].upper()
        bad = 0
        stats = {}
        for stable in (False, True):
            CM.DIR = HERE / 'work' / ('_stab_%d' % stable)
            import shutil
            shutil.rmtree(CM.DIR, ignore_errors=True)
            kw = dict(use_epoch=False, stable=stable)
            a, s0 = CM.run('t', rows, one, lambda r: '|'.join(r), lambda x: True, 2, [], **kw)
            rows2 = rows[:1500] + [('k500x', 'new')] + rows[1500:]
            b, s1 = CM.run('t', rows2, one, lambda r: '|'.join(r), lambda x: True, 2, [], **kw)
            ok = a == [one(r) for r in rows] and b == [one(r) for r in rows2]
            stats[stable] = s1
            print(('ok   ' if ok else 'FAIL ') + f'stable={stable}: results equal the plain map in row order; after one inserted row {s1["reused"]} of {s1["chunks"]} chunks reused')
            bad += 0 if ok else 1
            shutil.rmtree(CM.DIR, ignore_errors=True)
        ok = stats[True]['reused'] >= stats[True]['chunks'] - 2 and stats[True]['reused'] > stats[False]['reused']
        print(('ok   ' if ok else 'FAIL ') + 'stable chunking reuses more than positional')
        bad += 0 if ok else 1
        sys.exit(1 if bad else 0)
    if sys.argv[1:2] == ['bench']:      # `py lean/codesig.py bench [N]`: seconds per employer of the evidence reads every audit repeats (profiling only; writes nothing)
        import time as _t
        import lean_db as _L
        sys.path.insert(0, str(HERE.parent / 'rubric'))
        import evidence as _EV
        ks = sorted(_L.visible_grades())[:int(sys.argv[2]) if len(sys.argv) > 2 else 1000]
        for label, fn in (('raw_items', _EV.raw_items), ('invalid_items', _EV.invalid_items), ('items', _EV.items), ('items again (warm page cache)', _EV.items)):
            _EV._raw_cache.clear()
            t = _t.time()
            for k in ks:
                fn(k)
            print(f'{label}: {(_t.time() - t) / len(ks) * 1000:.2f} ms per employer over {len(ks)}')
        import sqlite3 as _sq
        _all = sorted(_L.visible_grades())
        _c = _sq.connect(f'file:{_EV.LEAN}?mode=ro', uri=True, timeout=60)
        _bad = sum(1 for k in _all if {n for (n,) in _c.execute('SELECT n FROM invalid_items WHERE key = ?', (k,))} != _EV.invalid_items(k))
        print(f'proof: invalid_items equals the per-call-connection result for {len(_all)} employers, {_bad} differ')
        import time as _tm
        import re as _re
        import source_dates as _SD
        import lawsuit_rules as _LR

        def _best(fn, reps=4):      # the minimum of several passes: other jobs share the machine
            out, best = None, 1e9
            for _ in range(reps):
                _t0 = _tm.time()
                out = fn()
                best = min(best, _tm.time() - _t0)
            return out, best
        _ks = _all[::15]
        _new, _tn = _best(lambda: [_SD._sd_one(k) for k in _ks])

        def _old_sd(k):
            its = _EV.items(k)
            n = sum(1 for x in its if isinstance(x, dict) and _SD.inferred(x))
            ex = [{'key': k, 'n': x.get('n'), 'date': _SD.inferred(x), 'url': str(x.get('url'))[:80]} for x in its if isinstance(x, dict) and _SD.inferred(x)][:2] if n else []
            return len(its), n, ex
        _old, _to = _best(lambda: [_old_sd(k) for k in _ks])
        print(f'source_dates row function over {len(_ks)} employers (best of 4): new {_tn / len(_ks) * 1000:.2f} ms, old {_to / len(_ks) * 1000:.2f} ms per employer, outputs equal: {_new == _old}')
        _rows = sorted(_LR.negative_rows())[::10][:2500]

        def _nf_pass():
            _LR._DECOMPOSED.clear()      # the cache starts empty each pass, as in a fresh worker
            return [_LR._nf_one(r) for r in _rows]
        _nf_pass()
        _n_new, _tn = _best(_nf_pass)
        _dec, _eng = _LR.decompose, _LR.english
        _LR.decompose = _LR._decompose
        _LR.english = lambda text: len(_re.findall(r'\b(?:the|and|of|to|in|a|that|was|for)\b', text)) >= 3
        _n_old, _to = _best(_nf_pass)
        _LR.decompose, _LR.english = _dec, _eng
        print(f'negative_fidelity row function over {len(_rows)} sentences (best of 4): new {_tn / len(_rows) * 1000:.2f} ms, old {_to / len(_rows) * 1000:.2f} ms per sentence, outputs equal: {_n_new == _n_old}')
        sys.exit(0)
    if sys.argv[1:2] == ['deep']:      # `py lean/codesig.py deep FILE ROOT...`: which modules and how much of each the key covers
        r = deep(sys.argv[2], sys.argv[3:], 'probe')
        print(r)
        print(_WHY)
        if r:
            import re as _re
            for m in _re.finditer(r'^## (\S+)( WHOLE)?\n', Path(r).read_text(), _re.M):
                print('  ', m.group(1), m.group(2) or '')
        sys.exit(0)
    if sys.argv[1:2] == ['styletest']:      # `py lean/codesig.py styletest`: on COPIES of the real rule modules, the style audit's key (deep from style_rules._one) stays when a pull-only function or an unreached function of a rule module changes and moves when a finding function changes
        import hashlib as _h
        import shutil
        w = HERE / 'work' / '_st'
        shutil.rmtree(w, ignore_errors=True)
        w.mkdir(parents=True)
        for f in HERE.glob('*.py'):
            shutil.copy(f, w / f.name)
        _old = _DIRS
        bad = 0
        try:
            globals()['_DIRS'] = (w,) + _old

            def key():
                r = deep(w / 'style_rules.py', ['_one'], 'styletest')
                return _h.sha1(Path(r).read_text().encode()).hexdigest() if r else None

            def edit(name, anchor, must, who='style_rules.py'):
                global bad
                p = w / who
                orig = p.read_text()
                base = key()
                assert anchor in orig, (who, anchor)
                p.write_text(orig.replace(anchor, anchor + '\n    _speed_probe = 1', 1))
                moved = key() != base
                p.write_text(orig)
                ok = base is not None and moved == must
                print(('ok   ' if ok else 'FAIL ') + f'{name} ({who}): key {"moved" if moved else "kept"}')
                return 0 if ok else 1
            bad += edit('pull() (pull only)', 'def pull(budget_s=900, apply=True, only=None, r=None):', False)
            bad += edit('drop_list() (pull only)', 'def drop_list(f):', False)
            bad += edit('_write() (pull only)', 'def _write(s, d, key, field, text):', False)
            bad += edit('date_findings() (a finding function)', 'def date_findings(sents, locale, sources, add):', True)
            bad += edit('_one() (the row function)', 'def _one(row):', True)
            bad += edit('source_rules2._run (not reached)', 'def _run(key, field, sentence, name=\'\', mod=None):', False, 'source_rules2.py')
            bad += edit('source_rules2.selftest (not reached)', 'def selftest():', False, 'source_rules2.py')
            bad += edit('source_rules2.findings (a rule)', 'def findings(sents, sources, add, cites, strip_cites, is_claim, name=\'\'):', True, 'source_rules2.py')
            bad += edit('vet.admit (not reached)', 'def admit(key, updates, tool, sdb=None, commit=False, mechanical=None):', False, 'vet.py')
            _rp = w / 'review_dates.py'      # the one name the style rules reach in review_dates.py is REVIEW_SITE (through RD.REVIEW_SITE, also inside date_rules2 where RD is a parameter): a change to it moves the key, a change to source_date (used only by the pull's fixer) does not
            _ro = _rp.read_text()
            _b0 = key()
            assert "REVIEW_SITE = re.compile(r'glassdoor|" in _ro
            _rp.write_text(_ro.replace("REVIEW_SITE = re.compile(r'glassdoor|", "REVIEW_SITE = re.compile(r'zzprobe|glassdoor|", 1))
            _mv = key() != _b0
            _rp.write_text(_ro)
            print(('ok   ' if _mv else 'FAIL ') + f'review_dates.REVIEW_SITE (reached from the style rules): key {"moved" if _mv else "kept"}')
            bad += 0 if _mv else 1
            bad += edit('review_dates.source_date (pull-side fixer only, not reached)', 'def source_date(item):', False, 'review_dates.py')
            bad += edit('review_dates.audit (the review_dates audit entry, not reached from the style rules)', 'def audit():', False, 'review_dates.py')

            def key2(who, root):
                r = deep(w / who, [root], 'styletest2')
                return _h.sha1(Path(r).read_text().encode()).hexdigest() if r else None

            def edit2(name, who, root, anchor, must):      # same test for the lawsuit scans and the rule-book audit (speed only, 2026-12-03)
                p = w / who
                orig = p.read_text()
                base = key2(who, root)
                assert anchor in orig, (who, anchor)
                p.write_text(orig.replace(anchor, anchor + '\n    _speed_probe = 1', 1))
                moved = key2(who, root) != base
                p.write_text(orig)
                ok = base is not None and moved == must
                print(('ok   ' if ok else 'FAIL ') + f'{name} ({who}): key {"moved" if moved else "kept"}')
                return 0 if ok else 1
            bad += edit2('lawsuits.scan (pull side, not reached)', 'lawsuits.py', '_scan_row', 'def scan():', False)
            bad += edit2('lawsuits.is_lawsuit (finding function)', 'lawsuits.py', '_scan_row', 'def is_lawsuit(sentence):', True)
            bad += edit2('lawsuits.is_event (finding function)', 'lawsuits.py', '_event_row', 'def is_event(field, sentence):', True)
            bad += edit2('lawsuits.scan (not reached by _event_row)', 'lawsuits.py', '_event_row', 'def scan():', False)
            bad += edit2('rule_book._rb_row (the row function)', 'rule_book.py', '_rb_row', 'def _rb_row(row):', True)
        finally:
            globals()['_DIRS'] = _old
            shutil.rmtree(w, ignore_errors=True)
        print('styletest', 'FAILED' if bad else 'passed')
        sys.exit(1 if bad else 0)
    sys.exit(_selftest() if sys.argv[1:] == ['selftest'] else 0)
