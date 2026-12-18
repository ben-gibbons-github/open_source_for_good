"""The rule registry (safeguards plan item G, the owner, 2026-10-26 and 2026-10-27): every adopted rule, its source, and the
script-level checks that enforce it. Each enforcer is either line 1 (at write time: the command that would write the wrong thing
refuses it) or line 2 (after the fact: a sentinel re-check of the stored rows, a dev start-up guardrail, the accuracy guard, or the
random audit that a script routes and records). A rule needs at least two enforcers, one of each line, unless its entry gives a
`second_line1` reason for a second line-1 check instead. Each enforcer names its check (a python function, a TypeScript identifier
or a guardrail's check name) and the test that makes it fire on a broken fixture.

    python3 python/rule_registry.py table    # the markdown table (pasted into guardrails.md, "Rule registry")
    python3 python/rule_registry.py check    # the problems, if any (exit 1 when there are some)

The meta-test python/tests/test_rule_registry.py runs `problems()`. It fails when a rule has too few enforcers or no line-2 one,
when an enforcer's file, function, guardrail name or test does not exist, or when a test does not reference the function it claims
to exercise. Add a rule here in the commit that adopts it (guardrails.md, "Rule registry").
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCORECARD = 'server/src/searching/scorecard/'


def py(line: int, file: str, name: str, test: str) -> dict:
    """A python function (or method, or module constant) named NAME in FILE; TEST is `python/tests/x.py::test_y`, whose body names NAME."""
    return {'line': line, 'kind': 'py', 'file': file, 'name': name, 'test': test}


def ts(line: int, file: str, name: str, test: str) -> dict:
    """A TypeScript identifier NAME in FILE; TEST is `path.test.ts::text`, a substring of the test file that names the module."""
    return {'line': line, 'kind': 'ts', 'file': file, 'name': name, 'test': test}


def guard(line: int, file: str, name: str, test: str) -> dict:
    """A dev-start (or accuracy) guardrail: the check's name literal NAME in FILE; TEST as for ts."""
    return {'line': line, 'kind': 'guardrail', 'file': file, 'name': name, 'test': test}


EG = 'python/evidence_gateway.py'
HS = 'python/hand_score.py'
HC = 'python/hand_claim_checks.py'
SEN = 'python/sentinel.py'
CH = 'python/checker_holds.py'
AUD = 'python/audits.py'
ACC = SCORECARD + 'AccuracyGuardrails.ts'
DEV = SCORECARD + 'DevGuardrails.ts'
T_GATES = 'python/tests/test_hand_gates_2026_10_27.py'
T_SENT = 'python/tests/test_sentinel_2026_10_27.py'
T_AUD = 'python/tests/test_audits_2026_10_27.py'
T_NEW = 'python/tests/test_rule_registry_enforcers.py'
T_ROLES = 'python/tests/test_roles_and_templates.py'
T_COORD = 'python/tests/test_coordinator_decisions_9_128_1.py'

RULES: list[dict] = [
    {'id': 'R01', 'rule': 'A claim may cite only items the session printed whole, and each cited item must carry a receipt code that verifies.',
     'source': 'guardrails.md, "Evidence receipts (2026-10-26)"; the owner, 2026-10-26: "per-item codes"',
     'enforcers': [py(1, EG, 'check_answer', 'python/tests/test_evidence_gateway.py::test_a_cited_item_never_opened_fails_and_names_the_command'),
                   py(2, SEN, 'check_receipts', T_SENT + '::test_a_hand_answer_from_the_cutover_without_receipts_is_critical'),
                   guard(2, SCORECARD + 'EvidenceReceipts.ts', 'evidence receipts', SCORECARD + 'EvidenceReceipts.test.ts::receipt')]},
    {'id': 'R02', 'rule': 'Every figure, proper noun and qualifier of a summary sentence is in the excerpt of the item it cites.',
     'source': 'guardrails.md, "Claims with exact source spans (9.128.0, safeguards H)"; scoringGuide 8',
     'enforcers': [py(1, HC, 'summary_problems', T_NEW + '::test_summary_problems_refuses_a_figure_the_item_does_not_state'),
                   py(2, AUD, 'verdict', T_AUD + '::test_a_wrong_verdict_places_a_checker_hold_on_the_employer')]},
    {'id': 'R03', 'rule': 'No quotes: a summary quotes nothing beyond a title, and a quoted run over five words is refused.',
     'source': 'guardrails.md, "Answer accuracy", A5 "clean summaries"; the owner, 2026-10-25 (no quoted passages)',
     'enforcers': [py(1, HC, 'summary_problems', T_NEW + '::test_summary_problems_refuses_a_quote_the_item_does_not_state'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_a_long_quote_in_a_summary')]},
    {'id': 'R04', 'rule': 'Staff figures count employees only: a staff figure must sit beside the word employees in the item it cites.',
     'source': 'guardrails.md, "Answer accuracy", A2 "figures match levels"; hand_claim_checks.staff_problems',
     'enforcers': [py(1, HC, 'staff_problems', 'python/tests/test_hand_add_checks.py::test_staff_beside_providers_is_refused_with_the_reason'),
                   guard(2, ACC, 'figures match levels', SCORECARD + 'AccuracyGuardrails.test.ts::figure')]},
    {'id': 'R05', 'rule': 'People helped = people served in a year; events (visits, uses, admissions, encounters) never count as people.',
     'source': 'scoringGuide 10.80 ("People helped"); guardrails.md, A3 "people helped is plausible"',
     'enforcers': [py(1, HS, 'parse_helped', 'python/tests/test_hand_helped.py::test_events_never_count_as_people'),
                   guard(2, ACC, 'people helped is plausible', SCORECARD + 'AccuracyGuardrails.test.ts::helped')]},
    {'id': 'R06', 'rule': 'A multi-year total counts as total divided by the stated years; a total with no span counts at a tenth.',
     'source': 'scoringGuide 10.80 ("Multi-year totals")',
     'enforcers': [py(1, HS, 'giving_reading', T_NEW + '::test_a_multi_year_total_reads_lower_than_a_yearly_figure'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_a_multi_year_total_quoted_as_a_total')]},
    {'id': 'R07', 'rule': 'No narration: a summary states the fact, never the search or the evidence ("the search results show", "no reports of").',
     'source': 'guardrails.md, "Dry-run gates and the transcript check" (narration gate, 9.127.2)',
     'enforcers': [py(1, HC, 'narration_problems', T_GATES + '::test_narration_is_refused_with_its_words_and_sentence'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_narration_in_a_stored_summary')]},
    {'id': 'R08', 'rule': 'Omission gate: every serious-matter item of the pack is cited, or considered with a reason.',
     'source': 'guardrails.md, "Dry-run gates and the transcript check" (omission gate, 9.127.2)',
     'enforcers': [py(1, HC, 'omission_problems', T_GATES + '::test_an_uncited_serious_item_is_refused_by_number_and_words'),
                   py(2, AUD, 'verdict', T_AUD + '::test_a_wrong_verdict_places_a_checker_hold_on_the_employer')]},
    {'id': 'R09', 'rule': 'Namesake and notme: a serious item marked notme or other_party states its reason, naming the other party; a reason that names the employer says "separate".',
     'source': 'guardrails.md, "Bootstrap prompts, the show gate and namesake reasons" (9.127.3)',
     'enforcers': [py(1, HC, 'notme_marking_problems', T_GATES + '::test_a_serious_item_declared_notme_with_no_reason_is_refused'),
                   py(2, SEN, 'check_notme_markings', T_NEW + '::test_notme_markings_with_no_reason_are_an_alert')]},
    {'id': 'R10', 'rule': 'Accolades earn no medal: a ranking, award or accreditation named by its title earns nothing in any category.',
     'source': 'scoringGuide 10.80 ("Rankings, accreditations") and 10.81 ("An accolade is the item itself")',
     'enforcers': [py(1, 'python/item_rules.py', 'accolade_item', T_COORD + '::test_an_award_top_or_healthgrades_item_is_an_accolade_by_its_title'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_an_accolade_medal')]},
    {'id': 'R11', 'rule': 'Impact medals need counts: a non-default programme medal cites an item that states a count, an amount or a measured outcome.',
     'source': 'scoringGuide 10.81 ("A programme medal needs its count"); guardrails.md, 9.128.1',
     'enforcers': [py(1, 'python/item_rules.py', 'states_count', T_COORD + '::test_states_count_needs_a_number_with_a_unit_or_a_percentage_or_an_amount'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_a_programme_medal_with_no_figure')]},
    {'id': 'R12', 'rule': 'Impact measurement is never derived from a count of people served; it needs outcomes, evaluations or published impact data.',
     'source': 'scoringGuide 10.80 ("Impact measurement")',
     'enforcers': [py(1, 'python/item_rules.py', 'states_count', T_COORD + '::test_states_count_needs_a_number_with_a_unit_or_a_percentage_or_an_amount'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_an_impact_measurement_quoting_no_measure')]},
    {'id': 'R13', 'rule': 'Subsidiaries: a legally separate subsidiary\'s matters stay on its own record; a parent is charged only when an item shows it acted or was named.',
     'source': 'scoringGuide 10.80 ("Subsidiaries", ruling 3, 2026-10-24)',
     'enforcers': [py(1, HC, 'notme_marking_problems', T_GATES + '::test_an_other_party_reason_naming_the_employers_own_name_without_separate_is_refused'),
                   py(2, SEN, 'check_notme_markings', T_NEW + '::test_notme_markings_with_no_reason_are_an_alert')]},
    {'id': 'R14', 'rule': 'Death rule: a death whose cause is the employer\'s own act or omission (alleged or found) hides it and is grave; an outsider\'s act does not count.',
     'source': 'scoringGuide 10.80 ("When a death counts against an employer"); guardrails.md, Answer accuracy A4',
     'enforcers': [py(1, HS, 'grave_findings', T_NEW + '::test_grave_findings_hold_a_death_answer_for_review'),
                   guard(2, ACC, 'grave consistency', SCORECARD + 'AccuracyGuardrails.test.ts::fails each check')]},
    {'id': 'R15', 'rule': 'A deferred prosecution agreement is ruled_against_or_penalised, never criminal_conviction.',
     'source': 'scoringGuide 10.80 ("Deferred prosecution agreements")',
     'enforcers': [py(1, 'python/item_rules.py', 'dpa_only', T_NEW + '::test_a_deferred_prosecution_agreement_is_not_a_conviction'),
                   py(2, AUD, 'verdict', T_AUD + '::test_a_wrong_verdict_places_a_checker_hold_on_the_employer')]},
    {'id': 'R16', 'rule': 'Grave table: the legal matters that are grave (severe legal matters, abuse, deaths, systemic harm, a scam) hold the answer for review.',
     'source': 'CLAUDE.md (negative-findings gate, grave list); scoringGuide 8.8-8.9',
     'enforcers': [py(1, 'python/negative_gate.py', 'findings', T_NEW + '::test_the_grave_table_is_the_gravest_list_of_the_findings'),
                   guard(2, ACC, 'grave consistency', SCORECARD + 'AccuracyGuardrails.test.ts::fails each check')]},
    {'id': 'R17', 'rule': 'Large employers (500+ open roles or 10,000+ employees) are held for review, and a released large answer says in its note what was checked.',
     'source': 'CLAUDE.md (large employers); python/ai_batch.py LARGE_OPEN_ROLES, LARGE_EMPLOYEES',
     'enforcers': [py(1, 'python/ai_batch.py', 'mark_large', T_NEW + '::test_mark_large_holds_a_500_role_employer'),
                   py(2, SEN, 'check_large_releases', T_NEW + '::test_large_release_with_an_empty_note_is_an_alert')]},
    {'id': 'R18', 'rule': 'Hold-all: every new hand answer is held while the rolling audit error rate is 10% or more, or fewer than 30 verdicts exist.',
     'source': 'guardrails.md, "Random audits by code" (audit_every_n and hold_all_error_rate); the owner, 2026-10-26 (temporary hold-all)',
     'enforcers': [py(1, AUD, 'hold_all_state', T_AUD + '::test_hold_all_is_on_until_thirty_verdicts_then_follows_the_rolling_rate'),
                   py(2, SEN, 'check_hold_all_publishes', T_NEW + '::test_hold_all_with_a_publish_is_an_alert')]},
    {'id': 'R19', 'rule': 'A checker hold blocks the dev server from starting while it is open.',
     'source': 'guardrails.md, "Checker holds (2026-10-26)"; the owner, 2026-10-26',
     'enforcers': [py(1, CH, 'hold', 'python/tests/test_checker_holds.py::test_hold_opens_a_row_and_reopens_the_live_answer_with_the_same_note'),
                   guard(2, SCORECARD + 'CheckerHolds.ts', 'checker holds', SCORECARD + 'CheckerHolds.test.ts::hold')]},
    {'id': 'R20', 'rule': 'A hold is cleared only by a reviewer who released the fix; never by the holder.',
     'source': 'guardrails.md, "Checker holds (2026-10-26)"; the owner, 2026-10-26 ("only a reviewer who released a fix may clear it")',
     'enforcers': [py(1, CH, 'clear', 'python/tests/test_checker_holds.py::test_clear_refused_for_the_agent_that_placed_the_hold'),
                   py(2, SEN, 'check_hold_clears', T_NEW + '::test_hold_cleared_by_a_name_that_released_no_fix_is_critical')]},
    {'id': 'R21', 'rule': 'A reviewer never releases or fixes an answer its own NAME wrote.',
     'source': 'guardrails.md, "Roles, budgets and templates (2026-10-26)"',
     'enforcers': [py(1, EG, 'authorise', T_ROLES + '::test_a_reviewer_may_not_release_its_own_writers_answer'),
                   py(2, SEN, 'check_self_release', T_NEW + '::test_a_reviewer_release_of_its_own_writers_answer_is_critical')]},
    {'id': 'R22', 'rule': 'Roles: a worker adds, searches and prepares; a reviewer releases, fixes, reasks, discards and clears; a checker holds, reopens and audits; a checker never releases or adds.',
     'source': 'guardrails.md, "Roles, budgets and templates (2026-10-26)" and evidence_gateway.ROLE_ACTIONS',
     'enforcers': [py(1, EG, 'authorise', T_ROLES + '::test_a_checker_never_releases_clears_or_adds'),
                   py(2, SEN, 'check_role_actions', T_NEW + '::test_a_gated_action_by_the_wrong_role_is_critical')]},
    {'id': 'R23', 'rule': 'Search budgets: every session has a budget (15 for a worker, 0 for a reviewer or checker); a search past it is refused.',
     'source': 'guardrails.md, "Roles, budgets and templates (2026-10-26)"; the owner, 2026-10-26',
     'enforcers': [py(1, EG, 'charge_search', T_ROLES + '::test_a_budget_counts_each_query_and_refuses_past_it'),
                   py(2, SEN, 'check_session_budgets', T_NEW + '::test_a_session_past_its_search_budget_is_critical')]},
    {'id': 'R24', 'rule': 'A dry run makes no paid search, and its add is recorded as a dry run.',
     'source': 'guardrails.md, "Dry-run gates" and "Dry runs make no search" (9.127.2; coordinator decision 2, 9.128.1)',
     'enforcers': [py(1, EG, 'charge_search', T_ROLES + '::test_a_dry_run_session_runs_no_paid_search_or_prepare'),
                   py(2, SEN, 'check_dry_run_searches', T_NEW + '::test_a_dry_run_session_that_searched_is_critical')]},
    {'id': 'R25', 'rule': 'Versioned manual, seal, show-before-gated and transcript match: a gated command needs its manual session\'s seal and show, and the subagent\'s prompt must match its render.',
     'source': 'guardrails.md, "Shared manual, seals, the agent hook and the file broker" (O1 to O3) and "Bootstrap prompts" (1.3.0)',
     'enforcers': [py(1, 'python/manual.py', 'render', 'python/tests/test_manual_2026_10_27.py::test_render_prints_one_bootstrap_line_and_no_text'),
                   py(1, EG, 'verify_seal', T_NEW + '::test_a_wrong_seal_does_not_verify'),
                   py(2, SEN, 'check_prompt_transcripts', 'python/tests/test_prompt_transcripts_2026_10_27.py::test_a_different_prompt_is_critical_and_the_agents_answers_are_held'),
                   py(2, SEN, 'show_problem', 'python/tests/test_sentinel_transcripts_2026_10_27.py::test_show_problem_reads_the_first_gated_call_only_for_its_own_session')],
     'second_line1': 'the seal and the show are both write-time gates (the gateway); the transcript match and the show order are the two after-the-fact checks'},
    {'id': 'R26', 'rule': 'Verify before record: a full re-record is verified by another worker before it is recorded, and the verifier is never the writer.',
     'source': 'guardrails.md, "Verify before record (manual 1.6.0)"',
     'enforcers': [py(1, EG, 'check_verifier', 'python/tests/test_verify_phase_1_6_0.py::test_a_verifier_who_wrote_the_draft_is_refused'),
                   py(2, SEN, 'check_verifiers', T_NEW + '::test_an_answer_verified_by_its_writer_is_critical')]},
    {'id': 'R27', 'rule': 'Coordinator token, and every coordinator action logged with its why.',
     'source': 'guardrails.md, "Coordinator authentication (2026-10-27, item 1)"',
     'enforcers': [py(1, 'python/coordinator_auth.py', 'require', 'python/tests/test_coordinator_auth.py::test_require_needs_this_hours_token_in_the_environment'),
                   py(2, SEN, 'check_coordinator_attribution', 'python/tests/test_coordinator_auth.py::test_sentinel_alerts_on_a_coordinator_action_with_no_why')]},
    {'id': 'R28', 'rule': 'A lowered per-type agreement threshold needs the owner\'s sign-off line; agents never write the sign-off file.',
     'source': 'guardrails.md, "Agreement gate: the hidden half and the owner\'s sign-offs (2026-10-27, item 4)"; the owner, 2026-10-27',
     'enforcers': [ts(1, SCORECARD + 'GuardrailThresholds.ts', 'thresholdProblems', SCORECARD + 'GuardrailThresholds.test.ts::refuses an empty reason'),
                   py(2, SEN, 'check_forbidden_commits', T_NEW + '::test_a_commit_touching_owner_signoffs_is_critical')]},
    {'id': 'R29', 'rule': 'Snapshots before bulk commands: a bulk command takes a snapshot first and refuses when it cannot be taken.',
     'source': 'guardrails.md, "Snapshots before bulk commands (2026-10-27, item 6)"',
     'enforcers': [py(1, 'python/backup_data.py', 'require_snapshot', 'python/tests/test_backup_snapshots.py::test_require_snapshot_is_for_bulk_counts_only'),
                   py(2, SEN, 'check_bulk_snapshots', T_NEW + '::test_a_bulk_command_with_no_snapshot_is_an_alert')]},
    {'id': 'R30', 'rule': 'Protected paths: agents never change python/vibe/ data, CLAUDE.md, .claude/, the hide-rules lock or the owner sign-off files.',
     'source': 'guardrails.md, "Git hooks (2026-10-27, item 9)"; sentinel FORBIDDEN',
     'enforcers': [py(1, 'scripts/git-hooks/commit_guard.py', 'pre_commit', T_NEW + '::test_the_pre_commit_hook_records_a_protected_path'),
                   py(2, SEN, 'check_forbidden_commits', T_NEW + '::test_a_commit_touching_owner_signoffs_is_critical')]},
    {'id': 'R31', 'rule': 'Vibe isolation: workers never open python/vibe/ (refused at the hook and by the file broker); the dev server never reads it (vibe_db guard).',
     'source': 'guardrails.md, "Shared manual, seals, the agent hook and the file broker" (F1, F2); "Vibe grades database" (owner, 2026-10-11)',
     'enforcers': [py(1, 'python/files.py', 'decide', T_NEW + '::test_a_worker_is_refused_python_vibe_by_the_file_broker'),
                   py(1, 'python/agent_hook.py', 'decide', T_NEW + '::test_a_worker_is_refused_python_vibe_by_the_hook'),
                   py(2, SEN, 'check_vibe_access', T_NEW + '::test_a_vibe_grant_to_a_worker_is_critical'),
                   py(2, 'python/vibe/vibe_db.py', 'guard', 'python/tests/test_vibe_db.py::test_guard_catches_a_server_file_that_reads_it')]},
    {'id': 'R32', 'rule': 'Version alignment is strict: the dev server exits on any pipeline or weights version mismatch.',
     'source': 'guardrails.md, "Server version checks" (owner, 2026-10-24); the owner, 2026-10-24',
     'enforcers': [ts(1, SCORECARD + 'scoringVersionsApply.ts', 'applyPass', SCORECARD + 'scoringVersionsApply.test.ts::version'),
                   ts(2, SCORECARD + 'ScoringVersions.ts', 'exitOnScoringVersionMismatch', SCORECARD + 'ScoringVersions.test.ts::mismatch')]},
    {'id': 'R33', 'rule': 'The scoring dashboard is current: refreshed within 12 hours, behind no hand answer, on the current version and scorecard count.',
     'source': 'CLAUDE.md (scoring dashboard, the owner 2026-10-26); guardrails.md, "Scoring dashboard (2026-10-26)"',
     'enforcers': [py(1, 'python/scoring_dashboard.py', 'progress_html', 'python/tests/test_scoring_dashboard_progress.py::test_page_block_has_no_network_and_parses'),
                   ts(2, SCORECARD + 'ScoringDashboard.ts', 'dashboardGuardrailCheck', SCORECARD + 'ScoringDashboard.test.ts::dashboard')]},
    {'id': 'R34', 'rule': 'Agreement is the last check and is measured on the hidden half only (the half no fit has read).',
     'source': 'guardrails.md, "Agreement gate: the hidden half" (2026-10-27, item 4); the owner, 2026-10-26',
     'enforcers': [ts(1, SCORECARD + 'AgreementGuardrail.ts', 'halfOf', SCORECARD + 'AgreementGuardrail.test.ts::hidden'),
                   ts(2, SCORECARD + 'AgreementGuardrail.ts', 'agreementCheck', SCORECARD + 'AgreementGuardrail.test.ts::hidden')]},
    {'id': 'R35', 'rule': 'No gaps in the first floor(2n/3) positions of the scoring order.',
     'source': 'CLAUDE.md (scoring order); guardrails.md, "No gap in the first two thirds of the scoring order" (guardrail 6)',
     'enforcers': [py(1, 'python/vibe/rank_db.py', 'gap_report', 'python/tests/test_rank_db.py::test_gap_report_finds_the_first_gap_and_counts_the_skipped_inside_the_window'),
                   guard(2, DEV, 'scoring order', DEV.replace('DevGuardrails.ts', 'DevGuardrails.test.ts') + '::order')]},
    {'id': 'R36', 'rule': 'The combined-score formula is locked: its text and hash travel with every export and the server recomputes them.',
     'source': 'CLAUDE.md (formula lock, guardrails 7); python/vibe/rank_db.py combined_formula_text',
     'enforcers': [py(1, 'python/vibe/rank_db.py', 'combined_formula_hash', 'python/tests/test_rank_db.py::test_formula_text_and_hash_are_pinned'),
                   guard(2, DEV, 'formula lock', DEV.replace('DevGuardrails.ts', 'DevGuardrails.test.ts') + '::formula')]},
    {'id': 'R37', 'rule': 'One question set and one set of weights per category; every type question is asked.',
     'source': 'guardrails.md, guardrails 2 and 3 ("One question set and one set of weights per category")',
     'enforcers': [py(1, HS, 'type_question_gaps', 'python/tests/test_hand_type_questions.py::test_an_unasked_type_question_is_refused_with_what_to_add'),
                   guard(2, DEV, 'categories', DEV.replace('DevGuardrails.ts', 'DevGuardrails.test.ts') + '::categor')]},
    {'id': 'R38', 'rule': 'Every writer waits out a database lock: a 60 s busy timeout and a bounded retry on writes.',
     'source': 'guardrails.md, "Database contention (2026-10-27, item 10)"',
     'enforcers': [py(1, 'python/sqlite_retry.py', 'connect', 'python/tests/test_sqlite_retry.py::test_connect_sets_the_busy_timeout'),
                   py(2, SEN, 'check_busy_timeouts', T_NEW + '::test_a_script_with_no_busy_timeout_is_an_alert')]},
    {'id': 'R39', 'rule': 'Never type an employer other; a new type is needed instead.',
     'source': 'the owner, 2026-10-22 (no-other-type.md, memory); hand_score.other_type_refusal',
     'enforcers': [py(1, HS, 'other_type_refusal', 'python/tests/test_hand_no_other_type.py::test_other_is_refused_with_report_it_for_a_new_type'),
                   py(2, SEN, 'stored_text_problems', T_NEW + '::test_stored_text_flags_a_type_of_other')]},
    {'id': 'R40', 'rule': 'Run IDs and one-command rollback: every write of a run is tagged, and undo needs the coordinator and a reason.',
     'source': 'guardrails.md, "Run IDs and rollback (2026-10-27, item J)"',
     'enforcers': [py(1, 'python/rollback.py', 'undo', 'python/tests/test_rollback_run_ids.py::test_undo_is_refused_without_the_token_or_a_reason'),
                   py(2, 'python/rollback.py', 'plan', 'python/tests/test_rollback_run_ids.py::test_plan_is_read_only_and_says_what_undo_would_do')],
     'second_line1': 'undo is refused without a token and reason (write time); the plan reads the run log after the fact, and it is the only check that lists what a run left'},
]


def _ast_names(path: Path) -> dict[str, ast.AST]:
    tree = ast.parse(path.read_text(errors='replace'))
    found: dict[str, ast.AST] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.setdefault(node.name, node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, node)
    return found


def _test_problem(test: str, enforcer: dict) -> str | None:
    if '::' not in test:
        return f'test "{test}" names no test (file::name)'
    file, name = test.split('::', 1)
    path = ROOT / file
    if not path.exists():
        return f'test file {file} does not exist'
    if enforcer['kind'] == 'py':
        names = _ast_names(path)
        node = names.get(name)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return f'{file} has no test function {name}'
        body = ast.get_source_segment(path.read_text(errors='replace'), node) or ''
        if not re.search(r'\b' + re.escape(enforcer['name']) + r'\b', body):
            return f'test {name} does not name {enforcer["name"]}, the check it claims to fire'
        return None
    if name not in path.read_text(errors='replace'):
        return f'{file} does not contain "{name}" (the test that fires {enforcer["name"]})'
    return None


def _enforcer_problem(rule_id: str, enforcer: dict) -> list[str]:
    out: list[str] = []
    where = f'{rule_id} {enforcer["kind"]} {enforcer["name"]}'
    if enforcer.get('line') not in (1, 2):
        out.append(f'{where}: line must be 1 (write time) or 2 (after the fact)')
    path = ROOT / enforcer['file']
    if not path.exists():
        return out + [f'{where}: file {enforcer["file"]} does not exist']
    text = path.read_text(errors='replace')
    if enforcer['kind'] == 'py':
        if enforcer['name'] not in _ast_names(path):
            out.append(f'{where}: no function, class or constant {enforcer["name"]} in {enforcer["file"]}')
    elif enforcer['kind'] == 'ts':
        if not re.search(r'\b' + re.escape(enforcer['name']) + r'\b', text):
            out.append(f'{where}: no identifier {enforcer["name"]} in {enforcer["file"]}')
    elif enforcer['kind'] == 'guardrail':
        if not re.search(r"['\"`]" + re.escape(enforcer['name']) + r"['\"`]", text):
            out.append(f'{where}: no check named "{enforcer["name"]}" in {enforcer["file"]}')
    else:
        out.append(f'{where}: unknown kind {enforcer["kind"]}')
    problem = _test_problem(enforcer['test'], enforcer)
    if problem:
        out.append(f'{where}: {problem}')
    return out


def problems(rules: list[dict] | None = None) -> list[str]:
    """Every way the registry breaks its rules (empty when it is sound)."""
    out: list[str] = []
    seen: set[str] = set()
    for rule in RULES if rules is None else rules:
        rid = rule.get('id', '?')
        if rid in seen:
            out.append(f'{rid}: duplicate id')
        seen.add(rid)
        if not rule.get('rule') or not rule.get('source'):
            out.append(f'{rid}: a rule needs its statement and its source')
        enforcers = rule.get('enforcers', [])
        if len(enforcers) < 2:
            out.append(f'{rid}: {len(enforcers)} enforcer(s); a rule needs at least two')
        lines = [e.get('line') for e in enforcers]
        if 1 not in lines:
            out.append(f'{rid}: no line-1 enforcer (write time)')
        if 2 not in lines:
            out.append(f'{rid}: no line-2 enforcer (after the fact)')
        if 2 not in lines and lines.count(1) < 2:
            out.append(f'{rid}: no line-2 enforcer and no second line-1 enforcer')
        if 2 not in lines and not rule.get('second_line1'):
            out.append(f'{rid}: a second line-1 enforcer needs a second_line1 reason')
        for enforcer in enforcers:
            out += _enforcer_problem(rid, enforcer)
    return out


def table(rules: list[dict] | None = None) -> str:
    """The markdown table of the registry, for guardrails.md."""
    rows = ['| ID | Rule | Source | Line 1 (write time) | Line 2 (after the fact) |', '|---|---|---|---|---|']
    for rule in RULES if rules is None else rules:
        l1 = '<br>'.join(f'`{e["name"]}` ({e["file"]}; test `{e["test"].split("::", 1)[-1]}`)' for e in rule['enforcers'] if e['line'] == 1)
        l2 = '<br>'.join(f'`{e["name"]}` ({e["file"]}; test `{e["test"].split("::", 1)[-1]}`)' for e in rule['enforcers'] if e['line'] == 2)
        note = f' Second line-1 reason: {rule["second_line1"]}.' if rule.get('second_line1') else ''
        rows.append(f'| {rule["id"]} | {rule["rule"]} | {rule["source"]} | {l1 or "none"} | {l2 or "none"}{note} |')
    return '\n'.join(rows)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else 'check'
    if command == 'table':
        print(table())
        return 0
    if command == 'check':
        found = problems()
        print(f'{len(RULES)} rules, {sum(len(r["enforcers"]) for r in RULES)} enforcers: '
              + ('all sound.' if not found else f'{len(found)} problem(s):'))
        for line in found:
            print('  ' + line)
        return 1 if found else 0
    print('usage: rule_registry.py table | check')
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
