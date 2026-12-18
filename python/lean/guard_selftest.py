"""Go green step 4 (the owner, 2026-12-02: "Any submitted sentence that would fail any check in 4 is rejected with a reason or dropped" (this is a self test to make sure that the submission guards are kept
up to date)). For every step 4 check there must be a PROVEN guard, or a stated reason it cannot be judged when a sentence is submitted. python/lean/step4_guards.json declares them:
  style      the check reads style_rules.py: proven here by feeding introduced() a made-up rule, which must be refused (so every style rule, present and future, refuses)
  admission  an "example" sentence that must be refused by the admission sentence checks (vet.sentence_problems); run here
  reader     only a reader (Haiku, Sonnet or the main session) can judge it, after the sentence exists
  employer   about an employer's summaries as a whole, not one submitted sentence
A check named in none of these has no proven guard and fails this self-test, so a new step 4 check cannot be added without one."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / 'step4_guards.json'


def style_catch_all():
    """introduced() refuses a finding of a rule it has never heard of."""
    import style_rules as SR
    real = SR.findings
    probe = 'A made-up sentence for the guard self-test [1].'
    try:
        SR.findings = lambda texts, *a, **k: {'selftest_new_rule': [('org', probe)]} if probe in (texts.get('org') or '') else {}
        return any('selftest_new_rule' in p for p in SR.introduced('selftest-guard-key', {'org': '', 'impact': '', 'qol': ''}, {'org': probe, 'impact': '', 'qol': ''}))
    finally:
        SR.findings = real


def refused(example, source=None):
    import vet
    src = {'n': 1, 'domain': 'example.org', 'url': '', 'title': 'Example', 'excerpt': 'Acme Widgets makes widgets.'}
    src.update(source or {})      # a registry entry may name its own source (a review site page) so its example is refused for its own fault
    ctx = {'byn': {1: src}, 'dead_nums': set(), 'urls': [''], 'name': 'Acme Widgets'}      # no url: an example must be refused for its own fault, not for a dead link
    return vet.sentence_problems('selftest-guard-key', 'org', example, ctx)


def run(names):
    """The proofs below feed a made-up or real example to the door and expect a refusal for its own rule. The owner's 2026-12-03 rule (rule_status.py) refuses a submission only for an ACCEPTED rule, so every proof runs with
    every rule treated as accepted (rule_status.FORCE_ALL): it proves the rule's code refuses its shape; whether the rule is accepted yet is go green step 4's own check ("every new rule has been accepted or rejected")."""
    import rule_status as RS
    _old = RS.FORCE_ALL
    RS.FORCE_ALL = True
    try:
        return _run(names)
    finally:
        RS.FORCE_ALL = _old


def _run(names):
    reg = json.loads(REGISTRY.read_text())
    problems, counts = [], {}
    ok_style = style_catch_all()
    if not ok_style:
        problems.append('style_rules.introduced() let through a finding of an unknown rule: not every style rule refuses a submission')
    for name in names:
        if name.startswith('any submitted sentence that would fail'):
            continue
        how, entry = None, None
        for prefix, e in reg.items():
            if prefix != '_' and name.startswith(prefix):
                how, entry = e['how'], e
                break
        if how is None and 'style_rules.py' in name:
            how = 'style'
        if how is None:
            problems.append(f'no proven submission guard: {name[:110]}')
            counts['none'] = counts.get('none', 0) + 1
            continue
        counts[how] = counts.get(how, 0) + 1
        if how == 'style' and entry and entry.get('example'):
            import style_rules as SR
            real_src = SR.sources_of
            if entry.get('sources'):      # a source rule needs the stored results its example cites (2026-12-03): {"1": {domain, url, title, excerpt}}
                SR.sources_of = lambda k, _s={int(n): dict(v, n=int(n)) for n, v in entry['sources'].items()}: _s if k == 'selftest-guard-key' else real_src(k)
            try:
                why = SR.introduced('selftest-guard-key', {'org': '', 'impact': '', 'qol': ''}, {'org': entry['example'], 'impact': '', 'qol': ''})
            finally:
                SR.sources_of = real_src
            if entry.get('unit_func'):      # a style entry may also carry a unit proof of its mechanical fix (2026-12-03: style_rules.relative_date_selftest)
                import style_rules as _SRu
                why_u = getattr(_SRu, entry['unit_func'])()
                if why_u:
                    problems.append(f'the unit proof of the fix for this style check failed: {why_u[:2]}: {name[:70]}')
            for extra in entry.get('more') or []:      # more refused shapes of one style rule (2026-12-03), each refused for the same rule
                why2 = SR.introduced('selftest-guard-key', {'org': '', 'impact': '', 'qol': ''}, {'org': extra, 'impact': '', 'qol': ''})
                if not any(entry.get('expect', '').lower() in w.lower() for w in why2):
                    problems.append(f'an extra style example is not refused for its own rule ({entry.get("expect")}): {extra[:60]}')
            if not any(entry.get('expect', '').lower() in w.lower() for w in why):
                problems.append(f'the style example is not refused for its own rule ({entry.get("expect")}): {name[:70]}')
                counts[how] -= 1
                counts['unproven'] = counts.get('unproven', 0) + 1
        if how == "unit":      # a module function that returns its own problems (entity_rules.selftest: each rule flags its shape and leaves same-body variants alone)
            import importlib
            mod = importlib.import_module(entry["module"])
            why = getattr(mod, entry["func"])()
            if why:
                problems.append(f"the unit proof for this check failed: {why[:2]}: {name[:70]}")
                counts[how] -= 1
                counts["unproven"] = counts.get("unproven", 0) + 1
        if how == 'admission':
            why = refused(entry.get('example') or '', entry.get('source'))
            expect = (entry.get('expect') or '(no expected reason declared)').lower()      # the refusal must be for THIS check's fault
            if not any(expect in w.lower() for w in why):
                problems.append(f'the example for this check is not refused for its own fault (wanted "{entry.get("expect")}", got {[w[:50] for w in why][:2]}): {name[:70]}')
                counts[how] -= 1
                counts['unproven'] = counts.get('unproven', 0) + 1
        for extra in (entry.get('more') or [] if how == 'admission' and entry else []):      # more examples for one check (each rule inside it is proven on its own)
            why = refused(extra.get('example') or '', extra.get('source'))
            if not any((extra.get('expect') or '(none)').lower() in w.lower() for w in why):
                problems.append(f'an extra example is not refused for its own fault (wanted "{extra.get("expect")}", got {[w[:60] for w in why][:3]}): {name[:60]}')
    return {'checks': len(names), 'by': counts, 'problems': problems}


if __name__ == '__main__':
    names = json.loads(Path(sys.argv[1]).read_text())
    print(json.dumps(run(names)))
