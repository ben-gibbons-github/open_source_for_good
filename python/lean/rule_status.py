"""A rule has a STATUS, and the pull acts only on ACCEPTED rules (the owner, 2026-12-03: "why are we dropping sentences before a rule gets accepted?"; design approved: "yup good fix").

New rules written by agents were hooked straight into the pull and dropped about 6,300 live sentences from 5,860 employers before the golden gate, the 5% broad gate and a precision read had passed
(rs_repeat: 26 of 30 real, information lost in 4). Now every rule id has a row in lean.sqlite `rule_status` (an audit ledger: never trimmed, never in TABLE_CAPS, not a queue of employers):

    rule         the id exactly as the finding appears in style_rules.findings ("rs_repeat", "dt_split_year"); other families carry a prefix: "door:dismissal", "lawsuit:<code>", "rulebook:<id>", "kind:<cleanup kind>"
    status       'candidate' | 'accepted' | 'rejected'
    accepted_by  'grandfathered' (existed before the rule that rules need acceptance, or accepted by the owner) | 'gate' (golden hits 0, broad under 5% and a precision read of 28+ of 30)
    evidence     the gate result: golden hits, broad percent, the N-of-30 note

An UNKNOWN rule id is a 'candidate'. What a candidate does and does not do:
  * its findings are still COUNTED and REPORTED (audits, the violations check lists them as "candidate (not pulled)");
  * it never PULLS a sentence (style_rules.drop_list, violations.pull) and never REFUSES a submission (style_rules.introduced, door_rules.problems): refusing a writer's sentence on an unproven rule is the same harm
    as dropping a live one (the owner's rule applies to both; a submission is refused only for an accepted rule). A rejected rule behaves like a candidate and is not asked for again.
  * go green step 4 fails ("every new rule has been accepted or rejected before it can pull a sentence") while any rule is a candidate.

    bash python/lean/dbc.sh py lean/golden.py rule-status [--json] [--candidates]
    bash python/lean/dbc.sh py lean/golden.py rule-accept RULE N~OF~30 NOTE~WITH~TILDES     # refused unless the gate passes NOW (golden 0, broad under 5% or an accepted broad flag) and N is 28 to 30
    bash python/lean/dbc.sh py lean/golden.py rule-reject RULE NOTE~WITH~TILDES
"""
import re
import sqlite3
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = None      # self-tests point this at a scratch database; None = lean.sqlite
FORCE_ALL = False      # self-tests and the guard self-test (guard_selftest.py) prove the submission refusal of EVERY rule, candidates included: they set this
_CACHE = {'at': 0.0, 'm': None}
TTL = 15.0

# the rules that existed before the acceptance process (or that the owner accepted), by id: the backfill's source and the fallback when the table cannot be read
# (the caller's list, 2026-12-03: core style_rules findings, lawsuit_rules, rule_book, source_rules, entity_rules, flagrules, date_rules2, cleanup kinds, people_names, golden-safe door rules; samematter was accepted by the owner)
GRANDFATHERED_STYLE = (
    'adverse_cause', 'allege_word', 'audit_garble', 'charge_outcome', 'charge_year', 'civil_charges', 'conflict_samesource', 'dangling', 'datefmt', 'dup', 'dupclaim', 'dupcontent', 'dupsettle', 'ellipsis',
    'empty_claim', 'fatal_unsupported', 'fca_offense', 'figure_undated', 'figure_unsupported', 'findings_outcome', 'fix_unjudged', 'founded', 'generic_source', 'hand_datedshape', 'hand_demand', 'hand_twoitems',
    'hand_verbless', 'hand_verdict', 'hand_recall', 'hand_anotherlisting', 'hand_stitched', 'hand_ago', 'hand_departure_paid', 'hand_doubled', 'headcount', 'hostarticle', 'latin', 'legal_conclusion', 'listingsrc',
    'mistranslated', 'negative_undated', 'negative_unswept', 'opening_not_doing', 'opening_unswept', 'ownsite', 'rating', 'ratingsrc', 'relative_date', 'relative_time', 'repeatsrc', 'review_undated', 'scale',
    'serious_unattributed', 'settlement_found', 'spelling', 'stale_pending', 'stat', 'thatyear', 'typography', 'undated_claim_wrong', 'undated_event', 'unnamedsrc', 'year_unsupported', 'zerostat',
    'wrong_entity', 'personal_detail', 'stale_tense', 'unswept', 'srcfirst', 'samepage', 'pronoun_first', 'identity_order', 'longsplit', 'citefix', 'andthat', 'danglingconj', 'fragment', 'puffery',
    'entity_other_org', 'entity_place_differs', 'entity_warn_place',                       # entity_rules.py
    'badsrc', 'splitsrc', 'trackerunlabelled',                                             # source_rules.py
    'date_malformed', 'undated_and_dated', 'undated_pagedate', 'undated_pagedate_corr',    # date_rules2.py (undated_pagedate_corr: the owner forced it through 2026-12-12 although the gate and the precision read were not fully met)
    'samematter',                                                                          # matter_rules.py: the owner accepted it (2026-12-03, golden entries retired where it was right)
)
# written 2026-12-03 by the rule agents: candidates until the gate and a precision read accept them (rule-accept)
NEW_RULES = (
    'ownsite_dir', 'ownpage_dir',      # 2026-12-04: accepted by the gate and a strict read; style_rules.ownsite_findings (a job board or directory called the employer's own page), dropped by the pull
    'claim_source_unnamed', 'ranking_self', 'undated_filedstamp', 'src_reviewsite', 'src_lawfirm_site', 'src_student_press', 'src_aggregator_vendor', 'src_union_only', 'src_newswire_lawfirm',      # rules_dropped_src.py
    'src_multihost', 'src_namedbad', 'src_poorhost', 'src_lawfirm_ad', 'src_campus',                                                                                                       # source_rules2.py
    'dt_class_action', 'dt_layoff_figures', 'dt_inference_tail', 'dt_former_role', 'dt_ended_unsupported', 'dt_ongoing_unsupported', 'dt_split_year',                                         # rules_dropped_detail.py
    'entity_caption_other', 'entity_aggregator_warning', 'entity_defendant_extended', 'date_garbled_text', 'date_relative_only_year', 'date_undated_filed',                                   # rules_dropped_entity.py
    'sw_fragment', 'sw_stale_progressive', 'sw_cite_garble',                                                                                                                                 # rules_dropped_sweeps.py
    'ft_figure_unsupported', 'ft_age_person', 'ft_lawfirm_host',                                                                                                                             # rules_dropped_fact.py
    'rs_repeat', 'rs_repeat_para', 'rs_place_review', 'rs_place_benefit', 'rs_place_headcount', 'rs_page_pointer', 'rs_identifier', 'rs_tagline', 'rs_place_jobad',                                           # rules_dropped_style.py
    'dup_figure_topic', 'dup_quantity_conflict', 'frag_noverb',                                                                                                                              # rules_dropped_dups.py, rules_dropped_frag.py (2026-12-04: gated and accepted / rejected by their rule writers; registered here so the pull-name test knows them)
    'rt_now_adverb', 'rt_this_period', 'rt_recent_noun', 'rt_plan_undated',      # rules_dropped_reltime.py
    'splitfact', 'layoff_count_conflict', 'entity_self_separate',                                                                                                                            # detail_rules2.py, entity_rules2.py
)
# the door rules mirror inline go green step 4 checks that already existed (door_rules.py docstring): grandfathered
DOOR_RULES = ('dismissal', 'settlement', 'docket_ended', 'stale_status', 'osha_collapsed', 'leader_year', 'consent_decided', 'issues_raised', 'catchall_page', 'class_handful', 'breach_twice', 'accusation', 'vacated_settled')
MODULE_OF = {}
for _r in ('claim_source_unnamed', 'ranking_self', 'undated_filedstamp', 'src_reviewsite', 'src_lawfirm_site', 'src_student_press', 'src_aggregator_vendor', 'src_union_only', 'src_newswire_lawfirm'):
    MODULE_OF[_r] = 'rules_dropped_src'
for _r in ('src_multihost', 'src_namedbad', 'src_poorhost', 'src_lawfirm_ad', 'src_campus'):
    MODULE_OF[_r] = 'source_rules2'
for _r in ('dt_class_action', 'dt_layoff_figures', 'dt_inference_tail', 'dt_former_role', 'dt_ended_unsupported', 'dt_ongoing_unsupported', 'dt_split_year'):
    MODULE_OF[_r] = 'rules_dropped_detail'
for _r in ('entity_caption_other', 'entity_aggregator_warning', 'entity_defendant_extended', 'date_garbled_text', 'date_relative_only_year', 'date_undated_filed'):
    MODULE_OF[_r] = 'rules_dropped_entity'
for _r in ('sw_fragment', 'sw_stale_progressive', 'sw_cite_garble'):
    MODULE_OF[_r] = 'rules_dropped_sweeps'
for _r in ('ft_figure_unsupported', 'ft_age_person', 'ft_lawfirm_host'):
    MODULE_OF[_r] = 'rules_dropped_fact'
for _r in ('rs_repeat', 'rs_repeat_para', 'rs_place_review', 'rs_place_benefit', 'rs_place_headcount', 'rs_page_pointer', 'rs_identifier', 'rs_tagline', 'rs_place_jobad'):
    MODULE_OF[_r] = 'rules_dropped_style'
for _r in ('splitfact', 'layoff_count_conflict'):
    MODULE_OF[_r] = 'detail_rules2'
MODULE_OF['entity_self_separate'] = 'entity_rules2'
MODULE_OF['samematter'] = 'matter_rules'
for _r in ('rt_now_adverb', 'rt_this_period', 'rt_recent_noun', 'rt_plan_undated'):
    MODULE_OF[_r] = 'rules_dropped_reltime'
for _r in ('dup_figure_topic', 'dup_quantity_conflict'):
    MODULE_OF[_r] = 'rules_dropped_dups'
for _r in ('entity_other_org', 'entity_place_differs', 'entity_warn_place'):
    MODULE_OF[_r] = 'entity_rules'
for _r in ('badsrc', 'splitsrc', 'trackerunlabelled'):
    MODULE_OF[_r] = 'source_rules'
for _r in ('date_malformed', 'undated_and_dated', 'undated_pagedate', 'undated_pagedate_corr'):
    MODULE_OF[_r] = 'date_rules2'


def norm(rule):
    """'style:rs_repeat' (golden.py's spelling) and 'rs_repeat' are one rule."""
    r = str(rule or '')
    return r[6:] if r.startswith('style:') else r


def _db_path():
    if DB_PATH:
        return str(DB_PATH)
    import lean_db as L
    return str(L.DB)


def conn():
    c = sqlite3.connect(_db_path(), timeout=60)
    c.execute('PRAGMA busy_timeout=60000')
    c.execute("CREATE TABLE IF NOT EXISTS rule_status (rule TEXT PRIMARY KEY, module TEXT, status TEXT NOT NULL DEFAULT 'candidate', accepted_by TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '', updated_at REAL)")
    return c


def load(force=False):
    """{rule: (status, accepted_by)}; cached for a few seconds per process. None when the table cannot be read (callers fall back to the in-code grandfathered set)."""
    now = time.time()
    if not force and _CACHE['m'] is not None and now - _CACHE['at'] < TTL:
        return _CACHE['m']
    try:
        c = conn()
        m = {r: (s, b) for r, s, b in c.execute('SELECT rule, status, accepted_by FROM rule_status')}
        c.close()
    except Exception:
        return _CACHE['m']
    _CACHE['m'], _CACHE['at'] = m, now
    return m


def reset():
    _CACHE['m'], _CACHE['at'] = None, 0.0


def status(rule):
    rule = norm(rule)
    m = load()
    if m is None:      # the table could not be read: the grandfathered rules keep working, everything else is a candidate
        return 'accepted' if rule in GRANDFATHERED_STYLE or rule.startswith(('door:', 'lawsuit:', 'rulebook:', 'kind:')) else 'candidate'
    return (m.get(rule) or ('candidate', ''))[0]


def accepted(rule):
    return True if FORCE_ALL else status(rule) == 'accepted'


def keep_accepted(findings):
    """The findings of ACCEPTED rules only (style_rules.drop_list and violations.pull act on this)."""
    return {r: v for r, v in findings.items() if accepted(r)}


def register(rule, module='', status_='candidate', by='', evidence='', overwrite=False):
    """Inserts a rule id (a no-op when it is already known, unless overwrite). Returns True when a row was written."""
    rule = norm(rule)
    c = conn()
    with c:
        if overwrite:
            cur = c.execute('INSERT OR REPLACE INTO rule_status (rule, module, status, accepted_by, evidence, updated_at) VALUES (?,?,?,?,?,?)', (rule, module, status_, by, evidence[:1500], time.time()))
        else:
            cur = c.execute('INSERT OR IGNORE INTO rule_status (rule, module, status, accepted_by, evidence, updated_at) VALUES (?,?,?,?,?,?)', (rule, module, status_, by, evidence[:1500], time.time()))
    c.close()
    reset()
    return cur.rowcount > 0


def note_seen(names):
    """An audit saw these finding names: any unregistered one becomes a CANDIDATE row (so it shows up in the step 4 check and never pulls). Never raises."""
    try:
        m = load(True) or {}
        new = [n for n in names if norm(n) not in m]
        if not new:
            return 0
        c = conn()
        with c:
            for n in new:
                c.execute("INSERT OR IGNORE INTO rule_status (rule, module, status, accepted_by, evidence, updated_at) VALUES (?,?,?,?,?,?)", (norm(n), MODULE_OF.get(norm(n), ''), 'candidate', '', 'first seen in an audit; no gate or precision read yet', time.time()))
        c.close()
        reset()
        return len(new)
    except Exception:
        return 0


def backfill(extra_seen=()):
    """The honest first fill: every pre-existing rule is grandfathered, every rule written 2026-12-03 is a candidate, `extra_seen` (names an audit reported) that are in neither list are grandfathered
    ONLY when they are listed nowhere as new (they predate this process: the dynamic names of the older rule modules). Idempotent: an existing row is never overwritten."""
    n = 0
    c = conn()
    with c:      # an audit may have registered a grandfathered name as a candidate before this backfill ran ("first seen in an audit"): the backfill corrects it (never a row an accept / reject wrote)
        c.execute("DELETE FROM rule_status WHERE status = 'candidate' AND accepted_by = '' AND evidence LIKE 'first seen in an audit%' AND rule NOT IN (" + ','.join('?' * len(NEW_RULES)) + ')', tuple(NEW_RULES))
    c.close()
    reset()
    for r in GRANDFATHERED_STYLE:
        n += register(r, MODULE_OF.get(r, 'style_rules'), 'accepted', 'grandfathered', 'existed before 2026-12-03 (or accepted by the owner)')
    for r in DOOR_RULES:
        n += register('door:' + r, 'door_rules', 'accepted', 'grandfathered', 'door rule: the same decision as an inline go green step 4 check that already existed (door_rules.py)')
    for r in NEW_RULES:
        n += register(r, MODULE_OF.get(r, ''), 'candidate', '', 'written 2026-12-03: needs the gate and a precision read (golden.py rule-accept)')
    for r in extra_seen:
        if norm(r) not in NEW_RULES:
            n += register(r, MODULE_OF.get(norm(r), 'style_rules'), 'accepted', 'grandfathered', 'seen in an audit at backfill and written by none of the 2026-12-03 rule modules')
    return n


def listing():
    c = conn()
    rows = [dict(zip(('rule', 'module', 'status', 'accepted_by', 'evidence', 'updated_at'), r)) for r in c.execute('SELECT rule, module, status, accepted_by, evidence, updated_at FROM rule_status ORDER BY status, module, rule')]
    c.close()
    return rows


def audit():
    """For go green step 4: the candidates (not pulled, not refusing)."""
    rows = listing()
    cand = [r for r in rows if r['status'] == 'candidate']
    return {'total': len(rows), 'accepted': sum(1 for r in rows if r['status'] == 'accepted'), 'rejected': sum(1 for r in rows if r['status'] == 'rejected'), 'candidates': len(cand), 'names': [r['rule'] for r in cand]}


def set_status(rule, status_, by, evidence):
    c = conn()
    rule = norm(rule)
    with c:
        have = c.execute('SELECT 1 FROM rule_status WHERE rule = ?', (rule,)).fetchone()
        if have:
            c.execute('UPDATE rule_status SET status = ?, accepted_by = ?, evidence = ?, updated_at = ? WHERE rule = ?', (status_, by, evidence[:1500], time.time(), rule))
        else:
            c.execute('INSERT INTO rule_status (rule, module, status, accepted_by, evidence, updated_at) VALUES (?,?,?,?,?,?)', (rule, MODULE_OF.get(rule, ''), status_, by, evidence[:1500], time.time()))
    c.close()
    reset()


def pull_rule_names():
    """Every rule name that style_rules.drop_list can pull (parsed from its source: a NEW name added to the pull tuple must be registered, self-test)."""
    src = (HERE / 'style_rules.py').read_text()
    a = src.index('def drop_list(f):')
    body = src[a:src.index('\ndef pull(', a)]
    names = set(re.findall(r"'([a-z][a-z_0-9]+)'", body))
    names = {n for n in names if not n.startswith('rules_dropped_')} - {'org', 'impact', 'qol', 'dead'}
    import importlib
    for mod in ('rules_dropped_src', 'rules_dropped_entity'):
        names |= set(importlib.import_module(mod).RULES)
    names |= set(fleet_rules())
    return names


def fleet_rules():
    """Accepted rule ids of the step 5 fleet's modules (2026-12-04): registered names, so adding one to its module's RULES after rule-accept needs no other edit."""
    import importlib
    out = []
    for m in ["rules_fleet_dangle","rules_fleet_conflict","rules_fleet_host","rules_fleet_stale","rules_fleet_garble"]:
        try:
            out += list(importlib.import_module(m).RULES)
        except Exception:
            pass
    return tuple(out)


NEW_RULES = tuple(NEW_RULES) + fleet_rules()
