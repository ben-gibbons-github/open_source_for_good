"""Go green step 4: the step 4 tests and the submission guards around summaries are in parity (the owner, 2026-12-03: "add a step 4 check that asserts parity between the step 4 tests and the submission guards around summaries").

Two directions:
  (i)  every step 4 check that tests summary text has a registered, EXECUTED submission guard (python/lean/guard_selftest.py: step4_guards.json); a check with none is a "test without a guard".
  (ii) every submission guard around summaries maps to a step 4 check that would catch the same violation in STORED text; a guard nobody audits is a "guard without a test". The guards are enumerated from the code:
       * vet.py: every refusal or auto-correction message in sentence_problems / summary_problems / lawsuit_precheck_problems / negative_claim_problems / _admit / autocorrect / style_autofix (found by an ast scan of
         the `.append(...)` and `+=` sites) must contain a phrase of vet.SUBMISSION_GUARDS, and each phrase must still be found in a site (a stale entry fails);
       * vet.KIND_MESSAGE: every cleanup kind maps to a check (vet.KIND_CHECKS);
       * style rules: every rule id a style finding adds (`add('rule', (...))` in python/lean/*.py) is read by a named styleRule check of green.check.ts, or by the catch-all check "no sentence violates a step 4 rule"
         (violations.py drops every style finding but its STYLE_NOT_A list; a rule in that list needs a parity_exempt reason);
       * door_rules.RULES: each rule has a unit proof entry in step4_guards.json (func selftest_<rule>) whose check exists;
       * lawsuit_rules.MESSAGES: the lawsuit rule codes map to "lawsuit sentences obey the lawsuit rules".
A guard that has no step 4 test may be listed in step4_guards.json under "parity_exempt" (guard id -> reason); the audit prints every exemption so the owner sees it.
    bash python/lean/dbc.sh py lean/guard_parity.py audit NAMES_FILE [--json]    NAMES_FILE: json list of the step 4 check names (green writes cache/step4_checks.json)
    bash python/lean/dbc.sh py lean/guard_parity.py sites                         the ast-found guard sites of vet.py
    bash python/lean/dbc.sh py lean/guard_parity.py selftest"""
import ast
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REGISTRY = HERE / 'step4_guards.json'
GUARD_FUNCS = ('sentence_problems', 'summary_problems', 'lawsuit_precheck_problems', 'negative_claim_problems', '_admit', 'autocorrect', 'style_autofix', 'coverage_regressions')
CATCHALL = 'no sentence violates a step 4 rule'
LAWSUIT_CHECK = 'lawsuit sentences obey the lawsuit rules'
MIN_SITE = 25      # characters: shorter literals are not messages


def _text_of(node):
    """The string literals of a node, leaving out keyword arguments named skip (a tuple of sentence kinds that are not judged is not a message)."""
    if isinstance(node, ast.keyword) and node.arg == 'skip':
        return ''
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else ''
    return ' '.join(t for t in (_text_of(c) for c in ast.iter_child_nodes(node)) if t)


def sites(src=None, funcs=GUARD_FUNCS):
    """[(function, line, text)] of every refusal / auto-correction message site of the admission code: the first argument of an `.append(...)` / `.extend(...)` call and the value of a `+=`."""
    src = src if src is not None else (HERE / 'vet.py').read_text()
    out = []
    for f in ast.parse(src).body:
        if isinstance(f, ast.FunctionDef) and f.name in funcs:
            for n in ast.walk(f):
                t = None
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ('append', 'extend') and n.args:
                    t = _text_of(n.args[0])
                elif isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add):
                    t = _text_of(n.value)
                elif isinstance(n, ast.Return) and isinstance(n.value, (ast.ListComp, ast.JoinedStr, ast.List)):
                    t = _text_of(n.value)      # `return [f'message {c}' for c in codes]`
                elif isinstance(n, ast.Assign) and isinstance(n.value, (ast.ListComp, ast.JoinedStr)) and any(isinstance(g, ast.Name) and g.id in ('problems', 'out', 'msgs') for g in n.targets):
                    t = _text_of(n.value)
                if t and len(t) >= MIN_SITE:
                    out.append((f.name, n.lineno, t))
    return out


def style_rules_added():
    """Every rule id a style finding adds: `add('rule', (...))` anywhere in python/lean/*.py."""
    found = set()
    for p in HERE.glob('*.py'):
        try:
            found |= set(re.findall(r"\badd\('([a-z][a-z_0-9]*)',\s*\(", p.read_text()))
        except OSError:
            pass
    found.discard('rule')      # the docstring example add('rule', (...))
    return found


def style_rules_tested(ts=None):
    """{rule id: check name start} of the named styleRule checks of green.check.ts (the `it('name', ... styleRule('rule', ...))` lines)."""
    ts = ts if ts is not None else (ROOT / 'server' / 'green' / 'green.check.ts').read_text()
    out = {}
    for line in ts.split('\n'):
        m = re.search(r"it\('((?:[^'\\]|\\.)*)'", line)
        if not m:
            continue
        for r in re.findall(r"styleRule\('([a-z][a-z_0-9]*)'", line):
            out[r] = m.group(1).replace("\\'", "'")
    return out


def _starts(names, prefix):
    return [n for n in names if n.startswith(prefix)]


def audit(names, registry=None, vet_src=None, ts=None):
    """{'guards': n, 'tests': n, 'guardsWithoutTest': [...], 'testsWithoutGuard': [...], 'exempt': {...}, 'onlyCatchAll': [...]}."""
    sys.path.insert(0, str(HERE))
    reg = registry if registry is not None else json.loads(REGISTRY.read_text())
    exempt = dict(reg.get('parity_exempt') or {})
    names = [n for n in names if not n.startswith('any submitted sentence that would fail')]
    import vet
    no_guard, no_test, only_catch = [], [], []
    used_exempt = set()

    def need(guard_id, prefixes):
        """The guard has a step 4 check when one of the name prefixes matches a check; else it needs an exemption."""
        if all(_starts(names, p) for p in prefixes):
            return True
        if guard_id in exempt:
            used_exempt.add(guard_id)
            return True
        no_test.append(f'{guard_id}: no step 4 check starts with {prefixes[:2]}')
        return False

    # 1. vet.py message sites <-> vet.SUBMISSION_GUARDS phrases
    guards = list(vet.SUBMISSION_GUARDS)
    st = sites(vet_src)
    for fn, line, text in st:
        low = text.lower()
        if not any(g[0].lower() in low for g in guards):
            no_test.append(f'vet.{fn}:{line}: a refusal / correction site with no registered guard ({text[:80]!r}): add it to vet.SUBMISSION_GUARDS with the step 4 check that tests it')
    alltext = ' '.join(t for _f, _l, t in st).lower()
    for phrase, prefixes in guards:
        if phrase.lower() not in alltext:
            no_test.append(f'vet.SUBMISSION_GUARDS: stale entry {phrase!r} (no refusal site contains it)')
            continue
        need('vet:' + phrase, prefixes)
    # 2. cleanup kinds
    for k in vet.KIND_MESSAGE:
        if k not in vet.KIND_CHECKS:
            no_test.append(f'vet.KIND_MESSAGE: kind {k!r} has no entry in vet.KIND_CHECKS')
        else:
            need('kind:' + k, vet.KIND_CHECKS[k])
    # 3. style findings
    tested = style_rules_tested(ts)
    tested.update(reg.get('parity_rule_checks') or {})      # a rule read by a named check that is not a styleRule line (rule id -> check name start)
    import violations as VI
    for rule in sorted(style_rules_added()):
        gid = 'style:' + rule
        if rule in tested:
            need(gid, [tested[rule]])
        elif rule in VI.STYLE_NOT_A or not VI._is_style_a(rule):
            if gid in exempt:
                used_exempt.add(gid)
            else:
                no_test.append(f'{gid}: a submission refusal of a finding that no step 4 check reads (violations.STYLE_NOT_A) and has no parity_exempt reason')
        else:
            only_catch.append(rule)
            need(gid, [CATCHALL])
    for rule in vet.STYLE_AUTOFIX_RULES:      # an auto-corrected style rule is a guard too: its check must exist
        if rule not in style_rules_added() and rule not in tested:
            no_test.append(f'vet.STYLE_AUTOFIX_RULES: {rule!r} is not a style rule any finding adds')
    # 4. door rules
    import door_rules as DR
    for rid in DR.RULES:
        fn = f'selftest_{rid}'
        e = next((v for k, v in reg.items() if k != '_' and isinstance(v, dict) and v.get('how') == 'unit' and v.get('module') == 'door_rules' and v.get('func') == fn), None)
        k = next((k for k, v in reg.items() if v is e), None) if e else None
        if not e:
            no_test.append(f'door_rules:{rid}: no step4_guards.json entry with func {fn}')
        else:
            need('door:' + rid, [k])
    # 5. lawsuit rule codes
    import lawsuit_rules as LR
    if getattr(LR, 'MESSAGES', None):
        need('lawsuit_rules:codes', [LAWSUIT_CHECK])
    # 6. the writers' delete / swap guards (behaviour guards: a parity_exempt reason is the expected answer)
    import delete_guard as DG
    for fn in ('may_delete', 'is_swap'):
        if hasattr(DG, fn):
            need(f'delete_guard:{fn}', ['(none: a behaviour guard, not stored text)'])
    # direction (i): the step 4 tests with no registered guard
    import guard_selftest as GS
    r = GS.run(names)
    no_guard = [p for p in r['problems'] if p.startswith('no proven submission guard')]
    stale = [g for g in used_exempt]
    unused = sorted(set(exempt) - used_exempt)
    return {'guards': len(guards) + len(vet.KIND_MESSAGE) + len(style_rules_added()) + len(DR.RULES) + 1, 'tests': len(names), 'guardsWithoutTest': no_test, 'testsWithoutGuard': no_guard,
            'exempt': {k: exempt[k] for k in sorted(used_exempt)}, 'unusedExemptions': unused, 'onlyCatchAll': only_catch, 'styleRules': len(style_rules_added()), 'sites': len(st)}


def selftest():
    """The audit finds a guard without a test, a test without a guard, and passes when matched (synthetic names, registry and vet source)."""
    sys.path.insert(0, str(HERE))
    import vet
    bad = []
    real_guards, real_kind = vet.SUBMISSION_GUARDS, vet.KIND_CHECKS
    names = ['no summary talks about the scoring methodology (x)', 'no sentence violates a step 4 rule: x', 'every citation sits at the end of its sentence']
    src = "def sentence_problems():\n    out = []\n    out.append('a brand new refusal that nobody audits yet, with a long text')\n"
    try:
        vet.SUBMISSION_GUARDS = [('a brand new refusal', ['no summary talks about the scoring'])]
        a = audit(names, vet_src=src)
        if any('brand new refusal' in x for x in a['guardsWithoutTest']):
            bad.append('parity: a registered guard with a matching test was reported')
        vet.SUBMISSION_GUARDS = [('something else', ['no summary talks about the scoring'])]
        a = audit(names, vet_src=src)
        if not any('no registered guard' in x for x in a['guardsWithoutTest']):
            bad.append('parity: a refusal site with no registered guard (a guard nobody audits) was not found')
        if not any('stale entry' in x for x in a['guardsWithoutTest']):
            bad.append('parity: a registered phrase no refusal site contains (a stale entry) was not found')
        vet.SUBMISSION_GUARDS = [('a brand new refusal', ['no check starts with this'])]
        a = audit(names, vet_src=src)
        if not any('brand new refusal' in x and 'no step 4 check starts with' in x for x in a['guardsWithoutTest']):
            bad.append('parity: a guard whose step 4 test does not exist was not found')
        a = audit(names, registry={'parity_exempt': {'vet:a brand new refusal': 'selftest reason'}}, vet_src=src)
        if any('brand new refusal' in x and 'no step 4 check starts with' in x for x in a['guardsWithoutTest']) or 'vet:a brand new refusal' not in a['exempt']:
            bad.append('parity: a parity_exempt guard was not honoured and reported')
        a = audit(names + ['a step 4 check with no registered guard at all'], vet_src=src)
        if not any('a step 4 check with no registered guard' in x for x in a['testsWithoutGuard']):
            bad.append('parity: a step 4 test with no guard was not found')
    finally:
        vet.SUBMISSION_GUARDS, vet.KIND_CHECKS = real_guards, real_kind
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['selftest']:
        print(json.dumps(selftest()))
    elif a[:1] == ['sites']:
        for fn, line, text in sites():
            print(f'{fn}:{line}: {text[:170]}')
    elif a[:1] == ['audit'] and len(a) >= 2:
        print(json.dumps(audit(json.loads(Path(a[1]).read_text()))))
    else:
        print(__doc__)
